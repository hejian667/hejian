"""新版时序分析 API。"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.services.timeseries_service import (
    detect_anomaly_details,
    kalman_1d,
    predict_future,
)
from backend.app.telemetry import DEMO_DEVICE_ID, StoreUnavailable

router = APIRouter(prefix="/api/v2/timeseries", tags=["时序分析"])

FIELD_NAMES = {
    "temp": "temperature",
    "temperature": "temperature",
    "humidity": "humidity",
    "ph": "ph",
    "nitrogen": "nitrogen",
    "phosphorus": "phosphorus",
    "potassium": "potassium",
    "rainfall": "rainfall",
}


class AnomalyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window: list[dict[str, object]] = Field(default_factory=list)


def _selected_field(field: str) -> str:
    try:
        return FIELD_NAMES[field]
    except KeyError as error:
        raise HTTPException(422, f"不支持的传感器字段：{field}") from error


def _readings(request: Request, limit: int):
    telemetry = getattr(request.app.state, "telemetry", None)
    if telemetry is None:
        return []
    settings = getattr(request.app.state, "settings", None)
    device = settings.device_ids[0] if settings and settings.device_ids else DEMO_DEVICE_ID
    now = datetime.now(UTC)
    try:
        history = telemetry.history(
            "auto",
            device,
            now - timedelta(hours=24),
            now + timedelta(seconds=1),
            limit,
        )
    except StoreUnavailable:
        return []
    return sorted(history.items, key=lambda item: item.sampled_at)


def _forecast_readings(request: Request):
    telemetry = getattr(request.app.state, "telemetry", None)
    if telemetry is None:
        return []
    settings = getattr(request.app.state, "settings", None)
    device = settings.device_ids[0] if settings and settings.device_ids else DEMO_DEVICE_ID
    try:
        # Telemetry 已按小时窗口抽样，最多覆盖完整 24 小时历史。
        snapshot = telemetry.monitor("auto", device, 24)
    except StoreUnavailable:
        return []
    return sorted(snapshot.series, key=lambda item: item.sampled_at)


@router.get("/filtered")
def filtered_series(
    request: Request,
    field: Annotated[str, Query(min_length=1, max_length=32)] = "temp",
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
):
    selected = _selected_field(field)
    readings = _readings(request, limit)
    raw = [float(getattr(item, selected)) for item in readings if getattr(item, selected) is not None]
    return {"raw": raw, "filtered": kalman_1d(raw)}


@router.post("/anomaly")
def anomaly_detection(data: AnomalyRequest):
    return detect_anomaly_details(data.window)


@router.get("/forecast")
def forecast_series(
    request: Request,
    field: Annotated[str, Query(min_length=1, max_length=32)] = "temp",
    horizon: Annotated[int, Query(ge=1, le=24)] = 6,
):
    selected = _selected_field(field)
    # 先取较长窗口，再按采样小时保留一条，预测点对应未来小时。
    readings = _forecast_readings(request)
    hourly: dict[datetime, float] = {}
    for item in readings:
        value = getattr(item, selected)
        if value is not None:
            hour = item.sampled_at.replace(minute=0, second=0, microsecond=0)
            hourly[hour] = float(value)
    history = [hourly[key] for key in sorted(hourly)][-24:]
    try:
        forecast = predict_future(history, horizon=horizon)
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error
    return {"history": history, "forecast": forecast, "horizon": horizon}
