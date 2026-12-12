"""SHAP explanations for the existing local XGBoost yield model."""

import threading
from typing import Any

import numpy as np
import pandas as pd
import shap

from backend.app.schemas import YieldInputs
from backend.app.yield_model import FEATURE_ORDER, YieldModel
from app.services.yield_model_provider import get_yield_model

_EXPLAINER: shap.TreeExplainer | None = None
_EXPLAINER_PIPELINE = None
_EXPLAINER_LOCK = threading.RLock()


def _explainer_for(yield_model: YieldModel) -> tuple[shap.TreeExplainer, list[str]]:
    global _EXPLAINER, _EXPLAINER_PIPELINE
    pipeline = yield_model.pipeline
    with _EXPLAINER_LOCK:
        if _EXPLAINER is None or _EXPLAINER_PIPELINE is not pipeline:
            preprocessor = pipeline.named_steps["preprocess"]
            regressor = pipeline.named_steps["regressor"]
            feature_names = list(preprocessor.get_feature_names_out(FEATURE_ORDER))
            _EXPLAINER = shap.TreeExplainer(regressor)
            _EXPLAINER_PIPELINE = pipeline
            return _EXPLAINER, feature_names
        feature_names = list(pipeline.named_steps["preprocess"].get_feature_names_out(FEATURE_ORDER))
        return _EXPLAINER, feature_names


def explain(features: dict, model: YieldModel | Any | None = None) -> dict:
    """Explain one yield prediction using the pipeline's exact training feature order."""
    if not isinstance(features, dict):
        raise ValueError("features 必须是对象")
    missing = [name for name in FEATURE_ORDER if name not in features]
    if missing:
        raise ValueError(f"features 缺少字段: {', '.join(missing)}")
    unknown = sorted(set(features) - set(FEATURE_ORDER))
    if unknown:
        raise ValueError(f"features 含有未知字段: {', '.join(unknown)}")

    try:
        validated = YieldInputs.model_validate(features)
    except ValueError as error:
        raise ValueError(str(error)) from error
    ordered_features = validated.model_dump()
    yield_model = get_yield_model(model)
    ordered_frame = pd.DataFrame(
        [[ordered_features[name] for name in FEATURE_ORDER]],
        columns=list(FEATURE_ORDER),
    )
    transformed = yield_model.pipeline.named_steps["preprocess"].transform(ordered_frame.to_numpy())
    explainer, feature_names = _explainer_for(yield_model)
    shap_values = np.asarray(explainer.shap_values(transformed))
    values = shap_values.reshape(-1, shap_values.shape[-1])[0]
    base_values = np.asarray(explainer.expected_value).reshape(-1)
    base_value = float(base_values[0])
    prediction = float(yield_model.predict(validated))
    order = np.argsort(-np.abs(values), kind="stable")[:8]
    contributions = []
    denominator = abs(base_value) + 1e-8
    for index in order:
        shap_value = float(values[index])
        contributions.append({
            "feat": str(feature_names[index]),
            "shap": shap_value,
            "pct": float(shap_value / denominator * 100.0),
        })
    return {
        "base_value": base_value,
        "prediction": prediction,
        "contributions": contributions,
    }
