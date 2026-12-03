#pragma once

// 传感器与通信参数集中放在此文件，按实际接线和探头说明书修改。

// DHT22 数据脚和模拟 pH 模块的 ADC 输出脚。
#define DHT22_DATA_PIN 18
#define PH_SENSOR_PIN 34

// ESP32 UART2 连接 RS485 收发器。DE 与 /RE 短接后接方向控制脚。
#define MODBUS_RX_PIN 16
#define MODBUS_TX_PIN 17
#define MODBUS_DIRECTION_PIN 4

// 定时采样与重连周期。DHT22 两次测量至少间隔 2 秒。
#define SAMPLE_INTERVAL_MS 5000UL
#define WIFI_RETRY_INTERVAL_MS 15000UL
#define MQTT_RETRY_INTERVAL_MS 10000UL

// 主题由前缀 + DEVICE_ID + 后缀组成，需与后端订阅主题保持一致。
#define MQTT_TOPIC_PREFIX "hejian/devices/"
#define MQTT_TOPIC_SUFFIX "/telemetry"

// NTP 使用 UTC 时间，MQTT 时间戳以 Z 标明 UTC。
#define NTP_SERVER_1 "ntp.tencent.com"
#define NTP_SERVER_2 "pool.ntp.org"

// 模拟 pH 模块的 ADC 输入范围和多次采样数。
// ESP32 ADC 输入不得超过 3.3 V，超过时需使用分压或电平调理电路。
#define PH_ADC_MIN_VALID_MV 30.0f
#define PH_ADC_MAX_VALID_MV 3100.0f
#define PH_ADC_SAMPLE_COUNT 16

// pH 两点校准默认关闭。将探头放入已知 pH 缓冲液，测量 ADC 引脚电压，
// 填写两组电压/标准液 pH 后再设为 1。电压是分压后 ESP32 ADC 引脚处的毫伏值。
#define PH_CALIBRATION_ENABLED 0
#define PH_CAL_1_MV 1500.0f
#define PH_CAL_1_VALUE 4.00f
#define PH_CAL_2_MV 2000.0f
#define PH_CAL_2_VALUE 7.00f

// NPK 三合一探头的串口和寄存器参数。所有默认值仅为示例，需按探头手册核对。
#define SOIL_SENSOR_SLAVE_ID 1
#define SOIL_SENSOR_BAUD 4800
// 03 表示保持寄存器，04 表示输入寄存器。Modbus 地址使用 0 起始形式。
#define SOIL_SENSOR_READ_FUNCTION 0x04
#define SOIL_SENSOR_START_REGISTER 0x0000
#define SOIL_SENSOR_REGISTER_COUNT 3
// N/P/K 在本次连续读取结果中的下标。
#define SOIL_SENSOR_N_INDEX 0
#define SOIL_SENSOR_P_INDEX 1
#define SOIL_SENSOR_K_INDEX 2
// 原始整数除以对应比例因子，换算为 mg/kg。
#define SOIL_SENSOR_N_DIVISOR 1.0f
#define SOIL_SENSOR_P_DIVISOR 1.0f
#define SOIL_SENSOR_K_DIVISOR 1.0f

static_assert(SAMPLE_INTERVAL_MS >= 2000UL,
              "DHT22 sample interval must be at least 2000 ms");
static_assert(PH_ADC_SAMPLE_COUNT > 0,
              "PH_ADC_SAMPLE_COUNT must be greater than zero");
static_assert(SOIL_SENSOR_REGISTER_COUNT > 0 &&
                  SOIL_SENSOR_REGISTER_COUNT <= 64,
              "Modbus register count must be between 1 and 64");
static_assert(SOIL_SENSOR_N_INDEX < SOIL_SENSOR_REGISTER_COUNT &&
                  SOIL_SENSOR_P_INDEX < SOIL_SENSOR_REGISTER_COUNT &&
                  SOIL_SENSOR_K_INDEX < SOIL_SENSOR_REGISTER_COUNT,
              "NPK register indexes must be within the read range");
static_assert(SOIL_SENSOR_N_DIVISOR > 0.0f &&
                  SOIL_SENSOR_P_DIVISOR > 0.0f &&
                  SOIL_SENSOR_K_DIVISOR > 0.0f,
              "NPK divisors must be greater than zero");
