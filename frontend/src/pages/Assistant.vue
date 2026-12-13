<script setup>
import { computed, nextTick, onActivated, onDeactivated, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import {
  ChevronLeft, ChevronRight, CloudSun, Droplets, History, ImagePlus, MapPin, Plus, Send, Sprout, X,
} from '@lucide/vue'
import sampleUrl from '../assets/assistant-tomato-early-blight-preview.jpg'
import AssistantFieldEditor from '../components/AssistantFieldEditor.vue'
import DiagnosisCard from '../components/DiagnosisCard.vue'
import KnowledgeSources from '../components/KnowledgeSources.vue'
import { api, cropName, dateLabel, predictionMetrics, sourceNames, workspace } from '../data'

const route = useRoute()
const router = useRouter()
const user = computed(() => workspace.profile?.user)
const predictionId = computed(() => route.path === '/assistant' && typeof route.query.prediction === 'string'
  ? route.query.prediction : '')
const status = shallowRef(null)
const answerMode = ref(localStorage.getItem('hejian-assistant-answer-mode') === 'offline' ? 'offline' : 'auto')
const assistantStatusLabel = computed(() => {
  if (answerMode.value === 'offline') return '本地知识检索 · 向量 + BM25'
  if (!status.value?.model_ready) return 'Qwen 本地模型未就绪'
  if (status.value.active_device) {
    return `Qwen 本地模型 · ${status.value.active_device}${status.value.fallback_reason ? '（设备回退）' : ''}`
  }
  if (status.value.fallback_reason && !status.value.loaded) return 'Qwen 本地模型加载失败'
  return `Qwen 本地模型待首次推理 · ${status.value.requested_device || 'CPU'}`
})
const assistantStatusTitle = computed(() => status.value?.fallback_reason || status.value?.model || '')
const replyLabels = { local: 'Qwen 本地回答', demo: '历史演示回复', cloud: '历史云端回复', knowledge: '本地知识检索', unavailable: '服务提示' }
const starters = [
  { icon: Droplets, label: '水肥管理', question: '结合当前地块资料，怎么安排灌溉和追肥？' },
  { icon: CloudSun, label: '高温应对', question: '未来几天持续高温，田间应该怎么管理？' },
]
const photoTypes = ['image/jpeg', 'image/png', 'image/webp']
const maxPhotoBytes = 5 * 1024 * 1024
const life = new AbortController()
const items = shallowRef([])
const total = ref(0)
const page = ref(1)
const pageSize = 12
const dates = reactive({ start: '', end: '' })
const historyBusy = ref(false)
const historyError = ref('')
let historyRequest = 0
const conversation = shallowRef(null)
const turns = shallowRef([])
const opening = ref(false)
const text = ref('')
const field = shallowRef(null)
const fieldEditor = ref()
const photo = shallowRef(null)
const photoDialog = ref()
const fullPhoto = ref('')
const fileInput = ref()
const composer = ref()
const log = ref()
let chatScrollTop = 0
let scrollToReplyOnReturn = false
const sending = ref(false)
const chatError = ref('')
const lastField = computed(() => turns.value.findLast((turn) => turn.field_context)?.field_context)
const canSend = computed(() => user.value && !sending.value && !opening.value && !fieldEditor.value?.loading &&
  (text.value.trim() || photo.value) && turns.value.length < 100)

async function readAssistantStatus() {
  try {
    const result = await api('/assistant/status', { signal: life.signal })
    if (!life.signal.aborted) status.value = result.data
  } catch {
    // Keep the current chat usable when status refresh is briefly unavailable.
  }
}

async function readHistory(targetPage = 1) {
  if (!user.value) return
  if (dates.start && dates.end && dates.start > dates.end) {
    historyError.value = '结束日期须等于或晚于开始日期。'
    return
  }
  const request = ++historyRequest
  historyBusy.value = true
  historyError.value = ''
  try {
    const query = new URLSearchParams({ page: `${targetPage}`, limit: `${pageSize}` })
    if (dates.start) query.set('start', `${dates.start}T00:00:00+08:00`)
    // 结束日期当天的所有记录均纳入，使用北京时间的下一天零点作排他边界。
    if (dates.end) {
      const nextDay = new Date(dates.end + 'T00:00:00+08:00')
      nextDay.setUTCDate(nextDay.getUTCDate() + 1)
      query.set('end', nextDay.toISOString())
    }
    const result = await api(`/assistant/conversations?${query}`, { signal: life.signal })
    if (request !== historyRequest) return
    items.value = result.items
    total.value = result.total
    page.value = targetPage
  } catch (error) {
    if (request === historyRequest && !life.signal.aborted) historyError.value = error.message
  } finally {
    if (request === historyRequest) historyBusy.value = false
  }
}

function resetDates() {
  dates.start = ''
  dates.end = ''
  readHistory()
}

function setPhoto(attachment) {
  if (photo.value?.file) URL.revokeObjectURL(photo.value.url)
  photo.value = attachment
}

function resetComposer() {
  text.value = ''
  setPhoto(null)
  field.value = null
  chatError.value = ''
}

function newConversation() {
  if (opening.value || sending.value) return
  conversation.value = null
  turns.value = []
  resetComposer()
  composer.value?.focus()
}

async function openConversation(id) {
  if (opening.value || sending.value) return
  opening.value = true
  chatError.value = ''
  try {
    const { turns: saved, ...summary } = await api(`/assistant/conversations/${id}`, { signal: life.signal })
    if (conversation.value?.id !== id) resetComposer()
    turns.value = saved
    conversation.value = summary
    chatScrollTop = 0
    await nextTick()
    if (log.value) log.value.scrollTop = 0
  } catch (error) {
    if (!life.signal.aborted) chatError.value = error.message
  } finally {
    opening.value = false
  }
}

function chooseFile(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  chatError.value = ''
  if (!photoTypes.includes(file.type) || !file.size || file.size > maxPhotoBytes) {
    chatError.value = '请选择 5 MB 以内的 JPG、PNG 或 WebP 照片。'
    return
  }
  setPhoto({ file, url: URL.createObjectURL(file), title: file.name })
  composer.value?.focus()
}

function useSample() {
  if (!user.value || sending.value || opening.value) return
  chatError.value = ''
  setPhoto({ sample: true, url: sampleUrl, title: '番茄叶片样例' })
  composer.value?.focus()
}

function imageBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(new Error('无法读取照片，请重新选择文件。'))
    reader.readAsDataURL(file)
  })
}

