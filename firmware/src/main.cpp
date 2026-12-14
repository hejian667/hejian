#include <Arduino.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <BLE.h>
#include <DHT.h>
#include <MQTT.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Wire.h>

#include <atomic>
#include <math.h>
#include <time.h>

#include "../include/hardware_config.h"
#include "../include/secrets.h"

namespace {

constexpr time_t VALID_CLOCK_EPOCH = 1735689600;
constexpr size_t MQTT_BUFFER_SIZE = 512;
constexpr uint8_t OLED_RESET_PIN = -1;
constexpr uint32_t DISPLAY_REFRESH_INTERVAL_MS = 1000UL;

WiFiClient plainNetwork;
WiFiClientSecure secureNetwork;
MQTTClient mqtt(MQTT_BUFFER_SIZE);
HardwareSerial soilSerial(2);
DHT airSensor(DHT22_DATA_PIN, DHT22);
Adafruit_SSD1306 display(
    OLED_WIDTH, OLED_HEIGHT, &Wire, OLED_RESET_PIN);
BLEServer bleServer;
BLECharacteristic bleTelemetryCharacteristic;
BLEAdvertising bleAdvertising;

uint32_t nextSampleAt = 0;
uint32_t nextWifiRetryAt = 0;
uint32_t nextMqttRetryAt = 0;
uint32_t nextClockLogAt = 0;
uint32_t lastDisplayAt = 0;
bool wifiWasConnected = false;
bool oledReady = false;
bool bleReady = false;
std::atomic_bool bleNotificationsEnabled{false};

struct SensorSample {
  float airTemperature = NAN;
  float airHumidity = NAN;
  float ph = NAN;
  float nitrogen = NAN;
  float phosphorus = NAN;
  float potassium = NAN;
  bool airValid = false;
  bool soilValid = false;
};

SensorSample lastDisplayedSample;
bool hasLastAirReading = false;
bool hasLastSoilReading = false;
bool lastAirReadSucceeded = false;
bool lastSoilReadSucceeded = false;

bool deadlineReached(uint32_t now, uint32_t deadline) {
  return static_cast<int32_t>(now - deadline) >= 0;
}

bool clockIsSynchronized() {
  return time(nullptr) >= VALID_CLOCK_EPOCH;
}

#if NPK_DEMO_PUBLISH_ENABLED
bool hasPublishableNutrients(const SensorSample &sample);
#endif

void initializeBluetooth() {
  const BTStatus startStatus = BLE.begin(BLE_DEVICE_NAME);
  if (!startStatus) {
    Serial.printf("BLE initialization failed (%s)\n",
                  startStatus.toString());
    return;
  }

  bleServer = BLE.createServer();
  bleServer.onConnect([](BLEServer &, const BLEConnInfo &) {
    Serial.println("BLE client connected");
  });
  bleServer.onDisconnect([](BLEServer &, const BLEConnInfo &, uint8_t) {
    bleNotificationsEnabled.store(false, std::memory_order_relaxed);
    Serial.println("BLE client disconnected");
    bleAdvertising.start();
  });

  const BLEUUID serviceUuid(BLE_SERVICE_UUID);
  BLEService service = bleServer.createService(serviceUuid);
  bleTelemetryCharacteristic = service.createCharacteristic(
      BLEUUID(BLE_TELEMETRY_UUID),
      BLEProperty::Read | BLEProperty::Notify,
      BLEPermission::ReadOpen);
  if (!bleTelemetryCharacteristic) {
    Serial.println("BLE telemetry characteristic creation failed");
    BLE.end();
    return;
  }
  bleTelemetryCharacteristic.onSubscribe(
      [](BLECharacteristic &, const BLEConnInfo &, uint16_t value) {
        bleNotificationsEnabled.store((value & 0x0001) != 0,
                                      std::memory_order_relaxed);
      });

  const BTStatus serverStatus = bleServer.start();
  if (!serverStatus) {
    Serial.printf("BLE GATT server start failed (%s)\n",
                  serverStatus.toString());
    BLE.end();
    return;
  }

  bleAdvertising = BLE.getAdvertising();
  bleAdvertising.addServiceUUID(serviceUuid);
  bleAdvertising.setName(BLE_DEVICE_NAME);
  const BTStatus advertisingStatus = bleAdvertising.start();
  if (!advertisingStatus) {
    Serial.printf("BLE advertising failed (%s)\n",
                  advertisingStatus.toString());
    BLE.end();
    return;
  }

  bleReady = true;
  Serial.printf("BLE advertising as %s\n", BLE_DEVICE_NAME);
}

void writeLittleEndian16(uint8_t *destination, int16_t value) {
  const uint16_t bits = static_cast<uint16_t>(value);
  destination[0] = static_cast<uint8_t>(bits & 0xFF);
  destination[1] = static_cast<uint8_t>(bits >> 8);
}

void writeLittleEndianUnsigned16(uint8_t *destination, uint16_t value) {
  destination[0] = static_cast<uint8_t>(value & 0xFF);
  destination[1] = static_cast<uint8_t>(value >> 8);
}

void updateBluetoothTelemetry(const SensorSample &sample) {
  if (!bleReady) {
    return;
  }

  // 17 bytes fits the default 20-byte BLE ATT value payload.
  // All integer fields are little-endian.
  uint8_t payload[17] = {};
  const uint32_t epochSeconds =
      clockIsSynchronized() ? static_cast<uint32_t>(time(nullptr)) : 0;
  payload[0] = static_cast<uint8_t>(epochSeconds & 0xFF);
  payload[1] = static_cast<uint8_t>((epochSeconds >> 8) & 0xFF);
  payload[2] = static_cast<uint8_t>((epochSeconds >> 16) & 0xFF);
  payload[3] = static_cast<uint8_t>((epochSeconds >> 24) & 0xFF);

  constexpr int16_t INVALID_TEMPERATURE = INT16_MIN;
  constexpr uint16_t INVALID_HUMIDITY = UINT16_MAX;
  constexpr int16_t INVALID_PH = INT16_MIN;
  constexpr uint16_t INVALID_NUTRIENT = UINT16_MAX;
  uint8_t flags = 0;
  int16_t temperatureTenths = INVALID_TEMPERATURE;
  uint16_t humidityTenths = INVALID_HUMIDITY;
  int16_t phHundredths = INVALID_PH;
  uint16_t nitrogen = INVALID_NUTRIENT;
  uint16_t phosphorus = INVALID_NUTRIENT;
  uint16_t potassium = INVALID_NUTRIENT;

  if (sample.airValid) {
    flags |= 0x01;
    temperatureTenths =
        static_cast<int16_t>(lroundf(sample.airTemperature * 10.0f));
    humidityTenths =
        static_cast<uint16_t>(lroundf(sample.airHumidity * 10.0f));
  }
  if (sample.soilValid) {
    flags |= 0x02;
    phHundredths = static_cast<int16_t>(lroundf(sample.ph * 100.0f));
  }
#if NPK_DEMO_PUBLISH_ENABLED
  if (sample.soilValid && hasPublishableNutrients(sample)) {
    flags |= 0x08;
    nitrogen = static_cast<uint16_t>(lroundf(sample.nitrogen));
    phosphorus = static_cast<uint16_t>(lroundf(sample.phosphorus));
    potassium = static_cast<uint16_t>(lroundf(sample.potassium));
  }
#endif
  writeLittleEndian16(&payload[4], temperatureTenths);
  writeLittleEndianUnsigned16(&payload[6], humidityTenths);
  writeLittleEndian16(&payload[8], phHundredths);
  writeLittleEndianUnsigned16(&payload[10], nitrogen);
  writeLittleEndianUnsigned16(&payload[12], phosphorus);
  writeLittleEndianUnsigned16(&payload[14], potassium);
  payload[16] = flags;

  bleTelemetryCharacteristic.setValue(payload, sizeof(payload));
  if (bleNotificationsEnabled.load(std::memory_order_relaxed)) {
    const BTStatus notifyStatus = bleTelemetryCharacteristic.notify();
    if (!notifyStatus) {
      Serial.printf("BLE telemetry notification failed (%s)\n",
                    notifyStatus.toString());
    }
  }
}

void showStatus(const SensorSample *sample) {
  if (!oledReady) {
    return;
  }
  if (sample != nullptr) {
    lastAirReadSucceeded = sample->airValid;
    lastSoilReadSucceeded = sample->soilValid;
    if (sample->airValid) {
      lastDisplayedSample.airTemperature = sample->airTemperature;
      lastDisplayedSample.airHumidity = sample->airHumidity;
      hasLastAirReading = true;
    }
    if (sample->soilValid) {
      lastDisplayedSample.ph = sample->ph;
      lastDisplayedSample.nitrogen = sample->nitrogen;
      lastDisplayedSample.phosphorus = sample->phosphorus;
      lastDisplayedSample.potassium = sample->potassium;
      hasLastSoilReading = true;
    }
  }
  const uint32_t now = millis();
  if (sample == nullptr &&
      static_cast<uint32_t>(now - lastDisplayAt) <
          DISPLAY_REFRESH_INTERVAL_MS) {
    return;
  }
  lastDisplayAt = now;

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.println("HEJIAN SENSOR");

  display.print("WiFi ");
  display.println(WiFi.status() == WL_CONNECTED ? "CONNECTED" : "WAITING");
  display.print("MQTT ");
  display.println(mqtt.connected() ? "CONNECTED" : "WAITING");

  if (hasLastAirReading) {
    display.print(lastAirReadSucceeded ? "Air " : "Air~ ");
    display.print(lastDisplayedSample.airTemperature, 1);
    display.print("C RH ");
    display.print(lastDisplayedSample.airHumidity, 1);
    display.println("%");
  } else {
    display.println("Air --");
  }

  if (hasLastSoilReading) {
    display.print(lastSoilReadSucceeded ? "pH " : "pH~ ");
    display.println(lastDisplayedSample.ph, 2);
    display.print(lastSoilReadSucceeded ? "N " : "N~ ");
    display.print(static_cast<unsigned>(lroundf(lastDisplayedSample.nitrogen)));
    display.println(" mg/kg");
    display.print(lastSoilReadSucceeded ? "P " : "P~ ");
    display.print(
        static_cast<unsigned>(lroundf(lastDisplayedSample.phosphorus)));
    display.println(" mg/kg");
    display.print(lastSoilReadSucceeded ? "K " : "K~ ");
    display.print(static_cast<unsigned>(lroundf(lastDisplayedSample.potassium)));
    display.println(" mg/kg");
  } else {
    display.println("pH --");
    display.println("N -- mg/kg");
    display.println("P -- mg/kg");
    display.println("K -- mg/kg");
  }
  display.display();
}

bool readAir(SensorSample &sample) {
  sample.airHumidity = airSensor.readHumidity();
  sample.airTemperature = airSensor.readTemperature();

  if (isnan(sample.airTemperature) || isnan(sample.airHumidity) ||
      sample.airTemperature < -40.0f || sample.airTemperature > 80.0f ||
      sample.airHumidity < 0.0f || sample.airHumidity > 100.0f) {
    Serial.println("DHT22 read failed or returned an out-of-range value");
    return false;
  }
  return true;
}

uint16_t modbusCrc16(const uint8_t *data, size_t length) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < length; ++i) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x0001) ? (crc >> 1) ^ 0xA001 : crc >> 1;
    }
  }
  return crc;
}

