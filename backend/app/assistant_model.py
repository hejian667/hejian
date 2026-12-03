"""云端多模态调用、图片预处理与无密钥的答辩演示。"""

import base64
import binascii
import json
import logging
import re
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from time import sleep

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from .agricultural_knowledge import KnowledgeEntry, KnowledgeSource, find_knowledge
from .assistant_prompts import AGRICULTURE_SYSTEM, IMAGE_DIAGNOSIS
from .assistant_protocols import ModelMessage, endpoint_url, request_body, request_headers, response_text
from .assistant_schemas import (
    MAX_PHOTO_BYTES, AssistantReply, Diagnosis, FieldSnapshot, ModelAnswer, PhotoKind, ReplyMode,
)
from .assistant_transport import PublicEndpointError
from .config import AssistantModelSettings

log = logging.getLogger(__name__)
SAMPLE_PHOTO = Path(__file__).parent / "assets" / "assistant-tomato-early-blight.jpg"
SAMPLE_QUESTION = "请识别这张番茄叶片照片，并给出防治建议。"
PHOTO_QUESTION = "请查看这张作物照片，识别可见病虫害症状并给出防治建议。"
MAX_PHOTO_PIXELS = 12_000_000
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
TRANSIENT_STATUS = {429, 500, 502, 503, 504}
MAX_MODEL_RESPONSE = 2 * 1024 * 1024
JSON_FENCE = re.compile(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n?```", re.IGNORECASE | re.DOTALL)
FIELD_LABELS = {
    "temperature": "空气温度（℃）", "humidity": "空气相对湿度（%RH）",
    "ph": "土壤 pH", "nitrogen": "土壤氮（mg/kg）", "phosphorus": "土壤磷（mg/kg）",
    "potassium": "土壤钾（mg/kg）", "rainfall": "生育期累计降雨量（mm）",
}
FIELD_SOURCES = {"manual": "手动录入", "hardware": "硬件采集", "simulated": "模拟采样"}


def clean_upload(encoded: str) -> bytes:
    """只接受静态图片。限制解码资源，重新编码以清除 EXIF 和 GPS 等元数据。"""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("照片编码有误，请重新选择文件") from error
    if len(raw) > MAX_PHOTO_BYTES:
        raise ValueError("照片大小最多 5 MB")
    try:
        with Image.open(BytesIO(raw), formats=IMAGE_FORMATS) as image:
            if image.width * image.height > MAX_PHOTO_PIXELS:
                raise ValueError("照片像素超过 1,200 万，请先缩小尺寸")
            if getattr(image, "is_animated", False):
                raise ValueError("请上传静态照片")
            photo = ImageOps.exif_transpose(image).convert("RGBA")
            photo.thumbnail((1280, 1280))
            background = Image.new("RGB", photo.size, "white")
            background.paste(photo, mask=photo.getchannel("A"))
            output = BytesIO()
            background.save(output, format="JPEG", quality=86, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as error:
        raise ValueError("请选择可读取的 JPG、PNG 或 WebP 照片") from error


@dataclass
class AssistantExchange:
    question: str
    field_context: FieldSnapshot | None = None
    photo: bytes | None = None
    photo_kind: PhotoKind | None = None
    reply: AssistantReply | None = None


def _user_message(turn: AssistantExchange, *, diagnose: bool = False) -> ModelMessage:
    text = turn.question
    if turn.field_context is not None:
        context = turn.field_context
        source = FIELD_SOURCES[context.source]
        context_values = {
            FIELD_LABELS[key]: value for key, value in context.values.model_dump(exclude_none=True).items()
        }
        field = {
            "数据来源": source, "地块作物": context.crop, "所在区域": context.region,
            "预测推荐候选": context.suggested_crop,
            "采样时间": context.sampled_at.isoformat() if context.sampled_at else None,
            "降雨量为手动补充": context.rainfall_manual, "地块参数": context_values,
        }
        text += "\n农业地块资料\n" + json.dumps(field, ensure_ascii=False)
    if diagnose:
        text += "\n" + IMAGE_DIAGNOSIS
    encoded = base64.b64encode(turn.photo).decode("ascii") if turn.photo is not None else None
    return ModelMessage("user", text, encoded)


def _model_messages(
    turn: AssistantExchange, history: list[AssistantExchange], knowledge: list[KnowledgeEntry] | None = None,
) -> list[ModelMessage]:
    messages = []
    for previous in history:
        messages.append(_user_message(previous))
        if previous.reply and previous.reply.mode in ("cloud", "knowledge"):
            messages.append(ModelMessage("assistant", previous.reply.model_dump_json(
                include={"text", "diagnosis"},
            )))
    current = _user_message(turn, diagnose=turn.photo is not None)
    if knowledge:
        references = [
            {"标题": entry.title, "适用范围": entry.scope, "技术要点": entry.summary}
            for entry in knowledge
        ]
        current = ModelMessage(
            current.role,
            current.text + "\n本轮检索到的官方农技资料\n" + json.dumps(references, ensure_ascii=False),
            current.image_base64,
        )
    messages.append(current)
    return messages


def _knowledge_for_turn(turn: AssistantExchange, history: list[AssistantExchange]) -> list[KnowledgeEntry]:
    reference_subject = any(word in turn.question for word in (
        "它", "这个", "这种", "该", "复发", "继续", "怎么防", "如何防", "怎样防", "怎么治", "如何治", "怎样治",
    ))
    follow_up = reference_subject or any(word in turn.question for word in ("追肥", "施肥", "浇水", "灌溉"))
    context = turn.field_context
    if context is None and follow_up:
        context = next((previous.field_context for previous in reversed(history) if previous.field_context), None)
    subject = ""
    previous = None
    if follow_up:
        previous = next((item for item in reversed(history) if item.reply), None)
        if reference_subject and previous and previous.reply:
            diagnosis = previous.reply.diagnosis
            subject = diagnosis.suspect if diagnosis else previous.question
    crop = context.crop if context and context.crop else previous.question if previous else ""
    return find_knowledge(turn.question, crop=crop, subject=subject)


def _knowledge_sources(entries: list[KnowledgeEntry]) -> list[KnowledgeSource]:
    sources: dict[str, KnowledgeSource] = {}
    for entry in entries:
        for source in entry.sources:
            sources.setdefault(source.id, source)
    return list(sources.values())


def local_knowledge_reply(turn: AssistantExchange, history: list[AssistantExchange]) -> AssistantReply | None:
    if turn.photo is not None:
        return None
    entries = _knowledge_for_turn(turn, history)
    if not entries:
        return None
    text = "\n\n".join(f"{entry.title}\n{entry.summary}\n适用范围：{entry.scope}" for entry in entries)
    return AssistantReply(mode="knowledge", text=text, sources=_knowledge_sources(entries))


def offline_knowledge_reply(turn: AssistantExchange, history: list[AssistantExchange]) -> AssistantReply:
    """仅检索本地资料，不调用模型服务。"""
    photo_note = "离线知识库未识别本轮照片，以下内容仅根据文字问题检索。\n\n" if turn.photo else ""
    reply = local_knowledge_reply(replace(turn, photo=None), history)
    if reply:
        return reply.model_copy(update={"text": photo_note + reply.text})
    if turn.photo:
        return AssistantReply(
            mode="knowledge",
            text="离线知识库暂不识别照片。请描述作物名称、症状和种植情况，再试着提问。",
        )
    return AssistantReply(
        mode="knowledge",
        text="离线知识库暂未找到相关资料。请补充作物名称、问题或生育期，也可以打开农业知识库浏览现有条目。",
    )


class CloudUnavailable(Exception):
    pass


class AgricultureAssistant:
    def __init__(self, settings: AssistantModelSettings, *, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self.mode = settings.assistant_mode
        self.model = settings.assistant_model or None
        self.endpoint = endpoint_url(settings)
        self.missing_configuration = []
        if not self.endpoint:
            self.missing_configuration.append("服务地址")
        if not self.model:
            self.missing_configuration.append("模型名称")
        if settings.assistant_auth != "none" and not settings.assistant_api_key.get_secret_value():
            self.missing_configuration.append("API 密钥")
        if settings.assistant_auth == "header" and not settings.assistant_key_header:
            self.missing_configuration.append("密钥请求头名称")
        self.headers = request_headers(settings) if self.status == "cloud" else None
        self.client = httpx.Client(
            timeout=httpx.Timeout(settings.assistant_timeout_seconds, connect=5.0),
            transport=transport, follow_redirects=False,
        )

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.client.close()

    @property
    def status(self) -> ReplyMode:
        if self.mode == "cloud" and self.missing_configuration:
            return "unavailable"
        return self.mode

    def answer(self, turn: AssistantExchange, history: list[AssistantExchange]) -> AssistantReply:
        if self.mode == "demo":
            return local_knowledge_reply(turn, history) or _demo_reply(turn, history)
        if self.missing_configuration:
            local_reply = local_knowledge_reply(turn, history)
            if local_reply:
                return local_reply
            missing = "、".join(self.missing_configuration)
            return AssistantReply(
                mode="unavailable", model=self.model,
                text=f"请在后端配置云端助手的{missing}。本轮已保存。",
            )
        try:
            knowledge = _knowledge_for_turn(turn, history)
            reply = self._call_cloud(turn, history, knowledge)
        except CloudUnavailable as error:
            local_reply = local_knowledge_reply(turn, history)
            if local_reply:
                return local_reply
            return AssistantReply(
                mode="unavailable", model=self.model,
                text=f"{error}。本轮已保存，可在「API 接入」中检查配置。",
            )
        return AssistantReply(
            mode="cloud", model=self.model, sources=_knowledge_sources(knowledge), **reply.model_dump(),
        )

    def test_connection(self):
        # 测试只发送独立的简短问题，避免上传会话历史、地块和照片。
        self._call_cloud(AssistantExchange("请用一句话说明何时检查土壤墒情。"), [])

    def _call_cloud(
        self, turn: AssistantExchange, history: list[AssistantExchange], knowledge: list[KnowledgeEntry] | None = None,
    ) -> ModelAnswer:
        payload = request_body(self.settings, AGRICULTURE_SYSTEM, _model_messages(turn, history, knowledge))
        for attempt in range(2):
            try:
                with self.client.stream("POST", self.endpoint, json=payload, headers=self.headers) as response:
                    if response.is_success:
                        raw = bytearray()
                        for chunk in response.iter_bytes(chunk_size=65536):
                            if len(raw) + len(chunk) > MAX_MODEL_RESPONSE:
                                raise CloudUnavailable("模型回复超过大小限制")
                            raw.extend(chunk)
                        return self._parse_response(raw, image_turn=turn.photo is not None)
                    status = response.status_code
                    retry_after = response.headers.get("Retry-After", "")
            except PublicEndpointError as error:
                raise CloudUnavailable(str(error)) from error
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
                if attempt == 0:
                    sleep(0.6)
                    continue
                log.warning("农业助手连接云端失败 (%s)", type(error).__name__)
                raise CloudUnavailable("无法连接云端模型，请检查地址与网络") from error
            except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
                # 读超时后云端可能已经完成推理，避免原样重发造成重复计量。
                log.warning("农业助手云端传输失败 (%s)", type(error).__name__)
                raise CloudUnavailable("云端请求中断，请检查网络或稍后重试") from error

            if attempt == 0 and status in TRANSIENT_STATUS:
                if not retry_after or (retry_after.isdecimal() and len(retry_after) == 1 and int(retry_after) <= 3):
                    sleep(max(0.6, float(retry_after or 0)))
                    continue
            log.warning("农业助手云端返回 HTTP %d", status)
            if status in (401, 403):
                raise CloudUnavailable(f"云端服务拒绝认证或访问（HTTP {status}），请检查密钥与模型权限")
            if status in (402, 429):
                raise CloudUnavailable(f"云端调用受限（HTTP {status}），请检查额度或限流")
            if status in (400, 404, 405, 422):
                raise CloudUnavailable(f"云端服务拒绝请求（HTTP {status}），请检查地址、协议和模型")
            raise CloudUnavailable(f"云端服务暂不可用（HTTP {status}）")
        raise CloudUnavailable("云端模型暂未返回结果")

    def _parse_response(self, raw: bytearray, *, image_turn: bool) -> ModelAnswer:
        try:
            content = response_text(self.settings.assistant_protocol, json.loads(raw))
            if not isinstance(content, str):
                raise ValueError("模型回复缺少文本")
            text = content.strip().lstrip("\ufeff").strip()
            fenced = JSON_FENCE.fullmatch(text)
            if fenced:
                text = fenced[1].strip()
            if image_turn or fenced or text.startswith(("{", "[", "```")):
                answer = ModelAnswer.model_validate_json(text)
            else:
                # 一些兼容服务没有 JSON 模式，文字问答也可使用普通文本回复。
                answer = ModelAnswer(text=text)
            if image_turn != (answer.diagnosis is not None):
                raise ValueError("回复与本轮输入类型不一致")
            return answer
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as error:
            log.warning("农业助手云端回复格式无效 (%s)", type(error).__name__)
            raise CloudUnavailable("云端回复格式有误，请检查协议和模型的输出设置") from error


SAMPLE_DIAGNOSIS = Diagnosis(
    suspect="番茄早疫病",
    severity="轻度",
    confidence=0.86,
    evidence="样图叶片上可见褐色坏死斑和周围黄晕。严重程度仅按画面可见叶片演示，建议同时查看下部叶片和叶背。",
    agricultural_control=[
        "晴天检查下部叶片，先记录病斑分布，再清理少量发病叶和落叶，操作后清洁工具。",
        "采用根际滴灌，留出通风空间，避免叶片长时间潮湿。采收后清除残体，并考虑与非茄科作物轮作。",
    ],
    chemical_control=[
        "确诊并需要用药时，可核对中国农药标签示例 PD20080506。60% 唑醚·代森联水分散粒剂用于番茄早疫病，标签制剂量 40–60 克/亩，发病初期喷雾。",
        "该标签要求间隔 7 天、每季至多 2 次、采收安全间隔期 7 天。实际使用前确认登记状态、实物标签和区域规定。",
    ],
    precautions=["保持巡查和对照记录。施药时按防护要求操作，避开高温、大风及降雨时段。"],
)


def _demo_reply(turn: AssistantExchange, history: list[AssistantExchange]) -> AssistantReply:
    if turn.photo_kind == "sample":
        return AssistantReply(mode="demo", text="示例照片来自番茄早疫病资料。下方用固定样例展示初步识别和防治流程。", diagnosis=SAMPLE_DIAGNOSIS)
    if turn.photo_kind == "uploaded":
        return AssistantReply(
            mode="demo",
            text="照片已保存。真实照片识别需要启用云端模式。答辩演示可用内置番茄叶片样例体验识别和追问。",
        )

    topic = turn.question
    context = turn.field_context or next(
        (previous.field_context for previous in reversed(history) if previous.field_context), None,
    )
    last_photo = next((previous.photo_kind for previous in reversed(history) if previous.photo_kind), None)
    if last_photo == "sample" and any(word in topic for word in (
        "复发", "预防", "用药", "施药", "药剂", "采收", "养护", "防治", "药",
    )):
        return AssistantReply(
            mode="demo",
            text="接着番茄早疫病样例，复查下层叶片并记录新病斑，尽量在晴天清理病残叶，采用滴灌并降低叶丛湿度。"
                 "需要用药时，可回看识别卡中的登记标签示例。该产品的采收安全间隔期为 7 天，换用其他药剂时须重新核对相应标签。",
        )
    if any(word in topic for word in ("高温", "降温", "热害", "霜冻", "低温", "积水", "暴雨", "灾害", "天气", "气象")):
        advice = "先查看本地短期预报并巡查田间。高温前检查根区墒情，安排早晚补水和适度遮阴。暴雨前疏通排水沟，雨后复查积水与倒伏。低温前检查覆盖物和设施密封。"
    elif any(word in topic for word in ("水", "肥", "土壤", "地块", "种植", "田间", "作物", "湿度", "氮", "磷", "钾")):
        prefix = f"结合{FIELD_SOURCES[context.source]}的地块资料，" if context else ""
        advice = prefix + "先检查根层墒情，再按作物生育期分次供水。安排追肥前复核测土结果，保留少量对照区，结合长势调整。"
        if context:
            values = context.values
            if context.crop:
                advice += f" 请按{context.crop}当前生育期安排巡田和管理。"
            if values.ph is not None:
                advice += f" 本次 pH 为 {values.ph:g}，建议在根区多点复测后再决定是否改良。"
            if values.humidity is not None and values.humidity >= 85:
                advice += " 空气湿度偏高时，注意通风和叶面湿润时间。"
    elif any(word in topic for word in ("病", "虫", "黄叶", "叶片", "果实", "斑点", "药")):
        advice = "先记录作物类型、受害部位、病斑形态和全田分布，再补拍叶片正反面及整株照片。可以用内置番茄样例体验结构化识别。"
    else:
        advice = "演示助手可回答种植、水肥、气象灾害和病虫害巡查问题。可补充作物和生长期，或试用番茄叶片样例。"
    return AssistantReply(mode="demo", text=advice)
