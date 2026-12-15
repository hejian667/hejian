"""验证本地农业问答、图文记录隔离、采样来源和上传限制。"""

import base64
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from backend.app.assistant_model import SAMPLE_DIAGNOSIS, AgricultureAssistant, AssistantExchange
from backend.app.assistant_protocols import endpoint_url
from backend.app.assistant_routes import MAX_REQUEST_BYTES
from backend.app.assistant_transport import PublicEndpointError, PublicModelTransport
from backend.app.config import Settings
from backend.app.database import AssistantConnection, User, open_database
from backend.app.main import create_app, initialize_admin
from backend.app.schemas import Reading


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    from app.services import disease_service, rag_service

    monkeypatch.setattr(
        rag_service, "_local_llm_answer",
        lambda query, _results: f"本地回答：{query}",
    )
    monkeypatch.setattr(disease_service, "diagnose", lambda _photo: {
        "top3": [
            {"label": "Tomato___Early_blight", "prob": 0.70},
            {"label": "Tomato___Late_blight", "prob": 0.20},
            {"label": "Tomato___healthy", "prob": 0.10},
        ],
        "heatmap_base64": "aGVhdG1hcA==",
        "lesion_ratio": 0.12,
        "severity": "中",
        "prescription": None,
    })

    def client(**options):
        transport = options.pop("transport", None)
        options.setdefault("admin_email", "admin@example.test")
        options.setdefault("admin_password", "assistant-admin-passphrase")
        settings = Settings(_env_file=None, runtime_dir=tmp_path, database_url="", cookie_secure=False, **options)
        app = create_app()

        @asynccontextmanager
        async def assistant_lifespan(app):
            engine, app.state.db = open_database(settings)
            initialize_admin(app.state.db, settings)
            app.state.settings = settings
            app.state.telemetry = SimpleNamespace(store=None, connected=False)
            try:
                yield
            finally:
                engine.dispose()

        app.router.lifespan_context = assistant_lifespan
        return TestClient(app)

    return client


def register(client, account):
    email = f"{account}@example.test"
    password = "testing-password-only"
    admin = TestClient(client.app)
    try:
        login = admin.post("/api/auth/login", json={
            "email": "admin@example.test", "password": "assistant-admin-passphrase",
        })
        assert login.status_code == 200, login.text
        reply = admin.post("/api/auth/users", json={
            "email": email, "nickname": account, "password": password,
        })
        assert reply.status_code == 201, reply.text
        signed_in = client.post("/api/auth/login", json={"email": email, "password": password})
        assert signed_in.status_code == 200, signed_in.text
    finally:
        admin.post("/api/auth/logout")
        admin.close()


def send(client, **data):
    reply = client.post("/api/assistant/turns", json=data)
    assert reply.status_code == 201, reply.text
    return reply.json()["data"]


def jpeg_upload():
    output = BytesIO()
    exif = Image.Exif()
    exif[271] = "private-camera-model"
    Image.new("RGB", (24, 16), "green").save(output, format="JPEG", exif=exif)
    return base64.b64encode(output.getvalue()).decode()


def test_knowledge_search_and_sourced_replies_are_saved(make_client):
    with make_client(assistant_mode="demo") as client:
        register(client, "knowledge-user")
        library = client.get("/api/knowledge").json()["data"]["items"]
        assert len(library) >= 15
        assert all(entry["scope"] and entry["sources"] for entry in library)
        assert all(source["url"].startswith(("https://", "http://")) for entry in library for source in entry["sources"])
        rice = client.get("/api/knowledge", params={"q": "水稻灌溉"}).json()["data"]["items"]
        assert rice[0]["id"] == "rice-irrigation"
        assert client.get("/api/knowledge", params={"q": "火星上的停车位"}).json()["data"]["items"] == []
        assert client.get("/api/knowledge", params={"q": "水" * 161}).status_code == 422

        first = send(client, text="水稻怎样灌溉？")
        reply = first["turn"]["reply"]
        assert reply["mode"] == "local"
        assert "水稻" in reply["text"]
        assert reply["sources"][0]["publisher"]
        history = client.get(f"/api/assistant/conversations/{first['conversation']['id']}").json()["data"]
        assert history["turns"][0]["reply"]["sources"] == reply["sources"]

        follow_up = send(client, conversation_id=first["conversation"]["id"], text="怎么施肥？")
        assert "水稻" in follow_up["turn"]["reply"]["text"]
        different_crop = send(client, conversation_id=first["conversation"]["id"], text="小麦返青怎么追肥？")
        assert "小麦" in different_crop["turn"]["reply"]["text"]
        assert "水稻" not in different_crop["turn"]["reply"]["text"]

        diagnosis = send(client, sample_image=True)
        pesticide = send(client, conversation_id=diagnosis["conversation"]["id"], text="要怎样用药？")
        assert "要怎样用药？" in pesticide["turn"]["reply"]["text"]


