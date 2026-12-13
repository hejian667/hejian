"""Publish virtual sensor readings to the platform through MQTT."""

import argparse
import math
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import sleep
from uuid import uuid4

from paho.mqtt import client as mqtt
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.config import DEVICE_PATTERN
from backend.app.schemas import MqttPacket, SensorValues

CONNECT_TIMEOUT_SECONDS = 15
PUBLISH_TIMEOUT_SECONDS = 10
DEFAULT_INTERVAL_SECONDS = 5.0


class SimulatorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AGRI_",
        env_file=ROOT / ".env.local",
        env_file_encoding="utf-8-sig",
        extra="ignore",
    )

    mqtt_host: str = ""
    mqtt_port: int = Field(default=1883, ge=1, le=65535)
    mqtt_device_username: str = "esp32-device"
    mqtt_device_password: SecretStr = SecretStr("")
    mqtt_tls: bool = False
    mqtt_ca_file: Path | None = None
    simulator_devices: str = ""

    @field_validator("mqtt_ca_file")
    @classmethod
    def resolve_ca_file(cls, value: Path | None) -> Path | None:
        if value is None or value.is_absolute():
            return value
        return ROOT / value

    @property
    def virtual_device_ids(self) -> list[str]:
        return list(dict.fromkeys(
            device.strip() for device in self.simulator_devices.split(",") if device.strip()
        ))

    @model_validator(mode="after")
    def validate_virtual_devices(self):
        if any(not re.fullmatch(DEVICE_PATTERN, device) for device in self.virtual_device_ids):
            raise ValueError("AGRI_SIMULATOR_DEVICES 含无效设备编号。")
        return self


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate sensor readings locally and publish them to a registered virtual device."
    )
    parser.add_argument(
        "--device",
        help="virtual device ID configured by AGRI_SIMULATOR_DEVICES",
    )
    parser.add_argument(
        "--scenario", choices=("cycle", "heat", "normal"), default="cycle",
        help="cycle alternates temperatures, heat keeps readings hot, normal keeps them in range",
    )
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_SECONDS, help="seconds between readings")
    parser.add_argument("--count", type=int, default=0, help="number of readings, or 0 to publish until stopped")
    return parser.parse_args()


def sensor_values(sampled_at: datetime, scenario: str) -> SensorValues:
    seconds = sampled_at.timestamp()
    day_phase = (seconds + 8 * 3600) / 86400 * math.tau
    daily_wave = math.sin(day_phase - 2.1)
    short_wave = math.sin(seconds / 730)
    ripple = math.sin(seconds / 103)

    temperature = 24.8 + 3.0 * daily_wave + 0.65 * short_wave + 0.28 * ripple
    humidity = 69.1 - 6.1 * daily_wave + 1.3 * math.sin(seconds / 480) + 0.5 * ripple
    heat = 1.0 if scenario == "heat" else 0.0
    if scenario == "cycle":
        heat = max(0.0, min(1.0, (30 - abs(seconds % 120 - 60)) / 20))

    return SensorValues(
        temperature=round(temperature + (38.0 - temperature) * heat, 1),
        humidity=round(humidity + (43.0 - humidity) * heat, 1),
        ph=round(6.55 + 0.15 * math.sin(seconds / 6600) + 0.02 * short_wave, 2),
        nitrogen=round(84.0 + 5.5 * math.sin(seconds / 3200) + 2.1 * ripple, 1),
        phosphorus=round(46.0 + 3.3 * math.cos(seconds / 4100) + 1.1 * short_wave, 1),
        potassium=round(162.0 + 10.2 * math.sin(seconds / 5900) + 2.5 * ripple, 1),
    )


def connected_client(settings: SimulatorSettings) -> mqtt.Client:
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"hejian-simulator-{uuid4().hex[:12]}",
        protocol=mqtt.MQTTv311,
    )
    client.username_pw_set(settings.mqtt_device_username, settings.mqtt_device_password.get_secret_value())
    if settings.mqtt_tls:
        client.tls_set(ca_certs=str(settings.mqtt_ca_file) if settings.mqtt_ca_file else None)

    connected = Event()

    def on_connect(_client, _userdata, _flags, reason_code, _properties):
        if reason_code == 0:
            connected.set()

    client.on_connect = on_connect
    client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=30)
    client.loop_start()
    if not connected.wait(CONNECT_TIMEOUT_SECONDS):
        client.disconnect()
        client.loop_stop()
        raise RuntimeError("MQTT broker did not accept the simulator connection in time")
    return client


def publish_reading(client: mqtt.Client, device: str, scenario: str) -> None:
    sampled_at = datetime.now(UTC)
    packet = MqttPacket(
        device_id=device,
        sampled_at=sampled_at,
        values=sensor_values(sampled_at, scenario),
    )
    topic = f"hejian/devices/{device}/telemetry"
    info = client.publish(topic, packet.model_dump_json(exclude_none=True), qos=1, retain=False)
    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(f"MQTT publish failed with code {info.rc}")
    info.wait_for_publish(timeout=PUBLISH_TIMEOUT_SECONDS)
    if not info.is_published():
        raise RuntimeError("MQTT publish was not acknowledged before the timeout")
    print(f"{sampled_at.isoformat(timespec='seconds')}  {device}  {topic}")


def main() -> int:
    args = arguments()
    settings = SimulatorSettings()
    if not settings.virtual_device_ids:
        raise SystemExit("请在 .env.local 的 AGRI_SIMULATOR_DEVICES 中登记至少一个虚拟设备。")
    device = args.device or settings.virtual_device_ids[0]
    if device not in settings.virtual_device_ids:
        raise SystemExit("--device 必须登记在 AGRI_SIMULATOR_DEVICES 中。")
    if not math.isfinite(args.interval) or args.interval <= 0 or args.count < 0:
        raise SystemExit("--interval 必须大于 0，--count 必须大于或等于 0。")
    if (
        not settings.mqtt_host or not settings.mqtt_device_username
        or not settings.mqtt_device_password.get_secret_value()
    ):
        raise SystemExit("请在 .env.local 配置 MQTT 地址、设备用户名和设备密码。")

    client = connected_client(settings)
    print(
        f"已连接 MQTT {settings.mqtt_host}:{settings.mqtt_port}，设备 {device}，"
        f"场景 {args.scenario}。按 Ctrl+C 停止。"
    )
    sent = 0
    try:
        while args.count == 0 or sent < args.count:
            publish_reading(client, device, args.scenario)
            sent += 1
            if args.count == 0 or sent < args.count:
                sleep(args.interval)
    except KeyboardInterrupt:
        print("\n模拟器已停止。")
    finally:
        client.disconnect()
        client.loop_stop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"MQTT 模拟器启动失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
