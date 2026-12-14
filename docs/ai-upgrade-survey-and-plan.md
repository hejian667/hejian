# 智慧农业平台 AI 改造勘察与规划

勘察日期：2026-12-10
勘察范围：当前 Git 工作区中的 FastAPI 后端、Vue 前端、ESP32 固件、模型与依赖。
段 0 边界：只做代码勘察、规划文档和明确要求的 `.gitignore` 规则，不修改业务逻辑、不新增接口、不创建模型或运行测试。段 0 已由项目负责人确认；段 1 按后续任务开始实施。

## 一、项目现状报告

### 1. 后端框架、启动入口与路由注册

后端使用 FastAPI。应用对象在 `backend/app/main.py` 的 `create_app() -> FastAPI` 创建，模块级 `app = create_app()` 供 Uvicorn 加载。README 中的启动目标为 `backend.app.main:app`；FastAPI lifespan 在启动时加载配置、知识资料、数据库、作物推荐模型、产量模型、遥测服务和农业助手。

`main.py` 定义总路由 `APIRouter(prefix="/api")`，直接注册状态、知识库、监测、账户 API，再通过 `include_router` 挂载 `prediction_routes.py`、`telemetry_routes.py`、`assistant_routes.py` 和 `plot_routes.py`。因此子路由的路径分别继承 `/api/predictions`、`/api`、`/api/assistant`、`/api/plots`。实时监测另有 WebSocket 路由。业务 HTTP 和 WebSocket 消息使用 `{code, message, data}` 响应封套。

### 2. 现有 API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/health` | 平台、设备与 broker 状态 |
| GET | `/api/model` | 推荐和产量模型信息、数据来源及评估指标 |
| GET | `/api/knowledge` | 浏览或按 `q` 搜索本地农业知识 |
| GET | `/api/monitor` | 监测快照与趋势 |
| WebSocket | `/api/monitor/stream` | 推送监测快照、采样和告警 |
| GET / PATCH | `/api/auth/me` | 查询账户及预测数 / 更新昵称 |
| GET / POST | `/api/auth/users` | 管理员查询或创建用户账号 |
| POST | `/api/auth/login` | 登录 |
| POST | `/api/auth/logout` | 注销 |
| GET / POST | `/api/plots` | 列出地块 / 创建地块 |
| GET / PUT / DELETE | `/api/plots/{plot_id}` | 查询 / 更新 / 删除地块 |
| GET | `/api/plots/{plot_id}/stats` | 查询地块采样、告警和预测统计 |
| POST | `/api/predictions` | 联合作物推荐与产量预测 |
| POST | `/api/predictions/recommendation` | 作物推荐 |
| POST | `/api/predictions/yield` | 产量预测 |
| GET | `/api/predictions` | 分页查询预测记录 |
| GET | `/api/predictions/export` | 导出预测 CSV |
| GET | `/api/predictions/{prediction_id}` | 读取预测记录 |
| GET | `/api/predictions/{prediction_id}/planting-plan.txt` | 导出种植方案 |
| DELETE | `/api/predictions/{prediction_id}` | 删除预测记录 |
| GET | `/api/telemetry` | 查询传感器历史采样 |
| GET | `/api/alerts` | 查询告警历史 |
| GET | `/api/simulation` | 生成模拟采样 |
| GET | `/api/assistant/status` | 查看助手模式 |
| GET / PUT / DELETE | `/api/assistant/connection` | 查询 / 保存 / 删除个人模型接入配置 |
| POST | `/api/assistant/connection/test` | 测试个人模型接入 |
| GET | `/api/assistant/field` | 获取问答可带入的地块快照 |
| GET | `/api/assistant/sample` | 读取内置番茄叶片样例图 |
| POST | `/api/assistant/turns` | 发送问题、照片和地块上下文 |
| GET | `/api/assistant/conversations` | 分页查询对话历史 |
| GET | `/api/assistant/conversations/{conversation_id}` | 读取一段对话 |
| GET | `/api/assistant/conversations/{conversation_id}/photos/{number}` | 读取当前账户的历史照片 |

