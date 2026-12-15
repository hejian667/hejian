# Windows 本地环境配置教程

本教程将禾见平台、Mosquitto 和 InfluxDB 部署在一台 Windows 电脑上。ESP32 与电脑连接同一局域网，电脑无需连接公网即可接收传感器数据。基础环境要求见[运行环境要求](environment-requirements.md)。

## 1. 安装平台依赖

安装 64 位 Python 3.11 或更高版本，以及 Node.js 20.19–20.x 或 22.12 及以上版本。安装程序可从 [Python for Windows](https://www.python.org/downloads/windows/) 和 [Node.js](https://nodejs.org/en/download) 获取。

在项目根目录执行：

```powershell
if (-not (Test-Path .env.local)) {
    Copy-Item .env.example .env.local
} else {
    Write-Host ".env.local 已存在，保留现有配置。"
}
.\scripts\setup-platform.ps1
```

本机开发默认使用 SQLite。`.env.example` 已将 MySQL 地址注释掉，复制后可直接本机开发。若 `.env.local` 是从旧环境复制而来，请将 `AGRI_DATABASE_URL` 留空或注释掉。若项目目录从另一台电脑复制而来，可使用 `.\scripts\setup-platform.ps1 -RebuildPython` 重建虚拟环境。安装步骤会安装 Python 和前端依赖并构建前端。

## 2. 安装 InfluxDB OSS 2

使用 WinGet 安装 InfluxDB OSS 2。项目启动脚本会从 WinGet 安装目录查找 `influxd.exe`。软件包 ID 为 `InfluxData.InfluxDB.OSS`：

```powershell
winget install --id InfluxData.InfluxDB.OSS --exact
```

先单独启动一次 InfluxDB：

```powershell
.\scripts\start-local-influxdb.ps1
```

浏览器打开 `http://127.0.0.1:8086`，按页面初始化向导创建用户、组织 `hejian`、存储桶 `telemetry` 和 API Token。将组织、存储桶与 Token 写入被 Git 忽略的 `.env.local`：

```dotenv
AGRI_INFLUX_URL=http://127.0.0.1:8086
AGRI_INFLUX_TOKEN=填入本机创建的Token
AGRI_INFLUX_ORG=hejian
AGRI_INFLUX_BUCKET=telemetry
```

保管好 Token，不要提交到 Git。数据文件保存在项目的 `.runtime\influxdb`。初始化完成后，禾见启动脚本会按配置自动启动这个本机实例。

## 3. 安装并配置 Mosquitto

安装 Eclipse Mosquitto 2.x Windows 版本。WinGet 软件包 ID 为 `EclipseFoundation.Mosquitto`：

```powershell
winget install --id EclipseFoundation.Mosquitto --exact
```

为电脑设置 DHCP 地址保留，避免 MQTT 主机地址变化。找到 Mosquitto 安装目录和 `mosquitto.conf`，创建用于密码文件、日志和持久化数据的 `local-data` 目录。先备份现有配置，再设置以下项目，避免配置项重复，并把 `<MOSQUITTO_DIR>` 和 `<PC_LAN_IPV4>` 替换为实际值：

```powershell
New-Item -ItemType Directory -Force -Path '<MOSQUITTO_DIR>\local-data'
```

```conf
listener 1883 127.0.0.1
listener 1883 <PC_LAN_IPV4>
allow_anonymous false
password_file <MOSQUITTO_DIR>/local-data/password_file
persistence true
persistence_location <MOSQUITTO_DIR>/local-data/
log_dest file <MOSQUITTO_DIR>/local-data/mosquitto.log
log_type warning
log_type error
```

在 `.env.local` 中分别填写后端与 ESP32 的不同 MQTT 用户名、至少 20 位的独立密码，并设置本机局域网地址和无 TLS 的本机端口：

```dotenv
AGRI_MQTT_HOST=<PC_LAN_IPV4>
AGRI_MQTT_PORT=1883
AGRI_MQTT_USERNAME=hejian-backend
AGRI_MQTT_PASSWORD=<独立的至少20位密码>
AGRI_MQTT_DEVICE_USERNAME=hejian-esp32
AGRI_MQTT_DEVICE_PASSWORD=<另一个独立的至少20位密码>
AGRI_MQTT_TLS=false
```

使用安装目录中的 `mosquitto_passwd.exe` 创建密码文件。账户名必须与 `.env.local` 一致。以下命令适用于首次创建文件，命令会提示输入密码，不要把明文密码写在命令行中：

```powershell
& '<MOSQUITTO_DIR>\mosquitto_passwd.exe' -c '<MOSQUITTO_DIR>\local-data\password_file' hejian-backend
& '<MOSQUITTO_DIR>\mosquitto_passwd.exe' '<MOSQUITTO_DIR>\local-data\password_file' hejian-esp32
```

密码文件已经存在且需要保留已有账户时，给第一个命令去掉 `-c`。如果使用其他账户名，请同步替换命令参数、`.env.local` 和 `firmware/include/secrets.h` 中的配置。

## 4. 开启局域网 MQTT 和时间服务

在管理员 PowerShell 中，按电脑实际 IPv4 地址和局域网 CIDR 配置 Windows 防火墙及 Windows Time。脚本会检查 Mosquitto 服务、密码文件和监听地址，并仅允许指定局域网访问 MQTT 与 NTP：

```powershell
$brokerAddress = Read-Host "电脑的局域网 IPv4 地址"
$lanRange = Read-Host "局域网 CIDR，例如 192.168.1.0/24"
.\scripts\configure-local-lan-services.ps1 -BrokerAddress $brokerAddress -LanRange $lanRange
```

此步骤需要在以管理员身份打开的 PowerShell 中执行。日常平台启动或停止 Mosquitto 时若出现 UAC 确认，请批准该服务操作。不要为 MQTT 或 InfluxDB 配置路由器公网端口转发。

## 5. 配置 ESP32 并启动平台

复制固件示例配置，并填写与平台相同的 Wi-Fi、本机 MQTT 地址及设备 MQTT 凭据：

```powershell
if (-not (Test-Path firmware\include\secrets.h)) {
    Copy-Item firmware\include\secrets.example.h firmware\include\secrets.h
} else {
    Write-Host "secrets.h 已存在，保留现有配置。"
}
```

编辑 `firmware/include/secrets.h`，设置 `MQTT_HOST` 为电脑局域网 IPv4 地址、`MQTT_PORT` 为 `1883`、`MQTT_TLS_ENABLED` 为 `0`，并填写 `hejian-esp32` 用户名和相同密码。默认 NTP 地址跟随 MQTT 主机。`secrets.h` 已被 Git 忽略，不要提交。

完成配置后运行：

```powershell
.\scripts\start-platform.ps1
```

平台启动时会根据 `.env.local` 检查本机服务配置。InfluxDB 地址为 `http://127.0.0.1:8086` 时会启动项目管理的 InfluxDB 实例。MQTT 主机解析到当前电脑、端口为 `1883` 且 TLS 关闭时会启动 Mosquitto Windows 服务。如果需要启动或停止 Windows 服务，Windows 可能会显示 UAC 确认窗口。使用远端 MQTT 或非本机 InfluxDB 时，启动脚本不会管理这些远端服务。

如需烧录固件，在设备管理器确认 ESP32 串口后使用 Arduino IDE 或 Arduino CLI 编译并上传。硬件引脚、探头读取和 BLE 数据格式见[硬件接线说明](hardware_wiring_and_firmware_plan.md)。

## 6. 停止平台和本机服务

运行：

```powershell
.\scripts\stop-platform.ps1
```

脚本先关闭禾见后端，再停止本次由启动脚本启动的 InfluxDB 实例和 Mosquitto 服务。停止前已在运行的服务会保留运行状态。InfluxDB 数据文件、Mosquitto 密码文件和持久化数据不会随停止操作删除。

若只需单独管理 InfluxDB，可运行 `.\scripts\start-local-influxdb.ps1` 或 `.\scripts\stop-local-influxdb.ps1`。安装、启动或关闭过程发生错误时，查看 `.runtime\influxdb\stdout.log` 和 `.runtime\influxdb\stderr.log`。
