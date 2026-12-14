import asyncio
import re
from contextlib import aclosing, asynccontextmanager
from datetime import UTC
from typing import Literal

from anyio import create_task_group
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased
from starlette.websockets import WebSocketDisconnect

from app.api.disease import router as disease_router
from app.api.explain import router as explain_router
from app.api.rag import router as rag_router
from app.api.timeseries import router as timeseries_router
from .api import CurrentUser, DB, ERROR_RESPONSES, get_current_user, install_error_handlers
from .agricultural_knowledge import KnowledgeResults, browse_knowledge, load_agricultural_knowledge
from .assistant_routes import router as assistant_router
from .config import Settings
from .database import AccountAudit, BrowserSession, Prediction, User, open_database
from .model import train_models
from .planting_plan import load_planting_knowledge
from .plot_routes import router as plot_router
from .plots import plot_at_sample, request_plot
from .prediction_routes import router as prediction_router
from .recommendation import CropRecommender
from .schemas import (
    AccountAuditEntry, AccountAuditList, AccountName, AccountPasswordReset, AccountProfile, AccountStatusUpdate,
    AdminAccount, AdminAccountList, AdminCreateAccount, ApiResponse, DemoScenario, DeviceId, Health, Login,
    MonitorHours, MonitorMode, MonitorResponse, PlotId, ProfileUpdate,
)
from .sessions import (
    COOKIE_NAME, DUMMY_HASH, change_session, current_session, owner, password_hasher,
)
from .telemetry import SAMPLE_SECONDS, Telemetry
from .telemetry_routes import router as telemetry_router, telemetry_target


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    load_planting_knowledge()
    load_agricultural_knowledge()
    engine, app.state.db = open_database(settings)
    try:
        initialize_admin(app.state.db, settings)
        crop_model = CropRecommender.load(settings.crop_model_path)
        app.state.models = train_models(
            settings.model_csv, crop_model, settings.yield_model_path
        )
        app.state.settings = settings
        def resolve_plot(packet):
            with app.state.db() as db:
                return plot_at_sample(db, packet.device_id, packet.sampled_at)

        telemetry = Telemetry(settings, resolve_plot)
        app.state.telemetry = telemetry
        try:
            telemetry.start()
            yield
        finally:
            await asyncio.to_thread(telemetry.close)
    finally:
        engine.dispose()


def initialize_admin(factory, settings: Settings):
    """Promote the configured existing account or create it on first startup."""
    if not settings.admin_email:
        return

    with factory() as db:
        user = db.scalar(select(User).where(User.email == settings.admin_email))
        created = False
        if user is None:
            password = settings.admin_password.get_secret_value()
            if not password:
                raise RuntimeError(
                    "管理员账号不存在。请设置 AGRI_ADMIN_EMAIL 和 AGRI_ADMIN_PASSWORD 后重启"
                )
            user = User(
                email=settings.admin_email,
                nickname="系统管理员",
                password_hash=password_hasher.hash(password),
                is_admin=False,
            )
            db.add(user)
            try:
                db.flush()
                created = True
            except IntegrityError:
                db.rollback()
                user = db.scalar(select(User).where(User.email == settings.admin_email))
                if user is None:
                    raise
        was_admin = user.is_admin
        previous_admins = db.scalars(
            select(User).where(User.is_admin.is_(True), User.id != user.id)
        ).all()
        for previous_admin in previous_admins:
            previous_admin.is_admin = False
            db.add(AccountAudit(
                actor_id=user.id, target_id=previous_admin.id, action="admin_role_removed",
            ))
        user.is_admin = True
        user.is_active = True
        if created or not was_admin:
            db.add(AccountAudit(
                actor_id=user.id, target_id=user.id, action="admin_initialized",
            ))
        db.commit()


