"""账号模型配置的校验、加密存储和公开视图。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr

from .assistant_protocols import endpoint_url
from .assistant_schemas import AssistantConnectionInput, AssistantConnectionView
from .assistant_transport import validate_public_endpoint
from .config import AssistantModelSettings, Settings


class ConnectionStorageError(Exception):
    pass


def connection_settings(
    data: AssistantConnectionInput, previous: AssistantModelSettings | None, timeout: int,
) -> AssistantModelSettings:
    values = {
        "assistant_mode": "cloud", "assistant_protocol": data.protocol,
        "assistant_base_url": data.address if data.address_kind == "base" else "",
        "assistant_endpoint": data.address if data.address_kind == "endpoint" else "",
        "assistant_model": data.model, "assistant_auth": data.auth,
        "assistant_key_header": data.key_header if data.auth == "header" else "",
        "assistant_system_role": data.system_role, "assistant_max_tokens": data.max_tokens,
        "assistant_timeout_seconds": timeout,
    }
    source_fields = ("protocol", "base_url", "endpoint", "auth", "key_header")
    # 只对同一配置地址和认证方式沿用密钥。切换地址时从新输入读取，避免误发旧凭据。
    reusable = previous is not None and all(
        getattr(previous, f"assistant_{field}") == values[f"assistant_{field}"] for field in source_fields
    )
    saved = previous if reusable else AssistantModelSettings()
    key = data.api_key or saved.assistant_api_key
    headers = data.extra_headers if data.extra_headers is not None else saved.assistant_extra_headers
    body = data.extra_body if data.extra_body is not None else saved.assistant_extra_body
    settings = AssistantModelSettings(
        **values, assistant_api_key=key if data.auth != "none" else SecretStr(""),
        assistant_extra_headers=headers, assistant_extra_body=body,
    )
    if settings.assistant_auth != "none" and not settings.assistant_api_key.get_secret_value():
        raise ValueError("请填写该服务的 API 密钥")
    if settings.assistant_auth == "header" and not settings.assistant_key_header:
        raise ValueError("请填写密钥请求头名称")
    try:
        validate_public_endpoint(endpoint_url(settings))
    except httpx.InvalidURL:
        raise ValueError("模型 API 地址格式有误") from None
    return settings


def connection_view(settings: AssistantModelSettings) -> AssistantConnectionView:
    return AssistantConnectionView(
        protocol=settings.assistant_protocol, address_kind="endpoint" if settings.assistant_endpoint else "base",
        address=settings.assistant_endpoint or settings.assistant_base_url, model=settings.assistant_model,
        auth=settings.assistant_auth, key_header=settings.assistant_key_header, system_role=settings.assistant_system_role,
        max_tokens=settings.assistant_max_tokens, has_api_key=bool(settings.assistant_api_key.get_secret_value()),
        has_extra_headers=bool(settings.assistant_extra_headers), has_extra_body=bool(settings.assistant_extra_body),
    )


def _local_key(path: Path, create: bool) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        if not create:
            raise
    path.parent.mkdir(parents=True, exist_ok=True)
    # 先写完临时文件，再用原子链接发布。多个进程同时首次保存时使用同一个完整密钥。
    with NamedTemporaryFile(dir=path.parent, prefix=".assistant-key-", delete=False) as file:
        temporary = Path(file.name)
        file.write(Fernet.generate_key())
    try:
        os.link(temporary, path)
    except FileExistsError:
        pass
    finally:
        temporary.unlink()
    return path.read_bytes()


def _cipher(settings: Settings, *, create: bool = False) -> Fernet:
    configured = settings.assistant_connection_key.get_secret_value()
    key = configured.encode("ascii") if configured else _local_key(
        settings.runtime_dir / "assistant-connection.key", create,
    )
    return Fernet(key)


def encrypt_connection(connection: AssistantModelSettings, settings: Settings) -> bytes:
    # Pydantic 的公开序列化会遮盖 SecretStr。明文只在加密前的内存中组装。
    data = connection.model_dump(mode="json")
    data["assistant_api_key"] = connection.assistant_api_key.get_secret_value()
    data["assistant_extra_headers"] = {
        name: secret.get_secret_value() for name, secret in connection.assistant_extra_headers.items()
    }
    try:
        return _cipher(settings, create=True).encrypt(json.dumps(data, allow_nan=False).encode("utf-8"))
    except (OSError, ValueError) as error:
        raise ConnectionStorageError from error


def decrypt_connection(token: bytes, settings: Settings) -> AssistantModelSettings:
    try:
        return AssistantModelSettings.model_validate_json(_cipher(settings).decrypt(token))
    except (OSError, InvalidToken, ValueError) as error:
        raise ConnectionStorageError from error
