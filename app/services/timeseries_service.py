"""轻量时序滤波、异常检测和 CPU 预测。"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence

import numpy as np
from sklearn.ensemble import IsolationForest

log = logging.getLogger(__name__)

ANOMALY_FEATURES = ("temp", "humidity", "soil_moisture", "lux")
ANOMALY_RULE_TEMP = 32.0
ANOMALY_RULE_HUMIDITY = 85.0
FORECAST_WINDOW = 12


def kalman_1d(measurements: Sequence[float], Q: float = 1e-3, R: float = 1e-1) -> list[float]:
    """对一维观测执行 predict-update 卡尔曼滤波。"""
    if not measurements:
        return []
    if Q < 0 or R <= 0:
        raise ValueError("Q 必须大于等于 0，R 必须大于 0")

    estimate = float(measurements[0])
    covariance = 1.0
    filtered = [estimate]
    for measurement in measurements[1:]:
        observed = float(measurement)
        covariance += Q
        gain = covariance / (covariance + R)
        estimate += gain * (observed - estimate)
        covariance *= 1.0 - gain
        filtered.append(float(estimate))
    return filtered


def _numeric_value(row: dict, key: str) -> float | None:
    # 遥测现有字段名是 temperature；接口中 temp 是用户指定的别名。
    value = row.get(key)
    if value is None and key == "temp":
        value = row.get("temperature")
    if isinstance(value, bool) or value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def _rule_triggered(row: dict) -> bool:
    temperature = _numeric_value(row, "temp")
    humidity = _numeric_value(row, "humidity")
    return (
        temperature is not None
        and humidity is not None
        and temperature > ANOMALY_RULE_TEMP
        and humidity > ANOMALY_RULE_HUMIDITY
    )


def _isolation_predictions(window: Sequence[dict]) -> list[int]:
    """对字段齐全的窗口运行 Isolation Forest；数据不足时保守返回正常。"""
    if len(window) < 2:
        return [1] * len(window)

    rows: list[list[float]] = []
    for item in window:
        values = [_numeric_value(item, feature) for feature in ANOMALY_FEATURES]
        if any(value is None for value in values):
            return [1] * len(window)
        rows.append([float(value) for value in values])

    detector = IsolationForest(
        n_estimators=200,
        contamination=0.05,
        random_state=42,
    )
    return [int(value) for value in detector.fit_predict(np.asarray(rows, dtype=float))]


def detect_anomaly(window: list[dict]) -> list[int]:
    """返回每个采样的异常标签（-1 异常、1 正常），规则告警优先。"""
    if not window:
        return []
    predictions = _isolation_predictions(window)
    return [
        -1 if _rule_triggered(row) else predictions[index]
        for index, row in enumerate(window)
    ]


def detect_anomaly_details(window: list[dict]) -> list[dict[str, int | bool | str]]:
    """为 API 结果附上异常来源；规则命中时覆盖模型标签。"""
    labels = detect_anomaly(window)
    return [
        {
            "index": index,
            "is_anomaly": label == -1,
            "source": "rule" if _rule_triggered(row) else "if",
        }
        for index, (row, label) in enumerate(zip(window, labels))
    ]


def predict_future(window: Sequence[float], horizon: int = 6) -> list[float]:
    """用过去 12 个点训练轻量 LightGBM 一步模型，并递归预测后续点。"""
    if horizon <= 0 or len(window) < FORECAST_WINDOW:
        return []
    try:
        values = [float(value) for value in window]
    except (TypeError, ValueError):
        return []
    if not all(math.isfinite(value) for value in values):
        return []

    # LightGBM 只在实际调用预测时导入，服务启动及其它 API 不依赖模型加载。
    try:
        from lightgbm import LGBMRegressor
    except ImportError as error:
        log.exception("LightGBM 未安装，无法生成时序预测")
        raise RuntimeError("LightGBM 未安装，请安装 requirements.txt 中的依赖") from error

    # 对序列开头用首个已观测值左填充，从 12 个点即可形成训练窗口。
    train_x: list[list[float]] = []
    train_y: list[float] = []
    for target_index in range(1, len(values)):
        context = values[max(0, target_index - FORECAST_WINDOW):target_index]
        train_x.append([values[0]] * (FORECAST_WINDOW - len(context)) + context)
        train_y.append(values[target_index])

    model = LGBMRegressor(
        n_estimators=80,
        learning_rate=0.05,
        min_child_samples=2,
        random_state=42,
        n_jobs=1,
        verbosity=-1,
    )
    model.fit(np.asarray(train_x, dtype=float), np.asarray(train_y, dtype=float))

    result = []
    history = list(values)
    for _ in range(horizon):
        next_value = float(model.predict(np.asarray([history[-FORECAST_WINDOW:]], dtype=float))[0])
        result.append(next_value)
        history.append(next_value)
    return result
