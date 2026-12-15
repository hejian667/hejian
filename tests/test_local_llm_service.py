from types import ModuleType, SimpleNamespace

from app.services import local_llm_service


def _model_files(path):
    path.mkdir(parents=True, exist_ok=True)
    for filename in ("openvino_model.xml", "openvino_model.bin", "tokenizer_config.json"):
        (path / filename).write_text("local-test-artifact", encoding="utf-8")


def test_status_separates_requested_device_from_active_device(tmp_path, monkeypatch):
    _model_files(tmp_path)
    monkeypatch.setattr(local_llm_service, "MODEL_PATH", tmp_path)
    monkeypatch.setattr(local_llm_service, "REQUESTED_DEVICE", "NPU")
    monkeypatch.setattr(local_llm_service, "_PIPELINE", None)
    monkeypatch.setattr(local_llm_service, "_ACTIVE_DEVICE", None)
    monkeypatch.setattr(local_llm_service, "_DEVICE_FALLBACK_REASON", None)

    state = local_llm_service.status()

    assert state["ready"] is True
    assert state["loaded"] is False
    assert state["requested_device"] == "NPU"
    assert state["active_device"] is None
    assert state["device"] == "待首次推理验证"


def test_npu_generation_failure_retries_on_cpu(tmp_path, monkeypatch):
    _model_files(tmp_path)
    monkeypatch.setattr(local_llm_service, "MODEL_PATH", tmp_path)
    monkeypatch.setattr(local_llm_service, "REQUESTED_DEVICE", "NPU")
    monkeypatch.setattr(local_llm_service, "_PIPELINE", None)
    monkeypatch.setattr(local_llm_service, "_PIPELINE_KIND", None)
    monkeypatch.setattr(local_llm_service, "_ACTIVE_DEVICE", None)
    monkeypatch.setattr(local_llm_service, "_DEVICE_FALLBACK_REASON", None)

    openvino = ModuleType("openvino")
    openvino.Core = lambda: SimpleNamespace(available_devices=["NPU", "CPU"])
    openvino_genai = ModuleType("openvino_genai")

    class FakePipeline:
        def __init__(self, _path, device):
            self.device = device

        def generate(self, _prompt, **_kwargs):
            if self.device == "NPU":
                raise RuntimeError("mock NPU inference failure")
            return SimpleNamespace(texts=["本地 CPU 回答"])

    openvino_genai.LLMPipeline = FakePipeline
    monkeypatch.setitem(__import__("sys").modules, "openvino", openvino)
    monkeypatch.setitem(__import__("sys").modules, "openvino_genai", openvino_genai)

    assert local_llm_service.generate("测试问题") == "本地 CPU 回答"
    state = local_llm_service.status()
    assert state["loaded"] is True
    assert state["active_device"] == "CPU"
    assert "NPU 推理失败" in state["fallback_reason"]


def test_vlm_retries_on_cpu_when_gpu_cannot_load(tmp_path, monkeypatch):
    for filename in ("openvino_language_model.xml", "openvino_language_model.bin", "tokenizer_config.json"):
        (tmp_path / filename).write_text("local-test-artifact", encoding="utf-8")
    monkeypatch.setattr(local_llm_service, "MODEL_PATH", tmp_path)
    monkeypatch.setattr(local_llm_service, "REQUESTED_DEVICE", "GPU")
    for name in ("_PIPELINE", "_PIPELINE_KIND", "_ACTIVE_DEVICE", "_DEVICE_FALLBACK_REASON"):
        monkeypatch.setattr(local_llm_service, name, None)

    attempts = []

    class FakeVLM:
        def __init__(self, _path, device):
            attempts.append(device)
            if device == "GPU":
                raise RuntimeError("GPU compile failure")

        def generate(self, prompt, *, generation_config):
            assert generation_config.max_new_tokens == 40
            assert generation_config.do_sample is False
            return SimpleNamespace(texts=[prompt])

    openvino = ModuleType("openvino")
    openvino.Core = lambda: SimpleNamespace(available_devices=["CPU", "GPU"])
    genai = ModuleType("openvino_genai")
    genai.VLMPipeline = FakeVLM
    genai.GenerationConfig = SimpleNamespace
    monkeypatch.setitem(__import__("sys").modules, "openvino", openvino)
    monkeypatch.setitem(__import__("sys").modules, "openvino_genai", genai)

    assert local_llm_service.generate("本地问答", max_new_tokens=40) == "本地问答"
    assert attempts == ["GPU", "CPU"]
    state = local_llm_service.status()
    assert state["requested_device"] == "GPU"
    assert state["active_device"] == "CPU"
    assert "GPU 加载失败" in state["fallback_reason"]


