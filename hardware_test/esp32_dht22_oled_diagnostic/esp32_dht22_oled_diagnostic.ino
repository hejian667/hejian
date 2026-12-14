#include <Arduino.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <DHT.h>
#include <Wire.h>

// Isolated DHT22 diagnostic. Keeps the OLED connected and removes RS485 polling.
constexpr int OLED_SDA_PIN = 21;
constexpr int OLED_SCL_PIN = 22;
constexpr int OLED_RESET_PIN = -1;
constexpr int OLED_WIDTH = 128;
constexpr int OLED_HEIGHT = 64;
constexpr int DHT_PIN = 18;
constexpr uint32_t SAMPLE_INTERVAL_MS = 2500;

Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, OLED_RESET_PIN);
DHT dht(DHT_PIN, DHT22);

bool oledReady = false;
bool lastReadOk = false;
float temperatureC = NAN;
float humidity = NAN;
uint32_t goodReads = 0;
uint32_t failedReads = 0;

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

void refreshDisplay() {
  if (!oledReady) {
    return;
  }

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.print("DHT22 DIAGNOSTIC");

  display.setCursor(0, 12);
  display.print("Read: ");
  display.print(lastReadOk ? "OK" : "FAILED");

  display.setCursor(0, 24);
  display.print("Temp: ");
  if (lastReadOk) {
    display.print(temperatureC, 1);
    display.print(" C");
  } else {
    display.print("--");
  }

  display.setCursor(0, 36);
  display.print("RH:   ");
  if (lastReadOk) {
    display.print(humidity, 1);
    display.print(" %");
  } else {
    display.print("--");
  }

  display.setCursor(0, 50);
  display.print("OK ");
  display.print(goodReads);
  display.print("  Fail ");
  display.print(failedReads);
  display.display();
}

void sampleDht22() {
  humidity = dht.readHumidity();
  temperatureC = dht.readTemperature();
  lastReadOk = !isnan(humidity) && !isnan(temperatureC);

  if (!lastReadOk) {
    ++failedReads;
    Serial.println("DHT22 read failed");
    refreshDisplay();
    return;
  }

  ++goodReads;
  Serial.print("DHT22 temperature=");
  Serial.print(temperatureC, 1);
  Serial.print(" C, humidity=");
  Serial.print(humidity, 1);
  Serial.print(" %, good=");
  Serial.print(goodReads);
  Serial.print(", failed=");
  Serial.println(failedReads);
  refreshDisplay();
}

void setup() {
  Serial.begin(115200);
  Wire.begin(OLED_SDA_PIN, OLED_SCL_PIN);

  uint8_t oledAddress = 0;
  if (findOledAddress(oledAddress) &&
      display.begin(SSD1306_SWITCHCAPVCC, oledAddress)) {
    oledReady = true;
    Serial.print("SSD1306 OLED found at 0x");
    Serial.println(oledAddress, HEX);
  } else {
    Serial.println("OLED not found at I2C address 0x3C or 0x3D");
  }

  dht.begin();
  Serial.println("DHT22-only diagnostic, GPIO18, 2500 ms interval");
  sampleDht22();
}

void loop() {
  static uint32_t lastSampleAt = millis();
  if (millis() - lastSampleAt >= SAMPLE_INTERVAL_MS) {
    lastSampleAt = millis();
    sampleDht22();
  }
}
