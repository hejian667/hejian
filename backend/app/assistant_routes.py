"""农业助手 API。历史和照片只允许会话所属账户访问。"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .api import DB
from .assistant_model import (
    PHOTO_QUESTION, SAMPLE_PHOTO, SAMPLE_QUESTION, AssistantExchange, clean_upload,
)
from .assistant_schemas import (
    MAX_CONVERSATION_TURNS, MAX_ENCODED_PHOTO, AssistantConnectionInput, AssistantConnectionState, AssistantReply,
    AssistantStatus, ConversationList, ConversationQuery, ConversationSummary, ConversationView, FieldSnapshot,
    FieldValues, ManualFieldInput, PhotoKind, SampleFieldInput, TurnInput, TurnResult, TurnView,
)
from .database import AssistantConversation, AssistantTurn, Prediction, new_id, now_utc
from .plots import owned_plot
from .prediction_routes import plot_snapshot, snapshot_query
from .schemas import ApiResponse, DeviceId, PlotId, PredictionId, PredictionResult, Source
from .sessions import current_session
from .telemetry import simulated_sample, simulation_device_id, simulation_time
from .telemetry_routes import hardware_reading, telemetry_target
from app.services import local_assistant, local_llm_service, rag_service

HISTORY_TURNS = 6
MAX_REQUEST_BYTES = MAX_ENCODED_PHOTO + 32768
MAX_CONNECTION_BYTES = 16 * 1024
PRIVATE_IMAGE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


class AssistantRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        is_turn = self.path.endswith("/turns")

        async def handle(request: Request):
            if request.method in ("POST", "PUT"):
                receive = request.receive
                size = 0
                limit = MAX_REQUEST_BYTES if is_turn else MAX_CONNECTION_BYTES

                async def limited_receive():
                    nonlocal size
                    message = await receive()
                    size += len(message.get("body", b""))
                    if size > limit:
                        detail = "请求超出大小限制，照片最多 5 MB" if is_turn else "请求超出大小限制"
                        raise HTTPException(413, detail)
                    return message

                request = Request(request.scope, receive=limited_receive)
            response = await handler(request)
            response.headers.setdefault("Cache-Control", "private, no-store")
            return response

        return handle


router = APIRouter(prefix="/assistant", tags=["AI 农业问答助手"], route_class=AssistantRoute)


def require_user(request: Request, db: DB) -> str:
    session = current_session(db, request)
    if session is None or session.user_id is None:
        raise HTTPException(401, "请先登录，图文对话将保存在当前账户")
    return session.user_id


UserId = Annotated[str, Depends(require_user)]


def _answer(
    request: Request,
    token: bytes | None,
    exchange: AssistantExchange,
    history: list[AssistantExchange],
    answer_mode: str,
):
    """Run the selected local Qwen or retrieval-only answer path."""
    del request, token
    try:
        return local_assistant.answer(exchange, history, answer_mode)
    except (rag_service.IndexUnavailable, rag_service.LocalModelUnavailable) as error:
        raise HTTPException(
            503,
            "所选本地问答服务未就绪，请检查 Qwen 模型或知识库索引。",
        ) from error


def _field_values(values: dict) -> FieldValues:
    return FieldValues.model_validate({key: values[key] for key in FieldValues.model_fields if key in values})


def _prediction_field(
    db: Session, user_id: str, prediction_id: str | None, plot_id: str | None = None,
) -> FieldSnapshot:
    query = snapshot_query(Prediction.owner_key == user_id)
    if plot_id is not None:
        owned_plot(db, user_id, plot_id, active=False)
        query = query.where(Prediction.plot_id == plot_id)
    if prediction_id is not None:
        query = query.where(Prediction.id == prediction_id)
    else:
        query = query.where(Prediction.source == "manual")
    row = db.execute(query.limit(1)).first()
    if row is None:
        raise HTTPException(404, "找不到该预测记录" if prediction_id else "未找到手动预测记录，可直接填写地块参数")
    prediction = PredictionResult.model_validate(plot_snapshot(row))
    return FieldSnapshot(
        source=prediction.source, values=_field_values(prediction.features.model_dump()), crop=prediction.input_crop,
        plot_id=prediction.plot_id, plot_name=prediction.plot_name,
        suggested_crop=prediction.recommendations[0].crop if prediction.recommendations else None,
        device_id=prediction.device_id, sampled_at=prediction.sampled_at, prediction_id=prediction.id,
        rainfall_manual=None if prediction.source != "manual" else False,
    )


def _sample_field(
    data: SampleFieldInput, request: Request, db: Session, user_id: str,
) -> FieldSnapshot:
    if data.prediction_id is not None:
        field = _prediction_field(db, user_id, data.prediction_id, data.plot_id)
        if field.source != data.source:
            raise HTTPException(422, "预测记录与所选地块来源不一致")
    else:
        plot = owned_plot(db, user_id, data.plot_id) if data.plot_id else None
        if data.source == "hardware":
            _, target = telemetry_target(request.app.state.settings, "hardware", data.device_id, plot)
            device = plot.device_id if plot else target
            reading = hardware_reading(request, target, data.sampled_at)
        else:
            now = datetime.now(UTC)
            if data.sampled_at is not None and data.sampled_at > now:
                raise HTTPException(422, "模拟采样时刻不能晚于当前时间")
            device = simulation_device_id(data.plot_id)
            reading = simulated_sample(simulation_time(data.sampled_at or now), plot_id=data.plot_id)
        field = FieldSnapshot(
            source=data.source, values=_field_values(reading.model_dump()),
            plot_id=data.plot_id, plot_name=plot.name if plot else None,
            device_id=device, sampled_at=reading.sampled_at,
        )
    if data.rainfall is not None:
        field.values.rainfall = data.rainfall
        field.rainfall_manual = True
    if data.crop is not None:
        field.crop = data.crop
    field.region = data.region
    return field


def _owned_conversation(db: Session, user_id: str, conversation_id: str) -> AssistantConversation:
    row = db.scalar(select(AssistantConversation).where(
        AssistantConversation.id == conversation_id, AssistantConversation.user_id == user_id,
    ))
    if row is None:
        raise HTTPException(404, "找不到该对话")
    return row


def _summary(row: AssistantConversation) -> ConversationSummary:
    return ConversationSummary(
        id=row.id, title=row.title, turn_count=row.turn_count,
        created_at=row.created_at.replace(tzinfo=UTC), updated_at=row.updated_at.replace(tzinfo=UTC),
    )


def _view_turn(row: AssistantTurn) -> TurnView:
    return TurnView(
        number=row.number, created_at=row.created_at.replace(tzinfo=UTC),
        question=row.question, field_context=row.field_context, photo_kind=row.photo_kind,
        photo_url=f"/api/assistant/conversations/{row.conversation_id}/photos/{row.number}" if row.photo_kind else None,
        reply=row.reply,
    )


def _history(db: Session, conversation_id: str, turn: AssistantExchange) -> list[AssistantExchange]:
    # 保留近期问答。较早的最近一张图和最近地块也可作长对话的上下文。
    query = select(AssistantTurn).where(AssistantTurn.conversation_id == conversation_id).order_by(
        AssistantTurn.number.desc(),
    )
    recent = list(db.scalars(query.limit(HISTORY_TURNS)))
    latest_photo = next((row for row in recent if row.photo_kind), None)
    if latest_photo is None and turn.photo is None:
        latest_photo = db.scalar(query.where(AssistantTurn.photo_kind.is_not(None)).limit(1))
        if latest_photo is not None:
            recent.append(latest_photo)
    if turn.field_context is None and all(row.field_context is None for row in recent):
        latest_field = db.scalar(query.where(AssistantTurn.field_context.is_not(None)).limit(1))
        if latest_field is not None:
            recent.append(latest_field)

    return [
        AssistantExchange(
            question=row.question,
            field_context=FieldSnapshot.model_validate(row.field_context) if row.field_context else None,
            photo=row.photo if turn.photo is None and row is latest_photo else None,
            photo_kind=row.photo_kind,
            reply=AssistantReply.model_validate(row.reply),
        )
        for row in sorted(recent, key=lambda item: item.number)
    ]


@router.get("/status", response_model=ApiResponse[AssistantStatus])
def assistant_status():
    model = local_llm_service.status()
    runtime_failed = bool(model["fallback_reason"]) and not bool(model["loaded"])
    return ApiResponse(data=AssistantStatus(
        mode="local" if model["ready"] and not runtime_failed else "unavailable",
        model=model["model"] if model["ready"] else None,
        model_ready=bool(model["ready"]),
        loaded=bool(model["loaded"]),
        requested_device=model["requested_device"],
        active_device=model["active_device"],
        fallback_reason=model["fallback_reason"],
    ))


@router.get("/connection", response_model=ApiResponse[AssistantConnectionState])
def read_connection(request: Request, db: DB, user_id: UserId):
    del request, db, user_id
    raise HTTPException(410, "农业问答已切换为本地小模型，不再支持外部 API 配置")


@router.put("/connection", response_model=ApiResponse[AssistantConnectionState])
def save_connection(data: AssistantConnectionInput, request: Request, db: DB, user_id: UserId):
    del data, request, db, user_id
    raise HTTPException(410, "农业问答已切换为本地小模型，不再支持外部 API 配置")


@router.post("/connection/test", response_model=ApiResponse[AssistantStatus])
def test_connection(data: AssistantConnectionInput, request: Request, db: DB, user_id: UserId):
    del data, request, db, user_id
    raise HTTPException(410, "农业问答已切换为本地小模型，不再支持外部 API 配置")


@router.delete("/connection", response_model=ApiResponse[AssistantConnectionState])
def delete_connection(request: Request, db: DB, user_id: UserId):
    del request, db, user_id
    raise HTTPException(410, "农业问答已切换为本地小模型；旧 API 配置不会参与问答")


@router.get("/field", response_model=ApiResponse[FieldSnapshot])
def field(
    request: Request, db: DB, user_id: UserId, source: Source | Literal["auto"] = "manual",
    device: DeviceId | None = None, prediction_id: PredictionId | None = None, plot_id: PlotId | None = None,
):
    if prediction_id is not None or source == "manual":
        return ApiResponse(data=_prediction_field(db, user_id, prediction_id, plot_id))
    selected = "hardware" if source == "auto" else source
    try:
        snapshot = _sample_field(SampleFieldInput(source=selected, device_id=device, plot_id=plot_id), request, db, user_id)
    except HTTPException as error:
        if source != "auto" or error.status_code not in (409, 503):
            raise
        # 对齐监测总览的兜底行为，快照仍明确标记模拟来源。
        snapshot = _sample_field(SampleFieldInput(source="simulated", plot_id=plot_id), request, db, user_id)
    return ApiResponse(data=snapshot)


@router.get("/sample", response_class=FileResponse, responses={200: {"content": {"image/jpeg": {}}}})
def sample_photo():
    return FileResponse(SAMPLE_PHOTO, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})


@router.get("/conversations", response_model=ApiResponse[ConversationList])
def list_conversations(db: DB, user_id: UserId, query: Annotated[ConversationQuery, Query()]):
    conditions = [AssistantConversation.user_id == user_id]
    if query.start is not None:
        conditions.append(AssistantConversation.updated_at >= query.start.replace(tzinfo=None))
    if query.end is not None:
        conditions.append(AssistantConversation.updated_at < query.end.replace(tzinfo=None))
    total = db.scalar(select(func.count()).select_from(AssistantConversation).where(*conditions))
    rows = db.scalars(select(AssistantConversation).where(*conditions).order_by(
        AssistantConversation.updated_at.desc(), AssistantConversation.id.desc(),
    ).limit(query.limit).offset((query.page - 1) * query.limit))
    return ApiResponse(data=ConversationList(items=[_summary(row) for row in rows], total=total))


@router.get("/conversations/{conversation_id}", response_model=ApiResponse[ConversationView])
def conversation_detail(conversation_id: PredictionId, db: DB, user_id: UserId):
    conversation = _owned_conversation(db, user_id, conversation_id)
    turns = db.scalars(select(AssistantTurn).where(
        AssistantTurn.conversation_id == conversation.id,
    ).order_by(AssistantTurn.number))
    return ApiResponse(data=ConversationView(**_summary(conversation).model_dump(), turns=[_view_turn(row) for row in turns]))


@router.get("/conversations/{conversation_id}/photos/{number}", response_class=Response,
            responses={200: {"content": {"image/jpeg": {}}}})
def conversation_photo(
    conversation_id: PredictionId, number: Annotated[int, Path(ge=1, le=MAX_CONVERSATION_TURNS)],
    db: DB, user_id: UserId,
):
    photo = db.scalar(select(AssistantTurn.photo).join(AssistantConversation).where(
        AssistantConversation.id == conversation_id, AssistantConversation.user_id == user_id,
        AssistantTurn.number == number,
    ))
    if photo is None:
        raise HTTPException(404, "找不到该对话照片")
    return Response(photo, media_type="image/jpeg", headers=PRIVATE_IMAGE_HEADERS)


@router.post("/turns", response_model=ApiResponse[TurnResult], status_code=201)
def create_turn(data: TurnInput, request: Request, db: DB, user_id: UserId):
    conversation = _owned_conversation(db, user_id, data.conversation_id) if data.conversation_id else None
    old_count = conversation.turn_count if conversation else 0
    if old_count >= MAX_CONVERSATION_TURNS:
        raise HTTPException(409, "本次对话已达 100 轮，请新建对话")
    conversation_id = conversation.id if conversation else new_id()

    photo: bytes | None = None
    photo_kind: PhotoKind | None = None
    if data.sample_image:
        photo, photo_kind = SAMPLE_PHOTO.read_bytes(), "sample"
    elif data.image_base64:
        try:
            photo, photo_kind = clean_upload(data.image_base64), "uploaded"
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    context = data.field_context
    if isinstance(context, ManualFieldInput):
        snapshot = FieldSnapshot(**context.model_dump())
        if context.prediction_id is not None:
            saved = _prediction_field(db, user_id, context.prediction_id, context.plot_id)
            if saved.source != "manual":
                raise HTTPException(422, "预测记录与所选地块来源不一致")
            snapshot.suggested_crop = saved.suggested_crop
            snapshot.plot_id, snapshot.plot_name = saved.plot_id, saved.plot_name
        elif context.plot_id is not None:
            snapshot.plot_name = owned_plot(db, user_id, context.plot_id).name
    elif context is not None:
        snapshot = _sample_field(context, request, db, user_id)
    else:
        snapshot = None
    question = data.text or (SAMPLE_QUESTION if data.sample_image else PHOTO_QUESTION)
    exchange = AssistantExchange(question=question, field_context=snapshot, photo=photo, photo_kind=photo_kind)
    history = _history(db, conversation_id, exchange) if conversation else []
    # 释放数据库事务后运行本机检索和推理，不把对话内容发送到外部服务。
    db.rollback()
    # auto uses Qwen alone; offline displays local hybrid retrieval results only.
    reply = _answer(request, None, exchange, history, data.answer_mode)

    saved_at = now_utc()
    number = old_count + 1
    if old_count == 0:
        title = " ".join(question.split())[:72]
        db.add(AssistantConversation(
            id=conversation_id, user_id=user_id, title=title, created_at=saved_at, updated_at=saved_at, turn_count=number,
        ))
        db.flush()
    else:
        changed = db.execute(update(AssistantConversation).where(
            AssistantConversation.id == conversation_id, AssistantConversation.user_id == user_id,
            AssistantConversation.turn_count == old_count,
        ).values(turn_count=number, updated_at=saved_at))
        if changed.rowcount != 1:
            raise HTTPException(409, "对话已有新回复，请重新打开历史对话后继续")
    row = AssistantTurn(
        conversation_id=conversation_id, number=number, created_at=saved_at, question=question,
        field_context=snapshot.model_dump(mode="json") if snapshot else None,
        photo_kind=photo_kind, photo=photo, reply=reply.model_dump(mode="json"),
    )
    db.add(row)
    db.commit()
    return ApiResponse(data=TurnResult(
        conversation=_summary(_owned_conversation(db, user_id, conversation_id)), turn=_view_turn(row),
    ))
