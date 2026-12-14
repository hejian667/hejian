#include <Arduino.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <DHT.h>
#include <Wire.h>

// Standalone hardware test for the 0.96-inch 128x64 SSD1306 OLED,
// DHT22, and the ZTS-3002 THNPKPH sensor.
// This sketch is kept separate from the repository application firmware.
constexpr int OLED_SDA_PIN = 21;
constexpr int OLED_SCL_PIN = 22;
constexpr int OLED_RESET_PIN = -1;
constexpr int OLED_WIDTH = 128;
constexpr int OLED_HEIGHT = 64;

constexpr int DHT_PIN = 18;
constexpr int RS485_RX_PIN = 16;
constexpr int RS485_TX_PIN = 17;
// The current TTL-to-RS485 board is assumed to control transmit direction
// automatically. For a manual DE/RE board, set this to its control GPIO.
constexpr int RS485_DIRECTION_PIN = -1;

constexpr uint32_t SENSOR_SAMPLE_INTERVAL_MS = 2500;
constexpr uint8_t SENSOR_ADDRESS = 0x01;
constexpr uint16_t FIRST_REGISTER = 0x0003;
constexpr uint16_t REGISTER_COUNT = 4;
constexpr uint32_t SENSOR_BAUD = 4800;
constexpr uint32_t RESPONSE_TIMEOUT_MS = 1500;

Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, OLED_RESET_PIN);
DHT dht(DHT_PIN, DHT22);

struct Readings {
  bool oledReady = false;
  bool soilOk = false;
  bool dhtOk = false;
  float ph = NAN;
  uint16_t nitrogen = 0;
  uint16_t phosphorus = 0;
  uint16_t potassium = 0;
  float temperatureC = NAN;
  float humidity = NAN;
};

Readings readings;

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

bool findOledAddress(uint8_t &address) {
  constexpr uint8_t candidates[] = {0x3C, 0x3D};
  for (uint8_t candidate : candidates) {
    Wire.beginTransmission(candidate);
    if (Wire.endTransmission() == 0) {
      address = candidate;
      return true;
    }
  }
  return false;
}

void drawScreen() {
  if (!readings.oledReady) {
    return;
  }

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.print("ESP32 SENSOR TEST");
  display.drawFastHLine(0, 10, OLED_WIDTH, SSD1306_WHITE);

  display.setCursor(0, 13);
  display.print("Air ");
  if (readings.dhtOk) {
    display.print(readings.temperatureC, 1);
    display.print("C  ");
    display.print(readings.humidity, 1);
    display.print("%");
  } else {
    display.print("DHT22 ERROR");
  }

  display.setCursor(0, 24);
  display.print("pH ");
  if (readings.soilOk) {
    display.print(readings.ph, 1);
  } else {
    display.print("--");
  }

  display.setCursor(0, 35);
  display.print("N ");
  if (readings.soilOk) {
    display.print(readings.nitrogen);
  } else {
    display.print("--");
  }
  display.print("  P ");
  if (readings.soilOk) {
    display.print(readings.phosphorus);
  } else {
    display.print("--");
  }
  display.print("  K ");
  if (readings.soilOk) {
    display.print(readings.potassium);
  } else {
    display.print("--");
  }

  display.setCursor(0, 49);
  display.print("485 ");
  display.print(readings.soilOk ? "OK" : "NO DATA");
  display.print("   DHT ");
  display.print(readings.dhtOk ? "OK" : "ERROR");
  display.display();
}

bool pollSensor() {
  readings.soilOk = false;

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
    return false;
  }

  Serial.print("RX ");
  printHexFrame(response, received);

  if (received != 13 || response[0] != SENSOR_ADDRESS || response[1] != 0x03 ||
      response[2] != 8) {
    Serial.println("Unexpected Modbus response");
    return false;
  }

  const uint16_t receivedCrc =
      static_cast<uint16_t>(response[11]) |
      (static_cast<uint16_t>(response[12]) << 8);
  if (receivedCrc != modbusCrc16(response, 11)) {
    Serial.println("CRC error");
    return false;
  }

  readings.ph = readWord(response, 3) / 10.0f;
  readings.nitrogen = readWord(response, 5);
  readings.phosphorus = readWord(response, 7);
  readings.potassium = readWord(response, 9);
  readings.soilOk = true;

  Serial.print("pH=");
  Serial.print(readings.ph, 1);
  Serial.print(", N=");
  Serial.print(readings.nitrogen);
  Serial.print(", P=");
  Serial.print(readings.phosphorus);
  Serial.print(", K=");
  Serial.println(readings.potassium);
  return true;
}

void readDht22() {
  readings.humidity = dht.readHumidity();
  readings.temperatureC = dht.readTemperature();
  readings.dhtOk = !isnan(readings.humidity) && !isnan(readings.temperatureC);

  if (!readings.dhtOk) {
    Serial.println("DHT22 read failed");
    return;
  }

  Serial.print("DHT22 temperature=");
  Serial.print(readings.temperatureC, 1);
  Serial.print(" C, humidity=");
  Serial.print(readings.humidity, 1);
  Serial.println(" %");
}

void setup() {
  Serial.begin(115200);
  if (RS485_DIRECTION_PIN >= 0) {
    pinMode(RS485_DIRECTION_PIN, OUTPUT);
    digitalWrite(RS485_DIRECTION_PIN, LOW);
  }

  Wire.begin(OLED_SDA_PIN, OLED_SCL_PIN);
  uint8_t oledAddress = 0;
  if (findOledAddress(oledAddress) &&
      display.begin(SSD1306_SWITCHCAPVCC, oledAddress)) {
    readings.oledReady = true;
    Serial.print("SSD1306 OLED found at 0x");
    Serial.println(oledAddress, HEX);
  } else {
    Serial.println("OLED not found at I2C address 0x3C or 0x3D");
  }

  dht.begin();
  Serial2.begin(SENSOR_BAUD, SERIAL_8N1, RS485_RX_PIN, RS485_TX_PIN);
  delay(500);
  Serial.println();
  Serial.println("ESP32 OLED, DHT22, and read-only Modbus test");
  Serial.println("OLED I2C: SDA GPIO21, SCK/SCL GPIO22");
  Serial.println("Modbus: GPIO16 RX, GPIO17 TX, 4800 8N1");
  drawScreen();
}

void loop() {
  readDht22();
  pollSensor();
  drawScreen();
  delay(SENSOR_SAMPLE_INTERVAL_MS);
}
