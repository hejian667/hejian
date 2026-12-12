#include <Arduino.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <MQTT.h>
#include <ModbusMaster.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>

#include <math.h>
#include <time.h>

#include "hardware_config.h"
#include "model.h"
#include "secrets.h"

namespace {

// TLS 证书校验依赖正确系统时间，设备上电后通过 NTP 同步 UTC。
constexpr time_t VALID_CLOCK_EPOCH = 1735689600;  // 2025-01-01 00:00:00 UTC
constexpr size_t MQTT_BUFFER_SIZE = 512;

WiFiClient plainNetwork;
WiFiClientSecure secureNetwork;
MQTTClient mqtt(MQTT_BUFFER_SIZE);
HardwareSerial soilSerial(2);
ModbusMaster soilBus;
DHT airSensor(DHT22_DATA_PIN, DHT22);
Eloquent::ML::Port::DecisionTree fertilityModel;

uint32_t nextSampleAt = 0;
uint32_t nextWifiRetryAt = 0;
uint32_t nextMqttRetryAt = 0;
uint32_t nextClockLogAt = 0;
bool wifiWasConnected = false;

// 用有符号差值比较 millis() 截止时间，可正确处理计时器回绕。
bool deadlineReached(uint32_t now, uint32_t deadline) {
  return static_cast<int32_t>(now - deadline) >= 0;
}

bool clockIsSynchronized() {
  return time(nullptr) >= VALID_CLOCK_EPOCH;
}

// MAX485 的 DE 和 /RE 应短接。发送期间拉高，发送结束后切回接收。
void beforeModbusTransmit() {
  digitalWrite(MODBUS_DIRECTION_PIN, HIGH);
}

void afterModbusTransmit() {
  digitalWrite(MODBUS_DIRECTION_PIN, LOW);
}

bool readAir(float &temperature, float &humidity) {
  // DHT22 读数间隔至少 2 秒，采样周期已在 hardware_config.h 中校验。
  humidity = airSensor.readHumidity();
  temperature = airSensor.readTemperature();
  if (isnan(temperature) || isnan(humidity)) {
    Serial.println("DHT22 读取失败，请检查供电、数据线和上拉电阻");
    return false;
  }
  if (temperature < -40.0f || temperature > 80.0f ||
      humidity < 0.0f || humidity > 100.0f) {
    Serial.printf("DHT22 数据越界：温度 %.2f ℃，湿度 %.2f %%\n",
                  temperature, humidity);
    return false;
  }
  return true;
}

bool readSoilPh(float &ph) {
#if !PH_CALIBRATION_ENABLED
  Serial.println("pH 两点校准尚未启用，请先在 hardware_config.h 填入缓冲液校准值");
  return false;
#else
  // 平均多次 ADC 转换以降低模拟 pH 模块输出的短时波动。
  uint32_t millivoltSum = 0;
  for (uint8_t i = 0; i < PH_ADC_SAMPLE_COUNT; ++i) {
    millivoltSum += analogReadMilliVolts(PH_SENSOR_PIN);
    delay(5);
  }
  const float voltageMv =
      static_cast<float>(millivoltSum) / PH_ADC_SAMPLE_COUNT;

  if (!isfinite(voltageMv) || voltageMv < PH_ADC_MIN_VALID_MV ||
      voltageMv > PH_ADC_MAX_VALID_MV) {
    Serial.printf("pH ADC 电压异常：%.0f mV，请检查探头、分压和接线\n",
                  voltageMv);
    return false;
  }
  if (fabsf(PH_CAL_2_MV - PH_CAL_1_MV) < 1.0f) {
    Serial.println("pH 校准错误：两组校准电压不能相同");
    return false;
  }

  // 两点线性换算。校准电压应使用缓冲液测得的 ADC 输入端电压。
  ph = PH_CAL_1_VALUE +
       (voltageMv - PH_CAL_1_MV) *
           (PH_CAL_2_VALUE - PH_CAL_1_VALUE) /
           (PH_CAL_2_MV - PH_CAL_1_MV);
  if (!isfinite(ph) || ph < 0.0f || ph > 14.0f) {
    Serial.printf("换算后的 pH 越界：%.2f\n", ph);
    return false;
  }
  return true;
#endif
}

bool readNutrients(float &nitrogen, float &phosphorus, float &potassium) {
  uint8_t result;
#if SOIL_SENSOR_READ_FUNCTION == 0x03
  result = soilBus.readHoldingRegisters(
      SOIL_SENSOR_START_REGISTER, SOIL_SENSOR_REGISTER_COUNT);
#elif SOIL_SENSOR_READ_FUNCTION == 0x04
  result = soilBus.readInputRegisters(
      SOIL_SENSOR_START_REGISTER, SOIL_SENSOR_REGISTER_COUNT);
#else
#error "SOIL_SENSOR_READ_FUNCTION must be 0x03 or 0x04"
#endif

  if (result != soilBus.ku8MBSuccess) {
    Serial.printf("NPK Modbus 读取失败，状态码 %u，请核对地址、串口参数和 A/B\n",
                  result);
    return false;
  }

  // 寄存器下标、单位缩放由 hardware_config.h 配置，需遵循探头手册。
  const float rawNitrogen = soilBus.getResponseBuffer(SOIL_SENSOR_N_INDEX);
  const float rawPhosphorus = soilBus.getResponseBuffer(SOIL_SENSOR_P_INDEX);
  const float rawPotassium = soilBus.getResponseBuffer(SOIL_SENSOR_K_INDEX);
  nitrogen = rawNitrogen / SOIL_SENSOR_N_DIVISOR;
  phosphorus = rawPhosphorus / SOIL_SENSOR_P_DIVISOR;
  potassium = rawPotassium / SOIL_SENSOR_K_DIVISOR;

  if (!isfinite(nitrogen) || !isfinite(phosphorus) ||
      !isfinite(potassium) || nitrogen < 0.0f || nitrogen > 1999.0f ||
      phosphorus < 0.0f || phosphorus > 1999.0f ||
      potassium < 0.0f || potassium > 1999.0f) {
    Serial.printf("NPK 数据越界：N %.1f、P %.1f、K %.1f mg/kg\n",
                  nitrogen, phosphorus, potassium);
    return false;
  }
  return true;
}

struct SensorSample {
  float temperature;
  float humidity;
  float ph;
  float nitrogen;
  float phosphorus;
  float potassium;
  bool airValid;
  bool phValid;
  bool nutrientsValid;
};

SensorSample readSample() {
  SensorSample sample{};
  sample.airValid = readAir(sample.temperature, sample.humidity);
  sample.phValid = readSoilPh(sample.ph);
  sample.nutrientsValid =
      readNutrients(sample.nitrogen, sample.phosphorus, sample.potassium);
  return sample;
}

void inferFertilityOffline(const SensorSample &sample) {
  if (!sample.nutrientsValid) {
    return;
  }

  // 离线可用：本地模型只依赖 N/P/K 探头，Wi-Fi 和 MQTT 状态不影响推理。
  // 顺序必须与 firmware/model_meta.json 的 feature_order 一致。
  float X[8] = {
      sample.nitrogen, sample.phosphorus, sample.potassium,
      0.0f, 0.0f, 0.0f, 0.0f, 0.0f};
  const int classIndex = fertilityModel.predict(X);
  static const char *const labels[] = {"POOR", "OK", "GOOD"};
  if (classIndex >= 0 && classIndex < 3) {
    Serial.printf("Fertility: %s\n", labels[classIndex]);
  } else {
    Serial.printf("Fertility: %s\n", fertilityModel.predictLabel(X));
  }
}

bool publishSample(const SensorSample &sample) {
  // 现有上报字段与连接协议保持不变；传感器不完整时跳过整条 MQTT 消息。
  if (!sample.airValid || !sample.phValid || !sample.nutrientsValid) {
    Serial.println("本次采样无效，已跳过 MQTT 上报");
    return false;
  }

  if (!mqtt.connected()) {
    Serial.println("传感器采样有效，但 MQTT 未连接，本次数据不缓存");
    return false;
  }
  const time_t sampledAt = time(nullptr);
  if (sampledAt < VALID_CLOCK_EPOCH) {
    Serial.println("NTP 时间尚未同步，跳过上报以避免产生错误时间戳");
    return false;
  }

  struct tm utcTime;
  if (gmtime_r(&sampledAt, &utcTime) == nullptr) {
    Serial.println("UTC 时间转换失败，跳过本次上报");
    return false;
  }
  char timestamp[21];
  if (strftime(timestamp, sizeof(timestamp), "%Y-%m-%dT%H:%M:%SZ",
                &utcTime) != 20) {
    Serial.println("采样时间格式化失败，跳过本次上报");
    return false;
  }

  // 字段名与后端 MqttPacket schema 保持一致。
  JsonDocument packet;
  packet["device_id"] = DEVICE_ID;
  packet["sampled_at"] = timestamp;
  packet["values"]["temperature"] = roundf(sample.temperature * 10.0f) / 10.0f;
  packet["values"]["humidity"] = roundf(sample.humidity * 10.0f) / 10.0f;
  packet["values"]["ph"] = roundf(sample.ph * 100.0f) / 100.0f;
  packet["values"]["nitrogen"] = sample.nitrogen;
  packet["values"]["phosphorus"] = sample.phosphorus;
  packet["values"]["potassium"] = sample.potassium;

  char payload[MQTT_BUFFER_SIZE];
  const size_t payloadLength =
      serializeJson(packet, payload, sizeof(payload));
  if (payloadLength == 0 || payloadLength >= sizeof(payload)) {
    Serial.println("MQTT 消息序列化失败或超出缓冲区");
    return false;
  }

  String topic = MQTT_TOPIC_PREFIX;
  topic += DEVICE_ID;
  topic += MQTT_TOPIC_SUFFIX;
  const bool sent = mqtt.publish(topic, payload, false, 1);
  Serial.printf(
      "%s | 温度 %.1f ℃ | 湿度 %.1f %% | pH %.2f | NPK %.1f / %.1f / %.1f mg/kg\n",
      sent ? "MQTT QoS 1 上报成功" : "MQTT 上报失败",
      sample.temperature, sample.humidity, sample.ph,
      sample.nitrogen, sample.phosphorus, sample.potassium);
  if (!sent) {
    // 断开后让下一轮连接维护按退避周期重新建立 MQTT 会话。
    mqtt.disconnect();
  }
  return sent;
}

void maintainConnections() {
  const uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (mqtt.connected()) {
      mqtt.disconnect();
    }
    if (wifiWasConnected) {
      Serial.println("Wi-Fi 已断开，等待自动重连");
      wifiWasConnected = false;
    }
    if (deadlineReached(now, nextWifiRetryAt)) {
      Serial.println("尝试连接 Wi-Fi");
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
      nextWifiRetryAt = now + WIFI_RETRY_INTERVAL_MS;
    }
    return;
  }

