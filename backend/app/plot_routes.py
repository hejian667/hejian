"""地块管理与按地块统计。"""

from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from .api import DB, get_device
from .database import BrowserSession, Plot, PlotBinding, Prediction, now_utc
from .plots import change_binding, default_plot, owned_plot
from .schemas import ApiResponse, PlotId, PlotInput, PlotRoster, PlotStats, PlotStatsQuery, PlotView
from .sessions import current_session, issue_session, owner
from .telemetry import StoreUnavailable
from .telemetry_routes import history_period, telemetry_target

router = APIRouter(prefix="/plots", tags=["地块与温室"])


def _has_binding(plot_id):
    return select(PlotBinding.plot_id).where(PlotBinding.plot_id == plot_id).exists()


def _view(plot: Plot, has_hardware_history: bool) -> PlotView:
    return PlotView(
        id=plot.id, name=plot.name, kind=plot.kind, mode=plot.mode, device_id=plot.device_id,
        created_at=plot.created_at.replace(tzinfo=UTC), updated_at=plot.updated_at.replace(tzinfo=UTC),
        archived_at=plot.archived_at.replace(tzinfo=UTC) if plot.archived_at else None,
        has_hardware_history=has_hardware_history,
    )


def _session_plot(db: Session, request: Request, plot_id: str, *, active: bool = True) -> Plot:
    session = current_session(db, request)
    return owned_plot(db, owner(session) if session else None, plot_id, active=active)


def _check_device(data: PlotInput, request: Request, session: BrowserSession):
    if data.device_id is not None:
        if session.user_id is None:
            raise HTTPException(401, "请登录后绑定硬件设备")
        get_device(request.app.state.settings, data.device_id)


def _save(db: Session, plot: Plot, previous_device: str | None):
    try:
        change_binding(db, plot, previous_device)
        db.commit()
    except StaleDataError as error:
        db.rollback()
        raise HTTPException(409, "地块已被更新，请刷新后重试") from error
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "该设备已经绑定到其他地块") from error


@router.get("", response_model=ApiResponse[PlotRoster])
def list_plots(request: Request, response: Response, db: DB):
    settings = request.app.state.settings
    session = current_session(db, request) or issue_session(db, response, settings)
    owner_key = owner(session)
    query = select(Plot, _has_binding(Plot.id)).where(Plot.owner_key == owner_key).order_by(Plot.created_at, Plot.id)
    rows = db.execute(query).all()
    if not rows:
        rows = [(default_plot(db, owner_key), False)]
        db.commit()
    occupied = set(db.scalars(select(Plot.device_id).where(Plot.device_id.is_not(None)))) if session.user_id else set()
    return ApiResponse(data=PlotRoster(
        items=[_view(plot, was_bound) for plot, was_bound in rows],
        available_devices=[device for device in settings.device_ids if device not in occupied] if session.user_id else [],
    ))


@router.post("", status_code=201, response_model=ApiResponse[PlotView])
def create_plot(data: PlotInput, request: Request, response: Response, db: DB):
    session = current_session(db, request) or issue_session(db, response, request.app.state.settings)
    _check_device(data, request, session)
    plot = Plot(owner_key=owner(session), **data.model_dump())
    db.add(plot)
    _save(db, plot, None)
    return ApiResponse(data=_view(plot, plot.device_id is not None))


@router.get("/{plot_id}", response_model=ApiResponse[PlotView])
def get_plot(plot_id: PlotId, request: Request, db: DB):
    plot = _session_plot(db, request, plot_id, active=False)
    return ApiResponse(data=_view(plot, db.scalar(select(_has_binding(plot.id)))))


@router.put("/{plot_id}", response_model=ApiResponse[PlotView])
def update_plot(plot_id: PlotId, data: PlotInput, request: Request, db: DB):
    session = current_session(db, request)
    plot = owned_plot(db, owner(session) if session else None, plot_id)
    _check_device(data, request, session)
    previous_device = plot.device_id
    for field, value in data.model_dump().items():
        setattr(plot, field, value)
    plot.updated_at = now_utc()
    _save(db, plot, previous_device)
    return ApiResponse(data=_view(plot, db.scalar(select(_has_binding(plot.id)))))


@router.delete("/{plot_id}", response_model=ApiResponse[PlotView])
def delete_plot(plot_id: PlotId, request: Request, db: DB):
    plot = _session_plot(db, request, plot_id)
    previous_device = plot.device_id
    plot.device_id = None
    plot.archived_at = plot.updated_at = now_utc()
    _save(db, plot, previous_device)
    return ApiResponse(message="地块已删除，历史记录已保留", data=_view(plot, db.scalar(select(_has_binding(plot.id)))))


@router.get("/{plot_id}/stats", response_model=ApiResponse[PlotStats])
def plot_statistics(plot_id: PlotId, request: Request, db: DB, query: Annotated[PlotStatsQuery, Query()]):
    plot = _session_plot(db, request, plot_id, active=False)
    start, end = history_period(query.start, query.end)
    mode, target = telemetry_target(request.app.state.settings, query.mode, None, plot, history=True)
    predictions = db.scalar(select(func.count()).select_from(Prediction).where(
        Prediction.owner_key == plot.owner_key, Prediction.plot_id == plot.id,
        Prediction.created_at >= start.replace(tzinfo=None), Prediction.created_at < end.replace(tzinfo=None),
    ))
    try:
        source, reason, (samples, alerts) = request.app.state.telemetry.statistics(mode, target, start, end)
    except StoreUnavailable as error:
        raise HTTPException(503, str(error)) from error
    return ApiResponse(data=PlotStats(
        plot_id=plot.id, start=start, end=end, source=source, fallback_reason=reason,
        prediction_count=predictions, sample_count=samples, alert_sample_count=alerts,
    ))
