# 本地 AI 农业问答助手

登录后打开侧栏「AI 农业问答」。同一聊天窗口提供「Qwen 本地模型」和「本地知识检索」两种方式。前者在本机用 OpenVINO GenAI 加载官方 Qwen3.5 0.8B INT4，固定在 CPU 推理；直接结合问题、地块资料和近期对话回答，不调用知识库检索。后者使用本地中文向量与 BM25 混合检索，只展示命中的农技资料，不调用 Qwen。两种方式都不会访问外部模型 API，也不会把问题、照片或地块参数发到云端。

## 首次准备

使用 Python 3.11，在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\build_index.py
.\.venv\Scripts\python.exe scripts\download_local_llm.py
```

索引脚本从 `backend/app/agricultural_knowledge.py` 读取原始知识条目。模型下载到 `models/qwen3.5-0.8b-int4-ov/`，模型权重和索引目录均被 Git 忽略。准备完成后，断网也可使用问答；转移到另一台电脑时需一并准备模型、索引和 embedding 缓存。

当前配置将 `LOCAL_LLM_DEVICE` 固定为 `CPU`。运行问答时首次加载模型会编译 CPU 图，之后复用进程内模型实例。`GET /api/assistant/status` 区分模型文件是否就绪、请求设备和实际运行设备。本机 Intel AI Boost 驱动为 32.0.100.5600，OpenVINO 可运行基础 NPU 算子；但当前 Qwen3.5 官方 INT4 图含 NPU 编译器尚不支持的 4 位动态反量化。运行时模型本身不会联网。

## 本地知识检索模式

在聊天输入框上方切换到「本地知识检索」，可单独查看命中的资料和官方来源。该模式不运行 Qwen。更新条目后运行 `scripts/build_index.py` 重建向量与 BM25 索引。

带入当前采样或在「地块设置」选择手动参数后，当前作物、区域和测量值会与问题一起参与本地检索和回答。相关追问会沿用近期地块和讨论主题。回复会注明模拟采样等数据来源；模型不会读取实时网络天气或农药登记信息。

## 叶片照片

聊天中的样例或上传照片由项目现有 MobileNetV3 叶片分类模型在本机识别，Grad-CAM 由 PyTorch 生成；文字建议再由知识库检索与 Qwen 本地模型回答。该图像分类模型独立于 Qwen 问答模型。图片只保存在当前账户的本地平台历史中，不发送给生成模型 API。

照片分类用于初筛。Top-1 分类和 Grad-CAM 关注区域不等于田间发病率；用药应先现场复核，再按当地有效登记标签执行。

## 现场演示

1. 运行平台并登录，确认问答页状态显示 Qwen 本地模型和 CPU。
2. 断开网络，询问「叶子发黄起黑斑怎么处理？」并确认回复显示本地来源。
3. 带入模拟或手动地块，询问水肥管理建议，检查回复是否引用当前作物和参数。
4. 上传番茄叶片样例，确认本机分类、热力图和本地知识库建议。
5. 切换到「本地知识检索」，确认展示命中资料且不调用 Qwen。

## 接口

| 接口 | 用途 |
| --- | --- |
| `GET /api/assistant/status` | Qwen 本地模型是否就绪及当前设备。 |
| `POST /api/assistant/turns` | 发送文字、照片、地块快照和 `answer_mode`；`auto` 用 Qwen 回答，`offline` 只检索知识库。 |
| `GET /api/assistant/conversations` | 当前用户的本地图文对话历史。 |
| `GET /api/assistant/conversations/{id}` | 当前用户的对话详情。 |
| `GET /api/assistant/conversations/{id}/photos/{number}` | 读取归档照片。 |
| `POST /api/v2/rag/search` | 查询本地混合索引。 |
| `POST /api/v2/rag/answer` | 兼容 API；单独向本地 Qwen 提供检索资料并生成回答。前端问答统一使用「AI 农业问答」窗口。 |

旧的 `/api/assistant/connection` 配置端点返回 `410`，不会再保存或请求外部模型。旧数据库里的个人 API 配置不会参与问答。
