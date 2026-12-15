from csv import DictReader
from datetime import UTC, datetime, timedelta
from io import StringIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from contextlib import asynccontextmanager
from types import SimpleNamespace
import json

from backend.app.config import Settings
from backend.app.database import Base, BrowserSession, Prediction, User, open_database
from backend.app.main import create_app, initialize_admin
from backend.app.model import CROPS, train_models
from backend.app.schemas import Features, MqttPacket, RecommendationFeatures
from backend.app.telemetry import MqttIngestor, monitor_simulation, simulation_time
from api_test_support import (
    TEST_ADMIN_EMAIL,
    TEST_ADMIN_PASSWORD,
    login_test_admin,
)

FIXED_TIME = datetime(2026, 11, 19, 8, 30, 5, tzinfo=UTC)
VALID_FEATURES = {
    "temperature": 25.4, "humidity": 72.1, "ph": 6.42,
    "nitrogen": 86, "phosphorus": 44, "potassium": 158,
}
MANUAL_FEATURES = {**VALID_FEATURES, "rainfall": 163}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("temperature", -40.01), ("temperature", 85.01),
        ("humidity", -0.01), ("humidity", 100.01),
        ("ph", -0.01), ("ph", 14.01),
        ("nitrogen", 1999.01), ("phosphorus", -1), ("potassium", 2000),
        ("humidity", True),
    ],
)
def test_sensor_bounds_reject_invalid_values(key, value):
    with pytest.raises(ValueError):
        Features.model_validate({**VALID_FEATURES, key: value})


def test_simulated_monitor_is_fixed_per_five_second_bucket():
    first = monitor_simulation(FIXED_TIME, 6)
    repeated = monitor_simulation(FIXED_TIME, 6)
    next_slot = monitor_simulation(FIXED_TIME + timedelta(seconds=5), 6)
    assert first.latest == repeated.latest
    assert first.latest != next_slot.latest
    assert len(first.series) == 61
    assert len(first.recent) == 5
    assert all(point.sampled_at.tzinfo == UTC for point in first.series)
    assert simulation_time(FIXED_TIME).timestamp() % 5 == 0


def test_qos_payload_shape_matches_server_schema():
    packet = MqttPacket.model_validate({
        "device_id": "esp32-01", "sampled_at": FIXED_TIME.isoformat(),
        "values": VALID_FEATURES,
    })
    assert packet.device_id == "esp32-01"
    with pytest.raises(ValueError):
        MqttPacket.model_validate({
            "device_id": "esp32-01", "sampled_at": FIXED_TIME.isoformat(),
            "values": {**VALID_FEATURES, "battery": 3.3},
        })


def test_mqtt_ingestor_persists_only_authorized_recent_complete_samples():
    class InMemoryStore:
        packets = []

        def write(self, packet):
            self.packets.append(packet)

    store = InMemoryStore()
    settings = Settings(
        mqtt_host="127.0.0.1", mqtt_username="qa-backend", mqtt_password="separate-backend-password-2026",
        mqtt_device_username="esp32", mqtt_device_password="sample-device-passphrase-2026",
        emqx_dashboard_password="isolated-dashboard-passphrase-2026",
        emqx_node_cookie="dedicated-node-cookie-for-mqtt-test-2026",
        influx_url="http://127.0.0.1:8086", influx_token="local-only-test-token",
    )
    ingestor = MqttIngestor(settings, store)
    try:
        payload = {
            "device_id": "esp32-01", "sampled_at": datetime.now(UTC).isoformat(),
            "values": VALID_FEATURES,
        }

        def deliver(*, packet=payload, topic="hejian/devices/esp32-01/telemetry", raw=None):
            contents = raw if raw is not None else json.dumps(packet).encode()
            message = SimpleNamespace(payload=contents, topic=topic, qos=1)
            ingestor._on_message(None, None, message)

        deliver()
        assert len(store.packets) == 1
        assert store.packets[0].values.temperature == VALID_FEATURES["temperature"]

        deliver(topic="hejian/devices/esp32-02/telemetry")
        deliver(packet={**payload, "device_id": "esp32-02"}, topic="hejian/devices/esp32-02/telemetry")
        deliver(packet={
            **payload,
            "sampled_at": (datetime.now(UTC) - timedelta(days=8)).isoformat(),
        })
        deliver(packet={"device_id": "esp32-01", "sampled_at": FIXED_TIME.isoformat(), "values": {}})
        deliver(raw=b"not a JSON packet")
        oversized = SimpleNamespace(
            payload=b"x" * 2049, topic="hejian/devices/esp32-01/telemetry", qos=1
        )
        ingestor._on_message(None, None, oversized)
        no_qos = SimpleNamespace(
            payload=json.dumps(payload).encode(),
            topic="hejian/devices/esp32-01/telemetry",
            qos=0,
        )
        ingestor._on_message(None, None, no_qos)

        assert len(store.packets) == 1
    finally:
        ingestor.client.disconnect()
        ingestor.client.loop_stop()


