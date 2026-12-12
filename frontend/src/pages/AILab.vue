<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import {
  BarChart,
  LineChart,
  ScatterChart,
} from 'echarts/charts'
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from 'echarts/components'
import { init, use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import {
  Activity, ArrowRight, FlaskConical, ImagePlus, Send, Sparkles, Wheat,
} from '@lucide/vue'
import modelResults from '../../../scripts/artifacts/results.json'
import randomForestMatrix from '../../../scripts/artifacts/randomforest_confusion_matrix.png?url'
import xgboostMatrix from '../../../scripts/artifacts/xgboost_confusion_matrix.png?url'
import lightgbmMatrix from '../../../scripts/artifacts/lightgbm_confusion_matrix.png?url'
import mlpMatrix from '../../../scripts/artifacts/mlp_confusion_matrix.png?url'
import placeholderImage from '../assets/assistant-tomato-early-blight-preview.jpg'
import { api, cropName, yieldPerMu } from '../data'

use([BarChart, LineChart, ScatterChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const evaluationModels = [
  { name: 'RandomForest', label: '随机森林', image: randomForestMatrix },
  { name: 'XGBoost', label: 'XGBoost', image: xgboostMatrix },
  { name: 'LightGBM', label: 'LightGBM', image: lightgbmMatrix },
  { name: 'MLP', label: 'MLP', image: mlpMatrix },
]
const evaluationRows = computed(() => Object.entries(modelResults).map(([name, metrics]) => ({
  name,
  label: evaluationModels.find((item) => item.name === name)?.label ?? name,
  classification: metrics.classification ?? {
    accuracy: metrics.accuracy,
    f1_weighted: metrics.f1_weighted,
    status: metrics.status,
    reason: metrics.reason,
  },
  yieldRegression: metrics.yield_regression ?? {
    mae: metrics.mae,
    r2: metrics.r2,
    status: metrics.status,
    reason: metrics.reason,
  },
})))
const classificationSource = computed(() => evaluationRows.value.find((row) => row.classification.source)
  ?.classification.source ?? '未记录')
const yieldRegressionSource = computed(() => evaluationRows.value.find((row) => row.yieldRegression.source)
  ?.yieldRegression.source ?? '未记录')
const diseaseInput = ref()
const selectedFile = ref(null)
const originalUrl = ref('')
const diagnosis = ref(null)
const diseaseError = ref('')
const diagnosisMs = ref(null)
const diagnosing = ref(false)
const predictionModel = ref(null)
const form = reactive({
  crop: '',
  nitrogen: null,
  phosphorus: null,
  potassium: null,
  temperature: null,
  humidity: null,
  rainfall: null,
  pesticide_kg_ha: 0.2,
})
const featureFields = [
  { key: 'nitrogen', label: '土壤氮', unit: 'mg/kg', min: 0, max: 1999 },
  { key: 'phosphorus', label: '土壤磷', unit: 'mg/kg', min: 0, max: 1999 },
  { key: 'potassium', label: '土壤钾', unit: 'mg/kg', min: 0, max: 1999 },
  { key: 'temperature', label: '空气温度', unit: '℃', min: -40, max: 85 },
  { key: 'humidity', label: '空气湿度', unit: '%RH', min: 0, max: 100 },
  { key: 'rainfall', label: '累计降雨', unit: 'mm', min: 0 },
  { key: 'pesticide_kg_ha', label: '农药用量', unit: 'kg/ha', min: 0 },
]
const controllable = ref(['nitrogen', 'potassium'])
const bounds = reactive({
  nitrogen: { min: null, max: null },
  phosphorus: { min: null, max: null },
  potassium: { min: null, max: null },
})
const explainResult = ref(null)
const optimizeResult = ref(null)
const predictionError = ref('')
const explainBusy = ref(false)
const optimizeBusy = ref(false)
const explainMs = ref(null)
const optimizeMs = ref(null)
const waterfallElement = ref()
const waterfallEmpty = ref(true)
const ragQuery = ref('')
const ragAnswer = ref(null)
const ragError = ref('')
const ragBusy = ref(false)
const timeField = ref('temp')
const timeFields = [
  { key: 'temp', label: '空气温度', unit: '℃' },
  { key: 'humidity', label: '空气湿度', unit: '%RH' },
  { key: 'ph', label: '土壤 pH', unit: '' },
  { key: 'nitrogen', label: '土壤氮', unit: 'mg/kg' },
  { key: 'phosphorus', label: '土壤磷', unit: 'mg/kg' },
  { key: 'potassium', label: '土壤钾', unit: 'mg/kg' },
]
const timeRaw = ref([])
const timeFiltered = ref([])
const anomalyResults = ref([])
const futureValues = ref([])
const timeRows = ref([])
const timeError = ref('')
const timeBusy = ref(false)
const timeChartElement = ref()
const life = new AbortController()
let waterfallChart
let timeChart
let waterfallObserver
let timeObserver
let originalURLToRevoke = ''

const cropOptions = computed(() => predictionModel.value?.yield_crops ?? [])
const diseaseHeatmap = computed(() => diagnosis.value?.heatmap_base64
  ? `data:image/jpeg;base64,${diagnosis.value.heatmap_base64}` : '')
const topLabel = computed(() => diagnosis.value?.top3?.[0]?.label?.replaceAll('___', ' · ') ?? '')
const severityClass = computed(() => ({
  轻: 'severity-light',
  中: 'severity-medium',
  重: 'severity-heavy',
})[diagnosis.value?.severity] ?? '')
const diagnosisPrescription = computed(() => diagnosis.value?.prescription)

async function apiV2(path, options = {}) {
  const { body, ...rest } = options
  const response = await fetch(`/api${path}`, {
    ...rest,
    cache: 'no-store',
    credentials: 'same-origin',
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error(payload?.message || payload?.detail || '本地服务暂时不可用。')
    error.status = response.status
    throw error
  }
  return payload?.code === 0 && Object.hasOwn(payload, 'data') ? payload.data : payload
}

function paramsText(params) {
  const labels = { nitrogen: 'N', phosphorus: 'P', potassium: 'K' }
  return Object.entries(params ?? {}).map(([name, value]) =>
    `${labels[name] ?? name} ${Number(value).toFixed(1)}`).join(' · ')
}

function snapshotMetrics(reading) {
  if (!reading) return
  for (const key of ['nitrogen', 'phosphorus', 'potassium', 'temperature', 'humidity', 'rainfall']) {
    if (Number.isFinite(reading[key])) form[key] = reading[key]
  }
  setInitialBounds()
}

function setInitialBounds() {
  for (const key of ['nitrogen', 'phosphorus', 'potassium']) {
    const value = Number(form[key])
    if (!Number.isFinite(value)) continue
    bounds[key].min = Number(Math.max(0, value * 0.8).toFixed(1))
    bounds[key].max = Number(Math.min(1999, value * 1.2 + 1).toFixed(1))
  }
}

function readFile(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  diagnosis.value = null
  diseaseError.value = ''
  if (!file.type.startsWith('image/') || !file.size || file.size > 5 * 1024 * 1024) {
    selectedFile.value = null
    diseaseError.value = '请选择 5 MB 以内的图片。'
    return
  }
  if (originalURLToRevoke) URL.revokeObjectURL(originalURLToRevoke)
  originalURLToRevoke = URL.createObjectURL(file)
  originalUrl.value = originalURLToRevoke
  selectedFile.value = file
}

async function diagnose() {
  if (!selectedFile.value || diagnosing.value) return
  diagnosing.value = true
  diseaseError.value = ''
  const body = new FormData()
  body.append('file', selectedFile.value)
  const startedAt = performance.now()
  try {
    const response = await fetch('/api/v2/diagnose', {
      method: 'POST',
      body,
      credentials: 'same-origin',
      signal: AbortSignal.any([life.signal, AbortSignal.timeout(30000)]),
    })
    const result = await response.json().catch(() => null)
    if (!response.ok) {
      const error = new Error(result?.message || result?.detail || '本地诊断暂时不可用。')
      error.status = response.status
      throw error
    }
    diagnosis.value = result
    diagnosisMs.value = Math.round(performance.now() - startedAt)
  } catch (error) {
    if (!life.signal.aborted) {
      diseaseError.value = error.status === 503
        ? '本地病害模型未就绪。请先安装训练完成的权重；上传图片仍保留在左侧供演示说明。'
        : error.name === 'TimeoutError' ? '诊断请求超时，请重试。' : error.message
    }
  } finally {
    diagnosing.value = false
  }
}

function modelFeatures() {
  const values = Object.fromEntries(featureFields.map(({ key }) => [key, Number(form[key])]))
  if (!form.crop || Object.values(values).some((value) => !Number.isFinite(value))) {
    throw new Error('请先填写全部预测参数。')
  }
  return { crop: form.crop, ...values }
}

async function explain() {
  if (explainBusy.value) return
  predictionError.value = ''
  explainBusy.value = true
  const startedAt = performance.now()
  try {
    explainResult.value = await apiV2('/v2/explain', {
      method: 'POST',
      body: { features: modelFeatures() },
      signal: AbortSignal.any([life.signal, AbortSignal.timeout(15000)]),
    })
    explainMs.value = Math.round(performance.now() - startedAt)
    await nextTick()
    drawWaterfall()
  } catch (error) {
    if (!life.signal.aborted) predictionError.value = error.message
  } finally {
    explainBusy.value = false
  }
}

async function optimize() {
  if (optimizeBusy.value) return
  predictionError.value = ''
  optimizeBusy.value = true
  const startedAt = performance.now()
  try {
    const current = modelFeatures()
    if (!controllable.value.length) throw new Error('请选择至少一项可优化养分。')
    const searchBounds = Object.fromEntries(controllable.value.map((key) => {
      const min = Number(bounds[key].min)
      const max = Number(bounds[key].max)
      if (!Number.isFinite(min) || !Number.isFinite(max) || min >= max) {
        throw new Error(`${key} 的优化范围无效，请检查上下限。`)
      }
      return [key, [min, max]]
    }))
    optimizeResult.value = await apiV2('/v2/optimize', {
      method: 'POST',
      body: { features: current, controllable: controllable.value, bounds: searchBounds },
      signal: AbortSignal.any([life.signal, AbortSignal.timeout(12000)]),
    })
    optimizeMs.value = Math.round(performance.now() - startedAt)
  } catch (error) {
    if (!life.signal.aborted) predictionError.value = error.message
  } finally {
    optimizeBusy.value = false
  }
}

function displayFeature(name) {
  const match = featureFields.find(({ key }) => name.toLowerCase().includes(key))
  return match?.label ?? name.replaceAll('_', ' ')
}

function drawWaterfall() {
  const result = explainResult.value
  if (!waterfallChart || !waterfallElement.value || !result) return
  const contributions = result.contributions ?? []
  const contributionTotal = contributions.reduce((sum, item) => sum + item.shap, 0)
  const residual = result.prediction - result.base_value - contributionTotal
  const impacts = [
    ...contributions.map((item) => ({ label: displayFeature(item.feat), value: item.shap })),
    { label: '其他因子', value: residual },
  ]
  let current = result.base_value
  const levels = [current]
  const offsets = [0]
  const heights = [0]
  for (const impact of impacts) {
    const next = current + impact.value
    offsets.push(Math.min(current, next))
    heights.push(Math.abs(impact.value))
    current = next
    levels.push(current)
  }
  levels.push(result.prediction)
  offsets.push(0)
  heights.push(0)
  const categories = ['基线', ...impacts.map((item) => item.label), '预测值']
  const min = Math.min(...levels, result.base_value, result.prediction)
  const max = Math.max(...levels, result.base_value, result.prediction)
  const padding = Math.max((max - min) * 0.15, Math.abs(max) * 0.015, 1)
  const colors = [null, ...impacts.map((item) => item.value >= 0 ? '#4381ad' : '#c75e52'), null]
  const valuePath = [result.base_value, ...levels.slice(1, -1), result.prediction]
  waterfallChart.setOption({
    animation: false,
    textStyle: { fontFamily: 'DM Sans Variable, Microsoft YaHei, sans-serif' },
    grid: { top: 35, right: 24, bottom: 73, left: 54 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (items) => {
        const index = items?.[0]?.dataIndex
        if (index == null) return ''
        if (index === 0) return `base · ${result.base_value.toFixed(1)} kg/ha`
        if (index === categories.length - 1) return `prediction · ${result.prediction.toFixed(1)} kg/ha`
        const item = impacts[index - 1]
        return `${item.label}<br/>${item.value >= 0 ? '+' : ''}${item.value.toFixed(2)} kg/ha`
      },
    },
    xAxis: {
      type: 'category',
      data: categories,
      axisLabel: { color: '#52695d', interval: 0, rotate: 18, fontSize: 10 },
      axisLine: { lineStyle: { color: '#dfe8e0' } },
    },
    yAxis: {
      type: 'value',
      min: min - padding,
      max: max + padding,
      name: 'kg/ha',
      nameTextStyle: { color: '#627568', fontSize: 10 },
      axisLabel: { color: '#52695d', fontSize: 10 },
      splitLine: { lineStyle: { color: '#e5ede5', type: 'dashed' } },
    },
    series: [
      {
        name: '累计预测值',
        type: 'line',
        data: valuePath,
        symbol: 'circle',
        symbolSize: 5,
        lineStyle: { color: '#688874', type: 'dashed', width: 1 },
        itemStyle: { color: '#688874' },
        z: 1,
      },
      {
        name: 'SHAP 贡献',
        type: 'bar',
        stack: 'waterfall',
        data: offsets,
        barMaxWidth: 32,
        itemStyle: { color: 'transparent' },
        emphasis: { disabled: true },
        z: 2,
      },
      {
        name: '正负贡献',
        type: 'bar',
        stack: 'waterfall',
        data: heights.map((value, index) => ({
          value,
          itemStyle: { color: colors[index] ?? '#79a17e' },
        })),
        barMaxWidth: 32,
        z: 3,
      },
    ],
  }, true)
  waterfallEmpty.value = false
}

async function loadTimeSeries() {
  if (timeBusy.value) return
  timeBusy.value = true
  timeError.value = ''
  try {
    const [filtered, history, forecast] = await Promise.all([
      apiV2(`/v2/timeseries/filtered?field=${encodeURIComponent(timeField.value)}&limit=200`, {
        signal: AbortSignal.any([life.signal, AbortSignal.timeout(15000)]),
      }),
      api('/telemetry?mode=auto&limit=200', {
        signal: AbortSignal.any([life.signal, AbortSignal.timeout(15000)]),
      }),
      apiV2(`/v2/timeseries/forecast?field=${encodeURIComponent(timeField.value)}&horizon=6`, {
        signal: AbortSignal.any([life.signal, AbortSignal.timeout(20000)]),
      }).catch(() => ({ history: [], forecast: [], horizon: 6 })),
    ])
    timeRaw.value = filtered.raw ?? []
    timeFiltered.value = filtered.filtered ?? []
    futureValues.value = forecast.forecast ?? []
    const rows = [...(history.items ?? [])].sort(
      (left, right) => Date.parse(left.sampled_at) - Date.parse(right.sampled_at),
    )
    timeRows.value = rows
    const anomalyWindow = rows.map((reading) => ({
      temp: reading.temperature,
      humidity: reading.humidity,
      ...(Number.isFinite(reading.soil_moisture) ? { soil_moisture: reading.soil_moisture } : {}),
      ...(Number.isFinite(reading.lux) ? { lux: reading.lux } : {}),
    }))
    anomalyResults.value = await apiV2('/v2/timeseries/anomaly', {
      method: 'POST',
      body: { window: anomalyWindow },
      signal: AbortSignal.any([life.signal, AbortSignal.timeout(15000)]),
    })
    await nextTick()
    drawTimeSeries(rows)
  } catch (error) {
    if (!life.signal.aborted) {
      timeError.value = error.name === 'TimeoutError' ? '时序请求超时，请重试。' : error.message
    }
  } finally {
    timeBusy.value = false
  }
}

function drawTimeSeries(rows = timeRows.value) {
  if (!timeChart || !timeChartElement.value) return
  const count = Math.max(timeRaw.value.length, timeFiltered.value.length)
  const categories = Array.from({ length: count }, (_, index) => `${index + 1}`)
  const raw = Array.from({ length: count }, (_, index) => timeRaw.value[index] ?? null)
  const filtered = Array.from({ length: count }, (_, index) => timeFiltered.value[index] ?? null)
  const selected = timeFields.find(({ key }) => key === timeField.value)
  const chartAnomalies = (anomalyResults.value ?? [])
    .filter((item) => item.is_anomaly && rows.length)
    .map((item) => {
      const index = rows.length < 2 || count < 2 ? count - 1
        : Math.round(item.index / (rows.length - 1) * (count - 1))
      return {
        value: [categories[Math.max(0, index)], raw[Math.max(0, index)]],
        source: item.source,
        itemStyle: { color: '#c95046' },
        symbolSize: 10,
      }
    })
  const lastFiltered = filtered.at(-1)
  const forecast = futureValues.value.length && Number.isFinite(lastFiltered)
    ? [lastFiltered, ...futureValues.value] : []
  const futureCategories = futureValues.value.map((_, index) => `+${index + 1}h`)
  const allCategories = [...categories, ...futureCategories]
  const historicFiltered = [...filtered, ...Array(futureCategories.length).fill(null)]
  const forecastLine = forecast.length
    ? [...Array(Math.max(0, count - 1)).fill(null), ...forecast]
    : []
  timeChart.setOption({
    animation: false,
    textStyle: { fontFamily: 'DM Sans Variable, Microsoft YaHei, sans-serif' },
    legend: {
      top: 0,
      textStyle: { color: '#52695d', fontSize: 10 },
      data: ['原始读数', '卡尔曼滤波', ...(chartAnomalies.length ? ['异常点'] : []), ...(forecast.length ? ['未来 6 小时预测'] : [])],
    },
    grid: { top: 38, right: 18, bottom: 44, left: 50 },
    tooltip: {
      trigger: 'axis',
      formatter: (items) => items.map((item) => {
        const source = item.data?.source ? ` · source=${item.data.source}` : ''
        return `${item.marker}${item.seriesName} ${item.value?.[1] ?? item.value ?? '—'}${selected?.unit ?? ''}${source}`
      }).join('<br/>'),
    },
    xAxis: {
      type: 'category',
      data: allCategories,
      boundaryGap: false,
      axisLabel: { color: '#627568', fontSize: 9, hideOverlap: true },
      axisLine: { lineStyle: { color: '#dfe8e0' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      name: selected?.unit,
      nameTextStyle: { color: '#627568', fontSize: 10 },
      axisLabel: { color: '#52695d', fontSize: 10 },
      splitLine: { lineStyle: { color: '#e5ede5', type: 'dashed' } },
    },
    series: [
      {
        name: '原始读数',
        type: 'line',
        data: [...raw, ...Array(futureCategories.length).fill(null)],
        showSymbol: false,
        lineStyle: { color: '#9aa99d', width: 1 },
      },
      {
        name: '卡尔曼滤波',
        type: 'line',
        data: historicFiltered,
        showSymbol: false,
        lineStyle: { color: '#397a63', width: 2 },
      },
      ...(chartAnomalies.length ? [{
        name: '异常点',
        type: 'scatter',
        data: chartAnomalies,
        symbol: 'circle',
        itemStyle: { color: '#c95046' },
        z: 5,
      }] : []),
      ...(forecast.length ? [{
        name: '未来 6 小时预测',
        type: 'line',
        data: forecastLine,
        connectNulls: true,
        showSymbol: true,
        symbolSize: 5,
        lineStyle: { color: '#d19a41', width: 2, type: 'dashed' },
        itemStyle: { color: '#d19a41' },
      }] : []),
    ],
  }, true)
}

async function askRag() {
  if (!ragQuery.value.trim() || ragBusy.value) return
  ragBusy.value = true
  ragError.value = ''
  ragAnswer.value = null
  try {
    ragAnswer.value = await apiV2('/v2/rag/answer', {
      method: 'POST',
      body: { query: ragQuery.value.trim() },
      signal: AbortSignal.any([life.signal, AbortSignal.timeout(25000)]),
    })
  } catch (error) {
    if (!life.signal.aborted) ragError.value = error.message
  } finally {
    ragBusy.value = false
  }
}

watch([explainResult, waterfallElement], async ([result]) => {
  if (result) {
    await nextTick()
    drawWaterfall()
  }
})
watch([timeRaw, timeFiltered, anomalyResults, futureValues], () => drawTimeSeries())
watch(timeField, () => loadTimeSeries())

onMounted(async () => {
  waterfallChart = init(waterfallElement.value)
  timeChart = init(timeChartElement.value)
  waterfallObserver = new ResizeObserver(() => waterfallChart?.resize())
  timeObserver = new ResizeObserver(() => timeChart?.resize())
  waterfallObserver.observe(waterfallElement.value)
  timeObserver.observe(timeChartElement.value)
  try {
    const [model, sample] = await Promise.all([
      api('/model', { signal: life.signal }),
      api('/simulation?count=1', { signal: life.signal }),
    ])
    predictionModel.value = model
    form.crop = model.yield_crops?.[0] ?? ''
    snapshotMetrics(sample.items?.[0])
  } catch (error) {
    if (!life.signal.aborted) predictionError.value = error.message
  }
  loadTimeSeries()
})

onUnmounted(() => {
  life.abort()
  waterfallObserver?.disconnect()
  timeObserver?.disconnect()
  waterfallChart?.dispose()
  timeChart?.dispose()
  if (originalURLToRevoke) URL.revokeObjectURL(originalURLToRevoke)
})
</script>

<template>
  <div class="ai-lab">
    <div class="page-heading secondary-heading">
      <div>
        <h1>本地 AI 实验室</h1>
        <p>运行叶片识别、产量解释、参数优化、时序分析与本地知识问答。</p>
      </div>
      <RouterLink to="/predict" class="secondary-button">
        <Wheat :size="16" />作物预测<ArrowRight :size="15" />
      </RouterLink>
    </div>

    <section class="panel lab-section" aria-labelledby="disease-title">
      <div class="lab-heading">
        <div class="lab-title-icon"><ImagePlus :size="19" /></div>
        <div><h2 id="disease-title">叶片病害识别</h2><p>本地 PyTorch CPU 推理 · Grad-CAM 关注区域</p></div>
      </div>
      <input ref="diseaseInput" class="visually-hidden" type="file" accept="image/*" @change="readFile">
      <div class="disease-grid">
        <article class="image-column">
          <div class="image-column-heading"><strong>原始照片</strong><span>{{ selectedFile?.name || '等待上传' }}</span></div>
          <div class="disease-image-frame">
            <img :src="originalUrl || placeholderImage" alt="待诊断叶片原图">
            <div v-if="!selectedFile" class="image-hint">选择一张健康叶片或病叶照片开始诊断</div>
          </div>
          <div class="disease-actions">
            <button class="secondary-button" type="button" @click="diseaseInput?.click()"><ImagePlus :size="16" />选择叶片照片</button>
            <button class="primary-button" type="button" :disabled="!selectedFile || diagnosing" @click="diagnose">
              <Sparkles :size="16" />{{ diagnosing ? '正在本地分析…' : '开始诊断' }}
            </button>
          </div>
        </article>
        <article class="image-column">
          <div class="image-column-heading"><strong>Grad-CAM 热力图</strong><span v-if="diagnosisMs != null">{{ diagnosisMs }} ms</span></div>
          <div class="disease-image-frame heatmap-frame">
            <img v-if="diseaseHeatmap" :src="diseaseHeatmap" alt="Grad-CAM 病斑关注热力图叠图">
            <img v-else :src="placeholderImage" alt="热力图待生成的叶片占位图" class="placeholder-muted">
            <div v-if="!diseaseHeatmap" class="image-hint">模型就绪后显示热力图叠加结果</div>
          </div>
          <p v-if="diseaseError" class="form-error" role="alert">{{ diseaseError }}</p>
          <p v-else-if="diagnosis" class="diagnosis-summary">
            初步识别 <strong>{{ topLabel }}</strong>
            <span class="severity-badge" :class="severityClass">关注热区参考：{{ diagnosis.severity }}</span>
            · Grad-CAM 热区占比 {{ (diagnosis.lesion_ratio * 100).toFixed(1) }}%
            <small class="diagnosis-limitation">热力图反映模型关注区域，不代表真实病斑面积或田间发病程度，请结合现场观察。</small>
          </p>
          <div v-else class="diagnosis-summary muted-summary">诊断结果将在此显示。</div>
        </article>
      </div>
      <div v-if="diagnosis" class="diagnosis-details">
        <div class="top3-list">
          <h3>Top-3 病害概率</h3>
          <div v-for="item in diagnosis.top3" :key="item.label" class="top3-row">
            <span>{{ item.label.replaceAll('___', ' · ').replaceAll('_', ' ') }}</span>
            <div class="probability-track"><i :style="{ width: `${item.prob * 100}%` }"></i></div>
            <strong>{{ (item.prob * 100).toFixed(1) }}%</strong>
          </div>
        </div>
        <div v-if="diagnosisPrescription" class="prescription-box">
          <div class="prescription-heading"><strong>本地知识库防治建议</strong><span v-if="diagnosisPrescription.fallback">检索模板</span></div>
          <p>{{ diagnosisPrescription.answer }}</p>
          <small v-if="diagnosisPrescription.sources?.length">
            依据：{{ diagnosisPrescription.sources.map((item) => item.title).join('、') }}
          </small>
        </div>
        <p v-else class="small-empty">防治资料暂未关联；可在下方本地知识问答中继续查询。</p>
      </div>
    </section>

    <section class="prediction-grid lab-prediction-grid">
      <article class="panel lab-section" aria-labelledby="explain-title">
        <div class="lab-heading">
          <div class="lab-title-icon"><Activity :size="19" /></div>
          <div><h2 id="explain-title">XGBoost 可解释面板</h2><p>SHAP 单次归因 · 现有产量模型</p></div>
        </div>
        <label class="field model-crop-field">预测作物
          <select v-model="form.crop">
            <option v-for="crop in cropOptions" :key="crop" :value="crop">{{ cropName(crop) }}</option>
          </select>
        </label>
        <div class="lab-feature-grid">
          <label v-for="item in featureFields" :key="item.key" class="field">
            {{ item.label }} <small>{{ item.unit }}</small>
            <input v-model.number="form[item.key]" type="number" :min="item.min" :max="item.max" step="any">
          </label>
        </div>
        <div class="panel-actions">
          <button class="primary-button" type="button" :disabled="explainBusy || !predictionModel" @click="explain">
            <Sparkles :size="16" />{{ explainBusy ? '正在归因…' : '查看 SHAP 归因' }}
          </button>
          <span v-if="explainMs != null" class="subtle">本次请求 {{ explainMs }} ms</span>
        </div>
        <p v-if="predictionError" class="form-error" role="alert">{{ predictionError }}</p>
        <div class="waterfall-heading">
          <h3>基线 → 预测值</h3>
          <span v-if="explainResult">{{ explainResult.base_value.toFixed(1) }} → {{ explainResult.prediction.toFixed(1) }} kg/ha</span>
        </div>
        <div ref="waterfallElement" class="lab-chart waterfall-chart" role="img" aria-label="SHAP 正负贡献瀑布图"></div>
        <div class="contribution-legend"><span><i class="positive-swatch"></i>正贡献</span><span><i class="negative-swatch"></i>负贡献</span></div>
        <p class="result-note">贡献按绝对值显示前八项；“其他因子”用于连接基线和完整模型预测。</p>
      </article>

      <article class="panel lab-section" aria-labelledby="optimize-title">
        <div class="lab-heading">
          <div class="lab-title-icon"><FlaskConical :size="19" /></div>
          <div><h2 id="optimize-title">养分参数优化</h2><p>差分进化搜索 · 固定气候与作物条件</p></div>
        </div>
        <p class="subtle">选择要调整的传感器养分，并确认提交给模型的搜索区间。</p>
        <div class="bound-list">
          <div v-for="item in featureFields.slice(0, 3)" :key="item.key" class="bound-row">
            <label class="bound-choice">
              <input v-model="controllable" type="checkbox" :value="item.key">
              <span>{{ item.label }}</span>
            </label>
            <label>下限<input v-model.number="bounds[item.key].min" type="number" min="0" max="1999" step="any"></label>
            <label>上限<input v-model.number="bounds[item.key].max" type="number" min="0" max="1999" step="any"></label>
            <small>mg/kg</small>
          </div>
        </div>
        <div class="panel-actions">
          <button class="primary-button" type="button" :disabled="optimizeBusy || !predictionModel" @click="optimize">
            <FlaskConical :size="16" />{{ optimizeBusy ? '正在搜索…' : '计算优化方案' }}
          </button>
          <span v-if="optimizeMs != null" class="subtle">本次请求 {{ optimizeMs }} ms</span>
        </div>
        <div v-if="optimizeResult" class="optimization-result">
          <div class="table-scroll">
            <table>
              <thead><tr><th>当前配方</th><th>优化配方</th><th>预计增产</th></tr></thead>
              <tbody>
                <tr>
                  <td>{{ optimizeResult.current.yield.toFixed(1) }} kg/ha<small>{{ paramsText(optimizeResult.current.params) }}</small></td>
                  <td>{{ optimizeResult.optimized.yield.toFixed(1) }} kg/ha<small>{{ paramsText(optimizeResult.optimized.params) }}</small></td>
                  <td class="yield-delta">{{ optimizeResult.delta_yield >= 0 ? '+' : '' }}{{ optimizeResult.delta_yield.toFixed(1) }} kg/ha<small>{{ yieldPerMu(optimizeResult.delta_yield) }} kg/亩</small></td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="optimization-recommendation">{{ optimizeResult.recommendation }}</p>
          <p class="result-note">模型区间搜索结果仅用于方案比较；实际施肥须结合土壤检测、作物生育期和当地农技指导。</p>
        </div>
        <div v-else class="result-empty compact-empty"><span><Wheat :size="22" /></span><h3>等待参数优化</h3><p>确认当前输入和上方养分范围后开始搜索。</p></div>
      </article>
    </section>

    <section class="panel lab-section" aria-labelledby="evaluation-title">
      <div class="lab-heading">
        <div class="lab-title-icon"><Activity :size="19" /></div>
        <div><h2 id="evaluation-title">模型评估</h2><p>静态交叉验证结果 · 读取 scripts/artifacts 生成文件</p></div>
      </div>
      <p class="result-note">分类数据：{{ classificationSource }}。展示已有结果，不会在浏览器启动训练。</p>
      <h3 class="evaluation-subtitle">作物分类</h3>
      <div class="table-scroll evaluation-table">
        <table>
          <thead><tr><th>模型</th><th>Accuracy</th><th>F1 weighted</th></tr></thead>
          <tbody>
            <tr v-for="row in evaluationRows" :key="row.name">
              <td>{{ row.label }}</td>
              <td v-if="row.classification.status === 'skipped'" colspan="2">跳过：{{ row.classification.reason }}</td>
              <template v-else>
                <td>{{ row.classification.accuracy == null ? '—' : `${(row.classification.accuracy * 100).toFixed(2)}%` }}</td>
                <td>{{ row.classification.f1_weighted == null ? '—' : `${(row.classification.f1_weighted * 100).toFixed(2)}%` }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="result-note">产量数据：{{ yieldRegressionSource }}。</p>
      <h3 class="evaluation-subtitle">单位面积产量回归</h3>
      <div class="table-scroll evaluation-table">
        <table>
          <thead><tr><th>模型</th><th>MAE（kg/ha）</th><th>R²</th></tr></thead>
          <tbody>
            <tr v-for="row in evaluationRows" :key="row.name">
              <td>{{ row.label }}</td>
              <td v-if="row.yieldRegression.status === 'skipped'" colspan="2">跳过：{{ row.yieldRegression.reason }}</td>
              <template v-else>
                <td>{{ row.yieldRegression.mae == null ? '—' : row.yieldRegression.mae.toFixed(2) }}</td>
                <td>{{ row.yieldRegression.r2 == null ? '—' : row.yieldRegression.r2.toFixed(4) }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="matrix-grid">
        <figure v-for="model in evaluationModels" :key="model.name" class="matrix-card">
          <figcaption>{{ model.label }} · 作物分类混淆矩阵</figcaption>
          <img :src="model.image" :alt="`${model.label} 交叉验证混淆矩阵`">
        </figure>
      </div>
    </section>

    <section class="panel lab-section" aria-labelledby="timeseries-title">
      <div class="lab-heading">
        <div class="lab-title-icon"><Activity :size="19" /></div>
        <div><h2 id="timeseries-title">时序滤波、异常与预测</h2><p>原始读数 · 卡尔曼滤波 · 异常来源 · 未来预测</p></div>
      </div>
      <div class="timeseries-toolbar">
        <label class="field">监测字段
          <select v-model="timeField">
            <option v-for="item in timeFields" :key="item.key" :value="item.key">{{ item.label }}</option>
          </select>
        </label>
        <button class="secondary-button" type="button" :disabled="timeBusy" @click="loadTimeSeries">
          <Activity :size="15" />{{ timeBusy ? '更新中…' : '刷新时序' }}
        </button>
      </div>
      <p v-if="timeError" class="form-error" role="alert">{{ timeError }}</p>
      <div ref="timeChartElement" class="lab-chart timeseries-chart" role="img" aria-label="传感器原始、滤波、异常点和未来预测趋势图"></div>
      <div class="timeseries-key">
        <span><i class="raw-swatch"></i>原始读数</span>
        <span><i class="filtered-swatch"></i>卡尔曼滤波</span>
        <span><i class="anomaly-swatch"></i>异常散点（悬停查看 source）</span>
        <span><i class="forecast-swatch"></i>预测虚线</span>
      </div>
      <p v-if="!futureValues.length" class="result-note">预测点不足或预测服务暂不可用时，图表保留原始与滤波曲线。</p>
    </section>

    <section class="panel lab-section rag-section" aria-labelledby="rag-title">
      <div class="lab-heading">
        <div class="lab-title-icon"><Sparkles :size="19" /></div>
        <div><h2 id="rag-title">本地农业知识问答</h2><p>本机 NPU 小模型筛选 · 中文语义向量 + BM25 知识检索</p></div>
      </div>
      <form class="rag-form" @submit.prevent="askRag">
        <label class="field">描述症状或问题
          <textarea v-model="ragQuery" maxlength="500" rows="2" placeholder="例如：叶子发黄起黑斑，接下来怎么巡查和防治？"></textarea>
        </label>
        <button class="primary-button" type="submit" :disabled="ragBusy || !ragQuery.trim()">
          <Send :size="16" />{{ ragBusy ? '正在检索…' : '查询本地资料' }}
        </button>
      </form>
      <p v-if="ragError" class="form-error" role="alert">{{ ragError }}</p>
      <article v-if="ragAnswer" class="rag-bubble">
        <div class="rag-meta">
          <strong>禾见本地知识助手</strong>
          <span v-if="ragAnswer.fallback" class="fallback-badge">本地模型暂不可用，以下为检索结果</span>
          <span v-else class="local-badge">本地模型回答</span>
        </div>
        <p>{{ ragAnswer.answer }}</p>
        <ul v-if="ragAnswer.sources?.length" class="rag-sources">
          <li v-for="source in ragAnswer.sources" :key="source.id">{{ source.title }}</li>
        </ul>
      </article>
    </section>
  </div>
</template>

<style scoped>
.ai-lab { --lab-accent: #3e7557; display: grid; gap: 16px; }
.lab-prediction-grid { align-items: stretch; }
.lab-section { min-width: 0; padding: 19px; }
.lab-heading { display: flex; align-items: center; gap: 11px; margin-bottom: 16px; }
.lab-heading h2 { color: var(--heading); font-size: 16px; font-weight: 770; }
.lab-heading p { margin-top: 4px; color: var(--muted); font-size: 11px; line-height: 1.5; }
.lab-title-icon { width: 38px; height: 38px; display: grid; flex: 0 0 38px; place-items: center; border-radius: 10px; color: #3e7557; background: #edf4e9; }
.disease-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 15px; }
.image-column { min-width: 0; }
.image-column-heading { display: flex; justify-content: space-between; gap: 9px; margin-bottom: 7px; color: #425d4c; font-size: 11px; }
.image-column-heading span { overflow: hidden; color: #75877b; text-overflow: ellipsis; white-space: nowrap; }
.disease-image-frame { position: relative; display: grid; place-items: center; min-height: 205px; overflow: hidden; border: 1px solid #e3eae3; border-radius: 9px; background: #f2f5f0; }
.disease-image-frame img { display: block; width: 100%; height: 230px; object-fit: contain; }
.heatmap-frame img { mix-blend-mode: multiply; }
.placeholder-muted { opacity: .34; filter: saturate(.55); }
.image-hint { position: absolute; inset: auto 9px 9px; padding: 7px 8px; border: 1px solid #ffffffb3; border-radius: 6px; color: #3f594a; background: #ffffffdc; text-align: center; font-size: 10px; }
.disease-actions, .panel-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 9px; margin-top: 10px; }
.diagnosis-summary { min-height: 38px; margin-top: 9px; color: #526c59; font-size: 11px; line-height: 1.6; }
.diagnosis-summary strong { color: #315a40; }
.diagnosis-limitation { display: block; margin-top: 4px; color: #78877e; font-size: 10px; line-height: 1.5; }
.muted-summary { color: #78877e; }
.severity-badge { display: inline-flex; margin-inline: 4px; padding: 2px 7px; border-radius: 99px; font-weight: 750; }
.severity-light { color: #35684a; background: #e8f3e8; }
.severity-medium { color: #825a21; background: #fbf0da; }
.severity-heavy { color: #933f34; background: #fae9e5; }
.diagnosis-details { display: grid; grid-template-columns: minmax(0, .85fr) minmax(0, 1.15fr); gap: 14px; margin-top: 15px; padding-top: 15px; border-top: 1px solid #edf1ec; }
.top3-list { display: grid; align-content: start; gap: 10px; }
.top3-list h3, .waterfall-heading h3 { color: #395644; font-size: 12px; font-weight: 760; }
.top3-row { display: grid; grid-template-columns: minmax(90px, 1fr) minmax(60px, 1.3fr) 43px; align-items: center; gap: 8px; color: #526a5a; font-size: 10px; }
.top3-row > span { overflow-wrap: anywhere; }
.probability-track { height: 7px; overflow: hidden; border-radius: 9px; background: #edf2ec; }
.probability-track i { display: block; height: 100%; border-radius: inherit; background: #5d906d; }
.top3-row strong { color: #3f6650; text-align: right; font-variant-numeric: tabular-nums; }
.prescription-box { padding: 11px; border: 1px solid #e2ebe1; border-radius: 8px; background: #f8faf6; }
.prescription-heading { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; color: #3a6048; font-size: 11px; }
.prescription-heading span { color: #7c6a43; }
.prescription-box p { margin-top: 8px; color: #506658; font-size: 10px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.prescription-box small { display: block; margin-top: 7px; color: #74867a; font-size: 9px; line-height: 1.5; }
.model-crop-field { margin-bottom: 10px; }
.model-crop-field select, .timeseries-toolbar select {
  width: 100%; min-width: 0; height: 37px; padding: 7px 9px; border: 1px solid #dfe8df;
  border-radius: 7px; color: #273e32; background: #fcfdfb; font-size: 12px;
}
.lab-feature-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.lab-feature-grid .field { gap: 4px; font-size: 10px; }
.lab-feature-grid .field small { display: inline; color: #77877b; font-size: 9px; }
.lab-feature-grid input, .bound-row input:not([type="checkbox"]) {
  width: 100%; min-width: 0; height: 35px; padding: 6px 8px; border: 1px solid #e1e9e0; border-radius: 7px;
  color: #2b4535; background: #fcfdfb; font-size: 11px;
}
.waterfall-heading { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-top: 18px; }
.waterfall-heading span { color: #667c6e; font-size: 9px; }
.lab-chart { width: 100%; }
.waterfall-chart { height: 260px; }
.contribution-legend, .timeseries-key { display: flex; flex-wrap: wrap; gap: 13px; margin-top: 4px; color: #637769; font-size: 10px; }
.contribution-legend span, .timeseries-key span { display: inline-flex; align-items: center; gap: 5px; }
.contribution-legend i, .timeseries-key i { width: 14px; height: 4px; border-radius: 4px; }
.positive-swatch { background: #4381ad; }
.negative-swatch { background: #c75e52; }
.result-note { margin-top: 9px; color: #708176; font-size: 10px; line-height: 1.55; }
.subtle { color: #6c8072; font-size: 10px; }
.bound-list { display: grid; gap: 9px; margin-top: 14px; }
.bound-row { display: grid; grid-template-columns: minmax(85px, 1.25fr) minmax(65px, 1fr) minmax(65px, 1fr) auto; align-items: end; gap: 7px; padding-bottom: 8px; border-bottom: 1px solid #edf1ed; }
.bound-choice { display: inline-flex; align-items: center; gap: 6px; align-self: center; color: #405e4b; font-size: 11px; }
.bound-choice input { accent-color: #497d5b; }
.bound-row > label:not(.bound-choice) { display: grid; gap: 4px; color: #74867a; font-size: 9px; }
.bound-row > small { align-self: center; color: #728479; font-size: 9px; }
.bound-row input:not([type="checkbox"]) { height: 32px; }
.optimization-result { margin-top: 14px; }
.optimization-result table { min-width: 0; table-layout: fixed; white-space: normal; }
.optimization-result td { vertical-align: top; font-size: 11px; font-weight: 720; }
.optimization-result td small { display: block; margin-top: 5px; color: #718378; font-size: 9px; font-weight: 500; line-height: 1.55; }
.optimization-result .yield-delta { color: #3a7654; }
.optimization-recommendation { margin-top: 10px; color: #365d45; font-size: 11px; line-height: 1.55; }
.compact-empty { min-height: 152px; margin-top: 18px; }
.evaluation-table { margin-top: 12px; }
.evaluation-table table { min-width: 560px; }
.evaluation-subtitle { margin-top: 13px; color: #395644; font-size: 12px; font-weight: 760; }
.matrix-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 14px; }
.matrix-card { min-width: 0; margin: 0; padding: 9px; border: 1px solid #e8eee7; border-radius: 8px; background: #fafcf9; }
.matrix-card figcaption { margin-bottom: 7px; color: #526b59; font-size: 10px; font-weight: 710; }
.matrix-card img { display: block; width: 100%; aspect-ratio: 1 / 1; object-fit: contain; background: #fff; }
.timeseries-toolbar { display: flex; align-items: end; gap: 9px; }
.timeseries-toolbar .field { width: min(240px, 100%); }
.timeseries-chart { height: 300px; margin-top: 10px; }
.raw-swatch { background: #9aa99d; }
.filtered-swatch { background: #397a63; }
.anomaly-swatch { height: 9px !important; width: 9px !important; border-radius: 50% !important; background: #c95046; }
.forecast-swatch { height: 0 !important; border-top: 2px dashed #d19a41; }
.rag-form { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 10px; }
.rag-form textarea { width: 100%; min-height: 60px; padding: 9px; resize: vertical; border: 1px solid #dfe8df; border-radius: 8px; color: #273e32; background: #fcfdfb; font: inherit; font-size: 12px; }
.rag-bubble { margin-top: 13px; padding: 12px; border: 1px solid #e1eae0; border-radius: 9px; background: #f9fbf8; }
.rag-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; color: #3e5f48; font-size: 11px; }
.fallback-badge, .local-badge { padding: 3px 7px; border-radius: 99px; color: #785b2d; background: #fbf1de; font-size: 9px; }
.local-badge { color: #37694d; background: #eaf3e8; }
.rag-bubble > p { margin-top: 9px; color: #40594a; font-size: 11px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.rag-sources { display: flex; flex-wrap: wrap; gap: 5px 12px; margin: 9px 0 0; padding-left: 17px; color: #73847a; font-size: 9px; }
.form-error { margin-top: 9px; padding: 8px 10px; border-radius: 7px; color: #8d3f32; background: #fff0ed; font-size: 11px; line-height: 1.5; }
.visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }

@media (max-width: 780px) {
  .lab-prediction-grid, .disease-grid { grid-template-columns: minmax(0, 1fr); }
  .diagnosis-details { grid-template-columns: minmax(0, 1fr); }
  .matrix-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 480px) {
  .lab-section { padding: 13px; }
  .disease-image-frame img { height: 190px; }
  .bound-row { grid-template-columns: minmax(77px, 1fr) minmax(54px, .9fr) minmax(54px, .9fr); }
  .bound-row > small { display: none; }
  .rag-form { grid-template-columns: minmax(0, 1fr); }
  .matrix-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
