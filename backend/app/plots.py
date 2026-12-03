"""地块归属、默认地块以及设备绑定时段。"""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from .database import Plot, PlotBinding, insert_default_plot, now_utc
from .sessions import current_session, owner


def owned_plot(db: Session, owner_key: str | None, plot_id: str, *, active: bool = True) -> Plot:
    plot = db.get(Plot, plot_id) if owner_key is not None else None
    if plot is None or plot.owner_key != owner_key or (active and plot.archived_at is not None):
        raise HTTPException(404, "找不到该地块")
    return plot


def request_plot(connection: HTTPConnection, plot_id: str, *, active: bool = True) -> Plot:
    with connection.app.state.db() as db:
        session = current_session(db, connection)
        return owned_plot(db, owner(session) if session else None, plot_id, active=active)


def default_plot(db: Session, owner_key: str) -> Plot:
    plot = db.scalar(select(Plot).where(
        Plot.owner_key == owner_key, Plot.archived_at.is_(None),
    ).order_by(Plot.created_at, Plot.id).limit(1))
    if plot is not None:
        return plot
    # MySQL 的并发首次访问可能共享旧读视图，锁定读取得实际插入的默认地块。
    plot = db.get(Plot, insert_default_plot(db.connection(), owner_key), with_for_update=True)
    if plot.archived_at is not None:
        # 仍允许旧版调用者在省略 plot_id 时创建预测。
        plot = Plot(owner_key=owner_key, name="示范地块", kind="field", mode="simulated")
        db.add(plot)
        db.flush()
    return plot


def change_binding(db: Session, plot: Plot, previous_device: str | None):
    if previous_device == plot.device_id:
        return
    # 先锁定本次地块更新及设备唯一键，再确定交接时间。
    db.flush()
    changed_at = now_utc()
    if previous_device is not None:
        db.execute(update(PlotBinding).where(
            PlotBinding.device_id == previous_device, PlotBinding.plot_id == plot.id, PlotBinding.ended_at.is_(None),
        ).values(ended_at=changed_at))
    if plot.device_id is not None:
        db.add(PlotBinding(device_id=plot.device_id, started_at=changed_at, plot_id=plot.id))


def plot_at_sample(db: Session, device: str, sampled_at: datetime) -> str | None:
    instant = sampled_at.astimezone(UTC).replace(tzinfo=None)
    return db.scalar(select(PlotBinding.plot_id).where(
        PlotBinding.device_id == device, PlotBinding.started_at <= instant,
        (PlotBinding.ended_at.is_(None) | (PlotBinding.ended_at > instant)),
    ).order_by(PlotBinding.started_at.desc()).limit(1))