以上共有 37 个 HTTP 路由操作和 1 个 WebSocket 路由；`GET`、`PATCH` 等同一路径的不同方法分别计数。参数和完整响应 schema 以 `backend/app/schemas.py`、`backend/app/assistant_schemas.py` 和 OpenAPI `/docs` 为准。

### 3. 关键模型、知识库、固件与图表

#### 产量预测：`backend/app/yield_model.py`

文件职责是 XGBoost 单产回归的训练、交叉验证、模型持久化和推理。当前产量模型是 `XGBRegressor`，采用 `ColumnTransformer + StandardScaler + OneHotEncoder + Pipeline`；训练脚本为 `backend/scripts/train_crop_yield.py`。RF 作物推荐不是此文件负责，而由 `backend/app/recommendation.py` 和 `backend/scripts/train_crop_recommendation.py` 负责。组合模型门面位于 `backend/app/model.py`。

关键签名：

| 签名 | 职责 |
| --- | --- |
| `YieldModel.predict(self, values: YieldInputs) -> float` | 用现有特征顺序构造一行并返回 kg/ha 估计 |
| `YieldModel.optimization_advice(self, values: YieldInputs) -> list[str]` | 按作物训练样本的 10–90 分位范围生成复核提示；不是处方优化或因果增产估计 |
| `create_pipeline() -> Pipeline` | 创建原有预处理和 XGBoost 回归器 |
| `read_dataset(path: Path) -> tuple[np.ndarray, np.ndarray, str]` | 校验和读取训练 CSV |
| `synthetic_dataset(rows_per_crop: int = 720) -> tuple[np.ndarray, np.ndarray, str]` | 生成明确标记的合成演示样本 |
| `fit_dataset(features, targets, *, data_origin: str, dataset_sha256: str) -> YieldModel` | 五折评估后在全量样本上拟合 |
| `train_from_csv(path: Path) -> YieldModel` / `train_demo_model() -> YieldModel` | CSV 与演示数据训练入口 |
| `save_model(model: YieldModel, path: Path) -> None` / `load_model(path: Path) -> YieldModel` | 保存、加载并校验模型契约 |

该文件中的 `FEATURE_ORDER` 是 `("crop", "nitrogen", "phosphorus", "potassium", "temperature", "humidity", "rainfall", "pesticide_kg_ha")`。按项目要求，后续只能在外层增加解释、优化或 API 包装，不改训练逻辑或字段顺序。

RF 推荐模型目前使用 `backend/app/recommendation.py` 中的 `FEATURE_COLUMNS`，映射顺序为 `N`, `P`, `K`, `temperature`, `humidity`, `ph`, `rainfall`。该顺序也属于受保护契约。

#### 农业知识检索：`backend/app/agricultural_knowledge.py`

此模块校验并缓存 `agricultural_knowledge.json`，使用 NFKC/casefold 规范化、关键词子串匹配和显式打分排序；不是向量检索。关键签名：

| 签名 | 职责 |
| --- | --- |
| `load_agricultural_knowledge() -> tuple[IndexedEntry, ...]` | 加载、校验并缓存知识条目与来源 |
| `browse_knowledge(query: str) -> KnowledgeResults` | 搜索知识库页面使用的条目 |
| `find_knowledge(question: str, *, crop: str = "", subject: str = "") -> list[KnowledgeEntry]` | 按问句、作物或前文主题检索最多三个条目 |
| `_normalize(value: str) -> str` / `_contains(text: str, term: str) -> bool` | 文本规范化与边界/子串匹配 |

#### ESP32 固件：`firmware/`