def test_indexed_gpu_prefers_nvidia_device(tmp_path, monkeypatch):
    for filename in ("openvino_language_model.xml", "openvino_language_model.bin", "tokenizer_config.json"):
        (tmp_path / filename).write_text("local-test-artifact", encoding="utf-8")
    monkeypatch.setattr(local_llm_service, "MODEL_PATH", tmp_path)
    monkeypatch.setattr(local_llm_service, "REQUESTED_DEVICE", "GPU")
    for name in ("_PIPELINE", "_PIPELINE_KIND", "_ACTIVE_DEVICE", "_DEVICE_FALLBACK_REASON"):
        monkeypatch.setattr(local_llm_service, name, None)

    attempts = []
    device_names = {
        "GPU.0": "Intel(R) Graphics",
        "GPU.1": "NVIDIA GeForce RTX 5060 Laptop GPU",
    }

    class FakeCore:
        available_devices = ["CPU", "GPU.0", "GPU.1", "NPU"]

        def get_property(self, device, _property):
            return device_names[device]

    class FakeVLM:
        def __init__(self, _path, device):
            attempts.append(device)
            if device != "GPU.1":
                raise RuntimeError("Only the NVIDIA GPU succeeds in this test")

        def generate(self, prompt, *, generation_config):
            assert generation_config.do_sample is False
            return SimpleNamespace(texts=[prompt])

    openvino = ModuleType("openvino")
    openvino.Core = FakeCore
    openvino_genai = ModuleType("openvino_genai")
    openvino_genai.VLMPipeline = FakeVLM
    openvino_genai.GenerationConfig = SimpleNamespace
    monkeypatch.setitem(__import__("sys").modules, "openvino", openvino)
    monkeypatch.setitem(__import__("sys").modules, "openvino_genai", openvino_genai)

    assert local_llm_service.generate("本地问答") == "本地问答"
    assert attempts == ["GPU.1"]
    state = local_llm_service.status()
    assert state["requested_device"] == "GPU"
    assert state["active_device"] == "GPU.1"
    assert state["fallback_reason"] is None


def test_indexed_gpu_fallback_reports_failed_nvidia_device(tmp_path, monkeypatch):
    for filename in ("openvino_language_model.xml", "openvino_language_model.bin", "tokenizer_config.json"):
        (tmp_path / filename).write_text("local-test-artifact", encoding="utf-8")
    monkeypatch.setattr(local_llm_service, "MODEL_PATH", tmp_path)
    monkeypatch.setattr(local_llm_service, "REQUESTED_DEVICE", "GPU")
    for name in ("_PIPELINE", "_PIPELINE_KIND", "_ACTIVE_DEVICE", "_DEVICE_FALLBACK_REASON"):
        monkeypatch.setattr(local_llm_service, name, None)

    attempts = []
    device_names = {
        "GPU.0": "Intel(R) Graphics",
        "GPU.1": "NVIDIA GeForce RTX 5060 Laptop GPU",
    }

    class FakeCore:
        available_devices = ["CPU", "GPU.0", "GPU.1"]

        def get_property(self, device, _property):
            return device_names[device]

    class FakeVLM:
        def __init__(self, _path, device):
            attempts.append(device)
            if device == "GPU.1":
                raise RuntimeError("mock NVIDIA GPU failure")

        def generate(self, prompt, *, generation_config):
            assert generation_config.do_sample is False
            return SimpleNamespace(texts=[prompt])

    openvino = ModuleType("openvino")
    openvino.Core = FakeCore
    openvino_genai = ModuleType("openvino_genai")
    openvino_genai.VLMPipeline = FakeVLM
    openvino_genai.GenerationConfig = SimpleNamespace
    monkeypatch.setitem(__import__("sys").modules, "openvino", openvino)
    monkeypatch.setitem(__import__("sys").modules, "openvino_genai", openvino_genai)

    assert local_llm_service.generate("本地问答") == "本地问答"
    assert attempts == ["GPU.1", "GPU.0"]
    state = local_llm_service.status()
    assert state["active_device"] == "GPU.0"
    assert state["fallback_reason"] == "GPU.1 加载失败，已切换设备"
