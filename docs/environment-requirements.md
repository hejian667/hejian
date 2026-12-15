# 运行环境要求

## 平台基础环境

| 组件 | 要求 | 用途 |
| --- | --- | --- |
| 操作系统 | Windows 10/11 64 位 | 本文的自动安装和启停脚本面向 Windows |
| PowerShell | Windows PowerShell 5.1 或 PowerShell 7 | 运行 `scripts/*.ps1` |
| Python | 3.11 或更高版本，本机已验证 3.14 | FastAPI 服务、预测模型和本地问答 |
| Node.js | 20.19–20.x 或 22.12 及以上版本 | 安装并构建 Vue 前端 |
| 浏览器 | Chrome、Edge 或其他现代浏览器 | 访问本机平台；Web Bluetooth 需要支持该功能的 Chrome/Edge |
| Git | 当前版本 | 克隆、更新和提交项目 |

首次安装 Python 和 Node.js 依赖时需要网络连接。首次下载本地问答模型或其他模型文件也需要网络。完成安装并准备好所需模型后，平台的本地数据库、MQTT、预测和 BLE 演示可以在局域网或断网环境中运行。

基础本地开发使用 SQLite，不要求安装独立 SQL 数据库或 MQTT Broker。需要使用 MySQL 时，另行安装 MySQL 8.x 并在 `.env.local` 配置 `AGRI_DATABASE_URL`。Python 环境使用项目根目录下的 `.venv`，前端依赖使用 `frontend/node_modules`，运行日志和本地服务数据保存在 `.runtime`。

## 本机传感器与历史数据服务

ESP32 通过 MQTT 上报，并将历史读数写入 InfluxDB 时，需要额外准备：

| 服务 | 要求 | 项目用途 |
| --- | --- | --- |
| Mosquitto | 2.x Windows 安装版及 Windows 服务 | 接收 ESP32 和 MQTT 模拟器的数据 |
| InfluxDB OSS | 2.x Windows 安装版 | 保存设备遥测和历史读数 |

本机服务使用以下端口。请只在 Windows 防火墙的专用网络配置中允许局域网设备访问 MQTT 和 NTP。

| 服务 | 端口 | 访问范围 |
| --- | --- | --- |
| 禾见平台 | TCP 8000–8010，模拟器可能使用 8870 | 默认仅监听 `127.0.0.1` |
| InfluxDB | TCP 8086 | 仅监听 `127.0.0.1` |
| Mosquitto | TCP 1883 | `127.0.0.1` 和指定的电脑局域网地址 |
| Windows Time | UDP 123 | 允许指定局域网 CIDR 访问 |

不要把 InfluxDB 或 MQTT 端口映射到公网。BLE 浏览器连接要求 Chrome 或 Edge，并通过 HTTPS 页面或 `localhost` 打开。详细安装和配置顺序见[Windows 本地环境配置教程](windows-local-environment-setup.md)。

## 可选的 ESP32 固件开发环境

刷写固件还需要 Arduino CLI 或 Arduino IDE、经典 ESP32 开发板支持包、可传输数据的 USB 线，以及与开发板 USB 串口芯片匹配的驱动。当前 BLE 固件使用 `huge_app` 分区。已安装 Arduino IDE 和 Arduino CLI 时，不需要再安装 PlatformIO。接线和诊断草图见[硬件接线说明](hardware_wiring_and_firmware_plan.md)和[硬件诊断程序](../hardware_test/README.md)。
