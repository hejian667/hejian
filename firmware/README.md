# ESP32 采集固件

本固件适配经典 ESP32-WROOM-32、DHT22、SSD1306 I²C OLED、自动收发方向的 TTL 转 RS485 模块，以及兆泰盛 `ZTS-3002-TR-THNPKPH-N01` 土壤探头。完整接线和排查步骤见 [硬件接线与联调](../docs/hardware_wiring_and_firmware_plan.md)。

RS485 接 ESP32 UART2，RX 为 GPIO 16，TX 为 GPIO 17。Modbus 参数为 4800 8N1、从站 1、功能码 `03`，只读寄存器 `0x0003`–`0x0006`。固件不写探头寄存器。DHT22 数据脚接 GPIO 18，OLED 的 SDA/SCL 接 GPIO 21/22。

## NPK 演示值

传感器手册说明，在未执行写入操作时，寄存器 `0x0004`–`0x0006` 返回 `f1`、`f2`、`f3` 电导率派生值。它们并不代表经过土壤化验标定的 N/P/K。

当前 `NPK_DEMO_PUBLISH_ENABLED` 默认为 `1`，以便现场演示时将这三个原始值作为 N/P/K 字段显示和传输。BLE 标定状态位仍为关闭。正式测量前应完成探头校准并更新此配置。关闭该选项后，MQTT 消息仍可包含空气温湿度与 pH，后端允许缺少 NPK 字段。

## BLE 数据

设备广播名为 `HeJian-esp32-01`，提供只读 GATT 服务。服务 UUID 为 `8b1f2a90-73e4-4d5c-a61b-5f298e7c1042`，采样特征 UUID 为 `3f6c9d21-5a84-4b70-9e13-c2a8f7460d55`。

每 5 秒发送一帧 17 字节小端序数据。字节 0–3 是 Unix UTC 秒，4–5 是有符号温度十分之一摄氏度，6–7 是湿度十分之一百分比，8–9 是有符号 pH 百分之一，10–11、12–13、14–15 分别是无符号 N、P、K 数值，字节 16 为状态位。状态位的 bit 0、1、2、3 分别代表空气读数有效、pH 有效、NPK 已标定、NPK 数值有效。无效温度和 pH 使用 `-32768`，无效湿度和 NPK 使用 `65535`。

浏览器 Web Bluetooth 支持 Chrome 和 Edge，页面需通过 HTTPS 或 `localhost` 打开。BLE 提供设备附近的实时读数，不依赖互联网。ESP32 也可以同时连接 Wi-Fi，通过 MQTT 上报。

## 配置与构建

将 `include/secrets.example.h` 复制为被 Git 忽略的 `include/secrets.h`，填写设备实际使用的 Wi-Fi、MQTT broker 和凭据。TLS 模式下还要提供受信任的根证书。局域网内无 TLS 的 broker 可将 `MQTT_TLS_ENABLED` 设为 `0`。默认 NTP 主机与 MQTT broker 相同，离线局域网演示时可让同一台电脑提供 MQTT 和 Windows Time 服务；若 NTP 服务在其他设备上，可在 `secrets.h` 中单独设置 `NTP_SERVER_1`。不要提交 `secrets.h` 或含凭据的固件镜像。

Arduino CLI 示例：

```powershell
arduino-cli compile --fqbn esp32:esp32:esp32 --board-options PartitionScheme=huge_app --build-path .runtime/firmware-build firmware
arduino-cli upload --fqbn esp32:esp32:esp32 --board-options PartitionScheme=huge_app --port COMx --input-dir .runtime/firmware-build firmware
arduino-cli monitor --port COMx --config 115200
```

将 `COMx` 替换为设备管理器显示的串口。`huge_app` 分区用于容纳 BLE 和 OLED 固件。它没有第二个 OTA 应用槽，固件更新需通过 USB 串口完成。

MQTT 以 QoS 1 发布到 `hejian/devices/{DEVICE_ID}/telemetry`。采样周期为 5 秒。OLED 显示最近一次有效的传感器读数及 Wi-Fi、MQTT 状态。

独立的 DHT22、OLED 和只读 Modbus 诊断程序见 [hardware_test](../hardware_test/README.md)。