def test_auto_combines_retrieval_and_qwen_while_offline_only_retrieves(make_client, monkeypatch):
    from app.services import rag_service

    def reject_cloud(_request):
        pytest.fail("问答不得调用云端助手")

    qwen_calls = []
    retrieval_calls = []
    real_generate = rag_service._local_llm_answer
    real_retrieve = rag_service.retrieve

    def track_qwen(query, results):
        qwen_calls.append(query)
        return real_generate(query, results)

    def track_retrieve(query, top_k=5):
        retrieval_calls.append(query)
        return real_retrieve(query, top_k)

    monkeypatch.setattr(rag_service, "_local_llm_answer", track_qwen)
    monkeypatch.setattr(rag_service, "retrieve", track_retrieve)
    with make_client(
        assistant_mode="cloud", assistant_model="test", assistant_api_key="test",
        assistant_base_url="https://example.test/v1", transport=httpx.MockTransport(reject_cloud),
    ) as client:
        register(client, "offline-user")
        with client.app.state.db() as db:
            user = db.scalar(select(User).where(User.email == "offline-user@example.test"))
            db.add(AssistantConnection(user_id=user.id, encrypted_config=b"unreadable-configuration"))
            db.commit()

        first = send(client, text="水稻怎样灌溉？", answer_mode="offline")
        reply = first["turn"]["reply"]
        assert reply["mode"] == "knowledge"
        assert reply["text"].startswith("【检索结果】")
        assert reply["sources"]
        assert qwen_calls == []
        assert len(retrieval_calls) == 1

        follow_up = send(
            client, conversation_id=first["conversation"]["id"], text="怎么施肥？", answer_mode="offline",
        )
        assert "水稻" in follow_up["turn"]["reply"]["text"]
        assert follow_up["turn"]["reply"]["mode"] == "knowledge"
        saved = client.get(f"/api/assistant/conversations/{first['conversation']['id']}").json()["data"]
        assert saved["turns"][0]["reply"]["sources"] == reply["sources"]
        assert len(retrieval_calls) == 2

        unknown = send(client, text="其他星球的天气", answer_mode="offline")["turn"]["reply"]
        assert unknown["mode"] == "knowledge"
        assert unknown["text"].startswith("【检索结果】")
        assert qwen_calls == []
        assert len(retrieval_calls) == 3

        offline_image = send(client, text="番茄早疫病如何防治？", image_base64=jpeg_upload(), answer_mode="offline")
        assert "未识别本轮照片" in offline_image["turn"]["reply"]["text"]
        assert offline_image["turn"]["reply"]["diagnosis"] is None
        assert offline_image["turn"]["reply"]["sources"]
        assert qwen_calls == []
        assert len(retrieval_calls) == 4

        image = send(client, text="番茄早疫病如何防治？", image_base64=jpeg_upload(), answer_mode="auto")
        image_reply = image["turn"]["reply"]
        assert "番茄早疫病" in image_reply["text"]
        assert len(image_reply["diagnosis"]["top3"]) == 3
        assert image_reply["diagnosis"]["heatmap_base64"] == "aGVhdG1hcA=="
        assert image_reply["diagnosis"]["suspect"] == "Tomato___Early_blight"
        assert image_reply["mode"] == "local"
        assert image_reply["sources"]
        assert client.get(image["turn"]["photo_url"]).status_code == 200
        assert len(retrieval_calls) == 5
        assert qwen_calls == [retrieval_calls[-1]]
        assert "Tomato___Early_blight" in qwen_calls[0]

        invalid = client.post("/api/assistant/turns", json={"text": "水稻", "answer_mode": "external"})
        assert invalid.status_code == 422