uint16_t readWord(const uint8_t *data, size_t index) {
  return (static_cast<uint16_t>(data[index]) << 8) | data[index + 1];
}

bool readSoil(SensorSample &sample) {
  uint8_t request[8] = {
      SOIL_SENSOR_SLAVE_ID,
      0x03,
      static_cast<uint8_t>(SOIL_SENSOR_START_REGISTER >> 8),
      static_cast<uint8_t>(SOIL_SENSOR_START_REGISTER & 0xFF),
      static_cast<uint8_t>(SOIL_SENSOR_REGISTER_COUNT >> 8),
      static_cast<uint8_t>(SOIL_SENSOR_REGISTER_COUNT & 0xFF),
      0,
      0,
  };
  const uint16_t requestCrc = modbusCrc16(request, 6);
  request[6] = static_cast<uint8_t>(requestCrc & 0xFF);
  request[7] = static_cast<uint8_t>(requestCrc >> 8);

  while (soilSerial.available() > 0) {
    soilSerial.read();
  }
  soilSerial.write(request, sizeof(request));
  soilSerial.flush();

  constexpr size_t RESPONSE_LENGTH = 5 + SOIL_SENSOR_REGISTER_COUNT * 2;
  uint8_t response[RESPONSE_LENGTH];
  size_t received = 0;
  const uint32_t startedAt = millis();
  constexpr uint32_t RESPONSE_TIMEOUT_MS = 1500;
  while (millis() - startedAt < RESPONSE_TIMEOUT_MS &&
         received < RESPONSE_LENGTH) {
    while (soilSerial.available() > 0 && received < RESPONSE_LENGTH) {
      response[received++] = static_cast<uint8_t>(soilSerial.read());
    }
    if (received >= RESPONSE_LENGTH) {
      break;
    }
    delay(1);
  }

  if (received != RESPONSE_LENGTH ||
      response[0] != SOIL_SENSOR_SLAVE_ID || response[1] != 0x03 ||
      response[2] != SOIL_SENSOR_REGISTER_COUNT * 2) {
    Serial.printf("Modbus response missing or malformed (%u bytes)\n",
                  static_cast<unsigned>(received));
    return false;
  }

  const uint16_t receivedCrc =
      static_cast<uint16_t>(response[RESPONSE_LENGTH - 2]) |
      (static_cast<uint16_t>(response[RESPONSE_LENGTH - 1]) << 8);
  if (receivedCrc != modbusCrc16(response, RESPONSE_LENGTH - 2)) {
    Serial.println("Modbus response CRC check failed");
    return false;
  }

  const uint16_t phRaw = readWord(response, 3);
  sample.ph = phRaw / 10.0f;
  sample.nitrogen = readWord(response, 5);
  sample.phosphorus = readWord(response, 7);
  sample.potassium = readWord(response, 9);

  if (!isfinite(sample.ph) || sample.ph < PH_MIN_VALID ||
      sample.ph > PH_MAX_VALID) {
    Serial.printf("Soil pH register out of range: %.1f\n", sample.ph);
    return false;
  }

  Serial.printf("Soil pH=%.1f\n", sample.ph);
#if NPK_DEMO_PUBLISH_ENABLED
  Serial.printf("NPK demo register values=%.0f/%.0f/%.0f mg/kg\n",
                sample.nitrogen, sample.phosphorus, sample.potassium);
#else
  Serial.printf(
      "NPK registers 0x0004-0x0006 are uncalibrated f1/f2/f3: "
      "%.0f/%.0f/%.0f. They will not be published as NPK.\n",
      sample.nitrogen, sample.phosphorus, sample.potassium);
#endif
  return true;
}

