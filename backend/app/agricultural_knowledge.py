"""经人工整理的官方农技资料与本地检索。"""

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

KNOWLEDGE_PATH = Path(__file__).with_name("agricultural_knowledge.json")
log = logging.getLogger(__name__)


class SourceDetails(BaseModel):
    title: str
    publisher: str
    url: str
    published_on: date

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
            raise ValueError("资料原文必须使用有效的网页地址")
        return value


class KnowledgeSource(SourceDetails):
    id: str


class EntryDetails(BaseModel):
    id: str
    title: str
    category: str
    crops: list[str]
    topics: list[str] = Field(min_length=1)
    scope: str
    summary: str


class StoredEntry(EntryDetails):
    source_ids: list[str] = Field(min_length=1)


class KnowledgeEntry(EntryDetails):
    sources: list[KnowledgeSource]


class KnowledgeResults(BaseModel):
    items: list[KnowledgeEntry]


class KnowledgeFile(BaseModel):
    sources: dict[str, SourceDetails]
    entries: list[StoredEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def check_references(self):
        ids = {entry.id for entry in self.entries}
        if len(ids) != len(self.entries):
            raise ValueError("农技条目编号重复")
        for entry in self.entries:
            if not set(entry.source_ids) <= self.sources.keys():
                raise ValueError(f"农技条目 {entry.id} 引用了不存在的资料")
        return self


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _contains(text: str, term: str) -> bool:
    if term.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None
    return term in text


@dataclass(frozen=True)
class IndexedEntry:
    item: KnowledgeEntry
    title: str
    crops: frozenset[str]
    topics: tuple[str, ...]
    searchable: str


@cache
def load_agricultural_knowledge() -> tuple[IndexedEntry, ...]:
    data = KnowledgeFile.model_validate_json(KNOWLEDGE_PATH.read_bytes())
    sources = {
        key: KnowledgeSource(id=key, **source.model_dump()) for key, source in data.sources.items()
    }
    return tuple(
        IndexedEntry(
            item=KnowledgeEntry(
                **entry.model_dump(exclude={"source_ids"}),
                sources=[sources[key] for key in entry.source_ids],
            ),
            title=_normalize(entry.title),
            crops=frozenset(_normalize(crop) for crop in entry.crops),
            topics=tuple(dict.fromkeys(map(_normalize, entry.topics))),
            searchable=_normalize(" ".join([entry.category, entry.scope, entry.summary])),
        )
        for entry in data.entries
    )


def browse_knowledge(query: str) -> KnowledgeResults:
    """保留旧条目/来源结构，排序由本地混合检索提供。"""
    from app.services import rag_service

    entries = load_agricultural_knowledge()
    by_id = {entry.item.id: entry.item for entry in entries}
    try:
        matches = rag_service.retrieve(query, top_k=5 if query.strip() else len(entries))
    except rag_service.IndexUnavailable as error:
        # 新环境先构建索引；此期间已有页面仍可浏览原知识库。
        log.warning("混合索引暂不可用，使用原知识检索：%s", error)
        return _legacy_browse_knowledge(query)
    return KnowledgeResults(items=[
        by_id[match["id"]] for match in matches if match["id"] in by_id
    ])


def _legacy_browse_knowledge(query: str) -> KnowledgeResults:
    entries = load_agricultural_knowledge()
    terms = _normalize(query).split()
    if not terms:
        return KnowledgeResults(items=[entry.item for entry in entries])

    matches = []
    for entry in entries:
        labels = {entry.title, *entry.crops, *entry.topics}
        scores = [
            3 if any(_contains(label, term) for label in labels)
            else 1 if _contains(entry.searchable, term)
            else 0
            for term in terms
        ]
        if all(scores):
            matches.append((sum(scores), entry.item))
    matches.sort(key=lambda match: match[0], reverse=True)
    if not matches:
        return KnowledgeResults(items=find_knowledge(query))
    return KnowledgeResults(items=[item for _, item in matches])


def find_knowledge(question: str, *, crop: str = "", subject: str = "") -> list[KnowledgeEntry]:
    """先匹配当前问题，其次使用随附作物或明确的历史指代。"""
    entries = load_agricultural_knowledge()
    query = _normalize(question)
    crop_context = _normalize(crop)
    previous_subject = _normalize(subject)
    crop_terms = {term for entry in entries for term in entry.crops}
    mentioned = {term for term in crop_terms if _contains(query, term)}
    if mentioned:
        previous_subject = ""
    active_crops = mentioned or {
        term for term in crop_terms if _contains(crop_context or previous_subject, term)
    }

    matches = []
    for entry in entries:
        if entry.crops and active_crops and not entry.crops & active_crops:
            continue
        explicit_title = _contains(query, entry.title)
        subject_match = bool(previous_subject) and (
            _contains(previous_subject, entry.title)
            or any(len(term) >= 3 and _contains(previous_subject, term) for term in entry.topics)
        )
        topic_matches = [term for term in entry.topics if _contains(query, term)]
        if not (explicit_title or topic_matches or subject_match):
            continue
        crop_match = bool(entry.crops & active_crops)
        # 通用动作词需要作物背景。专有农技术语可以独立命中。
        if entry.crops and not (crop_match or explicit_title or subject_match):
            if not any(len(term) >= 4 for term in topic_matches):
                continue
        score = 12 * explicit_title + 4 * crop_match
        score += min(14, sum(min(7, len(term) + 1) for term in topic_matches))
        if not topic_matches and subject_match and any(
            phrase in query for phrase in (
                "它", "这个", "这种", "该", "复发", "继续", "怎么防", "如何防", "怎样防", "怎么治", "如何治", "怎样治",
            )
        ):
            score += 7
        matches.append((score, entry.item))

    matches.sort(key=lambda match: match[0], reverse=True)
    if not matches:
        return []
    minimum = max(3, matches[0][0] - 4)
    return [item for score, item in matches[:3] if score >= minimum]