def test_chat_keeps_references_when_local_model_is_unavailable(make_client, monkeypatch):
    from app.services import rag_service

    def unavailable(_query, _results):
        raise RuntimeError("Qwen unavailable")

    monkeypatch.setattr(rag_service, "_local_llm_answer", unavailable)
    with make_client() as client:
        register(client, "qwen-unavailable")
        reply = send(client, text="水稻怎样灌溉？")["turn"]["reply"]
        assert reply["mode"] == "knowledge"
        assert reply["text"].startswith("【检索结果】")
        assert reply["sources"]


def test_legacy_cloud_settings_never_leave_the_local_chat(make_client):
    requests = []
    with make_client(
        assistant_mode="cloud", assistant_model="test", assistant_api_key="test",
        assistant_base_url="https://example.test/v1",
        transport=httpx.MockTransport(lambda request: requests.append(request) or httpx.Response(500)),
    ) as client:
        register(client, "local-only")
        result = send(client, text="水稻怎样灌溉？")
        assert result["turn"]["reply"]["mode"] in {"local", "knowledge"}
        assert result["turn"]["reply"]["sources"]
        assert "水稻" in result["turn"]["reply"]["text"]
        assert requests == []


def test_demo_history_photos_and_date_filters_are_account_scoped(make_client):
    with make_client(assistant_mode="demo") as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@example.test", "password": "assistant-admin-passphrase",
        })
        assert login.status_code == 200, login.text
        status = client.get("/api/assistant/status").json()["data"]
        assert status["mode"] in {"local", "knowledge"}
        assert isinstance(status["model_ready"], bool)
        assert isinstance(status["leaf_model_ready"], bool)
        assert isinstance(status["loaded"], bool)
        assert status["active_device"] in {None, "NPU", "GPU", "CPU"}
        if status["loaded"]:
            assert status["active_device"] in {"NPU", "GPU", "CPU"}
        if status["model_ready"]:
            assert status["requested_device"] in {"NPU", "GPU", "CPU", "AUTO"}
        client.post("/api/auth/logout")
        assert client.get("/api/assistant/conversations").status_code == 401
        assert client.post("/api/assistant/turns", json={"text": "如何浇水？"}).status_code == 401
        register(client, "grower")

        snapshot = client.get("/api/assistant/field?source=simulated").json()["data"]
        first = send(client, sample_image=True, field_context={
            "source": "simulated", "sampled_at": snapshot["sampled_at"], "crop": "番茄",
        })
        conversation_id = first["conversation"]["id"]
        assert first["turn"]["reply"]["diagnosis"]["suspect"] == "Tomato___Early_blight"
        assert first["turn"]["field_context"]["values"] == snapshot["values"]
        assert first["turn"]["field_context"]["crop"] == "番茄"
        photo_path = first["turn"]["photo_url"]
        picture = client.get(photo_path)
        assert picture.status_code == 200 and picture.content == client.get("/api/assistant/sample").content
        assert picture.headers["cache-control"] == "private, no-store"

        follow_up = send(client, conversation_id=conversation_id, text="如何预防复发？")
        assert follow_up["conversation"]["turn_count"] == 2
        assert "Tomato___Early_blight" in follow_up["turn"]["reply"]["text"]
        assert follow_up["turn"]["reply"]["diagnosis"] is None

        upload = send(client, text="这是什么病？", image_base64=jpeg_upload())
        assert upload["turn"]["reply"]["diagnosis"]["suspect"] == "Tomato___Early_blight"
        photo = client.get(upload["turn"]["photo_url"])
        with Image.open(BytesIO(photo.content)) as image:
            assert image.format == "JPEG"
            assert not image.getexif()

        detail_path = f"/api/assistant/conversations/{conversation_id}"
        assert len(client.get(detail_path).json()["data"]["turns"]) == 2
        updated = datetime.fromisoformat(follow_up["conversation"]["updated_at"])
        around_update = {"start": updated - timedelta(minutes=1), "end": updated + timedelta(minutes=1)}
        assert client.get("/api/assistant/conversations", params=around_update).json()["data"]["total"] == 2
        after_update = {"start": updated + timedelta(days=1)}
        assert client.get("/api/assistant/conversations", params=after_update).json()["data"]["total"] == 0

        register(client, "other")
        assert client.get("/api/assistant/conversations").json()["data"]["items"] == []
        assert client.get(detail_path).status_code == 404
        assert client.get(photo_path).status_code == 404
        assert client.post("/api/assistant/turns", json={"conversation_id": conversation_id, "text": "继续"}).status_code == 404


