# 系统架构

## 数据路径

```mermaid
flowchart LR
  A[DHT22 温湿度与模拟 pH] --> B[ESP32]
  C[RS485 Modbus NPK 探头] --> B
  B -->|六项字段 / MQTT QoS 1 / TLS| D[EMQX 6]
  D -->|账号认证 / 最小权限 ACL| E[FastAPI MQTT 消费者]
  E -->|校验采样并按绑定归档| F[InfluxDB 2.x]
  F --> G[监测、时序、告警和预测 API]
  F --> R[实时采样与阈值判断]
  H[固定时间片的纯软件采样] --> G
  H -->|硬件超时后兜底| R
  I[人工录入环境数据与农药用量] --> G
  G --> J[随机森林 / XGBoost]
  J --> K[验证指标和结果快照]
  J --> P[首选作物与本地种植知识库]
  P --> K
  K --> L[(MySQL 8.4 或开发 SQLite)]
  L -->|查询采样时的设备与地块绑定| E
  L --> M[访问者隔离后的账户与历史记录]
  R -->|WebSocket 采样与告警| N[Vue 3 / ECharts 6]
  G --> N
```

## 服务职责

| 模块 | 责任 |
| --- | --- |
| Vue 3 | 首页监测大屏、三种预测数据来源、管理员账号管理、来源筛选和预测详情。 |
| ECharts 6 | 使用后端返回的采样时刻绘制温湿度趋势。 |
| FastAPI | MQTT 数据清洗与入库、阈值判断、WebSocket 推送、模拟采样、模型加载和账户 API。 |
| 随机森林 | 加载用 Kaggle 数据训练的七特征模型，在 22 种作物中输出概率排名。 |
| 种植知识库 | 按 26 种作物管理播栽窗口、阶段任务、收获标准和参考资料。规则读取同一次预测输入生成个性化提醒。 |
| XGBoost | 对作物类别独热编码，对七项数值特征标准化，五折交叉验证后回归公顷产量。 |
| EMQX | 设备用户名密码认证、QoS 1 发布和订阅、TLS 入口以及每个设备单独的发布 ACL。 |
| InfluxDB 2.x | 按地块、设备和采样时刻保存传感器读数、硬件来源及触发的告警。 |
| SQLAlchemy / MySQL 8.4 | 保存用户、浏览器会话、地块、设备绑定时段及带来源的预测快照。 |

开发模式在忽略的 `backend/.data/hejian.db` 使用 SQLite，不需改配置即可启动。设置非空 `AGRI_DATABASE_URL` 会切换到 MySQL。MySQL 和 SQLite 共享 SQLAlchemy 模型定义。

## MQTT 数据契约

```json
{
  "device_id": "esp32-01",
  "sampled_at": "2026-11-19T09:16:00Z",
  "values": {
    "temperature": 25.4,
    "humidity": 72.1,
    "ph": 6.42,
    "nitrogen": 86,
    "phosphorus": 44,
    "potassium": 158,
    "rainfall": 110
  }
}
```

设备只能发布 `hejian/devices/{device_id}/telemetry`。消费端校验 MQTT QoS 1、消息体大小、设备白名单、主题与设备 ID、一周时间窗，以及必需的温度、湿度、pH 和已提供指标的量程。尚未标定的 N/P/K 可省略，涉及完整特征的预测仍要求有效 NPK。设备可选择上报非负 `rainfall`（mm）。后端查询设备在采样时的绑定关系，将匹配的 `plot_id` 和 `device_id` 作为标签。补报的样本按其原采样时段归入对应地块。

硬件模式查询先将 InfluxDB 的传感器字段记录 pivot 为一条采样，再按 UTC 时刻排序和抽取最新数据。实时流在连接或切回硬件时加载历史，此后由已写入的 MQTT 采样直接更新快照。同一设备的旧消息进入历史，最新状态按采样时间推进。

自动模式按设备判断是否需要兜底。MQTT 未订阅成功或采样超时后，自动模式返回示范田数据和切换原因。硬件采样在 `field_sample` 中同时保存 `source=hardware` 和告警快照。历史告警采用写入时的阈值。模拟采样按五秒时间片生成，并用当前阈值计算模拟告警。