固件入口为 `firmware/src/main.cpp`，PlatformIO 配置在 `firmware/platformio.ini`。现有固件读取 DHT22、RS485/Modbus NPK 和已配置 pH 输入，校验数据与时间后，以 MQTT QoS 1 发布与后端 schema 相同的字段；实现 Wi-Fi、NTP、TLS 和 MQTT 重连。`firmware/include/hardware_config.h` 保存引脚、寄存器和量程配置，凭据头由 `firmware/include/secrets.h` 提供。

关键函数：`readAir(...)`、`readSoilPh(...)`、`readNutrients(...)`、`readSample(...)`、`publishSample()`、`maintainConnections()`、`configureMqtt()`、`setup()`、`loop()`。当前 `main.cpp` 没有 TinyML 推理或 OLED 驱动代码；规划端侧显示前必须先核实现场屏幕和可用引脚。

#### 前端图表与图片上传

前端使用 Vue 3、Vue Router、Vite 和 ECharts 6。时序折线图由 `frontend/src/components/EnvironmentChart.vue` 绘制，参数雷达图由 `frontend/src/components/ParameterRadar.vue` 绘制；分别在监测/预测/历史页面组合使用。图表通过 ECharts 模块化 `init` 和 Canvas renderer 渲染。

叶片/作物图片上传目前位于 `frontend/src/pages/Assistant.vue`：隐藏文件输入在第 375 行，`chooseFile(event)` 在第 135 行检查 JPG/PNG/WebP 和 5 MB 上限；`imageBase64(file)` 在第 155 行读成 Base64；`send()` 在第 190–201 行通过前端 `api('/assistant/turns', ...)` 发送 JSON。

当前接收接口是 `POST /api/assistant/turns`，而不是 multipart 上传端点。`backend/app/assistant_schemas.py` 的 `TurnInput` 接收 `image_base64` 或 `sample_image`；`backend/app/assistant_routes.py:create_turn` 解码并调用 `clean_upload`，校验大小、像素和格式、移除 EXIF 并重编码为 JPEG。结果按对话存储。现有接口可以切换 `offline`、`demo` 或 `auto` 模式。

### 4. 外部多模态 API 调用位置

以下是图文助手涉及的实际调用链。配置了云端模型时，图文请求会把 Base64 JPEG 编进协议请求并通过 HTTP POST 发到配置的公开模型端点。`demo` 模式下的内置番茄样例诊断是固定数据；用户自行上传图片在 demo 中仅保存，不会执行本地视觉推理。

| 文件:行号 | 代码位置和作用 |
| --- | --- |
| `backend/app/assistant_routes.py:118-129` | `_answer(...)` 选择平台默认助手或解密的个人配置；个人配置实例使用 `PublicModelTransport`。 |
| `backend/app/assistant_routes.py:361-404` | `create_turn(...)` 接收照片，在 `answer_mode="auto"` 时选择账户配置/默认助手；`offline` 走纯文字知识检索。 |
| `backend/app/assistant_model.py:76-94` | `_user_message(...)` 将照片编码为 Base64 消息，并附上 `IMAGE_DIAGNOSIS` 提示。 |
| `backend/app/assistant_model.py:180-240` | `AgricultureAssistant` 模式分流；云端模式组装知识上下文并调用云端，demo 模式执行本地演示逻辑。 |
| `backend/app/assistant_model.py:247-288` | `_call_cloud(...)` 将消息转协议 payload，并在第 253 行以 `self.client.stream("POST", self.endpoint, ...)` 发起外部 HTTP 请求。 |
| `backend/app/assistant_model.py:312-336` | 固定番茄早疫病演示结果，以及 demo 下自行上传照片只存档的行为。 |
| `backend/app/assistant_protocols.py:74-104,122-167` | 将 Base64 图片序列化为 OpenAI 兼容、Responses、Anthropic、Gemini 或 Ollama 协议请求体。 |
| `backend/app/assistant_routes.py:279-288` | 个人 API 连接测试路径；仅发送文本探测请求，不上传照片。 |
| `backend/app/assistant_connections.py:20-55`、`backend/app/config.py:49-100,112-145` | 个人/平台端点配置与校验；配置存在时启用云端调用。 |
| `frontend/src/pages/Assistant.vue:387-388`、`frontend/src/components/AssistantApiConnection.vue` | 界面明确提示云端照片发送，并提供用户自行填写多模态 API 配置的表单。 |

