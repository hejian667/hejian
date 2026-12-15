import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app import telemetry as service
from backend.app.config import Settings
from backend.app.database import open_database
from backend.app.main import create_app, initialize_admin
from backend.app.schemas import MqttPacket, Reading
from api_test_support import login_test_admin, make_test_settings


class DemoClock(datetime):
    current = datetime(2026, 11, 20, 1, 1, tzinfo=UTC)

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz)


def test_influx_write_preserves_sample_timestamp(monkeypatch):
    settings = Settings(_env_file=None, influx_url="http://localhost:8086", influx_token="test-only")
    store = service.InfluxStore(settings)
    lines = []
    monkeypatch.setattr(store.writer, "write", lambda *, bucket, record: lines.append(record.to_line_protocol()))
    packet = MqttPacket.model_validate({
        "device_id": "esp32-01",
        "sampled_at": "2026-11-20T01:18:44.002Z",
        "values": {
            "temperature": 36, "humidity": 72, "ph": 6.4, "nitrogen": 82,
            "phosphorus": 48, "potassium": 160,
        },
    })
    try:
        store.write(packet)
        assert lines[0].rsplit(" ", maxsplit=1)[1] == "1795137524002000000"
        assert 'source="hardware"' in lines[0]
        assert 'alerts="[{\\"metric\\":\\"temperature\\",\\"direction\\":\\"high\\",\\"value\\":36.0,\\"limit\\":35.0}]"' in lines[0]
    finally:
        store.close()


@asynccontextmanager
async def run_telemetry(app, settings):
    engine, factory = open_database(settings)
    app.state.db = factory
    app.state.settings = settings
    initialize_admin(factory, settings)
    telemetry = service.Telemetry(settings)
    telemetry.start()
    app.state.telemetry = telemetry
    try:
        yield
    finally:
        telemetry.close()
        engine.dispose()


def test_simulated_socket_requires_no_mqtt_or_influx(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "datetime", DemoClock)
    app = create_app()
    settings = make_test_settings(
        tmp_path, mqtt_host="", influx_url="", influx_token="", alert_thresholds={},
    )
    app.router.lifespan_context = lambda app: run_telemetry(app, settings)
    with TestClient(app) as client:
        login_test_admin(client, settings)
        with client.websocket_connect("/api/monitor/stream") as socket:
            envelope = socket.receive_json()
            assert envelope == client.get("/api/monitor").json()
            snapshot = envelope["data"]
            assert snapshot["mode"] == "simulated"
            assert snapshot["device_id"] == "demo-field"
            assert snapshot["fallback_reason"] == "unconfigured"
            assert snapshot["devices"] == [
                {"device_id": "esp32-01", "online": False, "last_sampled_at": None},
            ]
            assert len(snapshot["series"]) == 61
            assert snapshot["alerts"] == [
                {"metric": "temperature", "direction": "high", "value": 38.0, "limit": 35.0},
            ]
        simulation = client.get("/api/simulation?count=2").json()["data"]
        assert simulation["items"] == snapshot["recent"][:2]
        assert simulation["source"] == "simulated"
        end = DemoClock.current
        params = {"start": end - timedelta(seconds=10), "end": end}
        history = client.get("/api/telemetry", params=params).json()["data"]
        assert history["fallback_reason"] == "unconfigured"
        assert history["items"] == snapshot["recent"][1:3]
        alerts = client.get("/api/alerts", params={"mode": "simulated", **params}).json()["data"]
        assert alerts["source"] == "simulated"
        assert alerts["items"][0]["sampled_at"] == snapshot["recent"][1]["sampled_at"]
        assert alerts["items"][0]["alerts"] == snapshot["alerts"]
        assert client.get("/api/telemetry?mode=hardware").status_code == 503
        assert client.get("/api/telemetry?limit=0").status_code == 422
        assert client.get("/api/telemetry", params={"start": end, "end": end}).status_code == 422
        assert client.get("/api/alerts", params={"start": "2026-11-20T01:00:00"}).status_code == 422
        assert client.get("/api/simulation?count=1001").status_code == 422


def test_simulated_monitor_scenarios_trigger_and_clear_alerts(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "datetime", DemoClock)
    app = create_app()
    settings = make_test_settings(tmp_path)
    app.router.lifespan_context = lambda app: run_telemetry(app, settings)

    with TestClient(app) as client:
        login_test_admin(client, settings)
        for scenario, high in [("heat", True), ("normal", False)]:
            query = f"?mode=simulated&scenario={scenario}&hours=1"
            with client.websocket_connect("/api/monitor/stream" + query) as socket:
                snapshot = socket.receive_json()["data"]
            assert snapshot == client.get("/api/monitor" + query).json()["data"]
            assert snapshot["mode"] == "simulated"
            assert snapshot["fallback_reason"] is None
            assert snapshot["latest"] == snapshot["recent"][0] == snapshot["series"][-1]
            assert snapshot["devices"] == [{
                "device_id": "demo-field", "online": True, "last_sampled_at": snapshot["latest"]["sampled_at"],
            }]
            alerts = snapshot["alerts"]
            if high:
                assert alerts == [{"metric": "temperature", "direction": "high", "value": 38.0, "limit": 35.0}]
            else:
                assert alerts == []
        assert client.get("/api/monitor?mode=simulated&scenario=unknown").status_code == 422


