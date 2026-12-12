"""构建农业知识库的本地向量与 BM25 混合索引。"""

from __future__ import annotations

import json
import pickle
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from fastembed import TextEmbedding
from rank_bm25 import BM25Okapi

from app.services.rag_documents import knowledge_documents, tokenize_chinese

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
INDEX_DIR = ROOT / "data" / "index"
MODEL_CACHE_DIR = ROOT / "data" / "cache" / "fastembed"


def build_index() -> tuple[int, float, int]:
    started_at = time.perf_counter()
    documents = knowledge_documents()
    if not documents:
        raise RuntimeError("本地知识库没有可索引条目")

    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    embedding_model = TextEmbedding(
        model_name=MODEL_NAME,
        cache_dir=str(MODEL_CACHE_DIR),
        threads=4,
        providers=["CPUExecutionProvider"],
        cuda=False,
    )
    texts = [f"{item['title']}\n{item['content']}" for item in documents]
    embeddings = np.asarray(list(embedding_model.embed(texts)), dtype=np.float32)
    if embeddings.ndim != 2 or embeddings.shape[0] != len(documents):
        raise RuntimeError("Embedding 模型返回了无效的向量矩阵")

    tokenized_documents = [
        tokenize_chinese(f"{item['title']}\n{item['content']}")
        for item in documents
    ]
    bm25 = BM25Okapi(tokenized_documents)

    temp_files = {
        "embeddings.npy": INDEX_DIR / "embeddings.npy.tmp",
        "docs.json": INDEX_DIR / "docs.json.tmp",
        "bm25.pkl": INDEX_DIR / "bm25.pkl.tmp",
    }
    with temp_files["embeddings.npy"].open("wb") as output:
        np.save(output, embeddings, allow_pickle=False)
    temp_files["docs.json"].write_text(
        json.dumps(documents, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with temp_files["bm25.pkl"].open("wb") as output:
        pickle.dump(bm25, output, protocol=pickle.HIGHEST_PROTOCOL)

    for name, temporary in temp_files.items():
        temporary.replace(INDEX_DIR / name)

    total_bytes = sum((INDEX_DIR / name).stat().st_size for name in temp_files)
    elapsed = time.perf_counter() - started_at
    print(f"条目数：{len(documents)}")
    print(f"构建耗时：{elapsed:.2f} 秒")
    print(f"索引总字节数：{total_bytes}")
    print(f"索引位置：{INDEX_DIR}")
    print(f"CPU 模型缓存：{MODEL_CACHE_DIR}")
    return len(documents), elapsed, total_bytes


if __name__ == "__main__":
    try:
        build_index()
    except Exception as error:
        print(f"索引构建失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
