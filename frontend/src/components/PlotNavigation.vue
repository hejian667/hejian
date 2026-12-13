<script setup>
import { computed, nextTick, reactive, ref } from 'vue'
import { MapPin, Pencil, Plus, Settings2, Trash2, X } from '@lucide/vue'
import {
  activePlot, activePlots, api, plotKinds, refreshPlots, selectPlot, ungroupedPlot, workspace,
} from '../data'

const dialog = ref()
const nameInput = ref()
const editing = ref(null)
const confirmDelete = ref(null)
const busy = ref(false)
const error = ref('')
const form = reactive({ name: '', kind: 'field', mode: 'simulated', device_id: '' })
const user = computed(() => workspace.profile?.user)
const deviceOptions = computed(() => {
  const bound = activePlots.value.find((plot) => plot.id === editing.value)?.device_id
  return [...new Set([...(bound ? [bound] : []), ...workspace.availableDevices])]
})

function open() {
  editing.value = null
  confirmDelete.value = null
  error.value = ''
  dialog.value.showModal()
}

async function edit(plot = null) {
  confirmDelete.value = null
  error.value = ''
  editing.value = plot?.id ?? ''
  Object.assign(form, {
    name: plot?.name ?? '', kind: plot?.kind ?? 'field', mode: plot?.mode ?? 'simulated',
    device_id: plot?.device_id ?? '',
  })
  await nextTick()
  nameInput.value?.focus()
}

async function save() {
  if (busy.value || !form.name.trim()) return
  busy.value = true
  error.value = ''
  try {
    const saved = await api(editing.value ? `/plots/${editing.value}` : '/plots', {
      method: editing.value ? 'PUT' : 'POST',
      body: { ...form, device_id: form.mode === 'hardware' ? form.device_id : null },
    })
    const preferred = editing.value ? undefined : saved.id
    editing.value = null
    await refreshPlots(preferred)
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}

async function remove(plot) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api(`/plots/${plot.id}`, { method: 'DELETE' })
    confirmDelete.value = null
    await refreshPlots()
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}

function close() {
  if (!busy.value) dialog.value.close()
}
</script>

