"""Offline cross-validation report for crop classification and yield regression.

Classification metrics use the local Crop Recommendation CSV. Regression metrics
use the same explicitly synthetic demo yield dataset already defined by the project.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, mean_absolute_error, r2_score
from sklearn.model_selection import StratifiedKFold
from sklearn.neural_network import MLPClassifier, MLPRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, OneHotEncoder, StandardScaler
from xgboost import XGBClassifier, XGBRegressor

from backend.app.recommendation import FEATURE_COLUMNS
from backend.app.model import synthetic_recommendation_rows
from backend.app.schemas import FEATURES
from backend.app.yield_model import FEATURE_ORDER, create_pipeline, synthetic_dataset
from backend.scripts.train_crop_recommendation import read_dataset

SEED = 42
DEFAULT_RECOMMENDATION_CSV = ROOT / ".runtime" / "kaggle-crop" / "the-amazing-atharva.csv"
ARTIFACTS = ROOT / "scripts" / "artifacts"
try:
    from lightgbm import LGBMClassifier, LGBMRegressor
except ImportError:
    LGBMClassifier = LGBMRegressor = None


def _classifier(name: str):
    match name:
        case "RandomForest":
            return RandomForestClassifier(
                n_estimators=120, random_state=SEED, n_jobs=2, class_weight=None,
            )
        case "XGBoost":
            return XGBClassifier(
                n_estimators=100, max_depth=5, learning_rate=0.06,
                subsample=0.85, colsample_bytree=0.9, objective="multi:softprob",
                eval_metric="mlogloss", tree_method="hist", random_state=SEED, n_jobs=2,
            )
        case "LightGBM":
            if LGBMClassifier is None:
                return None
            return LGBMClassifier(
                n_estimators=100, random_state=SEED, n_jobs=2, verbosity=-1,
            )
        case "MLP":
            return Pipeline([
                ("scale", StandardScaler()),
                ("classifier", MLPClassifier(
                    hidden_layer_sizes=(64,), max_iter=120, early_stopping=True,
                    n_iter_no_change=8, random_state=SEED,
                )),
            ])
    raise ValueError(f"未知分类模型: {name}")


def _regressor(name: str):
    if name == "XGBoost":
        # Reuse the production XGBoost pipeline factory without fitting or changing it.
        return create_pipeline()

    preprocess = ColumnTransformer(
        transformers=[
            ("numeric", StandardScaler(), list(range(1, len(FEATURE_ORDER)))),
            ("crop", OneHotEncoder(handle_unknown="ignore", sparse_output=False), [0]),
        ],
        sparse_threshold=0,
    )
    if name == "RandomForest":
        estimator = RandomForestRegressor(n_estimators=120, random_state=SEED, n_jobs=2)
    elif name == "LightGBM":
        if LGBMRegressor is None:
            return None
        estimator = LGBMRegressor(n_estimators=100, random_state=SEED, n_jobs=2, verbosity=-1)
    elif name == "MLP":
        estimator = MLPRegressor(
            hidden_layer_sizes=(64,), max_iter=120, early_stopping=True,
            n_iter_no_change=8, random_state=SEED,
        )
    else:
        raise ValueError(f"未知回归模型: {name}")
    return Pipeline([("preprocess", preprocess), ("regressor", estimator)])


def _feature_importance(
    estimator, validation_x: np.ndarray, validation_y: np.ndarray,
) -> np.ndarray:
    candidate = estimator
    if isinstance(estimator, Pipeline):
        candidate = estimator.steps[-1][1]
    values = getattr(candidate, "feature_importances_", None)
    if values is not None and len(values) == validation_x.shape[1]:
        return np.asarray(values, dtype=float)
    sample_count = min(128, len(validation_y))
    permutation = permutation_importance(
        estimator,
        validation_x[:sample_count],
        validation_y[:sample_count],
        n_repeats=1,
        random_state=SEED,
        scoring="accuracy",
        n_jobs=1,
    )
    return np.maximum(0.0, permutation.importances_mean)


def _save_confusion_matrix(name: str, matrix: np.ndarray, labels: list[str]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(13, 11))
    image = axis.imshow(matrix, interpolation="nearest", cmap="Blues")
    figure.colorbar(image, ax=axis, fraction=0.046, pad=0.04)
    axis.set(
        title=f"{name} · out-of-fold confusion matrix",
        xlabel="Predicted crop",
        ylabel="True crop",
        xticks=np.arange(len(labels)),
        yticks=np.arange(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
    )
    plt.setp(axis.get_xticklabels(), rotation=55, ha="right", rotation_mode="anchor", fontsize=7)
    plt.setp(axis.get_yticklabels(), fontsize=7)
    figure.tight_layout()
    figure.savefig(ARTIFACTS / f"{name.lower()}_confusion_matrix.png", dpi=150)
    plt.close(figure)


def _save_feature_importance(name: str, values: np.ndarray, labels: list[str]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    order = np.argsort(values)
    figure, axis = plt.subplots(figsize=(9, 5))
    axis.barh(np.asarray(labels)[order], values[order], color="#42845d")
    axis.set(title=f"{name} · crop feature importance", xlabel="Importance", ylabel="Input feature")
    axis.grid(axis="x", linestyle=":", alpha=0.4)
    figure.tight_layout()
    figure.savefig(ARTIFACTS / f"{name.lower()}_feature_importance.png", dpi=150)
    plt.close(figure)


def _classification_cv(
    name: str,
    features: np.ndarray,
    labels: np.ndarray,
    feature_names: list[str],
    split_count: int,
) -> tuple[dict | None, str | None]:
    estimator = _classifier(name)
    if estimator is None:
        return None, "未安装 LightGBM；跳过该模型"

    encoder = LabelEncoder()
    encoded_labels = encoder.fit_transform(labels)
    splitter = StratifiedKFold(n_splits=split_count, shuffle=True, random_state=SEED)
    matrix = np.zeros((len(encoder.classes_), len(encoder.classes_)), dtype=np.int64)
    accuracy_scores, f1_scores, importances = [], [], []
    for train_indices, validation_indices in splitter.split(features, encoded_labels):
        fold_model = clone(estimator)
        train_x, validation_x = features[train_indices], features[validation_indices]
        train_y, validation_y = encoded_labels[train_indices], encoded_labels[validation_indices]
        fold_model.fit(train_x, train_y)
        predicted = fold_model.predict(validation_x)
        accuracy_scores.append(accuracy_score(validation_y, predicted))
        f1_scores.append(f1_score(validation_y, predicted, average="weighted", zero_division=0))
        matrix += confusion_matrix(
            validation_y, predicted, labels=np.arange(len(encoder.classes_)),
        )
        importances.append(_feature_importance(fold_model, validation_x, validation_y))

    _save_confusion_matrix(name, matrix, encoder.classes_.astype(str).tolist())
    _save_feature_importance(name, np.mean(importances, axis=0), feature_names)
    return {
        "accuracy": float(np.mean(accuracy_scores)),
        "f1_weighted": float(np.mean(f1_scores)),
    }, None


def _regression_cv(
    name: str,
    features: np.ndarray,
    targets: np.ndarray,
    strata: np.ndarray,
    split_count: int,
) -> tuple[dict | None, str | None]:
    estimator = _regressor(name)
    if estimator is None:
        return None, "未安装 LightGBM；跳过该模型"

    splitter = StratifiedKFold(n_splits=split_count, shuffle=True, random_state=SEED)
    mae_scores, r2_scores = [], []
    for train_indices, validation_indices in splitter.split(np.zeros(len(strata)), strata):
        fold_model = clone(estimator)
        fold_model.fit(features[train_indices], targets[train_indices])
        predicted = fold_model.predict(features[validation_indices])
        mae_scores.append(mean_absolute_error(targets[validation_indices], predicted))
        r2_scores.append(r2_score(targets[validation_indices], predicted))
    return {
        "mae": float(np.mean(mae_scores)),
        "r2": float(np.mean(r2_scores)),
    }, None


def evaluate(
    *, fast: bool = False, recommendation_csv: Path = DEFAULT_RECOMMENDATION_CSV,
) -> dict:
    split_count = 2 if fast else 5
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    if recommendation_csv.is_file():
        classification_x, classification_y, _digest = read_dataset(recommendation_csv)
        classification_feature_names = list(FEATURE_COLUMNS.values())
        classification_source = f"{recommendation_csv}（{len(classification_y)} 条；类别来自现有推荐数据集）"
    else:
        generated = list(synthetic_recommendation_rows())
        classification_x = np.asarray([features for features, _label in generated], dtype=float)
        classification_y = np.asarray([label for _features, label in generated])
        classification_feature_names = list(FEATURES)
        classification_source = (
            "backend.app.model.synthetic_recommendation_rows()（本地确定性合成数据，"
            "仅用于离线脚本演示）"
        )
    if recommendation_csv.is_file():
        classification_source = "本地 Crop Recommendation CSV（项目训练数据）"
    raw_yield_x, yield_y, _yield_digest = synthetic_dataset()
    yield_x = np.asarray(raw_yield_x, dtype=object)
    yield_strata = yield_x[:, 0].astype(str)
    yield_source = "合成产量演示数据；指标不代表田间实测泛化"

    results = {}
    for name in ("RandomForest", "XGBoost", "LightGBM", "MLP"):
        class_metrics, skipped = _classification_cv(
            name, classification_x, classification_y, classification_feature_names, split_count,
        )
        yield_metrics, yield_skipped = _regression_cv(
            name, yield_x, yield_y, yield_strata, split_count,
        )
        classification_result = (
            {"status": "skipped", "reason": skipped}
            if class_metrics is None
            else {**class_metrics, "status": "ok"}
        )
        classification_result.update({
            "source": classification_source,
            "rows": int(len(classification_y)),
            "folds": split_count,
        })
        regression_result = (
            {"status": "skipped", "reason": yield_skipped}
            if yield_metrics is None
            else {**yield_metrics, "status": "ok"}
        )
        regression_result.update({
            "source": yield_source,
            "rows": int(len(yield_y)),
            "folds": split_count,
        })

        # Keep the original flat metrics for existing consumers while exposing
        # the two independent tasks and their data sources to the UI.
        results[name] = {
            **(class_metrics or {}),
            **(yield_metrics or {}),
            "classification": classification_result,
            "yield_regression": regression_result,
        }
        if class_metrics is None and yield_metrics is None:
            results[name].update({
                "status": "skipped",
                "reason": skipped or yield_skipped,
            })

    output = ARTIFACTS / "results.json"
    # ASCII escapes keep the artifact readable through Windows' locale-default open().
    output.write_text(json.dumps(results, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    print(f"分类数据：{classification_source}")
    print(f"产量数据：{yield_source}，{len(yield_y)} 条")
    print(f"分层折数：{split_count}")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"评估结果与图表已写入：{ARTIFACTS}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true", help="使用 2 折交叉验证进行快速验证")
    parser.add_argument("--recommendation-csv", type=Path, default=DEFAULT_RECOMMENDATION_CSV)
    args = parser.parse_args()
    try:
        evaluate(fast=args.fast, recommendation_csv=args.recommendation_csv)
    except (OSError, ValueError) as error:
        parser.exit(1, f"评估失败：{error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
