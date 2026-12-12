"""将现有本地知识条目转换为可检索文本。"""

from __future__ import annotations

import re

from backend.app.agricultural_knowledge import load_agricultural_knowledge

_TOKEN_PATTERN = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+", re.IGNORECASE)


def knowledge_documents() -> list[dict[str, str]]:
    """从 agricultural_knowledge.py 当前加载的数据生成文档，不维护副本。"""
    documents = []
    for indexed in load_agricultural_knowledge():
        item = indexed.item
        parts = [
            f"类别：{item.category}",
            f"作物：{'、'.join(item.crops)}",
            f"主题：{'、'.join(item.topics)}",
            f"适用范围：{item.scope}",
            f"摘要：{item.summary}",
            "资料来源：" + "；".join(
                f"{source.title}（{source.publisher}）" for source in item.sources
            ),
        ]
        documents.append({
            "id": item.id,
            "title": item.title,
            "content": "\n".join(parts),
        })
    return documents


def tokenize_chinese(text: str) -> list[str]:
    """为 BM25 生成中文二元词组及英文/数字词，避免整句中文无法匹配。"""
    tokens: list[str] = []
    for segment in _TOKEN_PATTERN.findall(text.casefold()):
        if segment[0] >= "\u3400":
            if len(segment) == 1:
                tokens.append(segment)
            else:
                tokens.extend(segment[index:index + 2] for index in range(len(segment) - 1))
        else:
            tokens.append(segment)
    return tokens