新建本地视觉诊断的答辩主链路应是独立的 `/api/v2/` API 与页面调用，不经过上述 `_answer()` / `_call_cloud()` 路径。

### 5. 依赖清单与 Python 版本

没有 `pyproject.toml`。后端依赖清单为 `backend/requirements.txt`，当前直接依赖均固定版本：

```text
fastapi==0.165.0
uvicorn==0.54.0
wsproto==1.3.2
SQLAlchemy==2.0.58
PyMySQL[rsa]==1.2.4
pydantic-settings==2.16.3
influxdb-client==1.50.0
paho-mqtt==2.2.0
pwdlib[argon2]==0.4.2
scikit-learn==1.8.0
joblib==1.6.0
xgboost==3.2.0
httpx==0.28.1
cryptography==50.0.2
Pillow==13.0.0
pytest==9.0.3
```

README 当前要求 Python 3.11 或更高版本，并注明本机验证过 Python 3.14。勘察时 `.venv` 和系统默认 `python` 均为 Python 3.14.10；仓库未声明更细的 `requires-python` 区间。按本任务的新全局约定，新功能目标应收敛到 Python 3.11，并在实现时重新核对现有依赖、CPU 版 PyTorch 与新增包的兼容性，再把新增直接依赖以精确版本写入 `backend/requirements.txt`。本轮不改版本或环境。

前端依赖在 `frontend/package.json`，锁文件为 `frontend/package-lock.json`；已有 Vue 3、ECharts 6、Element Plus、Vue Router 与 Vite。

## 二、文件级改造计划

### 全局约定

1. Python 运行目标为 3.10 或 3.11；结合当前仓库和 `scikit-learn==1.8.0` 的兼容要求，建议实施时采用 Python 3.11。所有新增 Python 直接依赖使用精确版本并登记在 `backend/requirements.txt`；仅使用 CPU 运行库，不加入 GPU/CUDA 依赖。
2. 新视觉权重使用仓库根级 `models/`。根级 `scripts/` 已存在并用于项目脚本，训练/导出脚本放在这里；`backend/tests/` 已有旧测试，本计划的新 API 冒烟测试按要求新增到根级 `tests/`。不重复创建已有的 `scripts/`。
3. 新 API 统一挂在 `/api/v2/`，采用独立 router 注册。现有 `/api/` 的路径、请求结构、响应结构与行为保持不变；不把现有路由迁移或改前缀。
4. 每个新 API 操作都配一个 `tests/` 下的 pytest 冒烟测试，测试至少覆盖成功请求、响应封套/关键字段及输入校验错误。只有接口实现后才新增与运行相应测试；本轮没有新增或运行测试。
5. `.gitignore` 应忽略 `models/*.pth`、`models/*.onnx` 和 `*.zip`。其中三条规则已在本轮写入仓库根目录 `.gitignore`；模型文件不纳入 Git。
6. 不修改现有 RF/XGBoost 训练逻辑、输入特征顺序、模型文件或旧 API 的 schema。禁止在 Grad-CAM 路径使用 ONNX Runtime；Grad-CAM 需要可反传的 PyTorch CPU 模型。ONNX 仅能用于独立、无需 Grad-CAM 的推理/性能对照路径。
7. 答辩主要演示路径必须离线闭环：不得调用外部云端 API；数据集和权重由训练/部署阶段提供，服务启动和推理不下载内容。不得引入需 GPU 的依赖。所有标签、类名、特征名和单位从现有 schema、现有类别清单或选定数据集的原始标签映射读取，不自行造名。