bool readSample(SensorSample &sample) {
  sample.airValid = readAir(sample);
  sample.soilValid = readSoil(sample);
  return sample.airValid && sample.soilValid;
}

#if NPK_DEMO_PUBLISH_ENABLED
bool hasPublishableNutrients(const SensorSample &sample) {
  return isfinite(sample.nitrogen) && isfinite(sample.phosphorus) &&
         isfinite(sample.potassium) && sample.nitrogen >= 0.0f &&
         sample.phosphorus >= 0.0f && sample.potassium >= 0.0f &&
         sample.nitrogen <= NPK_MAX_VALID_MG_KG &&
         sample.phosphorus <= NPK_MAX_VALID_MG_KG &&
         sample.potassium <= NPK_MAX_VALID_MG_KG;
}
#endif

bool publishSample(const SensorSample &sample) {
  if (!sample.airValid || !sample.soilValid) {
    Serial.println("Invalid sensor sample; MQTT publish skipped");
    return false;
  }

#if NPK_DEMO_PUBLISH_ENABLED
  if (!hasPublishableNutrients(sample)) {
    Serial.println(
        "Demo NPK values are outside the backend range; publish skipped");
    return false;
  }
#else
  Serial.println("NPK is uncalibrated; publishing air temperature, humidity, and pH only");
#endif

  if (!mqtt.connected()) {
    Serial.println("Sensors are valid, but MQTT is disconnected");
    return false;
  }

  const time_t sampledAt = time(nullptr);
  if (sampledAt < VALID_CLOCK_EPOCH) {
    Serial.println("NTP clock is not synchronized; MQTT publish skipped");
    return false;
  }

  struct tm utcTime;
  if (gmtime_r(&sampledAt, &utcTime) == nullptr) {
    Serial.println("UTC time conversion failed");
    return false;
  }

  char timestamp[21];
  if (strftime(timestamp, sizeof(timestamp), "%Y-%m-%dT%H:%M:%SZ",
               &utcTime) != 20) {
    Serial.println("Timestamp formatting failed");
    return false;
  }

  JsonDocument packet;
  packet["device_id"] = DEVICE_ID;
  packet["sampled_at"] = timestamp;
  packet["values"]["temperature"] =
      roundf(sample.airTemperature * 10.0f) / 10.0f;
  packet["values"]["humidity"] =
      roundf(sample.airHumidity * 10.0f) / 10.0f;
  packet["values"]["ph"] = roundf(sample.ph * 100.0f) / 100.0f;
#if NPK_DEMO_PUBLISH_ENABLED
  packet["values"]["nitrogen"] = sample.nitrogen;
  packet["values"]["phosphorus"] = sample.phosphorus;
  packet["values"]["potassium"] = sample.potassium;
#endif

  char payload[MQTT_BUFFER_SIZE];
  const size_t payloadLength =
      serializeJson(packet, payload, sizeof(payload));
  if (payloadLength == 0 || payloadLength >= sizeof(payload)) {
    Serial.println("MQTT JSON serialization failed");
    return false;
  }

  String topic = MQTT_TOPIC_PREFIX;
  topic += DEVICE_ID;
  topic += MQTT_TOPIC_SUFFIX;
  const bool sent = mqtt.publish(topic, payload, false, 1);
#if NPK_DEMO_PUBLISH_ENABLED
  Serial.printf(
      "%s | air %.1fC %.1f%%RH | pH %.2f | NPK demo %.0f/%.0f/%.0f mg/kg\n",
      sent ? "MQTT QoS 1 publish succeeded" : "MQTT publish failed",
      sample.airTemperature, sample.airHumidity, sample.ph,
      sample.nitrogen, sample.phosphorus, sample.potassium);
#else
  Serial.printf("%s | air %.1fC %.1f%%RH | pH %.2f | NPK omitted\n",
                sent ? "MQTT QoS 1 partial publish succeeded"
                     : "MQTT partial publish failed",
                sample.airTemperature, sample.airHumidity, sample.ph);
#endif
  if (!sent) {
    mqtt.disconnect();
  }
  return sent;
}

