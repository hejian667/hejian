<script setup>
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import {
  Activity, ArrowDownRight, ArrowRight, ArrowUpRight, Bell, ChevronDown,
  History, MapPin, Maximize, Minimize, Minus,
  Radar, Server, Wheat,
} from '@lucide/vue'
import EnvironmentChart from '../components/EnvironmentChart.vue'
import ParameterRadar from '../components/ParameterRadar.vue'
import PlotAlertHistory from '../components/PlotAlertHistory.vue'
import { bluetoothState } from '../bluetooth'
import {
  activePlot, api, canUseMonitoring, metrics, monitorLabels, refreshPlots,
  selectDevice, sourceLabel as labelSource, timeLabel, workspace,
} from '../data'

const hours = ref(6)
const snapshot = shallowRef(null)
const transport = ref('connecting')
const failed = ref(false)
const fullscreen = ref(false)
let controller
let pollTimer
let reconnectTimer
let socket
let reconnectDelay = 1000
let mounted = false

const fieldName = computed(() => bluetoothState.mode === 'bluetooth'
  ? bluetoothState.deviceName || '蓝牙设备'
  : activePlot.value?.name || snapshot.value?.device_id || workspace.device || '等待设备')
const status = computed(() => failed.value ? 'error' : snapshot.value?.status || 'loading')
const latest = computed(() => snapshot.value?.latest)
const metricReading = computed(() => bluetoothState.mode === 'bluetooth'
  ? bluetoothState.telemetry
  : latest.value)
const deltas = computed(() => {
  if (bluetoothState.mode === 'bluetooth' || !latest.value) return {}
  const threshold = Date.parse(latest.value.sampled_at) - 3600000
  const reference = snapshot.value.series.findLast((sample) => Date.parse(sample.sampled_at) <= threshold)
  if (!reference) return {}
  return Object.fromEntries(metrics
    .filter(({ key }) => Number.isFinite(latest.value[key]) && Number.isFinite(reference[key]))
    .map(({ key, precision }) => [
      key, Number((latest.value[key] - reference[key]).toFixed(precision)),
    ]))
})
const nutrients = metrics.slice(3)
const nutrientsAvailable = computed(() => Boolean(
  metricReading.value &&
    nutrients.every(({ key }) => Number.isFinite(metricReading.value[key])),
))
const scale = computed(() => {
  const maximum = Math.max(...nutrients.map(({ key }) => metricReading.value?.[key] ?? 0))
  return Math.max(200, Math.ceil(maximum / 50) * 50)
})
function formatMetric(reading, metric) {
  const value = reading?.[metric.key]
  if (Number.isFinite(value)) return value.toFixed(metric.precision)
  return nutrients.includes(metric) && bluetoothState.mode !== 'bluetooth' ? '待标定' : '—'
}
function metricCaption(reading, metric) {
  if (bluetoothState.mode === 'bluetooth') {
    if (Number.isFinite(reading?.[metric.key])) return '蓝牙实时读数'
    return bluetoothState.status === 'connecting' ? '正在连接蓝牙' : '等待蓝牙采样'
  }
  return !latest.value ? '等待采样' : Number.isFinite(latest.value[metric.key]) ? '最近采样' : 'NPK 未标定'
}
const devices = computed(() => snapshot.value?.devices ?? [])
const onlineDeviceCount = computed(() => devices.value.filter((device) => device.online).length)
const deviceStats = computed(() => [
  { label: '设备总数', value: devices.value.length },
  { label: '在线', value: onlineDeviceCount.value },
  { label: '离线', value: devices.value.length - onlineDeviceCount.value },
])
const brokerConnected = computed(() => snapshot.value?.broker_connected ?? workspace.health?.broker_connected)
const brokerLabel = computed(() => {
  if (brokerConnected.value) return 'MQTT 已连接'
  if (snapshot.value?.fallback_reason === 'unconfigured' || workspace.health?.hardware_configured === false) {
    return 'MQTT 未配置'
  }
  return brokerConnected.value === undefined ? '正在检测 MQTT' : 'MQTT 未连接'
})
const transportLabels = { websocket: 'WebSocket 推送', polling: 'HTTP 轮询', connecting: '正在连接' }
const source = computed(() => {
  if (bluetoothState.mode === 'bluetooth') {
    if (bluetoothState.status === 'connected') return `蓝牙采集 · ${bluetoothState.deviceName || 'ESP32'}`
    if (bluetoothState.status === 'connecting') return '蓝牙连接中'
    if (bluetoothState.status === 'error') return '蓝牙连接失败'
    return '蓝牙模式 · 等待设备'
  }
  const device = snapshot.value?.device_id || activePlot.value?.device_id || workspace.device
  return snapshot.value?.latest ? labelSource('hardware', device) : '等待设备采样'
})
const predictionLink = computed(() => ({
  path: '/predict',
  query: snapshot.value?.latest ? { source: 'hardware' } : {},
}))
const alerts = computed(() => (snapshot.value?.alerts ?? []).map((alert) => ({
  ...alert,
  feature: metrics.find((metric) => metric.key === alert.metric),
})))
const alertMetrics = computed(() => new Set(alerts.value.map((alert) => alert.metric)))

