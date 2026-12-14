import { computed, reactive } from 'vue'
import { Droplets, FlaskConical, Thermometer } from '@lucide/vue'

export const metrics = [
  { key: 'temperature', label: '空气温度', unit: '°C', Icon: Thermometer, color: 'amber', precision: 1, range: [-40, 85] },
  { key: 'humidity', label: '空气湿度', unit: '%RH', Icon: Droplets, color: 'blue', precision: 1, range: [0, 100] },
  { key: 'ph', label: '土壤 pH', unit: '', Icon: FlaskConical, color: 'plum', precision: 2, range: [0, 14] },
  { key: 'nitrogen', label: '土壤氮', unit: 'mg/kg', symbol: 'N', color: 'green', precision: 1, range: [0, 1999] },
  { key: 'phosphorus', label: '土壤磷', unit: 'mg/kg', symbol: 'P', color: 'gold', precision: 1, range: [0, 1999] },
  { key: 'potassium', label: '土壤钾', unit: 'mg/kg', symbol: 'K', color: 'teal', precision: 1, range: [0, 1999] },
]

export const rainfallMetric = { key: 'rainfall', label: '生育期累计降雨量', unit: 'mm', precision: 1, range: [0] }
export const pesticideMetric = { key: 'pesticide_kg_ha', label: '农药有效成分用量', unit: 'kg/ha', range: [0] }
export const predictionMetrics = [...metrics, rainfallMetric]
export const manualPredictionMetrics = [...predictionMetrics, pesticideMetric]
export const yieldCrops = { rice: '水稻', corn: '玉米', wheat: '小麦', soybean: '大豆', potato: '马铃薯', rapeseed: '油菜' }
export const cropNames = {
  ...yieldCrops,
  apple: '苹果', banana: '香蕉', blackgram: '黑绿豆', chickpea: '鹰嘴豆',
  coconut: '椰子', coffee: '咖啡', cotton: '棉花', grapes: '葡萄', jute: '黄麻',
  kidneybeans: '芸豆', lentil: '小扁豆', maize: '玉米', mango: '芒果',
  mothbeans: '蛾豆', mungbean: '绿豆', muskmelon: '甜瓜', orange: '橙子',
  papaya: '木瓜', pigeonpeas: '木豆', pomegranate: '石榴', watermelon: '西瓜',
}
export const cropName = (crop) => crop ? cropNames[crop] ?? crop : '—'
export const sourceNames = { manual: '手动录入', hardware: '硬件采集', simulated: '历史演示数据' }
export const sourceLabel = (source, deviceId) => source === 'hardware' && workspace.virtualDevices.includes(deviceId)
  ? '虚拟设备采集'
  : sourceNames[source]
export const plotKinds = { field: '露天地块', greenhouse: '温室' }
export const predictionKindNames = { recommendation: '作物推荐', yield: '产量预测', combined: '联合预测' }
export const monitorLabels = {
  live: '采样正常',
  offline: '等待设备上报',
  unconfigured: '硬件服务未配置',
  store_unavailable: '时序数据库暂不可用',
  loading: '正在获取采样',
  error: '采样请求失败',
}

export const workspace = reactive({
  device: localStorage.getItem('hejian-device') || '',
  devices: [],
  virtualDevices: [],
  health: null,
  service: 'loading',
  profile: null,
  plots: [],
  availableDevices: [],
  plotSelection: localStorage.getItem('hejian-plot') || '',
  plotStatus: 'loading',
  plotError: '',
  plotLoading: false,
})

export const ungroupedPlot = 'ungrouped'
export const activePlots = computed(() => workspace.plots.filter((plot) => !plot.archived_at))
export const hardwarePlots = computed(() => activePlots.value.filter((plot) => plot.device_id))
export const activePlot = computed(() => hardwarePlots.value.find((plot) => plot.id === workspace.plotSelection))
export const canUseMonitoring = computed(() => Boolean(
  activePlot.value || workspace.plotStatus === 'error' ||
  (workspace.plotStatus === 'ready' && workspace.plotSelection === ungroupedPlot),
))

export function selectDevice(device) {
  workspace.device = device
  localStorage.setItem('hejian-device', device)
}

