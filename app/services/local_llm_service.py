"""Lazy local OpenVINO GenAI inference, preferring this machine's NPU."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from backend.app.config import Settings

log = logging.getLogger(__name__)
_SETTINGS = Settings()
MODEL_PATH = _SETTINGS.local_llm_model_path
REQUESTED_DEVICE = _SETTINGS.local_llm_device
MODEL_NAME = "Qwen2.5-1.5B-Instruct INT4"
MAX_NEW_TOKENS = 256

_PIPELINE = None
_ACTIVE_DEVICE: str | None = None
_DEVICE_FALLBACK_REASON: str | None = None
_PIPELINE_LOCK = threading.Lock()
_INFERENCE_LOCK = threading.Lock()


def _model_ready() -> bool:
    return all(
        (MODEL_PATH / filename).is_file()
        for filename in ("openvino_model.xml", "openvino_model.bin", "tokenizer_config.json")
    )


def status() -> dict[str, str | bool | None]:
    """Report model files, requested device, and the device actually loaded."""
    ready = _model_ready()
    return {
        "ready": ready,
        "loaded": _PIPELINE is not None,
        "model": MODEL_NAME if ready else None,
        "device": _ACTIVE_DEVICE or ("待首次推理验证" if ready else "knowledge"),
        "requested_device": REQUESTED_DEVICE if ready else None,
        "active_device": _ACTIVE_DEVICE,
        "fallback_reason": _DEVICE_FALLBACK_REASON,
    }


def active_device() -> str | None:
    return _ACTIVE_DEVICE


def _load_pipeline(*, force_cpu: bool = False):
    global _PIPELINE, _ACTIVE_DEVICE, _DEVICE_FALLBACK_REASON
    if _PIPELINE is not None:
        return _PIPELINE

    with _PIPELINE_LOCK:
        if _PIPELINE is not None:
            return _PIPELINE
        if not _model_ready():
            raise FileNotFoundError(
                "本地问答模型未下载，请先运行 python scripts/download_local_llm.py"
            )

        try:
            import openvino as ov
            import openvino_genai as ov_genai
        except ImportError as error:
            raise RuntimeError(
                "本地问答运行时未安装，请按 backend/requirements.txt 安装依赖"
            ) from error

        available_devices = ov.Core().available_devices
        candidates: list[str] = []
        if force_cpu:
            candidates.append("CPU")
        elif REQUESTED_DEVICE == "CPU":
            candidates.append("CPU")
        else:
            preference = {
                "GPU": ("GPU", "CPU"),
                "NPU": ("NPU", "GPU", "CPU"),
                "AUTO": ("GPU", "NPU", "CPU"),
            }[REQUESTED_DEVICE]
            candidates.extend(device for device in preference if device in available_devices)
            if "CPU" not in candidates:
                candidates.append("CPU")
            if REQUESTED_DEVICE == "NPU" and "NPU" not in available_devices:
                _DEVICE_FALLBACK_REASON = (
                    "当前设备没有可用 Intel NPU，已尝试 GPU 和 CPU"
                )
            elif REQUESTED_DEVICE == "GPU" and "GPU" not in available_devices:
                _DEVICE_FALLBACK_REASON = "OpenVINO 未检测到 GPU，已回退到 CPU"

        last_error: Exception | None = None
        for device in dict.fromkeys(candidates):
            try:
                log.info("正在加载本地问答模型：%s，设备 %s", MODEL_NAME, device)
                _PIPELINE = ov_genai.LLMPipeline(str(MODEL_PATH), device)
                _ACTIVE_DEVICE = device
                if device == "CPU" and REQUESTED_DEVICE in {"NPU", "GPU", "AUTO"}:
                    _DEVICE_FALLBACK_REASON = (
                        _DEVICE_FALLBACK_REASON or "加速设备不可用，当前使用 CPU"
                    )
                else:
                    _DEVICE_FALLBACK_REASON = None
                log.info("本地问答模型已加载：%s", device)
                return _PIPELINE
            except Exception as error:
                last_error = error
                if device in {"NPU", "GPU"}:
                    _DEVICE_FALLBACK_REASON = f"{device} 加载失败，正在尝试其它设备"
                log.warning(
                    "OpenVINO %s 加载本地问答模型失败 (%s)",
                    device,
                    type(error).__name__,
                )
        if last_error is not None:
            _DEVICE_FALLBACK_REASON = "本地模型未能在目标设备或 CPU 上加载"
        raise RuntimeError("本地问答模型无法在所选加速设备或 CPU 上加载") from last_error


def generate(prompt: str, *, max_new_tokens: int = MAX_NEW_TOKENS) -> str:
    """Generate a locally grounded answer; no HTTP or external API is used."""
    if not prompt.strip():
        raise ValueError("本地模型输入不能为空")
    global _PIPELINE, _ACTIVE_DEVICE, _DEVICE_FALLBACK_REASON
    with _INFERENCE_LOCK:
        pipeline = _load_pipeline()
        try:
            result = pipeline.generate(
                prompt,
                max_new_tokens=max_new_tokens,
                do_sample=False,
            )
        except Exception:
            if _ACTIVE_DEVICE not in {"NPU", "GPU"} or REQUESTED_DEVICE == "CPU":
                raise
            failed_device = _ACTIVE_DEVICE
            log.warning("%s 首次生成失败，尝试在 CPU 上重新运行本地模型", failed_device)
            with _PIPELINE_LOCK:
                _PIPELINE = None
                _ACTIVE_DEVICE = None
                _DEVICE_FALLBACK_REASON = f"{failed_device} 推理失败，已尝试回退到 CPU"
            pipeline = _load_pipeline(force_cpu=True)
            result = pipeline.generate(
                prompt,
                max_new_tokens=max_new_tokens,
                do_sample=False,
            )

    outputs = getattr(result, "texts", None)
    if outputs is None and isinstance(result, str):
        text = result
    elif outputs:
        text = outputs[0]
    else:
        raise RuntimeError("本地模型没有生成文本")
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("本地模型返回了空回答")
    return text.strip()
