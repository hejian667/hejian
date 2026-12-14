# 已装配硬件接线与联调

本文对应目前使用的 ESP32 采集器、DHT22、OLED、RS485 转 TTL 模块和兆泰盛 `ZTS-3002-TR-THNPKPH-N01` 土壤探头。该探头提供 pH 与 N/P/K 相关寄存器，不是七合一探头。

## 硬件清单

| 硬件 | 用途 |
| --- | --- |
| ESP32-WROOM-32 开发板与扩展板 | 读取传感器、连接 Wi-Fi、MQTT 和 BLE |
| DHT22 三针模块 | 空气温度和湿度 |
| SSD1306 128×64 I²C OLED | 显示连接状态和最近读数 |
| TTL 转 RS485 自动收发模块 | ESP32 UART2 与探头 RS485 总线之间的转换 |
| 兆泰盛 `ZTS-3002-TR-THNPKPH-N01` | 读取 pH 与 N/P/K 相关寄存器 |
| 酷态科 CP25 与 12 V PD 诱骗器 | 为 ESP32 提供 USB 5 V，为探头提供 12 V |
| USB 数据线 | 给 ESP32 刷写固件与串口调试 |
| USB 转 RS485 调试器（可选） | 电脑单独读取探头 Modbus 数据 |

## 供电与接线

CP25 的 USB 输出通过数据线接 ESP32 USB 口。12 V PD 诱骗器只给土壤探头供电。ESP32 扩展板的外设电源选择 3.3 V，给 DHT22、OLED 和 TTL 转 RS485 模块的逻辑侧供电。

探头 12 V 负极、ESP32 GND、TTL 转 RS485 模块 GND 必须共地。12 V 正极只接探头电源正端，不能接 ESP32 的 5 V、3.3 V 或 GPIO。

```mermaid
flowchart LR
  CP25["CP25 USB 输出 5 V"] -->|"USB"| ESP["ESP32-WROOM-32"]
  CP25 -->|"USB-C PD"| PD["PD 诱骗器设为 12 V"]
  PD -->|"12 V 正负"| Probe["ZTS-3002-TR-THNPKPH-N01"]

  ESP -->|"3.3 V / GND"| DHT["DHT22"]
  ESP -->|"3.3 V / GND / GPIO 21, 22"| OLED["SSD1306 OLED"]
  ESP -->|"3.3 V / GND / GPIO 16, 17"| RS485["TTL 转 RS485"]
  RS485 <-->|"A+ / B−"| Probe
  ESP ---|"ESP32 GND、转换器 GND、探头 12 V 负极共地"| Probe
```

| 模块针脚 | 连接到 | 说明 |
| --- | --- | --- |
| DHT22 `V` / `+` | ESP32 扩展板 `3V3` | 外设逻辑电源使用 3.3 V |
| DHT22 `G` / `-` | ESP32 `GND` | 与其他模块共地 |
| DHT22 `S` / `DATA` | `GPIO 18` | 固件配置为 `DHT22_DATA_PIN` |
| OLED `VCC` | ESP32 扩展板 `3V3` | 先核对屏幕背面针脚标记 |
| OLED `GND` | ESP32 `GND` | 共地 |
| OLED `SDA` | `GPIO 21` | I²C 地址 `0x3C` |
| OLED `SCL` | `GPIO 22` | I²C 时钟 |
| TTL 转 RS485 `VCC` | ESP32 扩展板 `3V3` | 保持 ESP32 UART 侧为 3.3 V 逻辑 |
| TTL 转 RS485 `GND` | ESP32 `GND` | 与探头电源负极共地 |
| TTL 转 RS485 `TXD` | `GPIO 16` / UART2 RX | 模块发送接 ESP32 接收 |
| TTL 转 RS485 `RXD` | `GPIO 17` / UART2 TX | ESP32 发送接模块接收 |
| RS485 `A+` | 探头说明书标识的 `A` / `485-A` | 按探头随附线序接线，不按颜色猜测 |
| RS485 `B−` | 探头说明书标识的 `B` / `485-B` | 若无响应，再断电后交换 A、B 排查 |
| 探头电源正、负 | PD 诱骗器 12 V 输出 | 负极同时连接系统公共 GND |

