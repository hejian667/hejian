"""Local text and image assistant backed by the bundled knowledge base."""

from __future__ import annotations

from backend.app.agricultural_knowledge import KnowledgeEntry, KnowledgeSource, load_agricultural_knowledge
from backend.app.assistant_model import AssistantExchange, FIELD_LABELS, FIELD_SOURCES
from backend.app.assistant_schemas import AssistantReply, Diagnosis
from app.services import disease_service, local_llm_service, rag_service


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


def _qwen_context(turn: AssistantExchange, history: list[AssistantExchange]) -> str:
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
    return "\n".join(parts)


def _qwen_prompt(query: str, history: list[AssistantExchange]) -> str:
    recent = [
        item for item in history[-4:]
        if item.reply is not None
    ]
    conversation = "\n".join(
        f"用户：{item.question}\n助手：{item.reply.text[:600]}"
        for item in recent
    )
    return (
        "<|im_start|>system\n"
        "你是禾见智慧农业平台的本地农业助手，使用简体中文，直接回答用户的种植、土壤、水肥、"
        "天气应对和病虫害管理问题。本轮只根据你的已有知识、用户问题和对话上下文回答，"
        "不要声称检索或引用了本地知识库资料。信息不足或不确定时明确说明，并询问关键条件；"
        "不要编造实时天气、农药登记、药剂剂量或安全间隔期。涉及病虫害时优先给巡查、复核和农业防治建议。"
        "只输出简明、可执行的回答正文，不要输出 JSON。"
        "<|im_end|>\n"
        "<|im_start|>user\n"
        f"近期对话：\n{conversation or '无'}\n\n"
        f"本轮问题与地块上下文：\n{query}\n"
        "<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def _diagnosis_from_photo(photo: bytes) -> tuple[Diagnosis | None, str]:
    try:
        result = disease_service.diagnose(photo)
    except (FileNotFoundError, RuntimeError, ValueError):
        return None, "本机叶片识别模型未就绪，以下回答仅依据文字与地块上下文。"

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


def answer(
    turn: AssistantExchange,
    history: list[AssistantExchange],
    answer_mode: str = "auto",
) -> AssistantReply:
    """Use either local Qwen generation or retrieval-only local references."""
    if answer_mode == "offline":
        query = _retrieval_query(turn, history)
        result = rag_service.retrieve_only(query, top_k=5)
        photo_note = "本地知识检索不会分析照片，以下资料仅根据文字问题检索。\n\n" if turn.photo else ""
        return AssistantReply(
            mode="knowledge",
            text=photo_note + result["answer"],
            sources=_sources_for(result["sources"]),
        )

    query = _qwen_context(turn, history)
    diagnosis = None
    photo_note = ""
    if turn.photo is not None:
        diagnosis, photo_note = _diagnosis_from_photo(turn.photo)
        if diagnosis is not None:
            query += (
                f"\n本地叶片分类初筛：{diagnosis.suspect}；严重程度：{diagnosis.severity}。"
                f"\n初筛说明：{diagnosis.evidence}"
            )

    try:
        text = local_llm_service.generate(_qwen_prompt(query, history), max_new_tokens=256).strip()
    except Exception as error:
        raise rag_service.LocalModelUnavailable("本地 Qwen 模型无法生成回答") from error
    if not text:
        raise rag_service.LocalModelUnavailable("本地 Qwen 返回了空回答")
    if photo_note:
        text = f"{photo_note}\n\n{text}"
    return AssistantReply(
        mode="local",
        text=text,
        diagnosis=diagnosis,
    )
