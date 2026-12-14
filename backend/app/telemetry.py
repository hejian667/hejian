"""MQTT 清洗入库、监测推送、阈值告警和模拟采样。"""

import asyncio
import json
import logging
import math
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import islice
from threading import Event, Lock
from time import time

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
from paho.mqtt import client as mqtt
from pydantic import ValidationError

from .config import Settings
from .schemas import (
    FEATURES, AlertHistory, AlertSample, DemoScenario, FallbackReason, MonitorDevice, MonitorMode, MonitorResponse,
    MqttPacket, Reading, SensorHistory, TelemetryValues, ThresholdAlert,
)

log = logging.getLogger(__name__)
SAMPLE_SECONDS = 5
DEMO_DEVICE_ID = "demo-field"
TOPIC_ROOT = "hejian/devices"
MEASUREMENT = "field_sample"
SENSOR_FIELDS = [*FEATURES, "rainfall"]
HISTORY_WINDOW_MINUTES = {1: 1, 6: 5, 24: 15}


def simulation_device_id(plot_id: str | None) -> str:
    return f"sim-{plot_id[:28]}" if plot_id else DEMO_DEVICE_ID


@dataclass(frozen=True)
class TelemetryTarget:
    device: str | None
    plot_id: str | None = None

    def store_options(self) -> dict[str, str]:
        return {"plot_id": self.plot_id} if self.plot_id else {}


def simulated_sample(
    sampled_at: datetime, *, heat: float | None = None, plot_id: str | None = None,
) -> Reading:
    # 同一时间片返回同一条样本。切换时间窗和页面时，曲线不会重新抽样。
    seconds = sampled_at.timestamp()
    # 用稳定的地块 ID 调整采样曲线，保留旧版无地块参数时的示范数据。
    offset = (int(plot_id[:8], 16) / 16**8 - 0.5) if plot_id else 0
    phase_seconds = seconds + offset * 7200
    day_phase = (phase_seconds + 8 * 3600) / 86400 * math.tau
    long_wave = math.sin(day_phase - 2.1)
    short_wave = math.sin(phase_seconds / 730)
    ripple = math.sin(phase_seconds / 103)
    temperature = 24.8 + 3.0 * long_wave + 0.65 * short_wave + 0.28 * ripple
    humidity = 69.1 - 6.1 * long_wave + 1.3 * math.sin(seconds / 480) + 0.5 * ripple
    # 缩短高温过程的时间尺度，现场演示时每两分钟可看到一次告警及恢复。
    if heat is None:
        heat = max(0.0, min(1.0, (30 - abs((seconds + offset * 120) % 120 - 60)) / 20))
    return Reading(
        sampled_at=sampled_at,
        temperature=round(temperature + (38.0 - temperature) * heat, 1),
        humidity=round(humidity + (43.0 - humidity) * heat, 1),
        ph=round(6.55 + 0.15 * math.sin(phase_seconds / 6600) + 0.02 * short_wave, 2),
        nitrogen=round(84.0 + 20 * offset + 5.5 * math.sin(phase_seconds / 3200) + 2.1 * ripple, 1),
        phosphorus=round(46.0 + 12 * offset + 3.3 * math.cos(phase_seconds / 4100) + 1.1 * short_wave, 1),
        potassium=round(162.0 + 40 * offset + 10.2 * math.sin(phase_seconds / 5900) + 2.5 * ripple, 1),
        rainfall=round(155.0 + 18 * offset + 25.0 * math.sin(phase_seconds / 86400), 1),
    )


def simulation_time(now: datetime) -> datetime:
    rounded = int(now.timestamp()) // SAMPLE_SECONDS * SAMPLE_SECONDS
    return datetime.fromtimestamp(rounded, UTC)


def monitor_simulation(
    now: datetime, hours: int, scenario: DemoScenario = "cycle", *, plot_id: str | None = None,
) -> MonitorResponse:
    sampled_at = simulation_time(now)
    step = timedelta(minutes=hours)
    # 已结束的时间桶采用桶内最后一条模拟记录，新桶始终显示当前采样。
    step_seconds = int(step.total_seconds())
    bucket_start = int(sampled_at.timestamp()) // step_seconds * step_seconds
    previous_bucket_end = datetime.fromtimestamp(bucket_start - SAMPLE_SECONDS, UTC)
    # 场景只作用于当前连接的最近采样。历史时间桶沿用按时间生成的模拟曲线。
    heat = {"heat": 1.0, "normal": 0.0}.get(scenario)
    recent = [
        simulated_sample(sampled_at - timedelta(seconds=i * SAMPLE_SECONDS), heat=heat, plot_id=plot_id)
        for i in range(5)
    ]
    latest = recent[0]
    return MonitorResponse(
        mode="simulated", device_id=simulation_device_id(plot_id), plot_id=plot_id, status="live", broker_connected=False,
        latest=latest,
        recent=recent,
        series=[
            simulated_sample(previous_bucket_end - step * i, plot_id=plot_id) for i in range(59, -1, -1)
        ] + [latest],
    )