void configureMqtt() {
#if MQTT_TLS_ENABLED
  secureNetwork.setCACert(MQTT_ROOT_CA_PEM);
  mqtt.begin(MQTT_HOST, MQTT_PORT, secureNetwork);
#else
  mqtt.begin(MQTT_HOST, MQTT_PORT, plainNetwork);
#endif
  mqtt.setKeepAlive(30);
  mqtt.setTimeout(5000);
  mqtt.setCleanSession(true);
}

void maintainConnections() {
  const uint32_t now = millis();
  if (WiFi.status() != WL_CONNECTED) {
    if (mqtt.connected()) {
      mqtt.disconnect();
    }
    if (wifiWasConnected) {
      Serial.println("Wi-Fi disconnected; waiting to reconnect");
      wifiWasConnected = false;
    }
    if (deadlineReached(now, nextWifiRetryAt)) {
      Serial.println("Connecting to Wi-Fi");
      WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
      nextWifiRetryAt = now + WIFI_RETRY_INTERVAL_MS;
    }
    showStatus(nullptr);
    return;
  }

  if (!wifiWasConnected) {
    wifiWasConnected = true;
    Serial.printf("Wi-Fi connected, IP %s\n",
                  WiFi.localIP().toString().c_str());
    configTime(0, 0, NTP_SERVER_1, NTP_SERVER_2);
    nextMqttRetryAt = now;
  }

  if (!clockIsSynchronized() && deadlineReached(now, nextClockLogAt)) {
    Serial.println("Waiting for NTP time sync");
    nextClockLogAt = now + 10000UL;
  }

  if (mqtt.connected()) {
    mqtt.loop();
    showStatus(nullptr);
    return;
  }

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
  Serial.println("Connecting to MQTT broker");
  if (mqtt.connect(clientId.c_str(), MQTT_USERNAME, MQTT_PASSWORD)) {
    Serial.println("MQTT connected");
  } else {
#if MQTT_TLS_ENABLED
    char tlsError[96] = {};
    const int tlsErrorCode = secureNetwork.lastError(tlsError, sizeof(tlsError));
    Serial.printf(
        "MQTT connection failed (code %d, TLS %d: %s, heap %u/%u); "
        "retry scheduled\n",
        static_cast<int>(mqtt.lastError()), tlsErrorCode, tlsError,
        static_cast<unsigned>(ESP.getFreeHeap()),
        static_cast<unsigned>(ESP.getMinFreeHeap()));
#else
    Serial.println("MQTT connection failed; retry scheduled");
#endif
    nextMqttRetryAt = millis() + MQTT_RETRY_INTERVAL_MS;
  }
  showStatus(nullptr);
}