def public_profile(db: Session, request: Request):
    session = current_session(db, request)
    user = db.get(User, session.user_id) if session and session.user_id else None
    count = db.scalar(select(func.count()).select_from(Prediction).where(Prediction.owner_key == owner(session))) if session else 0
    has_admin = db.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True))) > 0
    return {
        "user": {
            "nickname": user.nickname, "email": user.email,
            "created_at": user.created_at.replace(tzinfo=UTC),
            "is_admin": user.is_admin,
            "is_active": user.is_active,
        } if user else None,
        "prediction_count": count,
        "admin_setup_required": not has_admin,
    }


def require_admin(db: Session, request: Request) -> User:
    session = current_session(db, request)
    user = db.get(User, session.user_id) if session and session.user_id else None
    if user is None or not user.is_active:
        raise HTTPException(401, "请先登录")
    if not user.is_admin:
        raise HTTPException(403, "只有管理员可以管理用户账号")
    return user


def record_account_action(db: Session, actor: User, target: User, action: str):
    db.add(AccountAudit(actor_id=actor.id, target_id=target.id, action=action))


api = APIRouter(prefix="/api", responses=ERROR_RESPONSES)


@api.get("/health", response_model=ApiResponse[Health], tags=["平台状态"])
def health(request: Request):
    settings: Settings = request.app.state.settings
    telemetry: Telemetry = request.app.state.telemetry
    return ApiResponse(data={
        "status": "ok",
        "device_ids": settings.device_ids,
        "virtual_device_ids": settings.virtual_device_ids,
        "hardware_configured": telemetry.ingestor is not None,
        "broker_connected": telemetry.connected,
        "stale_seconds": settings.stale_seconds,
        "simulation_interval_seconds": SAMPLE_SECONDS,
    })


@api.get("/model", response_model=ApiResponse[dict], tags=["平台状态"])
def model_info(request: Request, _user: CurrentUser):
    return ApiResponse(data=request.app.state.models.info)


@api.get("/knowledge", response_model=ApiResponse[KnowledgeResults], tags=["农业知识库"])
def agricultural_knowledge(_user: CurrentUser, q: str = Query(default="", max_length=160)):
    return ApiResponse(data=browse_knowledge(q))


@api.get("/monitor", response_model=ApiResponse[MonitorResponse], tags=["遥测与告警"])
def monitor(
    request: Request, _user: CurrentUser, mode: MonitorMode = "auto", device: DeviceId | None = None,
    hours: MonitorHours = "6", scenario: DemoScenario = "cycle", plot_id: PlotId | None = None,
):
    plot = request_plot(request, plot_id) if plot_id else None
    selected, target = telemetry_target(request.app.state.settings, mode, device, plot)
    return ApiResponse(data=request.app.state.telemetry.monitor(selected, target, int(hours), scenario))


@api.websocket("/monitor/stream")
async def monitor_stream(
    websocket: WebSocket, mode: MonitorMode = "auto", device: DeviceId | None = None,
    hours: MonitorHours = "6", scenario: DemoScenario = "cycle", plot_id: PlotId | None = None,
):
    try:
        with websocket.app.state.db() as db:
            get_current_user(websocket, db)
    except HTTPException as error:
        await websocket.close(code=1008, reason=error.detail)
        return

    def resolve_target():
        plot = request_plot(websocket, plot_id) if plot_id else None
        return telemetry_target(websocket.app.state.settings, mode, device, plot)

    try:
        selected, target = await asyncio.to_thread(resolve_target)
    except HTTPException as error:
        await websocket.close(code=1008, reason=error.detail)
        return
    await websocket.accept()
    telemetry: Telemetry = websocket.app.state.telemetry

    async with create_task_group() as tasks:
        async def send_snapshots():
            try:
                async with aclosing(telemetry.stream(selected, target, int(hours), scenario)) as stream:
                    async for snapshot in stream:
                        if plot_id is not None:
                            # 编辑设备、删除地块或退出后关闭旧订阅，前端会重新连接。
                            if await asyncio.to_thread(resolve_target) != (selected, target):
                                raise HTTPException(409, "地块配置已更新")
                        await websocket.send_json(ApiResponse(data=snapshot).model_dump(mode="json"))
            except HTTPException as error:
                await websocket.close(code=1008, reason=error.detail)
                tasks.cancel_scope.cancel()
            except WebSocketDisconnect:
                tasks.cancel_scope.cancel()

        tasks.start_soon(send_snapshots)
        # 即使设备暂时不发新数据，也及时注销离开页面的客户端。
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass
        tasks.cancel_scope.cancel()


