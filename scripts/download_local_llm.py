"""Download the official OpenVINO INT4 export of Qwen/Qwen3.5-0.8B."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from huggingface_hub import snapshot_download

SOURCE_MODEL_ID = "Qwen/Qwen3.5-0.8B"
MODEL_REPOSITORY = "OpenVINO/Qwen3.5-0.8B-int4-ov"
MODEL_REVISION = "c509b52e248feaa93aaeb51adf4f340b43422aee"
MODEL_DIRECTORY = ROOT / "models" / "qwen3.5-0.8b-int4-ov"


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
            "请在可联网环境重试，然后保留 models/qwen3.5-0.8b-int4-ov/ "
            "目录供离线推理使用。",
            file=sys.stderr,
        )
        return 1

    required = (
        "openvino_language_model.xml",
        "openvino_language_model.bin",
        "openvino_tokenizer.xml",
        "openvino_tokenizer.bin",
        "tokenizer_config.json",
    )
    missing = [
        name for name in required
        if not (MODEL_DIRECTORY / name).is_file() or (MODEL_DIRECTORY / name).stat().st_size == 0
    ]
    if missing:
        print(f"模型文件不完整，缺少：{', '.join(missing)}", file=sys.stderr)
        return 1

    total_bytes = sum(
        item.stat().st_size for item in MODEL_DIRECTORY.rglob("*")
        if item.is_file() and ".cache" not in item.parts
    )
    print(f"原始模型：{SOURCE_MODEL_ID}")
    print(f"OpenVINO INT4 导出：{MODEL_REPOSITORY}@{MODEL_REVISION}")
    print(f"模型目录：{MODEL_DIRECTORY}")
    print(f"模型文件总大小：{total_bytes} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
