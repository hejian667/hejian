# 禾见｜智慧农业预测平台

面向中国大学生计算机设计大赛的农业监测与预测平台。首页展示 MQTT 设备采样，支持 ESP32 和独立虚拟设备。

![山地梯田实景摄影。图片来源 Pexels，源照片编号 6713735](frontend/public/terraces.jpg)

> 梯田摄影由 Pexels 摄影师 Quang Nguyen Vinh 提供，照片编号为 `6713735`。图片和中文界面资源随项目部署，界面时间采用东八区。详见 [图片来源和许可说明](docs/image-attribution.md)。

## 功能

- **农业监测大屏** 通过 WebSocket 展示 MQTT 设备上报的六项指标、环境趋势、氮磷钾雷达图、设备在线统计和异常告警，支持全屏答辩。
- **多地块与温室** 工作台统一切换地块，按地块查看实时监测、告警统计、预测历史和导出记录。地块可绑定 ESP32 或独立程序发布的虚拟设备。
- **两种预测数据来源** 支持手动录入和读取指定 MQTT 设备的最新有效采样。作物推荐与产量预测各有表单和结果区。历史记录保存推理输入、建议和模型指标。
- **两类机器学习** 随机森林使用 Kaggle 七项特征推荐 22 种作物。XGBoost 对六种受支持作物估算公顷产量，使用数值标准化、作物独热编码和五折交叉验证报告 R²、RMSE。
- **全周期种植方案** 为首选作物匹配本地知识库，结合本次田间参数给出播栽窗口、分阶段肥水管理、病虫害预防和采收建议。知识库覆盖 26 种作物，支持历史回看和 TXT 下载。
- **农业知识库** 按作物和农技主题查找资料。条目汇编自官方农技指导，列出适用条件、发布机构、发布日期和原文链接。
- **AI 农业问答助手** 自动结合本地中文小模型、农业知识库和地块资料回答，列出参考来源。支持叶片本地识别、连续追问和账户内图文历史，全程不调用外部模型 API。 [本地农业问答指南](docs/agricultural-assistant.md)
- **账户与记录** 管理员初始化账号、管理员创建用户、启停账号、重置密码和操作审计；普通用户登录后查看记录并编辑昵称。
- **设备通信** ESP32 或独立 MQTT 模拟器 + EMQX/MQTT QoS 1 + InfluxDB 2.x。
- **预置模型** 推荐模型已用 2,200 条公开样本训练并随项目提供。随项目提供的产量模型使用 4,320 条合成样本，仅供演示；训练脚本支持导入匹配的田间实测 CSV。

## 界面截图和结构

| 工作区 | 用途 |
| --- | --- |
| 监测总览 | 查看采样来源、六项指标、环境趋势、养分雷达图、设备统计和告警。 |
| 智能预测 | 手动填写或读取采样，查看作物推荐、单位面积产量、种植建议和参数雷达图。 |
| AI 农业问答 | 问答、照片识别、地块参数带入和图文对话回看。 |
| 农业知识库 | 按作物和主题搜索，查看技术要点、适用条件和官方原文。 |
| 预测记录 | 随当前地块切换，支持按预测日期、类型和来源筛选，查看详情、删除和导出。 |
| 用户中心 | 管理个人账户，跨地块查看本人或当前访客会话的预测记录，支持按地块筛选与导出。 |

前端采用 Vue 3、Vue Router、Element Plus、ECharts 6 和 Vite。后端通过 FastAPI 统一 API。访客身份由浏览器 HttpOnly Cookie 管理。生产部署建议反向代理 HTTPS 并设置 `AGRI_COOKIE_SECURE=true`。

### 多地块与温室管理

1. 在工作台顶部打开「地块管理」，新建或编辑露天地块和温室。访客可管理本会话的预测记录，获管理员创建账号后首次登录，会把当前访客地块和预测一并迁入账户。
2. 登录后可将 `AGRI_DEVICES` 中的 ESP32 或 `AGRI_SIMULATOR_DEVICES` 中的虚拟设备绑定到地块。每台设备只能同时绑定一个地块。设备离线或读数过期时，大屏显示等待上报状态。
3. 从「当前地块」切换到目标地块。大屏刷新实时趋势、设备状态与告警。预测归档到所选地块，侧栏「预测记录」跟随地块，「用户中心」可切换到「全部地块」或按单个地块筛选。
4. 删除会释放绑定设备，并保留预测、采样和告警。删除的地块可在用户中心用于筛选历史预测，也可通过该地块 ID 查询历史时序和告警。

后端启动时会为已有 MySQL 或 SQLite 预测表增加 `plot_id`，并将旧预测归入原账户或原访客会话的示范地块。设备绑定后的采样及告警按采样时的绑定关系归档。绑定前的时序和告警仍可使用 `device` 参数查询。

### 大屏答辩操作

1. 进入「监测总览」，选择一个已绑定地块或未分组设备。虚拟设备会在设备名称旁明确标注，数据通过 MQTT 接入并和 ESP32 使用同一监测链路。
2. 切换 1、6、24 小时观察温度、湿度和 pH 趋势。氮磷钾雷达图采用统一的 mg/kg 量程。点击「全屏大屏」隐藏导航，便于投屏。

### 预测页面操作

1. 在「智能预测」页选择「作物推荐」或「产量预测」。手动模式可填写当前表单的全部参数。
2. 切换到已绑定设备的地块并点击「读取最新设备数据」。采样值带入后显示设备编号和采样时间。设备未上传生育期累计降雨量时手动补填。估产还需选择作物并填写农药有效成分用量，未用药填 `0`。
3. 点击「改为手动录入」保留表单值并允许继续编辑。
4. 点击「推荐作物」或「预测产量」。结果区显示模型输出、种植优化建议和对应参数雷达图。雷达图各轴独立缩放，标签保留实测或录入数值及单位。

### 查看和导出全周期种植方案

