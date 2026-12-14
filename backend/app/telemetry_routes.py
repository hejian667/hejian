"""历史遥测、告警查询和模拟采样 API。"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .api import get_current_user, get_device
from .config import Settings
from .database import Plot
from .plots import request_plot
from .schemas import AlertHistory, ApiResponse, HistoryQuery, MonitorMode, PlotId, Reading, SensorHistory
from .telemetry import DEMO_DEVICE_ID, StoreUnavailable, TelemetryTarget

router = APIRouter(tags=["遥测与告警"], dependencies=[Depends(get_current_user)])
MAX_QUERY_WINDOW = timedelta(hours=24)


def telemetry_target(
    settings: Settings, mode: MonitorMode, device: str | None, plot: Plot | None, *, history: bool = False,
) -> tuple[MonitorMode, str | TelemetryTarget]:
    if plot is None:
        return mode, DEMO_DEVICE_ID if mode == "simulated" else get_device(settings, device)
    if device is not None and device != plot.device_id:
        raise HTTPException(422, "设备与当前地块绑定不一致")
    if plot.mode == "simulated" and mode == "auto":
        mode = "simulated"
    if mode == "hardware" and not history and plot.device_id is None:
        raise HTTPException(409, "当前地块未绑定硬件设备")
    return mode, TelemetryTarget(plot.device_id, plot.id)


def hardware_reading(
    request: Request, device: str | TelemetryTarget, sampled_at: datetime | None = None,
) -> Reading:
    """读取配置设备的最新读数，或验证一键填入时选中的采样点。"""
    target = device if isinstance(device, TelemetryTarget) else TelemetryTarget(device)
    telemetry = request.app.state.telemetry
    if telemetry.store is None or not telemetry.connected:
        raise HTTPException(409, "硬件采集未连接，请检查 MQTT 或切换输入来源")
    try:
        if sampled_at is None:
            readings = telemetry.store.recent(target.device, 1, **target.store_options())
        else:
            now = datetime.now(UTC)
            stale = timedelta(seconds=request.app.state.settings.stale_seconds)
            if not now - stale <= sampled_at <= now + timedelta(seconds=30):
                raise HTTPException(409, "所选采样已过期，请重新读取设备")
            readings = telemetry.store.readings(
                target.device, sampled_at, sampled_at + datetime.resolution, 1, **target.store_options(),
            )
            if not readings or readings[0].sampled_at != sampled_at:
                raise HTTPException(409, "所选采样无法读取，请重新读取设备")
    except StoreUnavailable as error:
        raise HTTPException(503, "暂时无法读取硬件采样") from error
    if not readings or not telemetry.is_fresh(readings[0]):
        raise HTTPException(409, "无有效的硬件采样，请重新读取设备")
    return readings[0]


def history_period(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    try:
        end = end.astimezone(UTC) if end is not None else datetime.now(UTC)
        start = start.astimezone(UTC) if start is not None else end - timedelta(hours=1)
    except OverflowError as error:
        raise HTTPException(422, "时间超出可查询范围") from error
    if start >= end:
        raise HTTPException(422, "开始时间必须早于结束时间")
    if end - start > MAX_QUERY_WINDOW:
        raise HTTPException(422, "单次查询时间范围最多 24 小时")
    return start, end


def _history(request: Request, query: HistoryQuery, *, alerts: bool = False):
    start, end = history_period(query.start, query.end)
    plot = request_plot(request, query.plot_id, active=False) if query.plot_id else None
    mode, target = telemetry_target(request.app.state.settings, query.mode, query.device, plot, history=True)
    try:
        return request.app.state.telemetry.history(mode, target, start, end, query.limit, alerts=alerts)
    except StoreUnavailable as error:
        raise HTTPException(503, str(error)) from error


@router.get("/telemetry", response_model=ApiResponse[SensorHistory])
def sensor_history(request: Request, query: Annotated[HistoryQuery, Query()]):
    return ApiResponse(data=_history(request, query))


@router.get("/alerts", response_model=ApiResponse[AlertHistory])
def alert_history(request: Request, query: Annotated[HistoryQuery, Query()]):
    return ApiResponse(data=_history(request, query, alerts=True))


@router.get("/simulation", response_model=ApiResponse[SensorHistory])
def generate_simulation(
    request: Request, count: Annotated[int, Query(ge=1, le=1000)] = 12, plot_id: PlotId | None = None,
):
    if plot_id is not None:
        request_plot(request, plot_id)
        return ApiResponse(data=request.app.state.telemetry.generate_simulation(count, plot_id=plot_id))
    return ApiResponse(data=request.app.state.telemetry.generate_simulation(count))