function fieldPayload(snapshot) {
  const { source, crop, region, values, device_id, sampled_at, prediction_id, plot_id, rainfall_manual } = snapshot
  if (source === 'manual') return { source, crop, region, values, prediction_id, plot_id }
  return {
    source, crop, region, device_id, sampled_at, prediction_id, plot_id,
    ...(rainfall_manual ? { rainfall: values.rainfall } : {}),
  }
}

async function scrollToLatest() {
  await nextTick()
  const chat = log.value
  if (!chat?.isConnected) {
    scrollToReplyOnReturn = true
    return
  }
  chat.scrollTop = chat.scrollHeight
}

function sendOnEnter(event) {
  // 有些浏览器在确认输入法候选词时只用键码 229 标记按键。
  if (event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!event.repeat) send()
}

async function send() {
  if (!canSend.value) return
  sending.value = true
  chatError.value = ''
  scrollToLatest()
  try {
    const body = { text: text.value.trim(), answer_mode: answerMode.value }
    if (conversation.value) body.conversation_id = conversation.value.id
    if (field.value) body.field_context = fieldPayload(field.value)
    if (photo.value?.sample) body.sample_image = true
    else if (photo.value?.file) body.image_base64 = await imageBase64(photo.value.file)
    const result = await api('/assistant/turns', { method: 'POST', body, signal: life.signal })
    conversation.value = result.conversation
    turns.value = [...turns.value, result.turn]
    readAssistantStatus()
    resetComposer()
    readHistory()
  } catch (error) {
    if (!life.signal.aborted) chatError.value = error.message
  } finally {
    sending.value = false
    scrollToLatest()
  }
}

