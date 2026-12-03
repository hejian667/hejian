"""验证图文记录隔离、采样来源、上传限制和云端接口契约。"""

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
from backend.app.main import create_app
from backend.app.schemas import Reading


@pytest.fixture
def make_client(tmp_path):
    def client(**options):
        transport = options.pop("transport", None)
        settings = Settings(_env_file=None, runtime_dir=tmp_path, database_url="", cookie_secure=False, **options)
        app = create_app()

        @asynccontextmanager
        async def assistant_lifespan(app):
            engine, app.state.db = open_database(settings)
            app.state.settings = settings
            app.state.assistant = AgricultureAssistant(settings, transport=transport)
            app.state.telemetry = SimpleNamespace(store=None, connected=False)
            try:
                yield
            finally:
                app.state.assistant.close()
                engine.dispose()

        app.router.lifespan_context = assistant_lifespan
        return TestClient(app)

    return client


def register(client, account):
    reply = client.post("/api/auth/register", json={
        "email": f"{account}@example.test", "nickname": account, "password": "testing-password-only",
    })
    assert reply.status_code == 201, reply.text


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
        library = client.get("/api/knowledge").json()["data"]["items"]
        assert len(library) >= 15
        assert all(entry["scope"] and entry["sources"] for entry in library)
        assert all(source["url"].startswith(("https://", "http://")) for entry in library for source in entry["sources"])
        rice = client.get("/api/knowledge", params={"q": "水稻灌溉"}).json()["data"]["items"]
        assert rice[0]["id"] == "rice-irrigation"
        assert client.get("/api/knowledge", params={"q": "火星上的停车位"}).json()["data"]["items"] == []
        assert client.get("/api/knowledge", params={"q": "水" * 161}).status_code == 422

        register(client, "knowledge-user")
        first = send(client, text="水稻怎样灌溉？")
        reply = first["turn"]["reply"]
        assert reply["mode"] == "knowledge"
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
        assert "农药登记标签" in pesticide["turn"]["reply"]["text"]
        assert "安全间隔期" in pesticide["turn"]["reply"]["text"]


def test_explicit_offline_mode_never_uses_cloud_configuration(make_client, monkeypatch):
    def reject_cloud(*args, **kwargs):
        pytest.fail("离线模式不能调用云端助手")

    monkeypatch.setattr("backend.app.assistant_routes._answer", reject_cloud)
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
        assert "水稻" in reply["text"]
        assert reply["sources"]

        follow_up = send(
            client, conversation_id=first["conversation"]["id"], text="怎么施肥？", answer_mode="offline",
        )
        assert "水稻" in follow_up["turn"]["reply"]["text"]
        saved = client.get(f"/api/assistant/conversations/{first['conversation']['id']}").json()["data"]
        assert saved["turns"][0]["reply"]["sources"] == reply["sources"]

        unknown = send(client, text="其他星球的天气", answer_mode="offline")["turn"]["reply"]
        assert "未找到相关资料" in unknown["text"]
        assert unknown["sources"] == []

        image = send(client, text="番茄早疫病如何防治？", image_base64=jpeg_upload(), answer_mode="offline")
        image_reply = image["turn"]["reply"]
        assert "未识别本轮照片" in image_reply["text"]
        assert "番茄早疫病" in image_reply["text"]
        assert image_reply["diagnosis"] is None
        assert image_reply["sources"]
        assert client.get(image["turn"]["photo_url"]).status_code == 200

        invalid = client.post("/api/assistant/turns", json={"text": "水稻", "answer_mode": "external"})
        assert invalid.status_code == 422