在「智能预测 → 作物推荐」读取设备采样或手动填写七项参数，再点击「推荐作物」。点击结果区的「查看种植方案」按钮跳到方案，切换阶段查看施肥次数、单次纯 N/P₂O₅/K₂O 参考用量、灌溉巡查与补灌条件、病虫害高发阶段和预防措施。展开「本次参数与管理调整」可查看本次输入如何影响建议。「导出方案 TXT」包含所有阶段、输入快照和参考资料。也可在新生成的推荐记录详情中再次导出。

种植方案模板随 FastAPI 部署，生成方案无需联网、硬件或外部模型服务。播种与定植月份、肥料量和巡查频次均对应模板所列栽培情景。多年生作物以定植窗口和所列树龄的生产周期为基准。下田执行时按当地农时、测土结果和根区实测墒情核定操作。

### 查阅农业知识库

从导航打开「农业知识库」，输入作物名或主题，例如「水稻」「灌溉」或「测土配方」。条目展示技术要点和适用条件，可点开官方原文核对区域、生育期和技术细节。条目随项目部署，可在局域网内浏览和搜索。打开官方原文需要互联网连接。

登录后也可在「AI 农业问答」里提问。助手先检索相关条目，命中时在回复下列出官方参考来源，来源随对话保存，便于回看。

### 农业助手答辩操作

登录后打开侧栏「AI 农业问答」，带入当前采样或在「地块设置」选用手动参数，直接提问。助手自动检索本机农业知识库，由本地小模型组织回答。单独查阅条目请打开侧栏「农业知识库」。

点「试用番茄叶片样例」并发送，叶片模型就绪时可查看 Top-3 和 Grad-CAM 关注区域，再追问「如何预防复发？」。若缺少叶片权重，内置样例按原始标注查资料，用户上传的照片仅存档，助手会提示补充文字描述。右侧「历史对话」可按北京时间筛选并回看照片、识别结果和资料来源。

### 查看和导出预测记录

打开「用户中心」即可分页查看本账号的历史预测，访客可查看本次浏览器会话的记录。开始和结束日期均按北京时间包含所选当天，可与地块、预测类型、数据来源组合筛选。点击「查看详情」可复查当时的参数、结果和雷达图，或导出、确认删除该记录。

「导出筛选结果」包含符合条件的所有分页。「导出全部记录」包含当前账号或访客会话的全部记录。CSV 以 UTF-8 编码，包含输入参数、预测结果、种植建议和模型版本。

## 最快本机启动

### Windows 安装和启动

- Python 3.11 或更高版本。本机已验证 Python 3.14。
- Node.js 20.19–20.x 或 22.12 及以上版本。
- 本地开发使用 SQLite 和预置模型。

完整依赖清单见[运行环境要求](docs/environment-requirements.md)。新电脑的 Windows 安装步骤见[本地环境配置教程](docs/windows-local-environment-setup.md)。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-platform.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-platform.ps1
```

从旧电脑复制项目时，给安装命令加 `-RebuildPython`。安装脚本会把旧 `.venv` 备份到 `.runtime`，再在当前路径重建。若要指定某个 Python，给安装命令加 `-Python "D:\Python\python.exe"`。日常使用只需运行启动脚本，它会打开浏览器。`-NoBrowser` 会打印实际访问地址。

桌面上有「关闭禾见智慧农业预测平台」快捷方式，可关闭由项目启动的平台和本机遥测服务。也可运行 `scripts\stop-platform.ps1`。本机原先已运行的服务会保留。

监测页支持 MQTT 硬件读数和 ESP32 BLE 实时读数。零配置启动时会显示等待设备上报状态，不会填入生成的传感器读数。需要演示平台数据链路时，可按下方说明运行独立 MQTT 模拟器。FastAPI OpenAPI 文档位于 `/docs`。

### Windows 本地硬件演示

本机离线演示可在平台电脑上运行 Mosquitto 与 InfluxDB 2，让 ESP32 和后端连接同一局域网中的 MQTT broker。后端使用 `127.0.0.1:8086` 上的本地 InfluxDB 2。将电脑的局域网地址分别填入被 Git 忽略的 `.env.local` 中的 `AGRI_MQTT_HOST`，以及 `firmware/include/secrets.h` 中的 `MQTT_HOST`。本地 Mosquitto 使用 `1883` 端口，在 `.env.local` 中设置 `AGRI_MQTT_PORT=1883`、`AGRI_MQTT_TLS=false`，在 `secrets.h` 中设置 `MQTT_PORT 1883`、`MQTT_TLS_ENABLED 0`。设备和后端使用不同的 MQTT 账号与密码。固件默认使用 MQTT 主机作为局域网时间服务器。若 NTP 服务运行在另一台设备，可在 `secrets.h` 中单独设置 `NTP_SERVER_1`。

Mosquitto Windows 服务需监听 `127.0.0.1:1883` 和电脑的局域网 IPv4 地址，并配置 `allow_anonymous false` 与密码文件。配置脚本会检查这些前置条件。建议在路由器中为电脑保留固定局域网地址。

首次设置 MQTT 和 Windows Time 局域网服务时，在管理员 PowerShell 中输入电脑 IPv4 地址和局域网 CIDR，再运行配置脚本：

```powershell
$brokerAddress = Read-Host "电脑的局域网 IPv4 地址"
$lanRange = Read-Host "局域网 CIDR"
.\scripts\configure-local-lan-services.ps1 -BrokerAddress $brokerAddress -LanRange $lanRange
```

之后启动平台。启动脚本会按 `.env.local` 自动启动项目管理的本机 InfluxDB 和 Mosquitto：

```powershell
.\scripts\start-platform.ps1
```

首次初始化 InfluxDB 时，单独运行 `.\scripts\start-local-influxdb.ps1`，访问 `http://127.0.0.1:8086` 完成设置，并把生成的 Token 写入被 Git 忽略的 `.env.local`。本机 InfluxDB 数据保存在 `.runtime\influxdb`。Mosquitto 密码文件和运行数据保存在安装目录下的 `local-data` 文件夹。本地连接信息只写入被 Git 忽略的 `.env.local` 和 `firmware/include/secrets.h`。运行 `.\scripts\stop-platform.ps1` 会先关闭后端，再停止由禾见启动的本机服务。修改固件连接设置后，需要重新编译并上传 ESP32。

