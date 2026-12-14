"""本地向量 + BM25 混合检索与 OpenVINO 本地模型回答。"""

from __future__ import annotations

import json
import logging
import pickle
import re
import threading
from difflib import SequenceMatcher

import numpy as np
from fastembed import TextEmbedding

from app.services import local_llm_service
from app.services.rag_documents import tokenize_chinese
from backend.app.agricultural_knowledge import find_knowledge, load_agricultural_knowledge
from backend.app.config import ROOT

log = logging.getLogger(__name__)

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
INDEX_DIR = ROOT / "data" / "index"
MODEL_CACHE_DIR = ROOT / "data" / "cache" / "fastembed"
VECTOR_RECALL_K = 20
BM25_RECALL_K = 20
RRF_K = 60
MIN_VECTOR_SIMILARITY = 0.35

_INDEX: tuple[list[dict[str, str]], np.ndarray, object] | None = None
_EMBEDDING_MODEL: TextEmbedding | None = None
_INDEX_LOCK = threading.Lock()
_MODEL_LOCK = threading.Lock()


class IndexUnavailable(RuntimeError):
    """本地索引尚未构建或文件损坏。"""


def _load_index() -> tuple[list[dict[str, str]], np.ndarray, object]:
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    with _INDEX_LOCK:
        if _INDEX is not None:
            return _INDEX
        docs_path = INDEX_DIR / "docs.json"
        embeddings_path = INDEX_DIR / "embeddings.npy"
        bm25_path = INDEX_DIR / "bm25.pkl"
        if not all(path.is_file() for path in (docs_path, embeddings_path, bm25_path)):
            raise IndexUnavailable("本地知识索引不存在，请先运行 python scripts/build_index.py")
        try:
            documents = json.loads(docs_path.read_text(encoding="utf-8"))
            embeddings = np.load(embeddings_path, allow_pickle=False)
            with bm25_path.open("rb") as source:
                bm25 = pickle.load(source)
        except (OSError, ValueError, EOFError, pickle.PickleError) as error:
            raise IndexUnavailable("本地知识索引无法读取，请重新运行 scripts/build_index.py") from error
        if (
            not isinstance(documents, list)
            or not documents
            or embeddings.ndim != 2
            or embeddings.shape[0] != len(documents)
            or not np.isfinite(embeddings).all()
            or getattr(bm25, "corpus_size", None) != len(documents)
            or not all(
                isinstance(item, dict)
                and all(isinstance(item.get(key), str) for key in ("id", "title", "content"))
                for item in documents
            )
        ):
            raise IndexUnavailable("本地知识索引文件不匹配，请重新运行 scripts/build_index.py")
        _INDEX = (documents, embeddings.astype(np.float32, copy=False), bm25)
        return _INDEX


def _get_embedding_model() -> TextEmbedding:
    global _EMBEDDING_MODEL
    if _EMBEDDING_MODEL is None:
        with _MODEL_LOCK:
            if _EMBEDDING_MODEL is None:
                try:
                    _EMBEDDING_MODEL = TextEmbedding(
                        model_name=MODEL_NAME,
                        cache_dir=str(MODEL_CACHE_DIR),
                        threads=4,
                        providers=["CPUExecutionProvider"],
                        cuda=False,
                        local_files_only=True,
                    )
                except Exception as error:
                    raise IndexUnavailable(
                        "本地向量模型缓存不可用，请运行 python scripts/build_index.py"
                    ) from error
    return _EMBEDDING_MODEL


def _empty_query_results(documents: list[dict[str, str]], top_k: int):
    return [
        {"id": item["id"], "title": item["title"], "content": item["content"], "score": 0.0, "source": "both"}
        for item in documents[:top_k]
    ]


def retrieve(query: str, top_k: int = 5) -> list[dict]:
    if top_k < 1:
        return []
    documents, embeddings, bm25 = _load_index()
    cleaned_query = query.strip()
    if not cleaned_query:
        return _empty_query_results(documents, top_k)

    query_vector = np.asarray(
        next(iter(_get_embedding_model().embed([cleaned_query]))),
        dtype=np.float32,
    )
    query_norm = float(np.linalg.norm(query_vector))
    doc_norms = np.linalg.norm(embeddings, axis=1)
    if query_norm == 0:
        cosine_scores = np.zeros(len(documents), dtype=np.float32)
    else:
        cosine_scores = (embeddings @ query_vector) / np.maximum(doc_norms * query_norm, 1e-12)

    vector_order = np.argsort(-cosine_scores, kind="stable")[:min(VECTOR_RECALL_K, len(documents))]
    tokenized_query = tokenize_chinese(cleaned_query)
    bm25_scores = np.asarray(bm25.get_scores(tokenized_query), dtype=np.float32)
    # 零分文档没有词项证据，不参与 BM25 的投票，避免打乱纯语义召回。
    bm25_positive = [index for index in np.argsort(-bm25_scores, kind="stable") if bm25_scores[index] > 0]
    bm25_order = bm25_positive[:min(BM25_RECALL_K, len(bm25_positive))]

    if not bm25_order and float(cosine_scores[vector_order[0]]) < MIN_VECTOR_SIMILARITY:
        return []

    reciprocal_scores: dict[int, float] = {}
    sources: dict[int, set[str]] = {}
    for source, indices in (("vector", vector_order), ("bm25", bm25_order)):
        for rank, index in enumerate(indices, start=1):
            reciprocal_scores[int(index)] = reciprocal_scores.get(int(index), 0.0) + 1.0 / (RRF_K + rank)
            sources.setdefault(int(index), set()).add(source)

    ranked = sorted(reciprocal_scores, key=lambda index: reciprocal_scores[index], reverse=True)[:top_k]
    return [
        {
            "id": documents[index]["id"],
            "title": documents[index]["title"],
            "content": documents[index]["content"],
            "score": float(reciprocal_scores[index]),
            "source": "both" if len(sources[index]) == 2 else next(iter(sources[index])),
        }
        for index in ranked
    ]