def simulated_range(start: datetime, end: datetime, plot_id: str | None = None) -> Iterator[Reading]:
    step = timedelta(seconds=SAMPLE_SECONDS)
    sampled_at = simulation_time(end)
    if sampled_at >= end:
        sampled_at -= step
    while sampled_at >= start:
        yield simulated_sample(sampled_at, plot_id=plot_id)
        sampled_at -= step


def threshold_alerts(
    values: TelemetryValues | None, thresholds: dict[str, tuple[float, float]],
) -> list[ThresholdAlert]:
    if values is None:
        return []
    alerts = []
    for metric, (lower, upper) in thresholds.items():
        value = getattr(values, metric)
        if value is None:
            continue
        if value < lower:
            alerts.append(ThresholdAlert(metric=metric, direction="low", value=value, limit=lower))
        elif value > upper:
            alerts.append(ThresholdAlert(metric=metric, direction="high", value=value, limit=upper))
    return alerts


class StoreUnavailable(RuntimeError):
    pass


class InfluxStore:
    def __init__(self, settings: Settings):
        self.bucket = settings.influx_bucket
        self.thresholds = settings.alert_thresholds.model_dump()
        self.client = InfluxDBClient(
            url=settings.influx_url, token=settings.influx_token, org=settings.influx_org, timeout=3500,
        )
        self.writer = self.client.write_api(write_options=SYNCHRONOUS)
        self.reader = self.client.query_api()

    def write(self, packet: MqttPacket, *, plot_id: str | None = None):
        # 地块由采样时的绑定决定，QoS 1 补发仍落在原地块及原时序点。
        point = Point(MEASUREMENT).tag("device_id", packet.device_id)
        if plot_id is not None:
            point.tag("plot_id", plot_id)
        for key, value in packet.values.model_dump(exclude_none=True).items():
            point.field(key, value)
        # 一条点记录同时保存采样、来源和当时的告警阈值，重复交付沿用同一个时序点。
        alerts = threshold_alerts(packet.values, self.thresholds)
        point.field("source", "hardware")
        point.field("alerts", json.dumps([alert.model_dump() for alert in alerts], separators=(",", ":")))
        # 纳秒写入使用整数换算，保留样本原有的微秒精度。
        point.time(packet.sampled_at, WritePrecision.NS)
        self.writer.write(bucket=self.bucket, record=point)

    def _query_records(
        self, device: str | None, start: datetime | timedelta, end: datetime | None,
        operations: str, *, plot_id: str | None = None, **params,
    ):
        window = "range(start: startTime, stop: endTime)" if end is not None else "range(start: startTime)"
        device_filter = " and r.device_id == deviceId" if device is not None else ""
        plot_filter = "exists r.plot_id and r.plot_id == plotId" if plot_id is not None else "not exists r.plot_id"
        query = f"""
            from(bucket: bucketName)
            |> {window}
            |> filter(fn: (r) => r._measurement == measurementName{device_filter} and {plot_filter})
            {operations}
        """
        try:
            tables = self.reader.query(query, params={
                "bucketName": self.bucket, "measurementName": MEASUREMENT, "deviceId": device,
                "plotId": plot_id, "startTime": start, "endTime": end, **params,
            })
        except Exception as error:
            log.warning("InfluxDB 查询失败 (%s)", type(error).__name__)
            raise StoreUnavailable("无法读取时序数据库") from error
        return [record for table in tables for record in table.records]

    def _readings(
        self, device: str | None, start: datetime | timedelta, end: datetime | None = None,
        *, interval: timedelta | None = None, limit: int | None = None, plot_id: str | None = None,
    ) -> list[Reading]:
        aggregate = (
            '|> aggregateWindow(every: sampleInterval, fn: last, createEmpty: false, timeSrc: "_time")'
            if interval else ""
        )
        newest = '|> sort(columns: ["_time"], desc: true) |> limit(n: resultLimit)' if limit else '|> sort(columns: ["_time"])'
        required = " and ".join(f"exists r.{name}" for name in ("temperature", "humidity", "ph"))
        operations = f"""
            |> filter(fn: (r) => contains(value: r._field, set: sensorFields))
            {aggregate}
            |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
            |> filter(fn: (r) => {required})
            |> group()
            {newest}
        """
        records = self._query_records(
            device, start, end, operations, plot_id=plot_id, sensorFields=SENSOR_FIELDS,
            sampleInterval=interval, resultLimit=limit,
        )
        try:
            return [
                Reading(
                    sampled_at=record.get_time(), rainfall=record.values.get("rainfall"),
                    **{key: record.values.get(key) for key in FEATURES},
                )
                for record in records
            ]
        except ValidationError as error:
            raise StoreUnavailable("时序数据库包含无效采样") from error

    def recent(self, device: str, count: int = 5, *, plot_id: str | None = None) -> list[Reading]:
        return self._readings(device, -timedelta(days=7), limit=count, plot_id=plot_id)

    def series(self, device: str, hours: int, *, plot_id: str | None = None) -> list[Reading]:
        # 以实际采样时刻绘制每个时间桶的末条有效数据。
        return self._readings(
            device, -timedelta(hours=hours), plot_id=plot_id,
            interval=timedelta(minutes=HISTORY_WINDOW_MINUTES[hours]),
        )

    def readings(
        self, device: str | None, start: datetime, end: datetime, limit: int, *, plot_id: str | None = None,
    ) -> list[Reading]:
        return self._readings(device, start, end, limit=limit, plot_id=plot_id)

    def alerts(
        self, device: str | None, start: datetime, end: datetime, limit: int, *, plot_id: str | None = None,
    ) -> list[AlertSample]:
        operations = """
            |> filter(fn: (r) => r._field == "alerts")
            |> filter(fn: (r) => r._value != "[]")
            |> group()
            |> sort(columns: ["_time"], desc: true)
            |> limit(n: resultLimit)
        """
        records = self._query_records(device, start, end, operations, plot_id=plot_id, resultLimit=limit)
        try:
            return [
                AlertSample(sampled_at=record.get_time(), alerts=json.loads(record.get_value()))
                for record in records
            ]
        except (ValidationError, ValueError, TypeError) as error:
            raise StoreUnavailable("时序数据库包含无效告警记录") from error

    def counts(self, plot_id: str, start: datetime, end: datetime) -> tuple[int, int]:
        # 每个完整样本含一个温度字段，告警字段存储该样本的全部告警。
        operations = """
            |> filter(fn: (r) => r._field == "temperature" or r._field == "alerts")
            |> filter(fn: (r) => r._field == "temperature" or string(v: r._value) != "[]")
            |> group(columns: ["_field"])
            |> count()
        """
        counts = {
            record.get_field(): record.get_value()
            for record in self._query_records(None, start, end, operations, plot_id=plot_id)
        }
        return counts.get("temperature", 0), counts.get("alerts", 0)

    def close(self):
        self.client.close()


