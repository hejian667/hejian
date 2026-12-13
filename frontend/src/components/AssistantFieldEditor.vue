<script setup>
import { onDeactivated, onUnmounted, reactive, ref, shallowRef } from 'vue'
import { ArrowDownToLine, MapPin, SlidersHorizontal, X } from '@lucide/vue'
import { activePlot, api, cropName, dateLabel, monitorMode, predictionMetrics, sourceNames, workspace } from '../data'

const props = defineProps({
  modelValue: { type: Object, default: null },
  disabled: Boolean,
})
const emit = defineEmits(['update:modelValue'])
const dialog = ref()
const loading = ref(false)
const error = ref('')
const dialogError = ref('')
const selected = shallowRef(null)
const form = reactive({ source: 'manual', crop: '', region: '', device: '', plot: null, values: {} })
const sourceOptions = ['manual', 'hardware', 'simulated']
const life = new AbortController()

async function loadField(source, device, predictionId, plot = activePlot.value) {
  const query = new URLSearchParams({ source })
  if (predictionId) query.set('prediction_id', predictionId)
  else if (plot) query.set('plot_id', plot.id)
  else if ((source === 'hardware' || source === 'auto') && device) query.set('device', device)
  return api(`/assistant/field?${query}`, { signal: AbortSignal.any([life.signal, AbortSignal.timeout(10000)]) })
}

async function attachCurrent(predictionId) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const source = monitorMode.value === 'simulated' ? 'simulated' : 'auto'
    const plotId = activePlot.value?.id
    const field = await loadField(source, workspace.device, predictionId)
    if (!predictionId && activePlot.value?.id !== plotId) return
    if (props.modelValue?.source === field.source && props.modelValue.plot_id === field.plot_id && !predictionId) {
      field.crop = props.modelValue.crop
      field.region = props.modelValue.region
      if (field.values.rainfall == null && props.modelValue.rainfall_manual) {
        field.values.rainfall = props.modelValue.values.rainfall
        field.rainfall_manual = true
      }
    }
    emit('update:modelValue', field)
    return true
  } catch (failure) {
    error.value = `${failure.message} 可在地块设置中选择其他来源。`
  } finally {
    loading.value = false
  }
}

function setForm(field) {
  selected.value = field
  form.crop = field?.crop ? cropName(field.crop) : ''
  form.region = field?.region ?? ''
  form.values = { ...field?.values }
}

function open() {
  form.plot = props.modelValue?.plot_id
    ? workspace.plots.find((plot) => plot.id === props.modelValue.plot_id) ?? activePlot.value
    : activePlot.value
  form.source = props.modelValue?.source ?? 'manual'
  form.device = props.modelValue?.device_id ?? workspace.device
  setForm(props.modelValue)
  dialogError.value = ''
  dialog.value.showModal()
}

function changeSource() {
  const { crop, region } = form
  setForm(null)
  form.crop = crop
  form.region = region
  form.device = workspace.device
  dialogError.value = ''
}

async function readSelectedSource() {
  loading.value = true
  dialogError.value = ''
  try {
    const field = await loadField(form.source, form.device, null, form.plot)
    const { crop, region } = form
    setForm(field)
    form.crop ||= crop
    form.region ||= region
  } catch (failure) {
    dialogError.value = failure.message
  } finally {
    loading.value = false
  }
}

function save() {
  const { source, crop, region } = form
  const values = Object.fromEntries(
    Object.entries(form.values).filter(([, value]) => typeof value === 'number' && Number.isFinite(value)),
  )
  const field = selected.value
  if (source === 'manual' && !crop.trim() && !region.trim() && !Object.keys(values).length) {
    dialogError.value = '请填写至少一项地块信息。'
    return
  }
  if (source !== 'manual' && !field) {
    dialogError.value = '请先读取所选来源的采样。'
    return
  }
  emit('update:modelValue', {
    plot_id: form.plot?.id ?? null, plot_name: form.plot?.name ?? null,
    ...field, source, crop: crop.trim() || null, region: region.trim() || null, values,
    rainfall_manual: source !== 'manual' && values.rainfall != null &&
      (field?.values.rainfall !== values.rainfall || field?.rainfall_manual),
  })
  error.value = ''
  dialog.value.close()
}

defineExpose({ attachCurrent, loading })
onDeactivated(() => {
  if (dialog.value?.open) dialog.value.close()
})
onUnmounted(() => life.abort())
</script>