def test_models_report_isolated_validation_and_deterministic_output():
    first = train_models()
    second = train_models()
    model = first
    observed = RecommendationFeatures.model_validate(MANUAL_FEATURES)
    prediction = model.predict(observed, None, 0.2)
    assert prediction == second.predict(observed, None, 0.2)
    assert model.info["training_rows"] == 3456
    assert model.info["validation_rows"] == 864
    assert model.info["accuracy"] > 0.7
    assert model.info["yield_cross_validation"]["folds"] == 5
    assert model.info["yield_r2_cv"] > 0.5
    assert model.info["yield_rmse_cv_kg_ha"] > 0
    assert len(prediction["recommendations"]) == 3
    assert prediction["yield_kg_ha"] > 0
    assert prediction["yield_crop"] == prediction["recommendations"][0]["crop"]
    assert prediction["optimization_advice"]
    numeric_transformer = model.yield_model.pipeline.named_steps["preprocess"].named_transformers_["numeric"]
    assert numeric_transformer.mean_.shape == (7,)
    assert len(CROPS) == 6


def make_client(tmp_path):
    settings = Settings(
        runtime_dir=tmp_path, frontend_dir=tmp_path / "empty-frontend", model_csv=None,
        admin_email=TEST_ADMIN_EMAIL, admin_password=TEST_ADMIN_PASSWORD,
    )
    engine, factory = open_database(settings)
    app = create_app()

    @asynccontextmanager
    async def lifespan(_app):
        _app.state.db = factory
        _app.state.settings = settings
        initialize_admin(factory, settings)
        _app.state.models = train_models()

        class TestTelemetry:
            store = None
            ingestor = None
            connected = False

            def monitor(self, mode, device, hours, scenario="cycle"):
                return monitor_simulation(datetime.now(UTC), hours, scenario)

            def close(self):
                pass

        _app.state.telemetry = TestTelemetry()
        try:
            yield
        finally:
            engine.dispose()

    app.router.lifespan_context = lifespan
    return TestClient(app), factory, engine


def provision_account(app, email, nickname, password):
    admin = TestClient(app)
    try:
        login = admin.post("/api/auth/login", json={
            "email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD,
        })
        assert login.status_code == 200, login.text
        created = admin.post("/api/auth/users", json={
            "email": email, "nickname": nickname, "password": password,
        })
        assert created.status_code == 201, created.text
        return created
    finally:
        admin.post("/api/auth/logout")
        admin.close()


