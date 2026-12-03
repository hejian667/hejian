from datetime import UTC, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.app import main
from backend.app.config import Settings
from backend.app.schemas import Reading


def test_packaged_kaggle_model_handles_manual_hardware_and_simulated_inputs(monkeypatch, tmp_path):
    # 使用与部署相同的应用启动和模型加载，硬件读取替换为可设定的时序采样。
    settings = Settings(
        _env_file=None, runtime_dir=tmp_path, frontend_dir=tmp_path / "frontend",
        database_url="", model_csv=None, mqtt_host="", influx_url="",
    )
    monkeypatch.setattr(main, "Settings", lambda: settings)
    sample = {
        "nitrogen": 24, "phosphorus": 130, "potassium": 200,
        "temperature": 22, "humidity": 92, "ph": 6.0,
    }
    sampled_at = datetime.now(UTC)

    class TestTelemetry:
        connected = True

        def __init__(self, _settings, _resolve_plot=None):
            self.store = self
            self.reading = Reading(sampled_at=sampled_at, **sample)
            self.pinned_reading = self.reading

        def start(self):
            pass

        def close(self):
            pass

        def recent(self, device, count):
            assert device == "esp32-01" and count == 1
            return [self.reading]

        def is_fresh(self, reading):
            return datetime.now(UTC) - reading.sampled_at < timedelta(seconds=90)

        def readings(self, device, start, end, limit):
            assert device == "esp32-01" and limit == 1
            return [self.pinned_reading] if start <= self.pinned_reading.sampled_at < end else []

    monkeypatch.setattr(main, "Telemetry", TestTelemetry)
    app = main.create_app()
    with TestClient(app) as client:
        model = client.get("/api/model").json()["data"]
        assert model["data_origin"] == "kaggle"
        assert model["feature_order"] == ["N", "P", "K", "temperature", "humidity", "ph", "rainfall"]
        assert (len(model["crops"]), model["training_rows"], model["validation_rows"]) == (22, 1760, 440)
        assert model["accuracy"] == 438 / 440 and len(model["dataset_sha256"]) == 64
        assert model["yield_cross_validation"]["folds"] == 5

        manual = {"source": "manual", "features": sample, "pesticide_kg_ha": 0.2}
        hardware = {"source": "hardware", "device_id": "esp32-01", "pesticide_kg_ha": 0.2}
        assert client.post("/api/predictions", json=manual).status_code == 422
        assert client.post("/api/predictions", json={**manual, "features": {**sample, "rainfall": -1}}).status_code == 422
        assert client.post("/api/predictions", json=hardware).status_code == 422

        manual["features"] = {**sample, "rainfall": 110}
        manual_response = client.post("/api/predictions", json=manual)
        assert manual_response.status_code == 201, manual_response.text
        recommended = manual_response.json()["data"]
        assert recommended["recommendations"][0]["crop"] == "apple"
        assert recommended["yield_crop"] is None and recommended["yield_kg_ha"] is None
        assert recommended["planting_plan"]["crop"] == "apple"
        legacy = client.post("/api/predictions", json={"source": "manual", "features": manual["features"]})
        assert legacy.status_code == 201
        assert legacy.json()["data"]["recommendations"] == recommended["recommendations"]
        assert legacy.json()["data"]["yield_kg_ha"] is None

        only_recommend = client.post("/api/predictions/recommendation", json={
            "source": "manual", "features": manual["features"],
        })
        assert only_recommend.status_code == 201, only_recommend.text
        assert only_recommend.json()["data"]["kind"] == "recommendation"
        assert only_recommend.json()["data"]["recommendations"] == recommended["recommendations"]
        assert only_recommend.json()["data"]["optimization_advice"]
        assert only_recommend.json()["data"]["planting_plan"] == recommended["planting_plan"]

        only_yield = client.post("/api/predictions/yield", json={
            "source": "manual", "crop": "rice", "pesticide_kg_ha": 0,
            "features": {key: value for key, value in manual["features"].items() if key != "ph"},
        })
        assert only_yield.status_code == 201, only_yield.text
        assert only_yield.json()["data"]["kind"] == "yield"
        assert only_yield.json()["data"]["recommendations"] == []
        yield_result = only_yield.json()["data"]
        assert yield_result["yield_kg_ha"] > 0 and yield_result["planting_plan"] is None
        assert client.get(f"/api/predictions/{yield_result['id']}/planting-plan.txt").status_code == 404

        # 设备自带雨量或手动补全均得到相同输入及推荐，且保存实际值。
        supplemented = client.post("/api/predictions", json={**hardware, "rainfall": 110})
        assert supplemented.status_code == 201, supplemented.text
        app.state.telemetry.reading = Reading(sampled_at=sampled_at, **sample, rainfall=110)
        automatic = client.post("/api/predictions", json={
            **hardware, "crop": "rice", "pesticide_kg_ha": 0,
        })
        assert automatic.status_code == 201, automatic.text
        for result in (supplemented.json()["data"], automatic.json()["data"]):
            assert result["features"] == recommended["features"]
            assert result["recommendations"] == recommended["recommendations"]
            assert result["planting_plan"] == recommended["planting_plan"]
            assert result["sampled_at"] == sampled_at.isoformat().replace("+00:00", "Z")
        result = automatic.json()["data"]
        assert result["yield_kg_ha"] > 0
        assert result["pesticide_kg_ha"] == 0
        assert result["yield_r2_cv"] == model["yield_r2_cv"]
        assert result["yield_rmse_cv_kg_ha"] == model["yield_rmse_cv_kg_ha"]
        assert result["optimization_advice"]
        detail_path = f"/api/predictions/{result['id']}"
        assert client.get(detail_path).json()["data"]["planting_plan"] == result["planting_plan"]
        export_url = f"{detail_path}/planting-plan.txt"
        exported = client.get(export_url)
        assert exported.status_code == 200 and exported.headers["content-type"] == "text/plain; charset=utf-8"
        assert exported.headers["content-disposition"].startswith("attachment;")
        text = exported.content.decode("utf-8-sig")
        assert text.startswith("禾见｜苹果全周期种植方案")
        for term in ("硬件采集", "esp32-01", "苗木定植窗口", "膨大", "灌溉", "预防", "采收建议", "参考资料"):
            assert term in text
        # 第二个客户端共享应用但使用独立 Cookie，避免重跑应用生命周期。
        other = TestClient(app)
        try:
            assert other.get(export_url).status_code == 404
        finally:
            other.close()

        zero = client.post("/api/predictions", json={**hardware, "rainfall": 0})
        assert zero.status_code == 201 and zero.json()["data"]["features"]["rainfall"] == 0

        yield_from_hardware = client.post("/api/predictions/yield", json={
            **hardware, "crop": "rice", "pesticide_kg_ha": 0,
        })
        assert yield_from_hardware.status_code == 201, yield_from_hardware.text
        assert yield_from_hardware.json()["data"]["yield_kg_ha"] == only_yield.json()["data"]["yield_kg_ha"]
        assert yield_from_hardware.json()["data"]["source"] == "hardware"
        app.state.telemetry.reading = app.state.telemetry.reading.model_copy(
            update={"sampled_at": sampled_at - timedelta(minutes=10)}
        )
        assert client.post("/api/predictions", json=hardware).status_code == 409

        demo = client.post("/api/predictions", json={"source": "simulated"})
        assert demo.status_code == 201 and demo.json()["data"]["model_data"] == "kaggle"
        assert demo.json()["data"]["features"]["rainfall"] > 0
        assert demo.json()["data"]["planting_plan"]["crop"] == demo.json()["data"]["recommendations"][0]["crop"]
        saved = client.get("/api/predictions?source=hardware").json()["data"]
        assert saved["total"] == 4
        assert zero.json()["data"] in saved["items"]

        # 在表单填充后设备已上报新值，提交时仍可使用先前选中的采样。
        app.state.telemetry.reading = Reading(sampled_at=sampled_at + timedelta(seconds=1), **{**sample, "ph": 7.2})
        pinned = {
            "source": "hardware", "device_id": "esp32-01", "rainfall": 0,
            "sampled_at": sampled_at.astimezone(timezone(timedelta(hours=8))).isoformat(),
        }
        preview_prediction = client.post("/api/predictions/recommendation", json=pinned)
        assert preview_prediction.status_code == 201, preview_prediction.text
        snapshot = preview_prediction.json()["data"]
        assert snapshot["features"]["ph"] == sample["ph"]
        assert snapshot["features"]["rainfall"] == 0 and snapshot["source"] == "hardware"
        assert snapshot["sampled_at"] == sampled_at.isoformat().replace("+00:00", "Z")
        expired = client.post("/api/predictions/recommendation", json={
            **pinned, "sampled_at": (sampled_at - timedelta(minutes=5)).isoformat(),
        })
        assert expired.status_code == 409
        assert result in saved["items"]
