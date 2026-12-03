"""XGBoost 单位面积产量模型的训练、导出和推理。"""

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import get_args

import joblib
import numpy as np
import sklearn
import xgboost
from sklearn.compose import ColumnTransformer
from sklearn.model_selection import KFold, cross_validate
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor

from .schemas import Crop, YieldInputs

SEED = 42
FOLDS = 5
YIELD_CROPS = get_args(Crop)
NUMERIC_FEATURES = (
    "nitrogen", "phosphorus", "potassium", "temperature", "humidity",
    "rainfall", "pesticide_kg_ha",
)
FEATURE_ORDER = ("crop", *NUMERIC_FEATURES)
TARGET_COLUMN = "yield_kg_ha"
CSV_DATASET_ID = "hejian/crop-yield-training-csv-v1"
DEMO_DATASET_ID = "hejian/synthetic-crop-yield-v1"

# 样本仅用于无田间数据时跑通演示。产量是按演示规则生成的，不代表实测结果。
DEMO_PROFILES = {
    "rice": {
        "center": (90, 45, 150, 27, 80, 1050, 0.25),
        "spread": (20, 12, 28, 3.5, 8, 220, 0.12),
        "yield_kg_ha": 7200,
    },
    "corn": {
        "center": (82, 52, 165, 24, 66, 650, 0.22),
        "spread": (18, 13, 30, 3.5, 9, 180, 0.11),
        "yield_kg_ha": 7800,
    },
    "wheat": {
        "center": (76, 38, 110, 17, 55, 450, 0.16),
        "spread": (17, 10, 24, 3.0, 8, 150, 0.09),
        "yield_kg_ha": 5900,
    },
    "soybean": {
        "center": (38, 58, 125, 23, 71, 550, 0.12),
        "spread": (13, 15, 26, 3.5, 9, 160, 0.08),
        "yield_kg_ha": 2750,
    },
    "potato": {
        "center": (68, 65, 195, 18, 75, 520, 0.24),
        "spread": (16, 15, 32, 3.0, 9, 170, 0.12),
        "yield_kg_ha": 25200,
    },
    "rapeseed": {
        "center": (98, 42, 138, 14, 59, 430, 0.16),
        "spread": (21, 11, 27, 3.0, 8, 140, 0.09),
        "yield_kg_ha": 2550,
    },
}

NUTRIENT_ADVICE = "复测土壤并核对探头标定，再结合测土结果安排施肥。"
FEATURE_ADVICE = {
    "nitrogen": ("土壤氮", "mg/kg", NUTRIENT_ADVICE),
    "phosphorus": ("土壤磷", "mg/kg", NUTRIENT_ADVICE),
    "potassium": ("土壤钾", "mg/kg", NUTRIENT_ADVICE),
    "temperature": ("空气温度", "℃", "检查田间温度与生育阶段，评估遮阴、通风或保温。"),
    "humidity": ("空气湿度", "%RH", "检查通风和叶面湿润情况，增加病害巡查。"),
    "rainfall": ("生育期降雨量", "mm", "核对累计周期，根据土壤墒情安排灌溉与排水。"),
    "pesticide_kg_ha": ("农药用量", "kg/ha", "核对用药台账，结合病虫监测和登记标签评估防治方案。"),
}


@dataclass
class YieldModel:
    pipeline: Pipeline
    info: dict

    @property
    def crops(self) -> tuple[str, ...]:
        return tuple(self.info["crop_counts"])

    def predict(self, values: YieldInputs) -> float:
        if values.crop not in self.crops:
            raise ValueError("产量模型未训练该作物")
        row = [[getattr(values, name) for name in FEATURE_ORDER]]
        estimate = self.pipeline.predict(np.asarray(row, dtype=object))[0]
        return round(max(0.0, float(estimate)), 1)

    def optimization_advice(self, values: YieldInputs) -> list[str]:
        crop_ranges = self.info["training_ranges_by_crop"][values.crop]
        reference = "合成样本" if self.info["data_origin"] == "synthetic" else "训练样本"
        advice = []
        # 样本分位数只用于决定复核提示，不用于推荐施药量或推断增产因果。
        for feature, (label, unit, action) in FEATURE_ADVICE.items():
            low, high = crop_ranges[feature]
            value = getattr(values, feature)
            if low <= value <= high:
                continue
            direction = "低于" if value < low else "高于"
            advice.append(f"{label}{direction}该作物{reference}的常见范围（{low:.4g}–{high:.4g} {unit}）。{action}")

        return advice or [f"输入处于该作物{reference}的常见范围。按生育阶段持续监测墒情、养分和病虫害。"]


