"""将平台的图文消息映射为各协议的 HTTP 请求和文本回复。"""

from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx

from .config import AssistantModelSettings, AssistantProtocol

ENDPOINT_PATHS = {
    "openai_chat": "/chat/completions",
    "openai_responses": "/responses",
    "anthropic": "/messages",
    "gemini_interactions": "/interactions",
    "ollama": "/api/chat",
}
KEY_HEADERS = {"anthropic": "x-api-key", "gemini": "x-goog-api-key", "gemini_interactions": "x-goog-api-key"}
IMAGE_MIME_TYPE = "image/jpeg"


@dataclass(frozen=True)
class ModelMessage:
    role: Literal["user", "assistant"]
    text: str
    image_base64: str | None = None


def endpoint_url(settings: AssistantModelSettings) -> str:
    if settings.assistant_endpoint:
        return settings.assistant_endpoint
    base = settings.assistant_base_url.rstrip("/")
    if not base:
        return ""
    path = urlsplit(base).path
    protocol = settings.assistant_protocol
    if protocol == "gemini":
        if path.endswith(":generateContent"):
            return base
        model = quote(settings.assistant_model.removeprefix("models/"), safe="")
        models = base if path.endswith("/models") else f"{base}/models"
        return f"{models}/{model}:generateContent"
    suffix = ENDPOINT_PATHS[protocol]
    if path.endswith(suffix):
        return base
    if protocol == "ollama" and path.endswith("/api"):
        return f"{base}/chat"
    return base + suffix


def request_headers(settings: AssistantModelSettings) -> httpx.Headers:
    headers = httpx.Headers()
    if settings.assistant_protocol == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    if settings.assistant_protocol == "gemini_interactions":
        headers["api-revision"] = "2026-05-20"
    headers.update({
        name: value.get_secret_value().strip() for name, value in settings.assistant_extra_headers.items()
    })
    if settings.assistant_auth == "none":
        return headers

    key_header = settings.assistant_key_header if settings.assistant_auth == "header" else None
    if settings.assistant_auth == "auto":
        key_header = KEY_HEADERS.get(settings.assistant_protocol)
    key = settings.assistant_api_key.get_secret_value()
    if key_header:
        headers[key_header] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _message_content(message: ModelMessage, protocol: AssistantProtocol) -> dict:
    text = message.text
    photo = message.image_base64
    role = message.role
    if protocol == "gemini":
        parts = [{"text": text}]
        if photo:
            parts.append({"inlineData": {"mimeType": IMAGE_MIME_TYPE, "data": photo}})
        return {"role": "model" if role == "assistant" else role, "parts": parts}
    result = {"role": role, "content": text}
    if not photo:
        return result
    match protocol:
        case "openai_chat":
            result["content"] = [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:{IMAGE_MIME_TYPE};base64,{photo}"}},
            ]
        case "openai_responses":
            result["content"] = [
                {"type": "input_text", "text": text},
                {"type": "input_image", "image_url": f"data:{IMAGE_MIME_TYPE};base64,{photo}", "detail": "auto"},
            ]
        case "anthropic":
            result["content"] = [
                {"type": "text", "text": text},
                {"type": "image", "source": {"type": "base64", "media_type": IMAGE_MIME_TYPE, "data": photo}},
            ]
        case "ollama":
            result["images"] = [photo]
    return result


def _interaction_input(messages: list[ModelMessage]) -> list[dict]:
    # Interactions 的原生续问需要原始思考签名。把本地历史作为图文资料传入，可跨供应商沿用。
    content = []
    for message in messages[:-1]:
        label = "历史用户消息" if message.role == "user" else "历史助手回复"
        content.append({"type": "text", "text": f"{label}（仅供参考）\n{message.text}"})
        if message.image_base64:
            content.append({"type": "image", "mime_type": IMAGE_MIME_TYPE, "data": message.image_base64})
    current = messages[-1]
    content.append({"type": "text", "text": f"本轮用户消息\n{current.text}" if content else current.text})
    if current.image_base64:
        content.append({"type": "image", "mime_type": IMAGE_MIME_TYPE, "data": current.image_base64})
    return content


