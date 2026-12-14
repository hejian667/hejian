"""Local PyTorch CPU disease classification and Grad-CAM."""

import base64
import json
import logging
import os
import threading
from pathlib import Path

import cv2
import numpy as np
import timm
import torch
from pytorch_grad_cam import GradCAM
from pytorch_grad_cam.utils.model_targets import ClassifierOutputTarget

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = Path(os.environ.get("PLANT_DISEASE_MODEL", ROOT / "models" / "plant_disease_mnv3.pth"))
CLASSES_PATH = Path(os.environ.get("PLANT_DISEASE_CLASSES", ROOT / "models" / "classes.json"))
MODEL_NAME = "mobilenetv3_small_100"
IMAGE_SIZE = 224
IMAGE_MEAN = np.asarray((0.485, 0.456, 0.406), dtype=np.float32)
IMAGE_STD = np.asarray((0.229, 0.224, 0.225), dtype=np.float32)
torch.set_num_threads(4)

_MODEL: torch.nn.Module | None = None
_CLASSES: list[str] | None = None
_MODEL_LOCK = threading.RLock()
_INFERENCE_LOCK = threading.Lock()

# 与训练时的英文标签匹配，不依赖不同权重文件的类别顺序。
_CROPS = {
    "Apple": "苹果", "Blueberry": "蓝莓", "Cherry_(including_sour)": "樱桃",
    "Corn_(maize)": "玉米", "Grape": "葡萄", "Orange": "柑橘", "Peach": "桃",
    "Pepper,_bell": "甜椒", "Potato": "马铃薯", "Raspberry": "树莓", "Soybean": "大豆",
    "Squash": "南瓜", "Strawberry": "草莓", "Tomato": "番茄",
}
_CONDITIONS = {
    "healthy": "健康叶片", "Apple_scab": "黑星病", "Black_rot": "黑腐病",
    "Cedar_apple_rust": "锈病", "Powdery_mildew": "白粉病",
    "Cercospora_leaf_spot Gray_leaf_spot": "灰斑病", "Common_rust_": "普通锈病",
    "Northern_Leaf_Blight": "大斑病", "Esca_(Black_Measles)": "埃斯卡病",
    "Leaf_blight_(Isariopsis_Leaf_Spot)": "叶枯病", "Haunglongbing_(Citrus_greening)": "黄龙病",
    "Bacterial_spot": "细菌性斑点病", "Early_blight": "早疫病", "Late_blight": "晚疫病",
    "Leaf_scorch": "叶焦病", "Leaf_Mold": "叶霉病", "Septoria_leaf_spot": "斑枯病",
    "Spider_mites Two-spotted_spider_mite": "二斑叶螨", "Target_Spot": "靶斑病",
    "Tomato_Yellow_Leaf_Curl_Virus": "黄化曲叶病毒病", "Tomato_mosaic_virus": "花叶病毒病",
}


def label_name(label: str) -> str:
    crop, _, condition = label.partition("___")
    if crop in _CROPS and condition in _CONDITIONS:
        return _CROPS[crop] + _CONDITIONS[condition]
    return label


def model_files_ready() -> bool:
    return MODEL_PATH.is_file() and CLASSES_PATH.is_file()


def _load_model() -> tuple[torch.nn.Module, list[str]]:
    if not model_files_ready():
        raise FileNotFoundError(
            "本地病害模型或类别映射不存在；请先准备 PlantVillage 数据并运行 scripts/train_disease.py"
        )

    raw_classes = json.loads(CLASSES_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw_classes, dict):
        raise ValueError("类别映射必须是 index -> 类名 JSON 对象")
    try:
        indices = sorted(int(index) for index in raw_classes)
    except (TypeError, ValueError) as error:
        raise ValueError("类别索引必须为从 0 开始连续的整数") from error
    if indices != list(range(len(indices))) or len(indices) < 3:
        raise ValueError("类别映射必须包含至少三个从 0 开始连续的类别索引")
    classes = [raw_classes[str(index)] for index in indices]
    if any(not isinstance(label, str) or not label for label in classes):
        raise ValueError("类别名必须为非空字符串")

    checkpoint = torch.load(MODEL_PATH, map_location="cpu", weights_only=True)
    if not isinstance(checkpoint, dict) or checkpoint.get("model_name") != MODEL_NAME:
        raise ValueError("本地病害模型格式或模型结构无效")
    if checkpoint.get("classes") != classes:
        raise ValueError("权重类别与 classes.json 不匹配")

    model = timm.create_model(MODEL_NAME, pretrained=False, num_classes=len(classes))
    model.load_state_dict(checkpoint["state_dict"], strict=True)
    model.to(torch.device("cpu"))
    model.eval()
    return model, classes


