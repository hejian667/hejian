"""用 Kaggle Crop_recommendation.csv 训练和导出随机森林。"""

import argparse
import csv
import hashlib
import io
from pathlib import Path
from tempfile import NamedTemporaryFile

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split

from backend.app.config import DEFAULT_CROP_MODEL_PATH
from backend.app.recommendation import CROP_LABELS, DATASET_ID, FEATURE_COLUMNS, feature_vector
from backend.app.schemas import RecommendationFeatures

SEED = 42


def read_dataset(path: Path) -> tuple[np.ndarray, np.ndarray, str]:
    # 统一换行和 UTF-8 BOM，保留可重复核验的数据集指纹。
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    missing = {*FEATURE_COLUMNS, "label"} - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"训练数据缺少列 {', '.join(sorted(missing))}")
    if any(name != (name or "").strip() for name in reader.fieldnames or []):
        raise ValueError("CSV 列名不能包含空格或 UTF-8 BOM")

    samples: dict[tuple[float, ...], str] = {}
    for row in reader:
        try:
            fields = RecommendationFeatures.model_validate({
                name: float(row[column]) for column, name in FEATURE_COLUMNS.items()
            })
            label = row["label"].strip().lower()
            if label not in CROP_LABELS:
                raise ValueError("作物标签不属于 Kaggle Crop_recommendation 数据集的 22 种作物")
            values = tuple(feature_vector(fields))
            # 同一组特征只保留一次，避免重复样本出现在训练集和测试集中。
            if samples.setdefault(values, label) != label:
                raise ValueError("同一组特征对应多个作物标签")
        except (TypeError, ValueError, AttributeError) as error:
            raise ValueError(f"CSV 第 {reader.line_num} 行无效：{error}") from error

    classes = set(samples.values())
    if classes != CROP_LABELS:
        raise ValueError("训练数据必须包含 Kaggle 数据集的全部 22 种作物")
    return (
        np.array(list(samples)), np.array(list(samples.values())),
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def train(csv_path: Path, model_path: Path) -> str:
    matrix, labels, digest = read_dataset(csv_path)
    train_x, test_x, train_y, test_y = train_test_split(
        matrix, labels, test_size=0.2, stratify=labels, random_state=SEED,
    )
    classifier = RandomForestClassifier(n_estimators=200, random_state=SEED, n_jobs=2)
    classifier.fit(train_x, train_y)
    predicted = classifier.predict(test_x)
    accuracy = float(accuracy_score(test_y, predicted))
    report = classification_report(test_y, predicted, digits=4, zero_division=0)
    info = {
        "version": f"kaggle-rf-1.0-{digest[:10]}",
        "dataset": DATASET_ID,
        "data_origin": "kaggle",
        "dataset_sha256": digest,
        "feature_order": list(FEATURE_COLUMNS),
        "crops": classifier.classes_.tolist(),
        "training_rows": len(train_y),
        "validation_rows": len(test_y),
        "accuracy": accuracy,
        "random_state": SEED,
        "sklearn_version": sklearn.__version__,
    }
    summary = (
        f"数据集  {DATASET_ID}\n"
        f"SHA-256  {digest}\n"
        f"特征顺序  {', '.join(FEATURE_COLUMNS)}\n"
        f"模型  随机森林（200 棵树，随机种子 {SEED}，scikit-learn {sklearn.__version__}）\n"
        f"分层划分  训练集 {len(train_y)} 条，测试集 {len(test_y)} 条\n"
        f"作物类别  {len(info['crops'])} 种\n"
        f"测试准确率  {accuracy:.4%}（{np.count_nonzero(test_y == predicted)}/{len(test_y)}）\n\n"
        f"{report}"
    )

    model_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=model_path.parent, suffix=".pkl", delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        joblib.dump({"classifier": classifier, "info": info}, temp_path, compress=3)
        temp_path.replace(model_path)
    finally:
        temp_path.unlink(missing_ok=True)
    model_path.with_name(f"{model_path.stem}_report.txt").write_text(summary, encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path, help="Kaggle 下载的 Crop_recommendation.csv")
    parser.add_argument("--output", default=DEFAULT_CROP_MODEL_PATH, type=Path, help="要保存的 .pkl 路径")
    args = parser.parse_args()
    try:
        print(train(args.csv, args.output))
    except (OSError, ValueError) as error:
        parser.exit(1, f"训练失败：{error}\n")
    print(f"模型已保存至 {args.output.resolve()}")


if __name__ == "__main__":
    main()