def test_status_reports_knowledge_fallback_after_local_runtime_failure(make_client, monkeypatch):
    from backend.app import assistant_routes

    monkeypatch.setattr(assistant_routes.local_llm_service, "status", lambda: {
        "ready": True,
        "loaded": False,
        "model": "Qwen3.5 0.8B INT4",
        "device": "待首次推理验证",
        "requested_device": "NPU",
        "active_device": None,
        "fallback_reason": "本地模型未能在目标设备或 CPU 上加载",
    })
    with make_client() as client:
        login = client.post("/api/auth/login", json={
            "email": "admin@example.test", "password": "assistant-admin-passphrase",
        })
        assert login.status_code == 200, login.text
        status = client.get("/api/assistant/status").json()["data"]

    assert status["mode"] == "knowledge"
    assert status["model_ready"] is True
    assert status["loaded"] is False
    assert status["requested_device"] == "NPU"
    assert status["active_device"] is None
    assert status["fallback_reason"]


def test_upload_and_field_validation(make_client):
    with make_client(assistant_mode="demo") as client:
        register(client, "validator")
        invalid_upload = client.post("/api/assistant/turns", json={"image_base64": "dGVzdA=="})
        assert invalid_upload.status_code == 422
        oversized = client.post("/api/assistant/turns", content=b"." * (MAX_REQUEST_BYTES + 1), headers={
            "Content-Type": "application/json",
        })
        assert oversized.status_code == 413 and oversized.json()["code"] == 413
        for values in ({"humidity": 101}, {"rainfall": -1}, {"ph": True}):
            invalid_field = client.post("/api/assistant/turns", json={
                "text": "提供田间管理建议", "field_context": {"source": "manual", "values": values},
            })
            assert invalid_field.status_code == 422
        assert client.get("/api/assistant/conversations").json()["data"]["items"] == []


def test_hardware_context_and_explicit_rainfall_supplement(make_client):
    observed = Reading(
        temperature=29, humidity=66, ph=6.3, nitrogen=90, phosphorus=46, potassium=155,
        sampled_at=datetime.now(UTC),
    )
    requested = []

    def readings(device, start, end, limit):
        requested.append((device, start, end, limit))
        return [observed]

    with make_client(assistant_mode="demo") as client:
        register(client, "hardware")
        assert client.get("/api/assistant/field?source=hardware").status_code == 409
        assert client.get("/api/assistant/field?source=auto").json()["data"]["source"] == "simulated"
        store = SimpleNamespace(recent=lambda device, limit: [observed], readings=readings)
        client.app.state.telemetry = SimpleNamespace(store=store, connected=True, is_fresh=lambda reading: True)
        latest = client.get("/api/assistant/field?source=auto&device=esp32-01").json()["data"]
        assert latest["source"] == "hardware" and latest["values"]["rainfall"] is None
        turn = send(client, text="给出土壤管理建议", field_context={
            "source": "hardware", "device_id": "esp32-01", "sampled_at": latest["sampled_at"],
            "crop": "玉米", "rainfall": 0,
        })["turn"]
        snapshot = turn["field_context"]
        assert requested[0][:2] == ("esp32-01", observed.sampled_at)
        assert snapshot["source"] == "hardware" and snapshot["rainfall_manual"]
        assert snapshot["values"]["rainfall"] == 0