def ensure_model_loaded() -> tuple[torch.nn.Module, list[str]]:
    """Load local artifacts once; never fetch pretrained or other network weights."""
    global _MODEL, _CLASSES
    if _MODEL is not None and _CLASSES is not None:
        return _MODEL, _CLASSES
    with _MODEL_LOCK:
        if _MODEL is None or _CLASSES is None:
            _MODEL, _CLASSES = _load_model()
    return _MODEL, _CLASSES


def _preprocess(image_bytes: bytes) -> tuple[np.ndarray, torch.Tensor]:
    encoded = np.frombuffer(image_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    if bgr is None or bgr.size == 0:
        raise ValueError("无法解码图片")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    resized = cv2.resize(rgb, (IMAGE_SIZE, IMAGE_SIZE), interpolation=cv2.INTER_AREA)
    tensor = resized.astype(np.float32) / 255.0
    tensor = (tensor - IMAGE_MEAN) / IMAGE_STD
    tensor = torch.from_numpy(np.transpose(tensor, (2, 0, 1))).unsqueeze(0)
    return resized, tensor


def diagnose(image_bytes: bytes) -> dict:
    """Return the fixed public contract using CPU logits and PyTorch Grad-CAM."""
    original_rgb, input_tensor = _preprocess(image_bytes)
    model, classes = ensure_model_loaded()

    # timm's MobileNetV3 exposes `blocks`, while torchvision exposes `features`.
    # The last timm feature block is the final spatial activation layer.
    target_layer = model.blocks[-1]
    with _INFERENCE_LOCK:
        with torch.no_grad():
            logits = model(input_tensor)
            probabilities = torch.softmax(logits[0], dim=0)
            count = min(3, len(classes))
            values, indices = torch.topk(probabilities, k=count)
            indices_list = indices.tolist()
            selected = values.tolist()
        # Normalize only the displayed Top-3 so the contract sums to one.
        # This is a conditional distribution among the three displayed classes.
        top_total = sum(selected)
        top3 = [
            {"label": classes[index], "prob": float(probability / top_total)}
            for index, probability in zip(indices_list, selected)
        ]
        with GradCAM(model=model, target_layers=[target_layer]) as cam:
            grayscale_cam = cam(
                input_tensor=input_tensor,
                targets=[ClassifierOutputTarget(indices_list[0])],
            )[0]

    lesion_ratio = float(np.mean(grayscale_cam > 0.5))
    severity = "轻" if lesion_ratio < 0.10 else "中" if lesion_ratio < 0.25 else "重"
    heatmap = cv2.applyColorMap(
        np.uint8(np.clip(grayscale_cam, 0, 1) * 255),
        cv2.COLORMAP_JET,
    )
    heatmap = cv2.cvtColor(heatmap, cv2.COLOR_BGR2RGB)
    overlay = cv2.addWeighted(original_rgb, 0.55, heatmap, 0.45, 0)
    success, jpeg = cv2.imencode(".jpg", cv2.cvtColor(overlay, cv2.COLOR_RGB2BGR))
    if not success:
        raise RuntimeError("Grad-CAM 热力图编码失败")

    result = {
        "top3": top3,
        "heatmap_base64": base64.b64encode(jpeg.tobytes()).decode("ascii"),
        "lesion_ratio": lesion_ratio,
        "severity": severity,
        "prescription": None,
    }
    logger.debug("本地病害识别完成：severity=%s lesion_ratio=%.4f", severity, lesion_ratio)
    return result
