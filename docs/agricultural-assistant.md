# 本地 AI 农业问答助手

登录后打开侧栏「AI 农业问答」。默认回答方式是「本地小模型」：平台在本机用 OpenVINO GenAI 加载 Qwen2.5 1.5B INT4，优先调用 Intel AI Boost NPU，NPU 不可用时切换到 CPU。回答请求不会访问外部模型 API，也不会把问题、照片或地块参数发到云端。

## 首次准备

使用 Python 3.11，在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\build_index.py
.\.venv\Scripts\python.exe scripts\download_local_llm.py
```

索引脚本从 `backend/app/agricultural_knowledge.py` 读取原始知识条目。模型下载到 `models/qwen2.5-1.5b-instruct-int4-ov/`，模型权重和索引目录均被 Git 忽略。准备完成后，断网也可使用问答；转移到另一台电脑时需一并准备模型、索引和 embedding 缓存。

`LOCAL_LLM_DEVICE` 默认为 `NPU`，也可在 `.env.local` 设为 `CPU` 或 `AUTO`。运行问答时首次加载模型会进行设备编译，之后复用进程内模型实例。`GET /api/assistant/status` 区分模型文件是否就绪、请求设备和实际运行设备。首次提问前会显示目标设备；模型完成推理后才显示 NPU 或 CPU。NPU 加载或推理失败时会重试 CPU，并显示回退状态；本地模型不可用时显示「本地知识库回退」。

## 知识库回答方式

主问答采用本地检索增强：先用中文向量和 BM25 混合检索农技条目，再由 NPU 上的小模型从候选中选择最相关的条目，回复展示该条审核过的摘要和官方来源。这样模型负责理解问题与筛选资料，最终农艺建议直接取自知识库。知识库内容没有被微调进模型权重；更新条目后重新运行 `scripts/build_index.py` 即可供模型使用，不必重新训练模型。

在聊天框的「回答方式」中也可选择「仅检索知识库」。该方式直接展示检索条目，不启动生成模型。若模型文件缺失、设备编译失败或推理报错，系统也会回退到本地检索模板，接口仍返回相关条目和来源。

带入当前采样或在「地块设置」选择手动参数后，当前作物、区域和测量值会与问题一起参与本地检索和回答。相关追问会沿用近期地块和讨论主题。回复会注明模拟采样等数据来源；模型不会读取实时网络天气或农药登记信息。

## 叶片照片

聊天中的样例或上传照片由项目现有 MobileNetV3 叶片分类模型在本机识别，Grad-CAM 由 PyTorch 生成；文字建议再由知识库检索与本地小模型回答。该图像分类模型独立于 Qwen 问答模型。图片只保存在当前账户的本地平台历史中，不发送给生成模型 API。

照片分类用于初筛。Top-1 分类和 Grad-CAM 关注区域不等于田间发病率；用药应先现场复核，再按当地有效登记标签执行。

## 现场演示

1. 运行平台并登录，确认问答页状态显示本地小模型和设备名称。
2. 断开网络，询问「叶子发黄起黑斑怎么处理？」并确认回复显示本地来源。
3. 带入模拟或手动地块，询问水肥管理建议，检查回复是否引用当前作物和参数。
4. 上传番茄叶片样例，确认本机分类、热力图和本地知识库建议。
5. 停止本地模型或临时改错模型目录，确认回答自动退回检索模板。

## 接口

| 接口 | 用途 |
| --- | --- |
| `GET /api/assistant/status` | 本地小模型是否就绪及当前设备。 |
| `POST /api/assistant/turns` | 发送文字、照片和可选地块快照；所有自动回答使用本地模型和本地知识库。 |
| `GET /api/assistant/conversations` | 当前用户的本地图文对话历史。 |
| `GET /api/assistant/conversations/{id}` | 当前用户的对话详情。 |
| `GET /api/assistant/conversations/{id}/photos/{number}` | 读取归档照片。 |
| `POST /api/v2/rag/search` | 查询本地混合索引。 |
| `POST /api/v2/rag/answer` | 检索知识库并由本地小模型选择相关条目；模型不可用时返回检索模板。 |

旧的 `/api/assistant/connection` 配置端点返回 `410`，不会再保存或请求外部模型。旧数据库里的个人 API 配置不会参与问答。
