<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElAlert, ElButton, ElForm, ElFormItem, ElInputNumber, ElOption, ElSelect } from 'element-plus'
import 'element-plus/es/components/base/style/css'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/option/style/css'
import {
  ArrowDown, ArrowRight, ClipboardList, FlaskConical, Keyboard, MessageSquare, RadioTower, Radar, SlidersHorizontal, Sprout, Wheat,
} from '@lucide/vue'
import ParameterRadar from '../components/ParameterRadar.vue'
import PlantingPlan from '../components/PlantingPlan.vue'
import PredictionResult from '../components/PredictionResult.vue'
import {
  activePlot, api, canUseMonitoring, cropName, dateLabel, manualPredictionMetrics, metrics, monitorLabels, pesticideMetric,
  predictionMetrics, rainfallMetric, refreshProfile, selectDevice, sourceNames, timeLabel, workspace, yieldCrops,
} from '../data'

const boards = [
  { key: 'recommendation', label: '作物推荐', model: '随机森林', action: '推荐作物', icon: Sprout },
  { key: 'yield', label: '产量预测', model: 'XGBoost', action: '预测产量', icon: Wheat },
]
const route = useRoute()
const plotKey = computed(() => `${canUseMonitoring.value}:${activePlot.value?.id ?? ''}:${activePlot.value?.device_id ?? ''}`)
const canReadHardware = computed(() => canUseMonitoring.value && activePlot.value?.mode !== 'simulated')
const board = computed(() => route.query.kind === 'yield' ? boards[1] : boards[0])
const isYield = computed(() => board.value.key === 'yield')
const fieldGroups = computed(() => [
  {
    title: '气象与土壤',
    metrics: isYield.value ? [...metrics.slice(0, 2), rainfallMetric] : [...metrics.slice(0, 3), rainfallMetric],
  },
  { title: '土壤养分', metrics: metrics.slice(3) },
])
const activeMetrics = computed(() => isYield.value
  ? [...predictionMetrics.filter(({ key }) => key !== 'ph'), pesticideMetric]
  : predictionMetrics)
const form = reactive({ crop: '', ...Object.fromEntries(manualPredictionMetrics.map(({ key }) => [key, null])) })
const formRef = ref()
const model = ref(null)
const sample = shallowRef(null)
const results = reactive({ recommendation: null, yield: null })
const result = computed(() => results[board.value.key])
const planSection = ref(null)
const resultValues = computed(() => result.value && {
  ...result.value.features, pesticide_kg_ha: result.value.pesticide_kg_ha,
})
const loadingSample = ref('')
const sending = ref(false)
const busy = computed(() => sending.value || Boolean(loadingSample.value))
const sampleError = ref('')
const predictionError = ref('')
const cropOptions = computed(() => model.value?.yield_crops ?? Object.keys(yieldCrops))
const deviceOptions = computed(() => workspace.devices.length
  ? workspace.devices
  : workspace.device ? [workspace.device] : [])
const life = new AbortController()
let sampleRequest
let predictionRequest

const rules = Object.fromEntries(manualPredictionMetrics.map(({ key, label, range: [min, max] }) => [
  key,
  [
    { required: true, message: `请填写${label}` },
    {
      type: 'number', min, ...(max != null ? { max } : {}),
      message: max == null ? `${label}须大于或等于 ${min}` : `${label}须在 ${min} 至 ${max} 之间`,
    },
  ],
]))
rules.crop = { required: true, message: '请选择作物种类' }

const sampleLabel = computed(() => {
  if (!sample.value) return '手动录入'
  const { source, deviceId, sampledAt } = sample.value
  return `${source === 'hardware' ? deviceId : '模拟采样'} · ${timeLabel(sampledAt)}`
})
const sampleHint = computed(() => {
  if (!sample.value) return ''
  const missing = [
    !sample.value.keys.includes('rainfall') && form.rainfall == null && '降雨量',
    isYield.value && !form.crop && '作物种类',
    isYield.value && form.pesticide_kg_ha == null && '农药用量',
  ].filter(Boolean)
  return missing.length ? `请补填${missing.join('、')}。` : '提交时使用这条采样。'
})

