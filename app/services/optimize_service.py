"""Bounded differential-evolution search over caller-selected model features."""

from __future__ import annotations

import math
import threading
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any

import numpy as np
from scipy.optimize import differential_evolution

from backend.app.schemas import YieldInputs
from backend.app.yield_model import FEATURE_ADVICE, FEATURE_ORDER, NUMERIC_FEATURES
from app.services.yield_model_provider import get_yield_model

CLIMATE_FEATURES = frozenset({"temperature", "humidity", "rainfall"})
OPTIMIZATION_TIMEOUT_SECONDS = 10.0
_OPTIMIZATION_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="yield-optimization")


def _validate_search(
    current_features: dict, controllable: list[str], bounds: dict,
) -> tuple[list[str], list[tuple[float, float]], dict]:
    if not isinstance(current_features, dict):
        raise ValueError("features 必须是对象")
    missing = [name for name in FEATURE_ORDER if name not in current_features]
    if missing:
        raise ValueError(f"features 缺少字段: {', '.join(missing)}")
    unknown = sorted(set(current_features) - set(FEATURE_ORDER))
    if unknown:
        raise ValueError(f"features 含有未知字段: {', '.join(unknown)}")
    try:
        current_features = YieldInputs.model_validate(current_features).model_dump()
    except ValueError as error:
        raise ValueError(str(error)) from error
    if not isinstance(controllable, list) or not controllable:
        raise ValueError("controllable 必须是非空字段列表")
    if any(not isinstance(name, str) for name in controllable):
        raise ValueError("controllable 中的字段名必须是字符串")
    if len(set(controllable)) != len(controllable):
        raise ValueError("controllable 不能包含重复字段")
    invalid = [
        name for name in controllable
        if name not in NUMERIC_FEATURES or name in CLIMATE_FEATURES
    ]
    if invalid:
        raise ValueError(
            f"不可优化字段: {', '.join(invalid)}；气候字段保持 current_features 中的当前值"
        )
    if not isinstance(bounds, dict):
        raise ValueError("bounds 必须由调用方提供对象")
    unknown_bounds = sorted(set(bounds) - set(FEATURE_ORDER))
    if unknown_bounds:
        raise ValueError(f"bounds 含有未知字段: {', '.join(unknown_bounds)}")
    absent = [name for name in controllable if name not in bounds]
    if absent:
        raise ValueError(f"bounds 缺少字段: {', '.join(absent)}")

    parsed = []
    for name in controllable:
        value = bounds[name]
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError(f"bounds[{name}] 必须是 [下限, 上限]")
        try:
            low, high = float(value[0]), float(value[1])
        except (TypeError, ValueError) as error:
            raise ValueError(f"bounds[{name}] 必须包含两个有限数值") from error
        if not math.isfinite(low) or not math.isfinite(high) or low >= high:
            raise ValueError(f"bounds[{name}] 必须是有限且下限小于上限的区间")
        for endpoint in (low, high):
            try:
                YieldInputs.model_validate({**current_features, name: endpoint})
            except ValueError as error:
                raise ValueError(f"bounds[{name}] 超出模型输入 schema: {error}") from error
        parsed.append((low, high))
    return controllable, parsed, current_features


def _feature_label(name: str) -> tuple[str, str]:
    label, unit, _advice = FEATURE_ADVICE[name]
    if name in {"nitrogen", "phosphorus", "potassium"}:
        return f"补{label.removeprefix('土壤')}至", unit
    return f"调整{label}至", unit


