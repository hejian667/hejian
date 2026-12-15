import json
import sqlite3
from csv import DictReader
from datetime import UTC, datetime, timedelta
from io import StringIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from backend.app import main
from backend.app.config import Settings
from backend.app.database import Plot, Prediction, open_database
from backend.app.plots import plot_at_sample


@pytest.fixture
def client(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None, runtime_dir=tmp_path, devices="esp32-01,esp32-02",
        admin_email="admin@example.edu", admin_password="plots-admin-passphrase",
    )
    monkeypatch.setattr(main, "Settings", lambda: settings)
    with TestClient(main.create_app()) as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@example.edu", "password": "plots-admin-passphrase",
        })
        assert login.status_code == 200, login.text
        yield client


def register(client, username):
    email = f"{username}@example.edu"
    password = "test-password-123"
    admin = TestClient(client.app)
    try:
        login = admin.post("/api/auth/login", json={
            "email": "admin@example.edu", "password": "plots-admin-passphrase",
        })
        assert login.status_code == 200, login.text
        created = admin.post("/api/auth/users", json={
            "email": email, "nickname": username, "password": password,
        })
        assert created.status_code == 201, created.text
        signed_in = client.post("/api/auth/login", json={"email": email, "password": password})
        assert signed_in.status_code == 200, signed_in.text
    finally:
        admin.post("/api/auth/logout")
        admin.close()


def create_plot(client, name, device=None):
    response = client.post("/api/plots", json={
        "name": name, "kind": "greenhouse", "mode": "hardware" if device else "simulated", "device_id": device,
    })
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_simulated_plot_switch_prediction_export_and_archive(client):
    first = client.get("/api/plots").json()["data"]["items"][0]
    second = create_plot(client, "东区温室")
    first_id, second_id = first["id"], second["id"]
    now = datetime.now(UTC)
    start = (now - timedelta(minutes=2)).isoformat()
    end = (now + timedelta(minutes=1)).isoformat()
    feature_rows = []
    for plot_id in (first_id, second_id):
        params = {"plot_id": plot_id, "start": start, "end": now.isoformat()}
        readings = client.get("/api/telemetry", params=params).json()["data"]
        alarms = client.get("/api/alerts", params=params).json()["data"]
        assert readings["plot_id"] == alarms["plot_id"] == plot_id
        assert readings["source"] == "simulated" and readings["items"]
        assert alarms["items"]
        reading = readings["items"][0]
        feature_rows.append((readings["device_id"], reading))
        with client.websocket_connect(f"/api/monitor/stream?plot_id={plot_id}&mode=auto&scenario=heat") as ws:
            monitor = ws.receive_json()["data"]
            assert monitor["plot_id"] == plot_id and monitor["device_id"] == readings["device_id"]
            assert monitor["alerts"][0]["metric"] == "temperature"
        response = client.post("/api/predictions/recommendation", json={
            "source": "simulated", "sampled_at": reading["sampled_at"], "plot_id": plot_id,
        })
        assert response.status_code == 201, response.text
        prediction = response.json()["data"]
        assert prediction["plot_id"] == plot_id
        assert prediction["features"] == {key: value for key, value in reading.items() if key != "sampled_at"}

    assert feature_rows[0][0] != feature_rows[1][0]
    assert feature_rows[0][1]["sampled_at"] == feature_rows[1][1]["sampled_at"]
    assert feature_rows[0][1] != feature_rows[1][1]
    assert client.get("/api/predictions").json()["data"]["total"] == 2
    assert client.get("/api/predictions", params={"plot_id": first_id}).json()["data"]["total"] == 1
    report = client.get(f"/api/plots/{second_id}/stats", params={"start": start, "end": end}).json()["data"]
    assert report["prediction_count"] == 1 and report["sample_count"] > report["alert_sample_count"] > 0

    # The authenticated account keeps its own plots and predictions.
    assert client.delete(f"/api/plots/{second_id}").json()["data"]["archived_at"]
    assert client.get("/api/monitor", params={"plot_id": second_id}).status_code == 404
    assert client.get("/api/plots").json()["data"]["items"][1]["archived_at"]
    csv = client.get("/api/predictions/export", params={"plot_id": second_id})
    row, = DictReader(StringIO(csv.content.decode("utf-8-sig")))
    assert row["地块"] == "东区温室" and row["地块编号"] == second_id