<template>
  <div class="field-tools">
    <button type="button" class="secondary-button button-sm" :disabled="disabled || loading" @click="attachCurrent()">
      <MapPin :size="15" />{{ loading && !dialog?.open ? '读取中…' : '带入当前地块' }}
    </button>
    <button type="button" class="secondary-button button-sm" :disabled="disabled || loading" @click="open">
      <SlidersHorizontal :size="15" />地块设置
    </button>
    <p v-if="error" class="field-read-error" role="alert">{{ error }}</p>
  </div>
  <Teleport to="body">
    <dialog ref="dialog" class="field-dialog" aria-labelledby="assistant-field-title" @cancel.prevent="dialog.close()">
      <form @submit.prevent="save">
        <header class="field-dialog-header">
          <h2 id="assistant-field-title">带入地块资料</h2>
          <button type="button" class="icon-button" aria-label="关闭地块设置" @click="dialog.close()"><X :size="18" /></button>
        </header>
        <fieldset :disabled="loading">
          <p v-if="form.plot" class="field-selected">{{ form.plot.name }}</p>
          <div class="field-source-row">
            <label class="field">
              <span>参数来源</span>
              <select v-model="form.source" @change="changeSource">
                <option v-for="source in sourceOptions" :key="source" :value="source"
                  :disabled="source === 'hardware' && form.plot && !form.plot.device_id">{{ sourceNames[source] }}</option>
              </select>
            </label>
            <label v-if="form.source === 'hardware' && !form.plot" class="field">
              <span>采集设备</span>
              <select v-model="form.device" @change="selected = null; form.values = {}">
                <option value="">默认设备</option>
                <option v-for="device in workspace.devices" :key="device" :value="device">{{ device }}</option>
              </select>
            </label>
            <button type="button" class="secondary-button" @click="readSelectedSource">
              <ArrowDownToLine :size="15" />{{ form.source === 'manual' ? '载入最近手动预测' : '读取采样' }}
            </button>
          </div>
          <p v-if="selected" class="field-selected">
            {{ sourceNames[selected.source] }}
            <template v-if="selected.device_id && selected.source === 'hardware'"> · {{ selected.device_id }}</template>
            <template v-if="selected.sampled_at"> · {{ dateLabel(selected.sampled_at) }}</template>
            <template v-if="selected.suggested_crop"> · 推荐候选 {{ cropName(selected.suggested_crop) }}</template>
          </p>
          <div class="field-inputs">
            <label class="field"><span>当前作物</span><input v-model="form.crop" maxlength="80" placeholder="例如番茄"></label>
            <label class="field"><span>所在区域</span><input v-model="form.region" maxlength="80" placeholder="例如山东潍坊"></label>
            <label v-for="metric in predictionMetrics" :key="metric.key" class="field">
              <span>{{ metric.label }} <small v-if="metric.unit">({{ metric.unit }})</small></span>
              <input v-model.number="form.values[metric.key]" type="number" step="any"
                :min="metric.range[0]" :max="metric.range[1]"
                :readonly="form.source !== 'manual' && metric.key !== 'rainfall'" placeholder="未提供">
            </label>
          </div>
        </fieldset>
        <p v-if="dialogError" class="field-read-error" role="alert">{{ dialogError }}</p>
        <footer class="field-dialog-actions">
          <button type="button" class="secondary-button" @click="dialog.close()">取消</button>
          <button type="submit" class="primary-button" :disabled="loading">{{ loading ? '读取中…' : '带入对话' }}</button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.field-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.field-read-error { color: var(--danger); font-size: var(--text-xs); line-height: var(--leading-normal); }
.field-tools > p { flex-basis: 100%; }
.field-dialog {
  width: min(590px, calc(100vw - 24px));
  max-height: calc(100dvh - 30px);
  padding: var(--space-5);
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
  color: var(--ink-2);
  box-shadow: var(--shadow-lg);
}
.field-dialog::backdrop { background: rgba(18, 40, 31, .5); }
.field-dialog-header, .field-dialog-actions, .field-source-row { display: flex; align-items: center; gap: var(--space-2); }
.field-dialog-header { justify-content: space-between; margin-bottom: var(--space-4); }
.field-dialog-header h2 { color: var(--ink); font-size: var(--text-xl); }
.field-dialog-header .icon-button { width: var(--control-h-sm); height: var(--control-h-sm); }
.field-dialog fieldset { margin: 0; padding: 0; border: 0; }
.field-source-row { align-items: end; flex-wrap: wrap; margin-bottom: var(--space-3); }
.field-source-row .field { flex: 1 1 120px; }
.field-inputs { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-3); }
.field-inputs small { color: var(--ink-3); font-weight: 500; }
.field-selected { margin-bottom: var(--space-3); color: var(--brand-ink); font-size: var(--text-xs); font-weight: 600; }
.field-dialog .field-read-error { margin-top: var(--space-2); padding: var(--space-2) var(--space-3); border: 1px solid var(--danger-border); border-radius: var(--r-sm); background: var(--danger-soft); }
.field-dialog-actions { justify-content: flex-end; margin-top: var(--space-4); }
@media (max-width: 480px) {
  .field-dialog { padding: var(--space-3); }
  .field-inputs { gap: var(--space-2); }
  .field-dialog-actions > :is(.primary-button, .secondary-button) { flex: 1; }
}
</style>
