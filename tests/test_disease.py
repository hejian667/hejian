import base64
import io
import json
import sys
from pathlib import Path

import pytest
import timm
import torch
from fastapi.testclient import TestClient
from PIL import Image
from api_test_support import app_test_lifespan, login_test_admin, make_test_settings

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import disease_service
from backend.app.main import create_app


@pytest.fixture
def disease_client(tmp_path, monkeypatch):
    classes = ["Tomato___Early_blight", "Tomato___Late_blight", "Tomato___healthy"]
    model = timm.create_model("mobilenetv3_small_100", pretrained=False, num_classes=len(classes))
    model_path = tmp_path / "plant_disease_mnv3.pth"
    classes_path = tmp_path / "classes.json"
    torch.save({
        "model_name": "mobilenetv3_small_100",
        "classes": classes,
        "state_dict": model.state_dict(),
    }, model_path)
    classes_path.write_text(
        json.dumps({str(index): label for index, label in enumerate(classes)}),
        encoding="utf-8",
    )
    monkeypatch.setattr(disease_service, "MODEL_PATH", model_path)
    monkeypatch.setattr(disease_service, "CLASSES_PATH", classes_path)
    monkeypatch.setattr(disease_service, "_MODEL", None)
    monkeypatch.setattr(disease_service, "_CLASSES", None)
    settings = make_test_settings(tmp_path)
    app = create_app()
    app.router.lifespan_context = app_test_lifespan(settings)
    with TestClient(app) as client:
        login_test_admin(client, settings)
        yield client


def _sample_image() -> bytes:
    image = Image.new("RGB", (224, 224))
    pixels = image.load()
    for y in range(224):
        for x in range(224):
            pixels[x, y] = (x % 256, y % 256, (x + y) % 256)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def test_health(disease_client):
    response = disease_client.get("/api/v2/diagnose/health")
    assert response.status_code == 200
    assert response.json()["model_loaded"] is True


def test_missing_model_returns_service_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(disease_service, "MODEL_PATH", tmp_path / "missing.pth")
    monkeypatch.setattr(disease_service, "CLASSES_PATH", tmp_path / "missing-classes.json")
    monkeypatch.setattr(disease_service, "_MODEL", None)
    monkeypatch.setattr(disease_service, "_CLASSES", None)
    settings = make_test_settings(tmp_path)
    app = create_app()
    app.router.lifespan_context = app_test_lifespan(settings)
    with TestClient(app) as client:
        login_test_admin(client, settings)
        response = client.post(
            "/api/v2/diagnose",
            files={"file": ("leaf.jpg", _sample_image(), "image/jpeg")},
        )
    assert response.status_code == 503
    assert "未就绪" in response.json()["message"]


def test_diagnose(disease_client):
    response = disease_client.post(
        "/api/v2/diagnose",
        files={"file": ("leaf.jpg", _sample_image(), "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result) == {"top3", "heatmap_base64", "lesion_ratio", "severity", "prescription"}
    assert len(result["top3"]) == 3
    assert sum(item["prob"] for item in result["top3"]) == pytest.approx(1.0, abs=0.01)
    assert [item["prob"] for item in result["top3"]] == sorted(
        (item["prob"] for item in result["top3"]), reverse=True,
    )
    assert result["severity"] in {"轻", "中", "重"}
    assert 0 <= result["lesion_ratio"] <= 1
    assert base64.b64decode(result["heatmap_base64"], validate=True).startswith(b"\xff\xd8")
    assert result["prescription"]
    assert set(result["prescription"]) == {"answer", "sources", "fallback"}


@pytest.mark.parametrize(
    ("filename", "content", "content_type"),
    [
        ("empty.jpg", b"", "image/jpeg"),
        ("text.txt", b"not an image", "text/plain"),
        ("oversized.jpg", b"x" * (5 * 1024 * 1024 + 1), "image/jpeg"),
    ],
    ids=["empty", "wrong-content-type", "oversized"],
)
def test_upload_validation(disease_client, filename, content, content_type):
    response = disease_client.post(
        "/api/v2/diagnose",
        files={"file": (filename, content, content_type)},
    )
    assert response.status_code == 400


def test_missing_file_is_bad_request(disease_client):
    response = disease_client.post("/api/v2/diagnose")
    assert response.status_code == 400