async function fillFromSample(source) {
  if (sending.value || !canUseMonitoring.value || (source === 'hardware' && !canReadHardware.value)) return
  sampleRequest?.abort()
  sampleRequest = new AbortController()
  const { signal } = sampleRequest
  const options = { signal: AbortSignal.any([signal, life.signal, AbortSignal.timeout(9000)]) }
  const plot = activePlot.value
  sampleError.value = ''
  predictionError.value = ''
  loadingSample.value = source
  try {
    const query = new URLSearchParams({ mode: 'hardware', hours: '1' })
    const simulation = new URLSearchParams({ count: '1' })
    if (plot) {
      query.set('plot_id', plot.id)
      simulation.set('plot_id', plot.id)
    } else if (workspace.device) query.set('device', workspace.device)
    const data = await api(source === 'hardware' ? `/monitor?${query}` : `/simulation?${simulation}`, options)
    if (signal.aborted || life.signal.aborted) return
    if (source === 'hardware' && (data.status !== 'live' || !data.latest)) {
      throw new Error(`${monitorLabels[data.status] || '没有最新有效采样'}。可手动填写或载入模拟数据。`)
    }
    const reading = source === 'hardware' ? data.latest : data.items[0]
    const keys = predictionMetrics.filter(({ key }) => Number.isFinite(reading[key])).map(({ key }) => key)
    // 替换已有采样值。此前手动填写的降雨量可作为新采样缺失雨量时的补充。
    for (const key of sample.value?.keys ?? []) form[key] = null
    for (const key of keys) form[key] = reading[key]
    sample.value = { source, deviceId: data.device_id, sampledAt: reading.sampled_at, keys }
    formRef.value?.clearValidate()
  } catch (error) {
    if (!signal.aborted && !life.signal.aborted) {
      sampleError.value = error.name === 'TimeoutError' ? '读取采样超时，请重试。' : error.message
    }
  } finally {
    if (!signal.aborted) loadingSample.value = ''
  }
}

function useManualInput() {
  sample.value = null
  sampleError.value = ''
  predictionError.value = ''
}

function changeDevice(device) {
  selectDevice(device)
  if (sample.value?.source === 'hardware' && sample.value.deviceId !== device) {
    for (const key of sample.value.keys) form[key] = null
    useManualInput()
    formRef.value?.clearValidate()
  }
  sampleError.value = ''
}

function showPlantingPlan() {
  planSection.value?.focus({ preventScroll: true })
  planSection.value?.scrollIntoView({ block: 'start' })
}

async function submit() {
  if (busy.value || !canUseMonitoring.value) return
  predictionError.value = ''
  sending.value = true
  const kind = board.value.key
  const plot = activePlot.value
  const request = new AbortController()
  predictionRequest = request
  const signal = AbortSignal.any([life.signal, request.signal])
  try {
    const valid = await formRef.value.validate().catch(() => false)
    if (!valid || signal.aborted || kind !== board.value.key) return

    const body = { source: sample.value?.source ?? 'manual' }
    if (plot) body.plot_id = plot.id
    if (sample.value) {
      // 由服务端读取对应时间的硬件点。表单只上传设备缺失的补充参数。
      body.sampled_at = sample.value.sampledAt
      if (body.source === 'hardware') body.device_id = sample.value.deviceId
      if (!sample.value.keys.includes('rainfall')) body.rainfall = form.rainfall
    } else {
      body.features = Object.fromEntries(
        activeMetrics.value.filter(({ key }) => key !== pesticideMetric.key).map(({ key }) => [key, form[key]]),
      )
    }
    if (kind === 'yield') {
      body.crop = form.crop
      body.pesticide_kg_ha = form.pesticide_kg_ha
    }

    const result = await api(`/predictions/${kind}`, { method: 'POST', body, signal })
    if (!signal.aborted) results[kind] = result
    refreshProfile().catch(() => {})
  } catch (error) {
    if (!signal.aborted) predictionError.value = error.message
  } finally {
    if (predictionRequest === request) sending.value = false
  }
}