def create_pipeline() -> Pipeline:
    # 预处理器和回归器放在同一个 Pipeline，交叉验证时每折只用本折训练数据拟合标准化参数。
    preprocess = ColumnTransformer(
        transformers=[
            ("numeric", StandardScaler(), list(range(1, len(FEATURE_ORDER)))),
            ("crop", OneHotEncoder(handle_unknown="ignore", sparse_output=False), [0]),
        ],
        sparse_threshold=0,
    )
    regressor = XGBRegressor(
        n_estimators=240,
        max_depth=5,
        learning_rate=0.06,
        subsample=0.85,
        colsample_bytree=0.9,
        objective="reg:squarederror",
        eval_metric="rmse",
        tree_method="hist",
        random_state=SEED,
        n_jobs=2,
    )
    return Pipeline([("preprocess", preprocess), ("regressor", regressor)])


def _validated_record(record: dict, row_number: int) -> tuple[tuple[object, ...], float]:
    try:
        crop = record["crop"].strip().lower()
        if crop == "maize":
            crop = "corn"
        inputs = YieldInputs.model_validate({
            name: crop if name == "crop" else float(record[name])
            for name in FEATURE_ORDER
        })
        target = float(record[TARGET_COLUMN])
        if not np.isfinite(target) or target < 0:
            raise ValueError("单位面积产量必须为有限非负数值")
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ValueError(f"训练 CSV 第 {row_number} 行无效：{error}") from error
    return tuple(getattr(inputs, name) for name in FEATURE_ORDER), target