function showPhoto(url) {
  fullPhoto.value = url
  photoDialog.value.showModal()
}

function useStarter(question) {
  text.value = question
  composer.value?.focus()
}

readAssistantStatus()
readHistory()
watch(answerMode, (mode) => localStorage.setItem('hejian-assistant-answer-mode', mode))
watch([predictionId, sending, opening], async ([id, pendingReply, openingHistory]) => {
  if (!user.value || !id || pendingReply || openingHistory) return
  await nextTick()
  if (id !== predictionId.value) return
  const attached = await fieldEditor.value?.attachCurrent(id)
  if (attached && id === predictionId.value) {
    // 导入成功后消费一次性参数，避免后退到此入口时覆盖后来编辑的地块。
    const query = { ...route.query }
    delete query.prediction
    await router.replace({ path: route.path, query, hash: route.hash })
  }
}, { immediate: true })

onBeforeRouteLeave(() => {
  chatScrollTop = log.value?.scrollTop ?? 0
})
onActivated(() => {
  if (!log.value) return
  log.value.scrollTop = scrollToReplyOnReturn ? log.value.scrollHeight : chatScrollTop
  scrollToReplyOnReturn = false
})
onDeactivated(() => {
  if (photoDialog.value?.open) photoDialog.value.close()
})
onUnmounted(() => {
  life.abort()
  setPhoto(null)
})
</script>