void initializeDisplay() {
  Wire.begin(OLED_SDA_PIN, OLED_SCL_PIN);
  if (display.begin(SSD1306_SWITCHCAPVCC, OLED_I2C_ADDRESS)) {
    oledReady = true;
    Serial.println("SSD1306 OLED found at configured I2C address");
  } else {
    Serial.println("SSD1306 OLED not found");
  }
  showStatus(nullptr);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.printf("Hejian ESP32 sensor device %s\n", DEVICE_ID);

  initializeDisplay();
  airSensor.begin();

  soilSerial.begin(SOIL_SENSOR_BAUD, SERIAL_8N1,
                   MODBUS_RX_PIN, MODBUS_TX_PIN);

  configureMqtt();
  initializeBluetooth();
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  nextWifiRetryAt = millis() + WIFI_RETRY_INTERVAL_MS;
  nextSampleAt = millis() + SAMPLE_INTERVAL_MS;

#if !NPK_DEMO_PUBLISH_ENABLED
  Serial.println(
      "N/P/K publication is disabled until real values are entered in "
      "registers 0x0004-0x0006");
#endif
  Serial.printf("Sample interval %lu ms, MQTT QoS 1\n",
                static_cast<unsigned long>(SAMPLE_INTERVAL_MS));
}

void loop() {
  maintainConnections();

  const uint32_t now = millis();
  if (deadlineReached(now, nextSampleAt)) {
    nextSampleAt = now + SAMPLE_INTERVAL_MS;
    SensorSample sample;
    readSample(sample);
    showStatus(&sample);
    updateBluetoothTelemetry(sample);
    publishSample(sample);
  }

  delay(10);
}
