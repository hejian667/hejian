# AI 农业问答助手

登录后打开侧栏「AI 农业问答」。在统一对话中输入农业问题、上传一张作物照片，或同时提交文字和照片。右侧按最近活动时间筛选本人对话，点击记录可回看照片、识别卡片和当时带入的地块数据，并继续追问。

## 农业知识库和答复来源

从导航打开「农业知识库」，按作物或农技主题查阅资料。每条资料列出适用条件、发布机构、发布日期和官方原文。知识库和搜索随项目部署，打开官方原文需要联网。

助手先检索知识库。启用云端模型时，匹配条目作为答复的优先参考。本地演示或云端调用失败时，匹配的文字问题可直接获得知识库答复。新上传照片仍走图像识别流程。回复下方列出本轮参考的官方来源，回看历史对话时也可打开这些来源。

### 离线知识库回答

登录后在聊天输入框上方的「回答方式」选择「离线知识库」，再输入作物名称和问题，例如「水稻怎样灌溉？」。系统直接检索本地条目，显示技术摘要、适用范围和参考来源，并支持结合上一轮主题继续追问。该模式不请求已配置的云端 API，也无需下载本地大模型。

未找到相关条目时会提示补充信息。离线知识库按文字检索，不识别上传的照片。照片和文字一起提交时，回答会注明未识别照片。浏览知识条目和历史记录无需互联网，点击官方原文链接需要联网。使用手机时仍需手机能连接到运行平台的电脑。

## 现场演示

