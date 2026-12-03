"""作物推荐和产量预测模型的组合服务。"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split

from .recommendation import CropRecommender, rank_crops
from .schemas import FEATURES, Crop, RecommendationFeatures, YieldInputs
from .yield_model import (
    YieldModel,
    load_model as load_yield_model,
    train_demo_model,
    train_from_csv,
)

# 仅用于无 Kaggle 模型时的推荐接口演示数据。
RECOMMENDATION_PROFILES = {
    "rice": [27, 80, 6.2, 88, 43, 145],
    "corn": [24, 66, 6.5, 79, 48, 167],
    "wheat": [17, 55, 7.0, 74, 35, 105],
    "soybean": [23, 71, 6.8, 34, 56, 122],
    "potato": [18, 75, 5.6, 65, 62, 195],
    "rapeseed": [14, 59, 6.6, 95, 39, 135],
}
CROPS = tuple(RECOMMENDATION_PROFILES)
SEED = 42


def synthetic_recommendation_rows():
    random = np.random.default_rng(SEED)
    spread = np.array([3.6, 8.5, 0.45, 14.0, 10.0, 25.0])
    lower = [-40, 0, 0, 0, 0, 0]
    upper = [85, 100, 14, 1999, 1999, 1999]
    for crop, center in RECOMMENDATION_PROFILES.items():
        for _ in range(720):
            features = np.clip(random.normal(center, spread), lower, upper)
            yield features, crop


@dataclass
class Models:
    recommender: RandomForestClassifier | CropRecommender
    yield_model: YieldModel
    info: dict

    def recommend(self, features: RecommendationFeatures) -> dict:
        if isinstance(self.recommender, CropRecommender):
            ranking = self.recommender.recommend(features)
        else:
            recommendation_values = np.array([[getattr(features, key) for key in FEATURES]])
            ranking = rank_crops(self.recommender, recommendation_values)

        return {
            "recommendations": [{"crop": item, "score": round(score, 4)} for item, score in ranking],
            "model_version": self.info["version"],
            "model_data": self.info["data_origin"],
        }

    def estimate_yield(self, inputs: YieldInputs) -> dict:
        info = self.yield_model.info
        validation = info["cross_validation"]
        return {
            "yield_crop": inputs.crop,
            "yield_kg_ha": self.yield_model.predict(inputs),
            "yield_r2_cv": validation["r2_mean"],
            "yield_rmse_cv_kg_ha": validation["rmse_kg_ha_mean"],
            "optimization_advice": self.yield_model.optimization_advice(inputs),
            "yield_model_data": info["data_origin"],
            "yield_model_version": info["version"],
        }

    def predict(
        self,
        features: RecommendationFeatures,
        crop: Crop | None,
        pesticide_kg_ha: float | None,
    ) -> dict:
        result = self.recommend(features)
        preferred_crop = result["recommendations"][0]["crop"]
        target_crop = crop or ("corn" if preferred_crop == "maize" else preferred_crop)
        if pesticide_kg_ha is not None and target_crop in self.yield_model.crops:
            inputs = YieldInputs.model_validate({
                **features.model_dump(exclude={"ph"}),
                "crop": target_crop,
                "pesticide_kg_ha": pesticide_kg_ha,
            })
            result.update(self.estimate_yield(inputs))
        return result


def _yield_info(model: YieldModel) -> dict:
    validation = model.info["cross_validation"]
    return {
        "yield_crops": list(model.crops),
        "yield_model_data": model.info["data_origin"],
        "yield_model_version": model.info["version"],
        "yield_model_dataset": model.info["dataset"],
        "yield_model_dataset_sha256": model.info["dataset_sha256"],
        "yield_feature_order": model.info["feature_order"],
        "yield_target_unit": model.info["target_unit"],
        "yield_training_rows": model.info["training_rows"],
        "yield_cross_validation": validation,
        "yield_r2_cv": validation["r2_mean"],
        "yield_rmse_cv_kg_ha": validation["rmse_kg_ha_mean"],
        "yield_numeric_standardization": model.info["numeric_standardization"],
        "yield_crop_encoding": model.info["crop_encoding"],
    }


def train_models(
    path: Path | None = None,
    crop_model: CropRecommender | None = None,
    yield_model_path: Path | None = None,
) -> Models:
    recommender = crop_model
    if recommender is None:
        # 仅当调用者未提供 Kaggle 模型时训练推荐演示模型。
        recommendation_features, recommendation_labels = zip(*synthetic_recommendation_rows())
        matrix = np.asarray(recommendation_features)
        labels = np.asarray(recommendation_labels)
        training, validation = train_test_split(
            np.arange(len(labels)), test_size=0.2, stratify=labels, random_state=SEED,
        )
        recommender = RandomForestClassifier(
            n_estimators=120,
            max_depth=12,
            min_samples_leaf=3,
            random_state=SEED,
            n_jobs=2,
        )
        recommender.fit(matrix[training], labels[training])
        recommendation_info = {
            "version": "rf-demo-1.0",
            "data_origin": "synthetic",
            "crops": list(CROPS),
            "training_rows": len(training),
            "validation_rows": len(validation),
            "accuracy": round(
                float(accuracy_score(labels[validation], recommender.predict(matrix[validation]))),
                4,
            ),
        }
    else:
        recommendation_info = recommender.info

    if path is not None:
        yield_model = train_from_csv(path)
    elif yield_model_path is not None:
        yield_model = load_yield_model(yield_model_path)
    else:
        yield_model = train_demo_model()

    return Models(
        recommender,
        yield_model,
        {**recommendation_info, **_yield_info(yield_model)},
    )