function monitorQuery() {
  const query = new URLSearchParams({
    mode: 'hardware',
    hours: String(hours.value),
  })
  if (activePlot.value) {
    query.set('plot_id', activePlot.value.id)
  } else if (workspace.devices.includes(workspace.device) && workspace.device !== workspace.devices[0]) {
    query.set('device', workspace.device)
  }
  return query
}

async function load() {
  if (!mounted || !canUseMonitoring.value || transport.value === 'websocket' || controller) return
  clearTimeout(pollTimer)
  const request = new AbortController()
  controller = request
  try {
    const data = await api(`/monitor?${monitorQuery()}`, {
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(9000)]),
    })
    if (controller !== request) return
    snapshot.value = data
    transport.value = 'polling'
    failed.value = false
  } catch {
    if (controller === request && !request.signal.aborted) failed.value = true
  } finally {
    if (controller === request) {
      controller = null
      if (mounted && transport.value !== 'websocket') pollTimer = window.setTimeout(load, 5000)
    }
  }
}

function connect() {
  if (!mounted || !canUseMonitoring.value) return
  const url = new URL(`/api/monitor/stream?${monitorQuery()}`, window.location.href)
  url.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const channel = new WebSocket(url)
  socket = channel
  channel.onmessage = ({ data }) => {
    if (socket !== channel) return
    let envelope
    try {
      envelope = JSON.parse(data)
    } catch {
      channel.close()
      return
    }
    if (envelope?.code !== 0 || !envelope.data) {
      channel.close()
      return
    }
    // 收到推送后终止 HTTP 读取，避免旧响应覆盖新采样。
    transport.value = 'websocket'
    reconnectDelay = 1000
    clearTimeout(pollTimer)
    controller?.abort()
    controller = null
    snapshot.value = envelope.data
    failed.value = false
  }
  channel.onclose = (event) => {
    if (socket !== channel) return
    socket = null
    transport.value = 'connecting'
    if (event.code === 1008 && activePlot.value) refreshPlots()
    load()
    reconnectTimer = window.setTimeout(connect, reconnectDelay)
    reconnectDelay = Math.min(reconnectDelay * 2, 15000)
  }
}

function stopUpdates() {
  clearTimeout(pollTimer)
  clearTimeout(reconnectTimer)
  controller?.abort()
  controller = null
  const channel = socket
  socket = null
  channel?.close()
  transport.value = 'connecting'
}

function restart(clear) {
  if (!mounted) return
  stopUpdates()
  if (clear) {
    snapshot.value = null
    failed.value = false
  }
  reconnectDelay = 1000
  if (!canUseMonitoring.value) return
  connect()
  pollTimer = window.setTimeout(load, 1500)
}

async function toggleFullscreen() {
  if (document.fullscreenElement === document.documentElement) {
    await document.exitFullscreen()
    return
  }
  fullscreen.value = !fullscreen.value
  if (fullscreen.value && document.fullscreenEnabled) {
    // 嵌入式浏览器可能拒绝系统全屏，此时仍可隐藏应用导航用于投屏。
    await document.documentElement.requestFullscreen().catch(() => {})
  }
}

function syncFullscreen() {
  fullscreen.value = document.fullscreenElement === document.documentElement
}

function exitPresentation(event) {
  if (event.key === 'Escape' && !document.fullscreenElement) fullscreen.value = false
}