<template>
  <div class="assistant-page">
    <header class="page-heading assistant-heading">
      <div>
        <h1>AI 农业问答助手</h1>
        <p>带入地块参数，咨询种植管理或识别作物病虫害。</p>
      </div>
      <span v-if="status || answerMode === 'offline'" class="assistant-status"
        :data-mode="answerMode === 'offline' ? 'local' : status?.mode"
        :title="answerMode === 'auto' ? assistantStatusTitle : ''">
        <i class="status-dot"></i>{{ assistantStatusLabel }}
      </span>
    </header>

    <div class="assistant-grid">
      <section class="panel chat-panel" aria-labelledby="chat-title">
        <header class="chat-header">
          <span class="feature-icon"><Sprout :size="21" /></span>
          <h2 id="chat-title" :title="conversation?.title">{{ conversation?.title || '农业对话' }}</h2>
          <span v-if="turns.length" class="subtle chat-count">{{ turns.length }} 轮</span>
        </header>
        <div ref="log" class="chat-log" role="log" aria-label="图文对话" :aria-busy="sending || opening">
          <div v-if="!user" class="chat-empty">
            <div class="empty-description">
              <h2>{{ workspace.profile ? '登录后开始对话' : '正在读取账户状态' }}</h2>
              <p>提问、上传照片和识别结果会保存在你的账户中。</p>
              <RouterLink v-if="workspace.profile" :to="{ path: '/account', query: { next: 'assistant', prediction: predictionId || undefined } }"
                class="primary-button">前往登录<ChevronRight :size="15" /></RouterLink>
            </div>
          </div>
          <div v-else-if="!turns.length && !sending" class="chat-empty">
            <div class="empty-description">
              <h2>今天想了解什么？</h2>
              <p v-if="answerMode === 'offline'">只检索并展示本地知识库命中的农技资料，不调用 Qwen。</p>
              <p v-else>由 Qwen 本地模型直接回答；也可上传叶片照片做本机识别。</p>
            </div>
            <div class="starter-questions" aria-label="试用问题">
              <button v-for="starter in starters" :key="starter.label" type="button" @click="useStarter(starter.question)">
                <component :is="starter.icon" :size="17" />
                <span><strong>{{ starter.label }}</strong><small>{{ starter.question }}</small></span>
              </button>
            </div>
            <button type="button" class="sample-button" @click="useSample">
              <img :src="sampleUrl" alt="" width="90" height="59">
              <span><strong>试用番茄叶片样例</strong><small>附加样图后，发送即可查看识别结果</small></span>
              <ChevronRight :size="16" />
            </button>
          </div>
          <div v-else class="chat-turns">
            <article v-for="turn in turns" :key="turn.number" class="chat-turn">
              <div class="user-message">
                <div class="message-meta"><strong>{{ user?.nickname }}</strong><time :datetime="turn.created_at">{{ dateLabel(turn.created_at) }}</time></div>
                <div class="user-bubble">
                  <p>{{ turn.question }}</p>
                  <button v-if="turn.photo_url" type="button" class="photo-button" @click="showPhoto(turn.photo_url)"
                    :aria-label="`查看第 ${turn.number} 轮照片`">
                    <img :src="turn.photo_url" :alt="turn.photo_kind === 'sample' ? '番茄叶片样例' : '作物检测照片'" loading="lazy">
                  </button>
                  <details v-if="turn.field_context" class="field-snapshot">
                    <summary><MapPin :size="13" /><template v-if="turn.field_context.plot_name">{{ turn.field_context.plot_name }} · </template>{{ sourceNames[turn.field_context.source] }}<template v-if="turn.field_context.crop"> · {{ cropName(turn.field_context.crop) }}</template></summary>
                    <div class="snapshot-values">
                      <span v-if="turn.field_context.region">{{ turn.field_context.region }}</span>
                      <span v-if="turn.field_context.sampled_at">{{ dateLabel(turn.field_context.sampled_at) }}</span>
                      <span v-if="turn.field_context.source === 'hardware' && turn.field_context.device_id">{{ turn.field_context.device_id }}</span>
                      <span v-if="turn.field_context.suggested_crop">推荐候选 {{ cropName(turn.field_context.suggested_crop) }}</span>
                      <template v-for="metric in predictionMetrics" :key="metric.key">
                        <span v-if="turn.field_context.values[metric.key] != null">
                          {{ metric.label }} {{ turn.field_context.values[metric.key] }} {{ metric.unit }}<template v-if="metric.key === 'rainfall' && turn.field_context.rainfall_manual">（补录）</template>
                        </span>
                      </template>
                    </div>
                  </details>
                </div>
              </div>
              <div class="assistant-message">
                <span class="message-icon"><Sprout :size="16" /></span>
                <div class="assistant-response">
                  <div class="message-meta"><strong>禾见助手</strong>{{ replyLabels[turn.reply.mode] }}</div>
                  <div class="assistant-bubble" :data-mode="turn.reply.mode">
                    <p>{{ turn.reply.text }}</p>
                    <DiagnosisCard v-if="turn.reply.diagnosis" :diagnosis="turn.reply.diagnosis" :demo="turn.reply.mode === 'demo'" />
                    <KnowledgeSources v-if="turn.reply.sources?.length" :sources="turn.reply.sources" />
                  </div>
                </div>
              </div>
            </article>
            <p v-if="sending" class="sending-label is-loading" role="status"><Sprout :size="17" />正在处理本轮问题…</p>
          </div>
        </div>

        <form class="composer" @submit.prevent="send">
          <label class="answer-mode" for="assistant-answer-mode">
            <span>回答方式</span>
            <select id="assistant-answer-mode" v-model="answerMode" :disabled="sending || opening">
              <option value="auto">Qwen 本地模型</option>
              <option value="offline">本地知识检索</option>
            </select>
          </label>
          <div v-if="photo" class="attachment">
            <button type="button" class="attachment-preview" @click="showPhoto(photo.url)">
              <img :src="photo.url" alt="" width="43" height="34"><span>{{ photo.title }}</span>
            </button>
            <button type="button" class="clear-button" aria-label="移除照片" :disabled="sending" @click="setPhoto(null)"><X :size="15" /></button>
          </div>
          <div v-if="field" class="attached-field">
            <MapPin :size="15" />
            <span><template v-if="field.plot_name">{{ field.plot_name }} · </template>{{ sourceNames[field.source] }}<template v-if="field.crop"> · {{ cropName(field.crop) }}</template>
              <template v-else-if="field.suggested_crop"> · 推荐候选 {{ cropName(field.suggested_crop) }}</template>
              <template v-else> · 作物可在设置中补充</template>
              <template v-if="field.sampled_at"> · {{ dateLabel(field.sampled_at) }}</template></span>
            <button type="button" class="clear-button" aria-label="移除地块资料" :disabled="sending" @click="field = null"><X :size="14" /></button>
          </div>
          <p v-else-if="lastField" class="composer-note">沿用本对话最近的地块资料 · {{ sourceNames[lastField.source] }}</p>
          <textarea ref="composer" v-model="text" aria-label="农业问题" enterkeyhint="send" maxlength="2400" rows="2"
            :placeholder="user ? '输入农业问题 · Enter 发送，Shift + Enter 换行' : '登录后可提问和上传照片'"
            :disabled="!user || sending || opening"
            @keydown.enter="sendOnEnter"></textarea>
          <div class="composer-toolbar">
            <div class="attachment-tools">
              <input ref="fileInput" type="file" hidden aria-label="作物照片" accept=".jpg,.jpeg,.png,.webp" @change="chooseFile">
              <button type="button" class="secondary-button button-sm photo-upload" :disabled="!user || sending || opening" @click="fileInput.click()">
                <ImagePlus :size="16" />上传照片
              </button>
              <AssistantFieldEditor ref="fieldEditor" v-model="field" :disabled="!user || sending || opening" />
            </div>
            <button type="submit" class="primary-button button-sm send-button" :disabled="!canSend">
              <Send :size="16" />{{ sending ? '发送中' : '发送' }}
            </button>
          </div>
          <p v-if="chatError" class="chat-error" role="alert">{{ chatError }}</p>
          <p v-else-if="turns.length >= 100" class="composer-note">此对话已达 100 轮，可以新建对话继续。</p>
          <p v-else-if="photo && answerMode === 'offline'" class="composer-note">本地知识检索只使用文字问题，不分析照片；切换到 Qwen 模式可运行本机叶片诊断。</p>
          <p v-else-if="photo && !status?.model_ready" class="composer-note">图片仍可由本地病害模型识别；Qwen 模型就绪后才能生成回答。</p>
        </form>
      </section>

      <aside class="panel history-panel" aria-labelledby="assistant-history-title">
        <header class="history-header">
          <h2 id="assistant-history-title"><History :size="17" />历史对话</h2>
          <button type="button" class="secondary-button button-sm" :disabled="!user || opening || sending" @click="newConversation"><Plus :size="15" />新对话</button>
        </header>
        <form v-if="user" class="history-filters" @submit.prevent="readHistory()">
          <div class="history-dates">
            <label class="field"><span>开始日期</span><input v-model="dates.start" type="date" :max="dates.end || undefined"></label>
            <label class="field"><span>结束日期</span><input v-model="dates.end" type="date" :min="dates.start || undefined"></label>
          </div>
          <div class="filter-actions">
            <span>最近活动 · 北京时间</span>
            <button v-if="dates.start || dates.end" type="button" class="thin-button" @click="resetDates">清空</button>
            <button type="submit" class="thin-button" :disabled="historyBusy">筛选</button>
          </div>
        </form>
        <p v-if="historyError" class="chat-error history-empty" role="alert">{{ historyError }}</p>
        <p v-else-if="!items.length" class="history-empty">
          {{ !user ? '登录后查看个人图文记录' : historyBusy ? '正在加载对话…' : '暂无对话记录' }}
        </p>
        <ul v-else class="history-list" :aria-busy="historyBusy">
          <li v-for="item in items" :key="item.id">
            <button type="button" :aria-current="item.id === conversation?.id ? 'true' : null" :disabled="opening || sending"
              @click="openConversation(item.id)">
              <span><strong>{{ item.title }}</strong><small>{{ dateLabel(item.updated_at) }} · {{ item.turn_count }} 轮</small></span>
              <ChevronRight :size="15" />
            </button>
          </li>
        </ul>
        <nav v-if="total > pageSize" class="history-pagination" aria-label="历史对话分页">
          <button type="button" class="icon-button" aria-label="上一页" :disabled="historyBusy || page <= 1" @click="readHistory(page - 1)"><ChevronLeft :size="16" /></button>
          <span>{{ page }} / {{ Math.ceil(total / pageSize) }}</span>
          <button type="button" class="icon-button" aria-label="下一页" :disabled="historyBusy || page * pageSize >= total" @click="readHistory(page + 1)"><ChevronRight :size="16" /></button>
        </nav>
      </aside>
    </div>

    <dialog ref="photoDialog" class="photo-dialog" aria-label="查看作物照片" @close="fullPhoto = ''">
      <div class="photo-dialog-header">
        <h2>作物照片</h2>
        <button type="button" class="icon-button" aria-label="关闭照片" @click="photoDialog.close()"><X :size="18" /></button>
      </div>
      <img v-if="fullPhoto" :src="fullPhoto" alt="作物照片放大预览">
    </dialog>
  </div>
