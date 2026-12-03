"""按本地作物知识库生成可回看的种植方案。"""

from datetime import UTC
from functools import cache
from pathlib import Path
from typing import get_args

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from .config import AlertThresholds
from .prediction_csv import BEIJING_TIME, FEATURE_COLUMNS, SOURCE_LABELS
from .schemas import (
    PlantingNote, PlantingPlan, PlantingReference, PlantingStage, PlantingTemplate,
    PredictionResult, RecommendationCrop, RecommendationFeatures,
)

KNOWLEDGE_PATH = Path(__file__).with_name("planting_knowledge.json")
NUTRIENTS = (("nitrogen", "氮"), ("phosphorus", "磷"), ("potassium", "钾"))
APPLICATION_BASIS = (
    "用量为所列栽培情景的单次纯养分参考值，依次为 N、P₂O₅、K₂O。"
    "到田执行前按当地农时、品种、测土结果和根区墒情核定肥水计划。"
)


class CropProfile(PlantingTemplate):
    air_temperature_c: tuple[FiniteFloat, FiniteFloat]
    soil_ph: tuple[FiniteFloat, FiniteFloat]
    seasonal_water_mm: tuple[FiniteFloat, FiniteFloat] | None = None
    references: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def check_ranges(self):
        for interval in (self.air_temperature_c, self.soil_ph, self.seasonal_water_mm):
            if interval is not None and interval[0] >= interval[1]:
                raise ValueError(f"{self.crop_name}的参考区间上下限有误")
        return self


class PlantingKnowledge(BaseModel):
    version: str
    references: dict[str, PlantingReference]
    crops: dict[RecommendationCrop, CropProfile]
    aliases: dict[RecommendationCrop, RecommendationCrop]

    @model_validator(mode="after")
    def check_coverage(self):
        crops, aliases = self.crops.keys(), self.aliases.keys()
        if crops & aliases or crops | aliases != set(get_args(RecommendationCrop)):
            raise ValueError("作物种植知识库未与推荐标签对齐")
        if not set(self.aliases.values()) <= crops:
            raise ValueError("作物别名缺少对应模板")
        for crop, profile in self.crops.items():
            if not set(profile.references) <= self.references.keys():
                raise ValueError(f"{crop}的种植资料引用不存在")
        return self


@cache
def load_planting_knowledge() -> PlantingKnowledge:
    # 进程启动时校验完整性，推理时直接使用本地模板。
    return PlantingKnowledge.model_validate_json(KNOWLEDGE_PATH.read_bytes())


def _temperature_note(profile: CropProfile, temperature: float) -> str:
    lower, upper = profile.air_temperature_c
    text = f"本次空气温度 {temperature:g} ℃，模板建植筛查区间为 {lower:g}～{upper:g} ℃。"
    if temperature < lower:
        return text + "当前气温偏低，等土温和当地短期预报满足窗口条件后安排播种或定植。"
    if temperature > upper:
        return text + "当前气温偏高，避开热浪和正午作业，复核育苗遮阴及定植水源。"
    return text + "排期前仍需核对土温、晚霜或高温预报，以及模板所列农时。"


def _soil_note(profile: CropProfile, features: RecommendationFeatures, thresholds: AlertThresholds) -> str:
    lower, upper = profile.soil_ph
    notes = [f"土壤 pH {features.ph:g}，模板筛查区间为 {lower:g}～{upper:g}。"]
    if not lower <= features.ph <= upper:
        notes.append("先分点复测 pH，再评估土壤改良及养分有效性。")
    for metric, label in NUTRIENTS:
        low, high = getattr(thresholds, metric)
        value = getattr(features, metric)
        if value < low:
            notes.append(f"{label}读数 {value:g} mg/kg 低于监测下限，优先测土复核该养分后再确定补肥。")
        elif value > high:
            notes.append(f"{label}读数 {value:g} mg/kg 高于监测上限，含该养分的追肥先按测土结果复核。")
    return "".join(notes)


def _water_note(profile: CropProfile, features: RecommendationFeatures, dry_weather: bool) -> str:
    rainfall = features.rainfall
    text = f"生育期累计降雨量 {rainfall:g} mm，本次空气相对湿度 {features.humidity:g}%RH。"
    if profile.seasonal_water_mm is not None:
        low, high = profile.seasonal_water_mm
        text += f"模板生长周期需水参考量为 {low:g}～{high:g} mm。"
        if rainfall < low:
            text += "累计雨量低于参考下限，若已涵盖同一完整生育期，提前核对有效降雨与补灌水源。"
        elif rainfall > high:
            text += "累计雨量高于参考上限，优先核对近期降雨分布、排水条件和根区墒情。"
    elif rainfall == 0:
        text += "请核对累计雨量的起止时间。若本期确无降雨，优先核对关键阶段的补灌水源。"
    if dry_weather:
        text += "当前天气触发干燥巡查规则，需补灌的阶段缩短巡查间隔。"
    return text + "每次是否灌水以近期有效降雨、根区实测墒情或水层为准。"