@api.get("/auth/me", response_model=ApiResponse[AccountProfile], tags=["账户"])
def me(request: Request, db: DB):
    return ApiResponse(data=public_profile(db, request))


@api.post("/auth/users", response_model=ApiResponse[AccountName], status_code=201, tags=["账户管理"])
def create_account(data: AdminCreateAccount, request: Request, db: DB):
    admin = require_admin(db, request)
    user = User(
        email=data.email, nickname=data.nickname, password_hash=password_hasher.hash(data.password)
    )
    db.add(user)
    try:
        db.flush()
        record_account_action(db, admin, user, "account_created")
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "邮箱已注册，可直接登录") from error
    return ApiResponse(data=AccountName(nickname=user.nickname))


@api.get("/auth/users", response_model=ApiResponse[AdminAccountList], tags=["账户管理"])
def list_accounts(
    request: Request, db: DB, q: str = Query(default="", max_length=120),
    page: int = Query(default=1, ge=1), limit: int = Query(default=20, ge=1, le=100),
):
    require_admin(db, request)
    statement = select(User).where(User.is_admin.is_(False))
    search = q.strip()
    if search:
        statement = statement.where(or_(
            User.email.ilike(f"%{search}%"), User.nickname.ilike(f"%{search}%"),
        ))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    users = db.scalars(
        statement.order_by(User.created_at.desc(), User.id).offset((page - 1) * limit).limit(limit)
    ).all()
    return ApiResponse(data=AdminAccountList(
        items=[AdminAccount(
            id=user.id, nickname=user.nickname, email=user.email,
            created_at=user.created_at.replace(tzinfo=UTC), is_admin=user.is_admin, is_active=user.is_active,
        ) for user in users],
        total=total, page=page, limit=limit,
    ))


@api.patch(
    "/auth/users/{user_id}/status", response_model=ApiResponse[AdminAccount], tags=["账户管理"],
)
def set_account_status(
    user_id: str, data: AccountStatusUpdate, request: Request, db: DB,
):
    admin = require_admin(db, request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "找不到该用户账号")
    if user.is_admin:
        raise HTTPException(409, "管理员账号状态须通过服务器配置管理")
    if user.is_active != data.is_active:
        user.is_active = data.is_active
        if not data.is_active:
            db.execute(delete(BrowserSession).where(BrowserSession.user_id == user.id))
            action = "account_disabled"
        else:
            action = "account_enabled"
        record_account_action(db, admin, user, action)
        db.commit()
    return ApiResponse(data=AdminAccount(
        id=user.id, nickname=user.nickname, email=user.email,
        created_at=user.created_at.replace(tzinfo=UTC), is_admin=user.is_admin, is_active=user.is_active,
    ))


@api.post(
    "/auth/users/{user_id}/password", response_model=ApiResponse[None], tags=["账户管理"],
)
def reset_account_password(
    user_id: str, data: AccountPasswordReset, request: Request, db: DB,
):
    admin = require_admin(db, request)
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "找不到该用户账号")
    if user.is_admin:
        raise HTTPException(409, "管理员密码须通过服务器配置管理")
    user.password_hash = password_hasher.hash(data.password)
    db.execute(delete(BrowserSession).where(BrowserSession.user_id == user.id))
    record_account_action(db, admin, user, "password_reset")
    db.commit()
    return ApiResponse(message="密码已重置，用户需要使用新密码重新登录", data=None)