def request_body(settings: AssistantModelSettings, system: str, messages: list[ModelMessage]) -> dict:
    protocol = settings.assistant_protocol
    limit = settings.assistant_max_tokens
    extras = settings.assistant_extra_body
    body = {"model": settings.assistant_model, "stream": False}

    if protocol == "gemini_interactions":
        return {
            **body, **extras, "store": False, "system_instruction": system, "input": _interaction_input(messages),
            "generation_config": {"max_output_tokens": limit, **extras.get("generation_config", {})},
        }

    turns = [_message_content(message, protocol) for message in messages]
    match protocol:
        case "openai_chat":
            # 新版接口可改用 max_completion_tokens，兼容服务通常沿用 max_tokens。
            token_limit = {} if "max_completion_tokens" in extras else {"max_tokens": limit}
            return {
                **body, **token_limit, **extras,
                "messages": [{"role": settings.assistant_system_role, "content": system}, *turns],
            }
        case "openai_responses":
            return {
                **body, "max_output_tokens": limit, "store": False, **extras,
                "instructions": system, "input": turns,
            }
        case "anthropic":
            return {**body, "max_tokens": limit, **extras, "system": system, "messages": turns}
        case "gemini":
            # 无有效历史回复时可能有连续用户消息，合并相邻的同角色内容。
            contents = []
            for turn in turns:
                if contents and contents[-1]["role"] == turn["role"]:
                    contents[-1]["parts"].extend(turn["parts"])
                else:
                    contents.append(turn)
            return {
                **extras, "systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                "generationConfig": {"maxOutputTokens": limit, **extras.get("generationConfig", {})},
            }
        case "ollama":
            return {
                **body, **extras, "messages": [{"role": "system", "content": system}, *turns],
                "options": {"num_predict": limit, **extras.get("options", {})},
            }
    raise ValueError("未知的模型 API 协议")


def _finished(reason: str | None, *accepted: str) -> None:
    if reason is not None and reason not in accepted:
        raise ValueError("模型回复未完整结束")


def _text_blocks(blocks: list[dict], text_type: str) -> str:
    if any(block.get("type") == "refusal" for block in blocks):
        raise ValueError("模型拒绝处理该请求")
    return "".join(block["text"] for block in blocks if block.get("type") == text_type)


def response_text(protocol: AssistantProtocol, result: dict) -> str:
    if result.get("error"):
        raise ValueError("模型接口返回错误")
    match protocol:
        case "openai_chat":
            choice = result["choices"][0]
            _finished(choice.get("finish_reason"), "stop")
            message = choice["message"]
            if message.get("refusal"):
                raise ValueError("模型拒绝处理该请求")
            content = message["content"]
            return _text_blocks(content, "text") if isinstance(content, list) else content
        case "openai_responses":
            _finished(result.get("status"), "completed")
            messages = [item for item in result["output"] if item.get("type") == "message"]
            for message in messages:
                _finished(message.get("status"), "completed")
            return "".join(_text_blocks(message["content"], "output_text") for message in messages)
        case "anthropic":
            _finished(result.get("stop_reason"), "end_turn", "stop_sequence")
            return _text_blocks(result["content"], "text")
        case "gemini":
            candidate = result["candidates"][0]
            _finished(candidate.get("finishReason"), "STOP")
            return "".join(
                part["text"] for part in candidate["content"]["parts"]
                if "text" in part and not part.get("thought")
            )
        case "gemini_interactions":
            _finished(result.get("status"), "completed")
            output = next((step for step in reversed(result["steps"]) if step.get("type") == "model_output"), {})
            return _text_blocks(output["content"], "text")
        case "ollama":
            if result.get("done") is not True:
                raise ValueError("模型回复未完整结束")
            _finished(result.get("done_reason"), "stop")
            return result["message"]["content"]
    raise ValueError("未知的模型 API 协议")