  if (!wifiWasConnected) {
    wifiWasConnected = true;
    Serial.printf("Wi-Fi 已连接，IP 地址：%s\n",
                  WiFi.localIP().toString().c_str());
    // 配置 UTC 时区，时间戳使用 Z 后缀，便于服务端统一解析。
    configTime(0, 0, NTP_SERVER_1, NTP_SERVER_2);
    nextMqttRetryAt = now;
  }

  if (!clockIsSynchronized() && deadlineReached(now, nextClockLogAt)) {
    Serial.println("等待 NTP 同步设备时钟");
    nextClockLogAt = now + 10000UL;
  }

  if (mqtt.connected()) {
    mqtt.loop();
    return;
  }

  // TLS 连接需要先有可信系统时间，否则服务器证书验证可能失败。
#if MQTT_TLS_ENABLED
  if (!clockIsSynchronized()) {
    return;
  }
#endif
  if (!deadlineReached(now, nextMqttRetryAt)) {
    return;
  }

  String clientId = "hejian-";
  clientId += DEVICE_ID;
  clientId += "-";
  clientId += String(static_cast<uint32_t>(ESP.getEfuseMac()), HEX);
  Serial.println("尝试连接 EMQX");
  if (mqtt.connect(clientId.c_str(), MQTT_USERNAME, MQTT_PASSWORD)) {
    Serial.println("MQTT 已连接");
  } else {
    Serial.println("MQTT 连接失败，将按周期重试");
    nextMqttRetryAt = millis() + MQTT_RETRY_INTERVAL_MS;
  }
}

