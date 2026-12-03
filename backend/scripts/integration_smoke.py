"""用真实 MQTT 和 InfluxDB 验证本地硬件模式部署链路。"""

import argparse
import json
import sys
from threading import Event
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from paho.mqtt import client as mqtt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.telemetry import TOPIC_ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--device")
    args = parser.parse_args()
    settings = Settings()
    device = args.device or settings.device_ids[0]
    if device not in settings.device_ids:
        raise SystemExit("测试设备不在 AGRI_DEVICES 白名单中")
    if not (settings.mqtt_host and settings.influx_url and settings.influx_token):
        raise SystemExit("需在 .env.local 配置可用 MQTT 和 InfluxDB 服务")

    packet = {
        "device_id": device,
        "sampled_at": datetime.now(UTC).isoformat(),
        "values": {
            "temperature": 25.4, "humidity": 72.1, "ph": 6.42,
            "nitrogen": 86, "phosphorus": 44, "potassium": 158,
        },
    }
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"hejian-smoke-{int(time.time())}", protocol=mqtt.MQTTv311,
    )
    connected = Event()

    def on_connect(_client, _userdata, _flags, reason_code, _properties):
        if not reason_code.is_failure:
            connected.set()

    client.on_connect = on_connect
    if settings.mqtt_device_username:
        client.username_pw_set(settings.mqtt_device_username, settings.mqtt_device_password)
    if settings.mqtt_tls:
        client.tls_set(ca_certs=settings.mqtt_ca_file)
    client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=15)
    client.loop_start()
    try:
        if not connected.wait(timeout=8):
            raise SystemExit("ESP32 模拟设备无法连接 MQTT Broker")
        message = client.publish(
            f"{TOPIC_ROOT}/{device}/telemetry", json.dumps(packet), qos=1, retain=False
        )
        message.wait_for_publish(timeout=8)
        if message.rc != mqtt.MQTT_ERR_SUCCESS:
            raise SystemExit("MQTT 发布失败")
    finally:
        client.disconnect()
        client.loop_stop()

    expected = datetime.fromisoformat(packet["sampled_at"])
    with httpx.Client(base_url=args.base_url, timeout=8) as browser:
        for _attempt in range(10):
            monitor = browser.get(
                "/api/monitor",
                params={"mode": "hardware", "device": device, "hours": "1"},
            )
            if monitor.status_code != 200:
                raise SystemExit(f"硬件监测请求失败：{monitor.status_code} {monitor.text}")
            report = monitor.json()["data"]
            actual = datetime.fromisoformat(report["latest"]["sampled_at"].replace("Z", "+00:00")) if report["latest"] else None
            if actual == expected and report["broker_connected"] and report["status"] == "live":
                break
            time.sleep(0.4)
        else:
            raise SystemExit("硬件消息尚未显示为最新有效采样，检查 EMQX ACL、InfluxDB 和服务端日志")

        response = browser.post(
            "/api/predictions",
            json={
                "source": "hardware", "device_id": device, "crop": "rice",
                "rainfall": 165, "pesticide_kg_ha": 0.25,
            },
        )
        if response.status_code != 201:
            raise SystemExit(f"硬件预测失败：{response.status_code} {response.text}")
        result = response.json()["data"]
        if result["sampled_at"].replace("Z", "+00:00") != expected.isoformat():
            raise SystemExit("预测结果没有使用刚才发送的硬件采样")
        if result["features"]["rainfall"] != 165 or result["model_data"] != "kaggle":
            raise SystemExit("预测结果未使用设置的降雨量或 Kaggle 模型")
        if result["pesticide_kg_ha"] != 0.25 or not result["optimization_advice"]:
            raise SystemExit("产量预测未返回预期的农药用量和种植建议")

        history = browser.get("/api/predictions", params={"source": "hardware", "limit": 1})
        if history.status_code != 200 or history.json()["data"]["total"] < 1:
            raise SystemExit("硬件预测没有写入历史记录")
        print(json.dumps({
            "status": "ok",
            "device_id": device,
            "sampled_at": result["sampled_at"],
            "recommendations": result["recommendations"],
            "yield_kg_ha": result["yield_kg_ha"],
            "history_total": history.json()["data"]["total"],
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