### 管理员初始化与账号管理

首次启动前，在 `.env.local` 中设置 `AGRI_ADMIN_EMAIL` 和至少 12 位的 `AGRI_ADMIN_PASSWORD`。服务首次连接数据库时创建唯一管理员账号。管理员密码只用于首次创建，不会在每次启动时重置。创建成功后可从配置中移除密码，只保留管理员邮箱。若数据库已有账号，可只设置该账号的邮箱，将其提升为管理员。后续更换管理员时，将邮箱改为另一位现有用户，重启后旧管理员会降为普通用户。

用户中心中的管理员可以分页搜索用户、创建账号、启用或停用账号、重置密码并查看操作记录。停用账号或重置密码会立即撤销该用户的登录会话。普通用户不能自行注册、删除账号或管理其他账号，只能编辑昵称和退出当前会话。账号停用会保留历史记录；系统不提供用户账号物理删除操作。

管理员创建账号时设置至少 12 位的初始密码，并通过组织认可的安全渠道交付给用户。账号与审计数据保存在业务数据库中，请限制数据库访问并保护 `.env.local`。

详细权限、生命周期、迁移和后续企业身份能力见[账号管理方案](docs/account-management.md)。

### 手机浏览器访问

前端页面会根据屏幕宽度切换为手机布局，手机浏览器即可使用，无需安装小程序。将手机和电脑连接到同一个 Wi-Fi，在项目根目录启动可供局域网访问的服务：

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

在电脑上运行 `ipconfig`，找到当前 Wi-Fi 适配器的 IPv4 地址，然后在手机浏览器打开 `http://电脑的IPv4地址:8000`。例如电脑地址为 `192.168.1.26` 时，打开 `http://192.168.1.26:8000`。若电脑防火墙阻止连接，允许 Python 在专用网络接收连接。默认启动脚本仅供本机访问，不适用于手机直连。正式部署请使用 HTTPS 域名和反向代理。

使用手机访问服务后，可运行 `scripts\stop-platform.ps1` 或点击桌面的关闭快捷方式停止它。电脑和手机会同时断开平台连接。

### 本地数据和开发模式

SQLite 默认存放在 `backend/.data/hejian.db`。换机时先关闭旧电脑上的服务，再复制整个 `backend/.data` 目录，以带上历史记录和本地生成的个人 API 加密密钥。若使用 `.env.local`，也需复制该文件并检查其中的绝对路径。模型、运行目录和 MQTT CA 证书的相对路径均以项目根目录为基准。

本机运行 MySQL 时，可先使用 [deploy/mysql/init.sql](deploy/mysql/init.sql) 建库，再在 `.env.local` 填写 `AGRI_DATABASE_URL=mysql+pymysql://用户名:密码@127.0.0.1:3306/hejian?charset=utf8mb4` 并重启后端。应用会自动创建数据表。

```powershell
# 终端一启动后端，按 Ctrl+C 停止
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# 终端二启动 Vite。若后端用了其他端口，请填实际地址。
$env:HEJIAN_API_PROXY_TARGET = 'http://127.0.0.1:8000'
npm.cmd run dev --prefix frontend
```

Vite 会转发 `/api` 的 HTTP 请求和 WebSocket 连接，后端默认地址为 `http://127.0.0.1:8000`。

## 硬件数据链路

```mermaid
flowchart LR
  A[DHT22 空气温湿度] --> ESP32
  B[RS485 土壤探头 pH 与 NPK 相关寄存器] --> ESP32
  ESP32 -->|Wi-Fi / MQTT QoS 1| C[EMQX]
  ESP32 -->|BLE GATT| L[附近浏览器或小程序]
  S[独立 MQTT 虚拟设备程序] -->|专属设备主题 / QoS 1| C
  C -->|设备专属遥测主题| D[FastAPI 校验和订阅]
  D -->|通过校验| E[InfluxDB 2.x 时序数据]
  E -->|已写入的采样| F[采样快照与阈值告警]
  F -->|WebSocket 或 HTTP| G[Vue 3 大屏与预测]
  G --> H[随机森林作物推荐]
  G --> I[XGBoost 亩产换算]
  H --> J[MySQL 或本地 SQLite 记录]
  I --> J
```

当前 ESP32 硬件型号、接线与 BLE 读取步骤见 [硬件接线与联调](docs/hardware_wiring_and_firmware_plan.md)。