<template>
  <nav class="plot-navigation" aria-label="地块导航">
    <div class="plot-picker">
      <MapPin :size="17" />
      <label for="active-plot">当前地块</label>
      <select id="active-plot" :value="workspace.plotSelection" :disabled="workspace.plotStatus !== 'ready'"
        @change="selectPlot($event.target.value)">
        <option v-if="workspace.plotStatus !== 'ready'" :value="workspace.plotSelection">
          {{ workspace.plotStatus === 'loading' ? '正在加载…' : '加载失败' }}
        </option>
        <template v-else>
          <option v-for="plot in activePlots" :key="plot.id" :value="plot.id">{{ plot.name }}</option>
          <option :value="ungroupedPlot">未分组设备</option>
        </template>
      </select>
      <span v-if="activePlot" class="subtle plot-type">{{ plotKinds[activePlot.kind] }}</span>
    </div>
    <button v-if="workspace.plotStatus === 'error'" class="secondary-button button-sm" type="button"
      :disabled="workspace.plotLoading" @click="refreshPlots()">
      {{ workspace.plotLoading ? '正在重试…' : '重试加载地块' }}
    </button>
    <button v-else type="button" class="secondary-button button-sm manage-plots" :disabled="workspace.plotStatus !== 'ready'" @click="open">
      <Settings2 :size="16" />地块管理
    </button>
    <p v-if="workspace.plotError" class="form-error plot-load-error" role="status">{{ workspace.plotError }}</p>
  </nav>

  <Teleport to="body">
    <dialog ref="dialog" class="plot-dialog" aria-labelledby="plot-dialog-title" @cancel.prevent="close">
      <header class="panel-heading plot-dialog-header">
        <h2 id="plot-dialog-title">地块与温室管理</h2>
        <button type="button" class="icon-button" aria-label="关闭地块管理" :disabled="busy" @click="close"><X :size="18" /></button>
      </header>
      <div class="plot-dialog-content">
        <template v-if="editing === null">
          <div class="plot-list-heading">
            <h3>在用地块</h3>
            <button class="primary-button" type="button" :disabled="busy" @click="edit()"><Plus :size="16" />新建地块</button>
          </div>
          <ul v-if="activePlots.length" class="plot-list">
            <li v-for="plot in activePlots" :key="plot.id">
              <div class="plot-row">
                <div class="plot-label">
                  <strong>{{ plot.name }}</strong>
                  <span>{{ plotKinds[plot.kind] }} · {{ plot.device_id || '纯软件模拟' }}</span>
                </div>
                <div class="plot-row-actions">
                  <button type="button" class="icon-button" :title="`编辑 ${plot.name}`" :aria-label="`编辑 ${plot.name}`"
                    :disabled="busy" @click="edit(plot)"><Pencil :size="16" /></button>
                  <button type="button" class="icon-button delete-button" :title="`删除 ${plot.name}`" :aria-label="`删除 ${plot.name}`"
                    :disabled="busy" @click="confirmDelete = plot.id; error = ''"><Trash2 :size="16" /></button>
                </div>
              </div>
              <div v-if="confirmDelete === plot.id" class="plot-confirm">
                <p>删除后释放绑定设备，历史记录仍可按地块筛选。</p>
                <button type="button" class="secondary-button" :disabled="busy" @click="confirmDelete = null">取消</button>
                <button type="button" class="secondary-button delete-button" :disabled="busy" @click="remove(plot)">确认删除</button>
              </div>
            </li>
          </ul>
          <p v-else class="small-empty">暂无在用地块</p>
        </template>

        <form v-else class="plot-editor" @submit.prevent="save">
          <h3>{{ editing ? '编辑地块' : '新建地块' }}</h3>
          <fieldset :disabled="busy">
            <label class="field plot-name">
              <span>名称</span>
              <input ref="nameInput" v-model.trim="form.name" required maxlength="60" placeholder="例如 东区 1 号温室">
            </label>
            <label class="field">
              <span id="plot-kind-label">类型</span>
              <select v-model="form.kind" aria-labelledby="plot-kind-label">
                <option v-for="(label, value) in plotKinds" :key="value" :value="value">{{ label }}</option>
              </select>
            </label>
            <label class="field">
              <span id="plot-mode-label">采集模式</span>
              <select v-model="form.mode" aria-labelledby="plot-mode-label">
                <option value="simulated">纯软件模拟</option>
                <option value="hardware" :disabled="!user">硬件实时</option>
              </select>
            </label>
            <label v-if="form.mode === 'hardware'" class="field plot-name">
              <span id="plot-device-label">绑定设备</span>
              <select v-model="form.device_id" aria-labelledby="plot-device-label" required>
                <option value="" disabled>{{ deviceOptions.length ? '请选择设备' : '暂无可用设备' }}</option>
                <option v-for="device in deviceOptions" :key="device" :value="device">{{ device }}</option>
              </select>
            </label>
          </fieldset>
          <p v-if="!user" class="subtle">登录后可绑定硬件设备。</p>
          <p v-else-if="form.mode === 'hardware' && !deviceOptions.length" class="subtle">可从其他地块解绑设备，或在平台配置中登记设备。</p>
          <div class="plot-editor-actions">
            <button type="button" class="secondary-button" :disabled="busy" @click="editing = null; error = ''">取消</button>
            <button type="submit" class="primary-button" :disabled="busy || !form.name || (form.mode === 'hardware' && !form.device_id)">
              {{ busy ? '保存中…' : '保存地块' }}
            </button>
          </div>
        </form>
        <p v-if="error || workspace.plotError" class="form-error plot-error" role="alert">{{ error || workspace.plotError }}</p>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.plot-navigation {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
  padding: var(--space-2) clamp(16px, 2.25vw, 36px);
  background: var(--surface-muted);
  border-bottom: 1px solid var(--border);
}
.plot-picker { min-width: 0; display: flex; align-items: center; gap: var(--space-2); color: var(--brand); }
.plot-picker label { color: var(--ink); font-size: var(--text-xs); font-weight: 700; white-space: nowrap; }
.plot-picker select {
  min-width: 0;
  width: clamp(112px, 18vw, 240px);
  min-height: var(--control-h-sm);
  padding: 0 var(--space-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background-color: var(--surface);
  color: var(--ink);
  font-size: var(--text-xs);
}
.plot-load-error { flex-basis: 100%; }
.plot-type { white-space: nowrap; }
.plot-dialog { width: min(590px, calc(100vw - 24px)); max-height: calc(100dvh - 30px); padding: 0; border: 1px solid var(--border); border-radius: var(--r-lg); color: var(--ink-2); box-shadow: var(--shadow-lg); }
.plot-dialog[open] { display: flex; flex-direction: column; }
.plot-dialog-header { margin: 0; padding: var(--space-3) var(--space-5); border-bottom: 1px solid var(--border); }
.plot-dialog-header h2 { font-size: var(--text-xl); }
.plot-dialog-content { min-height: 0; overflow: auto; padding: var(--space-4) var(--space-5); }
.plot-list-heading, .plot-row, .plot-row-actions, .plot-editor-actions, .plot-confirm { display: flex; align-items: center; gap: var(--space-2); }
.plot-list-heading, .plot-row { justify-content: space-between; }
.plot-list-heading h3, .plot-editor h3 { color: var(--ink); font-size: var(--text-md); }
.plot-list { display: grid; gap: var(--space-2); padding: 0; margin: var(--space-3) 0 0; list-style: none; }
.plot-list li { border: 1px solid var(--border); border-radius: var(--r-md); padding: var(--space-3); }
.plot-label { min-width: 0; display: grid; gap: 3px; overflow-wrap: anywhere; }
.plot-label strong { color: var(--ink); font-size: var(--text-md); }
.plot-label span { color: var(--ink-3); font-size: var(--text-xs); }
.delete-button { color: var(--danger); }
.plot-confirm { margin-top: var(--space-3); border-top: 1px solid var(--border); padding-top: var(--space-3); flex-wrap: wrap; }
.plot-confirm p { flex: 1 1 160px; color: var(--danger); font-size: var(--text-xs); }
.plot-editor { display: grid; gap: var(--space-3); }
.plot-editor fieldset { border: 0; padding: 0; margin: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
.plot-name { grid-column: 1 / -1; }
.plot-editor-actions { justify-content: end; }
.plot-error { margin-top: var(--space-3); }
@media (max-width: 680px) {
  .plot-navigation { padding: var(--space-2) var(--space-3); }
  .plot-type { display: none; }
  .plot-picker { gap: 6px; }
  .plot-picker select { flex: 1; width: auto; }
  .plot-dialog-header, .plot-dialog-content { padding-inline: var(--space-3); }
}
</style>