### 文件计划

状态说明：`本轮已修改` 只包含勘察文档和用户明确要求的忽略规则。其余文件是段 1 获确认后的拟议变更。

| 状态 | 文件/目录 | 计划内容 |
| --- | --- | --- |
| 本轮新增 | `docs/ai-upgrade-survey-and-plan.md` | 本现状报告、约定和文件级路线图 |
| 本轮修改 | `.gitignore` | 忽略新视觉模型 `.pth`、`.onnx` 权重以及 ZIP 数据/打包文件 |
| 后续新增 | `models/` | 根级模型工件目录；只放本地权重和来源/哈希等模型元数据，不提交权重 |
| 段 1 已新增 | `scripts/prepare_data.py`、`scripts/train_disease.py` | 从本地 PlantVillage ImageFolder 生成固定种子分层切分并训练 CPU MobileNetV3；类别顺序取自 ImageFolder |
| 后续新增（可选） | `scripts/export_plant_disease_onnx.py` | 独立导出/核对 ONNX；不参与 Grad-CAM 路径 |
| 段 1 已新增 | `app/services/disease_service.py` | 按本地 `.pth` 和类别映射单例加载 CPU PyTorch 模型，输出 Top-3、PyTorch Grad-CAM 和热力图 |
| 段 1 已新增 | `app/api/disease.py` | 注册 `POST /api/v2/diagnose` 与 `GET /api/v2/diagnose/health`，校验上传并记录耗时 |
| 段 1 已新增 | `tests/test_disease.py` | 覆盖模型加载、诊断响应和上传边界 |
| 段 1 已修改 | `backend/app/main.py` | 单独注册根级 v2 router；保留原 `/api` router 注册 |
| 段 1 已修改 | `backend/requirements.txt` | 精确锁定 CPU PyTorch、timm、OpenCV、Grad-CAM 和 multipart 依赖；不加 CUDA 包 |
| 后续修改 | `frontend/src/pages/Assistant.vue`、`frontend/src/components/DiagnosisCard.vue` | 将真实上传照片接到本地视觉 API，渲染 Top-3、热力图和可追溯处方；内置样例仍清楚标为演示素材 |
| 后续新增 | `frontend/src/components/LeafDiseaseResult.vue` | 展示原图叠加 Grad-CAM、置信度和关联的本地知识条目 |
| 后续新增 | `backend/app/xai_routes.py`、`tests/test_xai_api.py` | 新增 `/api/v2/xai/predictions`；使用现有模型实例生成局部 SHAP 贡献，不重新拟合模型 |
| 后续新增 | `backend/app/yield_optimization.py`、`backend/app/yield_optimization_routes.py`、`tests/test_yield_optimization_api.py` | 新增 `/api/v2/yield/optimize`；包裹现有预测器，在有出处的约束内搜索并报告模型预测差值 |
| 后续新增（条件式） | `scripts/evaluate_models.py`、`backend/app/evaluation_routes.py`、`tests/test_evaluation_api.py` | 若提供了字段对齐的本地训练数据，单独进行多模型 5 折评估，并通过 `/api/v2/models/evaluation` 读取预先生成结果 |
| 后续新增（条件式） | `backend/app/telemetry_analysis.py`、`backend/app/telemetry_analysis_routes.py`、`tests/test_telemetry_analysis_api.py` | 只读现有遥测字段，提供滤波/组合异常分析，并以 `/api/v2/telemetry/analysis` 暴露结果 |
| 后续新增（条件式） | `backend/app/telemetry_forecast.py`、`backend/app/telemetry_forecast_routes.py`、`tests/test_telemetry_forecast_api.py` | 数据充足后用 CPU 轻量模型预测现有温湿度字段，通过 `/api/v2/telemetry/forecast` 返回预测区间 |
| 后续新增 | `backend/app/knowledge_retrieval.py`、`backend/app/knowledge_routes.py`、`tests/test_knowledge_search_api.py` | BM25 与本地中文向量相似度混合召回；新增 `/api/v2/knowledge/search`，知识内容仍以现有本地 JSON 和可信来源为依据 |
| 后续新增（可选） | `models/README.md`、`docs/ai-models.md` | 记录权重获取/训练来源、许可、SHA-256、类别映射与 CPU 部署方式；不得在答辩时联网拉取模型 |
| 保持不变 | `backend/app/yield_model.py`、`backend/scripts/train_crop_yield.py`、`backend/app/model.py` 中既有 RF/XGBoost 训练和推理契约 | 只允许新增外部 wrapper/service；保持两套既有模型特征顺序、模型文件与既有响应 |
| 保持不变 | `backend/app/assistant_model.py`、`assistant_protocols.py`、`assistant_transport.py` 的旧助手兼容路径 | 本地视觉主链路不得调用它们的云端请求函数；旧 API 的既有兼容行为由单独决策处理 |
| 保持不变 | `backend/app/schemas.py`、现有 `/api/*` router 及其请求/响应 schema | 不为 v2 新能力改写旧契约；新增 schema 放独立模块或新增模型定义 |
| 保持不变 | `firmware/src/main.cpp`、`firmware/include/hardware_config.h`（在硬件核实前） | 现有采样和 MQTT 链路不受首阶段视觉改造影响 |
| 保持不变 | `frontend/package.json`、现有 ECharts 图表实现 | 现有趋势图和雷达图继续工作；XAI/ECharts 展示增量另行添加 |

