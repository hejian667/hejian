from datetime import UTC, datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, NonNegativeFloat, PositiveInt,
    StringConstraints, field_validator, model_validator,
)

from .config import DEVICE_PATTERN

Mode = Literal["simulated", "hardware"]
MonitorMode = Literal["auto", "simulated", "hardware"]
MonitorHours = Literal["1", "6", "24"]
DemoScenario = Literal["cycle", "heat", "normal"]
FallbackReason = Literal["offline", "unconfigured", "store_unavailable"]
Source = Literal["manual", "simulated", "hardware"]
PredictionKind = Literal["combined", "recommendation", "yield"]
Crop = Literal["rice", "corn", "wheat", "soybean", "potato", "rapeseed"]
RecommendationCrop = Literal[
    "apple", "banana", "blackgram", "chickpea", "coconut", "coffee", "cotton",
    "grapes", "jute", "kidneybeans", "lentil", "maize", "mango", "mothbeans",
    "mungbean", "muskmelon", "orange", "papaya", "pigeonpeas", "pomegranate",
    "rice", "watermelon", "corn", "wheat", "soybean", "potato", "rapeseed",
]
DeviceId = Annotated[str, StringConstraints(pattern=DEVICE_PATTERN)]
PredictionId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
PlotId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
PlotName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Rainfall = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False, description="降雨量，mm")]
SoilPh = Annotated[float, Field(ge=0, le=14, description="土壤 pH")]
Pesticide = Annotated[
    float, Field(strict=True, ge=0, allow_inf_nan=False, description="农药有效成分累计用量，kg/ha")
]
Nickname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=24)]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=120,
        pattern=r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$",
    ),
]


Payload = TypeVar("Payload")


class ApiResponse(BaseModel, Generic[Payload]):
    code: int = 0
    message: str = "成功"
    data: Payload


class FieldError(BaseModel):
    loc: list[str | int]
    message: str


class ValidationDetails(BaseModel):
    errors: list[FieldError]