@api.get("/auth/audit", response_model=ApiResponse[AccountAuditList], tags=["账户管理"])
def account_audit(
    request: Request, db: DB, page: int = Query(default=1, ge=1), limit: int = Query(default=50, ge=1, le=100),
):
    require_admin(db, request)
    actor = aliased(User)
    target = aliased(User)
    total = db.scalar(select(func.count()).select_from(AccountAudit)) or 0
    rows = db.execute(
        select(AccountAudit, actor.email, target.email)
        .join(actor, AccountAudit.actor_id == actor.id)
        .join(target, AccountAudit.target_id == target.id)
        .order_by(AccountAudit.created_at.desc(), AccountAudit.id)
        .offset((page - 1) * limit).limit(limit)
    ).all()
    return ApiResponse(data=AccountAuditList(items=[
        AccountAuditEntry(
            id=entry.id, actor_email=actor_email, target_email=target_email,
            action=entry.action, created_at=entry.created_at.replace(tzinfo=UTC),
        )
        for entry, actor_email, target_email in rows
    ], total=total))


@api.post("/auth/login", response_model=ApiResponse[AccountName], tags=["账户"])
def login(data: Login, request: Request, response: Response, db: DB):
    user = db.scalar(select(User).where(User.email == data.email))
    valid = password_hasher.verify(data.password, user.password_hash if user else DUMMY_HASH)
    if user is None:
        raise HTTPException(404, "未找到此账号，请联系管理员确认账号是否已创建")
    if not user.is_active:
        raise HTTPException(403, "此账号尚未启用，请联系管理员启用后登录")
    if not valid:
        raise HTTPException(401, "密码不正确，请重试")
    change_session(db, request, response, request.app.state.settings, user)
    db.commit()
    return ApiResponse(data=AccountName(nickname=user.nickname))


@api.post("/auth/logout", response_model=ApiResponse[None], tags=["账户"])
def logout(request: Request, response: Response, db: DB):
    session = current_session(db, request)
    if session:
        db.delete(session)
        db.commit()
    response.delete_cookie(COOKIE_NAME, httponly=True, secure=request.app.state.settings.cookie_secure)
    return ApiResponse(message="已退出登录", data=None)


@api.patch("/auth/me", response_model=ApiResponse[AccountProfile], tags=["账户"])
def edit_profile(data: ProfileUpdate, request: Request, db: DB):
    session = current_session(db, request)
    if session is None or session.user_id is None:
        raise HTTPException(401, "请先登录")
    user = db.get(User, session.user_id)
    user.nickname = data.nickname
    db.commit()
    return ApiResponse(data=public_profile(db, request))


api.include_router(prediction_router)
api.include_router(telemetry_router)
api.include_router(assistant_router)
api.include_router(plot_router)


class FrontendAssets(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        # Vite 在内容改变时生成新文件名，旧标签页仍可复用原资源。
        if response.status_code in (200, 304) and re.search(r"-[\w-]{8}\.[a-z0-9]+$", path, re.ASCII):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def create_app() -> FastAPI:
    app = FastAPI(title="禾见智慧农业预测平台", version="2.0.0", lifespan=lifespan)
    install_error_handlers(app)
    app.include_router(api)
    auth_required = [Depends(get_current_user)]
    app.include_router(disease_router, dependencies=auth_required)
    app.include_router(explain_router, dependencies=auth_required)
    app.include_router(timeseries_router, dependencies=auth_required)
    app.include_router(rag_router, dependencies=auth_required)
    frontend = Settings().frontend_dir
    assets = frontend / "assets"
    if (frontend / "index.html").is_file() and assets.is_dir():
        app.mount("/assets", FrontendAssets(directory=assets), name="assets")

        @app.get("/", include_in_schema=False)
        def home():
            return FileResponse(frontend / "index.html", headers={"Cache-Control": "no-cache"})

        @app.get("/{file_name}", include_in_schema=False)
        def public_asset(file_name: Literal["terraces.jpg", "favicon.svg"]):
            return FileResponse(frontend / file_name)
    else:
        @app.get("/", include_in_schema=False)
        def api_home():
            return {"name": "禾见", "docs": "/docs", "health": "/api/health"}
    return app


app = create_app()