watch(board, () => {
  predictionError.value = ''
  formRef.value?.clearValidate()
})
watch([plotKey, () => route.query.source], ([key, source], prior) => {
  if (prior?.[0] && key !== prior[0]) {
    sampleRequest?.abort()
    predictionRequest?.abort()
    predictionRequest = null
    loadingSample.value = ''
    sending.value = false
    useManualInput()
    form.crop = ''
    for (const { key: metric } of manualPredictionMetrics) form[metric] = null
    results.recommendation = results.yield = null
    formRef.value?.clearValidate()
  }
  if (source === 'simulated' || source === 'hardware') fillFromSample(source)
}, { immediate: true })
onMounted(async () => {
  try {
    model.value = await api('/model', { signal: life.signal })
    if (form.crop && !cropOptions.value.includes(form.crop)) form.crop = ''
  } catch { /* 仍可填写并提交，服务端会校验作物范围。 */ }
})
onUnmounted(() => life.abort())
</script>

<template>
  <div class="prediction-page">
    <div class="page-heading secondary-heading">
      <div>
        <h1>智能预测</h1>
        <p>根据田间条件推荐作物、生成种植方案并估算单位面积产量。</p>
      </div>
      <RouterLink to="/history" class="secondary-button prediction-history">
        <ClipboardList :size="16" />预测记录<ArrowRight :size="15" />
      </RouterLink>
    </div>

    <nav class="prediction-tabs" aria-label="预测类型">
      <RouterLink v-for="item in boards" :key="item.key" :to="{ query: { ...route.query, kind: item.key } }"
        :aria-current="board.key === item.key ? 'page' : null">
        <component :is="item.icon" :size="19" />{{ item.label }}
      </RouterLink>
    </nav>

    <div class="prediction-grid">
      <section class="panel form-panel prediction-input" aria-labelledby="input-title">
        <div class="form-panel-heading">
          <span class="feature-icon"><SlidersHorizontal :size="19" /></span>
          <h2 id="input-title">{{ board.label }}参数</h2>
          <span v-if="activePlot" class="subtle prediction-plot">{{ activePlot.name }}</span>
        </div>

        <div class="sample-controls">
          <div class="sample-actions">
            <ElSelect v-if="!activePlot" :model-value="workspace.device" :disabled="busy" aria-label="采集设备"
              placeholder="默认设备" no-data-text="暂无设备" @update:model-value="changeDevice">
              <ElOption v-for="device in deviceOptions" :key="device" :value="device" :label="device" />
            </ElSelect>
            <ElButton :disabled="busy || !canReadHardware" :loading="loadingSample === 'hardware'" @click="fillFromSample('hardware')">
              <RadioTower v-if="loadingSample !== 'hardware'" :size="16" />读取最新硬件数据
            </ElButton>
            <ElButton :disabled="busy || !canUseMonitoring" :loading="loadingSample === 'simulated'" @click="fillFromSample('simulated')">
              <FlaskConical v-if="loadingSample !== 'simulated'" :size="15" />载入模拟数据
            </ElButton>
          </div>
          <div class="sample-status">
            <span class="sample-source" :data-source="sample?.source" :title="sample ? dateLabel(sample.sampledAt) : null"
              role="status">
              <RadioTower v-if="sample?.source === 'hardware'" :size="15" />
              <FlaskConical v-else-if="sample?.source === 'simulated'" :size="15" />
              <Keyboard v-else :size="15" />
              {{ sampleLabel }}
            </span>
            <button v-if="sample" type="button" class="text-button" :disabled="busy" @click="useManualInput">改为手动录入</button>
          </div>
          <p v-if="sampleHint" class="sample-hint">{{ sampleHint }}</p>
        </div>
        <ElAlert v-if="sampleError" :title="sampleError" type="warning" :closable="false" show-icon />

        <!-- 数值允许小数，提交时统一使用 Element Plus 的字段校验。 -->
        <ElForm ref="formRef" class="prediction-parameters" :model="form" :rules="rules" :disabled="busy"
          label-position="top" hide-required-asterisk novalidate @submit.prevent="submit">
          <div v-for="group in fieldGroups" :key="group.title" class="parameter-group">
            <h3>{{ group.title }}</h3>
            <div class="parameter-fields" :class="{ 'parameter-fields-three': group.metrics.length === 3 }">
              <ElFormItem v-for="field in group.metrics" :key="field.key" :label="field.label" :prop="field.key">
                <ElInputNumber v-model="form[field.key]" :controls="false" :value-on-clear="null"
                  :readonly="sample?.keys.includes(field.key)" :validate-event="false" :disabled-scientific="true"
                  placeholder="请输入" inputmode="decimal" @input="formRef?.clearValidate(field.key)">
                  <template v-if="field.unit" #suffix><span class="parameter-unit">{{ field.unit }}</span></template>
                </ElInputNumber>
              </ElFormItem>
            </div>
          </div>

          <div v-if="isYield" class="parameter-group">
            <h3>作物与投入</h3>
            <div class="parameter-fields">
              <ElFormItem label="作物种类" prop="crop">
                <ElSelect v-model="form.crop" placeholder="请选择作物" no-data-text="暂无作物">
                  <ElOption v-for="crop in cropOptions" :key="crop" :value="crop" :label="cropName(crop)" />
                </ElSelect>
              </ElFormItem>
              <ElFormItem :label="pesticideMetric.label" :prop="pesticideMetric.key">
                <ElInputNumber v-model="form.pesticide_kg_ha" :controls="false" :value-on-clear="null"
                  :validate-event="false" :disabled-scientific="true" placeholder="未用药填 0" inputmode="decimal"
                  @input="formRef?.clearValidate(pesticideMetric.key)">
                  <template #suffix><span class="parameter-unit">{{ pesticideMetric.unit }}</span></template>
                </ElInputNumber>
              </ElFormItem>
            </div>
          </div>

          <ElAlert v-if="predictionError" :title="predictionError" type="error" :closable="false" show-icon />
          <ElButton class="prediction-submit" type="primary" native-type="submit" :loading="sending" :disabled="busy || !canUseMonitoring">
            {{ sending ? '正在预测…' : board.action }}<ArrowRight v-if="!sending" :size="17" />
          </ElButton>
        </ElForm>
      </section>

      <section class="panel results-panel prediction-output" aria-labelledby="result-title">
        <div class="form-panel-heading">
          <span class="feature-icon"><component :is="board.icon" :size="20" /></span>
          <div>
            <h2 id="result-title">{{ board.label }}结果</h2>
            <p>{{ board.model }}<template v-if="result"> · {{ sourceNames[result.source] }} · {{ dateLabel(result.created_at) }}</template></p>
          </div>
        </div>

        <div aria-live="polite" class="prediction-response">
          <PredictionResult v-if="result" :result="result" />
          <p v-else class="prediction-awaiting">提交参数后查看{{ isYield ? '单位面积产量' : '推荐作物' }}与种植建议。</p>
        </div>
        <div v-if="result" class="prediction-followups">
          <button v-if="result.planting_plan" type="button" class="secondary-button plan-jump" @click="showPlantingPlan">
            <Sprout :size="16" />查看{{ result.planting_plan.crop_name }}种植方案<ArrowDown :size="15" />
          </button>
          <RouterLink :to="{ path: '/assistant', query: { prediction: result.id } }" class="secondary-button">
            <MessageSquare :size="16" />带入农业问答
          </RouterLink>
        </div>

        <figure class="parameter-figure" aria-labelledby="radar-title">
          <div class="section-title">
            <Radar :size="17" /><h3 id="radar-title">参数雷达图</h3>
          </div>
          <ParameterRadar :fields="activeMetrics" :values="resultValues" />
          <figcaption>各轴独立缩放，图中标注为预测使用的原始数值。</figcaption>
        </figure>
      </section>
    </div>
    <div v-if="result?.planting_plan" ref="planSection" class="prediction-plan" tabindex="-1">
      <PlantingPlan :key="result.id" :record="result" />
    </div>
  </div>