1. 进入「监测总览」并选择「模拟演示模式」。
2. 打开助手，点击「带入当前地块」。在「地块设置」补充作物类型和区域，选择「水肥管理」或输入自己的问题。
3. 新建对话，选择「试用番茄叶片样例」并发送。卡片展示疑似病名、照片发病程度、示例置信度、农业防治、化学防治和注意事项。
4. 输入「怎样预防复发，距离采收多久可以用药？」查看基于该示例的续问。通过右侧历史筛选、重新打开对话并点击缩略图。 [照片来源与许可](image-attribution.md) · [样例用药登记标签](https://www.icama.cn/BasicdataSystem/pesticideRegistration/tagview.do?pdno=PD20080506)

默认 `demo` 模式可查阅匹配的知识库条目，并提供水肥、气象及病虫害巡查的其他示例回复。内置照片显示固定演示诊断及置信度。自行上传的照片可保存和回看，开启 `cloud` 后由模型识别。两个助手模式均支持手动录入、硬件采集及模拟采样。识别中的置信度是模型估计，发病程度针对照片可见范围。

「带入当前地块」使用监测页的当前模式和设备。硬件掉线时自动带入并标记模拟采样。手动来源支持直接输入或读取最近一次手动预测。也可从任一预测结果点击「带入农业问答」，复用该条已保存的参数。ESP32 未上报降雨量时可补填生育期累计降雨量。预测候选作物单独显示，地块当前作物可再确认。

## 接入自选的云端模型

### 在聊天页面配置

登录后展开消息输入框下方的「API 接入」。选择接口协议，填写公网 HTTPS 根地址或完整端点、图文模型 ID 及认证信息。常见接口可使用「按协议自动选择」。服务商要求特定请求头时，选择「自定义请求头」，并填写头名称。

「测试连接」发送一条独立文字请求并显示结果。点击「保存并启用」后，下次发送的文字和图片使用该账户的配置，刷新或重新登录后可继续使用。「恢复平台默认」移除个人配置，并重新使用平台部署时的助手模式。

「高级参数」可设置输出 Token 上限、Chat Completions 的系统指令角色及额外 JSON 请求头和参数。已保存的密钥和扩展参数加密存储，界面只显示保存状态。同一地址和认证配置下，留空可沿用之前的值，填 `{}` 可清除附加请求头或参数。

### 配置平台默认模型

1. 在服务商控制台选择支持图片输入、文本输出的模型，记下准确的模型 ID、图文 API 地址和接口协议，并为该项目签发 API Key。第三方推理服务或开源模型的托管 API 如果提供 OpenAI 兼容的 `/chat/completions`，可选择 `openai_chat`。图片通过请求直接传输，所选端点须支持 Base64 图片输入。 [OpenRouter 图文接口](https://openrouter.ai/docs/guides/overview/multimodal/image-understanding) · [Hugging Face Inference Providers 图文接口](https://huggingface.co/docs/inference-providers/tasks/chat-completion)
2. 使用免费额度时，在服务商控制台核对模型和地区资格、剩余额度、限流、有效期和超额后的计费规则。按服务商提供的选项设置用完即停或消费上限。 [OpenRouter 免费使用限制](https://openrouter.ai/docs/api/reference/limits) · [Gemini 免费层及计费](https://aistudio.google.com/docs/billing) · [Hugging Face 推理额度](https://huggingface.co/docs/inference-providers/pricing) · [百炼免费额度](https://help.aliyun.com/zh/model-studio/new-free-quota)
3. 在项目根目录创建或编辑 UTF-8 编码的 `.env.local`。按以下示例填写助手配置，保留文件里已有的数据库和设备配置。本地演示部署只需复制所需的 `AGRI_ASSISTANT_` 配置。

```dotenv
AGRI_ASSISTANT_MODE=cloud
AGRI_ASSISTANT_PROTOCOL=openai_chat
AGRI_ASSISTANT_BASE_URL=https://openrouter.ai/api/v1
AGRI_ASSISTANT_MODEL=REPLACE_WITH_VISION_MODEL_ID
AGRI_ASSISTANT_AUTH=auto
AGRI_ASSISTANT_API_KEY=REPLACE_WITH_PROVIDER_API_KEY
AGRI_ASSISTANT_TIMEOUT_SECONDS=35
```

4. 将示例地址和占位值换成所选服务的实际配置。保存后停止原 FastAPI 进程，再用现有启动命令或桌面快捷方式启动。快捷方式会复用正在运行的后端。打开助手，先发送一条文字问题，再发送番茄叶片样例并追问。`GET /api/assistant/status` 显示 `cloud` 代表启动配置齐全，可用性以实际收到云端回复为准。

### 协议和地址

| `AGRI_ASSISTANT_PROTOCOL` | 协议 | `BASE_URL` 示例 | 后端追加的路径 | `auto` 认证 |
| --- | --- | --- | --- | --- |
| `openai_chat` | OpenAI 兼容 Chat Completions | `https://openrouter.ai/api/v1` | `/chat/completions` | `Authorization: Bearer …` |
| `openai_responses` | OpenAI 兼容 Responses | `https://api.openai.com/v1` | `/responses` | `Authorization: Bearer …` |
| `anthropic` | Anthropic 兼容 Messages | `https://api.anthropic.com/v1` | `/messages` | `x-api-key` |
| `gemini` | Gemini `generateContent` | `https://generativelanguage.googleapis.com/v1beta` | `/models/模型ID:generateContent` | `x-goog-api-key` |
| `gemini_interactions` | Gemini Interactions | `https://generativelanguage.googleapis.com/v1beta` | `/interactions` | `x-goog-api-key` |
| `ollama` | Ollama 兼容 Chat | `https://ollama.com` | `/api/chat` | `Authorization: Bearer …` |

[OpenRouter 快速接入](https://openrouter.ai/docs/quickstart) · [OpenAI 图文接口](https://developers.openai.com/api/docs/guides/images-vision) · [Anthropic 图文接口](https://platform.claude.com/docs/en/build-with-claude/vision) · [Gemini generateContent](https://aistudio.google.com/api-reference/generate-content) · [Gemini Interactions](https://aistudio.google.com/docs/get-started) · [Ollama 云端](https://docs.ollama.com/cloud)

使用自定义网关路径或需要 `api-version` 等查询参数时，填完整的 `AGRI_ASSISTANT_ENDPOINT`，该设置优先于 `BASE_URL`。查询参数用于非密钥选项。平台默认配置在 FastAPI 启动时加载，应用于未启用个人 API 的账户。

| 参数 | 含义 |
| --- | --- |
| `AGRI_ASSISTANT_MODE` | `demo` 本地演示，`cloud` 请求所配的云端服务。 |
| `AGRI_ASSISTANT_PROTOCOL` | 默认 `openai_chat`，取值见上表。 |
| `AGRI_ASSISTANT_BASE_URL` / `AGRI_ASSISTANT_ENDPOINT` | HTTPS 接口根地址或完整端点。 |
| `AGRI_ASSISTANT_MODEL` | 所选接口的图文模型 ID，或服务商要求的部署名。 |
| `AGRI_ASSISTANT_AUTH` / `AGRI_ASSISTANT_API_KEY` | `auto` 采用协议默认认证，`bearer` 发送 Bearer Token，`header` 发送到指定头。公开端点可设为 `none`。 |
| `AGRI_ASSISTANT_KEY_HEADER` | `header` 认证时的密钥请求头名称，例如 `api-key` 或 `X-API-Key`。 |
| `AGRI_ASSISTANT_EXTRA_HEADERS` | 附加请求头的 JSON 对象，例如 `'{"X-Project-ID":"student-demo"}'`。可配置协议版本头，显式认证设置优先生效。 |
| `AGRI_ASSISTANT_EXTRA_BODY` | 按服务商文档设置的请求体扩展，格式为 JSON 对象。协议适配层负责模型、会话内容与流式设置。 |
| `AGRI_ASSISTANT_SYSTEM_ROLE` | Chat Completions 的系统指令角色，支持 `system`（默认）和 `developer`。 |
| `AGRI_ASSISTANT_MAX_TOKENS` | 默认输出上限 1600，按所选协议转换成相应的请求字段。 |
| `AGRI_ASSISTANT_TIMEOUT_SECONDS` | 默认 35 秒，支持 5 至 60 秒。连接超时为 5 秒。 |
| `AGRI_ASSISTANT_CONNECTION_KEY` | 个人 API 配置的可选 Fernet 密钥。首次保存个人配置时，未设置则在运行数据目录生成 `assistant-connection.key`。迁移数据时保留加密密钥。共享同一数据库的多个后端实例应使用同一固定密钥。 |

例如，使用要求 `api-key` 请求头的网关时可配置下列参数。需要 `max_completion_tokens` 的 Chat Completions 服务可添加最后一行。

```dotenv
AGRI_ASSISTANT_ENDPOINT=https://inference.example.com/deployments/vision/chat/completions?api-version=YOUR_VERSION
AGRI_ASSISTANT_AUTH=header
AGRI_ASSISTANT_KEY_HEADER=api-key
AGRI_ASSISTANT_EXTRA_BODY='{"max_completion_tokens":2200}'
```

### 迁移已有配置与处理失败

已有百炼配置可继续使用 `openai_chat` 和 `auto`。保留原有 `API_KEY`，明确填写 `BASE_URL` 及 `MODEL`。如果此前使用了旧版默认值，可从百炼控制台核对原来的工作空间地址和模型 ID 后补填。旧版的 `response_format` 或 `enable_thinking` 可按模型文档通过 `EXTRA_BODY` 指定。 [百炼接入地址](https://help.aliyun.com/zh/model-studio/base-url) · [百炼视觉模型](https://help.aliyun.com/zh/model-studio/vision)

连接故障或适合短时间重试的云端错误最多重试一次。文字问题匹配知识库时，云端调用失败后可直接使用本地条目。其他调用或诊断解析失败时，助手保存本轮问题和照片，并提示检查配置或额度。若图片失败且文字正常，请核对模型的图文能力、Base64 支持和输出长度。答辩现场可设置 `AGRI_ASSISTANT_MODE=demo` 并重启，继续用内置样例展示。助手模式独立于大屏的硬件和模拟采样开关。

## 平台接口调用

FastAPI 的 `/docs` 提供参数定义及响应结构。图文发送使用 JSON，回复沿用 `{ "code": 0, "message": "成功", "data": ... }`。以下 PowerShell 示例使用平台已有账号登录，并复用会话 Cookie。

```powershell
$platform = "http://127.0.0.1:8000/api"
$credential = Get-Credential -Message "输入平台登录邮箱和密码"
$auth = @{
    email = $credential.UserName
    password = $credential.GetNetworkCredential().Password
} | ConvertTo-Json
$null = Invoke-RestMethod "$platform/auth/login" -Method Post `
    -ContentType "application/json" -Body $auth -SessionVariable platformSession

$body = @{
    text = "结合当前土壤和气象参数，如何安排水肥？"
    field_context = @{
        source = "manual"
        crop = "番茄"
        region = "山东潍坊"
        values = @{ temperature = 28; humidity = 71; ph = 6.4; nitrogen = 92; phosphorus = 48; potassium = 160 }
    }
} | ConvertTo-Json -Depth 6
$first = Invoke-RestMethod "$platform/assistant/turns" -Method Post `
    -WebSession $platformSession -ContentType "application/json; charset=utf-8" `
    -Body ([Text.Encoding]::UTF8.GetBytes($body))

$followUp = @{
    conversation_id = $first.data.conversation.id
    text = "请识别新附上的番茄叶片照片。"
    sample_image = $true
} | ConvertTo-Json
$second = Invoke-RestMethod "$platform/assistant/turns" -Method Post `
    -WebSession $platformSession -ContentType "application/json; charset=utf-8" `
    -Body ([Text.Encoding]::UTF8.GetBytes($followUp))

Invoke-RestMethod "$platform/assistant/conversations/$($first.data.conversation.id)" -WebSession $platformSession
```

自行上传照片时，用 `image_base64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($photoAbsolutePath))` 替换 `sample_image`。每条消息可提交一张 JPG、PNG 或 WebP 静态照片，最大 5 MB、1,200 万像素。后端将图片规范为 JPEG 并清除 EXIF，再写入当前账户的历史。云端模式将本轮问题、照片与相关上下文发给模型。平台登录密码和会话凭证留在本地服务。

| 接口 | 用途 |
| --- | --- |
| `GET /api/knowledge` | 浏览公开的知识库。传入 `q` 可搜索相关条目，每条包含适用条件和官方来源。 |
| `GET /api/assistant/status` | 当前助手模式与模型。 |
| `GET / PUT / DELETE /api/assistant/connection` | 读取、保存或移除当前账号的 API 配置。读取和保存响应只返回密钥的保存状态。 |
| `POST /api/assistant/connection/test` | 用提交的配置发送一条独立的文字测试，返回成功状态或连接问题。 |
| `GET /api/assistant/field` | 使用 `source=manual\|hardware\|simulated\|auto` 加载地块。`auto` 优先读硬件。接受 `device` 或所属账号的 `prediction_id`。 |
| `POST /api/assistant/turns` | 发送文字、照片和可选地块快照。传 `conversation_id` 可续问。 |
| `GET /api/assistant/conversations` | 本人对话列表，支持 `start`、`end`（含时区，左闭右开）及 `page`、`limit`。 |
| `GET /api/assistant/conversations/{id}` | 本人对话详情，包含所有轮次和受保护的照片引用。 |
| `GET /api/assistant/conversations/{id}/photos/{number}` | 读取同一账户下的归档照片。 |

## 提示词与响应

[提示词模板](../backend/app/assistant_prompts.py)包含 `AGRICULTURE_SYSTEM` 与 `IMAGE_DIAGNOSIS`。前者限定农业生产领域、要求注明地块参数来源并给出行动建议。后者要求基于可见症状输出结构化诊断。用户输入、地块快照和照片通过用户消息传递。

后端根据所配协议编码 JPEG 和文字，并解析回复。文本问答同时接受普通文本和 JSON。照片识别要求符合下方结构的 JSON，以便渲染诊断卡片。模型原生的结构化输出参数可按需在 `AGRI_ASSISTANT_EXTRA_BODY` 内设置。续问从平台历史带入近期对话与相关地块、照片，每段对话最多 100 轮，所有轮次均可回看。 [协议适配代码](../backend/app/assistant_protocols.py)

```json
{
  "text": "根据叶片照片，疑似番茄早疫病。建议补查下部叶片。",
  "diagnosis": {
    "suspect": "番茄早疫病",
    "severity": "轻度",
    "confidence": 0.86,
    "evidence": "叶面可见褐斑及周围黄晕。",
    "agricultural_control": ["晴天清理少量病叶，采用滴灌并改善通风。"],
    "chemical_control": ["确认病害后按当地登记作物、防治对象和标签选择方案。"],
    "precautions": ["查阅产品标签的安全间隔期，并使用所需防护用品。"]
  }
}
```

纯文本问答和追问的 `diagnosis` 为 `null`。回复的 `sources` 由服务端根据本轮检索资料附加，每项包含标题、发布机构、发布日期及原文链接。本地知识库直接回答时，回复的 `mode` 为 `knowledge`。照片不足以辨识时，卡片显示无法判断以及需要补拍的内容。配方、剂量和停药至采收时间以实际登记标签为准。