export async function api(path, options = {}) {
  const { body, ...rest } = options
  const reply = await fetch(`/api${path}`, {
    ...rest,
    cache: 'no-store',
    credentials: 'same-origin',
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
  })
  const response = await reply.json().catch(() => null)
  if (!reply.ok || response?.code !== 0) {
    if (reply.status === 401 && path !== '/auth/login' && path !== '/auth/me') {
      workspace.profile = null
    }
    const error = new Error(response?.message || '请求暂时失败，请稍后重试。')
    error.status = reply.status
    throw error
  }
  return response.data
}

export async function refreshHealth() {
  try {
    const health = await api('/health', { signal: AbortSignal.timeout(6000) })
    workspace.health = health
    workspace.devices = health.device_ids
    workspace.virtualDevices = health.virtual_device_ids ?? []
    if (!workspace.devices.includes(workspace.device) && workspace.devices.length) selectDevice(workspace.devices[0])
    workspace.service = 'online'
  } catch {
    workspace.service = 'offline'
  }
}

export function selectPlot(selection) {
  workspace.plotSelection = selection
  localStorage.setItem('hejian-plot', selection)
}

let plotRequest = 0
export function resetPlots() {
  plotRequest += 1
  workspace.plots = []
  workspace.availableDevices = []
  workspace.plotStatus = 'loading'
  workspace.plotError = ''
  workspace.plotLoading = false
}

export async function refreshPlots(preferred) {
  const request = ++plotRequest
  if (!workspace.profile?.user) {
    workspace.plots = []
    workspace.availableDevices = []
    workspace.plotStatus = 'ready'
    workspace.plotError = ''
    workspace.plotLoading = false
    return
  }
  workspace.plotLoading = true
  const load = () => api('/plots', { signal: AbortSignal.timeout(8000) })
  try {
    const roster = await load().catch(async (error) => {
      // 启动或重连时可能丢失第一次请求，只重试读取列表。
      if (!(error instanceof TypeError || error.status >= 500)) throw error
      await new Promise((resolve) => setTimeout(resolve, 600))
      if (request !== plotRequest) return
      return load()
    })
    if (request !== plotRequest) return
    if (!Array.isArray(roster?.items) || !Array.isArray(roster?.available_devices)) {
      throw new Error('地块接口返回的数据格式有误')
    }
    workspace.plots = roster.items
    workspace.availableDevices = roster.available_devices
    if (preferred && hardwarePlots.value.some((plot) => plot.id === preferred)) selectPlot(preferred)
    if (!activePlot.value && workspace.plotSelection !== ungroupedPlot) {
      selectPlot(hardwarePlots.value[0]?.id || ungroupedPlot)
    }
    workspace.plotStatus = 'ready'
    workspace.plotError = ''
  } catch (error) {
    if (request !== plotRequest) return
    workspace.plotStatus = 'error'
    workspace.plotError = error.name === 'TimeoutError' ? '地块列表加载超时'
      : error instanceof TypeError ? '暂时无法连接地块服务' : error.message
  } finally {
    if (request === plotRequest) workspace.plotLoading = false
  }
}

let profileRequest = 0
export async function refreshProfile() {
  const request = ++profileRequest
  const profile = await api('/auth/me')
  if (request === profileRequest) workspace.profile = profile
  return profile
}

const zone = { timeZone: 'Asia/Shanghai', hour12: false }
const clock = new Intl.DateTimeFormat('zh-CN', { ...zone, hour: '2-digit', minute: '2-digit', second: '2-digit' })
const minute = new Intl.DateTimeFormat('zh-CN', { ...zone, hour: '2-digit', minute: '2-digit' })
const date = new Intl.DateTimeFormat('zh-CN', { ...zone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
const headerDate = new Intl.DateTimeFormat('zh-CN', { ...zone, month: 'long', day: 'numeric', weekday: 'short' })
const decimal = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 })
export const timeLabel = (timestamp) => timestamp ? clock.format(new Date(timestamp)) : '—'
export const minuteLabel = (timestamp) => minute.format(new Date(timestamp))
export const dateLabel = (timestamp) => timestamp ? date.format(new Date(timestamp)) : '—'
export const currentDay = (timestamp) => headerDate.format(timestamp)
export const yieldPerMu = (value) => decimal.format(value / 15)

