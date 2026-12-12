"""Create deterministic stratified PlantVillage train/val/test folders."""

import argparse
import random
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from sklearn.model_selection import train_test_split
from torchvision.datasets import ImageFolder

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "PlantVillage"
OUTPUT = ROOT / "data" / "split"
SEED = 42
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".ppm", ".pgm", ".tif", ".tiff", ".webp"}


def _samples_by_class(dataset: ImageFolder) -> dict[str, list[Path]]:
    samples: dict[str, list[Path]] = {name: [] for name in dataset.classes}
    for path, class_index in dataset.samples:
        samples[dataset.classes[class_index]].append(Path(path))
    return samples


def _split_indices(samples: dict[str, list[Path]]):
    paths, labels = [], []
    for label, class_paths in samples.items():
        if len(class_paths) < 10:
            raise ValueError(f"类别 {label!r} 仅有 {len(class_paths)} 张图，无法保证 val 集至少有一张")
        paths.extend(class_paths)
        labels.extend([label] * len(class_paths))

    indices = list(range(len(paths)))
    train_indices, holdout_indices = train_test_split(
        indices, test_size=0.2, random_state=SEED, stratify=labels,
    )
    holdout_labels = [labels[index] for index in holdout_indices]
    val_indices, test_indices = train_test_split(
        holdout_indices, test_size=0.5, random_state=SEED, stratify=holdout_labels,
    )
    splits = {
        "train": [paths[index] for index in train_indices],
        "val": [paths[index] for index in val_indices],
        "test": [paths[index] for index in test_indices],
    }
    counts = {
        split: Counter(labels[index] for index in selected)
        for split, selected in (
            ("train", train_indices), ("val", val_indices), ("test", test_indices),
        )
    }
    missing_val = [name for name in samples if counts["val"][name] == 0]
    if missing_val:
        raise ValueError(f"以下类别 val 集样本数为 0：{', '.join(missing_val)}")
    return splits, counts


def _print_counts(samples, counts) -> None:
    print("类别\t总数\ttrain\tval\ttest")
    for label, paths in samples.items():
        print(
            f"{label}\t{len(paths)}\t{counts['train'][label]}"
            f"\t{counts['val'][label]}\t{counts['test'][label]}"
        )


def prepare(*, dry_run: bool = False, force: bool = False) -> int:
    if not SOURCE.is_dir():
        print(f"未找到 PlantVillage 数据目录：{SOURCE}")
        print("请先准备按类别分文件夹的 ImageFolder 数据；下载指引：")
        print("kaggle datasets download -d emmarex/plantdisease")
        if dry_run:
            print("dry-run 未执行：请先准备数据后再检查切分。")
        return 1

    try:
        dataset = ImageFolder(str(SOURCE))
        samples = _samples_by_class(dataset)
        if not dataset.classes or any(not items for items in samples.values()):
            raise ValueError("每个类别目录必须至少包含一张受支持格式的图片")
        splits, counts = _split_indices(samples)
    except (FileNotFoundError, RuntimeError, ValueError) as error:
        print(f"数据检查失败：{error}")
        return 1

    _print_counts(samples, counts)
    if dry_run:
        print("dry-run 完成；未写入图片。")
        return 0
    if OUTPUT.exists() and not force:
        print(f"输出目录已存在：{OUTPUT}。如需重建，请先备份后删除，或传入 --force。")
        return 1

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".split-", dir=OUTPUT.parent))
    try:
        for split, paths in splits.items():
            for source in paths:
                destination = stage / split / source.parent.name / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
        if OUTPUT.exists():
            shutil.rmtree(OUTPUT)
        stage.replace(OUTPUT)
    except OSError as error:
        print(f"写入切分数据失败：{error}")
        return 1
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)

    print(f"数据切分已写入：{OUTPUT}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="仅检查并预览切分，不写入数据")
    parser.add_argument("--force", action="store_true", help="用新的随机切分替换已存在的 data/split/")
    args = parser.parse_args()
    return prepare(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    sys.exit(main())