</template>

<style scoped>
.prediction-plot { min-width: 0; margin-left: auto; text-overflow: ellipsis; white-space: nowrap; overflow: hidden; }
.prediction-page {
  --el-color-primary: var(--brand);
  --el-color-primary-dark-2: var(--brand-strong);
  --el-color-primary-light-3: #4d8265;
  --el-color-primary-light-5: #7fa58e;
  --el-color-primary-light-7: #b3cbb9;
  --el-color-primary-light-8: #d1e1d3;
  --el-color-primary-light-9: #eff5ed;
  --el-text-color-primary: var(--ink);
  --el-text-color-regular: var(--ink-2);
  --el-text-color-placeholder: var(--ink-4);
  --el-border-color: var(--border-strong);
  --el-border-color-light: var(--border);
  --el-border-radius-base: var(--r-sm);
  --el-font-size-base: var(--text-sm);
}
.prediction-tabs { display: flex; gap: var(--space-6); margin-bottom: var(--space-5); border-bottom: 1px solid var(--border); }
.prediction-tabs a {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0 var(--space-1) var(--space-3);
  margin-bottom: -1px;
  border-bottom: 2px solid transparent;
  color: var(--ink-3);
  font-size: var(--text-md);
  font-weight: 600;
  transition: color var(--transition), border-color var(--transition);
}
.prediction-tabs a:hover { color: var(--ink); }
.prediction-tabs a[aria-current="page"] { color: var(--brand-strong); border-color: var(--brand); font-weight: 700; }
.prediction-grid { grid-template-columns: minmax(0, 1.12fr) minmax(0, 1fr); gap: var(--space-4); }
.prediction-input, .prediction-output { min-width: 0; padding: clamp(16px, 1.8vw, 24px); }
.sample-controls {
  display: grid;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--r-md);
  background: var(--surface-muted);
}
.sample-actions { display: flex; flex-wrap: wrap; align-items: stretch; gap: var(--space-2); }
.sample-actions :deep(.el-select) { flex: 1 1 120px; min-width: 120px; }
.sample-actions :deep(.el-button) { margin-left: 0; padding-inline: var(--space-3); min-height: var(--control-h); }
:deep(.el-button > span) { gap: 6px; }
.sample-status { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); flex-wrap: wrap; }
.sample-source { display: inline-flex; align-items: center; gap: 6px; color: var(--brand-ink); font-size: var(--text-xs); font-weight: 700; }
.sample-source[data-source="simulated"] { color: var(--warn); }
.sample-hint { color: var(--ink-3); font-size: var(--text-xs); line-height: var(--leading-normal); }
.prediction-input > :deep(.el-alert) { margin-bottom: var(--space-4); }
.prediction-parameters { display: grid; gap: var(--space-4); }
.parameter-group h3 {
  padding-bottom: var(--space-2);
  margin-bottom: var(--space-3);
  border-bottom: 1px solid var(--border);
  color: var(--ink);
  font-size: var(--text-sm);
}
.parameter-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
.parameter-fields-three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.parameter-fields :deep(.el-form-item) { min-width: 0; margin-bottom: 0; }
.parameter-fields :deep(.el-form-item__label) { margin-bottom: 6px; padding: 0; color: var(--ink-2); font-size: var(--text-xs); font-weight: 600; line-height: 1.45; }
.parameter-fields :deep(.el-form-item__error) { position: static; padding-top: 4px; line-height: 1.35; }
.parameter-fields :deep(.el-input-number), .parameter-fields :deep(.el-select) { width: 100%; }
.parameter-fields :deep(.el-input__wrapper), .parameter-fields :deep(.el-select__wrapper) { min-height: var(--control-h); }
.parameter-fields :deep(.el-input__inner) { text-align: start; font-variant-numeric: tabular-nums; }
.parameter-fields :deep(.el-input__wrapper:has(input[readonly]:not([role="combobox"]))) { background: var(--surface-sunken); }
.parameter-unit { color: var(--ink-3); font-size: var(--text-2xs); }
.prediction-submit { width: 100%; height: var(--control-h-lg); margin-top: var(--space-1); font-size: var(--text-md); }
.prediction-submit :deep(> span) { width: 100%; justify-content: space-between; }
.prediction-awaiting {
  padding: var(--space-4);
  border: 1px dashed var(--border-strong);
  border-radius: var(--r-md);
  background: var(--surface-muted);
  color: var(--ink-3);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}
.prediction-followups { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-3); }
.plan-jump { color: var(--brand-strong); }
.prediction-plan { margin-top: var(--space-4); scroll-margin-top: var(--space-3); }
.parameter-figure { margin: var(--space-4) 0 0; padding-top: var(--space-4); border-top: 1px solid var(--border); }
.parameter-figure h3 { font-size: var(--text-md); }
.parameter-figure figcaption { margin-top: var(--space-2); color: var(--ink-3); font-size: var(--text-2xs); line-height: var(--leading-normal); text-align: center; }
@media (max-width: 1000px) {
  .prediction-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 440px) {
  .prediction-tabs { gap: var(--space-4); margin-bottom: var(--space-4); }
  .sample-actions :deep(.el-select) { flex-basis: 100%; }
  .sample-actions :deep(.el-button) { flex: 1; }
  .parameter-fields { column-gap: var(--space-2); }
  .parameter-fields-three { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
