"""Shared fallback loader for the project's existing XGBoost yield model."""

import threading
from typing import Any

from backend.app.config import DEFAULT_YIELD_MODEL_PATH
from backend.app.yield_model import YieldModel, load_model

_MODEL: YieldModel | None = None
_LOCK = threading.Lock()


def get_yield_model(model: Any | None = None):
    """Return an injected lifespan model or one shared cached local model."""
    global _MODEL
    if isinstance(model, YieldModel):
        return model
    if model is not None:
        if hasattr(model, "pipeline") and hasattr(model, "predict"):
            return model
        raise ValueError("提供的 XGBoost 产量模型无效")
    if _MODEL is None:
        with _LOCK:
            if _MODEL is None:
                _MODEL = load_model(DEFAULT_YIELD_MODEL_PATH)
    return _MODEL
