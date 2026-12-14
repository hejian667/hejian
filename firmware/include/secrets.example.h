#pragma once

// 复制为 secrets.h，并修改为实际网络和 MQTT Broker 凭据。
#define WIFI_SSID "farm-network"
#define WIFI_PASSWORD "change-me"
#define MQTT_HOST "mqtt.school.edu.cn"
#define MQTT_PORT 8883
// For offline LAN demos, point this at the LAN host running an NTP service.
#define NTP_SERVER_1 MQTT_HOST
#define MQTT_USERNAME "esp32"
#define MQTT_PASSWORD "change-me"
#define DEVICE_ID "esp32-01"
#define MQTT_TLS_ENABLED 1
// 将 PEM 格式的根证书写入被 Git 忽略的 secrets.h 后再烧录。
#define MQTT_ROOT_CA_PEM ""

