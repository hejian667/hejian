from pathlib import Path
import re
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import (
    BaseModel, ConfigDict, Field, FiniteFloat, JsonValue, SecretStr, ValidationInfo,
    field_validator, model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CROP_MODEL_PATH = ROOT / "backend" / "models" / "crop_recommendation.pkl"
DEFAULT_YIELD_MODEL_PATH = ROOT / "backend" / "models" / "crop_yield.pkl"
DEVICE_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$"
USERNAME_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,47}$"
HEADER_NAME_PATTERN = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
AssistantProtocol = Literal["openai_chat", "openai_responses", "anthropic", "gemini", "gemini_interactions", "ollama"]
AssistantAuth = Literal["auto", "bearer", "header", "none"]
AssistantSystemRole = Literal["system", "developer"]
LocalLLMDevice = Literal["NPU", "GPU", "CPU", "AUTO"]
ASSISTANT_TRANSPORT_HEADERS = {"host", "content-length", "transfer-encoding", "cookie", "proxy-authorization"}
ASSISTANT_CREDENTIAL_PARAMS = {"key", "apikey", "accesstoken", "token", "authorization"}
ASSISTANT_BODY_FIELDS = {
    "model", "messages", "input", "contents", "system", "instructions", "systemInstruction", "system_instruction",
    "stream", "background", "conversation", "previous_response_id", "previous_interaction_id",
}


AlertRange = tuple[FiniteFloat, FiniteFloat]


class AlertThresholds(BaseModel):
    """示范田的告警上下限，可按地块、作物和生长期调整。"""

    model_config = ConfigDict(extra="forbid")

    temperature: AlertRange = (10, 35)
    humidity: AlertRange = (40, 90)
    ph: AlertRange = (5.5, 7.5)
    nitrogen: AlertRange = (40, 160)
    phosphorus: AlertRange = (15, 90)
    potassium: AlertRange = (70, 260)

    @field_validator("*")
    @classmethod
    def ordered_limits(cls, limits: AlertRange) -> AlertRange:
        if limits[0] >= limits[1]:
            raise ValueError("告警范围的下限必须小于上限")
        return limits


