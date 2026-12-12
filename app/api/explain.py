"""Versioned SHAP explanation and bounded yield optimization routes."""

import logging
from time import perf_counter

from fastapi import APIRouter, Body, HTTPException, Request

from app.services import explain_service, optimize_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v2", tags=["预测解释与处方优化"])


def _object_field(payload: dict | None, name: str) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail=f"缺少或无效字段: {name}")
    value = payload.get(name)
    if not isinstance(value, dict):
        raise HTTPException(status_code=422, detail=f"缺少或无效字段: {name}")
    return value


@router.post("/explain")
def explain_prediction(request: Request, payload: dict | None = Body(default=None)) -> dict:
    features = _object_field(payload, "features")
    try:
        return explain_service.explain(features, request.app.state.models.yield_model)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/optimize")
def optimize_yield(request: Request, payload: dict | None = Body(default=None)) -> dict:
    started_at = perf_counter()
    try:
        features = _object_field(payload, "features")
        controllable = payload.get("controllable")
        if controllable is None:
            raise HTTPException(status_code=422, detail="缺少字段: controllable")
        bounds = payload.get("bounds")
        if bounds is None:
            raise HTTPException(status_code=422, detail="缺少字段: bounds")
        try:
            return optimize_service.optimize_with_timeout(
                features,
                controllable,
                bounds,
                request.app.state.models.yield_model,
                timeout=optimize_service.OPTIMIZATION_TIMEOUT_SECONDS,
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except TimeoutError as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
    finally:
        logger.info("差分进化产量优化耗时 %.1f ms", (perf_counter() - started_at) * 1000)