watch([() => monitorQuery().toString(), canUseMonitoring, () => activePlot.value?.device_id], () => restart(true))
onMounted(() => {
  mounted = true
  restart(true)
  syncFullscreen()
  document.addEventListener('fullscreenchange', syncFullscreen)
  document.addEventListener('keydown', exitPresentation)
})
onUnmounted(() => {
  mounted = false
  stopUpdates()
  document.removeEventListener('fullscreenchange', syncFullscreen)
  document.removeEventListener('keydown', exitPresentation)
  if (document.fullscreenElement === document.documentElement) document.exitFullscreen().catch(() => {})
})
</script>

<template>
  <div class="dashboard" :class="{ 'is-fullscreen': fullscreen }">
    <div class="page-heading">
      <h1>农业监测大屏</h1>
      <div class="heading-actions">
        <button type="button" class="icon-button fullscreen-btn"
          :title="fullscreen ? '退出全屏' : '全屏大屏'" :aria-label="fullscreen ? '退出全屏' : '全屏大屏'"
          @click="toggleFullscreen().catch(() => {})">
          <Minimize v-if="fullscreen" :size="17" /><Maximize v-else :size="17" />
        </button>
      </div>
    </div>

    <div class="monitor-overview">
      <section class="field-hero" aria-labelledby="field-title">
        <div class="field-hero-content">
          <span class="field-badge"><MapPin :size="14" /><span>{{ fieldName }}</span></span>
          <h2 id="field-title">田间环境总览</h2>
          <RouterLink :to="predictionLink" class="hero-link">前往智能预测<ArrowRight :size="15" /></RouterLink>
        </div>
        <div class="hero-update">
          <span><i class="status-dot" :class="{ muted: status !== 'live' }"></i>{{ status === 'live' ? '最近采样时间' : monitorLabels[status] }}</span>
          <strong>{{ timeLabel(latest?.sampled_at) }}</strong>
          <small>北京时间 · UTC+8</small>
        </div>
      </section>

      <section class="panel fleet-panel" aria-labelledby="fleet-title">
        <div class="section-heading">
          <div class="section-title"><Server :size="17" /><h2 id="fleet-title">设备状态</h2></div>
          <span class="fleet-scope">{{ workspace.virtualDevices.includes(snapshot?.device_id || activePlot?.device_id || workspace.device) ? '虚拟设备' : '采集设备' }}</span>
        </div>
        <dl class="fleet-counts">
          <div v-for="item in deviceStats" :key="item.label">
            <dt>{{ item.label }}</dt>
            <dd>{{ snapshot?.devices ? item.value : '—' }}</dd>
          </div>
        </dl>
        <div class="fleet-meta">
          <span><i class="status-dot" :data-live="Boolean(brokerConnected)"></i>{{ brokerLabel }}</span>
          <span v-if="activePlot">{{ workspace.virtualDevices.includes(activePlot.device_id) ? '虚拟设备 · ' : '' }}{{ activePlot.device_id }}</span>
          <label v-else class="device-select">
            <select :value="workspace.device" aria-label="采集设备" @change="selectDevice($event.target.value)">
              <option v-if="!workspace.devices.length" value="">ESP32</option>
              <option v-for="device in workspace.devices" :key="device" :value="device">
                {{ device }}{{ workspace.virtualDevices.includes(device) ? ' · 虚拟设备' : '' }}
              </option>
            </select>
            <ChevronDown :size="13" />
          </label>
        </div>
      </section>
    </div>

    <div v-if="failed" class="notice error-notice" role="alert">
      <Activity :size="18" />
      <span>采样请求失败。{{ latest ? '页面保留了上一次读数。' : '请确认后端服务已启动。' }}</span>
      <button class="text-button" type="button" @click="restart(false)">重试</button>
    </div>
    <div v-else-if="snapshot && status !== 'live'" class="notice" role="status">
      <Activity :size="18" />
      <span><strong>{{ monitorLabels[status] || '当前没有有效采样' }}。</strong>设备恢复上报后，监测数据会自动更新。</span>
    </div>

    <section aria-labelledby="metrics-title" class="metrics-section">
      <div class="section-heading">
        <div class="section-title"><Activity :size="18" /><h2 id="metrics-title">监测指标</h2></div>
        <div class="metric-tools">
          <span class="pill green-pill"
            :class="{ 'waiting-pill': bluetoothState.mode === 'bluetooth' ? !metricReading : !snapshot?.latest }">
            <i class="status-dot"></i>{{ source }}
          </span>
          <span class="monitor-transport">{{ transportLabels[transport] }}</span>
        </div>
      </div>
      <div class="metrics-grid">
        <article v-for="metric in metrics" :key="metric.key" class="metric-card panel" :data-alert="alertMetrics.has(metric.key)">
          <div class="metric-label">
            <span class="metric-icon" :data-color="metric.color">
              <component :is="metric.Icon" v-if="metric.Icon" :size="17" :stroke-width="1.9" />
              <strong v-else>{{ metric.symbol }}</strong>
            </span>
            <h3>{{ metric.label }}</h3>
          </div>
          <div class="metric-reading">
            <strong :key="metricReading?.sampled_at">{{ formatMetric(metricReading, metric) }}</strong>
            <span v-if="metric.unit">{{ metric.unit }}</span>
          </div>
          <div v-if="deltas[metric.key] !== undefined" class="metric-delta">
            <span class="delta-value" :class="{ decreasing: deltas[metric.key] < 0, steady: deltas[metric.key] === 0 }">
              <ArrowUpRight v-if="deltas[metric.key] > 0" :size="13" />
              <ArrowDownRight v-else-if="deltas[metric.key] < 0" :size="13" />
              <Minus v-else :size="13" />
              {{ deltas[metric.key] > 0 ? '+' : '' }}{{ deltas[metric.key].toFixed(metric.precision) }}
            </span>
            <span>较 1 小时前</span>
          </div>
          <div v-else class="metric-delta">
            {{ metricCaption(metricReading, metric) }}
          </div>
        </article>
      </div>
    </section>

    <section class="panel alerts-panel" :data-active="alerts.length > 0" aria-labelledby="alerts-title">
      <div class="section-title"><Bell :size="17" /><h2 id="alerts-title">异常告警</h2></div>
      <div class="alerts-content" aria-live="polite">
        <ul v-if="alerts.length" class="alert-list">
          <li v-for="alert in alerts" :key="alert.metric">
            <strong>{{ alert.feature.label }}{{ alert.direction === 'high' ? '偏高' : '偏低' }}</strong>
            <span>当前 {{ alert.value }} {{ alert.feature.unit }} · {{ alert.direction === 'high' ? '上限' : '下限' }} {{ alert.limit }} {{ alert.feature.unit }}</span>
          </li>
        </ul>
        <span v-else class="subtle">{{ latest ? '当前无告警' : '等待采样' }}</span>
      </div>
    </section>

    <div class="chart-grid">
      <section class="panel chart-panel" aria-labelledby="trend-title">
        <div class="chart-heading">
          <div>
            <h2 id="trend-title">环境变化趋势</h2>
          </div>
          <div class="segment range-toggle" role="group" aria-label="趋势时间范围">
            <button v-for="range in [1, 6, 24]" :key="range" type="button" :aria-pressed="hours === range" @click="hours = range">{{ range }} 小时</button>
          </div>
        </div>
        <div class="chart-legend">
          <span><i class="legend-temperature"></i>空气温度 ℃</span>
          <span><i class="legend-humidity"></i>空气湿度 %RH</span>
          <span><i class="legend-ph"></i>土壤 pH</span>
        </div>
        <EnvironmentChart v-if="snapshot?.series.length" :key="`${snapshot.mode}:${snapshot.device_id}`"
          :readings="snapshot.series" :hours="hours" />
        <div v-else class="chart-empty" :class="{ 'is-loading': status === 'loading' }" role="status">
          <Activity v-if="status !== 'loading'" :size="24" />
          <span>{{ status === 'loading' ? '正在加载趋势' : '当前时间范围暂无采样' }}</span>
        </div>
      </section>

      <section class="panel nutrients-panel" aria-labelledby="nutrients-title">
        <div class="chart-heading">
          <div><h2 id="nutrients-title">氮磷钾雷达图</h2><p>最新采样 · 统一量程 0–{{ scale }} mg/kg</p></div>
          <span class="chart-icon"><Radar :size="19" /></span>
        </div>
        <ParameterRadar v-if="nutrientsAvailable" :key="`${bluetoothState.mode}:${snapshot?.mode}:${snapshot?.device_id}`"
          :fields="nutrients" :values="metricReading" :shared-max="scale" title="氮磷钾（NPK）雷达图" animate />
        <div v-else class="chart-empty" role="status">
          {{ bluetoothState.mode === 'bluetooth' ? '等待蓝牙 NPK 数据' : 'NPK 尚未标定，完成测值录入后显示' }}
        </div>
      </section>
    </div>

    <PlotAlertHistory v-if="activePlot" :key="activePlot.id" :plot="activePlot" :hours="hours" />

    <section class="panel samples-panel" aria-labelledby="samples-title">
      <div class="panel-heading">
        <div class="section-title"><History :size="17" /><h2 id="samples-title">最近采样</h2></div>
        <span class="subtle">{{ fieldName }}</span>
      </div>
      <div v-if="snapshot?.recent.length" class="table-scroll">
        <table>
          <thead><tr><th scope="col">采样时间</th><th v-for="metric in metrics" :key="metric.key" scope="col">{{ metric.label }} <small>{{ metric.unit }}</small></th></tr></thead>
          <tbody>
            <tr v-for="reading in snapshot.recent" :key="reading.sampled_at">
              <td>{{ timeLabel(reading.sampled_at) }}</td>
              <td v-for="metric in metrics" :key="metric.key">{{ formatMetric(reading, metric) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="small-empty">暂无采样记录</div>
    </section>
    <footer class="page-footer"><Wheat :size="14" />禾见智慧农业预测平台</footer>
  </div>
</template>

<style scoped>
.dashboard { --radar-height: clamp(235px, 26vh, 295px); }
.field-badge { max-width: min(48vw, 520px); }
.field-badge > span { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dashboard .page-heading { margin-bottom: var(--space-4); }
.monitor-overview { display: grid; grid-template-columns: minmax(0, 2.1fr) minmax(0, 1fr); gap: var(--space-4); }
.fleet-panel { display: flex; flex-direction: column; justify-content: space-between; gap: var(--space-3); padding: var(--space-4) var(--space-5); }
.fleet-panel .section-heading { margin-bottom: 0; }
.fleet-scope { color: var(--ink-3); font-size: var(--text-2xs); white-space: nowrap; }
.fleet-counts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2); margin: 0; }
.fleet-counts > div { display: flex; flex-direction: column-reverse; align-items: flex-start; gap: 2px; padding: var(--space-2); border-radius: var(--r-sm); background: var(--surface-muted); }
.fleet-counts dt { color: var(--ink-3); font-size: var(--text-2xs); white-space: nowrap; }
.fleet-counts dd { margin: 0; color: var(--ink); font-size: var(--text-2xl); font-weight: 700; line-height: 1.1; font-variant-numeric: tabular-nums; }
.fleet-counts > div:nth-child(2) { background: var(--brand-soft); }
.fleet-counts > div:nth-child(2) dd { color: var(--brand-ink); }
.fleet-meta { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); color: var(--ink-3); font-size: var(--text-2xs); }
.fleet-meta > span { display: inline-flex; align-items: center; gap: 6px; }
.fleet-meta .status-dot[data-live="false"], .waiting-pill .status-dot { background: #c08d3e; }
.monitor-transport { color: var(--ink-3); font-size: var(--text-2xs); }
.metric-reading strong { animation: reading-update .35s ease-out both; }
.alerts-panel { min-height: 58px; }
.alerts-panel[data-active="true"] { border-color: #ead5b2; background: #fffcf6; }
.alerts-panel[data-active="true"] .section-title > svg { color: var(--warn); }
.chart-panel, .nutrients-panel { display: flex; flex-direction: column; }
.chart-heading { align-items: center; flex-wrap: wrap; gap: var(--space-2) var(--space-3); }
.chart-legend { margin-block: var(--space-2) var(--space-1); }
.chart-legend i.legend-temperature { border-top: 2px solid #a95d32; }
.chart-legend i.legend-humidity { border-top: 2px dashed #367a92; }
.chart-legend i.legend-ph { border-top: 2px solid #805da1; }
.environment-chart, .chart-empty { height: var(--radar-height); }
.nutrients-panel { --radar-height: clamp(251px, 27.5vh, 311px); }
.nutrients-panel .chart-heading { align-items: flex-start; }
.is-fullscreen .field-hero { min-height: 146px; }

@keyframes reading-update {
  from { opacity: .7; }
  to { opacity: 1; }
}
@media (max-width: 900px) {
  .monitor-overview { gap: var(--space-3); grid-template-columns: minmax(0, 1.8fr) minmax(0, 1fr); }
}
@media (max-width: 820px) {
  .monitor-overview { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 680px) {
  .field-hero, .is-fullscreen .field-hero { min-height: 140px; }
  .fleet-panel { padding: var(--space-3); }
  .alerts-content { flex-basis: 49%; }
}
@media (prefers-reduced-motion: reduce) {
  .metric-reading strong { animation: none; }
}
</style>