class MqttIngestor:
    def __init__(
        self, settings: Settings, store: InfluxStore,
        on_saved: Callable[[MqttPacket, str | None], None] | None = None,
        resolve_plot: Callable[[MqttPacket], str | None] | None = None,
    ):
        self.settings = settings
        self.store = store
        self.on_saved = on_saved
        self.resolve_plot = resolve_plot
        self.device_ids = set(settings.device_ids)
        self.connected = Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
        self.client.on_connect = self._on_connect
        self.client.on_subscribe = self._on_subscribe
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=20)
        if settings.mqtt_username:
            self.client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        if settings.mqtt_tls:
            self.client.tls_set(ca_certs=settings.mqtt_ca_file)

    def start(self):
        self.client.connect_async(self.settings.mqtt_host, self.settings.mqtt_port, keepalive=30)
        self.client.loop_start()

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()

    def _on_connect(self, client, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            log.warning("MQTT 连接被拒绝：%s", reason_code)
            return
        subscriptions = [(f"{TOPIC_ROOT}/{device}/telemetry", 1) for device in self.settings.device_ids]
        client.subscribe(subscriptions)

    def _on_subscribe(self, _client, _userdata, _mid, reasons, _properties):
        if len(reasons) == len(self.device_ids) and all(reason == 1 for reason in reasons):
            self.connected.set()
            log.info("MQTT 订阅已建立")
        else:
            log.warning("MQTT 未获准订阅全部设备的 QoS 1 主题，请检查 EMQX 授权")

    def _on_disconnect(self, _client, _userdata, _flags, _reason, _properties):
        self.connected.clear()

    def _on_message(self, _client, _userdata, message):
        if message.qos != 1:
            log.warning("忽略非 QoS 1 的 MQTT 采样")
            return
        if len(message.payload) > 2048:
            log.warning("忽略超过 2 KiB 的 MQTT 消息")
            return
        try:
            packet = MqttPacket.model_validate_json(message.payload)
        except ValidationError:
            log.warning("忽略格式或读数无效的 MQTT 消息")
            return
        expected_topic = f"{TOPIC_ROOT}/{packet.device_id}/telemetry"
        now = datetime.now(UTC)
        if packet.device_id not in self.device_ids or message.topic != expected_topic:
            log.warning("忽略设备编号与主题不符的 MQTT 消息")
            return
        if not now - timedelta(days=7) <= packet.sampled_at <= now + timedelta(seconds=30):
            log.warning("忽略时钟偏差超出范围的 MQTT 消息")
            return
        try:
            plot_id = self.resolve_plot(packet) if self.resolve_plot else None
            options = {"plot_id": plot_id} if plot_id else {}
            self.store.write(packet, **options)
        except Exception as error:
            log.warning("MQTT 采样归档失败 (%s)，请检查业务库与 InfluxDB", type(error).__name__)
            return
        if self.on_saved is not None:
            self.on_saved(packet, plot_id)


class Telemetry:
    def __init__(self, settings: Settings, resolve_plot: Callable[[MqttPacket], str | None] | None = None):
        self.settings = settings
        self.store = InfluxStore(settings) if settings.influx_url and settings.influx_token else None
        self.ingestor = (
            MqttIngestor(settings, self.store, self._sample_saved, resolve_plot)
            if settings.mqtt_host and self.store else None
        )
        self.thresholds = settings.alert_thresholds.model_dump()
        self._latest: dict[TelemetryTarget, Reading] = {}
        self._latest_lock = Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._listeners: dict[TelemetryTarget, set[asyncio.Event]] = {}

    def start(self):
        self._loop = asyncio.get_running_loop()
        if self.ingestor:
            self.ingestor.start()

    def _sample_saved(self, packet: MqttPacket, plot_id: str | None):
        # Paho 在独立线程回调。HTTP 和 WebSocket 只读完整的已入库采样。
        reading = Reading(sampled_at=packet.sampled_at, **packet.values.model_dump())
        target = TelemetryTarget(packet.device_id, plot_id)
        with self._latest_lock:
            previous = self._latest.get(target)
            if previous and (previous.sampled_at > reading.sampled_at or previous == reading):
                return
            self._latest[target] = reading
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._wake_listeners, target)

    def _wake_listeners(self, target: TelemetryTarget):
        # 按设备唤醒。慢客户端恢复后读取最新状态，避免无限累积待发送消息。
        for listener in self._listeners.get(target, ()):
            listener.set()

    def _last_saved(self, target: TelemetryTarget) -> Reading | None:
        with self._latest_lock:
            return self._latest.get(target)

    @property
    def connected(self) -> bool:
        return self.ingestor is not None and self.ingestor.connected.is_set()

    def is_fresh(self, reading: Reading) -> bool:
        age = (datetime.now(UTC) - reading.sampled_at).total_seconds()
        return -30 <= age <= self.settings.stale_seconds

    def _alerts(self, reading: Reading | None) -> list[ThresholdAlert]:
        return threshold_alerts(reading, self.thresholds)

    def _fallback_reason(self, reading: Reading | None) -> FallbackReason | None:
        if self.ingestor is None:
            return "unconfigured"
        if not self.connected or reading is None or not self.is_fresh(reading):
            return "offline"
        return None

    def generate_simulation(self, count: int, *, plot_id: str | None = None) -> SensorHistory:
        now = simulation_time(datetime.now(UTC))
        return SensorHistory(source="simulated", device_id=simulation_device_id(plot_id), plot_id=plot_id, items=[
            simulated_sample(now - timedelta(seconds=index * SAMPLE_SECONDS), plot_id=plot_id) for index in range(count)
        ])

    def _simulated_alerts(self, samples: Iterator[Reading]) -> Iterator[AlertSample]:
        for sample in samples:
            alerts = self._alerts(sample)
            if alerts:
                yield AlertSample(sampled_at=sample.sampled_at, alerts=alerts)

    def _history_data(self, mode: MonitorMode, target: TelemetryTarget, read_hardware, read_simulated):
        reason = self._fallback_reason(self._last_saved(target)) if mode == "auto" else None
        if mode != "simulated" and reason is None:
            if self.store is None:
                raise StoreUnavailable("硬件时序数据库未配置")
            try:
                data = read_hardware(self.store)
            except StoreUnavailable:
                if mode == "hardware":
                    raise
                reason = "store_unavailable"
            else:
                return "hardware", None, data

        return "simulated", reason, read_simulated()

    def history(
        self, mode: MonitorMode, device: str | TelemetryTarget, start: datetime, end: datetime, limit: int, *,
        alerts: bool = False,
    ) -> SensorHistory | AlertHistory:
        response_type = AlertHistory if alerts else SensorHistory
        target = device if isinstance(device, TelemetryTarget) else TelemetryTarget(device)
        # 地块历史包含曾绑定的全部设备，实时监测只看当前设备。
        hardware_device = None if target.plot_id else target.device

        def read_hardware(store):
            read = store.alerts if alerts else store.readings
            return read(hardware_device, start, end, limit, **target.store_options())

        def read_simulated():
            samples = self._simulation_range(target, start, end)
            items = self._simulated_alerts(samples) if alerts else samples
            return list(islice(items, limit))

        source, reason, items = self._history_data(mode, target, read_hardware, read_simulated)
        return response_type(
            source=source, plot_id=target.plot_id, fallback_reason=reason, items=items,
            device_id=simulation_device_id(target.plot_id) if source == "simulated" else hardware_device,
        )

    @staticmethod
    def _simulation_range(target: TelemetryTarget, start: datetime, end: datetime) -> Iterator[Reading]:
        # 查询时只生成截至当前时刻的模拟采样。告警沿用大屏的阈值规则。
        return simulated_range(start, min(end, datetime.now(UTC) + datetime.resolution), target.plot_id)

    def statistics(self, mode: MonitorMode, target: TelemetryTarget, start: datetime, end: datetime):
        def read_simulated():
            samples = alerts = 0
            for reading in self._simulation_range(target, start, end):
                samples += 1
                alerts += bool(self._alerts(reading))
            return samples, alerts

        return self._history_data(
            mode, target, lambda store: store.counts(target.plot_id, start, end), read_simulated,
        )

    def _simulation(
        self, target: TelemetryTarget, hours: int, reason: FallbackReason | None = None, *,
        scenario: DemoScenario = "cycle",
    ) -> MonitorResponse:
        snapshot = monitor_simulation(datetime.now(UTC), hours, scenario, plot_id=target.plot_id)
        snapshot.alerts = self._alerts(snapshot.latest)
        snapshot.fallback_reason = reason
        if reason:
            snapshot.broker_connected = self.connected
        return snapshot

    def _hardware_snapshot(
        self, target: TelemetryTarget, hours: int, just_saved: Reading | None = None,
    ) -> MonitorResponse:
        snapshot = MonitorResponse(
            mode="hardware", device_id=target.device, plot_id=target.plot_id, broker_connected=self.connected,
            status="unconfigured", latest=None, recent=[], series=[],
        )
        if self.store is None or target.device is None:
            return snapshot
        try:
            recent = self.store.recent(target.device, **target.store_options())
            series = self.store.series(target.device, hours, **target.store_options())
        except StoreUnavailable:
            if just_saved is None:
                snapshot.status = "store_unavailable"
                return snapshot
            # 已确认写入的样本仍可实时展示，等历史查询恢复后重连可补齐曲线。
            recent, series = [], []
        snapshot.recent = recent
        snapshot.latest = recent[0] if recent else None
        snapshot.series = series
        snapshot.status = "offline"
        return self._update_hardware(snapshot, just_saved, hours)

    def _update_hardware(
        self, snapshot: MonitorResponse, reading: Reading | None, hours: int,
    ) -> MonitorResponse:
        updated = snapshot.model_copy()
        latest = snapshot.latest
        if reading and (latest is None or (reading.sampled_at >= latest.sampled_at and reading != latest)):
            updated.latest = reading
            updated.recent = [
                reading, *(point for point in snapshot.recent if point.sampled_at < reading.sampled_at)
            ][:5]
            # 使用与 Flux 查询相同的时间桶，保留每个时间桶的末条采样。
            window_seconds = HISTORY_WINDOW_MINUTES[hours] * 60
            bucket = reading.sampled_at.timestamp() // window_seconds
            cutoff = datetime.now(UTC) - timedelta(hours=hours)
            updated.series = [
                point for point in snapshot.series
                if point.sampled_at >= cutoff and point.sampled_at.timestamp() // window_seconds < bucket
            ] + [reading]
            updated.status = "offline"

        updated.broker_connected = self.connected
        if updated.status in ("live", "offline"):
            fresh = updated.latest is not None and self.is_fresh(updated.latest)
            updated.status = "live" if updated.broker_connected and fresh else "offline"
        updated.alerts = self._alerts(updated.latest) if updated.status == "live" else []
        return updated

    def _device_statuses(
        self, mode: MonitorMode, target: TelemetryTarget, snapshot: MonitorResponse,
    ) -> list[MonitorDevice]:
        if mode == "simulated":
            reading = snapshot.latest
            return [MonitorDevice(
                device_id=simulation_device_id(target.plot_id), online=reading is not None,
                last_sampled_at=reading.sampled_at if reading else None,
            )]
        with self._latest_lock:
            saved = self._latest.copy()
        if snapshot.mode == "hardware" and snapshot.latest is not None:
            previous = saved.get(target)
            if previous is None or previous.sampled_at < snapshot.latest.sampled_at:
                saved[target] = snapshot.latest

        # 仅把当前已订阅且有有效采样的登记设备计为在线。
        result = []
        device_ids = self.settings.device_ids if target.plot_id is None else [target.device]
        for device in device_ids:
            if device is None:
                continue
            reading = saved.get(TelemetryTarget(device, target.plot_id))
            result.append(MonitorDevice(
                device_id=device, online=bool(snapshot.broker_connected and reading and self.is_fresh(reading)),
                last_sampled_at=reading.sampled_at if reading else None,
            ))
        return result

    def _monitor_snapshot(self, mode: MonitorMode, target: TelemetryTarget, hours: int) -> MonitorResponse:
        if mode == "hardware":
            return self._hardware_snapshot(target, hours, self._last_saved(target))
        last_saved = self._last_saved(target)
        reason = self._fallback_reason(last_saved)
        if reason:
            return self._simulation(target, hours, reason)
        snapshot = self._hardware_snapshot(target, hours, last_saved)
        if snapshot.status != "live":
            return self._simulation(target, hours, snapshot.status)
        return snapshot

    def monitor(
        self, mode: MonitorMode, device: str | TelemetryTarget, hours: int, scenario: DemoScenario = "cycle",
    ) -> MonitorResponse:
        target = device if isinstance(device, TelemetryTarget) else TelemetryTarget(device)
        snapshot = self._simulation(target, hours, scenario=scenario) if mode == "simulated" else (
            self._monitor_snapshot(mode, target, hours)
        )
        snapshot.devices = self._device_statuses(mode, target, snapshot)
        return snapshot

    async def stream(
        self, mode: MonitorMode, device: str | TelemetryTarget, hours: int, scenario: DemoScenario = "cycle",
    ) -> AsyncIterator[MonitorResponse]:
        target = device if isinstance(device, TelemetryTarget) else TelemetryTarget(device)
        changed = asyncio.Event()
        if mode != "simulated":
            self._listeners.setdefault(target, set()).add(changed)
        previous = None
        try:
            while True:
                changed.clear()
                last_saved = self._last_saved(target)
                reason = self._fallback_reason(last_saved) if mode == "auto" else None
                if mode == "simulated":
                    snapshot = self._simulation(target, hours, scenario=scenario)
                elif reason:
                    snapshot = self._simulation(target, hours, reason)
                elif previous is None or previous.mode != "hardware":
                    # 历史查询只在建立连接或进入硬件模式时进行。
                    snapshot = await asyncio.to_thread(self._monitor_snapshot, mode, target, hours)
                else:
                    snapshot = self._update_hardware(previous, last_saved, hours)
                snapshot.devices = self._device_statuses(mode, target, snapshot)
                if snapshot != previous:
                    yield snapshot
                    previous = snapshot
                # 硬件新消息会立即唤醒。即使没有消息，也按五秒时间片检查超时并推进模拟。
                try:
                    await asyncio.wait_for(changed.wait(), timeout=SAMPLE_SECONDS - time() % SAMPLE_SECONDS)
                except asyncio.TimeoutError:
                    pass
        finally:
            if mode != "simulated":
                listeners = self._listeners[target]
                listeners.discard(changed)
                if not listeners:
                    del self._listeners[target]

    def close(self):
        if self.ingestor:
            self.ingestor.close()
        if self.store:
            self.store.close()

