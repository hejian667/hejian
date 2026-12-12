"""Download the pinned OpenVINO INT4 Chinese assistant model for offline use."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from huggingface_hub import snapshot_download

MODEL_REPOSITORY = "OpenVINO/Qwen2.5-1.5B-Instruct-int4-ov"
MODEL_REVISION = "4d14c299e35d8b74e3471f9e92bd1377fae50736"
MODEL_DIRECTORY = ROOT / "models" / "qwen2.5-1.5b-instruct-int4-ov"


def main() -> int:
    try:
        MODEL_DIRECTORY.mkdir(parents=True, exist_ok=True)
        snapshot_download(
            repo_id=MODEL_REPOSITORY,
            revision=MODEL_REVISION,
            local_dir=MODEL_DIRECTORY,
        )
    except Exception as error:
        print(f"本地问答模型下载失败：{error}", file=sys.stderr)
        print(
            "请在可联网环境重试，然后保留 models/qwen2.5-1.5b-instruct-int4-ov/ "
            "目录供离线推理使用。",
            file=sys.stderr,
        )
        return 1

    required = ("openvino_model.xml", "openvino_model.bin", "tokenizer_config.json")
    missing = [name for name in required if not (MODEL_DIRECTORY / name).is_file()]
    if missing:
        print(f"模型文件不完整，缺少：{', '.join(missing)}", file=sys.stderr)
        return 1

    total_bytes = sum(
        item.stat().st_size for item in MODEL_DIRECTORY.rglob("*")
        if item.is_file() and ".cache" not in item.parts
    )
    print(f"模型仓库：{MODEL_REPOSITORY}@{MODEL_REVISION}")
    print(f"模型目录：{MODEL_DIRECTORY}")
    print(f"模型文件总大小：{total_bytes} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
