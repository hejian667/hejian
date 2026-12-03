import csv

import joblib
import numpy as np
import pytest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from backend.app.schemas import YieldInputs
from backend.app.yield_model import (
    FEATURE_ORDER,
    TARGET_COLUMN,
    YIELD_CROPS,
    fit_dataset,
    load_model,
    read_dataset,
    save_model,
    train_from_csv,
)


def sample_rows():
    rows = []
    for crop_index, crop in enumerate(YIELD_CROPS):
        for sample_index in range(8):
            rows.append([
                crop,
                55 + crop_index * 6 + sample_index,
                25 + crop_index * 3 + sample_index * 0.5,
                80 + crop_index * 11 + sample_index,
                15 + crop_index * 2 + sample_index * 0.4,
                45 + crop_index * 5 + sample_index,
                300 + crop_index * 100 + sample_index * 15,
                0.1 + crop_index * 0.02 + sample_index * 0.005,
            ])
    return rows


def test_five_fold_pipeline_export_load_and_prediction(tmp_path):
    rows = sample_rows()
    features = np.asarray(rows, dtype=object)
    targets = np.asarray([2400 + index * 180 + row_index * 35 for index in range(6) for row_index in range(8)])
    model = fit_dataset(
        features,
        targets,
        data_origin="csv",
        dataset_sha256="a" * 64,
    )

    assert isinstance(model.pipeline, Pipeline)
    preprocess = model.pipeline.named_steps["preprocess"]
    assert isinstance(preprocess.named_transformers_["numeric"], StandardScaler)
    assert isinstance(preprocess.named_transformers_["crop"], OneHotEncoder)
    assert model.info["cross_validation"]["folds"] == 5
    assert len(model.info["cross_validation"]["r2_folds"]) == 5
    assert model.info["cross_validation"]["rmse_kg_ha_mean"] > 0

    inputs = YieldInputs.model_validate({
        "crop": "rice",
        "nitrogen": 90,
        "phosphorus": 45,
        "potassium": 140,
        "temperature": 24,
        "humidity": 70,
        "rainfall": 600,
        "pesticide_kg_ha": 0.2,
    })
    expected = model.predict(inputs)
    path = tmp_path / "crop_yield.pkl"
    save_model(model, path)
    restored = load_model(path)
    assert restored.predict(inputs) == expected
    assert joblib.load(path)["info"]["cross_validation"]["folds"] == 5
    assert restored.optimization_advice(inputs)


def test_csv_reader_validates_training_contract_and_normalizes_maize(tmp_path):
    path = tmp_path / "yield.csv"
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=[*FEATURE_ORDER, TARGET_COLUMN])
        writer.writeheader()
        for index, row in enumerate(sample_rows()[:16]):
            values = dict(zip(FEATURE_ORDER, row))
            values["crop"] = "maize" if values["crop"] == "corn" else values["crop"]
            writer.writerow({**values, TARGET_COLUMN: index * 300})

    features, targets, digest = read_dataset(path)
    assert "corn" in features[:, 0]
    assert "maize" not in features[:, 0]
    assert targets.shape == (16,) and targets[0] == 0
    assert len(digest) == 64
    model = train_from_csv(path)
    assert model.info["data_origin"] == "csv"
    assert set(model.crops) == {"rice", "corn"}


def test_csv_reader_rejects_missing_features_and_invalid_values(tmp_path):
    missing = tmp_path / "missing.csv"
    missing.write_text("crop,yield_kg_ha\nrice,5000\n", encoding="utf-8")
    with pytest.raises(ValueError, match="缺少列"):
        read_dataset(missing)

    invalid = tmp_path / "invalid.csv"
    invalid.write_text(
        "crop,nitrogen,phosphorus,potassium,temperature,humidity,rainfall,pesticide_kg_ha,yield_kg_ha\n"
        "rice,10,20,30,20,50,300,-1,5000\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="第 2 行无效"):
        read_dataset(invalid)