</template>

<style scoped>
.assistant-heading { margin-bottom: var(--space-4); }
.assistant-status {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 30px;
  padding: 3px 10px;
  border: 1px solid var(--brand-soft-border);
  border-radius: var(--r-pill);
  background: var(--brand-soft);
  color: var(--brand-ink);
  font-size: var(--text-xs);
  font-weight: 700;
}
.assistant-status[data-mode="demo"], .assistant-status[data-mode="unavailable"] { border-color: var(--warn-border); background: var(--warn-soft); color: var(--warn); }
.assistant-status[data-mode="demo"] i, .assistant-status[data-mode="unavailable"] i { background: #c08d3e; }
.assistant-grid { --chat-height: clamp(530px, calc(100dvh - 190px), 950px); display: grid; grid-template-columns: minmax(0, 1fr) minmax(240px, 292px); gap: var(--space-4); height: var(--chat-height); }
.chat-panel, .history-panel { display: flex; flex-direction: column; min-height: 0; }
.chat-header, .history-header { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-3) var(--space-4); border-bottom: 1px solid var(--border); }
.chat-header .feature-icon { width: 34px; height: 34px; }
.chat-header h2, .history-header h2 { min-width: 0; color: var(--ink); font-size: var(--text-md); }
.chat-header h2 { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.chat-count { margin-left: auto; white-space: nowrap; }
.chat-log { min-height: 0; flex: 1; overflow-y: auto; scrollbar-color: #bccfc1 transparent; background: var(--surface-muted); }
.chat-empty { display: flex; flex-direction: column; justify-content: center; gap: var(--space-3); width: min(100%, 580px); min-height: 100%; margin-inline: auto; padding: var(--space-6) var(--space-5); }
.empty-description h2 { color: var(--ink); font-size: clamp(19px, 2vw, 24px); }
.empty-description p { margin-top: 6px; color: var(--ink-3); font-size: var(--text-sm); line-height: var(--leading-relaxed); }
.empty-description .primary-button { width: fit-content; margin-top: var(--space-4); }
.starter-questions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
.starter-questions button, .sample-button {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  padding: var(--space-3);
  border: 1px solid var(--border-strong);
  border-radius: var(--r-md);
  background: var(--surface);
  color: var(--brand-ink);
  text-align: left;
  transition: border-color var(--transition), background var(--transition);
}
.starter-questions button:hover, .sample-button:hover { border-color: #9fbda5; background: var(--brand-soft); }
.starter-questions strong, .sample-button strong { display: block; color: var(--ink); font-size: var(--text-sm); }
.starter-questions small, .sample-button small { display: block; margin-top: 3px; color: var(--ink-3); font-size: var(--text-xs); line-height: var(--leading-normal); }
.sample-button { padding: 5px var(--space-3) 5px 5px; }
.sample-button img { object-fit: cover; border-radius: var(--r-xs); }
.sample-button > svg { margin-left: auto; }
.chat-turns { display: grid; gap: var(--space-5); padding: var(--space-4); }
.chat-turn { display: grid; gap: var(--space-3); }
.user-message { min-width: 0; max-width: min(86%, 640px); justify-self: end; }
.user-message .message-meta { justify-content: flex-end; }
.message-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; margin-bottom: 5px; color: var(--ink-3); font-size: var(--text-2xs); }
.message-meta strong { color: var(--ink-2); font-weight: 700; }
.user-bubble, .assistant-bubble {
  width: fit-content;
  max-width: 100%;
  padding: var(--space-3);
  border-radius: var(--r-md);
  color: var(--ink);
  font-size: var(--text-sm);
  line-height: var(--leading-relaxed);
  overflow-wrap: anywhere;
}
.user-bubble p, .assistant-bubble > p { white-space: pre-wrap; }
.user-bubble { background: #e7f1e5; border: 1px solid #d8e8d6; }
.assistant-message { display: flex; gap: var(--space-2); min-width: 0; }
.message-icon { display: grid; flex: 0 0 28px; place-items: center; height: 28px; border-radius: var(--r-sm); background: var(--brand-soft); color: var(--brand); }
.assistant-response { min-width: 0; width: min(100% - 36px, 720px); }
.assistant-bubble { background: var(--surface); border: 1px solid var(--border); }
.assistant-bubble[data-mode="unavailable"] { background: var(--warn-soft); border-color: var(--warn-border); }
.field-snapshot { margin-top: var(--space-2); font-size: var(--text-2xs); }
.field-snapshot summary { width: fit-content; cursor: pointer; color: var(--brand-ink); font-weight: 700; }
.field-snapshot summary > svg { margin-right: 4px; }
.snapshot-values { display: flex; flex-wrap: wrap; gap: 3px 9px; margin-top: 5px; color: var(--ink-2); }
.photo-button { display: block; margin-top: var(--space-2); max-width: 100%; padding: 0; border: 0; border-radius: var(--r-sm); overflow: hidden; background: #dceadd; }
.photo-button img { display: block; width: 168px; max-width: 100%; height: 103px; object-fit: cover; }
.sending-label { display: flex; align-items: center; gap: var(--space-2); color: var(--brand-ink); font-size: var(--text-xs); }
.sending-label.is-loading > svg { display: none; }
.composer { border-top: 1px solid var(--border); padding: var(--space-3) var(--space-4); }
.answer-mode { display: flex; align-items: center; gap: var(--space-2); margin-bottom: var(--space-2); color: var(--ink-3); font-size: var(--text-xs); }
.answer-mode select {
  min-height: var(--control-h-sm);
  padding: 0 var(--space-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background-color: var(--surface);
  color: var(--ink);
  font-size: var(--text-xs);
}
.composer textarea {
  display: block;
  width: 100%;
  min-height: 64px;
  max-height: 180px;
  padding: var(--space-2) var(--space-3);
  resize: vertical;
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  transition: border-color var(--transition);
}
.composer textarea:hover:not(:disabled) { border-color: #b4c8b7; }
.composer textarea:focus-visible { border-color: var(--focus); outline-offset: 1px; }
.composer textarea:disabled { background: var(--surface-sunken); color: var(--ink-3); cursor: not-allowed; }
.composer-toolbar { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-2); margin-top: var(--space-2); }
.attachment-tools { display: flex; flex-wrap: wrap; gap: 6px; align-items: flex-start; }
.send-button { flex-shrink: 0; }
.attachment, .attached-field {
  display: flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  max-width: 100%;
  margin-bottom: var(--space-2);
  padding: 3px 5px;
  border-radius: var(--r-sm);
  background: var(--brand-soft);
  color: var(--brand-ink);
  font-size: var(--text-2xs);
}
.attached-field { padding-left: var(--space-2); }
.attachment-preview { display: flex; align-items: center; gap: 6px; min-width: 0; padding: 0; border: 0; background: none; color: inherit; }
.attachment-preview img { border-radius: 4px; object-fit: cover; }
.attachment-preview span, .attached-field span { min-width: 0; overflow-wrap: anywhere; text-align: left; }
.clear-button { flex-shrink: 0; display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: var(--r-xs); background: transparent; color: var(--ink-2); }
.clear-button:hover { background: #dbe9db; }
.chat-error { margin-top: var(--space-2); }
.composer-note { margin: 4px 2px; }
.history-header { justify-content: space-between; padding-inline: var(--space-3); }
.history-header h2 { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
.history-header h2 svg { color: var(--brand); }
.history-filters { padding: var(--space-3) var(--space-3) var(--space-2); border-bottom: 1px solid var(--border); }
.history-dates { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
.history-dates .field input { min-width: 0; height: var(--control-h-sm); padding-inline: var(--space-2); font-size: var(--text-2xs); }
.filter-actions { display: flex; align-items: center; justify-content: flex-end; gap: var(--space-2); margin-top: var(--space-2); }
.filter-actions > span { margin-right: auto; color: var(--ink-3); font-size: var(--text-2xs); }
.thin-button { min-height: 28px; padding: 0 var(--space-2); border: 1px solid var(--border-strong); border-radius: var(--r-xs); background: var(--surface); color: var(--brand-ink); font-size: var(--text-2xs); font-weight: 600; }
.thin-button:hover:not(:disabled) { background: var(--brand-soft); }
.history-empty { padding: var(--space-6) var(--space-3); color: var(--ink-3); font-size: var(--text-xs); }
.history-empty.chat-error { color: var(--danger); }
.history-list { flex: 1; overflow-y: auto; list-style: none; padding: 6px; margin: 0; }
.history-list button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  width: 100%;
  min-width: 0;
  padding: var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink-2);
  text-align: left;
  transition: background var(--transition), border-color var(--transition);
}
.history-list button:hover { background: var(--brand-soft); }
.history-list button[aria-current="true"] { border-color: var(--brand-soft-border); background: var(--brand-soft); }
.history-list button > span { min-width: 0; }
.history-list strong, .history-list small { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.history-list strong { color: var(--ink); font-size: var(--text-xs); }
.history-list small { margin-top: 4px; color: var(--ink-3); font-size: var(--text-2xs); }
.history-pagination { display: flex; align-items: center; justify-content: center; gap: var(--space-2); padding: var(--space-2); border-top: 1px solid var(--border); color: var(--ink-3); font-size: var(--text-2xs); }
.history-pagination .icon-button { width: var(--control-h-sm); height: var(--control-h-sm); }
.photo-dialog { width: min(850px, calc(100vw - 24px)); max-height: calc(100dvh - 24px); padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--r-lg); color: var(--ink); box-shadow: var(--shadow-lg); }
.photo-dialog::backdrop { background: rgba(18, 40, 31, .72); }
.photo-dialog-header { display: flex; justify-content: space-between; align-items: center; gap: var(--space-2); margin-bottom: var(--space-3); }
.photo-dialog-header h2 { font-size: var(--text-lg); }
.photo-dialog img { display: block; margin: auto; max-width: 100%; max-height: 78dvh; object-fit: contain; border-radius: var(--r-sm); }
@media (max-width: 900px) {
  .assistant-grid { grid-template-columns: minmax(0, 1fr) minmax(210px, 240px); }
}
@media (max-width: 740px) {
  .assistant-grid { height: auto; grid-template-columns: minmax(0, 1fr); }
  .chat-panel { height: max(500px, calc(100dvh - 198px)); }
  .history-panel { max-height: 390px; }
}
@media (max-width: 425px) {
  .assistant-heading { gap: 6px; }
  .assistant-heading h1 { font-size: 21px; }
  .assistant-status { font-size: var(--text-2xs); }
  .chat-header, .chat-turns, .composer { padding-inline: var(--space-3); }
  .chat-empty { padding-inline: var(--space-3); }
  .starter-questions { gap: 6px; }
  .starter-questions button { gap: var(--space-2); padding: var(--space-2); }
  .composer-toolbar { flex-wrap: wrap; }
  .send-button { margin-left: auto; }
}
</style>