void configureMqtt() {
#if MQTT_TLS_ENABLED
  secureNetwork.setCACert(MQTT_ROOT_CA_PEM);
  mqtt.begin(MQTT_HOST, MQTT_PORT, secureNetwork);
#else
  mqtt.begin(MQTT_HOST, MQTT_PORT, plainNetwork);
#endif
  mqtt.setKeepAlive(30);
  mqtt.setTimeout(3000);
  mqtt.setCleanSession(true);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("禾见智慧农业 ESP32 采集设备 %s\n", DEVICE_ID);

  pinMode(MODBUS_DIRECTION_PIN, OUTPUT);
  digitalWrite(MODBUS_DIRECTION_PIN, LOW);
  soilSerial.begin(SOIL_SENSOR_BAUD, SERIAL_8N1,
                   MODBUS_RX_PIN, MODBUS_TX_PIN);
  soilBus.begin(SOIL_SENSOR_SLAVE_ID, soilSerial);
  soilBus.preTransmission(beforeModbusTransmit);
  soilBus.postTransmission(afterModbusTransmit);

  // GPIO34 属于 ADC1，Wi-Fi 工作时仍可读取。模拟电压必须限制在安全范围。
  analogReadResolution(12);
  analogSetPinAttenuation(PH_SENSOR_PIN, ADC_11db);
  airSensor.begin();

  configureMqtt();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  nextWifiRetryAt = millis() + WIFI_RETRY_INTERVAL_MS;
  nextSampleAt = millis() + SAMPLE_INTERVAL_MS;

#if !PH_CALIBRATION_ENABLED
  Serial.println("提示：pH 校准未启用，完成两点校准前不会发送采样");
#endif
  Serial.printf("采样周期：%lu ms，MQTT 主题：%s%s%s\n",
                static_cast<unsigned long>(SAMPLE_INTERVAL_MS),
                MQTT_TOPIC_PREFIX, DEVICE_ID, MQTT_TOPIC_SUFFIX);
}

void loop() {
  maintainConnections();

  const uint32_t now = millis();
  if (deadlineReached(now, nextSampleAt)) {
    // 以本轮开始时刻为基准，避免采样/网络耗时导致连续补发。
    nextSampleAt = now + SAMPLE_INTERVAL_MS;
    const SensorSample sample = readSample();
    inferFertilityOffline(sample);
    publishSample(sample);
  }
  delay(10);
}