class AssistantModelSettings(BaseModel):
    """环境配置与账号自定义 API 共用的模型配置和校验。"""

    model_config = ConfigDict(hide_input_in_errors=True, allow_inf_nan=False)

    assistant_mode: Literal["demo", "cloud"] = "demo"
    assistant_protocol: AssistantProtocol = "openai_chat"
    assistant_base_url: str = ""
    assistant_endpoint: str = ""
    assistant_model: str = ""
    assistant_auth: AssistantAuth = "auto"
    assistant_system_role: AssistantSystemRole = "system"
    assistant_api_key: SecretStr = SecretStr("")
    assistant_key_header: str = ""
    assistant_extra_headers: dict[str, SecretStr] = Field(default_factory=dict, repr=False)
    assistant_extra_body: dict[str, JsonValue] = Field(default_factory=dict, repr=False)
    assistant_max_tokens: int = Field(default=1600, ge=1)
    assistant_timeout_seconds: int = Field(default=35, ge=5, le=60)

    @field_validator("assistant_base_url", "assistant_endpoint")
    @classmethod
    def validate_assistant_url(cls, value: str, info: ValidationInfo) -> str:
        address = value.strip()
        if not address:
            return ""
        try:
            url = urlsplit(address)
            port = url.port
        except ValueError:
            raise ValueError("模型 API 地址格式有误") from None
        # 只在完整端点允许 api-version 等查询参数，密钥从请求头配置。
        query_names = {name.lower().replace("-", "").replace("_", "") for name, _ in parse_qsl(
            url.query, keep_blank_values=True,
        )}
        if (
            url.scheme != "https" or not url.hostname or url.username is not None or "#" in address
            or port == 0 or re.search(r"[\s\\\x00-\x1f\x7f]", address)
            or (info.field_name == "assistant_base_url" and "?" in address)
            or query_names & ASSISTANT_CREDENTIAL_PARAMS
        ):
            raise ValueError("请填写 HTTPS API 地址，并在认证配置中填写密钥")
        return address

    @field_validator("assistant_model", "assistant_key_header")
    @classmethod
    def strip_assistant_value(cls, value: str) -> str:
        return value.strip()

    @field_validator("assistant_api_key")
    @classmethod
    def validate_assistant_key(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value().strip()
        if key and not re.fullmatch(r"[ -~]+", key):
            raise ValueError("模型 API 密钥须为可用于 HTTP 请求头的文本")
        return SecretStr(key)

    @field_validator("assistant_extra_headers")
    @classmethod
    def validate_assistant_headers(cls, headers: dict[str, SecretStr]) -> dict[str, SecretStr]:
        for name, value in headers.items():
            if (
                not re.fullmatch(HEADER_NAME_PATTERN, name)
                or name.lower() in ASSISTANT_TRANSPORT_HEADERS
                or not re.fullmatch(r"[ -~]+", value.get_secret_value().strip())
            ):
                raise ValueError("模型 API 请求头名称或值格式有误")
        return headers

    @field_validator("assistant_key_header")
    @classmethod
    def validate_assistant_key_header(cls, value: str) -> str:
        if value and (
            not re.fullmatch(HEADER_NAME_PATTERN, value) or value.lower() in ASSISTANT_TRANSPORT_HEADERS
        ):
            raise ValueError("模型 API 密钥请求头名称格式有误")
        return value

    @field_validator("assistant_extra_body")
    @classmethod
    def validate_assistant_body(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if value.keys() & ASSISTANT_BODY_FIELDS:
            raise ValueError("扩展参数不能覆盖模型、对话内容或流式设置")
        if "max_completion_tokens" in value and "max_tokens" in value:
            raise ValueError("只填写一种 Chat Completions 输出长度参数")
        for name in ("generationConfig", "generation_config", "options"):
            if name in value and not isinstance(value[name], dict):
                raise ValueError(f"{name} 须为 JSON 对象")
        return value


class Settings(BaseSettings, AssistantModelSettings):
    model_config = SettingsConfigDict(
        env_prefix="AGRI_", env_file=ROOT / ".env.local", env_file_encoding="utf-8-sig",
        extra="ignore", hide_input_in_errors=True, populate_by_name=True,
    )

    runtime_dir: Path = ROOT / "backend" / ".data"
    frontend_dir: Path = ROOT / "frontend" / "dist"
    database_url: str = ""
    admin_email: str = ""
    admin_password: SecretStr = SecretStr("")
    model_csv: Path | None = None
    crop_model_path: Path = DEFAULT_CROP_MODEL_PATH
    yield_model_path: Path = DEFAULT_YIELD_MODEL_PATH
    local_llm_model_path: Path = Field(
        default=ROOT / "models" / "qwen3.5-0.8b-int4-ov",
        validation_alias="LOCAL_LLM_MODEL_PATH",
    )
    local_llm_device: LocalLLMDevice = Field(default="GPU", validation_alias="LOCAL_LLM_DEVICE")
    cookie_secure: bool = False
    session_days: int = Field(default=7, ge=1, le=30)
    assistant_connection_key: SecretStr = SecretStr("")

    mqtt_host: str = ""
    mqtt_port: int = Field(default=1883, ge=1, le=65535)
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_device_username: str = "esp32-device"
    mqtt_device_password: str = ""
    emqx_dashboard_password: str = ""
    emqx_node_cookie: str = ""
    mqtt_tls: bool = False
    mqtt_ca_file: str | None = None
    influx_url: str = ""
    influx_token: str = ""
    influx_org: str = "hejian"
    influx_bucket: str = "telemetry"
    devices: str = "esp32-01"
    simulator_devices: str = ""
    stale_seconds: int = Field(default=90, ge=15)
    alert_thresholds: AlertThresholds = Field(default_factory=AlertThresholds)
    @field_validator(
        "runtime_dir", "frontend_dir", "model_csv", "crop_model_path", "yield_model_path",
        "local_llm_model_path",
    )
    @classmethod
    def project_path(cls, value: Path | None) -> Path | None:
        return ROOT / value if value is not None else None

    @field_validator("mqtt_ca_file")
    @classmethod
    def project_ca_file(cls, value: str | None) -> str | None:
        return str(ROOT / value) if value else value

    @field_validator("admin_email")
    @classmethod
    def validate_admin_email(cls, value: str) -> str:
        email = value.strip().lower()
        if email and (
            len(email) > 120
            or not re.fullmatch(
                r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+",
                email,
            )
        ):
            raise ValueError("AGRI_ADMIN_EMAIL 邮箱格式不正确")
        return email

    @property
    def device_ids(self) -> list[str]:
        return list(dict.fromkeys([
            *(part.strip() for part in self.devices.split(",") if part.strip()),
            *self.virtual_device_ids,
        ]))

    @property
    def virtual_device_ids(self) -> list[str]:
        return list(dict.fromkeys(part.strip() for part in self.simulator_devices.split(",") if part.strip()))

    @model_validator(mode="after")
    def validate_configuration(self):
        admin_password = self.admin_password.get_secret_value()
        if admin_password and not self.admin_email:
            raise ValueError("设置 AGRI_ADMIN_PASSWORD 时必须同时设置 AGRI_ADMIN_EMAIL")
        if admin_password and len(admin_password) < 12:
            raise ValueError("AGRI_ADMIN_PASSWORD 至少需要 12 个字符")
        if self.model_csv is not None and not self.model_csv.is_file():
            raise ValueError("AGRI_MODEL_CSV 必须指向存在的 CSV 文件")
        if any(not re.fullmatch(DEVICE_PATTERN, device) for device in self.device_ids):
            raise ValueError("AGRI_DEVICES 和 AGRI_SIMULATOR_DEVICES 必须为逗号分隔的设备编号")
        physical_devices = {part.strip() for part in self.devices.split(",") if part.strip()}
        if physical_devices & set(self.virtual_device_ids):
            raise ValueError("物理设备和虚拟设备编号不能重复")
        if self.mqtt_host and not (self.influx_url and self.influx_token):
            raise ValueError("启用 MQTT 时必须配置 InfluxDB 地址与令牌")
        if self.mqtt_host and not (self.mqtt_username and self.mqtt_password):
            raise ValueError("启用 MQTT 时必须配置后端用户名和密码")
        if self.mqtt_host and not (self.mqtt_device_username and self.mqtt_device_password):
            raise ValueError("启用 MQTT 时必须配置设备用户名和密码")
        if self.mqtt_username == self.mqtt_device_username:
            raise ValueError("EMQX 设备账户和后端账户必须使用不同用户名")
        if self.mqtt_host:
            usernames = (self.mqtt_username, self.mqtt_device_username)
            if any(not re.fullmatch(USERNAME_PATTERN, username) for username in usernames):
                raise ValueError("MQTT 用户名只能包含 3–48 位 ASCII 安全字符")
            mqtt_passwords = (self.mqtt_password, self.mqtt_device_password)
            if any(len(secret) < 20 or "\n" in secret or "\r" in secret for secret in mqtt_passwords):
                raise ValueError("ESP32 和后端 MQTT 密码必须至少 20 位且不含换行")
            if len(set(mqtt_passwords)) != 2:
                raise ValueError("ESP32 和后端 MQTT 账户必须使用不同密码")
            if self.emqx_dashboard_password:
                dashboard_password = self.emqx_dashboard_password
                if len(dashboard_password) < 20 or "\n" in dashboard_password or "\r" in dashboard_password:
                    raise ValueError("EMQX Dashboard 密码必须至少 20 位且不含换行")
                if dashboard_password in mqtt_passwords:
                    raise ValueError("EMQX Dashboard 密码必须与 MQTT 密码不同")
            if self.emqx_node_cookie:
                if len(self.emqx_node_cookie) < 32 or any(
                    character.isspace() for character in self.emqx_node_cookie
                ):
                    raise ValueError("AGRI_EMQX_NODE_COOKIE 必须至少 32 位且不含空格")
                if self.emqx_node_cookie in (*mqtt_passwords, self.emqx_dashboard_password):
                    raise ValueError("EMQX 节点 Cookie 必须与其他服务凭据不同")
        return self

