import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from api_test_support import app_test_lifespan, login_test_admin, make_test_settings

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import DEFAULT_YIELD_MODEL_PATH
from backend.app.main import create_app
from backend.app.yield_model import load_model
from app.services import optimize_service


@pytest.fixture
def client(tmp_path):
    model = load_model(DEFAULT_YIELD_MODEL_PATH)
    crop = model.crops[0]
    ranges = model.info["training_ranges_by_crop"][crop]
    features = {"crop": crop}
    for name, (low, high) in ranges.items():
        features[name] = (low + high) / 2
    settings = make_test_settings(tmp_path)

    def setup(test_app, _factory):
        test_app.state.models = SimpleNamespace(yield_model=model)
    app = create_app()
    app.router.lifespan_context = app_test_lifespan(settings, setup=setup)
    with TestClient(app) as test_client:
        login_test_admin(test_client, settings)
        yield test_client, features, ranges


def test_explain(client):
    test_client, features, _ranges = client
    response = test_client.post("/api/v2/explain", json={"features": features})
    assert response.status_code == 200, response.text
    result = response.json()
    contributions = result["contributions"]
    assert len(contributions) <= 8
    assert [abs(item["shap"]) for item in contributions] == sorted(
        (abs(item["shap"]) for item in contributions), reverse=True,
    )
    assert isinstance(result["base_value"], float)
    assert isinstance(result["prediction"], float)


def test_explain_missing_feature_is_422(client):
    test_client, features, _ranges = client
    features = dict(features)
    features.pop("nitrogen")
    response = test_client.post("/api/v2/explain", json={"features": features})
    assert response.status_code == 422
    assert response.json()["code"] == 422
    assert "nitrogen" in response.json()["message"]


def test_explain_missing_body_is_422_and_names_features(client):
    test_client, _features, _ranges = client
    response = test_client.post("/api/v2/explain")
    assert response.status_code == 422
    assert "features" in response.json()["message"]


def test_optimize_bounds_missing(client):
    test_client, features, _ranges = client
    response = test_client.post(
        "/api/v2/optimize",
        json={"features": features, "controllable": ["nitrogen"]},
    )
    assert response.status_code == 422
    assert response.json()["code"] == 422
    assert "bounds" in response.json()["message"]


def test_optimize_runs(client):
    test_client, features, ranges = client
    low, high = ranges["nitrogen"]
    response = test_client.post(
        "/api/v2/optimize",
        json={
            "features": features,
            "controllable": ["nitrogen"],
            "bounds": {"nitrogen": [0, 1999]},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert isinstance(result["delta_yield"], float)
    assert result["recommendation"]
    assert low <= result["optimized"]["params"]["nitrogen"] <= high
    assert "限制在该作物训练样本常见范围" in result["recommendation"]
    assert "合成演示数据" in result["recommendation"]
    assert set(result) == {"current", "optimized", "delta_yield", "recommendation"}


def test_optimize_rejects_current_value_outside_training_support(client):
    test_client, features, _ranges = client
    features = {**features, "nitrogen": 1999}
    response = test_client.post(
        "/api/v2/optimize",
        json={
            "features": features,
            "controllable": ["nitrogen"],
            "bounds": {"nitrogen": [0, 1999]},
        },
    )
    assert response.status_code == 422
    assert "训练样本常见范围" in response.json()["message"]


def test_optimize_timeout_returns_504(client, monkeypatch):
    test_client, features, ranges = client
    low, high = ranges["nitrogen"]
    monkeypatch.setattr(optimize_service, "OPTIMIZATION_TIMEOUT_SECONDS", 0.001)
    response = test_client.post(
        "/api/v2/optimize",
        json={
            "features": features,
            "controllable": ["nitrogen"],
            "bounds": {"nitrogen": [low, high]},
        },
    )
    assert response.status_code == 504
    assert response.json()["code"] == 504
