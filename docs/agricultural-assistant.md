# 本地 AI 农业问答助手

登录后打开侧栏「AI 农业问答」，直接输入问题或上传叶片照片。平台在本机用 OpenVINO GenAI 加载 Qwen3.5 0.8B INT4。回答请求不会访问外部模型 API，也不会把问题、照片或地块参数发到云端。

## 首次准备

使用 Python 3.11，在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\build_index.py
.\.venv\Scripts\python.exe scripts\download_local_llm.py
```

索引脚本从 `backend/app/agricultural_knowledge.py` 读取原始知识条目。模型下载到 `models/qwen3.5-0.8b-int4-ov/`，模型权重和索引目录均被 Git 忽略。准备完成后，断网也可使用问答；转移到另一台电脑时需一并准备模型、索引和 embedding 缓存。

已有 Qwen2.5 权重时，若未设置 `LOCAL_LLM_MODEL_PATH` 且新版模型目录尚不存在，服务会继续使用 `models/qwen2.5-1.5b-instruct-int4-ov/`。显式指定的模型路径优先。下载新版模型后重启服务即可加载新权重。

`LOCAL_LLM_DEVICE` 支持 `GPU`、`NPU`、`CPU` 和 `AUTO`，默认 `GPU`。如需改设备，在项目根目录 `.env.local` 设置对应值并重启后端。GPU 模式加载或推理失败时回退到 CPU。NPU 模式按 NPU、GPU、CPU 的顺序尝试加载，AUTO 按 GPU、NPU、CPU 的顺序尝试加载。若加速设备生成失败，服务会用 CPU 重试。`CPU` 用于强制 CPU 推理。

首次加载会编译模型，之后复用进程内实例。打开聊天页先发送一条问题，状态标签会显示首次推理后实际使用的设备及回退原因。也可读取 `GET /api/assistant/status` 查看 `requested_device`、`active_device` 和 `fallback_reason`。`openvino.Core().available_devices` 仅列出可用设备。本项目此前在 Intel AI Boost 驱动 32.0.100.5600 上试运行时，NPU 编译器无法处理 Qwen3.5 INT4 图中的 4 位动态反量化。请以实际加载设备为准。

## 本地检索与回答

聊天页统一使用本地检索增强问答。中文向量和 BM25 混合检索农技条目，结合问题中的作物筛选候选资料。Qwen 从最多三条资料中选取要点，服务核对引用并用资料原文组成短答。回复下方列出所用条目关联的官方来源。更新条目后重新运行 `scripts/build_index.py` 并重启后端即可，无需重新训练模型。

若小模型不可用或引用无法核对，助手会自动显示检索结果、适用范围和来源。若混合索引不可用，则按关键词匹配随项目部署的条目。只需查阅资料时，可单独打开侧栏「农业知识库」。

带入当前采样或在「地块设置」选择手动参数后，当前作物、区域和测量值会与问题一起参与本地检索和回答。相关追问会沿用近期地块和讨论主题。地块快照会注明设备采集或手动录入等数据来源。模型不会读取实时网络天气或农药登记信息。

## 叶片照片

叶片分类需要配套的 `models/plant_disease_mnv3.pth` 和 `models/classes.json`。上面的 Qwen 下载脚本只准备文字模型。已有项目训练权重时，放入对应目录并访问 `GET /api/v2/diagnose/health` 确认能加载。自行训练时，先把按类别分目录的 PlantVillage 图片放入 `data/PlantVillage/`，再依次运行 `python scripts/prepare_data.py` 和 `python scripts/train_disease.py`。

MobileNetV3 在本机识别照片，PyTorch 生成 Grad-CAM 叠图。助手将首位候选的作物与病名加入检索，Qwen 只接收文字。热力图和前三个候选随账户对话保存。Top-3 分数仅在前三类内归一化。热力图反映模型关注的位置，无法据此估计真实病斑面积或病情轻重。

叶片识别当前使用 PyTorch CPU 推理，Grad-CAM 需要模型梯度。独立启用 NVIDIA CUDA 还需要 CUDA 版 PyTorch 和训练权重；当前聊天用的 OpenVINO 设备设置只控制 Qwen，不改变叶片模型的设备。

缺少权重时，内置样例明确按原始标注「番茄早疫病」查询资料。用户上传的照片不会生成分类或热力图，有文字描述时按文字提问，只有照片时提示补充作物和症状。

## 现场演示

1. 运行平台并登录，先提问一次，确认问答页显示小模型的实际运行设备。
2. 断开网络，询问「叶子发黄起黑斑怎么处理？」并确认回复显示本地来源。
3. 带入当前设备采样或手动填写地块参数，询问水肥管理建议，检查地块快照和引用资料的适用作物。
4. 上传番茄叶片样例，确认本机分类、热力图和本地知识库建议。
5. 需要单独查阅来源时，打开侧栏「农业知识库」。

## 接口

| 接口 | 用途 |
| --- | --- |
| `GET /api/assistant/status` | 本地小模型状态、运行设备和叶片模型文件是否齐全。 |
| `POST /api/assistant/turns` | 发送文字、照片和可选地块快照。聊天页默认使用 `auto`，结合本地资料与 Qwen 回答。旧客户端仍可传 `answer_mode=offline` 仅检索文字，索引不可用时返回 `503`。 |
| `GET /api/assistant/conversations` | 当前用户的本地图文对话历史。 |
| `GET /api/assistant/conversations/{id}` | 当前用户的对话详情。 |
| `GET /api/assistant/conversations/{id}/photos/{number}` | 读取归档照片。 |
| `POST /api/v2/rag/search` | 查询本地混合索引。 |
| `POST /api/v2/rag/answer` | 检索知识库并用本地小模型组织短答，模型不可用时返回检索模板。 |

旧的 `/api/assistant/connection` 配置端点返回 `410`，不会再保存或请求外部模型。旧数据库里的个人 API 配置不会参与问答。
