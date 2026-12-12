"""训练并导出 ESP32 可用的肥力决策树。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data" / "fertility.csv"
FEATURE_ORDER = ("nitrogen", "phosphorus", "potassium")
CLASS_MAPPING = {0: "poor", 1: "ok", 2: "good"}
LABEL_TO_CLASS = {label: index for index, label in CLASS_MAPPING.items()}
MAX_MODEL_BYTES = 100_000


def load_dataset(path: Path, label_column: str):
    if not path.is_file():
        raise FileNotFoundError(
            f"找不到带 poor/ok/good 标签的训练数据：{path}。"
            "请提供 CSV，列需包含 nitrogen, phosphorus, potassium 和标签列。"
        )

    rows: list[list[float]] = []
    labels: list[int] = []
    with path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        required = {*FEATURE_ORDER, label_column}
        missing = required - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"训练 CSV 缺少列：{', '.join(sorted(missing))}")

        for row_number, row in enumerate(reader, start=2):
            label = row[label_column].strip().lower()
            if label not in LABEL_TO_CLASS:
                raise ValueError(
                    f"CSV 第 {row_number} 行类别无效：{row[label_column]!r}；"
                    "只接受 poor、ok、good"
                )
            try:
                features = [float(row[name]) for name in FEATURE_ORDER]
            except (TypeError, ValueError) as error:
                raise ValueError(f"CSV 第 {row_number} 行传感器值无效") from error
            if not all(map(lambda value: value == value and abs(value) != float("inf"), features)):
                raise ValueError(f"CSV 第 {row_number} 行传感器值必须为有限数值")
            rows.append(features)
            labels.append(LABEL_TO_CLASS[label])

    if len(set(labels)) != len(CLASS_MAPPING):
        raise ValueError("训练数据必须同时包含 poor、ok、good 三类")
    return rows, labels


def _fit_and_export(rows, labels, requested_depth: int):
    from micromlgen import port
    from sklearn.model_selection import train_test_split
    from sklearn.tree import DecisionTreeClassifier

    if len(rows) < 30:
        raise ValueError("训练数据至少需要 30 行，确保三类都有可用的训练样本")
    train_x, _test_x, train_y, _test_y = train_test_split(
        rows, labels, test_size=0.2, random_state=42, stratify=labels,
    )

    depth = requested_depth
    while depth >= 1:
        model = DecisionTreeClassifier(
            max_depth=depth,
            min_samples_leaf=10,
            random_state=42,
        )
        model.fit(train_x, train_y)
        code = port(model, classmap=CLASS_MAPPING)
        size = len(code.encode("utf-8"))
        print(f"max_depth={depth}，model.h {size} bytes")
        if size < MAX_MODEL_BYTES:
            # 元数据精度和权重来自同一训练划分；最终树再用完整标签数据拟合。
            training_accuracy = float(model.score(train_x, train_y))
            final_model = DecisionTreeClassifier(
                max_depth=depth,
                min_samples_leaf=10,
                random_state=42,
            ).fit(rows, labels)
            final_code = port(final_model, classmap=CLASS_MAPPING)
            final_size = len(final_code.encode("utf-8"))
            if final_size >= MAX_MODEL_BYTES:
                depth -= 1
                print("完整数据拟合后模型超过 100,000 bytes，自动降低 max_depth 重训")
                continue
            return final_code, depth, training_accuracy, final_size
        depth -= 1
        print("模型超过 100,000 bytes，自动降低 max_depth 重训")
    raise ValueError("模型在 max_depth=1 时仍超过 100,000 bytes，未写入模型文件")


def export(dataset: Path, label_column: str, requested_depth: int = 8) -> tuple[int, list[str]]:
    rows, labels = load_dataset(dataset, label_column)
    code, depth, accuracy, size = _fit_and_export(rows, labels, requested_depth)

    firmware_dir = ROOT / "firmware"
    firmware_dir.mkdir(parents=True, exist_ok=True)
    model_path = firmware_dir / "model.h"
    meta_path = firmware_dir / "model_meta.json"
    model_path.write_text(code, encoding="utf-8", newline="\n")
    verified_size = model_path.stat().st_size
    if verified_size >= MAX_MODEL_BYTES:
        model_path.unlink(missing_ok=True)
        raise ValueError("导出模型超过 100,000 bytes，已删除超限文件")
    metadata = {
        "feature_order": list(FEATURE_ORDER),
        "class_mapping": {str(index): label for index, label in CLASS_MAPPING.items()},
        "training_accuracy": accuracy,
        "max_depth": depth,
        "training_rows": len(rows),
    }
    meta_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"导出完成：{model_path}")
    print(f"model.h bytes: {verified_size}（限制 < {MAX_MODEL_BYTES}）")
    print(f"特征顺序：{', '.join(FEATURE_ORDER)}")
    print(f"训练集 accuracy: {accuracy:.4f}")
    return verified_size, list(FEATURE_ORDER)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--label-column", default="label")
    parser.add_argument("--max-depth", type=int, default=8)
    args = parser.parse_args(argv)
    if not 1 <= args.max_depth <= 8:
        parser.error("--max-depth 必须在 1 到 8 之间")
    try:
        export(args.dataset, args.label_column, args.max_depth)
    except (FileNotFoundError, ValueError) as error:
        print(f"TinyML 导出失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