def test_simulation_prediction_session_history_and_validation(tmp_path):
    client, factory, engine = make_client(tmp_path)
    with client:
        login_test_admin(client)
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["data"]["simulation_interval_seconds"] == 5

        reading = client.get("/api/monitor?mode=simulated").json()["data"]
        assert reading["mode"] == "simulated"
        assert len(reading["series"]) == 61

        response = client.post("/api/predictions", json={"source": "simulated"})
        assert response.status_code == 201, response.text
        result = response.json()["data"]
        assert result["source"] == "simulated"
        assert result["model_data"] == "synthetic"
        assert result["pesticide_kg_ha"] == 0.2
        assert result["sampled_at"]
        assert client.cookies.get("hejian_session")
        assert len(result["recommendations"]) == 3
        assert result["optimization_advice"]
        assert result["yield_r2_cv"] is not None
        assert result["yield_rmse_cv_kg_ha"] > 0

        stored = client.get("/api/predictions?page=1&limit=10").json()["data"]
        assert stored["total"] == 1
        assert stored["items"][0]["features"] == result["features"]
        assert client.get("/api/predictions?source=manual").json()["data"]["total"] == 0

        manual = client.post("/api/predictions", json={
            "source": "manual", "features": MANUAL_FEATURES, "crop": "corn",
            "pesticide_kg_ha": 0.25,
        })
        assert manual.status_code == 201
        manual_result = manual.json()["data"]
        assert manual_result["yield_crop"] == "corn"
        assert manual_result["pesticide_kg_ha"] == 0.25
        assert manual_result["optimization_advice"]
        assert client.get("/api/predictions").json()["data"]["total"] == 2

        rejected = client.post("/api/predictions", json={
            "source": "manual", "features": {**MANUAL_FEATURES, "ph": 19},
            "pesticide_kg_ha": 0.25,
        })
        assert rejected.status_code == 422
        missing_pesticide = client.post("/api/predictions", json={
            "source": "manual", "features": MANUAL_FEATURES, "crop": "corn",
        })
        assert missing_pesticide.status_code == 422

        provision_account(client.app, "field@example.edu", "田间研究员", "a-secure-password-1")
        record_url = f"/api/predictions/{manual_result['id']}"
        other = TestClient(client.app)
        try:
            assert other.post("/api/auth/login", json={
                "email": "field@example.edu", "password": "a-secure-password-1",
            }).status_code == 200
            profile = other.get("/api/auth/me").json()["data"]
            assert profile["user"]["email"] == "field@example.edu"
            assert profile["prediction_count"] == 0
            assert other.get(record_url).status_code == 404
            assert other.delete(record_url).status_code == 404
        finally:
            other.close()
        assert client.get(record_url).json()["data"] == manual_result
        assert client.delete(record_url).json()["data"] == {"id": manual_result["id"]}
        assert client.get(record_url).status_code == 404
        assert client.delete(record_url).status_code == 404
        assert client.get("/api/predictions").json()["data"]["total"] == 1

        assert client.cookies.get("hejian_session")
        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200 and logout.json()["data"] is None
        assert client.get("/api/auth/me").json()["data"]["user"] is None
        assert client.get("/api/predictions").status_code == 401

    with factory() as db:
        user = db.scalar(select(User).where(User.email == "field@example.edu"))
        admin = db.scalar(select(User).where(User.email == TEST_ADMIN_EMAIL))
        record = db.scalar(select(Prediction).where(Prediction.owner_key == admin.id))
        assert user.password_hash.startswith("$argon2")
        assert record is not None
        assert db.scalar(select(Prediction).where(Prediction.owner_key == user.id)) is None
        assert len(user.password_hash) > 40
    engine.dispose()


def test_predictions_require_login_and_remain_account_scoped(tmp_path):
    client, factory, engine = make_client(tmp_path)
    with client:
        assert client.post("/api/predictions", json={"source": "simulated"}).status_code == 401
        provision_account(client.app, "transfer@example.edu", "实验成员", "sample-passphrase-9")
        created = client.post("/api/auth/login", json={
            "email": "transfer@example.edu", "password": "sample-passphrase-9",
        })
        assert created.status_code == 200
        first_cookie = client.cookies.get("hejian_session")
        prediction = client.post("/api/predictions", json={"source": "simulated"})
        assert prediction.status_code == 201, prediction.text
        prediction_id = prediction.json()["data"]["id"]

        with factory() as db:
            sessions = db.scalars(select(BrowserSession.token_hash)).all()
            prediction_owner = db.scalar(select(Prediction.owner_key))
            account = db.scalar(select(User).where(User.email == "transfer@example.edu"))
            assert account is not None
            assert len(sessions) == 1
            assert prediction_owner == db.scalar(select(User.id).where(User.email == "transfer@example.edu"))

        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/predictions").status_code == 401
        response = client.post("/api/auth/login", json={
            "email": "transfer@example.edu", "password": "sample-passphrase-9",
        })
        assert response.status_code == 200
        assert client.cookies.get("hejian_session") != first_cookie
        assert client.get("/api/predictions").json()["data"]["total"] == 1
        assert client.get(f"/api/predictions/{prediction_id}").status_code == 200
    engine.dispose()


