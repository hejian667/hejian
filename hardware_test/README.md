# ESP32 hardware diagnostics

These standalone Arduino sketches help isolate the sensors and display from the
main firmware.

| Sketch | Use |
| --- | --- |
| `esp32_dht22_oled_diagnostic` | Check the DHT22 and OLED without polling the soil probe |
| `esp32_npk_modbus_readonly` | Read pH and registers `0x0004`–`0x0006` over Modbus and print DHT22 values |
| `esp32_oled_sensor_test` | Check the OLED, DHT22, and soil probe together |

Open a sketch folder in Arduino IDE and install the Adafruit DHT, Adafruit
Unified Sensor, Adafruit GFX, and Adafruit SSD1306 libraries as needed. Use a
classic ESP32-WROOM-32 board. The sketches use GPIO 18 for DHT22, GPIO 21/22
for OLED I²C, and GPIO 16/17 for RS485 UART2.

The Modbus sketches read holding registers `0x0003`–`0x0006` with function code
`03`, 4800 baud, 8N1, and slave address 1. They do not write to the sensor.
They assume the TTL-to-RS485 module handles direction automatically. For a
manual DE/RE module, connect DE and `/RE` together and set
`RS485_DIRECTION_PIN` to the GPIO used for direction control.

Power the probe from its rated supply and connect its supply ground, the
RS485-module ground, and ESP32 ground together. Follow the probe manual for
the A/B and power wire assignments.