def test_socket_promotes_only_persisted_fresh_samples_and_falls_back_on_timeout(monkeypatch, tmp_path):
    class MemoryStore:
        def __init__(self, _settings):
            self.packets = []
            self.fail_writes = False

        def write(self, packet):
            if self.fail_writes:
                raise OSError("储存暂时中断")
            self.packets.append(packet)

        def recent(self, device):
            packets = [packet for packet in self.packets if packet.device_id == device]
            return [
                Reading(sampled_at=packet.sampled_at, **packet.values.model_dump())
                for packet in sorted(packets, key=lambda entry: entry.sampled_at, reverse=True)
            ][:5]

        def series(self, device, _hours):
            return self.recent(device)[::-1]

        def close(self):
            pass

    monkeypatch.setattr(service, "InfluxStore", MemoryStore)
    monkeypatch.setattr(service.MqttIngestor, "start", lambda self: self.connected.set())
    monkeypatch.setattr(service, "datetime", DemoClock)
    monkeypatch.setattr(service, "time", lambda: 4.95)  # 测试仍定期检查超时，缩短等待。
    now = DemoClock.current
    settings = make_test_settings(
        tmp_path,
        mqtt_host="localhost", mqtt_username="test-relay",
        mqtt_password="relay-test-password-only", mqtt_device_password="device-test-password-only",
        emqx_dashboard_password="dashboard-test-password-only",
        emqx_node_cookie="isolated-local-test-node-cookie-123",
        influx_url="http://localhost:8086", influx_token="test-only",
        devices="esp32-01,esp32-02", stale_seconds=15, alert_thresholds={"temperature": [5, 32]},
    )
    app = create_app()
    app.router.lifespan_context = lambda app: run_telemetry(app, settings)
    values = dict(temperature=34.0, humidity=72.0, ph=5.2, nitrogen=82, phosphorus=48, potassium=160)

    with TestClient(app) as client:
        login_test_admin(client, settings)
        telemetry = app.state.telemetry

        def deliver(sampled_at, readings=values, device="esp32-01"):
            payload = {"device_id": device, "sampled_at": sampled_at.isoformat(), "values": readings}
            message = SimpleNamespace(
                topic=f"hejian/devices/{device}/telemetry", qos=1, payload=json.dumps(payload).encode(),
            )
            telemetry.ingestor._on_message(None, None, message)

        with client.websocket_connect("/api/monitor/stream?mode=auto&device=esp32-01") as socket:
            initial = socket.receive_json()["data"]
            assert initial["fallback_reason"] == "offline" and initial["broker_connected"]
            assert [device["online"] for device in initial["devices"]] == [False, False]
            deliver(now, {**values, "humidity": 101})
            telemetry.store.fail_writes = True
            deliver(now)
            telemetry.store.fail_writes = False
            deliver(now - timedelta(minutes=2))
            assert len(telemetry.store.packets) == 1
            assert client.get("/api/monitor").json()["data"]["mode"] == "simulated"
            delayed = socket.receive_json()["data"]
            assert delayed["mode"] == "simulated"
            assert delayed["devices"][0]["last_sampled_at"]
            assert not delayed["devices"][0]["online"]

            deliver(now.astimezone(timezone(timedelta(hours=8))))
            live = socket.receive_json()["data"]
            assert live["mode"] == "hardware" and live["status"] == "live"
            assert live["latest"]["sampled_at"] == now.isoformat().replace("+00:00", "Z")
            assert live["alerts"] == [
                {"metric": "temperature", "direction": "high", "value": 34.0, "limit": 32.0},
                {"metric": "ph", "direction": "low", "value": 5.2, "limit": 5.5},
            ]
            assert len(telemetry.store.packets) == 2
            assert [device["online"] for device in live["devices"]] == [True, False]

            deliver(now, device="esp32-02")
            updated_devices = socket.receive_json()["data"]
            assert updated_devices["latest"] == live["latest"]
            assert [device["online"] for device in updated_devices["devices"]] == [True, True]

            monkeypatch.setattr(DemoClock, "current", now + timedelta(seconds=16))
            expired = socket.receive_json()["data"]
            assert expired["mode"] == "simulated" and expired["fallback_reason"] == "offline"
            assert [device["online"] for device in expired["devices"]] == [False, False]
            deliver(DemoClock.current, {**values, "temperature": 32.0, "ph": 5.5})
            recovered = socket.receive_json()["data"]
            assert recovered["device_id"] == "esp32-01"
            assert recovered["alerts"] == []