### 分阶段建议与实施边界

#### 段 1：本地叶片诊断，最高优先级

使用 PlantVillage 训练/评估本地轻量分类器，建议先选 CPU 可运行的 MobileNetV3 级模型。训练输入路径须由操作人预先提供，训练脚本不得暗中下载数据。类别索引与显示名必须由 PlantVillage 实际目录/元数据生成并随权重记录；关联知识库时只对现有条目作精确或可解释匹配，未匹配类别不输出编造处方。

当前实现使用 `POST /api/v2/diagnose`，运行时本地读图和模型，严格返回 `top3`、`heatmap_base64`、`lesion_ratio`、`severity`、`prescription` 五个字段。Top-3 概率按前三类条件归一化，以满足响应概率和为 1 的契约。Grad-CAM 使用 PyTorch CPU 前向/反向；实际 timm MobileNetV3 的空间特征层为 `model.blocks[-1]`，而不是 torchvision 模型的 `model.features[-1]`。当前处方字段保持 `null`，知识库关联留待后续阶段；没有 PlantVillage 训练权重时健康检查返回未就绪。

段 1 文件已实现，API 冒烟测试 6 项通过，随机初始化测试模型的热身后单张诊断中位耗时实测为 21.8 ms。此数字不代表 PlantVillage 训练模型或现场机器性能。当前仓库没有 `data/PlantVillage/`，因此数据准备 dry-run 按约定打印 Kaggle 下载指引并以退出码 1 结束；真实训练与 test accuracy 暂无结果，模型权重未生成。当前机器仅提供 Python 3.14.10，尚未在规划目标 Python 3.10/3.11 环境验证。后续拿到数据和目标 Python 环境后，重新切分、训练并记录真实 test accuracy 和部署机器耗时。

#### 段 2：现有预测的 XAI 与逆向搜索

解释接口只读取 lifespan 中已加载的 Random Forest / XGBoost 实例。解释字段名称须映射回各自已有 `feature_order`；不调整训练代码或编码顺序。优化器只在现有模型适用范围内比较预测值，不将相关性模型差值宣称为因果增产或田间保证。输出质量单位要与现有 `kg/ha` 一致；如界面展示 `kg/亩`，按项目现有单位换算实现。

