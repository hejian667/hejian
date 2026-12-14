<script setup>
import { computed, nextTick, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { ArrowRight, ChevronLeft, ChevronRight, ClipboardList, Download, History, ListFilter, Trash2, X } from '@lucide/vue'
import {
  activePlot, api, canUseMonitoring, cropName, dateLabel, predictionKindNames, refreshProfile,
  sourceLabel, sourceNames, workspace, yieldPerMu,
} from '../data'
import PredictionRecordDetail from './PredictionRecordDetail.vue'

const props = defineProps({ followPlot: Boolean })
const emptyFilters = { start: '', end: '', kind: '', source: '', plotId: '' }
const filters = reactive({ ...emptyFilters })
const applied = shallowRef(emptyFilters)
const filterError = ref('')
const filtersChanged = computed(() => Object.keys(emptyFilters).some((key) => filters[key] !== applied.value[key]))
const appliedFilters = computed(() => Object.values(applied.value).some(Boolean))
const plotId = computed(() => props.followPlot ? activePlot.value?.id : applied.value.plotId)
const canQuery = computed(() => !props.followPlot || canUseMonitoring.value)
const query = computed(() => {
  const params = new URLSearchParams()
  const { start, end, kind, source } = applied.value
  // 原生日期输入按北京时间理解。截止日通过次日零点的排他上界包含全天。
  if (start) params.set('start', `${start}T00:00:00+08:00`)
  if (end) {
    const midnight = Date.parse(`${end}T00:00:00+08:00`)
    params.set('end', new Date(midnight + 86400000).toISOString())
  }
  if (kind) params.set('kind', kind)
  if (source) params.set('source', source)
  if (plotId.value) params.set('plot_id', plotId.value)
  return params.toString()
})

const limit = 8
const page = ref(1)
const items = shallowRef([])
const total = ref(0)
const pages = computed(() => Math.max(1, Math.ceil(total.value / limit)))
const loading = ref(true)
const listError = ref('')
const listNotice = ref('')
const filterButton = ref()
let listRequest

const dialog = ref()
const selectedId = ref('')
const detail = shallowRef(null)
const loadingDetail = ref(false)
const detailError = ref('')
const actionError = ref('')
const confirmDelete = ref(false)
const deleting = ref(false)
let detailRequest

const exporting = ref(false)
const exportError = ref('')
let exportRequest
const lifetime = new AbortController()

function useFilters() {
  const { start, end } = filters
  if (start && end && start > end) {
    filterError.value = '开始日期不能晚于结束日期。'
    return
  }
  filterError.value = ''
  exportError.value = ''
  listNotice.value = ''
  applied.value = { ...filters }
  page.value = 1
}

function resetFilters() {
  Object.assign(filters, emptyFilters)
  useFilters()
}

async function load() {
  listRequest?.abort()
  if (!canQuery.value) {
    items.value = []
    loading.value = true
    return
  }
  const request = new AbortController()
  listRequest = request
  loading.value = true
  listError.value = ''
  const params = new URLSearchParams(query.value)
  params.set('page', String(page.value))
  params.set('limit', String(limit))
  try {
    const data = await api(`/predictions?${params}`, {
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12000)]),
    })
    if (request.signal.aborted) return
    total.value = data.total
    if (page.value > pages.value) {
      page.value = pages.value
      return
    }
    items.value = data.items
  } catch (error) {
    if (!request.signal.aborted) listError.value = error.name === 'TimeoutError' ? '加载记录超时，请重试。' : error.message
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

async function loadDetail() {
  detailRequest?.abort()
  const request = new AbortController()
  detailRequest = request
  detailError.value = ''
  loadingDetail.value = true
  try {
    const record = await api(`/predictions/${selectedId.value}`, {
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12000)]),
    })
    if (!request.signal.aborted) detail.value = record
  } catch (error) {
    if (!request.signal.aborted) detailError.value = error.name === 'TimeoutError' ? '加载详情超时，请重试。' : error.message
  } finally {
    if (!request.signal.aborted) loadingDetail.value = false
  }
}

function show(id) {
  selectedId.value = id
  detail.value = null
  actionError.value = ''
  confirmDelete.value = false
  dialog.value.showModal()
  loadDetail()
}

