# 田间产量数据准备

产量模型目前支持从 CSV 读取实测数据。CSV 必须使用现有输入字段与目标字段，不要增加、改名或重排模型特征：

```text
crop,nitrogen,phosphorus,potassium,temperature,humidity,rainfall,pesticide_kg_ha,yield_kg_ha
```

| 字段 | 口径 |
| --- | --- |
| `crop` | 现有产量模型支持的作物编码。 |
| `nitrogen`、`phosphorus`、`potassium` | 土壤养分，mg/kg。记录实际测量值和采样时间。 |
| `temperature`、`humidity` | 当前输入结构中的空气温度 ℃ 和相对湿度 %RH。 |
| `rainfall` | 作物生育期累计降雨，mm。 |
| `pesticide_kg_ha` | 本季农药有效成分用量，kg/ha。 |
| `yield_kg_ha` | 同一地块、同一作季的实际收获量，kg/ha。 |

每行应表示一条完整、真实且相互独立的地块作季观测。不要把不同季节的降雨、养分和收获量拼成同一行，也不要将国家级平均单产直接复制成大量“地块样本”。数据来源、地块编号、作季、采样日期、传感器校准记录和称重凭证应保存在单独的审计记录中；这些内容不属于当前模型输入字段。

当前训练脚本按随机五折 `KFold` 评估。如果同一地块或同一作季有多行数据，这些行可能分散到训练折和验证折，使结果偏乐观。正式报告前应另留完整地块或完整作季作为独立测试集，不能只用随机交叉验证分数代表跨地块表现。训练逻辑保持现状时，可先在外部划分 CSV，再只用开发集运行训练脚本，并对未参与训练的独立数据单独评估。

用实测 CSV 训练：

```powershell
.\.venv\Scripts\python.exe -m backend.scripts.train_crop_yield --csv "C:\data\field_yield.csv"
```

`--demo` 生成的数据仅用于验证软件链路，不可用于证明田间增产效果。当前没有真实产量样本时，应继续在界面和答辩中标注合成数据来源。
