"""预测创建、查询和删除。"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .api import DB
from .database import Plot, Prediction, new_id
from .planting_plan import generate_planting_plan, planting_plan_text
from .plots import default_plot, owned_plot
from .prediction_csv import prediction_csv
from .schemas import (
    ApiResponse, Crop, ManualRecommendationInput, ManualYieldInput, PredictionDeleted,
    PredictionExportQuery, PredictionFilters, PredictionHistory, PredictionHistoryQuery,
    PredictionId, PredictionInput, PredictionKind, PredictionResult,
    RecommendationFeatures, RecommendationInput, SampleInput, Source, YieldFeatures, YieldInputs,
    YieldPredictionInput,
)
from .sessions import current_session, issue_session, owner
from .telemetry import simulated_sample, simulation_device_id, simulation_time, threshold_alerts
from .telemetry_routes import hardware_reading, telemetry_target

router = APIRouter(prefix="/predictions", tags=["预测与记录"])
DEMO_PESTICIDE_KG_HA = 0.2
RECOMMENDATION_CHECKS = {
    "temperature": ("温度", "复核播种期和生育期温度，确认推荐作物是否适合当前种植季。"),
    "humidity": ("湿度", "持续观察田间湿度和墒情，据此安排通风、灌溉或排水。"),
    "ph": ("土壤 pH", "分点复测土壤 pH，再结合测土结果评估土壤改良。"),
    "nitrogen": ("土壤氮", "复核测土和探头标定后制定施肥方案。"),
    "phosphorus": ("土壤磷", "复核测土和探头标定后制定施肥方案。"),
    "potassium": ("土壤钾", "复核测土和探头标定后制定施肥方案。"),
}


@dataclass
class PredictionValues:
    features: RecommendationFeatures | YieldFeatures
    device_id: str | None = None
    sampled_at: datetime | None = None


@dataclass
class PredictionContext:
    owner_key: str
    plot: Plot


def _prediction_context(request: Request, response: Response, db: Session, plot_id: str | None) -> PredictionContext:
    session = current_session(db, request)
    if plot_id is not None:
        plot = owned_plot(db, owner(session) if session else None, plot_id)
    else:
        session = session or issue_session(db, response, request.app.state.settings)
        plot = default_plot(db, owner(session))
    return PredictionContext(owner(session), plot)


def _prediction_values(
    data: ManualRecommendationInput | ManualYieldInput | SampleInput, request: Request, context: PredictionContext,
) -> PredictionValues:
    if data.source == "manual":
        return PredictionValues(data.features)
    if data.source == "simulated":
        device = simulation_device_id(data.plot_id)
        now = datetime.now(UTC)
        if data.sampled_at is not None and data.sampled_at > now:
            raise HTTPException(422, "模拟采样时刻不能晚于当前时间")
        reading = simulated_sample(simulation_time(data.sampled_at or now), plot_id=data.plot_id)
    else:
        plot = context.plot if data.plot_id else None
        _, target = telemetry_target(request.app.state.settings, "hardware", data.device_id, plot)
        device = plot.device_id if plot else target
        # 用同一采样点，避免填写补充参数期间的新读数改变预测输入。
        reading = hardware_reading(request, target, data.sampled_at)

    # ESP32 未上报雨量时由调用者补全，显式输入的 0 同样有意义。
    rainfall = data.rainfall if data.rainfall is not None else reading.rainfall
    if rainfall is None:
        raise HTTPException(422, "此设备未上报降雨量，请补填降雨量（mm）")
    features = RecommendationFeatures.model_validate({
        **reading.model_dump(exclude={"sampled_at"}), "rainfall": rainfall,
    })
    return PredictionValues(features, device, reading.sampled_at)


def _pesticide_for(source: Source, value: float | None) -> float | None:
    return DEMO_PESTICIDE_KG_HA if source == "simulated" and value is None else value


def _check_yield_inputs(request: Request, crop: Crop, pesticide: float | None):
    if crop not in request.app.state.models.yield_model.crops:
        raise HTTPException(422, "当前产量模型未训练所选作物")
    if pesticide is None:
        raise HTTPException(422, "估算产量需填写农药用量，未用药时填写 0")


def _save_prediction(
    request: Request, db: Session, context: PredictionContext, *, source: Source, kind: PredictionKind,
    values: PredictionValues, outcome: dict, input_crop: Crop | None = None, pesticide: float | None = None,
) -> ApiResponse[PredictionResult]:
    # 用同一次推理的已校验输入生成方案，归档后沿用原方案与原始采样。
    recommendations = outcome.get("recommendations")
    if recommendations and isinstance(values.features, RecommendationFeatures):
        outcome["planting_plan"] = generate_planting_plan(
            recommendations[0]["crop"], values.features, request.app.state.settings.alert_thresholds,
        )
    result = PredictionResult(
        id=new_id(), created_at=datetime.now(UTC), kind=kind, source=source,
        plot_id=context.plot.id, plot_name=context.plot.name,
        device_id=values.device_id, sampled_at=values.sampled_at,
        features=values.features.model_dump(), input_crop=input_crop, pesticide_kg_ha=pesticide, **outcome,
    )
    # 来源单独保存以支持查询，输入与结果快照用于历史回看。
    db.add(Prediction(
        id=result.id, owner_key=context.owner_key, source=source, plot_id=context.plot.id,
        created_at=result.created_at.replace(tzinfo=None),
        snapshot=result.model_dump(mode="json", exclude={"plot_id", "plot_name"}),
    ))
    db.commit()
    return ApiResponse(data=result)


@router.post("", response_model=ApiResponse[PredictionResult], status_code=201)
def predict(data: PredictionInput, request: Request, response: Response, db: DB):
    pesticide = _pesticide_for(data.source, data.pesticide_kg_ha)
    if data.crop is not None:
        _check_yield_inputs(request, data.crop, pesticide)
    context = _prediction_context(request, response, db, data.plot_id)
    values = _prediction_values(data, request, context)
    outcome = request.app.state.models.predict(values.features, data.crop, pesticide)
    return _save_prediction(
        request, db, context, source=data.source, kind="combined",
        values=values, outcome=outcome, input_crop=data.crop, pesticide=pesticide,
    )


@router.post("/recommendation", response_model=ApiResponse[PredictionResult], status_code=201)
def recommend_crop(data: RecommendationInput, request: Request, response: Response, db: DB):
    context = _prediction_context(request, response, db, data.plot_id)
    values = _prediction_values(data, request, context)
    outcome = request.app.state.models.recommend(values.features)
    alerts = threshold_alerts(values.features, request.app.state.settings.alert_thresholds.model_dump())
    advice = []
    for alert in alerts:
        label, action = RECOMMENDATION_CHECKS[alert.metric]
        direction = "低于" if alert.direction == "low" else "高于"
        advice.append(f"{label}{direction}田间监测阈值。{action}")
    outcome["optimization_advice"] = advice or ["结合当地种植季节、地块轮作和小面积试种表现，复核首选作物。"]
    return _save_prediction(
        request, db, context, source=data.source, kind="recommendation",
        values=values, outcome=outcome,
    )


@router.post("/yield", response_model=ApiResponse[PredictionResult], status_code=201)
def predict_yield(data: YieldPredictionInput, request: Request, response: Response, db: DB):
    pesticide = _pesticide_for(data.source, data.pesticide_kg_ha)
    _check_yield_inputs(request, data.crop, pesticide)
    context = _prediction_context(request, response, db, data.plot_id)
    values = _prediction_values(data, request, context)
    inputs = YieldInputs.model_validate({
        **values.features.model_dump(exclude={"ph"}), "crop": data.crop, "pesticide_kg_ha": pesticide,
    })
    outcome = request.app.state.models.estimate_yield(inputs)
    outcome.update(model_version=outcome["yield_model_version"], model_data=outcome["yield_model_data"])
    return _save_prediction(
        request, db, context, source=data.source, kind="yield",
        values=values, outcome=outcome, input_crop=data.crop, pesticide=pesticide,
    )


def _history_conditions(owner_key: str, filters: PredictionFilters):
    conditions = [Prediction.owner_key == owner_key]
    if filters.plot_id is not None:
        conditions.append(Prediction.plot_id == filters.plot_id)
    if filters.source is not None:
        conditions.append(Prediction.source == filters.source)
    if filters.kind is not None:
        # 早期快照缺少 kind，沿用响应模型的联合预测默认值。
        kind = func.coalesce(Prediction.snapshot["kind"].as_string(), "combined")
        conditions.append(kind == filters.kind)
    if filters.start is not None:
        conditions.append(Prediction.created_at >= filters.start.replace(tzinfo=None))
    if filters.end is not None:
        conditions.append(Prediction.created_at < filters.end.replace(tzinfo=None))
    return conditions


def snapshot_query(*conditions):
    return select(Prediction.snapshot, Prediction.plot_id, Plot.name).join(
        Plot, Plot.id == Prediction.plot_id,
    ).where(*conditions).order_by(
        Prediction.created_at.desc(), Prediction.id.desc(),
    )


def plot_snapshot(row) -> dict:
    snapshot, plot_id, plot_name = row
    return {**snapshot, "plot_id": plot_id, "plot_name": plot_name}


@router.get("", response_model=ApiResponse[PredictionHistory])
def history(request: Request, db: DB, query: Annotated[PredictionHistoryQuery, Query()]):
    session = current_session(db, request)
    if query.plot_id is not None:
        owned_plot(db, owner(session) if session else None, query.plot_id, active=False)
    if session is None:
        return ApiResponse(data=PredictionHistory(items=[], total=0))
    conditions = _history_conditions(owner(session), query)
    total = db.scalar(select(func.count()).select_from(Prediction).where(*conditions))
    snapshots = db.execute(
        snapshot_query(*conditions).limit(query.limit).offset((query.page - 1) * query.limit)
    )
    return ApiResponse(data=PredictionHistory(items=[plot_snapshot(row) for row in snapshots], total=total))


def _owned_snapshot(request: Request, db: Session, prediction_id: str):
    session = current_session(db, request)
    if session is None:
        raise HTTPException(404, "找不到该预测记录")
    row = db.execute(snapshot_query(
        Prediction.id == prediction_id, Prediction.owner_key == owner(session),
    )).first()
    if row is None:
        raise HTTPException(404, "找不到该预测记录")
    return plot_snapshot(row)


@router.get("/export", response_class=StreamingResponse, responses={200: {"content": {"text/csv": {}}}})
def export_predictions(request: Request, db: DB, query: Annotated[PredictionExportQuery, Query()]):
    if query.prediction_id is not None:
        snapshots = [_owned_snapshot(request, db, query.prediction_id)]
        if query.plot_id is not None and snapshots[0]["plot_id"] != query.plot_id:
            raise HTTPException(404, "找不到该预测记录")
        filename = f"hejian-prediction-{query.prediction_id}.csv"
    else:
        session = current_session(db, request)
        snapshots = ()
        if query.plot_id is not None:
            owned_plot(db, owner(session) if session else None, query.plot_id, active=False)
        if session is not None:
            conditions = _history_conditions(owner(session), query)
            snapshots = (
                plot_snapshot(row) for row in db.execute(snapshot_query(*conditions).execution_options(yield_per=256))
            )
        filename = "hejian-predictions.csv"
    return StreamingResponse(
        prediction_csv(snapshots), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@router.get("/{prediction_id}/planting-plan.txt", response_class=PlainTextResponse)
def export_planting_plan(prediction_id: PredictionId, request: Request, db: DB):
    record = PredictionResult.model_validate(_owned_snapshot(request, db, prediction_id))
    plan = record.planting_plan
    if plan is None:
        raise HTTPException(404, "该预测记录没有种植方案")
    filename = f"hejian-planting-{plan.crop}-{record.id}.txt"
    return PlainTextResponse(
        planting_plan_text(record, plan),
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@router.get("/{prediction_id}", response_model=ApiResponse[PredictionResult])
def prediction_detail(prediction_id: PredictionId, request: Request, db: DB):
    return ApiResponse(data=_owned_snapshot(request, db, prediction_id))


@router.delete("/{prediction_id}", response_model=ApiResponse[PredictionDeleted])
def remove_prediction(prediction_id: PredictionId, request: Request, db: DB):
    session = current_session(db, request)
    if session is None:
        raise HTTPException(404, "找不到该预测记录")
    # 归属和记录 ID 一次性匹配，重复删除或并发删除不会误删其他记录。
    deletion = db.execute(delete(Prediction).where(
        Prediction.id == prediction_id, Prediction.owner_key == owner(session),
    ))
    if deletion.rowcount != 1:
        raise HTTPException(404, "找不到该预测记录")
    db.commit()
    return ApiResponse(message="预测记录已删除", data=PredictionDeleted(id=prediction_id))
