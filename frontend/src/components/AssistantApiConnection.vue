<script setup>
import { computed, nextTick, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { ChevronDown, Plug } from '@lucide/vue'
import { api } from '../data'

const props = defineProps({ account: String, sending: Boolean })
const emit = defineEmits(['toggle', 'status', 'updating'])
const protocols = {
  openai_chat: 'OpenAI Chat Completions',
  openai_responses: 'OpenAI Responses',
  anthropic: 'Anthropic Messages',
  gemini: 'Gemini generateContent',
  gemini_interactions: 'Gemini Interactions',
  ollama: 'Ollama Chat',
}
const defaults = {
  protocol: 'openai_chat', address_kind: 'base', address: '', model: '', auth: 'auto',
  key_header: '', system_role: 'system', max_tokens: 1600,
}
const draft = reactive({ ...defaults })
const secret = reactive({ apiKey: '', headers: '', body: '' })
const saved = shallowRef(null)
const status = shallowRef(null)
const open = ref(false)
const drawer = ref()
const form = ref()
const pending = ref('')
const error = ref('')
const feedback = ref('')
let requests

const disabled = computed(() => Boolean(pending.value) || props.sending)
const reusesSettings = computed(() => {
  const current = saved.value?.connection
  return current && ['protocol', 'address_kind', 'address', 'auth', 'key_header'].every((field) => draft[field] === current[field])
})
const statusLabel = computed(() => {
  if (pending.value === 'load') return '正在读取'
  if (!status.value) return '状态待确认'
  if (status.value?.mode === 'unavailable') return '配置待检查'
  if (status.value?.mode === 'cloud') return status.value.model || '云端模型'
  return '离线演示'
})

function updateStatus(value) {
  status.value = value
  emit('status', value)
}

function clearSecrets() {
  Object.assign(secret, { apiKey: '', headers: '', body: '' })
}

function apply(value) {
  saved.value = value
  for (const field of Object.keys(defaults)) draft[field] = value.connection?.[field] ?? defaults[field]
  clearSecrets()
  updateStatus(value.status)
}

async function loadConnection() {
  const { signal } = requests
  pending.value = 'load'
  error.value = ''
  try {
    const result = await api(props.account ? '/assistant/connection' : '/assistant/status', { signal })
    if (signal.aborted) return
    if (props.account) apply(result)
    else updateStatus(result)
  } catch (failure) {
    if (!signal.aborted) error.value = failure.message
  } finally {
    if (!signal.aborted) pending.value = ''
  }
}

watch(() => props.account, () => {
  requests?.abort()
  requests = new AbortController()
  saved.value = null
  updateStatus(null)
  Object.assign(draft, defaults)
  clearSecrets()
  feedback.value = ''
  emit('updating', false)
  loadConnection()
}, { immediate: true })

async function toggle() {
  open.value = !open.value
  emit('toggle', open.value)
  if (open.value) {
    await nextTick()
    drawer.value?.scrollIntoView({ block: 'nearest' })
  }
}

function readObject(value, label) {
  try {
    const result = JSON.parse(value)
    if (result && typeof result === 'object' && !Array.isArray(result)) return result
  } catch {
    // 与非对象值共用一条字段提示。
  }
  throw new Error(`${label}须填写 JSON 对象。`)
}

function payload() {
  const body = {}
  for (const field of Object.keys(defaults)) body[field] = draft[field]
  if (draft.auth !== 'header') body.key_header = ''
  if (draft.auth !== 'none' && secret.apiKey) body.api_key = secret.apiKey
  if (secret.headers.trim()) body.extra_headers = readObject(secret.headers, '附加请求头')
  if (secret.body.trim()) body.extra_body = readObject(secret.body, '附加请求参数')
  return body
}

async function change(action) {
  if (disabled.value || !props.account || (action !== 'reset' && !form.value?.reportValidity())) return
  const { signal } = requests
  error.value = ''
  feedback.value = ''
  pending.value = action
  emit('updating', action !== 'test')
  try {
    if (action === 'test') {
      await api('/assistant/connection/test', { method: 'POST', body: payload(), signal })
      if (!signal.aborted) feedback.value = '连接成功，模型已返回文字回复。'
      return
    }
    const result = action === 'save'
      ? await api('/assistant/connection', { method: 'PUT', body: payload(), signal })
      : await api('/assistant/connection', { method: 'DELETE', signal })
    if (signal.aborted) return
    apply(result)
    feedback.value = action === 'save' ? '个人 API 已启用。' : '已恢复平台默认。'
  } catch (failure) {
    if (!signal.aborted) error.value = failure.message
  } finally {
    if (!signal.aborted) {
      pending.value = ''
      emit('updating', false)
    }
  }
}

onUnmounted(() => requests?.abort())
</script>

<template>
  <section class="api-connection" aria-labelledby="assistant-api-toggle">
    <button id="assistant-api-toggle" class="connection-toggle" type="button"
      :aria-expanded="open" aria-controls="assistant-api-settings" @click="toggle">
      <span class="connection-icon"><Plug :size="16" /></span>
      <span class="connection-title">API 接入</span>
      <span class="connection-status" :data-mode="status?.mode" :title="statusLabel">{{ statusLabel }}</span>
      <ChevronDown class="connection-chevron" :size="17" />
    </button>
    <div v-show="open" id="assistant-api-settings" ref="drawer" class="connection-content">
      <p v-if="!account" class="connection-note">登录后可配置个人多模态 API。</p>
      <p v-else-if="pending === 'load'" class="connection-note" role="status">正在读取 API 配置…</p>
      <div v-else-if="!saved" class="connection-actions">
        <p class="connection-error" role="alert">{{ error }}</p>
        <button type="button" class="secondary-button" @click="loadConnection">重新读取</button>
      </div>
      <form v-else ref="form" class="connection-form" @submit.prevent="change('save')" autocomplete="off">
        <p v-if="saved.saved && !saved.connection" class="connection-note">已保存的配置无法读取。可填写新配置或恢复平台默认。</p>
        <div class="connection-fields">
          <label class="field">
            <span>接口协议</span>
            <select v-model="draft.protocol" :disabled="disabled">
              <option v-for="(label, value) in protocols" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <label class="field">
            <span>模型 ID</span>
            <input v-model.trim="draft.model" placeholder="填入支持图片的模型 ID" :disabled="disabled" maxlength="240" required>
          </label>
          <div class="connection-address">
            <label class="field">
              <span>地址类型</span>
              <select v-model="draft.address_kind" :disabled="disabled">
                <option value="base">API 根地址</option>
                <option value="endpoint">完整端点</option>
              </select>
            </label>
            <label class="field">
              <span>API 地址</span>
              <input v-model.trim="draft.address" type="url" placeholder="https://api.example.com/v1"
                :disabled="disabled" maxlength="2048" required>
            </label>
          </div>
          <label class="field">
            <span>认证方式</span>
            <select v-model="draft.auth" :disabled="disabled">
              <option value="auto">按协议自动选择</option>
              <option value="bearer">Bearer Token</option>
              <option value="header">自定义请求头</option>
              <option value="none">无需密钥</option>
            </select>
          </label>
          <label v-if="draft.auth !== 'none'" class="field">
            <span>API 密钥</span>
            <input v-model.trim="secret.apiKey" type="password" :disabled="disabled" maxlength="4096"
              :placeholder="reusesSettings && saved.connection?.has_api_key ? '已保存，留空可沿用' : '输入服务商发放的 API 密钥'"
              :required="!(reusesSettings && saved.connection?.has_api_key)">
          </label>
          <label v-if="draft.auth === 'header'" class="field">
            <span>密钥请求头名称</span>
            <input v-model.trim="draft.key_header" placeholder="例如 api-key" :disabled="disabled" maxlength="80" required>
          </label>
        </div>
        <details class="connection-advanced">
          <summary>高级参数</summary>
          <div class="connection-fields">
            <label class="field">
              <span>输出 Token 上限</span>
              <input v-model.number="draft.max_tokens" type="number" min="1" max="65536" :disabled="disabled" required>
            </label>
            <label v-if="draft.protocol === 'openai_chat'" class="field">
              <span>系统指令角色</span>
              <select v-model="draft.system_role" :disabled="disabled">
                <option value="system">system</option>
                <option value="developer">developer</option>
              </select>
            </label>
            <label class="field">
              <span>附加请求头（JSON）</span>
              <textarea v-model="secret.headers" rows="2" :disabled="disabled" maxlength="8192"
                :placeholder="reusesSettings && saved.connection?.has_extra_headers ? '已保存，留空沿用，填 {} 清除' : '{&quot;X-Project-ID&quot;:&quot;my-project&quot;}'"></textarea>
            </label>
            <label class="field">
              <span>附加请求参数（JSON）</span>
              <textarea v-model="secret.body" rows="2" :disabled="disabled" maxlength="8192"
                :placeholder="reusesSettings && saved.connection?.has_extra_body ? '已保存，留空沿用，填 {} 清除' : '{&quot;temperature&quot;:0.2}'"></textarea>
            </label>
          </div>
        </details>
        <p v-if="error" class="connection-error" role="alert">{{ error }}</p>
        <p v-else-if="feedback" class="connection-success" role="status">{{ feedback }}</p>
        <div class="connection-actions">
          <button v-if="saved.saved" type="button" class="connection-reset" :disabled="disabled" @click="change('reset')">
            {{ pending === 'reset' ? '正在恢复…' : '恢复平台默认' }}
          </button>
          <div class="connection-submit">
            <button type="button" class="secondary-button" :disabled="disabled" @click="change('test')">
              {{ pending === 'test' ? '正在测试…' : '测试连接' }}
            </button>
            <button type="submit" class="primary-button" :disabled="disabled">
              {{ pending === 'save' ? '正在保存…' : '保存并启用' }}
            </button>
          </div>
        </div>
      </form>
    </div>
  </section>
</template>

<style scoped>
.api-connection { flex-shrink: 0; border-top: 1px solid var(--line); }
.connection-toggle {
  display: flex; width: 100%; min-height: 46px; align-items: center; gap: 9px;
  padding: 7px 14px; border: 0; border-radius: 0 0 12px 12px; text-align: left; background: #f2f7ef; color: #365840;
}
.connection-toggle:hover { background: #eaf3e7; }
.connection-toggle[aria-expanded="true"] { border-radius: 0; }
.connection-icon { display: grid; flex: 0 0 27px; height: 27px; place-items: center; border-radius: 7px; background: #e0eddf; }
.connection-title { flex-shrink: 0; margin-right: auto; font-size: 13px; font-weight: 750; }
.connection-status { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #54665a; font-size: 11px; }
.connection-status[data-mode="cloud"] { color: #2b693c; }
.connection-status[data-mode="unavailable"] { color: #88551f; }
.connection-chevron { flex-shrink: 0; color: #5e7866; }
.connection-toggle[aria-expanded="true"] .connection-chevron { transform: rotate(180deg); }
.connection-content { padding: 14px; }
.connection-form { display: grid; gap: 11px; }
.connection-fields { display: grid; gap: 9px 12px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.connection-fields .field input, .connection-fields .field select { min-height: 35px; }
.connection-address { display: grid; grid-column: 1 / -1; grid-template-columns: minmax(105px, 1fr) minmax(0, 3fr); gap: 9px 12px; }
.connection-note { color: var(--muted); font-size: 12px; }
.connection-advanced { border-top: 1px solid var(--line); padding-top: 8px; }
.connection-advanced summary { width: fit-content; cursor: pointer; color: #476954; font-size: 12px; font-weight: 700; }
.connection-advanced .connection-fields { margin-top: 8px; }
.connection-fields textarea {
  min-width: 0; width: 100%; resize: vertical; padding: 8px 9px; border: 1px solid #dbe5db;
  border-radius: 7px; background: #fbfcfa; color: var(--heading); font: inherit; font-weight: 400;
}
.connection-fields textarea:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
.connection-actions, .connection-submit { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.connection-submit { margin-left: auto; justify-content: flex-end; }
.connection-actions .primary-button, .connection-actions .secondary-button { min-height: 34px; padding: 5px 10px; }
.connection-reset { padding: 5px 0; border: 0; background: none; color: #456653; font-size: 12px; }
.connection-reset:hover:not(:disabled) { text-decoration: underline; }
.connection-error, .connection-success { font-size: 12px; line-height: 1.45; overflow-wrap: anywhere; }
.connection-error { color: #8a3c2e; }
.connection-success { color: #28633a; }
@media (max-width: 550px) {
  .connection-fields, .connection-address { grid-template-columns: minmax(0, 1fr); }
  .connection-content { padding: 11px; }
}
</style>
