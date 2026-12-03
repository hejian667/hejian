"""Kaggle 作物推荐模型的输入顺序与推理。"""

from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier

from .schemas import RecommendationFeatures

DATASET_ID = "atharvaingle/crop-recommendation-dataset"
CROP_LABELS = frozenset({
    "apple", "banana", "blackgram", "chickpea", "coconut", "coffee", "cotton",
    "grapes", "jute", "kidneybeans", "lentil", "maize", "mango", "mothbeans",
    "mungbean", "muskmelon", "orange", "papaya", "pigeonpeas", "pomegranate",
    "rice", "watermelon",
})
FEATURE_COLUMNS = {
    "N": "nitrogen",
    "P": "phosphorus",
    "K": "potassium",
    "temperature": "temperature",
    "humidity": "humidity",
    "ph": "ph",
    "rainfall": "rainfall",
}


def feature_vector(features: RecommendationFeatures) -> list[float]:
    """训练与推理共用同一套列顺序，N/P/K 映射到平台字段。"""
    return [getattr(features, name) for name in FEATURE_COLUMNS.values()]


def rank_crops(classifier: RandomForestClassifier, values: np.ndarray) -> list[tuple[str, float]]:
    probabilities = classifier.predict_proba(values)[0]
    return sorted(
        zip(classifier.classes_.tolist(), probabilities.tolist()),
        key=lambda item: (-item[1], item[0]),
    )[:3]


@dataclass
class CropRecommender:
    classifier: RandomForestClassifier
    info: dict

    @classmethod
    def load(cls, path: Path):
        # 模型文件由本项目训练脚本生成，部署时从本地受信目录读取。
        artifact = joblib.load(path)
        classifier = artifact["classifier"]
        info = artifact["info"]
        if (
            not isinstance(classifier, RandomForestClassifier)
            or getattr(classifier, "n_features_in_", None) != len(FEATURE_COLUMNS)
            or info["feature_order"] != list(FEATURE_COLUMNS)
            or info["dataset"] != DATASET_ID
            or set(classifier.classes_) != CROP_LABELS
        ):
            raise ValueError("作物推荐模型与平台特征不匹配，请重新运行训练脚本")
        return cls(classifier, info)

    def recommend(self, features: RecommendationFeatures) -> list[tuple[str, float]]:
        return rank_crops(self.classifier, np.array([feature_vector(features)]))
