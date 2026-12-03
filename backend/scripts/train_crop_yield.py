"""训练、评估并导出 XGBoost 作物产量回归模型。"""

import argparse
from pathlib import Path

from backend.app.config import DEFAULT_YIELD_MODEL_PATH
from backend.app.yield_model import (
    FEATURE_ORDER,
    TARGET_COLUMN,
    YieldModel,
    save_model,
    train_demo_model,
    train_from_csv,
)


def format_report(model: YieldModel) -> str:
    info = model.info
    validation = info["cross_validation"]
    return "\n".join([
        f"数据来源  {'合成演示样本' if info['data_origin'] == 'synthetic' else '输入 CSV'}",
        f"数据集标识  {info['dataset']}",
        f"数据集 SHA-256  {info['dataset_sha256']}",
        f"特征顺序  {', '.join(FEATURE_ORDER)}",
        f"目标字段  {TARGET_COLUMN}（kg/ha）",
        f"样本数  {info['training_rows']}",
        f"交叉验证  {validation['folds']} 折（KFold，随机种子 {info['random_state']}）",
        f"R²  {validation['r2_mean']:.4f} ± {validation['r2_std']:.4f}",
        f"RMSE  {validation['rmse_kg_ha_mean']:.1f} ± {validation['rmse_kg_ha_std']:.1f} kg/ha",
        f"各折 R²  {validation['r2_folds']}",
        f"各折 RMSE  {validation['rmse_kg_ha_folds']} kg/ha",
        f"数值标准化  {info['numeric_standardization']}",
        f"作物编码  {info['crop_encoding']}",
        f"软件版本  scikit-learn {info['sklearn_version']}，XGBoost {info['xgboost_version']}",
        f"模型版本  {info['version']}",
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv", type=Path, help="包含田间实测值和产量标签的 CSV")
    source.add_argument(
        "--demo",
        action="store_true",
        help="使用明确标记的合成演示样本训练，不代表田间实测效果",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_YIELD_MODEL_PATH,
        type=Path,
        help="joblib 模型文件输出路径",
    )
    args = parser.parse_args()
    report_path = args.output.with_name(f"{args.output.stem}_report.txt")
    if args.csv and args.csv.resolve() in {args.output.resolve(), report_path.resolve()}:
        parser.error("模型和报告的输出路径必须与训练 CSV 分开")

    try:
        model = train_from_csv(args.csv) if args.csv else train_demo_model()
        report = format_report(model)
        save_model(model, args.output)
        report_path.write_text(report + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(1, f"训练失败：{error}\n")

    print(report)
    print(f"模型已保存至 {args.output.resolve()}")


if __name__ == "__main__":
    main()