def _constrain_to_training_support(
    selected: list[str],
    bounds: list[tuple[float, float]],
    current: dict,
    model: Any,
) -> tuple[list[tuple[float, float]], bool]:
    """Keep recipe search within the model's recorded common training ranges."""
    info = getattr(model, "info", None)
    if not isinstance(info, dict):
        return bounds, False

    ranges_by_crop = info.get("training_ranges_by_crop")
    if not isinstance(ranges_by_crop, dict):
        raise ValueError("模型缺少训练范围元数据，无法安全执行处方优化")
    crop_ranges = ranges_by_crop.get(current["crop"]) if isinstance(ranges_by_crop, dict) else None
    if not isinstance(crop_ranges, dict):
        raise ValueError(f"模型缺少 {current['crop']} 的训练范围，无法安全执行处方优化")

    constrained = []
    changed = False
    for name, (requested_low, requested_high) in zip(selected, bounds):
        support = crop_ranges.get(name)
        if not isinstance(support, (list, tuple)) or len(support) != 2:
            raise ValueError(f"模型缺少 {name} 的训练范围，无法安全执行处方优化")
        try:
            support_low, support_high = map(float, support)
        except (TypeError, ValueError) as error:
            raise ValueError(f"模型记录的 {name} 训练范围无效，无法执行处方优化") from error
        current_value = float(current[name])
        if not (math.isfinite(support_low) and math.isfinite(support_high) and support_low < support_high):
            raise ValueError(f"模型记录的 {name} 训练范围无效，无法执行处方优化")
        if not support_low <= current_value <= support_high:
            raise ValueError(
                f"当前 {name}={current_value:g} 超出该作物训练样本常见范围 "
                f"{support_low:.2f}–{support_high:.2f}，为避免外推请先复测或更换适用模型"
            )

        effective_low = max(requested_low, support_low)
        effective_high = min(requested_high, support_high)
        if effective_low >= effective_high:
            raise ValueError(
                f"bounds[{name}] 与该作物训练样本常见范围 "
                f"{support_low:.2f}–{support_high:.2f} 无交集"
            )
        constrained.append((effective_low, effective_high))
        changed |= (effective_low, effective_high) != (requested_low, requested_high)
    return constrained, changed


def optimize(
    current_features: dict,
    controllable: list[str],
    bounds: dict,
    model: YieldModel | Any | None = None,
    *,
    cancel_event: threading.Event | None = None,
) -> dict:
    """Maximize the loaded XGBoost yield estimate inside caller-provided bounds."""
    selected, parsed_bounds, current = _validate_search(current_features, controllable, bounds)
    yield_model = get_yield_model(model)
    parsed_bounds, constrained_to_support = _constrain_to_training_support(
        selected, parsed_bounds, current, yield_model,
    )
    current_inputs = YieldInputs.model_validate(current)
    current_yield = float(yield_model.predict(current_inputs))

    def objective(candidate: np.ndarray) -> float:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("优化任务已取消")
        values = {**current, **dict(zip(selected, map(float, candidate)))}
        return -float(yield_model.predict(YieldInputs.model_validate(values)))

    def stop_search(_candidate, _convergence) -> bool:
        return cancel_event is not None and cancel_event.is_set()

    result = differential_evolution(
        objective,
        bounds=parsed_bounds,
        maxiter=80,
        popsize=15,
        seed=42,
        tol=1e-6,
        callback=stop_search,
        polish=False,
        updating="immediate",
        workers=1,
    )
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("优化任务已取消")
    optimized_params = dict(zip(selected, map(float, result.x)))
    optimized_yield = float(yield_model.predict(YieldInputs.model_validate({**current, **optimized_params})))
    delta_yield = optimized_yield - current_yield
    actions = []
    for name in selected:
        prefix, unit = _feature_label(name)
        value = optimized_params[name]
        actions.append(f"{prefix} {value:.2f}{f' {unit}' if unit else ''}")
    delta_per_mu = delta_yield / 15.0
    change = (
        f"预计增产 +{delta_per_mu:.2f} kg/亩"
        if delta_per_mu >= 0
        else f"模型预测变化 {delta_per_mu:.2f} kg/亩"
    )
    model_info = getattr(yield_model, "info", None)
    data_origin = model_info.get("data_origin") if isinstance(model_info, dict) else None
    if data_origin == "synthetic":
        caveat = "当前模型使用合成演示数据，结果仅供演示，不作为实际施肥建议。"
    else:
        caveat = "产量变化为模型估计，请结合测土结果和当地农艺指导核定。"
    if constrained_to_support:
        caveat = f"搜索区间已限制在该作物训练样本常见范围内；{caveat}"
    return {
        "current": {"yield": current_yield, "params": {name: current[name] for name in selected}},
        "optimized": {"yield": optimized_yield, "params": optimized_params},
        "delta_yield": float(delta_yield),
        "recommendation": f"{'、'.join(actions)}，{change}。{caveat}",
    }


def optimize_with_timeout(
    current_features: dict,
    controllable: list[str],
    bounds: dict,
    model: YieldModel | Any | None = None,
    *,
    timeout: float = OPTIMIZATION_TIMEOUT_SECONDS,
) -> dict:
    """Run optimization with a bounded request wait and cooperative cancellation."""
    cancel_event = threading.Event()
    future: Future = _OPTIMIZATION_POOL.submit(
        optimize,
        current_features,
        controllable,
        bounds,
        model,
        cancel_event=cancel_event,
    )
    try:
        return future.result(timeout=timeout)
    except FutureTimeout:
        cancel_event.set()
        future.cancel()
        raise TimeoutError("差分进化优化超过 10 秒，请缩小可控变量或参数范围") from None
