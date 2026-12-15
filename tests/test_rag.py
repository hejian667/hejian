import hashlib
import json
import socket
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from api_test_support import app_test_lifespan, login_test_admin, make_test_settings

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import rag_service
from backend.app.agricultural_knowledge import load_agricultural_knowledge
from backend.app.config import Settings
from backend.app.main import create_app


@pytest.fixture
def client(tmp_path):
    settings = make_test_settings(tmp_path)
    app = create_app()
    app.router.lifespan_context = app_test_lifespan(settings)
    with TestClient(app) as test_client:
        login_test_admin(test_client, settings)
        yield test_client


def test_search_recall():
    entries = load_agricultural_knowledge()
    if not any(("早疫" in item.item.title or "叶霉" in item.item.title) for item in entries):
        pytest.skip("本地知识库没有早疫病或叶霉条目，跳过领域召回断言")

    results = rag_service.retrieve("叶子发黄起黑斑", top_k=5)
    assert len(results) <= 5
    assert any(("早疫" in item["title"] or "叶霉" in item["title"]) for item in results)
    assert all(set(item) == {"id", "title", "content", "score", "source"} for item in results)


def test_cached_embedding_loads_without_network(monkeypatch):
    monkeypatch.setattr(rag_service, "_EMBEDDING_MODEL", None)

    def forbidden_network(*_args, **_kwargs):
        raise AssertionError("检索不应访问网络")

    monkeypatch.setattr(socket.socket, "connect", forbidden_network)
    monkeypatch.setattr(socket, "create_connection", forbidden_network)
    results = rag_service.retrieve("叶子发黄起黑斑", top_k=5)
    assert any("早疫" in result["title"] for result in results)


def test_local_generation_receives_knowledge_and_is_flagged(monkeypatch):
    calls = []
    monkeypatch.setattr(rag_service, "retrieve", lambda _query, top_k=5: [{
        "id": "tomato-early-blight", "title": "番茄早疫病识别与预防",
        "content": "番茄早疫病叶部病斑可逐渐扩展并出现同心轮纹。",
        "score": 0.03, "source": "both",
    }])
    monkeypatch.setattr(
        rag_service.local_llm_service,
        "generate",
        lambda prompt, **kwargs: calls.append((prompt, kwargs)) or "1",
    )
    result = rag_service.answer("番茄叶片病斑怎么处理")
    assert result["fallback"] is False
    assert result["answer"] == "番茄早疫病叶部病斑可逐渐扩展并出现同心轮纹。"
    assert "番茄早疫病识别与预防" in calls[0][0]
    assert calls[0][1]["max_new_tokens"] > 0


def test_fallback_when_local_model_is_unavailable(monkeypatch):
    monkeypatch.setattr(rag_service, "retrieve", lambda _query, top_k=5: [{
        "id": "local-doc", "title": "本地条目", "content": "本地内容",
        "score": 0.03, "source": "both",
    }])
    def unavailable(_prompt, **_kwargs):
        raise RuntimeError("本地模型未安装")
    monkeypatch.setattr(rag_service.local_llm_service, "generate", unavailable)
    result = rag_service.answer("测试问题")
    assert result["fallback"] is True
    assert result["answer"].startswith("【检索结果】")


def test_backward_compat(client):
    snapshot = json.loads(
        (Path(__file__).parent / "fixtures" / "knowledge_api.snapshot.json").read_text(encoding="utf-8")
    )
    response = client.get("/api/knowledge")
    assert response.status_code == 200
    payload = response.json()
    normalized = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(normalized).hexdigest() == snapshot["empty_response_sha256"]
    assert len(payload["data"]["items"]) == snapshot["entry_count"]
    assert set(payload) == set(snapshot["envelope_fields"])
    results = client.get("/api/knowledge", params={"q": "叶子发黄起黑斑"}).json()
    assert results["data"]["items"]
    for item in results["data"]["items"]:
        assert set(item) == set(snapshot["entry_fields"])
        for source in item["sources"]:
            assert set(source) == set(snapshot["source_fields"])
    assert client.get(
        "/api/knowledge", params={"q": "火星上的停车位"},
    ).json()["data"]["items"] == []
    assert client.get("/api/knowledge", params={"q": "水" * 161}).status_code == 422


def test_v2_rag_search_api(client):
    response = client.post("/api/v2/rag/search", json={"query": "水稻灌溉", "top_k": 3})
    assert response.status_code == 200, response.text
    assert len(response.json()) <= 3


def test_v2_rag_answer_api(client, monkeypatch):
    monkeypatch.setattr(rag_service, "retrieve", lambda _query, top_k=5: [{
        "id": "local-doc", "title": "本地条目", "content": "按资料巡查。",
        "score": 0.03, "source": "both",
    }])
    monkeypatch.setattr(
        rag_service.local_llm_service, "generate", lambda _prompt, **_kwargs: "1",
    )
    response = client.post("/api/v2/rag/answer", json={"query": "叶子发黄起黑斑"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result) == {"answer", "sources", "fallback"}
    assert result["fallback"] is False
    assert result["answer"] == "按资料巡查。"


def test_v2_answer_local_model_failure_is_200(client, monkeypatch):
    def unavailable(_prompt, **_kwargs):
        raise RuntimeError("local model unavailable")
    monkeypatch.setattr(rag_service.local_llm_service, "generate", unavailable)
    response = client.post("/api/v2/rag/answer", json={"query": "番茄早疫病"})
    assert response.status_code == 200
    assert response.json()["fallback"] is True


def test_default_local_llm_settings(monkeypatch):
    for name in ("LOCAL_LLM_DEVICE", "LOCAL_LLM_MODEL_PATH"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.local_llm_device == "GPU"
    assert settings.local_llm_model_path.name == "qwen3.5-0.8b-int4-ov"