def _template_answer(results: list[dict]) -> str:
    lines = ["【检索结果】"]
    if not results:
        lines.append("本地资料不足以回答这个问题。请补充作物名称、生育期或具体症状。")
    for index, item in enumerate(results[:3], start=1):
        lines.append(f"{index}. {item['title']}\n{_excerpt(item)}")
    return "\n\n".join(lines)


def _excerpt(item: dict) -> str:
    lines = item["content"].splitlines()
    return "\n".join(line for line in lines if line.startswith(("适用范围：", "摘要："))) or item["content"]


def _summary(item: dict) -> str:
    return next(
        (line.removeprefix("摘要：") for line in item["content"].splitlines() if line.startswith("摘要：")),
        item["content"],
    )


def _matching_crops(query: str, results: list[dict]) -> list[dict]:
    crops = {entry.item.id: entry.crops for entry in load_agricultural_knowledge()}
    normalized = query.casefold()
    mentioned = {name for names in crops.values() for name in names if name in normalized}
    if not mentioned:
        return results
    return [doc for doc in results if not crops.get(doc["id"]) or crops[doc["id"]] & mentioned]


def retrieve_only(query: str, top_k: int = 5) -> dict:
    """Return matching local references without invoking a language model."""
    results = _matching_crops(query, retrieve(query, top_k=top_k))
    return {
        "answer": _template_answer(results),
        "sources": results[:3],
    }


def _local_llm_answer(query: str, results: list[dict]) -> tuple[str, list[dict]]:
    candidates = results[:3]
    if not candidates:
        return "", []
    snippets = "\n\n".join(
        f"[{index}] {item['title']}\n{_excerpt(item)}" for index, item in enumerate(candidates, start=1)
    )
    question = query.replace("<|", "").replace("|>", "")
    prompt = (
        "<|im_start|>system\n"
        "你是农业资料编辑。根据问题，选取相关资料中的原句，给出有针对性的简短中文回答。"
        "<|im_end|>\n"
        "<|im_start|>user\n"
        f"问题：{question}\n参考资料：\n{snippets}\n"
        "请用资料中的2至3句话回答问题，优先摘取具体建议。不得增加药名和数字。"
        "用[编号]标明每段话的来源，例如：[1] 具体建议。没有相关资料只输出0。"
        "<|im_end|>\n"
        "<|im_start|>assistant\n"
    )
    generated = local_llm_service.generate(prompt, max_new_tokens=180).strip()
    if re.fullmatch(r"\[?0\]?[.。]?", generated):
        return "", []
    if match := re.fullmatch(r"(\d+)[.。]?", generated):
        generated = f"[{match[1]}]"
    citations = re.compile(r"[\[【](\d+)[\]】]")
    indices = list(dict.fromkeys(int(n) for n in citations.findall(generated)))
    if any(i < 1 or i > len(candidates) for i in indices):
        raise ValueError("本地回答引用编号越界")
    text = citations.sub("", generated).strip()
    if re.search(r"[\[\]【】]|https?://|<\|", text):
        raise ValueError("本地回答含有未核对的引用")

    # 小模型偶尔省略编号或改写原文。只展示能在候选资料中定位到的原句。
    documents = [candidates[i - 1] for i in indices] if indices else candidates
    sentences: list[str] = []
    sources: list[dict] = []
    matcher = SequenceMatcher(None, "", text, autojunk=False)
    for doc in documents:
        summary = _summary(doc)
        matches = []
        for line in re.split(r"(?<=。)", summary):
            if not line:
                continue
            matcher.set_seq1(line)
            # 连续相同的短句可以定位到原文，避免仅凭作物名或病名推断来源。
            if matcher.find_longest_match().size >= min(8, len(line)):
                matches.append(line)
        if not matches and indices and (not text or doc["title"] in text):
            matches = [summary]
        if matches:
            sentences.extend(matches[:3 - len(sentences)])
            sources.append(doc)
        if len(sentences) == 3:
            break
    if not sentences:
        raise ValueError("本地回答缺少可核对的原文")
    return "".join(sentences), sources


def answer(query: str, top_k: int = 5) -> dict:
    try:
        results = _matching_crops(query, retrieve(query, top_k=top_k))
    except IndexUnavailable as error:
        log.warning("本地混合索引不可用，使用农技条目匹配 (%s)", error)
        matches = [
            {"id": entry.id, "title": entry.title, "content": f"适用范围：{entry.scope}\n摘要：{entry.summary}",
             "score": 0.0, "source": "keyword"}
            for entry in find_knowledge(query)[:min(3, top_k)]
        ]
        return {
            "answer": "本地索引暂不可用，已按关键词匹配。\n" + _template_answer(matches),
            "sources": matches,
            "fallback": True,
        }

    try:
        selected = _local_llm_answer(query, results)
        if isinstance(selected, tuple):
            generated, answer_sources = selected
        else:  # Allows lightweight in-process test and extension adapters.
            generated, answer_sources = selected, results
        if not generated:
            return {"answer": _template_answer([]), "sources": [], "fallback": True}
        return {"answer": generated, "sources": answer_sources, "fallback": False}
    except Exception as error:
        log.warning("本地模型生成或引用核对失败，改用检索模板 (%s)", type(error).__name__)

    return {
        "answer": _template_answer(results),
        "sources": results[:3],
        "fallback": True,
    }
