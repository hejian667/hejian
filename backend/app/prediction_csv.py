"""将已保存的预测快照导出为可在常用表格软件中打开的 CSV。"""

import csv
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from io import StringIO

from .schemas import PredictionResult

BEIJING_TIME = timezone(timedelta(hours=8))
KIND_LABELS = {"combined": "联合预测", "recommendation": "作物推荐", "yield": "产量预测"}
SOURCE_LABELS = {"manual": "手动录入", "hardware": "硬件采集", "simulated": "模拟采样"}
FEATURE_COLUMNS = (
    ("temperature", "空气温度 (°C)"), ("humidity", "空气湿度 (%RH)"), ("ph", "土壤 pH"),
    ("nitrogen", "土壤氮 (mg/kg)"), ("phosphorus", "土壤磷 (mg/kg)"), ("potassium", "土壤钾 (mg/kg)"),
    ("rainfall", "生育期累计降雨量 (mm)"),
)
HEADERS = (
    "记录编号", "预测时间 (北京时间)", "预测类型", "数据来源", "设备编号", "采样时间 (北京时间)",
    *(label for _, label in FEATURE_COLUMNS), "填报作物代码", "农药有效成分用量 (kg/ha)",
    "推荐作物代码及分类得分", "预测作物代码", "预测产量 (kg/ha)", "种植优化建议",
    "模型版本", "产量模型版本", "产量模型 R²", "产量模型 RMSE (kg/ha)", "地块", "地块编号",
)


def _local_time(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(BEIJING_TIME).isoformat(sep=" ")


def _csv_cell(value):
    # 对文本做表格公式防护，数值保持其类型和正负号。
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def prediction_csv(snapshots: Iterable[dict]) -> Iterator[str]:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    # BOM 帮助表格软件识别中文标题的 UTF-8 编码。
    buffer.write("\ufeff")
    writer.writerow(HEADERS)
    for snapshot in snapshots:
        record = PredictionResult.model_validate(snapshot)
        features = record.features.model_dump()
        input_crop = record.input_crop or (record.yield_crop if record.kind == "yield" else None)
        row = (
            record.id, _local_time(record.created_at), KIND_LABELS[record.kind], SOURCE_LABELS[record.source],
            record.device_id, _local_time(record.sampled_at), *(features.get(key) for key, _ in FEATURE_COLUMNS),
            input_crop, record.pesticide_kg_ha,
            "\n".join(f"{item.crop} {item.score:.1%}" for item in record.recommendations),
            record.yield_crop, record.yield_kg_ha, "\n".join(record.optimization_advice),
            record.model_version, record.yield_model_version, record.yield_r2_cv, record.yield_rmse_cv_kg_ha,
            record.plot_name, record.plot_id,
        )
        writer.writerow(_csv_cell(value) for value in row)
        if buffer.tell() >= 32768:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    if buffer.tell():
        yield buffer.getvalue()