class EnvironmentFeatures(BaseModel):
    """硬件采集和两种模型共用的温湿度与养分量程。"""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    temperature: float = Field(ge=-40, le=85, description="空气温度，℃")
    humidity: float = Field(ge=0, le=100, description="空气相对湿度，%RH")
    nitrogen: float = Field(ge=0, le=1999, description="土壤氮，mg/kg")
    phosphorus: float = Field(ge=0, le=1999, description="土壤磷，mg/kg")
    potassium: float = Field(ge=0, le=1999, description="土壤钾，mg/kg")

    @field_validator("*", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("采样值必须为数值")
        return value


class Features(EnvironmentFeatures):
    ph: SoilPh


# 保留既有采样和推荐演示模型的列顺序。
FEATURES = ("temperature", "humidity", "ph", "nitrogen", "phosphorus", "potassium")


class YieldFeatures(EnvironmentFeatures):
    rainfall: Rainfall


class YieldInputs(YieldFeatures):
    """XGBoost 产量模型特征，单位与训练 CSV 保持一致。"""

    crop: Crop
    pesticide_kg_ha: Pesticide


class SensorValues(Features):
    # 旧固件和旧时序点仍只有六项指标，带雨量计的设备可额外上报降雨量。
    rainfall: Rainfall | None = None


class TelemetryValues(Features):
    """允许硬件暂缺尚未标定的养分，同时要求空气数据和 pH 有效。"""

    nitrogen: float | None = Field(default=None, ge=0, le=1999, description="土壤氮，mg/kg")
    phosphorus: float | None = Field(default=None, ge=0, le=1999, description="土壤磷，mg/kg")
    potassium: float | None = Field(default=None, ge=0, le=1999, description="土壤钾，mg/kg")
    rainfall: Rainfall | None = None


class RecommendationFeatures(SensorValues):
    rainfall: Rainfall


class Reading(TelemetryValues):
    sampled_at: AwareDatetime


class MqttPacket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: DeviceId
    sampled_at: AwareDatetime
    values: TelemetryValues

    @field_validator("sampled_at")
    @classmethod
    def normalize_sample_time(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as error:
            raise ValueError("采样时间超出 UTC 可表示范围") from error


class ThresholdAlert(BaseModel):
    metric: str
    direction: Literal["low", "high"]
    value: float
    limit: float


class AlertSample(BaseModel):
    sampled_at: AwareDatetime
    alerts: list[ThresholdAlert]


class HistoryQuery(BaseModel):
    mode: MonitorMode = "auto"
    device: DeviceId | None = None
    plot_id: PlotId | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    limit: int = Field(default=120, ge=1, le=1000)


class SensorHistory(BaseModel):
    source: Mode
    device_id: str | None
    plot_id: PlotId | None = None
    fallback_reason: FallbackReason | None = None
    items: list[Reading]


class AlertHistory(BaseModel):
    source: Mode
    device_id: str | None
    plot_id: PlotId | None = None
    fallback_reason: FallbackReason | None = None
    items: list[AlertSample]


class MonitorDevice(BaseModel):
    device_id: DeviceId
    online: bool
    last_sampled_at: AwareDatetime | None = None


class MonitorResponse(BaseModel):
    mode: Mode
    device_id: str | None
    plot_id: PlotId | None = None
    status: Literal["live", "offline", "unconfigured", "store_unavailable"]
    broker_connected: bool
    latest: Reading | None
    recent: list[Reading]
    series: list[Reading]
    alerts: list[ThresholdAlert] = Field(default_factory=list)
    devices: list[MonitorDevice] = Field(default_factory=list)
    fallback_reason: FallbackReason | None = None


class ManualRecommendationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["manual"]
    plot_id: PlotId | None = None
    features: RecommendationFeatures


class ManualInput(ManualRecommendationInput):
    crop: Crop | None = None
    pesticide_kg_ha: Pesticide | None = None


class SampleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Mode
    plot_id: PlotId | None = None
    device_id: DeviceId | None = None
    sampled_at: AwareDatetime | None = None
    rainfall: Rainfall | None = None

    @field_validator("sampled_at")
    @classmethod
    def normalize_sample_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        try:
            return value.astimezone(UTC)
        except OverflowError as error:
            raise ValueError("采样时间超出 UTC 可表示范围") from error


class MonitorInput(SampleInput):
    crop: Crop | None = None
    pesticide_kg_ha: Pesticide | None = None


class ManualYieldInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["manual"]
    plot_id: PlotId | None = None
    features: YieldFeatures
    crop: Crop
    pesticide_kg_ha: Pesticide


class SampleYieldInput(SampleInput):
    crop: Crop
    pesticide_kg_ha: Pesticide | None = None


PredictionInput = Annotated[ManualInput | MonitorInput, Field(discriminator="source")]
RecommendationInput = Annotated[ManualRecommendationInput | SampleInput, Field(discriminator="source")]
YieldPredictionInput = Annotated[ManualYieldInput | SampleYieldInput, Field(discriminator="source")]


class Recommendation(BaseModel):
    crop: RecommendationCrop
    score: float


class PlantingWindow(BaseModel):
    operation: str
    period: str
    conditions: str


class StageFertilizer(BaseModel):
    applications: int = Field(ge=0)
    # 单次纯养分用量，顺序为 N、P₂O₅、K₂O。质量单位由作物模板指定。
    per_application: tuple[NonNegativeFloat, NonNegativeFloat, NonNegativeFloat]
    instructions: str

    @model_validator(mode="after")
    def check_schedule(self):
        if bool(self.applications) != any(self.per_application):
            raise ValueError("施肥次数与单次参考用量不一致")
        return self


class StageIrrigation(BaseModel):
    check_days: tuple[PositiveInt, PositiveInt]
    instructions: str
    supplemental: bool = True

    @field_validator("check_days")
    @classmethod
    def check_interval(cls, days: tuple[int, int]) -> tuple[int, int]:
        if days[0] > days[1]:
            raise ValueError("灌溉巡查周期的上下限顺序有误")
        return days


class PlantingStage(BaseModel):
    name: str
    timing: str
    fertilizer: StageFertilizer
    irrigation: StageIrrigation
    risks: list[str] = Field(min_length=1)
    prevention: str


class PlantingReference(BaseModel):
    title: str
    url: HttpUrl


class PlantingTemplate(BaseModel):
    crop_name: str
    scope: str
    window: PlantingWindow
    fertilizer_unit: Literal["kg/亩", "kg/ha", "g/株"]
    stages: list[PlantingStage] = Field(min_length=4)
    harvest: str


class PlantingNote(BaseModel):
    topic: str
    text: str


class PlantingPlan(PlantingTemplate):
    crop: RecommendationCrop
    knowledge_version: str
    field_notes: list[PlantingNote]
    application_basis: str
    references: list[PlantingReference]


class PredictionResult(BaseModel):
    id: str
    created_at: datetime
    source: Source
    plot_id: PlotId | None = None
    plot_name: str | None = None
    kind: PredictionKind = "combined"
    device_id: str | None
    sampled_at: datetime | None
    features: SensorValues | YieldFeatures
    input_crop: Crop | None = None
    pesticide_kg_ha: Pesticide | None = None
    recommendations: list[Recommendation] = Field(default_factory=list)
    yield_crop: Crop | None = None
    yield_kg_ha: float | None = None
    yield_r2_cv: float | None = None
    yield_rmse_cv_kg_ha: float | None = None
    optimization_advice: list[str] = Field(default_factory=list)
    planting_plan: PlantingPlan | None = None
    model_version: str
    model_data: Literal["kaggle", "synthetic", "csv"]
    yield_model_data: Literal["synthetic", "csv"] | None = None
    yield_model_version: str | None = None


class PredictionFilters(BaseModel):
    source: Source | None = None
    kind: PredictionKind | None = None
    plot_id: PlotId | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None

    @field_validator("start", "end")
    @classmethod
    def normalize_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        try:
            return value.astimezone(UTC)
        except OverflowError as error:
            raise ValueError("预测时间超出 UTC 可表示范围") from error

    @model_validator(mode="after")
    def check_period(self):
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("开始时间必须早于结束时间")
        return self


class PredictionHistoryQuery(PredictionFilters):
    page: int = Field(default=1, ge=1, le=10000)
    limit: int = Field(default=10, ge=1, le=50)


class PredictionExportQuery(PredictionFilters):
    prediction_id: PredictionId | None = None


class PredictionHistory(BaseModel):
    items: list[PredictionResult]
    total: int


class PredictionDeleted(BaseModel):
    id: PredictionId


class PlotFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PlotName
    kind: Literal["field", "greenhouse"]
    mode: Mode
    device_id: DeviceId | None = None


class PlotInput(PlotFields):
    @model_validator(mode="after")
    def validate_binding(self):
        if self.mode == "hardware" and self.device_id is None:
            raise ValueError("硬件地块需要绑定采集设备")
        if self.mode == "simulated" and self.device_id is not None:
            raise ValueError("模拟地块使用独立虚拟采样，请清除硬件设备")
        return self


class PlotView(PlotFields):
    id: PlotId
    created_at: AwareDatetime
    updated_at: AwareDatetime
    archived_at: AwareDatetime | None
    has_hardware_history: bool


class PlotRoster(BaseModel):
    items: list[PlotView]
    available_devices: list[DeviceId]


class PlotStatsQuery(BaseModel):
    mode: MonitorMode = "auto"
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None


class PlotStats(BaseModel):
    plot_id: PlotId
    start: AwareDatetime
    end: AwareDatetime
    source: Mode
    fallback_reason: FallbackReason | None = None
    prediction_count: int
    sample_count: int
    alert_sample_count: int


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    password: str = Field(min_length=8, max_length=128)


class AdminCreateAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    nickname: Nickname
    password: str = Field(min_length=12, max_length=128)


class AccountStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class AccountPasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=12, max_length=128)


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nickname: Nickname


class AccountName(BaseModel):
    nickname: str


class AccountUser(AccountName):
    email: str
    created_at: AwareDatetime
    is_admin: bool = False
    is_active: bool = True


class AccountProfile(BaseModel):
    user: AccountUser | None
    prediction_count: int
    admin_setup_required: bool = False


class AdminAccount(BaseModel):
    id: str
    nickname: str
    email: str
    created_at: AwareDatetime
    is_admin: bool
    is_active: bool


class AdminAccountList(BaseModel):
    items: list[AdminAccount]
    total: int
    page: int
    limit: int


class AccountAuditEntry(BaseModel):
    id: str
    actor_email: str
    target_email: str
    action: str
    created_at: AwareDatetime


class AccountAuditList(BaseModel):
    items: list[AccountAuditEntry]
    total: int


class Health(BaseModel):
    status: Literal["ok"]
    device_ids: list[str]
    virtual_device_ids: list[str]
    hardware_configured: bool
    broker_connected: bool
    stale_seconds: int
    simulation_interval_seconds: int