def test_cloud_receives_knowledge_and_uses_it_if_unavailable(make_client, monkeypatch):
    requests = []
    monkeypatch.setattr("backend.app.assistant_model.sleep", lambda _: None)

    def response(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(200, json=cloud_payload("openai_chat", "结合当前水稻生育期管理水层。"))
        return httpx.Response(503)

    with make_client(
        assistant_mode="cloud", assistant_model="test", assistant_api_key="test",
        assistant_base_url="https://example.test/v1", transport=httpx.MockTransport(response),
    ) as client:
        register(client, "knowledge-cloud")
        first = send(client, text="水稻怎样灌溉？")
        reply = first["turn"]["reply"]
        assert reply["mode"] == "cloud"
        assert reply["sources"]
        assert "水稻分阶段水分管理" in json.dumps(requests[0], ensure_ascii=False)

        fallback = send(client, text="番茄早疫病怎么预防？")
        assert fallback["turn"]["reply"]["mode"] == "knowledge"
        assert fallback["turn"]["reply"]["sources"][0]["publisher"]

        image = send(client, text="番茄早疫病吗？", image_base64=jpeg_upload())
        assert image["turn"]["reply"]["mode"] == "unavailable"
        assert image["turn"]["reply"]["diagnosis"] is None


def test_demo_history_photos_and_date_filters_are_account_scoped(make_client):
    with make_client(assistant_mode="demo") as client:
        assert client.get("/api/assistant/status").json()["data"]["mode"] == "demo"
        assert client.get("/api/assistant/conversations").status_code == 401
        assert client.post("/api/assistant/turns", json={"text": "如何浇水？"}).status_code == 401
        register(client, "grower")

        snapshot = client.get("/api/assistant/field?source=simulated").json()["data"]
        first = send(client, sample_image=True, field_context={
            "source": "simulated", "sampled_at": snapshot["sampled_at"], "crop": "番茄",
        })
        conversation_id = first["conversation"]["id"]
        assert first["turn"]["reply"]["diagnosis"]["suspect"] == "番茄早疫病"
        assert first["turn"]["field_context"]["values"] == snapshot["values"]
        assert first["turn"]["field_context"]["crop"] == "番茄"
        photo_path = first["turn"]["photo_url"]
        picture = client.get(photo_path)
        assert picture.status_code == 200 and picture.content == client.get("/api/assistant/sample").content
        assert picture.headers["cache-control"] == "private, no-store"

        follow_up = send(client, conversation_id=conversation_id, text="如何预防复发？")
        assert follow_up["conversation"]["turn_count"] == 2
        assert "番茄早疫病" in follow_up["turn"]["reply"]["text"]
        assert follow_up["turn"]["reply"]["diagnosis"] is None

        upload = send(client, text="这是什么病？", image_base64=jpeg_upload())
        assert upload["turn"]["reply"]["diagnosis"] is None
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


def cloud_image(protocol, payload):
    match protocol:
        case "openai_chat":
            image = payload["messages"][1]["content"][1]["image_url"]["url"]
        case "openai_responses":
            image_part = payload["input"][0]["content"][1]
            assert image_part["type"] == "input_image"
            image = image_part["image_url"]
        case "anthropic":
            source = payload["messages"][0]["content"][1]["source"]
            assert source["media_type"] == "image/jpeg" and source["type"] == "base64"
            return source["data"]
        case "gemini":
            source = payload["contents"][0]["parts"][1]["inlineData"]
            assert source["mimeType"] == "image/jpeg"
            return source["data"]
        case "gemini_interactions":
            source = payload["input"][1]
            assert source["type"] == "image" and source["mime_type"] == "image/jpeg"
            return source["data"]
        case "ollama":
            return payload["messages"][1]["images"][0]
        case _:
            raise AssertionError(protocol)
    assert image.startswith("data:image/jpeg;base64,")
    return image.split(",", 1)[1]


@pytest.mark.parametrize(("protocol", "path", "auth_header"), [
    ("openai_chat", "/v1/chat/completions", "Authorization"),
    ("openai_responses", "/v1/responses", "Authorization"),
    ("anthropic", "/v1/messages", "x-api-key"),
    ("gemini", "/v1/models/vision-test:generateContent", "x-goog-api-key"),
    ("gemini_interactions", "/v1/interactions", "x-goog-api-key"),
    ("ollama", "/api/chat", "Authorization"),
])
def test_cloud_protocols_accept_photos_and_reuse_them_in_follow_up(make_client, monkeypatch, protocol, path, auth_header):
    requests = []
    monkeypatch.setattr("backend.app.assistant_model.sleep", lambda _: None)

    def reply(request):
        assert request.url.host == "vision.example.test"
        assert request.url.path == path
        assert request.headers[auth_header] == ("Bearer mock-key" if auth_header == "Authorization" else "mock-key")
        assert request.headers["content-type"] == "application/json"
        if protocol == "anthropic":
            assert request.headers["anthropic-version"] == "2023-06-01"
        if protocol == "gemini_interactions":
            assert request.headers["api-revision"] == "2026-05-20"
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            return httpx.Response(503)
        if len(requests) == 4:
            return httpx.Response(401)
        content = (
            json.dumps({"text": "测试云端诊断", "diagnosis": SAMPLE_DIAGNOSIS.model_dump()})
            if len(requests) == 2 else "测试云端续问"
        )
        return httpx.Response(200, json=cloud_payload(protocol, content))

    with make_client(
        assistant_mode="cloud", assistant_protocol=protocol, assistant_model="vision-test", assistant_api_key="mock-key",
        assistant_base_url="https://vision.example.test" + ("" if protocol == "ollama" else "/v1"),
        transport=httpx.MockTransport(reply),
    ) as client:
        register(client, "clouduser")
        first = send(client, text="请识别测试照片", image_base64=jpeg_upload(), field_context={
            "source": "manual", "crop": "番茄", "values": {"ph": 6.45},
        })
        assert first["turn"]["reply"]["mode"] == "cloud"
        assert first["turn"]["reply"]["diagnosis"]["confidence"] == 0.86
        follow_up = send(client, conversation_id=first["conversation"]["id"], text="怎样防止复发？")
        assert follow_up["turn"]["reply"]["text"] == "测试云端续问"
        assert follow_up["turn"]["reply"]["diagnosis"] is None
        failure = send(client, conversation_id=first["conversation"]["id"], image_base64=jpeg_upload())
        assert failure["turn"]["reply"]["mode"] == "unavailable"
        assert client.get(failure["turn"]["photo_url"]).status_code == 200
        assert len(requests) == 4
        assert requests[0] == requests[1]

        follow_up_payload = requests[2]
        replayed = cloud_image(protocol, follow_up_payload)
        assert replayed == cloud_image(protocol, requests[1])
        assert base64.b64decode(replayed) == client.get(first["turn"]["photo_url"]).content
        serialized = json.dumps(follow_up_payload, ensure_ascii=False)
        assert all(value in serialized for value in ("禾见农业生产助手", "6.45", "番茄早疫病", "怎样防止复发？"))
        if protocol == "openai_chat":
            assert "response_format" not in follow_up_payload
            assert "enable_thinking" not in follow_up_payload
            assert [entry["role"] for entry in follow_up_payload["messages"]] == ["system", "user", "assistant", "user"]
        if protocol in ("openai_responses", "gemini_interactions"):
            assert follow_up_payload["store"] is False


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


def test_cloud_anonymous_gateway_and_invalid_image_answer(make_client):
    def reply(request):
        assert "authorization" not in request.headers
        assert request.url.path == "/api/chat"
        assert json.loads(request.content)["options"] == {"num_predict": 1600, "temperature": 0.2}
        return httpx.Response(200, json=cloud_payload("ollama", "未提供结构化诊断"))

    with make_client(
        assistant_mode="cloud", assistant_protocol="ollama", assistant_base_url="https://gateway.example.test/api",
        assistant_auth="none", assistant_model="vision-test", assistant_extra_body={"options": {"temperature": 0.2}},
        transport=httpx.MockTransport(reply),
    ) as client:
        register(client, "anonymous-gateway")
        turn = send(client, image_base64=jpeg_upload())["turn"]
        assert turn["reply"]["mode"] == "unavailable"
        assert client.get(turn["photo_url"]).status_code == 200


def test_cloud_missing_endpoint_leaves_conversation_available(make_client):
    with make_client(
        assistant_mode="cloud", assistant_model="vision-test", assistant_auth="none",
        transport=httpx.MockTransport(lambda _: pytest.fail("缺少地址时不应请求云端")),
    ) as client:
        register(client, "missing-settings")
        assert client.get("/api/assistant/status").json()["data"]["mode"] == "unavailable"
        first = send(client, text="怎样浇水？")
        assert first["turn"]["reply"]["mode"] == "knowledge"
        assert first["turn"]["reply"]["sources"]
        unknown = send(client, text="未来天气怎么样？")
        assert "服务地址" in unknown["turn"]["reply"]["text"]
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


def test_account_connection_persists_and_applies_to_chat(make_client, monkeypatch, tmp_path):
    path = "/api/assistant/connection"
    key = "test-personal-credential"
    project_token = "test-project-credential"
    config = {
        "protocol": "anthropic", "address": "https://vision.example.test/v1", "model": "vision-fixture",
        "api_key": key, "extra_headers": {"x-project-token": project_token},
    }
    requests = []

    def respond(request):
        assert request.headers["x-api-key"] == key
        assert request.headers["x-project-token"] == project_token
        assert str(request.url) == "https://vision.example.test/v1/messages"
        payload = json.loads(request.content)
        requests.append(payload)
        parts = payload["messages"][0]["content"]
        if isinstance(parts, list):
            assert parts[1]["source"]["type"] == "base64"
            message = json.dumps({"text": "云端图片回复", "diagnosis": SAMPLE_DIAGNOSIS.model_dump()})
        else:
            message = "云端文字回复"
        return httpx.Response(200, json=cloud_payload("anthropic", message))

    monkeypatch.setattr("backend.app.assistant_routes.PublicModelTransport", lambda: httpx.MockTransport(respond))

    with make_client() as client:
        assert client.get(path).status_code == 401
        assert client.put(path, json=config).status_code == 401
        assert client.post(f"{path}/test", json=config).status_code == 401
        assert client.delete(path).status_code == 401
        register(client, "personal")
        assert client.post(f"{path}/test", json=config).status_code == 200
        assert not client.get(path).json()["data"]["saved"]
        assert "土壤墒情" in requests[0]["messages"][0]["content"]
        assert client.get("/api/assistant/conversations").json()["data"]["total"] == 0

        result = client.put(path, json=config)
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "private, no-store"
        assert result.json()["data"]["status"] == {"mode": "cloud", "model": "vision-fixture"}
        assert result.json()["data"]["connection"]["has_api_key"]
        assert result.json()["data"]["connection"]["has_extra_headers"]
        assert key not in result.text and project_token not in result.text
        assert len(requests) == 1
        with client.app.state.db() as db:
            encrypted = db.scalar(select(AssistantConnection.encrypted_config))
            assert key.encode() not in encrypted and project_token.encode() not in encrypted
        assert (tmp_path / "assistant-connection.key").is_file()

    with make_client() as client:
        register(client, "other")
        assert client.get("/api/assistant/status").json()["data"] == {"mode": "demo", "model": None}
        assert not client.delete(path).json()["data"]["saved"]
        assert send(client, text="如何浇水？")["turn"]["reply"]["mode"] == "knowledge"

        logged_in = client.post("/api/auth/login", json={
            "email": "personal@example.test", "password": "testing-password-only",
        })
        assert logged_in.status_code == 200
        loaded = client.get(path).json()["data"]
        assert loaded["connection"]["address"] == config["address"]
        assert "api_key" not in loaded["connection"] and "extra_headers" not in loaded["connection"]

        # 留空复用同一服务的密钥，修改服务地址时要求显式提供新密钥。
        changed = {"protocol": "anthropic", "model": "vision-v2", "address": config["address"]}
        assert client.put(path, json=changed).status_code == 200
        invalid = client.put(path, json={**changed, "address": "https://another.example.test/v1"})
        assert invalid.status_code == 422
        assert client.get("/api/assistant/status").json()["data"]["model"] == "vision-v2"

        image_turn = send(client, image_base64=jpeg_upload())
        assert requests[-1]["model"] == "vision-v2"
        assert image_turn["turn"]["reply"]["diagnosis"]["suspect"] == "番茄早疫病"
        assert image_turn["turn"]["reply"]["mode"] == "cloud"
        assert not client.delete(path).json()["data"]["saved"]
        assert send(client, text="如何浇水？")["turn"]["reply"]["mode"] == "knowledge"
        assert client.get(image_turn["turn"]["photo_url"]).status_code == 200
        assert len(requests) == 2


@pytest.mark.parametrize("address", ["http://vision.example.test", "https://localhost", "https://127.0.0.1", "https://[::1]"])
def test_account_connection_rejects_nonpublic_address(make_client, address):
    with make_client() as client:
        register(client, "validator")
        invalid = {"address": address, "model": "vision-fixture", "api_key": "fixture-secret"}
        result = client.put("/api/assistant/connection", json=invalid)
        assert result.status_code == 422
        assert "fixture-secret" not in result.text


def test_account_connection_test_reports_upstream_failure_without_saving(make_client, monkeypatch):
    def respond(_request):
        return httpx.Response(401, text="private provider error")

    monkeypatch.setattr("backend.app.assistant_routes.PublicModelTransport", lambda: httpx.MockTransport(respond))
    with make_client() as client:
        register(client, "failed-connection")
        path = "/api/assistant/connection"
        result = client.post(f"{path}/test", json={
            "address": "https://vision.example.test/v1", "model": "vision-fixture", "api_key": "fixture-secret",
        })
        assert result.status_code == 502
        assert "HTTP 401" in result.json()["message"]
        assert "private provider error" not in result.text
        assert not client.get(path).json()["data"]["saved"]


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