安全约束必须来自现有输入 schema、训练分布以及能追溯的农艺资料。训练样本分位数可用于限定外推，但不能自行称作农艺安全剂量。没有可靠边界时，接口只提供待核验候选值或不启用处方，不编造 N/P/K 安全范围。

多模型比较应由独立评估脚本执行，不更改当前训练脚本；同一任务/数据切分和特征映射下报告 5 折指标。叶片分类混淆矩阵按数据集原类别输出。产量数据替换要先验证公开数据含有与现有输入列、目标单位相匹配的观测；仅有国家级单产或气象汇总的数据不足以直接充当每条记录的土壤 N/P/K、降雨和农药输入。未确认数据源和映射前，继续标注当前合成训练来源，不声称是真实田间数据。

#### 段 3：ESP32 与时序分析

先盘点当前真实硬件、pH 校准状态、可用 RAM/Flash、屏幕型号和 GPIO。固件现在没有 OLED；加屏涉及硬件 BOM、驱动依赖和引脚资源，不应在没有实物核对前承诺现场展示。现有固件上报 NPK、温湿度和 pH，降雨不在固件当前上报路径；随机森林推荐模型则要求其既定七项输入。端侧推理必须严格匹配可实际取得的输入契约；不得用未测字段伪造输入，也不得擅自造“肥力等级”类别。

滤波、异常检测和预测服务只使用平台已有遥测字段与本地采样。1–6 小时预测要先核实硬件采样频率和历史保留量；模拟数据演示和真实历史预测应清楚区分。新 HTTP 查询接口分别走 v2 并各配测试。

#### 段 4：真正本地的语义 RAG

先对现有知识 JSON 的条目数量、中文分词/检索基线和别名覆盖做评估，再添加 BM25 与本地向量混合召回。嵌入权重提前放入 `models/` 并校验哈希；向量计算可走本地 CPU。新增搜索接口不得访问云端。Ollama 仅作为明确可选的本机扩展；现有配置校验在 `backend/app/config.py` 会拒绝非 HTTPS 地址，因此连接本机 `http://127.0.0.1:11434` 需要单独的仅回环地址设计和测试，不应放进默认答辩主链路。

### API 与测试对应关系

以下已实现接口和后续建议接口各自配有或需要一个 pytest 冒烟覆盖：

| API 状态 | API | 测试文件 |
| --- | --- | --- |
| 已实现 | `POST /api/v2/diagnose`、`GET /api/v2/diagnose/health` | `tests/test_disease.py` |
| 已实现 | `POST /api/v2/explain`、`POST /api/v2/optimize` | `tests/test_explain.py` |
| 后续建议 | `GET /api/v2/models/evaluation` | `tests/test_evaluation_api.py` |
| 后续建议 | `GET /api/v2/telemetry/analysis` | `tests/test_telemetry_analysis_api.py` |
| 后续建议 | `GET /api/v2/telemetry/forecast` | `tests/test_telemetry_forecast_api.py` |
| 后续建议 | `GET /api/v2/knowledge/search` | `tests/test_knowledge_search_api.py` |

TinyML 若只在 ESP32 上离线运行，不新增 HTTP API；若后续需要远程读取边缘模型状态，应另加 v2 API 及对应冒烟测试。

## 三、段 0 变更

- 新增本文件，供确认现状、边界与后续阶段次序。
- 根目录 `.gitignore` 增加 `models/*.pth`、`models/*.onnx`、`*.zip`。
- 未新增目录、模型权重、依赖、API、业务逻辑或测试；未运行测试。

## 四、段 1 实施状态