**通信格式**  
设备须连接使用 TLS/用户名密码保护的 MQTT 服务，使用至少一次交付和固定主题发送以下消息。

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
    "potassium": 158
  }
}
```

订阅主题为 `hejian/devices/{设备编号}/telemetry`。接收端将带时区的时间戳统一转换为 UTC，并校验设备白名单、主题与设备编号的一致性。温度、湿度和 pH 必须有效，尚未标定的氮、磷、钾可以省略；填写时量程为 0–1999 mg/kg。缺少 NPK 的采样可显示并入库，涉及完整特征的预测仍要求有效 NPK。带雨量计的设备可在 `values` 中增加非负数值 `rainfall`（mm）。超前超过 30 秒或延迟超过七天的消息会被丢弃。七天内的合法历史样本可入库，实时硬件展示默认要求采样距当前时间不超过 90 秒。

### 实时推送与告警

`/api/monitor/stream?mode=hardware&device=esp32-01&hours=6` 建立 WebSocket 后立即发送监测快照。每次选中的设备有新的有效采样写入时，服务推送最新指标、最近五条记录、聚合趋势和当前告警。`hours` 支持 `1`、`6` 和 `24`。大屏在 WebSocket 中断时临时轮询 HTTP 接口并重连，设备离线时显示等待上报状态。

| `mode` | 行为 |
| --- | --- |
| `hardware` | 查询指定设备及其 InfluxDB 历史。禾见前端使用此模式，设备离线时保留空状态。 |
| `auto` | 兼容旧 API 调用。硬件采样不可用时可能返回服务端生成的历史演示数据。 |
| `simulated` | 兼容旧 API 调用，返回服务端生成的数据。禾见前端不使用此模式。 |

快照中 `mode` 表示当前实际来源，`fallback_reason` 标记自动切换的原因。`alerts` 随采样推送，每条包含指标键 `metric`、超限方向 `direction`（`high` 或 `low`）、实测值 `value` 和触发阈值 `limit`。指标回到阈值区间后，下一条采样会清除该指标的告警。

快照中的 `devices` 列出设备编号 `device_id`、在线状态 `online` 和最近采样时间 `last_sampled_at`。设备在线按 MQTT 订阅状态和有效采样时间判定。独立程序发布的数据使用单独登记的虚拟设备 ID，前端会把这类读数标为虚拟设备采集。

演示阈值为温度 10–35 ℃、湿度 40–90 %RH、pH 5.5–7.5、氮 40–160 mg/kg、磷 15–90 mg/kg、钾 70–260 mg/kg。可在 `.env.local` 用 JSON 覆盖指定指标，例如 `AGRI_ALERT_THRESHOLDS='{"temperature":[12,33],"ph":[5.8,7.2]}'`。阈值和采样量程分别用于现场告警和数据校验，超出告警阈值但仍在采样量程内的硬件读数会正常入库。

### ESP32 接线

| 硬件 | ESP32 |
| --- | --- |
| DHT22 DATA | GPIO 18 |
| DHT22 VCC / GND | 3V3 / GND |
| 模拟 pH 调理模块 AO（输入需满足 ESP32 电压范围） | GPIO 34（ADC1） |
| RS485 收发器 RO / DI（ESP32 侧为 3.3 V 逻辑） | GPIO 16 / GPIO 17 |
| 收发器 DE / `/RE` 短接 | GPIO 4 |
| NPK 探头 A / B | 收发器 A / B |

**电气安全** 使用适配实际探头供电要求的 RS485 收发器、隔离电源和必要防护。勿将 5 V TTL 输出直接接入 ESP32 GPIO。

Windows 上可在项目目录中为 PlatformIO 创建独立的 Python 环境。以下命令在项目根目录运行，已安装的环境可直接用于后续编译。

```powershell
python -m venv .runtime\firmware-venv
.\.runtime\firmware-venv\Scripts\python.exe -m pip install platformio==6.2.0
```

```powershell
$env:PLATFORMIO_CORE_DIR = Join-Path (Get-Location) '.runtime\platformio'
$pio = '.\.runtime\firmware-venv\Scripts\platformio.exe'

# 首次配置时生成私有配置，再填写 Wi-Fi 和 EMQX 参数
if (-not (Test-Path firmware\include\secrets.h)) {
    Copy-Item firmware\include\secrets.example.h firmware\include\secrets.h
}
& $pio run -d firmware -e esp32dev
& $pio run -d firmware -e esp32dev -t upload
& $pio device monitor -d firmware -b 115200
```

根据 NPK 探头手册设置供电、从站地址、波特率、功能码、寄存器和换算比例。将 pH 探头分别放入两种已知 pH 的缓冲液，记录 ESP32 ADC 输入端的毫伏值，再填写两点校准配置并启用。引脚、校准值、Modbus 参数和上报周期见 [firmware/include/hardware_config.h](firmware/include/hardware_config.h)。

## 完整部署

准备 Python 3.12、Node.js 20.19+、Docker Engine，以及可供 ESP32 和后端访问的 TLS 域名。Compose 锁定 EMQX Enterprise 6.3.3，于 2026 年 11 月 11 日发布。EMQX 5.9 起采用 BSL 1.1 许可，获得附加授权的学术机构及非营利组织可在许可允许的非商业用途范围内使用。参赛机构的具体许可条件请查阅 [EMQX Enterprise 6.3.3 发布说明](https://docs.emqx.com/en/emqx/latest/release-notes/changes-ee-v6.html)、[EMQX 许可 FAQ](https://www.emqx.com/zh/content/license-faq) 和 [Docker 安装指南](https://docs.emqx.com/en/emqx/latest/get-started/deploy/install-docker.html)。独立虚拟设备程序经 MQTT 接入，需要 EMQX 或兼容的 MQTT Broker。

```powershell
Copy-Item .env.example .env.local
# 填写唯一密码和访问令牌，并安装 MQTT 域名 TLS 证书
# 将 fullchain.pem、privkey.pem 和可信 ca.crt 放入 deploy/emqx/certs
# 修改 MQTT 域名和设备白名单
python scripts/setup_emqx.py
docker compose --env-file .env.local -f deploy/docker-compose.yml up -d --wait
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Compose 配置限制本地 MySQL 和 InfluxDB 端口，只对外提供 EMQX TLS 接口。脚本校验凭据格式、证书私钥、CA 文件和设备白名单，然后在 Git 忽略的 `.runtime/emqx` 生成设备账户和默认拒绝 ACL。`.env.local`、TLS 证书、密码及访问令牌不会提交到 Git。EMQX 将 MQTT 凭据保存在自身持久化数据卷。Bootstrap CSV 只在初次创建 EMQX 认证器时导入。修改已生效的设备密码时使用 EMQX Dashboard，修改设备白名单后重新生成 ACL 并重启 EMQX。日常更新时请保留 EMQX 数据卷。InfluxDB 初次创建组织、存储桶和令牌请参阅 [InfluxDB 部署说明](deploy/influxdb/README.md)。

Dashboard 初始用户名为 `admin`，初始密码采用 `AGRI_EMQX_DASHBOARD_PASSWORD`。生产部署通过 HTTPS 同源托管前端，并为 `/api/monitor/stream` 转发 WebSocket Upgrade 请求。按示例以单个 Uvicorn worker 运行实时中转。

### 端到端设备验收

准备好 EMQX、InfluxDB、TLS 证书并启动后端后，可运行真实 MQTT 上报、时序入库、硬件预测与历史记录的验收脚本。

```powershell
.\.venv\Scripts\python.exe backend\scripts\integration_smoke.py
```