转换板若为自动收发型，不需要连接 `DE` 或 `/RE`。土壤探头为五针接口，逐针按随货说明书识别电源、A/B 和剩余针脚用途；未确认用途的针脚应单独绝缘，不接 ESP32 GPIO。不要把 12 V 接入 TTL 侧或扩展板电源排针。

## 探头通信与读数

当前固件以只读 Modbus RTU 请求采集探头数据：

| 参数 | 设置 |
| --- | --- |
| 从站地址 | `1` |
| 波特率与格式 | `4800`、8N1 |
| 功能码 | `03`，读取保持寄存器 |
| 起始地址与数量 | `0x0003`，连续读取 4 个寄存器 |
| `0x0003` | pH，固件按原始值除以 10 |
| `0x0004`–`0x0006` | 手册描述为未写入时的 `f1`、`f2`、`f3` 电导率派生值 |

固件不向探头写寄存器。手册中“执行写入后保存写入值”的说明描述的是寄存器行为，不代表传感器没有被探测，也不代表本固件需要写入。只有在使用厂家校准流程时才应执行手册要求的写操作。

当前固件的 `NPK_DEMO_PUBLISH_ENABLED` 设为 `1`，演示页面会将 `0x0004`–`0x0006` 的值显示并按 N/P/K 字段传输。它们不是经过土样化验标定的 N/P/K 结果。BLE 帧的标定标志保持关闭。需要正式测量时，应先完成校准，再调整固件配置。

后端允许采样消息缺少 NPK 字段，因此关闭演示发布后，温度、湿度和 pH 仍可上报。需要完整 NPK 特征的预测仍要求有效的 NPK 数据。

## BLE 数据帧

设备广播名为 `HeJian-esp32-01`。服务和特征 UUID 定义在 `firmware/include/hardware_config.h`。通知每 5 秒发送 17 字节小端序帧，包含 Unix UTC 秒、温度、湿度、pH、N/P/K 和状态位。状态位区分传感器读数有效、NPK 数值有效与 NPK 已标定。

前端蓝牙模式读取温湿度、pH 和 NPK，并将其显示在监测页。网页使用 Web Bluetooth 时需要 Chrome 或 Edge，并从 HTTPS 或 `localhost` 打开。BLE 本地读取不依赖互联网；Wi-Fi 上报仍依赖可访问的局域网 MQTT broker。

## 编译、烧录与调试

先将 `firmware/include/secrets.example.h` 复制为被 Git 忽略的 `firmware/include/secrets.h`，填写 Wi-Fi、MQTT 凭据及 TLS 根证书。不要提交该文件，也不要提交包含凭据的固件镜像。

使用 Arduino CLI 编译和烧录。将 `COMx` 换成设备管理器显示的端口：

```powershell
arduino-cli compile --fqbn esp32:esp32:esp32 --board-options PartitionScheme=huge_app --build-path .runtime/firmware-build firmware
arduino-cli upload --fqbn esp32:esp32:esp32 --board-options PartitionScheme=huge_app --port COMx --input-dir .runtime/firmware-build firmware
arduino-cli monitor --port COMx --config 115200
```

首次烧录无法自动连接时，按住 `BOOT`，短按 `EN` / `RESET`，看到上传开始后松开 `BOOT`。编译使用 `huge_app` 分区以容纳 BLE、OLED 和采集逻辑。该分区没有双应用 OTA 槽，固件更新需通过 USB 串口完成。

按此顺序排查：

1. 只接 ESP32、OLED 和 DHT22，确认屏幕启动并能读取室内温湿度。
2. 关闭 12 V 后连接 RS485 模块与探头信号线，再按探头针脚说明接好 12 V 电源和公共地。
3. 确认串口日志能读取 pH 与三个 NPK 相关寄存器。若 Modbus 返回超时，检查公共地、A/B 极性、UART TX/RX 方向、从站地址和波特率。
4. 检查 OLED 上的 Wi-Fi / MQTT 状态。BLE 客户端应能发现 `HeJian-esp32-01` 并读取监测值。
5. 若充电宝在空载时关闭输出，可让 ESP32 维持 USB 负载，并将探头单独接到 12 V PD 输出。

ESP32 的串口日志、OLED 和 BLE 均可用于现场诊断。更换探头、转换板或电源接线后，先断开电源再改线。
