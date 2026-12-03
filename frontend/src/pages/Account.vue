<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, ClipboardList, LogOut, Pencil, UserRound } from '@lucide/vue'
import PredictionHistory from '../components/PredictionHistory.vue'
import { api, refreshPlots, refreshProfile, resetPlots, workspace } from '../data'

const action = ref('')
const nickname = ref('')
const email = ref('')
const password = ref('')
const busy = ref(false)
const switchingSession = ref(false)
const sessionRevision = ref(0)
const errorMessage = ref('')
const notice = ref('')
const accountForm = ref()
const user = computed(() => workspace.profile?.user)
const route = useRoute()
const router = useRouter()

watch(() => user.value?.nickname, (value) => { nickname.value = value || '' }, { immediate: true })

async function run(task, sessionChange = false) {
  if (busy.value) return
  busy.value = true
  switchingSession.value = sessionChange
  errorMessage.value = ''
  notice.value = ''
  try {
    await task()
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    busy.value = false
    switchingSession.value = false
  }
}

async function reloadSession() {
  action.value = ''
  password.value = ''
  workspace.profile = null
  resetPlots()
  // Cookie 变更后卸载旧记录区，清除列表、详情和下载中的旧会话数据。
  sessionRevision.value += 1
  await Promise.all([refreshProfile(), refreshPlots()])
}

function authenticate() {
  return run(async () => {
    const body = { email: email.value, password: password.value }
    if (action.value === 'register') body.nickname = nickname.value
    await api(`/auth/${action.value}`, { method: 'POST', body })
    await reloadSession()
    if (route.query.next === 'assistant') {
      await router.replace({ path: '/assistant', query: { prediction: route.query.prediction } })
    }
  }, true)
}

function saveProfile() {
  return run(async () => {
    workspace.profile = await api('/auth/me', { method: 'PATCH', body: { nickname: nickname.value } })
    action.value = ''
    notice.value = '资料已保存'
  })
}

function logout() {
  return run(async () => {
    await api('/auth/logout', { method: 'POST' })
    await reloadSession()
  }, true)
}

async function changeAction(value) {
  action.value = value
  errorMessage.value = ''
  notice.value = ''
  if (!value) password.value = ''
  if (value === 'edit') nickname.value = user.value.nickname
  await nextTick()
  accountForm.value?.querySelector('input:not([readonly])')?.focus()
}

onMounted(async () => {
  try {
    const profile = await refreshProfile()
    if (!profile.user && route.query.next === 'assistant') changeAction('login')
  } catch (error) {
    errorMessage.value = error.message
  }
})
</script>

<template>
  <div>
    <div class="page-heading secondary-heading">
      <h1>用户中心</h1>
      <RouterLink to="/predict" class="primary-button">新建预测<ArrowRight :size="16" /></RouterLink>
    </div>

    <section class="panel account-panel" aria-labelledby="account-title">
      <div class="account-toolbar">
        <div class="account-identity">
          <span class="profile-avatar"><UserRound :size="23" :stroke-width="1.7" /></span>
          <div>
            <h2 id="account-title">{{ user?.nickname || '体验访客' }}</h2>
            <p>{{ user?.email || '登录后可跨设备查看个人预测记录' }}</p>
          </div>
        </div>
        <div class="account-tools">
          <span class="account-count"><ClipboardList :size="16" /><span>已保存预测 <strong>{{ workspace.profile?.prediction_count ?? '—' }}</strong> 条</span></span>
          <div class="account-actions">
            <template v-if="user">
              <button type="button" class="secondary-button" :disabled="busy" :aria-expanded="action === 'edit'" @click="changeAction('edit')"><Pencil :size="15" />编辑资料</button>
              <button type="button" class="secondary-button" :disabled="busy" @click="logout"><LogOut :size="15" />退出登录</button>
            </template>
            <template v-else>
              <button type="button" class="primary-button" :disabled="busy" :aria-expanded="action === 'login'" @click="changeAction('login')">登录</button>
              <button type="button" class="secondary-button" :disabled="busy" :aria-expanded="action === 'register'" @click="changeAction('register')">注册</button>
            </template>
          </div>
        </div>
      </div>

      <form v-if="user && action === 'edit'" ref="accountForm" class="account-form" @submit.prevent="saveProfile">
        <label class="field"><span>昵称</span><input v-model.trim="nickname" minlength="2" maxlength="24" autocomplete="nickname" required :disabled="busy"></label>
        <div class="account-actions">
          <button type="submit" class="primary-button" :disabled="busy || nickname === user.nickname">保存资料</button>
          <button type="button" class="secondary-button" :disabled="busy" @click="changeAction('')">收起</button>
        </div>
      </form>
      <form v-else-if="!user && action" ref="accountForm" class="account-form" @submit.prevent="authenticate">
        <div class="auth-fields">
          <label v-if="action === 'register'" class="field"><span>昵称</span><input v-model.trim="nickname" minlength="2" maxlength="24" autocomplete="nickname" required :disabled="busy"></label>
          <label class="field"><span>邮箱</span><input v-model.trim="email" type="email" maxlength="120" autocomplete="email" required :disabled="busy" placeholder="name@example.com"></label>
          <label class="field"><span>密码</span><input v-model="password" type="password" minlength="8" maxlength="128"
            :autocomplete="action === 'login' ? 'current-password' : 'new-password'" required :disabled="busy" placeholder="至少 8 个字符"></label>
        </div>
        <div class="account-actions">
          <button type="submit" class="primary-button" :disabled="busy">{{ busy ? '处理中…' : action === 'login' ? '登录账户' : '创建账户' }}<ArrowRight :size="16" /></button>
          <button type="button" class="secondary-button" :disabled="busy" @click="changeAction('')">收起</button>
        </div>
      </form>
      <p v-if="errorMessage" class="form-error account-feedback" role="alert">{{ errorMessage }}</p>
      <p v-if="notice" class="form-success account-feedback" role="status">{{ notice }}</p>
    </section>

    <div class="account-records" :inert="switchingSession" :aria-busy="switchingSession">
      <PredictionHistory :key="sessionRevision" />
    </div>
  </div>
</template>

<style scoped>
.account-panel { margin-bottom: 17px; padding: 16px 18px; }
.account-toolbar, .account-tools, .account-identity, .account-count { display: flex; align-items: center; }
.account-toolbar { justify-content: space-between; flex-wrap: wrap; gap: 13px 18px; }
.account-identity { min-width: 0; gap: 11px; }
.account-identity h2 { color: var(--heading); font-size: 17px; overflow-wrap: anywhere; }
.account-identity p { margin-top: 3px; color: #566d5e; font-size: 12px; overflow-wrap: anywhere; }
.account-tools { flex-wrap: wrap; gap: 9px 17px; }
.account-count { gap: 6px; color: #516e5b; font-size: 12px; }
.account-count strong { padding-inline: 2px; color: #275339; font-size: 16px; font-variant-numeric: tabular-nums; }
.account-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.account-form { display: flex; align-items: end; flex-wrap: wrap; gap: 10px 12px; margin-top: 13px; padding-top: 13px; border-top: 1px solid var(--line); }
.auth-fields { display: flex; align-items: end; flex-wrap: wrap; gap: 10px; }
.auth-fields .field { flex: 1 1 145px; }
.account-feedback { width: fit-content; margin-top: 10px; }
@media (max-width: 620px) {
  .account-panel { padding-inline: 12px; }
  .account-tools { justify-content: space-between; width: 100%; }
  .auth-fields { width: 100%; }
}
</style>

