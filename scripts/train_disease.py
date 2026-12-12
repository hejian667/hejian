"""Fine-tune the local MobileNetV3 PlantVillage classifier on CPU."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import timm
import torch
from torch import nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = ROOT / "data" / "split"
MODEL_PATH = ROOT / "models" / "plant_disease_mnv3.pth"
CLASSES_PATH = ROOT / "models" / "classes.json"
MODEL_NAME = "mobilenetv3_small_100"
IMAGE_SIZE = 224
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
BATCH_SIZE = 64
SEED = 42


def _atomic_json(path: Path, content: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        json.dump(content, file, ensure_ascii=False, indent=2)
        file.write("\n")
    temporary.replace(path)


def _atomic_checkpoint(path: Path, checkpoint: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".pth", delete=False) as file:
        temporary = Path(file.name)
    try:
        torch.save(checkpoint, temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _evaluate(model: nn.Module, loader: DataLoader, device: torch.device) -> float:
    model.eval()
    correct = total = 0
    with torch.inference_mode():
        for images, labels in loader:
            images, labels = images.to(device), labels.to(device)
            correct += (model(images).argmax(dim=1) == labels).sum().item()
            total += labels.size(0)
    if not total:
        raise ValueError("验证集或测试集为空")
    return correct / total


def train(epochs: int = 5) -> tuple[float, int]:
    if epochs < 1:
        raise ValueError("epochs 必须至少为 1")
    required = [DATA_ROOT / name for name in ("train", "val", "test")]
    if any(not folder.is_dir() for folder in required):
        print(f"未找到已切分的数据：{DATA_ROOT}")
        print("请先运行 python scripts/prepare_data.py")
        return 1.0, 1

    torch.set_num_threads(4)
    torch.manual_seed(SEED)
    device = torch.device("cpu")
    train_transform = transforms.Compose([
        transforms.RandomResizedCrop(IMAGE_SIZE, scale=(0.7, 1.0)),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(0.2, 0.2, 0.2),
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])
    eval_transform = transforms.Compose([
        transforms.Resize((IMAGE_SIZE, IMAGE_SIZE)),
        transforms.ToTensor(),
        transforms.Normalize(MEAN, STD),
    ])
    train_set = datasets.ImageFolder(str(required[0]), transform=train_transform)
    val_set = datasets.ImageFolder(str(required[1]), transform=eval_transform)
    test_set = datasets.ImageFolder(str(required[2]), transform=eval_transform)
    classes = train_set.classes
    if len(classes) < 3:
        raise ValueError("至少需要三个类别才能生成 Top-3 诊断结果")
    if val_set.classes != classes or test_set.classes != classes:
        raise ValueError("train、val、test 的 ImageFolder.classes 不一致")

    mapping = {str(index): name for index, name in enumerate(classes)}
    _atomic_json(CLASSES_PATH, mapping)
    train_loader = DataLoader(
        train_set, batch_size=BATCH_SIZE, shuffle=True, num_workers=0,
        pin_memory=False, generator=torch.Generator().manual_seed(SEED),
    )
    val_loader = DataLoader(val_set, batch_size=BATCH_SIZE, shuffle=False, num_workers=0)
    test_loader = DataLoader(test_set, batch_size=BATCH_SIZE, shuffle=False, num_workers=0)

    # This is the only location that may fetch pretrained weights.
    model = timm.create_model(MODEL_NAME, pretrained=True, num_classes=len(classes)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    loss_function = nn.CrossEntropyLoss()
    best_accuracy = -1.0
    for epoch in range(1, epochs + 1):
        model.train()
        for images, labels in train_loader:
            images, labels = images.to(device), labels.to(device)
            optimizer.zero_grad(set_to_none=True)
            loss = loss_function(model(images), labels)
            loss.backward()
            optimizer.step()
        val_accuracy = _evaluate(model, val_loader, device)
        print(f"epoch {epoch}/{epochs} val accuracy: {val_accuracy:.4f}")
        if val_accuracy > best_accuracy:
            best_accuracy = val_accuracy
            _atomic_checkpoint(MODEL_PATH, {
                "model_name": MODEL_NAME,
                "classes": classes,
                "state_dict": model.state_dict(),
                "image_size": IMAGE_SIZE,
                "mean": MEAN,
                "std": STD,
                "seed": SEED,
                "val_accuracy": best_accuracy,
            })

    checkpoint = torch.load(MODEL_PATH, map_location=device, weights_only=True)
    model.load_state_dict(checkpoint["state_dict"], strict=True)
    test_accuracy = _evaluate(model, test_loader, device)
    print(f"test accuracy: {test_accuracy:.4f}")
    print(f"model: {MODEL_PATH}")
    print(f"classes: {CLASSES_PATH}")
    return test_accuracy, 0 if test_accuracy > 0.90 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=5)
    args = parser.parse_args()
    try:
        _, exit_code = train(args.epochs)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"训练失败：{error}")
        return 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
