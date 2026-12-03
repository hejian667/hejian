"""回归检查知识库覆盖率与田间条件调整。"""

from backend.app.config import AlertThresholds
from backend.app.model import CROPS
from backend.app.planting_plan import generate_planting_plan, load_planting_knowledge
from backend.app.recommendation import CROP_LABELS
from backend.app.schemas import RecommendationFeatures


DETAILS = RecommendationFeatures(
    temperature=24, humidity=70, ph=6.5, nitrogen=90, phosphorus=40, potassium=145, rainfall=550,
)


def test_all_prediction_labels_generate_crop_specific_complete_plans():
    knowledge = load_planting_knowledge()
    assert len(knowledge.crops) == 26
    thresholds = AlertThresholds()
    for crop in CROP_LABELS.union(CROPS):
        plan = generate_planting_plan(crop, DETAILS, thresholds)
        profile = knowledge.crops[knowledge.aliases.get(crop, crop)]
        assert plan.crop == crop and plan.crop_name == profile.crop_name
        assert plan.window.period and plan.harvest and plan.references
        assert len(plan.stages) >= 4
        assert len({stage.name for stage in plan.stages}) == len(plan.stages)
        for stage in plan.stages:
            assert stage.timing and stage.prevention and stage.risks
            assert stage.irrigation.instructions and stage.fertilizer.instructions
        assert any(stage.fertilizer.applications for stage in plan.stages)


def test_adjustment_preserves_reference_doses_and_stop_irrigation_stages():
    thresholds = AlertThresholds()
    baseline = generate_planting_plan("maize", DETAILS, thresholds)
    dry = generate_planting_plan("maize", DETAILS.model_copy(update={
        "temperature": 37, "humidity": 40, "ph": 8.2, "nitrogen": 32, "rainfall": 0,
    }), thresholds)
    wet = generate_planting_plan("maize", DETAILS.model_copy(update={
        "humidity": 89, "phosphorus": 100, "potassium": 35, "rainfall": 900,
    }), thresholds)
    assert "气温偏高" in dry.field_notes[0].text
    assert "复测 pH" in dry.field_notes[1].text and "氮读数 32" in dry.field_notes[1].text
    assert "0 mm" in dry.field_notes[2].text and "补灌水源" in dry.field_notes[2].text
    assert "磷读数 100" in wet.field_notes[1].text and "钾读数 35" in wet.field_notes[1].text
    assert "高于参考上限" in wet.field_notes[2].text and wet.field_notes[-1].topic == "高湿巡田"
    assert dry.stages[1].irrigation.check_days == (3, 5)
    assert wet.stages[1].irrigation.check_days == baseline.stages[1].irrigation.check_days == (4, 6)
    assert dry.stages[1].fertilizer == baseline.stages[1].fertilizer

    dry_melon = generate_planting_plan("watermelon", DETAILS.model_copy(update={"humidity": 40}), thresholds)
    assert dry_melon.stages[-1].irrigation.check_days == (4, 6)