def cloud_payload(protocol, content):
    text = {"type": "text", "text": content}
    match protocol:
        case "openai_chat":
            return {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
        case "openai_responses":
            return {"status": "completed", "output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "status": "completed", "content": [{"type": "output_text", "text": content}]},
            ]}
        case "anthropic":
            return {"stop_reason": "end_turn", "content": [text]}
        case "gemini":
            return {"candidates": [{"finishReason": "STOP", "content": {"parts": [
                {"thought": True, "text": "内部思考"},
                {"text": content},
            ]}}]}
        case "gemini_interactions":
            return {"status": "completed", "steps": [
                {"type": "thought", "signature": "test-signature"},
                {"type": "model_output", "content": [text]},
            ]}
        case "ollama":
            return {"done": True, "done_reason": "stop", "message": {"role": "assistant", "content": content}}
    raise AssertionError(protocol)


def test_cloud_uses_dotenv_custom_endpoint_auth_and_payload(tmp_path):
    env_file = tmp_path / ".env.local"
    env_file.write_text(
        "AGRI_ASSISTANT_MODE=cloud\n"
        "AGRI_ASSISTANT_ENDPOINT=https://gateway.example.test/deployments/vision/chat?api-version=custom\n"
        "AGRI_ASSISTANT_MODEL=vision-deployment\n"
        "AGRI_ASSISTANT_AUTH=header\n"
        "AGRI_ASSISTANT_KEY_HEADER=api-key\n"
        "AGRI_ASSISTANT_API_KEY=mock-api-key\n"
        "AGRI_ASSISTANT_SYSTEM_ROLE=developer\n"
        "AGRI_ASSISTANT_EXTRA_HEADERS='{\"X-Project-ID\":\"test-field\"}'\n"
        "AGRI_ASSISTANT_EXTRA_BODY='{\"max_completion_tokens\":800,\"response_format\":{\"type\":\"json_object\"}}'\n",
        encoding="utf-8",
    )

    def reply(request):
        assert str(request.url) == "https://gateway.example.test/deployments/vision/chat?api-version=custom"
        assert request.headers["api-key"] == "mock-api-key"
        assert request.headers["x-project-id"] == "test-field"
        assert "authorization" not in request.headers
        payload = json.loads(request.content)
        assert payload["model"] == "vision-deployment"
        assert payload["max_completion_tokens"] == 800
        assert "max_tokens" not in payload
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["messages"][0]["role"] == "developer"
        return httpx.Response(200, json=cloud_payload("openai_chat", '{"text":"自定义接入成功"}'))

    settings = Settings(_env_file=env_file)
    assistant = AgricultureAssistant(settings, transport=httpx.MockTransport(reply))
    try:
        assert assistant.answer(AssistantExchange("如何浇水？"), []).text == "自定义接入成功"
    finally:
        assistant.close()


def test_legacy_cloud_settings_do_not_affect_local_photo_answer(make_client):
    requests = []
    with make_client(
        assistant_mode="cloud", assistant_protocol="ollama", assistant_base_url="https://gateway.example.test/api",
        assistant_auth="none", assistant_model="vision-test", assistant_extra_body={"options": {"temperature": 0.2}},
        transport=httpx.MockTransport(lambda request: requests.append(request) or httpx.Response(500)),
    ) as client:
        register(client, "local-photo")
        turn = send(client, image_base64=jpeg_upload())["turn"]
        assert turn["reply"]["mode"] == "local"
        assert turn["reply"]["diagnosis"]["suspect"] == "Tomato___Early_blight"
        assert client.get(turn["photo_url"]).status_code == 200
        assert requests == []


