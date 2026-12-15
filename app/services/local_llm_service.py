"""Lazy local OpenVINO GenAI inference, with GPU-first device selection.

Qwen3.5's official INT4 export is a VLM, so text-only RAG prompts use
VLMPipeline without loading or sending an image. Legacy LLM exports remain
supported when LOCAL_LLM_MODEL_PATH points to one.
"""

from __future__ import annotations

import logging
import threading

from backend.app.config import Settings

log = logging.getLogger(__name__)
_SETTINGS = Settings()
MODEL_PATH = _SETTINGS.local_llm_model_path
REQUESTED_DEVICE = _SETTINGS.local_llm_device
MODEL_NAME = "Qwen/Qwen3.5-0.8B (OpenVINO INT4)"
MAX_NEW_TOKENS = 256

_PIPELINE = None
_PIPELINE_KIND: str | None = None
_ACTIVE_DEVICE: str | None = None
_DEVICE_FALLBACK_REASON: str | None = None
_PIPELINE_LOCK = threading.Lock()
_INFERENCE_LOCK = threading.Lock()


def _gpu_devices(core) -> list[str]:
    devices = [
        device for device in core.available_devices
        if device == "GPU" or device.startswith("GPU.")
    ]

    def priority(device: str) -> tuple[int, str]:
        try:
            full_name = str(core.get_property(device, "FULL_DEVICE_NAME")).upper()
        except Exception:
            full_name = ""
        return (0 if "NVIDIA" in full_name else 1, device)

    return sorted(devices, key=priority)


def _is_accelerator_device(device: str | None) -> bool:
    return device == "NPU" or device == "GPU" or bool(device and device.startswith("GPU."))


def _model_ready() -> bool:
    if not (MODEL_PATH / "tokenizer_config.json").is_file():
        return False
    if (MODEL_PATH / "openvino_language_model.xml").is_file():
        required = ("openvino_language_model.xml", "openvino_language_model.bin")
    else:
        required = ("openvino_model.xml", "openvino_model.bin")
    return all(
        (MODEL_PATH / filename).is_file() and (MODEL_PATH / filename).stat().st_size > 0
        for filename in required
    )


def _is_vlm_model() -> bool:
    return (MODEL_PATH / "openvino_language_model.xml").is_file()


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
    global _PIPELINE, _PIPELINE_KIND, _ACTIVE_DEVICE, _DEVICE_FALLBACK_REASON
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

        core = ov.Core()
        available_devices = core.available_devices
        gpu_devices = _gpu_devices(core)
        candidates: list[str] = []
        if force_cpu:
            candidates.append("CPU")
        elif REQUESTED_DEVICE == "CPU":
            candidates.append("CPU")
        else:
            preference = {
                "GPU": (*gpu_devices, "CPU"),
                "NPU": ("NPU", *gpu_devices, "CPU"),
                "AUTO": (*gpu_devices, "NPU", "CPU"),
            }[REQUESTED_DEVICE]
            candidates.extend(device for device in preference if device in available_devices)
            if "CPU" not in candidates:
                candidates.append("CPU")
            if REQUESTED_DEVICE == "NPU" and "NPU" not in available_devices:
                _DEVICE_FALLBACK_REASON = (
                    "OpenVINO 未检测到 NPU"
                )
            elif REQUESTED_DEVICE == "GPU" and not gpu_devices:
                _DEVICE_FALLBACK_REASON = "OpenVINO 未检测到 GPU，已回退到 CPU"

        last_error: Exception | None = None
        for device in dict.fromkeys(candidates):
            try:
                log.info("正在加载本地问答模型：%s，设备 %s", MODEL_NAME, device)
                if _is_vlm_model():
                    _PIPELINE = ov_genai.VLMPipeline(str(MODEL_PATH), device)
                    _PIPELINE_KIND = "vlm"
                else:
                    _PIPELINE = ov_genai.LLMPipeline(str(MODEL_PATH), device)
                    _PIPELINE_KIND = "llm"
                _ACTIVE_DEVICE = device
                preferred_gpu = gpu_devices[0] if gpu_devices else None
                if device == REQUESTED_DEVICE or (
                    REQUESTED_DEVICE in {"GPU", "AUTO"} and device == preferred_gpu
                ):
                    _DEVICE_FALLBACK_REASON = None
                elif device == "CPU" and not _DEVICE_FALLBACK_REASON:
                    _DEVICE_FALLBACK_REASON = "加速设备不可用，当前使用 CPU"
                log.info("本地问答模型已加载：%s", device)
                return _PIPELINE
            except Exception as error:
                _PIPELINE = None
                _PIPELINE_KIND = None
                last_error = error
                if _is_accelerator_device(device):
                    _DEVICE_FALLBACK_REASON = f"{device} 加载失败，已切换设备"
                log.warning(
                    "OpenVINO %s 加载本地问答模型失败 (%s): %s",
                    device,
                    type(error).__name__,
                    error,
                )
        if last_error is not None:
            _DEVICE_FALLBACK_REASON = "本地模型未能在目标设备或 CPU 上加载"
        raise RuntimeError("本地问答模型无法在所选加速设备或 CPU 上加载") from last_error


def generate(prompt: str, *, max_new_tokens: int = MAX_NEW_TOKENS) -> str:
    """Generate a locally grounded answer; no HTTP or external API is used."""
    if not prompt.strip():
        raise ValueError("本地模型输入不能为空")
    global _PIPELINE, _PIPELINE_KIND, _ACTIVE_DEVICE, _DEVICE_FALLBACK_REASON

    def run_generation(pipeline):
        if _PIPELINE_KIND == "vlm":
            import openvino_genai as ov_genai

            generation_config = ov_genai.GenerationConfig()
            generation_config.max_new_tokens = max_new_tokens
            generation_config.do_sample = False
            generation_config.num_return_sequences = 1
            return pipeline.generate(prompt, generation_config=generation_config)
        return pipeline.generate(prompt, max_new_tokens=max_new_tokens, do_sample=False)

    with _INFERENCE_LOCK:
        pipeline = _load_pipeline()
        try:
            result = run_generation(pipeline)
        except Exception:
            if not _is_accelerator_device(_ACTIVE_DEVICE) or REQUESTED_DEVICE == "CPU":
                raise
            failed_device = _ACTIVE_DEVICE
            log.warning("%s 首次生成失败，尝试在 CPU 上重新运行本地模型", failed_device)
            with _PIPELINE_LOCK:
                _PIPELINE = None
                _PIPELINE_KIND = None
                _ACTIVE_DEVICE = None
                _DEVICE_FALLBACK_REASON = f"{failed_device} 推理失败，已尝试回退到 CPU"
            pipeline = _load_pipeline(force_cpu=True)
            result = run_generation(pipeline)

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
