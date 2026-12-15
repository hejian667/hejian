"""农业问答的请求、地块快照与结构化回复。"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, SecretStr, StringConstraints,
    field_validator, model_validator,
)

from .agricultural_knowledge import KnowledgeSource
from .config import AssistantAuth, AssistantProtocol, AssistantSystemRole
from .schemas import PlotId, PredictionId, SampleInput, Source

MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_ENCODED_PHOTO = 4 * ((MAX_PHOTO_BYTES + 2) // 3)
MAX_CONVERSATION_TURNS = 100
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
FindingText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
PhotoKind = Literal["sample", "uploaded"]
ReplyMode = Literal["local", "demo", "cloud", "knowledge", "unavailable"]
AnswerMode = Literal["auto", "offline"]


class FieldValues(BaseModel):
    """允许部分已知参数，缺项保留为空。量程与平台监测表单一致。"""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    temperature: float | None = Field(default=None, ge=-40, le=85, description="℃")
    humidity: float | None = Field(default=None, ge=0, le=100, description="%RH")
    ph: float | None = Field(default=None, ge=0, le=14)
    nitrogen: float | None = Field(default=None, ge=0, le=1999, description="mg/kg")
    phosphorus: float | None = Field(default=None, ge=0, le=1999, description="mg/kg")
    potassium: float | None = Field(default=None, ge=0, le=1999, description="mg/kg")
    rainfall: float | None = Field(default=None, ge=0, description="生育期累计降雨量，mm")


class ManualFieldInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["manual"]
    crop: ShortText | None = None
    region: ShortText | None = None
    plot_id: PlotId | None = None
    prediction_id: PredictionId | None = None
    values: FieldValues

    @model_validator(mode="after")
    def has_context(self):
        if not (self.crop or self.region or self.values.model_dump(exclude_none=True)):
            raise ValueError("请填写至少一项地块信息")
        return self


class SampleFieldInput(SampleInput):
    crop: ShortText | None = None
    region: ShortText | None = None
    prediction_id: PredictionId | None = None


class FieldSnapshot(BaseModel):
    source: Source
    values: FieldValues
    plot_id: PlotId | None = None
    plot_name: str | None = None
    crop: str | None = None
    suggested_crop: str | None = None
    region: str | None = None
    device_id: str | None = None
    sampled_at: datetime | None = None
    prediction_id: str | None = None
    rainfall_manual: bool | None = False


class TurnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: PredictionId | None = None
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2400)] = ""
    image_base64: Annotated[str, StringConstraints(min_length=1, max_length=MAX_ENCODED_PHOTO)] | None = None
    sample_image: bool = False
    answer_mode: AnswerMode = Field(
        default="auto",
        description="auto 用本地资料和 Qwen 回答，offline 只检索本地知识库。",
    )
    field_context: Annotated[ManualFieldInput | SampleFieldInput, Field(discriminator="source")] | None = None

    @model_validator(mode="after")
    def check_content(self):
        if self.image_base64 and self.sample_image:
            raise ValueError("每条消息可附带一张照片")
        if not (self.text or self.image_base64 or self.sample_image):
            raise ValueError("请输入问题或上传照片")
        return self


class LeafCandidate(BaseModel):
    label: ShortText
    name: ShortText
    prob: float = Field(ge=0, le=1, allow_inf_nan=False)


class Diagnosis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_type: Literal["classification", "detection"] = "classification"
    visualization_kind: Literal["gradcam", "detection"] = "gradcam"
    suspect: ShortText
    severity: Literal["轻度", "中度", "重度", "无法判断"]
    confidence: Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)] | None
    evidence: FindingText
    top3: list[LeafCandidate] = Field(default_factory=list, max_length=3)
    visualization_base64: str | None = Field(default=None, max_length=262144)
    heatmap_base64: str | None = Field(default=None, max_length=262144)
    agricultural_control: list[FindingText] = Field(min_length=1, max_length=6)
    chemical_control: list[FindingText] = Field(min_length=1, max_length=6)
    precautions: list[FindingText] = Field(min_length=1, max_length=6)


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4800)]
    diagnosis: Diagnosis | None = None


class AssistantReply(ModelAnswer):
    mode: ReplyMode
    model: str | None = None
    sources: list[KnowledgeSource] = Field(default_factory=list)


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    turn_count: int


class TurnView(BaseModel):
    number: int
    created_at: datetime
    question: str
    field_context: FieldSnapshot | None
    photo_kind: PhotoKind | None
    photo_url: str | None
    reply: AssistantReply


class ConversationView(ConversationSummary):
    turns: list[TurnView]


class ConversationList(BaseModel):
    items: list[ConversationSummary]
    total: int


class ConversationQuery(BaseModel):
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    page: int = Field(default=1, ge=1, le=10000)
    limit: int = Field(default=15, ge=1, le=50)

    @field_validator("start", "end")
    @classmethod
    def to_utc(cls, value: datetime | None) -> datetime | None:
        try:
            return value.astimezone(UTC) if value is not None else None
        except OverflowError as error:
            raise ValueError("时间超出 UTC 可查询范围") from error

    @model_validator(mode="after")
    def check_dates(self):
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("开始时间必须早于结束时间")
        return self


class TurnResult(BaseModel):
    conversation: ConversationSummary
    turn: TurnView


class AssistantStatus(BaseModel):
    mode: ReplyMode
    model: str | None
    model_ready: bool = False
    leaf_model_ready: bool = False
    loaded: bool = False
    requested_device: str | None = None
    active_device: str | None = None
    fallback_reason: str | None = None


class AssistantConnectionOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True, allow_inf_nan=False)

    protocol: AssistantProtocol = "openai_chat"
    address_kind: Literal["base", "endpoint"] = "base"
    address: str = Field(min_length=1, max_length=2048)
    model: str = Field(min_length=1, max_length=240)
    auth: AssistantAuth = "auto"
    key_header: str = Field(default="", max_length=80)
    system_role: AssistantSystemRole = "system"
    max_tokens: int = Field(default=1600, ge=1, le=65536)


class AssistantConnectionInput(AssistantConnectionOptions):
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    extra_headers: dict[str, SecretStr] | None = Field(default=None, max_length=32, repr=False)
    extra_body: dict[str, JsonValue] | None = Field(default=None, max_length=64, repr=False)


class AssistantConnectionView(AssistantConnectionOptions):
    has_api_key: bool
    has_extra_headers: bool
    has_extra_body: bool


class AssistantConnectionState(BaseModel):
    saved: bool
    connection: AssistantConnectionView | None = None
    status: AssistantStatus