def test_cloud_missing_endpoint_leaves_conversation_available(make_client, monkeypatch):
    from app.services import local_llm_service

    # The test fixture stubs local generation, so mirror a ready model here;
    # CI intentionally does not include the downloaded model weights.
    monkeypatch.setattr(local_llm_service, "status", lambda: {
        "ready": True,
        "loaded": False,
        "model": "test-local-model",
        "device": "CPU",
        "requested_device": "CPU",
        "active_device": None,
        "fallback_reason": None,
    })
    with make_client(
        assistant_mode="cloud", assistant_model="vision-test", assistant_auth="none",
        transport=httpx.MockTransport(lambda _: pytest.fail("缺少地址时不应请求云端")),
    ) as client:
        register(client, "missing-settings")
        assert client.get("/api/assistant/status").json()["data"]["mode"] == "local"
        first = send(client, text="怎样浇水？")
        assert first["turn"]["reply"]["mode"] in {"local", "knowledge"}
        assert first["turn"]["reply"]["sources"]
        unknown = send(client, text="未来天气怎么样？")
        assert "未来天气怎么样？" in unknown["turn"]["reply"]["text"]
        assert client.get(f"/api/assistant/conversations/{first['conversation']['id']}").json()["data"]["turn_count"] == 1


@pytest.mark.parametrize("options", [
    {"assistant_endpoint": "http://gateway.example.test/v1/chat/completions"},
    {"assistant_endpoint": "https://gateway.example.test/v1/chat/completions?api_key=inline-key"},
    {"assistant_extra_headers": {"invalid\nheader": "test"}},
    {"assistant_extra_body": {"messages": []}},
])
def test_cloud_invalid_configuration_is_rejected(options):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **options)


def test_cloud_accepts_complete_base_path_for_existing_config():
    settings = Settings(_env_file=None, assistant_base_url="https://gateway.example.test/v1/chat/completions/")
    assert endpoint_url(settings) == "https://gateway.example.test/v1/chat/completions"


def test_legacy_account_api_configuration_is_disabled(make_client):
    path = "/api/assistant/connection"
    config = {
        "protocol": "openai_chat",
        "address": "https://api.example.test/v1",
        "model": "remote-model",
        "api_key": "fixture-secret",
    }
    with make_client() as client:
        register(client, "local-config")
        assert client.get(path).status_code == 410
        assert client.put(path, json=config).status_code == 410
        assert client.post(f"{path}/test", json=config).status_code == 410
        assert client.delete(path).status_code == 410

        # Legacy per-account settings cannot change the local-only chat path.
        with client.app.state.db() as db:
            user = db.scalar(select(User).where(User.email == "local-config@example.test"))
            db.add(AssistantConnection(user_id=user.id, encrypted_config=b"legacy remote settings"))
            db.commit()
        result = send(client, text="水稻怎样灌溉？")
        assert result["turn"]["reply"]["mode"] in {"local", "knowledge"}
        assert result["turn"]["reply"]["sources"]


def test_account_transport_pins_public_ip_and_preserves_host(monkeypatch):
    addresses = ["93.184.216.34"]
    upstream = []

    def resolve(host, port, *, type):
        assert host == "vision.example.test"
        return [(None, type, None, "", (address, port)) for address in addresses]

    def transmit(_transport, request):
        upstream.append(request)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr("backend.app.assistant_transport.socket.getaddrinfo", resolve)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", transmit)
    with httpx.Client(transport=PublicModelTransport()) as client:
        address = "https://vision.example.test:9443/v1/chat/completions"
        assert client.post(address, json={"model": "test"}).is_success
        assert str(upstream[0].url) == "https://93.184.216.34:9443/v1/chat/completions"
        assert upstream[0].headers["host"] == "vision.example.test:9443"
        assert upstream[0].extensions["sni_hostname"] == "vision.example.test"

        addresses.append("192.168.1.2")
        with pytest.raises(PublicEndpointError):
            client.post(address, json={"model": "test"})
        assert len(upstream) == 1
