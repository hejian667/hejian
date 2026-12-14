#include <Arduino.h>
#include <DHT.h>

// ZTS-3002 THNPKPH read-only bench test.
// UART2 uses GPIO16 as RX and GPIO17 as TX.
// This assumes the TTL-to-RS485 board handles direction automatically.
// If the board exposes DE/RE, tie them together and set this to that GPIO.
constexpr int RS485_DIRECTION_PIN = -1;
constexpr int DHT_PIN = 18;
constexpr uint32_t SENSOR_SAMPLE_INTERVAL_MS = 2500;

constexpr uint8_t SENSOR_ADDRESS = 0x01;
constexpr uint16_t FIRST_REGISTER = 0x0003;
constexpr uint16_t REGISTER_COUNT = 4;
constexpr uint32_t SENSOR_BAUD = 4800;
constexpr uint32_t RESPONSE_TIMEOUT_MS = 1500;

DHT dht(DHT_PIN, DHT22);

uint16_t modbusCrc16(const uint8_t *data, size_t length) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < length; ++i) {
    crc ^= data[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      if (crc & 0x0001) {
        crc = (crc >> 1) ^ 0xA001;
      } else {
        crc >>= 1;
      }
    }
  }
  return crc;
}

uint16_t readWord(const uint8_t *data, size_t index) {
  return (static_cast<uint16_t>(data[index]) << 8) | data[index + 1];
}

void printHexFrame(const uint8_t *data, size_t length) {
  for (size_t i = 0; i < length; ++i) {
    if (data[i] < 0x10) {
      Serial.print('0');
    }
    Serial.print(data[i], HEX);
    if (i + 1 < length) {
      Serial.print(' ');
    }
  }
  Serial.println();
}

void pollSensor() {
  uint8_t request[8] = {
    SENSOR_ADDRESS,
    0x03,
    static_cast<uint8_t>(FIRST_REGISTER >> 8),
    static_cast<uint8_t>(FIRST_REGISTER & 0xFF),
    static_cast<uint8_t>(REGISTER_COUNT >> 8),
    static_cast<uint8_t>(REGISTER_COUNT & 0xFF),
    0,
    0
  };

  const uint16_t requestCrc = modbusCrc16(request, 6);
  request[6] = static_cast<uint8_t>(requestCrc & 0xFF);
  request[7] = static_cast<uint8_t>(requestCrc >> 8);

  while (Serial2.available() > 0) {
    Serial2.read();
  }

  if (RS485_DIRECTION_PIN >= 0) {
    digitalWrite(RS485_DIRECTION_PIN, HIGH);
    delayMicroseconds(50);
  }
  Serial2.write(request, sizeof(request));
  Serial2.flush();
  if (RS485_DIRECTION_PIN >= 0) {
    delayMicroseconds(200);
    digitalWrite(RS485_DIRECTION_PIN, LOW);
  }

  uint8_t response[16];
  size_t received = 0;
  const uint32_t startedAt = millis();
  while (millis() - startedAt < RESPONSE_TIMEOUT_MS && received < sizeof(response)) {
    while (Serial2.available() > 0 && received < sizeof(response)) {
      response[received++] = static_cast<uint8_t>(Serial2.read());
    }
    if (received >= 13) {
      break;
    }
    delay(1);
  }

  if (received == 0) {
    Serial.println("No response");
    return;
  }

  Serial.print("RX ");
  printHexFrame(response, received);

  if (received != 13 || response[0] != SENSOR_ADDRESS || response[1] != 0x03 ||
      response[2] != 8) {
    Serial.println("Unexpected Modbus response");
    return;
  }

  const uint16_t receivedCrc =
      static_cast<uint16_t>(response[11]) |
      (static_cast<uint16_t>(response[12]) << 8);
  const uint16_t calculatedCrc = modbusCrc16(response, 11);
  if (receivedCrc != calculatedCrc) {
    Serial.println("CRC error");
    return;
  }

  const uint16_t phRaw = readWord(response, 3);
  const uint16_t nitrogen = readWord(response, 5);
  const uint16_t phosphorus = readWord(response, 7);
  const uint16_t potassium = readWord(response, 9);

  Serial.print("pH=");
  Serial.print(phRaw / 10.0f, 1);
  Serial.print(", N=");
  Serial.print(nitrogen);
  Serial.print(", P=");
  Serial.print(phosphorus);
  Serial.print(", K=");
  Serial.println(potassium);
}

void setup() {
  Serial.begin(115200);
  if (RS485_DIRECTION_PIN >= 0) {
    pinMode(RS485_DIRECTION_PIN, OUTPUT);
    digitalWrite(RS485_DIRECTION_PIN, LOW);
  }
  dht.begin();
  Serial2.begin(SENSOR_BAUD, SERIAL_8N1, 16, 17);
  delay(500);
  Serial.println();
  Serial.println("ESP32 read-only Modbus and DHT22 test");
  Serial.println("Reading holding registers 0x0003 through 0x0006");
  Serial.println("DHT22 data pin is GPIO18");
}

void loop() {
  pollSensor();

  const float humidity = dht.readHumidity();
  const float temperatureC = dht.readTemperature();
  if (isnan(humidity) || isnan(temperatureC)) {
    Serial.println("DHT22 read failed");
  } else {
    Serial.print("DHT22 temperature=");
    Serial.print(temperatureC, 1);
    Serial.print(" C, humidity=");
    Serial.print(humidity, 1);
    Serial.println(" %");
  }

  delay(SENSOR_SAMPLE_INTERVAL_MS);
}