### 独立 MQTT 虚拟设备程序

`.env.example` 默认登记了 `sim-esp32-01`。`AGRI_SIMULATOR_DEVICES` 中的设备会加入平台设备清单和 EMQX 发布 ACL。复制 `.env.example` 为 `.env.local` 后，设置可连接的 MQTT 地址、设备凭据和 TLS 证书，再运行 `scripts/setup_emqx.py` 生成账户与 ACL。

```powershell
# 持续发布周期读数，每 5 秒一条
.\.venv\Scripts\python.exe scripts\simulate_mqtt.py

# 持续发布高温读数以观察告警
.\.venv\Scripts\python.exe scripts\simulate_mqtt.py --scenario heat

# 发布 12 条常温读数后退出
.\.venv\Scripts\python.exe scripts\simulate_mqtt.py --scenario normal --count 12 --interval 2
```

程序只允许使用 `AGRI_SIMULATOR_DEVICES` 中登记的 ID，并将符合传感器消息格式的读数以 QoS 1 发布到 `hejian/devices/{device_id}/telemetry`。启动禾见平台后，在监测页选择该虚拟设备，或登录后把它绑定到地块。页面会标注「虚拟设备采集」，数值经 MQTT、后端校验和 InfluxDB 流入平台。按 `Ctrl+C` 可停止持续发布。

### 硬件 MQTT 配置

| 配置项 | 示例 | 用途 |
| --- | --- | --- |
| `AGRI_MQTT_HOST` | `mqtt.example.edu.cn` | EMQX 主机，不含协议或 URL 路径。 |
| `AGRI_MQTT_PORT` | `8883` | 生产 TLS 端口。 |
| `AGRI_MQTT_TLS` | `true` | 校验 MQTT TLS 证书。 |
| `AGRI_MQTT_USERNAME` | `hejian-backend` | 后端遥测订阅账户。 |
| `AGRI_MQTT_PASSWORD` | `使用独立随机密钥` | 后端 MQTT 密码。 |
| `AGRI_MQTT_DEVICE_USERNAME` | `hejian-esp32` | ESP32 遥测发布账户。 |
| `AGRI_MQTT_DEVICE_PASSWORD` | `使用另一个随机密钥` | ESP32 MQTT 密码。 |
| `AGRI_MQTT_CA_FILE` | `deploy/emqx/certs/ca.crt` | 服务端的可信根 CA。 |
| `AGRI_DEVICES` | `esp32-01,esp32-02` | 设备白名单。 |
| `AGRI_SIMULATOR_DEVICES` | `sim-esp32-01` | 单独显示的虚拟设备白名单，也由 MQTT 模拟器使用。 |
| `AGRI_STALE_SECONDS` | `90` | 最新硬件读数保持有效的秒数。 |
| `AGRI_INFLUX_URL` | `http://127.0.0.1:8086` | 后端可达的 InfluxDB HTTP 接口。 |
| `AGRI_INFLUX_TOKEN` | `替换为唯一访问令牌` | 后端专用写入和读取令牌。 |

将服务配置写入 `.env.local`，并在 [EMQX TLS 证书目录](deploy/emqx/certs/.gitkeep) 安装相应域名的有效证书。ESP32 TLS 根证书配置在 `firmware/include/secrets.h`。后端 MQTT 用户只允许订阅设备遥测主题，每台设备只能发布白名单中对应的主题。设备和独立模拟器共用受限的发布账户，后端和 Dashboard 使用各自账户。InfluxDB 令牌只配置在后端服务器。

## 训练数据与模型

### 作物推荐