def _adapt_stages(stages: list[PlantingStage], dry_weather: bool) -> list[PlantingStage]:
    if not dry_weather:
        return stages
    adjusted = []
    for stage in stages:
        irrigation = stage.irrigation
        if irrigation.supplemental:
            early, late = irrigation.check_days
            # 只加密巡查，保留模板的水层、停灌与按墒补灌条件。
            irrigation = irrigation.model_copy(update={"check_days": (max(1, early - 1), max(1, late - 1))})
        adjusted.append(stage.model_copy(update={"irrigation": irrigation}))
    return adjusted


def generate_planting_plan(
    crop: RecommendationCrop, features: RecommendationFeatures, thresholds: AlertThresholds,
) -> PlantingPlan:
    knowledge = load_planting_knowledge()
    profile = knowledge.crops[knowledge.aliases.get(crop, crop)]
    dry_weather = features.humidity <= 45 or (
        features.humidity <= 60 and features.temperature > profile.air_temperature_c[1]
    )
    field_notes = [
        PlantingNote(topic="播期与温度", text=_temperature_note(profile, features.temperature)),
        PlantingNote(topic="测土与施肥", text=_soil_note(profile, features, thresholds)),
        PlantingNote(topic="降雨与灌溉", text=_water_note(profile, features, dry_weather)),
    ]
    if features.humidity >= 85:
        field_notes.append(PlantingNote(
            topic="高湿巡田",
            text="若持续高湿或叶面久湿，加密巡查各阶段所列病虫害，及时排除积水并保持冠层通风。",
        ))
    return PlantingPlan(
        crop=crop, crop_name=profile.crop_name, scope=profile.scope, window=profile.window,
        fertilizer_unit=profile.fertilizer_unit, stages=_adapt_stages(profile.stages, dry_weather),
        harvest=profile.harvest, knowledge_version=knowledge.version, field_notes=field_notes,
        application_basis=APPLICATION_BASIS, references=[knowledge.references[key] for key in profile.references],
    )


def planting_plan_text(record: PredictionResult, plan: PlantingPlan) -> str:
    """导出保存时的方案及输入，便于复核对应的田间条件。"""
    features = record.features.model_dump()
    created_at = record.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    lines = [
        f"禾见｜{plan.crop_name}全周期种植方案", "",
        f"预测编号  {record.id}",
        f"生成时间  {created_at.astimezone(BEIJING_TIME):%Y-%m-%d %H:%M:%S}（北京时间）",
        f"数据来源  {SOURCE_LABELS[record.source]}",
        f"适用场景  {plan.scope}",
        f"知识库版本  {plan.knowledge_version}",
    ]
    if record.device_id and record.sampled_at:
        sampled_at = record.sampled_at.astimezone(BEIJING_TIME)
        lines.append(f"采样  {record.device_id} · {sampled_at:%Y-%m-%d %H:%M:%S}（北京时间）")
    lines.extend(["", "预测使用的参数"])
    lines.extend(f"{label}  {features[key]:g}" for key, label in FEATURE_COLUMNS if features.get(key) is not None)
    lines.extend([
        "", f"{plan.window.operation}窗口", plan.window.period, plan.window.conditions,
        "", "地块条件与管理调整", *(f"{note.topic}  {note.text}" for note in plan.field_notes),
        "", plan.application_basis,
    ])
    for index, stage in enumerate(plan.stages, start=1):
        fertilizer = stage.fertilizer
        n, p, k = fertilizer.per_application
        first, last = stage.irrigation.check_days
        interval = str(first) if first == last else f"{first}～{last}"
        lines.extend([
            "", f"{index}. {stage.name} · {stage.timing}",
            f"施肥  本阶段 {fertilizer.applications} 次 · 单次 N {n:g} / P₂O₅ {p:g} / K₂O {k:g} {plan.fertilizer_unit}",
            f"      {fertilizer.instructions}",
            f"灌溉  每 {interval} 天巡查。{stage.irrigation.instructions}",
            f"病虫害重点  {'、'.join(stage.risks)}",
            f"预防  {stage.prevention}",
        ])
    lines.extend(["", "采收建议", plan.harvest, "", "参考资料"])
    lines.extend(f"{reference.title}  {reference.url}" for reference in plan.references)
    # UTF-8 BOM 兼顾 Windows 文本工具的中文编码识别。
    return "\ufeff" + "\r\n".join(lines) + "\r\n"
