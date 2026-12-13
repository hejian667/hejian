<script setup>
import { computed, onUnmounted, ref, shallowRef, watch } from 'vue'
import { Bell, RefreshCw } from '@lucide/vue'
import { api, dateLabel, metrics, sourceNames } from '../data'

const props = defineProps({
  plot: { type: Object, required: true },
  hours: { type: Number, required: true },
  simulating: Boolean,
})
const selection = ref('auto')
const source = computed(() => selection.value === 'auto' && props.simulating ? 'simulated' : selection.value)
const stats = shallowRef(null)
const history = shallowRef(null)
const loading = ref(false)
const error = ref('')
let pending

async function load() {
  pending?.abort()
  const request = new AbortController()
  pending = request
  loading.value = true
  error.value = ''
  stats.value = null
  history.value = null
  const now = Date.now()
  const query = new URLSearchParams({
    mode: source.value,
    start: new Date(now - props.hours * 3600000).toISOString(),
    end: new Date(now).toISOString(),
  })
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(10000)])
  try {
    const report = await api(`/plots/${props.plot.id}/stats?${query}`, { signal })
    // 本次告警列表沿用统计返回的来源。
    query.set('mode', report.source)
    query.set('plot_id', props.plot.id)
    query.set('limit', '6')
    const alarms = await api(`/alerts?${query}`, { signal })
    if (!request.signal.aborted) {
      stats.value = report
      history.value = alarms
    }
  } catch (failure) {
    if (!request.signal.aborted) error.value = failure.name === 'TimeoutError' ? '查询告警超时' : failure.message
  } finally {
    if (pending === request) loading.value = false
  }
}

function describe(alert) {
  const metric = metrics.find(({ key }) => key === alert.metric)
  return `${metric?.label ?? alert.metric}${alert.direction === 'high' ? '偏高' : '偏低'} ${alert.value} ${metric?.unit ?? ''}`.trim()
}

watch([source, () => props.hours, () => props.plot.device_id], load, { immediate: true })
onUnmounted(() => pending?.abort())
</script>

<template>
  <section class="panel plot-alerts" aria-labelledby="plot-alerts-title">
    <div class="panel-heading">
      <div class="section-title"><Bell :size="17" /><h2 id="plot-alerts-title">告警记录</h2></div>
      <div class="alert-history-actions">
        <span class="subtle">最近 {{ hours }} 小时</span>
        <select v-if="plot.has_hardware_history" v-model="selection" aria-label="告警数据来源">
          <option value="auto">跟随监测</option>
          <option value="hardware">硬件记录</option>
          <option value="simulated">模拟记录</option>
        </select>
        <button type="button" class="icon-button" :disabled="loading" title="刷新告警记录" aria-label="刷新告警记录"
          @click="load"><RefreshCw :size="15" /></button>
      </div>
    </div>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <p v-else-if="loading" class="subtle" role="status">正在查询告警记录…</p>
    <template v-else-if="stats && history">
      <dl class="history-totals">
        <div><dt>数据来源</dt><dd>{{ stats.fallback_reason ? '模拟兜底' : sourceNames[stats.source] }}</dd></div>
        <div><dt>采样数</dt><dd>{{ stats.sample_count }}</dd></div>
        <div><dt>触发告警的采样</dt><dd>{{ stats.alert_sample_count }}</dd></div>
        <div><dt>预测记录</dt><dd>{{ stats.prediction_count }}</dd></div>
      </dl>
      <ul v-if="history.items.length" class="history-alert-list">
        <li v-for="(item, index) in history.items" :key="`${item.sampled_at}:${index}`">
          <time :datetime="item.sampled_at">{{ dateLabel(item.sampled_at) }}</time>
          <span>{{ item.alerts.map(describe).join('、') }}</span>
        </li>
      </ul>
      <p v-else class="subtle">这个时段没有告警记录。</p>
    </template>
  </section>
</template>

<style scoped>
.plot-alerts { margin-top: var(--space-4); padding: var(--space-3) var(--space-5); }
.plot-alerts .panel-heading { flex-wrap: wrap; gap: var(--space-2); padding: 0; }
.alert-history-actions { display: flex; align-items: center; gap: var(--space-2); }
.alert-history-actions select {
  max-width: 130px;
  min-height: var(--control-h-sm);
  padding: 0 var(--space-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background-color: var(--surface);
  color: var(--ink);
  font-size: var(--text-xs);
}
.alert-history-actions .icon-button { width: var(--control-h-sm); height: var(--control-h-sm); }
.plot-alerts > .form-error { margin-top: var(--space-3); }
.plot-alerts > .subtle { display: block; margin-top: var(--space-2); }
.history-totals { margin: var(--space-3) 0; display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-5); }
.history-totals > div { display: flex; align-items: baseline; gap: 5px; }
.history-totals dt, .history-alert-list time { color: var(--ink-3); font-size: var(--text-2xs); }
.history-totals dd { margin: 0; color: var(--ink); font-size: var(--text-sm); font-weight: 700; }
.history-alert-list { list-style: none; margin: 0; padding: 0; }
.history-alert-list li { display: flex; flex-wrap: wrap; gap: 3px var(--space-3); padding: var(--space-2) 0; border-top: 1px solid var(--border); font-size: var(--text-xs); }
@media (max-width: 680px) {
  .plot-alerts { padding: var(--space-3); }
}
</style>