- 已新增根级 `app/` v2 路由与本地 CPU 推理服务、`scripts/prepare_data.py`、`scripts/train_disease.py`、`tests/test_disease.py`。
- 已把精确锁定的 CPU 推理依赖写入 `backend/requirements.txt`，并在 `backend/app/main.py` 注册新 router；未动现有 RF/XGBoost 训练逻辑与特征顺序。
- 当前已验证：`pytest tests/test_disease.py -v`（6 项通过）、服务模块导入、Python 语法编译、依赖一致性检查。
- PlantVillage 数据尚未放入 `data/PlantVillage/`，所以真实划分和训练未执行，真实 test accuracy 未测；`models/plant_disease_mnv3.pth` 未生成。`python scripts/train_disease.py --epochs 1` 因缺少 `data/split/` 按预期以退出码 1 提示先准备数据。
- 性能测量来自三类随机初始化 smoke 权重，不可用于宣称真实诊断准确率或部署环境性能。

## 五、段 2 实施状态

- 新增 `app/services/yield_model_provider.py` 共享加载既有 XGBoost 实例；新增 `app/services/explain_service.py`、`app/services/optimize_service.py`、`app/api/explain.py`，并在 `backend/app/main.py` 注册 `/api/v2/explain` 和 `/api/v2/optimize`。
- 新增 `scripts/evaluate_models.py` 和 `scripts/artifacts/` 下的结果 JSON、混淆矩阵及特征重要性图；新增 pytest 覆盖缺参 422、SHAP 排序、差分进化结果和 504 超时。
- 归因按 `FEATURE_ORDER` 组装输入并复用训练 Pipeline 的预处理器及现有 XGBoost 回归器。优化 bounds 只取自请求，气候字段固定；优化 worker 最长等待 10 秒，路由超时返回 504。
- `python scripts/evaluate_models.py --fast` 使用 2 折验证已通过。该次初始运行没有可导入的 LightGBM，因此当时在 JSON 标记为 skipped。
- 段 2 初次快速运行的历史指标（2 折；当前展示面板与 JSON 已更新为完整 5 折）：

| 模型 | Accuracy | Weighted F1 | MAE（kg/ha，合成产量数据） | R²（合成产量数据） |
| --- | ---: | ---: | ---: | ---: |
| RandomForest | 0.9955 | 0.9955 | 436.10 | 0.9890 |
| XGBoost | 0.9836 | 0.9836 | 424.19 | 0.9906 |
| LightGBM | skipped | skipped | skipped | skipped |
| MLP | 0.8582 | 0.8535 | 7538.11 | -1.0528 |

- 一次双变量优化实测约 335.6 ms。对应示例文案为“补氮至 84.33 mg/kg、补钾至 181.01 mg/kg，预计增产 +16.55 kg/亩”。该处方仅反映现有合成训练模型在调用方范围内的预测变化，不能作为田间增产保证或农艺剂量依据。

### 2026-12-12 后续优化

- 当前环境已可导入 LightGBM 4.7.0，并完成完整五折评估。作物分类使用 2,200 条本地 Crop Recommendation CSV；产量回归使用 4,320 条合成演示数据，产量指标不代表田间实测泛化。
- 当前五折指标如下；结果文件保留原有扁平指标，并增加 `classification` 与 `yield_regression` 两个任务分组，分别记录数据来源、样本数和折数。

| 模型 | 分类 Accuracy | 分类 Weighted F1 | 产量 MAE（kg/ha） | 产量 R² |
| --- | ---: | ---: | ---: | ---: |
| RandomForest | 0.9959 | 0.9959 | 418.65 | 0.9898 |
| XGBoost | 0.9959 | 0.9959 | 410.64 | 0.9912 |
| LightGBM | 0.9923 | 0.9922 | 404.76 | 0.9906 |
| MLP | 0.9418 | 0.9413 | 7039.37 | -0.8369 |

- 处方优化会将搜索范围限制在该作物训练样本第 10 至第 90 百分位内；当前值超出范围时返回 422。合成模型的推荐文案会明确标注“仅供演示”。
- 本地问答状态现在区分目标设备和实际设备；NPU 推理失败会尝试 CPU。全仓 pytest 已通过，前端 Vite 生产构建已通过。
