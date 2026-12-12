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
_PIPELINE_LOCK = threading.Lock()
_INFERENCE_LOCK = threading.Lock()


def _model_ready() -> bool:
    return all(
        (MODEL_PATH / filename).is_file()
        for filename in ("openvino_model.xml", "openvino_model.bin", "tokenizer_config.json")
    )


def status() -> dict[str, str | bool]:
    """Return local model readiness without loading or compiling the model."""
    ready = _model_ready()
    return {
        "ready": ready,
        "model": MODEL_NAME if ready else None,
        "device": _ACTIVE_DEVICE or (REQUESTED_DEVICE if ready else "knowledge"),
    }


def active_device() -> str | None:
    return _ACTIVE_DEVICE


def _load_pipeline():
    global _PIPELINE, _ACTIVE_DEVICE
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
        if REQUESTED_DEVICE == "AUTO":
            candidates.extend(("NPU", "CPU"))
        elif REQUESTED_DEVICE == "NPU":
            if "NPU" in available_devices:
                candidates.append("NPU")
            candidates.append("CPU")
        elif REQUESTED_DEVICE == "CPU":
            candidates.append("CPU")
        else:
            raise ValueError("LOCAL_LLM_DEVICE 仅支持 NPU、CPU 或 AUTO")

        last_error: Exception | None = None
        for device in dict.fromkeys(candidates):
            try:
                log.info("正在加载本地问答模型：%s，设备 %s", MODEL_NAME, device)
                _PIPELINE = ov_genai.LLMPipeline(str(MODEL_PATH), device)
                _ACTIVE_DEVICE = device
                log.info("本地问答模型已加载：%s", device)
                return _PIPELINE
            except Exception as error:
                last_error = error
                log.warning(
                    "OpenVINO %s 加载本地问答模型失败 (%s)",
                    device,
                    type(error).__name__,
                )
        raise RuntimeError("本地问答模型无法在 NPU 或 CPU 上加载") from last_error


def generate(prompt: str, *, max_new_tokens: int = MAX_NEW_TOKENS) -> str:
    """Generate a locally grounded answer; no HTTP or external API is used."""
    if not prompt.strip():
        raise ValueError("本地模型输入不能为空")
    pipeline = _load_pipeline()
    with _INFERENCE_LOCK:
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
