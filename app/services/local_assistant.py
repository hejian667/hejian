"""Local text and image assistant backed by the bundled knowledge base."""

from __future__ import annotations

from backend.app.agricultural_knowledge import KnowledgeEntry, KnowledgeSource, load_agricultural_knowledge
from backend.app.assistant_model import AssistantExchange, FIELD_LABELS, FIELD_SOURCES
from backend.app.assistant_schemas import AssistantReply, Diagnosis
from app.services import disease_service, rag_service


def _latest_field(turn: AssistantExchange, history: list[AssistantExchange]):
    if turn.field_context is not None:
        return turn.field_context
    return next((item.field_context for item in reversed(history) if item.field_context), None)


def _retrieval_query(turn: AssistantExchange, history: list[AssistantExchange]) -> str:
    parts = [turn.question]
    context = _latest_field(turn, history)
    if context is not None:
        values = context.values.model_dump(exclude_none=True)
        details = [
            f"{FIELD_LABELS[name]}：{value}"
            for name, value in values.items()
            if name in FIELD_LABELS
        ]
        field = [
            f"数据来源：{FIELD_SOURCES[context.source]}",
            f"作物：{context.crop}" if context.crop else "",
            f"区域：{context.region}" if context.region else "",
            *details,
        ]
        parts.append("当前地块资料：" + "；".join(item for item in field if item))

    follow_up_terms = ("它", "这个", "这种", "该", "复发", "继续", "怎样防", "如何防", "施肥", "追肥", "浇水", "灌溉")
    mentioned_crop = any(
        crop.casefold() in turn.question.casefold()
        for entry in load_agricultural_knowledge()
        for crop in entry.item.crops
    )
    if not mentioned_crop and any(word in turn.question for word in follow_up_terms):
        previous = next((item for item in reversed(history) if item.reply), None)
        if previous is not None:
            subject = previous.reply.diagnosis.suspect if previous.reply.diagnosis else previous.question
            parts.append(f"上一轮讨论主题：{subject}")
    return "\n".join(parts)


def _diagnosis_from_photo(photo: bytes) -> tuple[Diagnosis | None, str]:
    try:
        result = disease_service.diagnose(photo)
    except (FileNotFoundError, RuntimeError, ValueError):
        return None, "本机叶片识别模型未就绪，已按文字和知识库资料回答。"

    top = result["top3"][0]
    top3 = "；".join(
        f"{item['label']} {item['prob']:.1%}"
        for item in result["top3"]
    )
    severity = {"轻": "轻度", "中": "中度", "重": "重度"}[result["severity"]]
    diagnosis = Diagnosis(
        suspect=top["label"],
        severity=severity,
        # 展示概率是模型分类分数，不是田间发病率或经过校准的诊断置信度。
        confidence=None,
        evidence=(
            f"本地叶片分类模型 Top-1 类别：{top['label']}。"
            f"Grad-CAM 高响应区域占比 {result['lesion_ratio']:.1%}，"
            "该占比表示模型关注范围，不等于田间病情面积。"
        ),
        agricultural_control=["请结合本地知识库问答和现场症状复核管理措施。"],
        chemical_control=["单张照片不能作为用药依据；确诊后按当地有效登记标签选择药剂并遵守安全间隔期。"],
        precautions=["该结果用于初筛；请复查整株、叶片正反面和田间分布，必要时咨询植保人员。"],
    )
    return diagnosis, (
        f"照片由本地 MobileNetV3 初筛。Top-3 条件概率（仅在展示的三类内归一化）：{top3}。"
        f"关注区域分级为“{severity}”，基于 Grad-CAM 热力图阈值，"
        "不等同于田间病情面积或植保确诊。"
    )


def _sources_for(results: list[dict]) -> list[KnowledgeSource]:
    entries: dict[str, KnowledgeEntry] = {
        entry.item.id: entry.item for entry in load_agricultural_knowledge()
    }
    seen: set[str] = set()
    sources: list[KnowledgeSource] = []
    for result in results:
        entry = entries.get(result["id"])
        if entry is None:
            continue
        for source in entry.sources:
            if source.id not in seen:
                seen.add(source.id)
                sources.append(source)
    return sources


def answer(turn: AssistantExchange, history: list[AssistantExchange]) -> AssistantReply:
    """Answer through local retrieval and the local model; never call an API endpoint."""
    query = _retrieval_query(turn, history)
    diagnosis = None
    photo_note = ""
    if turn.photo is not None:
        diagnosis, photo_note = _diagnosis_from_photo(turn.photo)
        if diagnosis is not None:
            query += f"\n本地叶片分类初筛：{diagnosis.suspect}；严重程度：{diagnosis.severity}。"

    result = rag_service.answer(query, top_k=5)
    text = result["answer"]
    if photo_note:
        text = f"{photo_note}\n\n{text}"
    return AssistantReply(
        mode="knowledge" if result["fallback"] else "local",
        text=text,
        diagnosis=diagnosis,
        sources=_sources_for(result["sources"]),
    )