function closeDetail() {
  if (!deleting.value) dialog.value?.close()
}

function clearDetail() {
  if (dialog.value.open) return
  detailRequest?.abort()
  detail.value = null
}

async function removePrediction() {
  if (!detail.value || deleting.value) return
  deleting.value = true
  actionError.value = ''
  try {
    await api(`/predictions/${detail.value.id}`, { method: 'DELETE' })
    if (lifetime.signal.aborted) return
    dialog.value.close()
    listNotice.value = '已删除这条预测记录。'
    await load()
    refreshProfile().catch(() => {})
    await nextTick()
    filterButton.value?.focus()
  } catch (error) {
    if (!lifetime.signal.aborted) actionError.value = error.message
  } finally {
    deleting.value = false
  }
}

async function exportCsv(id = '') {
  if (exporting.value) return
  const request = new AbortController()
  exportRequest = request
  const feedback = id ? actionError : exportError
  feedback.value = ''
  exporting.value = true
  const params = id ? new URLSearchParams({ prediction_id: id }) : new URLSearchParams(query.value)
  try {
    const reply = await fetch(`/api/predictions/export?${params}`, {
      cache: 'no-store', credentials: 'same-origin', signal: request.signal,
    })
    if (!reply.ok || !reply.headers.get('Content-Type')?.startsWith('text/csv')) {
      const error = await reply.json().catch(() => null)
      throw new Error(error?.message || '导出失败，请稍后重试。')
    }
    const csv = await reply.blob()
    if (request.signal.aborted) return
    const url = URL.createObjectURL(csv)
    const link = document.createElement('a')
    link.href = url
    link.download = id ? `hejian-prediction-${id}.csv` : 'hejian-predictions.csv'
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (error) {
    if (!request.signal.aborted) feedback.value = error.message
  } finally {
    exporting.value = false
  }
}

watch(plotId, () => {
  page.value = 1
  exportRequest?.abort()
  closeDetail()
})
watch([page, query, canQuery], load, { immediate: true })
onUnmounted(() => {
  lifetime.abort()
  listRequest?.abort()
  detailRequest?.abort()
  exportRequest?.abort()
})
</script>

<template>
  <section class="panel history-panel" aria-labelledby="history-title">
    <div class="panel-heading history-heading">
      <div class="heading-label">
        <span class="feature-icon"><History :size="20" /></span>
        <div>
          <h2 id="history-title">历史预测记录</h2>
          <p><template v-if="followPlot"> {{ activePlot?.name || '全部地块' }} · </template>按预测日期筛选 · 北京时间</p>
        </div>
      </div>
      <button type="button" class="secondary-button" :disabled="loading || !total || !!listError || exporting || filtersChanged"
        @click="exportCsv()">
        <Download :size="16" />{{ exporting ? '正在导出…' : query ? '导出筛选结果' : '导出全部记录' }}
      </button>
    </div>

    <form class="history-filters" :class="{ 'history-with-plot': !followPlot }" aria-label="历史记录筛选" @submit.prevent="useFilters">
      <label v-if="!followPlot" class="field"><span id="history-plot-label">所属地块</span>
        <select v-model="filters.plotId" aria-labelledby="history-plot-label">
          <option value="">全部地块</option>
          <option v-for="plot in workspace.plots" :key="plot.id" :value="plot.id">{{ plot.name }}{{ plot.archived_at ? '（已删除）' : '' }}</option>
        </select>
      </label>
      <label class="field"><span>开始日期</span><input v-model="filters.start" type="date"></label>
      <label class="field"><span>结束日期</span><input v-model="filters.end" type="date"></label>
      <label class="field"><span>预测类型</span>
        <select v-model="filters.kind">
          <option value="">全部类型</option>
          <option v-for="(label, key) in predictionKindNames" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <label class="field"><span>数据来源</span>
        <select v-model="filters.source">
          <option value="">全部来源</option>
          <option v-for="(label, key) in sourceNames" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <div class="filter-actions">
        <button ref="filterButton" type="submit" class="primary-button"><ListFilter :size="16" />筛选</button>
        <button type="button" class="secondary-button" :disabled="!appliedFilters && !filtersChanged" @click="resetFilters">重置</button>
      </div>
    </form>

    <p v-if="filterError" class="form-error history-feedback" role="alert">{{ filterError }}</p>
    <p v-if="exportError" class="form-error history-feedback" role="alert">{{ exportError }}</p>
    <p v-if="listNotice" class="form-success history-feedback" role="status">{{ listNotice }}</p>
    <p v-if="listError" class="form-error history-feedback" role="alert">
      {{ listError }} <button class="text-button" type="button" @click="load">重试</button>
    </p>
    <div v-else-if="loading" class="small-empty is-loading" role="status">正在加载记录…</div>
    <div v-else-if="items.length" class="table-scroll">
      <table class="history-table" aria-label="历史预测记录" role="table">
        <thead role="rowgroup">
          <tr role="row">
            <th scope="col" role="columnheader">预测时间</th>
            <th scope="col" role="columnheader">预测类型</th>
            <th scope="col" role="columnheader">数据来源</th>
            <th scope="col" role="columnheader">预测摘要</th>
            <th scope="col" role="columnheader">操作</th>
          </tr>
        </thead>
        <tbody role="rowgroup">
          <tr v-for="record in items" :key="record.id" role="row">
            <td class="record-time" role="cell"><time :datetime="record.created_at">{{ dateLabel(record.created_at) }}</time></td>
            <td class="record-kind" role="cell">
              {{ predictionKindNames[record.kind] }}<small v-if="record.plot_name" class="record-plot">{{ record.plot_name }}</small>
            </td>
            <td class="record-source" role="cell"><span class="pill source-pill" :data-source="record.source">{{ sourceLabel(record.source, record.device_id) }}</span></td>
            <td class="record-outcome" role="cell">
              <div v-if="record.recommendations.length"><small>首选</small> <strong>{{ cropName(record.recommendations[0].crop) }}</strong></div>
              <div v-if="record.yield_kg_ha != null"><strong>{{ cropName(record.yield_crop) }}</strong> · {{ yieldPerMu(record.yield_kg_ha) }} kg/亩</div>
              <span v-if="!record.recommendations.length && record.yield_kg_ha == null">—</span>
            </td>
            <td class="record-action" role="cell"><button class="text-button" type="button" @click="show(record.id)">查看详情<ChevronRight :size="15" /></button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="result-empty history-empty">
      <span><ClipboardList :size="27" :stroke-width="1.55" /></span>
      <h3>{{ query ? '没有符合条件的预测记录' : '暂无预测记录' }}</h3>
      <button v-if="query" type="button" class="text-button" @click="resetFilters">清除筛选<ArrowRight :size="15" /></button>
      <RouterLink v-else to="/predict" class="text-button">开始预测<ArrowRight :size="15" /></RouterLink>
    </div>
    <div v-if="total > 0 && !loading && !listError" class="pagination">
      <span>共 {{ total }} 条记录</span>
      <div>
        <button type="button" class="icon-button" :disabled="page === 1" aria-label="上一页" @click="page--"><ChevronLeft :size="17" /></button>
        <span>{{ page }} / {{ pages }}</span>
        <button type="button" class="icon-button" :disabled="page >= pages" aria-label="下一页" @click="page++"><ChevronRight :size="17" /></button>
      </div>
    </div>
  </section>

  <dialog ref="dialog" class="detail-dialog" aria-labelledby="detail-title" @close="clearDetail" @cancel.prevent="closeDetail">
    <header class="dialog-header">
      <div>
        <h2 id="detail-title">{{ detail ? `${predictionKindNames[detail.kind]}详情` : '预测详情' }}</h2>
        <p v-if="detail"><time :datetime="detail.created_at">{{ dateLabel(detail.created_at) }}</time> · {{ sourceLabel(detail.source, detail.device_id) }}<template v-if="detail.device_id"> · {{ detail.device_id }}</template></p>
      </div>
      <button type="button" class="icon-button" aria-label="关闭详情" :disabled="deleting" autofocus @click="closeDetail"><X :size="18" /></button>
    </header>
    <div class="detail-content">
      <div v-if="loadingDetail" class="small-empty" role="status">正在读取预测快照…</div>
      <p v-else-if="detailError" class="form-error" role="alert">{{ detailError }} <button class="text-button" type="button" @click="loadDetail">重试</button></p>
      <PredictionRecordDetail v-else-if="detail" :record="detail" />
    </div>
    <footer v-if="detail" class="detail-actions">
      <p v-if="actionError" class="form-error" role="alert">{{ actionError }}</p>
      <div v-if="confirmDelete" class="delete-confirm">
        <p>删除这条预测记录后无法恢复。</p>
        <button type="button" class="secondary-button" :disabled="deleting" @click="confirmDelete = false">取消</button>
        <button type="button" class="secondary-button danger-button" :disabled="deleting" @click="removePrediction">
          {{ deleting ? '正在删除…' : '确认删除' }}
        </button>
      </div>
      <div v-else class="detail-buttons">
        <button type="button" class="secondary-button danger-button" @click="confirmDelete = true"><Trash2 :size="16" />删除记录</button>
        <button type="button" class="secondary-button" :disabled="exporting" @click="exportCsv(detail.id)"><Download :size="16" />导出此记录</button>
      </div>
    </footer>
  </dialog>
</template>

<style scoped>
.history-heading { flex-wrap: wrap; gap: var(--space-3); padding: var(--space-4) var(--space-5); }
.heading-label { display: flex; align-items: center; gap: var(--space-3); }
.heading-label h2 { color: var(--ink); font-size: var(--text-lg); }
.heading-label p { margin-top: 3px; color: var(--ink-3); font-size: var(--text-xs); }
.history-filters {
  display: grid;
  grid-template-columns: repeat(2, minmax(112px, 1fr)) repeat(2, minmax(104px, .9fr)) auto;
  align-items: end;
  gap: var(--space-3);
  padding: 0 var(--space-5) var(--space-4);
}
.history-with-plot { grid-template-columns: minmax(120px, 1fr) repeat(2, minmax(112px, 1fr)) repeat(2, minmax(104px, .9fr)) auto; }
.history-filters .field { min-width: 0; }
.filter-actions { display: flex; align-items: center; gap: var(--space-2); }
.history-feedback { margin: 0 var(--space-5) var(--space-3); }
.history-table th, .history-table td { padding: 11px var(--space-5); }
.history-table th:last-child, .record-action { text-align: right; }
.record-time { color: var(--ink); }
.record-kind { font-weight: 700; }
.record-plot { display: block; margin-top: 3px; color: var(--ink-3); font-weight: 500; overflow-wrap: anywhere; }
.record-outcome { line-height: var(--leading-normal); }
.record-outcome small { margin-right: 4px; color: var(--ink-3); font-size: var(--text-2xs); }
.detail-dialog { width: min(905px, calc(100vw - 24px)); padding: 0; }
.detail-dialog[open] { display: flex; flex-direction: column; }
.dialog-header { align-items: center; margin: 0; padding: var(--space-4) var(--space-5); border-bottom: 1px solid var(--border); }
.dialog-header h2 { font-size: var(--text-xl); }
.detail-content { min-height: 0; padding: var(--space-4) var(--space-5) var(--space-5); overflow: auto; overscroll-behavior: contain; }
.detail-actions { display: grid; gap: var(--space-2); padding: var(--space-3) var(--space-5); border-top: 1px solid var(--border); }
.detail-buttons, .delete-confirm { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: var(--space-2); }
.delete-confirm p { flex: 1 1 180px; color: var(--danger); font-size: var(--text-xs); }
@media (max-width: 980px) {
  .history-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filter-actions { grid-column: 1 / -1; justify-content: end; }
}
@media (max-width: 620px) {
  .history-heading, .history-filters { padding-inline: var(--space-3); }
  .history-feedback { margin-inline: var(--space-3); }
  .history-table, .history-table tbody { display: block; }
  .history-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .history-table tbody tr {
    display: grid;
    grid-template-areas: 'time action' 'kind source' 'outcome outcome';
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: 5px var(--space-2);
    padding: var(--space-3);
    border-block-start: 1px solid var(--border);
  }
  .history-table td { padding: 0; border: 0; }
  .record-time { grid-area: time; font-weight: 700; }
  .record-kind { grid-area: kind; }
  .record-source { grid-area: source; justify-self: end; }
  .record-outcome { grid-area: outcome; }
  .record-action { grid-area: action; }
  .dialog-header, .detail-content, .detail-actions { padding-inline: var(--space-3); }
}
</style>