## 持久化记录

```mermaid
erDiagram
  USERS ||--o{ BROWSER_SESSIONS : owns
  PLOTS ||--o{ PREDICTIONS : contains
  PLOTS ||--o{ PLOT_BINDINGS : binds
  USERS {
    string id PK
    string email UK
    string nickname
    string password_hash
    datetime created_at
  }
  BROWSER_SESSIONS {
    string token_hash PK
    string user_id FK
    datetime expires_at
  }
  PREDICTIONS {
    string id PK
    string owner_key IX
    string plot_id FK
    string source
    datetime created_at
    json snapshot
  }
  PLOTS {
    string id PK
    string owner_key IX
    string name
    string kind
    string mode
    string device_id UK
    datetime archived_at
  }
  PLOT_BINDINGS {
    string device_id PK
    datetime started_at PK
    string plot_id FK
    datetime ended_at
  }
```

地块和预测表的 `owner_key` 保存用户 ID 或访客会话凭证的 SHA-256 摘要。首次启动从环境配置创建或提升唯一管理员。管理员创建的用户登录时，会将当前访客的地块和记录迁移到账户并替换访客会话。账号停用和密码重置会撤销其现有浏览器会话。账号状态变更、创建和重置操作写入审计表，历史业务记录继续保留。启动时会为旧用户表补充管理员和启用状态字段，并为旧预测表补充地块外键、查询索引，再按原归属回填示范地块。

## 计算流程

1. 将数据来源解析为 `manual`、`simulated` 或 `hardware`。
2. 手动模式接收环境和养分数据、生育期累计降雨和农药用量。硬件模式读取设备的有效采样，由请求补充估产所需的农药用量和设备未采集的降雨量。模拟模式使用固定时间片的环境数据和演示农药值。
3. 随机森林按 Kaggle 特征顺序读取 N、P、K、温度、湿度、pH、降雨量，返回 22 类中概率最高的三个作物。
4. XGBoost 回归按 `crop`、N、P、K、温度、湿度、生育期累计降雨、农药用量构造输入。`StandardScaler`、`OneHotEncoder` 和回归器位于同一个 Pipeline，五折交叉验证完成后再以全量训练集拟合；输出 kg/ha，前端换算为 kg/亩。
5. 首选推荐在模型训练作物范围内且提供了农药用量时，可直接按首选作物估产。表单也可显式选择目标作物。建议使用同作物训练样本的数值分布识别需要复核的输入。
6. 作物推荐完成后，用排名第一的标签查找本地知识库。种植规则以空气温度比对建植筛查区间，用 pH 与 N/P/K 标记测土复核项，用累计降雨评估补灌或排水，并按温湿度调整巡查与植保提示。肥料用量以具体场景模板和土壤检测为依据。
7. 在同一个 MySQL/SQLite 快照中保存输入、结果、来源、模型指标和带版本的种植方案。历史详情与 TXT 下载读取同一份快照。

维护 `backend/app/planting_knowledge.json` 时，同一作物的施肥用量单位须统一，`per_application` 的顺序为 N、P₂O₅、K₂O。`check_days` 表示灌溉巡查周期，`supplemental` 表示该阶段是否纳入干燥天气下的加密巡查。`corn` 为 `maize` 的别名。启动时校验所有推荐标签、养分量结构、巡查周期和资料引用。增订模板后更新知识库版本，历史记录仍读取生成当时的快照。

产量训练 CSV 包含 `crop,nitrogen,phosphorus,potassium,temperature,humidity,rainfall,pesticide_kg_ha,yield_kg_ha`。N/P/K 采用 mg/kg，降雨采用生育期累计 mm，农药用量采用本季有效成分 kg/ha，产量采用单位面积收获量 kg/ha。预置 XGBoost 模型和交叉验证报告来自合成演示样本。

## API 路由

OpenAPI 文档由 FastAPI 生成于 `/docs`。外部接口和状态字段见根目录 README 中的 API 一节。
