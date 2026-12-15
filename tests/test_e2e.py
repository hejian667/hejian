"""断网条件下验证本地模型与 RAG 接口串联。"""

import base64
import ipaddress
import io
import json
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from fastapi.testclient import TestClient
from PIL import Image
from api_test_support import app_test_lifespan, login_test_admin, make_test_settings

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import disease_service, rag_service
from backend.app.config import DEFAULT_YIELD_MODEL_PATH, Settings
from backend.app.main import create_app
from backend.app.yield_model import load_model


def _encoded_leaf() -> bytes:
    image = Image.new("RGB", (224, 224))
    pixels = image.load()
    for y in range(224):
        for x in range(224):
            pixels[x, y] = (x % 256, y % 256, (x * 3 + y) % 256)
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


@pytest.fixture
def offline_client(tmp_path, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.setattr(disease_service, "_MODEL", None)
    monkeypatch.setattr(disease_service, "_CLASSES", None)
    monkeypatch.setattr(
        rag_service, "_local_llm_answer",
        lambda query, results: f"本地离线回答：{query}",
    )

    # 任何网络连接都令本测试失败。FastAPI TestClient 使用进程内 ASGI 传输。
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    outbound_attempts = []

    def loopback_only_connect(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if not loopback:
            outbound_attempts.append(address)
            pytest.fail(f"断网验收中尝试了外部网络连接：{address}")
        return real_connect(sock, address)

    def loopback_only_connect_ex(sock, address):
        host = address[0] if isinstance(address, tuple) else address
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if not loopback:
            outbound_attempts.append(address)
            pytest.fail(f"断网验收中尝试了外部网络连接：{address}")
        return real_connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback_only_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", loopback_only_connect_ex)

    labels = ["Tomato___Early_blight", "Tomato___Late_blight", "Tomato___healthy"]
    local_model = disease_service.timm.create_model(
        disease_service.MODEL_NAME,
        pretrained=False,
        num_classes=len(labels),
    )
    model_path = tmp_path / "plant_disease_mnv3.pth"
    classes_path = tmp_path / "classes.json"
    torch.save({
        "model_name": disease_service.MODEL_NAME,
        "classes": labels,
        "state_dict": local_model.state_dict(),
    }, model_path)
    classes_path.write_text(
        json.dumps({str(index): label for index, label in enumerate(labels)}),
        encoding="utf-8",
    )
    monkeypatch.setattr(disease_service, "MODEL_PATH", model_path)
    monkeypatch.setattr(disease_service, "CLASSES_PATH", classes_path)

    yield_model = load_model(DEFAULT_YIELD_MODEL_PATH)
    settings = make_test_settings(tmp_path)

    def setup(test_app, _factory):
        test_app.state.settings = settings
        test_app.state.models = SimpleNamespace(yield_model=yield_model)

    app = create_app()
    app.router.lifespan_context = app_test_lifespan(settings, setup=setup)
    with TestClient(app) as client:
        login_test_admin(client, settings)
        yield client, yield_model, _encoded_leaf(), outbound_attempts


def test_offline_demo_chain_has_no_outbound_requests(offline_client):
    client, model, image, outbound_attempts = offline_client
    crop = model.crops[0]
    ranges = model.info["training_ranges_by_crop"][crop]
    features = {
        "crop": crop,
        **{name: (low + high) / 2 for name, (low, high) in ranges.items()},
    }

    diagnosis = client.post(
        "/api/v2/diagnose",
        files={"file": ("leaf.jpg", image, "image/jpeg")},
    )
    assert diagnosis.status_code == 200, diagnosis.text
    diagnosis_result = diagnosis.json()
    assert len(diagnosis_result["top3"]) == 3
    assert diagnosis_result["prescription"]
    assert diagnosis_result["prescription"]["sources"]

    explanation = client.post("/api/v2/explain", json={"features": features})
    assert explanation.status_code == 200, explanation.text
    assert explanation.json()["contributions"]

    lower, upper = ranges["nitrogen"]
    optimization = client.post("/api/v2/optimize", json={
        "features": features,
        "controllable": ["nitrogen"],
        "bounds": {"nitrogen": [lower, upper]},
    })
    assert optimization.status_code == 200, optimization.text
    assert isinstance(optimization.json()["delta_yield"], float)

    retrieval = client.post("/api/v2/rag/search", json={
        "query": "叶子发黄起黑斑",
        "top_k": 5,
    })
    assert retrieval.status_code == 200, retrieval.text
    assert retrieval.json()
    assert any("早疫" in entry["title"] for entry in retrieval.json())
    answer = client.post("/api/v2/rag/answer", json={"query": "叶子发黄起黑斑"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["fallback"] is False
    assert answer.json()["answer"].startswith("本地离线回答：")
    assert outbound_attempts == []