使用 Atharva Ingle 发布在 Kaggle 的 `Crop_recommendation.csv`。本次训练使用数据作者在 Harvestify 仓库提供的同名数据副本，统一为 LF 换行后的 SHA-256 记录在分类报告中。下载后可从项目根目录复现训练。 [Kaggle 数据集](https://www.kaggle.com/datasets/atharvaingle/crop-recommendation-dataset) · [作者发布的 CSV](https://raw.githubusercontent.com/Gladiator07/Harvestify/4758c0c59b36b04883a90fdab745a560b3e31408/Data-processed/crop_recommendation.csv)

```powershell
.\.venv\Scripts\python.exe -m backend.scripts.train_crop_recommendation --csv "C:\data\Crop_recommendation.csv"
```

训练和推理共用特征顺序 `N, P, K, temperature, humidity, ph, rainfall`，标签列为 `label`。脚本用随机种子 42 分层划分出 1,760 条训练样本和 440 条测试样本，训练 200 棵树的随机森林。本次有 438 条测试样本分类正确，准确率为 **99.55%**。脚本输出并保存每一类的精确率、召回率、F1 和样本数。 [完整分类报告](backend/models/crop_recommendation_report.txt)

后端启动时加载 `backend/models/crop_recommendation.pkl`。文件用 joblib 保存 `classifier` 和包含特征顺序、数据集校验值及准确率的 `info`。`--output` 可指定新文件路径，设置 `AGRI_CROP_MODEL_PATH` 后重启即可加载。

### 产量估算

产量回归以田间实测单位面积产量为标签，每条记录对应同一地块和同一季的作物、环境、养分和用药记录。准备如下列名的 UTF-8 CSV 后，可训练并保存 XGBoost Pipeline。

```csv
crop,nitrogen,phosphorus,potassium,temperature,humidity,rainfall,pesticide_kg_ha,yield_kg_ha
rice,90,45,150,27,80,1050,0.25,7200
corn,82,52,165,24,66,650,0.22,7800
```

N/P/K 使用 mg/kg，温度使用 ℃，湿度使用 %RH。降雨量按作物生育期累计，单位为 mm。农药用量按同一生育期内的有效成分质量除以对应地块面积填报，单位为 kg/ha。未用药填写 `0`。标签 `yield_kg_ha` 为单位面积收获量，单位为 kg/ha。传感器、CSV 和手动输入应采用相同的采样及统计口径。

`crop` 可以是 `rice`、`corn`、`wheat`、`soybean`、`potato`、`rapeseed`，CSV 也接受 `maize` 作为 `corn` 的别名。训练集可包含其中部分作物，预测页面会列出实际参与训练的作物。去除完全重复的记录后至少需要 10 条，使五个验证折各有至少两条可计算 R² 的观测。CSV 中的每行应为独立观测。

```powershell
# 用田间实测数据训练并导出 backend/models/crop_yield.pkl
.\.venv\Scripts\python.exe -m backend.scripts.train_crop_yield --csv "C:\data\field_yield.csv"

# 没有实测数据时生成演示模型，指标仅反映合成数据
.\.venv\Scripts\python.exe -m backend.scripts.train_crop_yield --demo
```

训练脚本用打乱顺序的五折 `KFold`（随机种子 42）评估完整 Pipeline，每折只用该折的训练部分拟合 `StandardScaler`、`OneHotEncoder` 和 XGBoost。终端和同目录的 `_report.txt` 给出每折 R²、RMSE、平均值与标准差。评估结束后，脚本用全量数据重新拟合，并以 joblib 保存 Pipeline 与指标。随附演示模型的五折均值为 **R² 0.9912、RMSE 668.6 kg/ha**，来自 4,320 条合成样本。正式采集和划分实测数据时参照[田间产量数据准备说明](docs/field-yield-data.md)。[演示训练报告](backend/models/crop_yield_report.txt)

后端默认加载 `backend/models/crop_yield.pkl`，可用 `AGRI_YIELD_MODEL_PATH` 指定本地可信模型路径。设置 `AGRI_MODEL_CSV` 时，后端启动后使用该 CSV 重新训练的模型。`GET /api/model` 返回五折完整指标，预测响应和历史快照保存五折均值。用实测数据部署时，可再按地块和种植季做独立验证。

种植建议将输入和同一作物训练样本的第 10 至第 90 百分位范围对照，提示复核测土、灌排、环境读数和用药台账。演示模型的参考范围来自合成样本。

## API

业务 HTTP 响应和监测 WebSocket 消息统一使用 `code`、`message`、`data`。成功时 `code` 为 `0`，HTTP 状态码仍保留原有含义，例如预测创建返回 `201`。失败时 `code` 为 HTTP 状态码，参数校验错误在 `data.errors` 给出字段位置和原因。API 客户端从 `data` 读取业务字段，退出登录返回 `200` 和 `data: null`。启动后可在 `/docs` 调试接口。

```json
{
  "code": 0,
  "message": "成功",
  "data": {"items": [], "total": 0}
}
```

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 服务和 MQTT 连接状态。 |
| `GET` | `/api/knowledge` | 浏览农业知识库，传入 `q` 可搜索条目及其官方来源。 |
| `POST` | `/api/v2/rag/search` | 本地中文向量与 BM25 检索，RRF 融合后返回条目、分数和召回来源。 |
| `POST` | `/api/v2/rag/answer` | 由本机 OpenVINO Qwen 结合检索条目生成回答，模型不可用时返回检索摘要和来源。 |
| `GET` | `/api/model` | 推荐与产量模型分别返回的数据来源、版本和评估结果。 |
| `POST` | `/api/v2/explain` | 对现有 XGBoost 产量预测返回 SHAP 基线值、预测值和贡献最大的八项。 |
| `POST` | `/api/v2/optimize` | 在请求提供的参数范围内运行有界产量搜索；缺参返回 `422`，运行超过 10 秒返回 `504`。 |
| `POST` | `/api/auth/login` | 登录并接管当前访客会话的地块和记录。 |
| `POST` | `/api/auth/logout` | 注销当前浏览器会话。 |
| `GET / PATCH` | `/api/auth/me` | 查询当前账户及预测数量，或更新昵称。 |
| `GET / POST` | `/api/auth/users` | 管理员分页搜索或创建用户账号。 |
| `PATCH` | `/api/auth/users/{user_id}/status` | 管理员启用或停用用户账号。 |
| `POST` | `/api/auth/users/{user_id}/password` | 管理员重置用户密码并撤销现有会话。 |
| `GET` | `/api/auth/audit` | 管理员分页查看账号操作记录。 |
| `GET / POST` | `/api/plots` | 查看当前会话的地块及可用设备，或创建地块。 |
| `GET / PUT / DELETE` | `/api/plots/{plot_id}` | 查询、修改或删除地块。 |
| `GET` | `/api/plots/{plot_id}/stats` | 返回所选时段的采样数、触发告警的采样数及预测数。 |
| `POST` | `/api/predictions` | 联合作物推荐与产量预测，保存结果。 |
| `POST` | `/api/predictions/recommendation` | 单独运行随机森林作物推荐，保存结果。 |
| `POST` | `/api/predictions/yield` | 单独运行 XGBoost 产量预测，保存结果。 |
| `GET` | `/api/predictions?page=1&limit=10` | 分页查询当前会话记录，可用 `plot_id`、`source`、`kind`、`start` 和 `end` 组合筛选。 |
| `GET` | `/api/predictions/export` | 返回带 UTF-8 BOM 的 CSV 文件，接受相同筛选参数。传 `prediction_id` 可导出指定记录。 |
| `GET` | `/api/predictions/{prediction_id}` | 查看一条预测的输入和结果快照。 |
| `GET` | `/api/predictions/{prediction_id}/planting-plan.txt` | 下载当前会话拥有的方案快照，返回 UTF-8 TXT。 |
| `DELETE` | `/api/predictions/{prediction_id}` | 删除当前会话拥有的预测记录。 |
| `GET` | `/api/telemetry` | 按地块、模式和时段查询传感器采样。 |
| `GET` | `/api/alerts` | 按地块、模式和时段查询告警记录。 |
| `GET` | `/api/simulation?count=12` | 旧版兼容接口，前端不调用。新演示数据通过独立 MQTT 程序发布。 |
| `GET` | `/api/monitor?mode=hardware&hours=6` | 获取设备实时快照和聚合趋势。 |
| WebSocket | `/api/monitor/stream?mode=hardware&hours=6` | 推送设备快照、采样和当前告警。 |

`POST /api/v2/explain` 接收 `{"features": {...}}`，字段须完整符合产量模型现有输入 schema。SHAP 按 `FEATURE_ORDER` 和已加载 XGBoost Pipeline 计算。`POST /api/v2/optimize` 接收 `features`、`controllable` 和由调用方提供的 `bounds`，例如 `{"features":{"crop":"rice","nitrogen":90,"phosphorus":45,"potassium":150,"temperature":27,"humidity":80,"rainfall":1050,"pesticide_kg_ha":0.25},"controllable":["nitrogen","potassium"],"bounds":{"nitrogen":[60,120],"potassium":[100,200]}}`。气温、湿度、降雨等非优化字段保持请求中的值。搜索区间会限制在该作物训练样本第 10 至第 90 百分位内；当前养分值超出该范围时拒绝给出处方，避免在训练数据支持不足时外推。模型增量是预测关联，不构成田间增产保证；合成数据模型只用于演示。离线交叉验证可运行 `python scripts/evaluate_models.py`；分类与产量回归指标分开展示，结果 JSON、分类混淆矩阵和特征重要性图写入 `scripts/artifacts/`。产量回归指标明确标注为合成样本结果。

### 本地知识检索与问答

先运行 `python scripts/build_index.py`。脚本复用 `backend/app/agricultural_knowledge.py` 的原始条目，将 512 维中文向量、文档和 BM25 索引写入 `data/index/`。首次构建下载 CPU 版 `BAAI/bge-small-zh-v1.5` 到 `data/cache/fastembed/`，后续构建复用缓存；服务推理仅允许加载本地缓存。两个目录均已加入 Git 忽略规则。迁移离线演示设备时应同时携带索引和模型缓存。知识库更新后重新运行构建脚本；运行 `python scripts/evaluate_rag.py` 可检查一组本地问题的 Recall@5，报告写入 `scripts/artifacts/rag_recall.json`。

`POST /api/v2/rag/search` 接收 `{"query":"叶子发黄起黑斑","top_k":5}`。返回数组中的每项为 `id/title/content/score/source`，`source` 是 `vector`、`bm25` 或 `both`。向量和 BM25 分别最多召回 20 条，融合使用从 1 开始的排名及 `RRF k=60`；没有词项证据的 BM25 零分项不参与投票。没有 BM25 命中且向量最高余弦相似度低于 0.35 时返回空数组。`GET /api/knowledge?q=...` 使用相同检索，保留原 `code/message/data.items` 和官方来源字段；空查询仍列出全部条目。首次部署尚未构建索引时，旧接口暂用原检索，v2 搜索返回说明构建步骤的 `503`。

`POST /api/v2/rag/answer` 接收 `{"query":"叶子发黄起黑斑"}`。本机 OpenVINO GenAI 加载 `Qwen/Qwen3.5-0.8B` 的官方 INT4 导出 `OpenVINO/Qwen3.5-0.8B-int4-ov`，默认优先尝试 GPU，再回退到 CPU。模型从最多三条本地资料中选取要点，服务核对原文后返回短答和对应来源。首次使用前运行以下命令安装依赖、构建知识索引并下载模型。

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\build_index.py
.\.venv\Scripts\python.exe scripts\download_local_llm.py
```

模型与索引只在准备阶段下载或构建。运行时使用本地向量、BM25 和模型文件，不请求外部模型 API。知识库作为实时可检索资料使用，更新条目后重建索引即可，无需重新训练模型权重。`LOCAL_LLM_DEVICE` 默认为 `GPU`，也支持 `NPU`、`CPU`、`AUTO`。GPU 模式失败后回退 CPU；NPU 模式依次尝试 NPU、GPU、CPU；AUTO 依次尝试 GPU、NPU、CPU。`GET /api/assistant/status` 分开展示请求设备和首次推理后的实际设备。

验证命令为 `pytest tests/test_rag.py -v`。测试覆盖本地知识召回、模型缺失回退、旧知识接口兼容以及助手问答不访问外部网络。

### 地块接口

新建和编辑地块共用以下请求体。`kind` 支持 `field` 和 `greenhouse`。新地块须绑定 `AGRI_DEVICES` 或 `AGRI_SIMULATOR_DEVICES` 中登记的设备，设备已绑定时返回 HTTP `409`。旧版无绑定地块仍可用于查看此前保存的记录。

```json
{
  "name": "东区 1 号温室",
  "kind": "greenhouse",
  "mode": "hardware",
  "device_id": "esp32-01"
}
```

调用监测 HTTP、监测 WebSocket、历史采样、告警或助手地块接口时，可在查询参数中传入地块 `plot_id`。创建预测时在请求体传 `plot_id`。浏览器通过同源会话 Cookie 验证地块归属。

### 预测与记录

以下请求体可直接提交至 `POST /api/predictions`。独立推荐使用 `source` 和 `features`，其中 pH 为必填。独立估产要求 `crop` 和 `pesticide_kg_ha`，手动估产的 `features` 只填写温湿度、氮磷钾及降雨量。联合预测可省略 `crop`，在首选推荐受产量模型支持且已填写用药量时自动估产。

```json
{
  "source": "manual",
  "crop": "rice",
  "pesticide_kg_ha": 0.25,
  "features": {
    "nitrogen": 90,
    "phosphorus": 42,
    "potassium": 43,
    "temperature": 21,
    "humidity": 82,
    "ph": 6.5,
    "rainfall": 1050
  }
}
```

硬件预测从指定设备读取 InfluxDB 中的有效采样。指定可选的 `sampled_at` 可使用页面已填入的那条采样，格式为含时区的 ISO 8601 时间。采样过期或无法取得时返回 `409`，需重新读取设备。省略 `sampled_at` 则使用最新有效采样。现有 ESP32 需补填生育期累计降雨，设备已提供同口径雨量时可省略 `rainfall`。下例适用于联合预测和独立估产，独立推荐使用 `source`、`device_id` 及所需的 `sampled_at` 和 `rainfall`。

```json
{
  "source": "hardware",
  "device_id": "esp32-01",
  "crop": "rice",
  "rainfall": 1050,
  "pesticide_kg_ha": 0.25
}
```

产量响应包括 `yield_crop`、`yield_kg_ha`、`yield_r2_cv`、`yield_rmse_cv_kg_ha` 和 `optimization_advice`。页面同时显示 kg/ha 和 kg/亩。旧版预测记录中的服务端合成来源继续保留原标识，便于区分历史数据。

独立作物推荐和联合预测均在 `data.planting_plan` 返回首选作物的方案。`window` 给出作业方式和时间窗，`stages` 按生长阶段排序，`field_notes` 记录输入对应的管理提醒，`references` 和 `knowledge_version` 用于追溯知识库。施肥用量 `per_application` 依次为 N、P₂O₅、K₂O，单位由 `fertilizer_unit` 指定。旧记录和独立估产的 `planting_plan` 为 `null`，请求其方案文件会返回 `404`。

每次预测成功后自动追加一条历史记录。业务库单独保存 `source`。新记录使用 `manual`（手动录入）或 `hardware`（设备采集）。旧数据的 `simulated` 来源保留为历史演示数据。`kind` 可取 `combined`、`recommendation` 或 `yield`，分别对应联合预测、独立作物推荐和独立产量预测。`start`、`end` 为带时区的 ISO 8601 预测时间，区间包含起点并排除终点。列表、详情、删除和导出均按当前账号或访客会话确定归属。单条记录不存在或属于其他会话时返回 `404`。Cookie 采用 HttpOnly 和 SameSite=Lax。

### 时序与告警接口

`/api/telemetry` 和 `/api/alerts` 使用相同的查询参数。`mode=hardware` 读取归属于该地块的 InfluxDB 历史，设备离线时仍可查到已有记录。禾见前端请求此模式。旧版 API 的 `mode=auto` 和 `mode=simulated` 兼容行为仍可供旧集成使用。`/api/plots/{plot_id}/stats` 接受相同的 `mode`、`start` 和 `end`。

| 参数 | 默认值与含义 |
| --- | --- |
| `plot_id` | 传入时按有权访问的地块查询，历史包含设备换绑前归属于该地块的数据。 |
| `device` | 旧版未分组设备查询参数。省略 `plot_id` 和 `device` 时使用白名单第一台设备。 |
| `start`、`end` | 带时区的 ISO 8601 时间。默认截至当前的最近 1 小时，查询区间包含起点、排除终点，跨度最多 24 小时。 |
| `limit` | 默认 120 条，可取 1–1000 条。结果按采样时间从新到旧排列。 |

响应的 `data` 包含实际 `source`、`plot_id`、`device_id`、`fallback_reason` 和 `items`。硬件告警按触发的采样分组，每项保存时间、指标、方向、实测值和入库时的阈值。按地块查询硬件历史时，结果可以覆盖地块先后绑定的多台设备，此时 `device_id` 为空。

## 目录结构

```text
backend/app/config.py              环境配置与设备白名单
backend/app/schemas.py             统一输入模型、传感器量程与消息结构
backend/app/database.py            SQLAlchemy、MySQL 和本地 SQLite 持久化
backend/app/sessions.py            Argon2 密码与 HttpOnly 浏览器会话
backend/app/model.py               推荐与 XGBoost 产量预测
backend/app/yield_model.py         XGBoost Pipeline、五折评估和 joblib 加载
backend/app/recommendation.py      七项特征映射和随机森林模型加载
backend/app/planting_knowledge.json  26 种作物的阶段模板与参考资料
backend/app/planting_plan.py       知识库校验、参数规则与 TXT 导出
backend/app/agricultural_knowledge.json  农技条目与官方来源
backend/scripts/train_crop_recommendation.py  Kaggle 随机森林训练、评估与导出
backend/scripts/train_crop_yield.py            XGBoost 训练、评估与导出
backend/models/                   随机森林、XGBoost 演示模型和训练报告
backend/app/telemetry.py           MQTT 清洗入库、阈值判断和实时流
backend/app/api.py                 统一 JSON 响应和错误处理
backend/app/main.py                FastAPI 应用、WebSocket 和账户 API
backend/app/prediction_routes.py   独立和联合预测、历史记录列表、详情和删除
backend/app/plot_routes.py         地块管理、设备绑定与地块统计
backend/app/telemetry_routes.py    时序、告警记录及旧版兼容 API
scripts/simulate_mqtt.py           独立 MQTT 虚拟设备数据发布程序
frontend/src/pages/                监测、预测、记录、用户中心
frontend/src/components/           ECharts 时序图与预测结果
firmware/src/main.cpp              ESP32 采样、Modbus、MQTT 上报
firmware/include/secrets.example.h 网络与硬件配置示例
deploy/mysql/init.sql              MySQL 数据库初始化
deploy/docker-compose.yml          EMQX、InfluxDB、MySQL
.env.example                       生产模式环境变量示例
```

## 验证

```powershell
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
.\.venv\Scripts\python.exe -m pytest backend\tests -q
```

机器学习验证结果通过 `GET /api/model` 获取。种植方案回归测试覆盖推荐标签、干湿条件调整、三种输入来源、历史快照和 TXT 下载归属。

## 隐私和数据边界

MQTT 模拟器产生的读数用于联调和演示，应与 ESP32 实测数据区分。随项目提供的产量模型使用合成训练数据。随机森林准确率来自公开作物推荐样本的分层留出测试。部署到不同地块、季节和作物品种时，应使用当地独立样本另行评估。

默认 MySQL URL 为空时创建 SQLite。本地数据目录 `backend/.data` 进入 Git 忽略名单。账号密码仅存 Argon2 哈希。访客记录绑定服务端随机 Cookie 摘要，用户登录后该访客会话内已有记录一并迁移至当前账号。

## 设计参考

产品视觉采用田间监测台和农业工作区的表达方式，深绿侧栏、植物配色和琥珀色数据强调构成整套界面。桌面使用侧边导航，移动端改用底部导航。设备来源标签会区分 ESP32 与虚拟设备数据。