def test_plot_authorization_applies_to_records_stream_and_assistant(client):
    register(client, "account-one")
    plot = create_plot(client, "甲方温室")
    plot_id = plot["id"]
    turn = client.get("/api/assistant/field", params={"source": "auto", "plot_id": plot_id})
    assert turn.json()["data"]["plot_name"] == plot["name"]
    other = TestClient(client.app)
    try:
        register(other, "account-two")
        for endpoint in (
            f"/api/plots/{plot_id}", f"/api/plots/{plot_id}/stats", f"/api/monitor?plot_id={plot_id}",
            f"/api/telemetry?plot_id={plot_id}", f"/api/alerts?plot_id={plot_id}", f"/api/simulation?plot_id={plot_id}",
            f"/api/predictions?plot_id={plot_id}", f"/api/predictions/export?plot_id={plot_id}",
            f"/api/assistant/field?source=simulated&plot_id={plot_id}",
        ):
            assert other.get(endpoint).status_code == 404, endpoint
        assert other.delete(f"/api/plots/{plot_id}").status_code == 404
        assert other.post("/api/predictions", json={"source": "simulated", "plot_id": plot_id}).status_code == 404
        with pytest.raises(WebSocketDisconnect) as error:
            with other.websocket_connect(f"/api/monitor/stream?plot_id={plot_id}"):
                pass
        assert error.value.code == 1008
    finally:
        other.close()


def test_device_binding_tracks_the_plot_at_sample_time(client):
    register(client, "device-manager")
    plot = create_plot(client, "硬件温室", "esp32-01")
    original_id = plot["id"]
    payload = {"name": "同一设备", "kind": "field", "mode": "hardware", "device_id": "esp32-01"}
    assert client.post("/api/plots", json=payload).status_code == 409
    assert client.post("/api/plots", json={**payload, "device_id": "unknown"}).status_code == 404
    assert client.get("/api/monitor", params={"plot_id": original_id, "device": "esp32-02"}).status_code == 422
    monitor = client.get("/api/monitor", params={"plot_id": original_id}).json()["data"]
    assert monitor["plot_id"] == original_id and monitor["fallback_reason"] == "unconfigured"
    during_first = datetime.now(UTC)
    with client.websocket_connect(f"/api/monitor/stream?plot_id={original_id}") as ws:
        assert ws.receive_json()["data"]["plot_id"] == original_id
        assert client.put(f"/api/plots/{original_id}", json={
            "name": "改为模拟", "kind": "greenhouse", "mode": "simulated",
        }).json()["data"]["has_hardware_history"]
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
        assert error.value.code == 1008
    replacement = create_plot(client, "接管设备", "esp32-01")

    with client.app.state.db() as db:
        assert plot_at_sample(db, "esp32-01", during_first - timedelta(days=1)) is None
        assert plot_at_sample(db, "esp32-01", during_first) == original_id
        assert plot_at_sample(db, "esp32-01", datetime.now(UTC)) == replacement["id"]


def test_existing_sqlite_predictions_gain_plot_after_upgrade(tmp_path):
    old_db = tmp_path / "hejian.db"
    snapshot = {"source": "manual", "features": {"ph": 6.4}}
    with sqlite3.connect(old_db) as connection:
        connection.execute("""
            CREATE TABLE predictions (
                id VARCHAR(32) PRIMARY KEY, owner_key VARCHAR(64), source VARCHAR(12), created_at DATETIME, snapshot JSON
            )
        """)
        connection.executemany("INSERT INTO predictions VALUES (?, ?, ?, ?, ?)", [
            ("a" * 32, "guest-1", "manual", "2026-01-01", json.dumps(snapshot)),
            ("b" * 32, "account-1", "manual", "2026-01-02", json.dumps(snapshot)),
        ])
    connection.close()
    settings = Settings(_env_file=None, runtime_dir=tmp_path)
    for _ in range(2):
        engine, factory = open_database(settings)
        try:
            with factory() as db:
                records = db.execute(select(Prediction, Plot).join(Plot)).all()
                assert len(records) == 2
                assert all(record.owner_key == plot.owner_key and record.snapshot == snapshot for record, plot in records)
                assert len({plot.id for _, plot in records}) == 2
        finally:
            engine.dispose()