def test_prediction_history_filters_old_snapshots_and_exports_all_owned_matches(tmp_path):
    client, factory, engine = make_client(tmp_path)
    with client:
        provision_account(client.app, "export@example.edu", "试验用户", "test-export-password")
        assert client.post("/api/auth/login", json={
            "email": "export@example.edu", "password": "test-export-password",
        }).status_code == 200
        payload = {"source": "manual", "features": MANUAL_FEATURES}
        recommendation = client.post("/api/predictions/recommendation", json=payload).json()["data"]
        yield_result = client.post("/api/predictions/yield", json={
            "source": "manual", "features": {key: value for key, value in MANUAL_FEATURES.items() if key != "ph"},
            "crop": "rice", "pesticide_kg_ha": 0,
        }).json()["data"]
        combined = client.post("/api/predictions", json={
            **payload, "crop": "corn", "pesticide_kg_ha": 0.25,
        }).json()["data"]
        period_start = datetime(2026, 11, 20, 16, tzinfo=UTC)
        with factory() as db:
            for result, time in (
                (recommendation, period_start),
                (combined, period_start + timedelta(minutes=5)),
                (yield_result, period_start + timedelta(days=1)),
            ):
                record = db.get(Prediction, result["id"])
                snapshot = {**record.snapshot, "created_at": time.isoformat()}
                if result == combined:
                    snapshot.pop("kind")
                    snapshot.pop("input_crop")
                    snapshot.pop("planting_plan")
                record.snapshot = snapshot
                record.created_at = time.replace(tzinfo=None)
            db.commit()

        period = {"start": "2026-11-21T00:00:00+08:00", "end": "2026-11-22T00:00:00+08:00"}
        page = client.get("/api/predictions", params={**period, "limit": 1}).json()["data"]
        assert page["total"] == 2
        assert [(row["id"], row["kind"]) for row in page["items"]] == [(combined["id"], "combined")]
        second = client.get("/api/predictions", params={**period, "limit": 1, "page": 2}).json()["data"]
        assert [row["id"] for row in second["items"]] == [recommendation["id"]]
        legacy = client.get(f"/api/predictions/{combined['id']}").json()["data"]
        assert legacy["planting_plan"] is None
        assert client.get(f"/api/predictions/{combined['id']}/planting-plan.txt").status_code == 404
        assert client.get("/api/predictions", params={**period, "kind": "yield"}).json()["data"]["total"] == 0
        matches = client.get("/api/predictions", params={**period, "kind": "combined", "source": "manual"})
        assert [row["id"] for row in matches.json()["data"]["items"]] == [combined["id"]]
        assert client.get("/api/predictions", params={"start": period["end"], "end": period["start"]}).status_code == 422
        assert client.get("/api/predictions", params={"start": "2026-11-20T16:00:00"}).status_code == 422

        exported = client.get("/api/predictions/export", params=period)
        assert exported.headers["content-type"] == "text/csv; charset=utf-8"
        assert exported.content.startswith(b"\xef\xbb\xbf")
        rows = list(DictReader(StringIO(exported.content.decode("utf-8-sig"))))
        assert [row["记录编号"] for row in rows] == [combined["id"], recommendation["id"]]
        assert rows[0]["预测时间 (北京时间)"] == "2026-11-21 00:05:00+08:00"
        assert rows[0]["数据来源"] == "手动录入"

        single = client.get("/api/predictions/export", params={"prediction_id": yield_result["id"]})
        row, = DictReader(StringIO(single.content.decode("utf-8-sig")))
        assert row["填报作物代码"] == "rice" and float(row["农药有效成分用量 (kg/ha)"]) == 0
        with TestClient(client.app) as other:
            provision_account(other.app, "unrelated@example.edu", "其他用户", "test-unrelated-password")
            assert other.post("/api/auth/login", json={
                "email": "unrelated@example.edu", "password": "test-unrelated-password",
            }).status_code == 200
            assert other.get("/api/predictions/export", params={"prediction_id": yield_result["id"]}).status_code == 404
            own_export = other.get("/api/predictions/export")
            assert not list(DictReader(StringIO(own_export.content.decode("utf-8-sig"))))
    engine.dispose()


def test_monitor_device_validation_and_authentication_errors(tmp_path):
    client, _factory, engine = make_client(tmp_path)
    with client:
        assert client.get("/api/monitor?mode=hardware&device=outside-farm").status_code == 401
        assert client.get("/api/auth/me").json()["data"]["user"] is None
        assert client.patch("/api/auth/me", json={"nickname": "田间研究员"}).status_code == 401
        assert client.get("/api/predictions?page=1&limit=10").status_code == 401
        login_test_admin(client)
        error = client.get("/api/monitor?mode=hardware&device=outside-farm")
        assert error.status_code == 404
        assert error.json() == {"code": 404, "message": "找不到该设备", "data": None}
        assert client.post("/api/auth/login", json={
            "email": "missing@example.edu", "password": "sample-passphrase-9",
        }).status_code == 404
        bad_password = client.post("/api/auth/users", json={
            "email": "field@example.edu", "nickname": "研究员", "password": "pw-test",
        })
        assert bad_password.status_code == bad_password.json()["code"] == 422
        assert bad_password.json()["data"]["errors"][0]["loc"] == ["body", "password"]
        assert "pw-test" not in bad_password.text
    engine.dispose()
