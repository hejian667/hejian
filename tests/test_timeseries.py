import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.timeseries import router as timeseries_router
from app.services.timeseries_service import (
    detect_anomaly_details,
    kalman_1d,
    predict_future,
)


def test_kalman_reduces_variance():
    noisy = [20, 35, 14, 33, 16, 34, 15, 32, 17, 36]
    filtered = kalman_1d(noisy)
    assert np.var(filtered) < np.var(noisy)


def test_forecast_insufficient_data():
    assert predict_future([1.0, 2.0, 3.0]) == []


def test_anomaly_rule_trigger():
    result = detect_anomaly_details([
        {"temp": 35, "humidity": 90},
        {"temp": 22, "humidity": 60},
    ])
    assert any(item["source"] == "rule" and item["is_anomaly"] for item in result)


def test_timeseries_api_smoke_with_empty_telemetry():
    app = FastAPI()
    app.include_router(timeseries_router)
    with TestClient(app) as client:
        filtered = client.get("/api/v2/timeseries/filtered?field=temp&limit=200")
        assert filtered.status_code == 200
        assert filtered.json() == {"raw": [], "filtered": []}

        anomaly = client.post("/api/v2/timeseries/anomaly", json={"window": []})
        assert anomaly.status_code == 200
        assert anomaly.json() == []

        forecast = client.get("/api/v2/timeseries/forecast?field=temp&horizon=6")
        assert forecast.status_code == 200
        assert forecast.json() == {"history": [], "forecast": [], "horizon": 6}
