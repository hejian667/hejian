"""Local text and image assistant backed by the bundled knowledge base."""

from __future__ import annotations

from backend.app.agricultural_knowledge import KnowledgeEntry, KnowledgeSource, load_agricultural_knowledge
from backend.app.assistant_model import (
    AssistantExchange, FIELD_LABELS, FIELD_SOURCES, PHOTO_QUESTION, SAMPLE_DIAGNOSIS,
)
from backend.app.assistant_schemas import AnswerMode, AssistantReply, Diagnosis, LeafCandidate
from app.services import disease_service, rag_service


def _latest_field(turn: AssistantExchange, history: list[AssistantExchange]):
    if turn.field_context is not None:
        return turn.field_context
    return next((item.field_context for item in reversed(history) if item.field_context), None)


def _leaf_subject(label: str) -> str:
    name = disease_service.label_name(label)
    return f"{name}（{label}）" if name != label else label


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

    follow_up_terms = (
        "它", "这个", "这种", "该", "复发", "继续", "怎样防", "如何防", "怎么防", "怎么治",
        "用药", "处理", "预防", "施肥", "追肥", "浇水", "灌溉",
    )
    mentioned_crop = any(
        crop.casefold() in turn.question.casefold()
        for entry in load_agricultural_knowledge()
        for crop in entry.item.crops
    )
    if turn.photo is None and not mentioned_crop and any(word in turn.question for word in follow_up_terms):
        for previous in reversed(history):
            if previous.reply and previous.reply.diagnosis:
                parts.append(f"此前叶片初筛（待复核）：{_leaf_subject(previous.reply.diagnosis.suspect)}")
                break
            if previous.photo_kind == "sample":
                parts.append(f"样例原始标注：{SAMPLE_DIAGNOSIS.suspect}")
                break
            if previous.photo_kind or previous.field_context or any(
                crop in previous.question for entry in load_agricultural_knowledge() for crop in entry.crops
            ):
                parts.append(f"此前讨论主题：{previous.question}")
                break
    return "\n".join(parts)


def _diagnosis_from_photo(photo: bytes) -> Diagnosis:
    result = disease_service.diagnose(photo)
    model_type = result.get("model_type", "classification")
    top3 = [
        LeafCandidate(**item, name=disease_service.label_name(item["label"]))
        for item in result["top3"]
    ]
    suspect = top3[0].label if top3 else "未检出模型支持的病害类别"
    if model_type == "detection":
        evidence = (
            f"YOLOv8n 在照片中定位到 {len(result['detections'])} 个候选框。"
            "检测框表示模型定位结果，不代表真实病斑面积或病情轻重。"
            if top3 else
            "照片中未检出 PlantTom 已训练的番茄病害类别。未检出不代表植株健康，也不适用于其他作物。"
        )
        heatmap_base64 = None
        visualization_base64 = result.get("visualization_base64")
    else:
        evidence = (
            f"Grad-CAM 高响应区域占画面的 {result['lesion_ratio']:.1%}。"
            "热力图显示模型关注的位置，无法据此判断病斑面积或病情轻重。"
        )
        heatmap_base64 = result["heatmap_base64"] or None
        visualization_base64 = None
    return Diagnosis(
        model_type=model_type,
        visualization_kind=result.get(
            "visualization_kind",
            "detection" if model_type == "detection" else "gradcam",
        ),
        suspect=suspect,
        top3=top3,
        heatmap_base64=heatmap_base64,
        visualization_base64=visualization_base64,
        severity="无法判断",
        confidence=None,
        evidence=evidence,
        agricultural_control=["请检查整株、叶片正反面和田间分布，记录症状变化。"],
        chemical_control=["单张照片不能作为用药依据。确诊后按当地有效登记标签选择药剂并遵守安全间隔期。"],
        precautions=["分类结果仅供初筛，必要时请植保人员复核。"],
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
    answer_mode: AnswerMode = "auto",
) -> AssistantReply:
    """Use local RAG by default and keep retrieval-only requests compatible."""
    query = _retrieval_query(turn, history)
    if answer_mode == "offline":
        result = rag_service.retrieve_only(query, top_k=5)
        photo_note = "未识别本轮照片，以下资料仅根据文字问题检索。\n\n" if turn.photo else ""
        return AssistantReply(
            mode="knowledge",
            text=photo_note + result["answer"],
            sources=_sources_for(result["sources"]),
        )

    diagnosis = None
    photo_note = ""
    if turn.photo is not None:
        try:
            diagnosis = _diagnosis_from_photo(turn.photo)
        except (OSError, RuntimeError, ValueError):
            photo_note = "本机叶片识别模型未就绪，本次未识别照片。"
            if turn.photo_kind == "sample":
                photo_note += f"以下内容依据样例的原始标注「{SAMPLE_DIAGNOSIS.suspect}」。"
                query = f"样例原始标注：{SAMPLE_DIAGNOSIS.suspect}，未进行图像识别。\n{query}"
            elif turn.question == PHOTO_QUESTION:
                return AssistantReply(mode="unavailable", text=photo_note + "请补充作物名称、症状和发生部位。")
            else:
                query = f"照片未识别，仅依据文字和地块资料回答。\n{query}"
        else:
            query = f"本地叶片初筛（待复核）：{_leaf_subject(diagnosis.suspect)}。\n{query}"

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
