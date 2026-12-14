#pragma once

// Pin assignments match the ESP32 wiring already verified on the bench.
#define DHT22_DATA_PIN 18
#define OLED_SDA_PIN 21
#define OLED_SCL_PIN 22
#define OLED_I2C_ADDRESS 0x3C
#define OLED_WIDTH 128
#define OLED_HEIGHT 64

// Read-only BLE GATT telemetry endpoint for nearby browsers and mobile apps.
#define BLE_DEVICE_NAME "HeJian-esp32-01"
#define BLE_SERVICE_UUID "8b1f2a90-73e4-4d5c-a61b-5f298e7c1042"
#define BLE_TELEMETRY_UUID "3f6c9d21-5a84-4b70-9e13-c2a8f7460d55"

// UART2 connects to the automatic-direction TTL-to-RS485 converter.
#define MODBUS_RX_PIN 16
#define MODBUS_TX_PIN 17
#define SOIL_SENSOR_SLAVE_ID 1
#define SOIL_SENSOR_BAUD 4800
#define SOIL_SENSOR_START_REGISTER 0x0003
#define SOIL_SENSOR_REGISTER_COUNT 4

// Demo only. This publishes the raw values in 0x0004-0x0006 as N/P/K fields.
// The manual identifies them as f1/f2/f3 conductivity-derived values, so
// enabling this does not mean the measurements are laboratory-calibrated.
#define NPK_DEMO_PUBLISH_ENABLED 1

#define SAMPLE_INTERVAL_MS 5000UL
#define WIFI_RETRY_INTERVAL_MS 15000UL
#define MQTT_RETRY_INTERVAL_MS 10000UL
#define MQTT_TOPIC_PREFIX "hejian/devices/"
#define MQTT_TOPIC_SUFFIX "/telemetry"

// In local demos the MQTT host also provides LAN time. Override in secrets.h
// when the NTP service uses a different address.
#ifndef NTP_SERVER_1
#define NTP_SERVER_1 MQTT_HOST
#endif
#define NTP_SERVER_2 "ntp.tencent.com"

// Match the current backend SensorValues limits.
#define PH_MIN_VALID 3.0f
#define PH_MAX_VALID 9.0f
#define NPK_MAX_VALID_MG_KG 1999.0f

static_assert(SAMPLE_INTERVAL_MS >= 2000UL,
              "DHT22 sample interval must be at least 2000 ms");
static_assert(SOIL_SENSOR_REGISTER_COUNT == 4,
              "Read pH and N/P/K registers 0x0003-0x0006");