def read_dataset(path: Path) -> tuple[np.ndarray, np.ndarray, str]:
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    required = {*FEATURE_ORDER, TARGET_COLUMN}
    missing = required - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"训练 CSV 缺少列 {', '.join(sorted(missing))}")
    if len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("训练 CSV 含有重复列名")

    # 保留不同产量的观测，剔除完全重复的记录以免重复样本跨折出现。
    rows = list(dict.fromkeys(_validated_record(row, reader.line_num) for row in reader))
    if not rows:
        raise ValueError("训练 CSV 为空")
    return (
        np.asarray([row[0] for row in rows], dtype=object),
        np.asarray([row[1] for row in rows], dtype=float),
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def synthetic_dataset(rows_per_crop: int = 720) -> tuple[np.ndarray, np.ndarray, str]:
    random = np.random.default_rng(SEED)
    features, targets = [], []
    for crop, profile in DEMO_PROFILES.items():
        center = np.asarray(profile["center"], dtype=float)
        spread = np.asarray(profile["spread"], dtype=float)
        for _ in range(rows_per_crop):
            values = random.normal(center, spread)
            values[:3] = np.clip(values[:3], 0, 1999)
            values[3] = np.clip(values[3], -40, 85)
            values[4] = np.clip(values[4], 0, 100)
            values[5] = np.clip(values[5], 0, 10000)
            values[6] = np.clip(values[6], 0, 1000)
            normalized_deviation = np.mean(((values - center) / spread) ** 2)
            target = profile["yield_kg_ha"] * max(
                0.35,
                1.06 - normalized_deviation * 0.14 + random.normal(0, 0.045),
            )
            features.append([crop, *values.tolist()])
            targets.append(target)
    encoded = json.dumps([features, targets], separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return np.asarray(features, dtype=object), np.asarray(targets, dtype=float), digest


def _training_ranges(features: np.ndarray, crops: list[str]) -> dict:
    ranges = {}
    for crop in crops:
        rows = features[features[:, 0] == crop]
        ranges[crop] = {}
        for index, name in enumerate(NUMERIC_FEATURES, start=1):
            low, high = np.percentile(rows[:, index].astype(float), [10, 90])
            ranges[crop][name] = [float(low), float(high)]
    return ranges


def fit_dataset(
    features: np.ndarray,
    targets: np.ndarray,
    *,
    data_origin: str,
    dataset_sha256: str,
) -> YieldModel:
    if features.shape != (len(targets), len(FEATURE_ORDER)):
        raise ValueError("训练输入、特征列和产量标签数量不匹配")
    if len(targets) < FOLDS * 2:
        raise ValueError("五折评估 R² 至少需要 10 条不同的观测，每个验证折至少 2 条")
    labels, frequencies = np.unique(features[:, 0], return_counts=True)
    if not set(labels).issubset(YIELD_CROPS):
        raise ValueError("训练数据包含平台尚未支持的作物编码")
    counts = {crop: int(count) for crop, count in zip(labels, frequencies)}

    estimator = create_pipeline()
    validation = cross_validate(
        estimator,
        features,
        targets,
        cv=KFold(n_splits=FOLDS, shuffle=True, random_state=SEED),
        scoring={"r2": "r2", "rmse": "neg_root_mean_squared_error"},
        n_jobs=1,
        error_score="raise",
    )
    estimator.fit(features, targets)

    r2_scores = validation["test_r2"].astype(float)
    rmse_scores = -validation["test_rmse"].astype(float)
    info = {
        "dataset": DEMO_DATASET_ID if data_origin == "synthetic" else CSV_DATASET_ID,
        "data_origin": data_origin,
        "dataset_sha256": dataset_sha256,
        "feature_order": list(FEATURE_ORDER),
        "target": TARGET_COLUMN,
        "target_unit": "kg/ha",
        "numeric_standardization": "StandardScaler",
        "crop_encoding": "OneHotEncoder",
        "training_rows": int(len(targets)),
        "crop_counts": counts,
        "cross_validation": {
            "folds": FOLDS,
            "r2_mean": round(float(r2_scores.mean()), 4),
            "r2_std": round(float(r2_scores.std()), 4),
            "rmse_kg_ha_mean": round(float(rmse_scores.mean()), 1),
            "rmse_kg_ha_std": round(float(rmse_scores.std()), 1),
            "r2_folds": [round(float(score), 4) for score in r2_scores],
            "rmse_kg_ha_folds": [round(float(score), 1) for score in rmse_scores],
        },
        "training_ranges_by_crop": _training_ranges(features, list(counts)),
        "random_state": SEED,
        "sklearn_version": sklearn.__version__,
        "xgboost_version": xgboost.__version__,
    }
    info["version"] = f"xgb-yield-1.0-{dataset_sha256[:10]}"
    return YieldModel(estimator, info)


def train_from_csv(path: Path) -> YieldModel:
    features, targets, digest = read_dataset(path)
    return fit_dataset(features, targets, data_origin="csv", dataset_sha256=digest)


def train_demo_model() -> YieldModel:
    features, targets, digest = synthetic_dataset()
    return fit_dataset(features, targets, data_origin="synthetic", dataset_sha256=digest)


def save_model(model: YieldModel, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".pkl", delete=False) as temp:
            temp_path = Path(temp.name)
        joblib.dump({"pipeline": model.pipeline, "info": model.info}, temp_path, compress=3)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_model(path: Path) -> YieldModel:
    # 与推荐模型相同，部署时只加载本地受信的训练产物。
    try:
        artifact = joblib.load(path)
    except FileNotFoundError as error:
        raise FileNotFoundError(f"找不到产量模型 {path}，请运行 backend.scripts.train_crop_yield") from error
    if not isinstance(artifact, dict) or not {"pipeline", "info"} <= set(artifact):
        raise ValueError("产量模型文件格式无效，请重新运行训练脚本")
    pipeline, info = artifact["pipeline"], artifact["info"]
    if (
        not isinstance(pipeline, Pipeline)
        or not isinstance(info, dict)
        or info.get("feature_order") != list(FEATURE_ORDER)
        or not isinstance(pipeline.named_steps.get("preprocess"), ColumnTransformer)
        or not isinstance(pipeline.named_steps.get("regressor"), XGBRegressor)
    ):
        raise ValueError("产量模型特征与平台契约不匹配，请重新运行训练脚本")
    if info.get("target") != TARGET_COLUMN or info.get("cross_validation", {}).get("folds") != FOLDS:
        raise ValueError("产量模型元数据不完整，请重新运行训练脚本")
    return YieldModel(pipeline, info)
