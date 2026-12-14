<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, ClipboardList, LogOut, Pencil, UserRound } from '@lucide/vue'
import PredictionHistory from '../components/PredictionHistory.vue'
import { api, dateLabel, refreshProfile, resetPlots, workspace } from '../data'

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
const isAdmin = computed(() => user.value?.is_admin === true)
const adminUsers = ref([])
const adminTotal = ref(0)
const adminPage = ref(1)
const adminLimit = 20
const adminSearch = ref('')
const adminLoading = ref(false)
const auditEntries = ref([])
const auditTotal = ref(0)
const resettingUserId = ref('')
const resetPasswordValue = ref('')
const route = useRoute()
const router = useRouter()
const auditActionLabels = {
  admin_initialized: '管理员初始化',
  admin_role_removed: '管理员权限调整',
  account_created: '创建账号',
  account_disabled: '停用账号',
  account_enabled: '启用账号',
  password_reset: '重置密码',
}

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
  await refreshProfile()
}

function login() {
  return run(async () => {
    await api('/auth/login', { method: 'POST', body: { email: email.value, password: password.value } })
    await reloadSession()
    if (route.query.next === 'assistant') {
      await router.replace({ path: '/assistant', query: { prediction: route.query.prediction } })
    } else {
      const next = route.query.next
      const destination = typeof next === 'string' && next.startsWith('/') && !next.startsWith('//')
        ? next : '/'
      await router.replace(destination)
    }
  }, true)
}

function createUser() {
  return run(async () => {
    await api('/auth/users', {
      method: 'POST',
      body: { nickname: nickname.value, email: email.value, password: password.value },
    })
    nickname.value = ''
    email.value = ''
    password.value = ''
    action.value = ''
    notice.value = '用户账号已创建，可将登录邮箱和初始密码提供给该用户'
    await Promise.all([refreshAdminAccounts(1), refreshAccountAudit()])
  })
}

async function refreshAdminAccounts(page = adminPage.value) {
  adminLoading.value = true
  try {
    const query = new URLSearchParams({
      page: String(page), limit: String(adminLimit), q: adminSearch.value.trim(),
    })
    const result = await api(`/auth/users?${query}`)
    adminUsers.value = result.items
    adminTotal.value = result.total
    adminPage.value = result.page
  } finally {
    adminLoading.value = false
  }
}

async function refreshAccountAudit() {
  const result = await api('/auth/audit?page=1&limit=30')
  auditEntries.value = result.items
  auditTotal.value = result.total
}

function searchAccounts() {
  return refreshAdminAccounts(1).catch((error) => { errorMessage.value = error.message })
}

function changeAccountStatus(account) {
  const nextStatus = !account.is_active
  const actionLabel = nextStatus ? '启用' : '停用'
  if (!window.confirm(`确认${actionLabel} ${account.email}？${nextStatus ? '' : '停用后会立即撤销该账号的登录会话。'}`)) return
  return run(async () => {
    await api(`/auth/users/${account.id}/status`, {
      method: 'PATCH', body: { is_active: nextStatus },
    })
    notice.value = `账号已${actionLabel}`
    await Promise.all([refreshAdminAccounts(), refreshAccountAudit()])
  })
}

function togglePasswordReset(account) {
  if (resettingUserId.value !== account.id) {
    resettingUserId.value = account.id
    resetPasswordValue.value = ''
    return
  }
  resettingUserId.value = ''
  resetPasswordValue.value = ''
}

function submitAccountPasswordReset(account) {
  return run(async () => {
    await api(`/auth/users/${account.id}/password`, {
      method: 'POST', body: { password: resetPasswordValue.value },
    })
    resettingUserId.value = ''
    resetPasswordValue.value = ''
    notice.value = `已重置 ${account.email} 的密码，该账号需要重新登录`
    await refreshAccountAudit()
  })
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
  if (value === 'create') {
    nickname.value = ''
    email.value = ''
    password.value = ''
  }
  await nextTick()
  accountForm.value?.querySelector('input:not([readonly])')?.focus()
}

onMounted(async () => {
  try {
    const profile = await refreshProfile()
    if (profile.user?.is_admin) await Promise.all([refreshAdminAccounts(1), refreshAccountAudit()])
  } catch (error) {
    errorMessage.value = error.message
  }
})
</script>

<template>
  <div v-if="user">
    <div class="page-heading secondary-heading">
      <h1>用户中心</h1>
      <RouterLink to="/predict" class="primary-button">新建预测<ArrowRight :size="16" /></RouterLink>
    </div>

    <section class="panel account-panel" aria-labelledby="account-title">
      <div class="account-toolbar">
        <div class="account-identity">
          <span class="profile-avatar"><UserRound :size="23" :stroke-width="1.7" /></span>
          <div>
            <h2 id="account-title">{{ user.nickname }}</h2>
            <p>{{ user.email }}</p>
          </div>
        </div>
        <div class="account-tools">
          <span class="account-count"><ClipboardList :size="16" /><span>已保存预测 <strong>{{ workspace.profile?.prediction_count ?? '—' }}</strong> 条</span></span>
          <div class="account-actions">
            <template v-if="user">
              <span v-if="isAdmin" class="role-badge">管理员</span>
              <button v-if="isAdmin" type="button" class="primary-button" :disabled="busy" :aria-expanded="action === 'create'" @click="changeAction('create')">新增用户</button>
              <button type="button" class="secondary-button" :disabled="busy" :aria-expanded="action === 'edit'" @click="changeAction('edit')"><Pencil :size="15" />编辑资料</button>
              <button type="button" class="secondary-button" :disabled="busy" @click="logout"><LogOut :size="15" />退出登录</button>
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
      <form v-else-if="user && isAdmin && action === 'create'" ref="accountForm" class="account-form" @submit.prevent="createUser">
        <div class="auth-fields">
          <label class="field"><span>用户昵称</span><input v-model.trim="nickname" minlength="2" maxlength="24" autocomplete="nickname" required :disabled="busy"></label>
          <label class="field"><span>登录邮箱</span><input v-model.trim="email" type="email" maxlength="120" autocomplete="email" required :disabled="busy" placeholder="name@example.com"></label>
          <label class="field"><span>初始密码</span><input v-model="password" type="password" minlength="12" maxlength="128" autocomplete="new-password" required :disabled="busy" placeholder="至少 12 个字符"></label>
        </div>
        <div class="account-actions">
          <button type="submit" class="primary-button" :disabled="busy">{{ busy ? '处理中…' : '创建用户账号' }}<ArrowRight :size="16" /></button>
          <button type="button" class="secondary-button" :disabled="busy" @click="changeAction('')">收起</button>
        </div>
      </form>
      <p v-if="errorMessage" class="form-error account-feedback" role="alert">{{ errorMessage }}</p>
      <p v-if="notice" class="form-success account-feedback" role="status">{{ notice }}</p>
    </section>

    <section v-if="isAdmin" class="panel account-management" aria-labelledby="account-management-title">
      <div class="management-heading">
        <div>
          <h2 id="account-management-title">用户账号管理</h2>
          <p>共 {{ adminTotal }} 个用户账号。停用账号会撤销现有会话，密码重置后用户需重新登录。</p>
        </div>
        <form class="account-search" @submit.prevent="searchAccounts">
          <input v-model.trim="adminSearch" type="search" maxlength="120" aria-label="搜索用户账号" placeholder="搜索邮箱或昵称">
          <button type="submit" class="secondary-button" :disabled="adminLoading">搜索</button>
        </form>
      </div>
      <p v-if="adminLoading" class="management-empty">正在加载账号…</p>
      <div v-else-if="!adminUsers.length" class="management-empty">没有匹配的用户账号</div>
      <div v-else class="management-list">
        <article v-for="account in adminUsers" :key="account.id" class="management-row">
          <div class="management-user">
            <strong>{{ account.nickname }}</strong>
            <span>{{ account.email }}</span>
            <small>创建于 {{ dateLabel(account.created_at) }}</small>
          </div>
          <div class="management-tools">
            <span class="status-badge" :data-active="account.is_active">{{ account.is_active ? '已启用' : '已停用' }}</span>
            <button type="button" class="secondary-button" :disabled="busy" @click="changeAccountStatus(account)">{{ account.is_active ? '停用账号' : '启用账号' }}</button>
            <button type="button" class="secondary-button" :disabled="busy" @click="togglePasswordReset(account)">{{ resettingUserId === account.id ? '取消重置' : '重置密码' }}</button>
          </div>
          <form v-if="resettingUserId === account.id" class="reset-password-form" @submit.prevent="submitAccountPasswordReset(account)">
            <label class="field"><span>新密码</span><input v-model="resetPasswordValue" type="password" minlength="12" maxlength="128" autocomplete="new-password" required :disabled="busy" placeholder="至少 12 个字符"></label>
            <button type="submit" class="primary-button" :disabled="busy || resetPasswordValue.length < 12">{{ busy ? '处理中…' : '确认重置' }}</button>
            <button type="button" class="secondary-button" :disabled="busy" @click="togglePasswordReset(account)">取消</button>
          </form>
        </article>
      </div>
      <div v-if="adminTotal > adminLimit" class="management-pagination">
        <button type="button" class="secondary-button" :disabled="adminPage <= 1 || adminLoading" @click="refreshAdminAccounts(adminPage - 1)">上一页</button>
        <span>第 {{ adminPage }} 页，共 {{ Math.ceil(adminTotal / adminLimit) }} 页</span>
        <button type="button" class="secondary-button" :disabled="adminPage * adminLimit >= adminTotal || adminLoading" @click="refreshAdminAccounts(adminPage + 1)">下一页</button>
      </div>
      <div class="audit-heading">
        <h3>账号操作记录</h3>
        <span>最近 {{ Math.min(auditEntries.length, 30) }} 条，共 {{ auditTotal }} 条</span>
      </div>
      <ul v-if="auditEntries.length" class="audit-list">
        <li v-for="entry in auditEntries" :key="entry.id">
          <span>{{ auditActionLabels[entry.action] || entry.action }}</span>
          <strong>{{ entry.target_email }}</strong>
          <small>{{ entry.actor_email }} · {{ dateLabel(entry.created_at) }}</small>
        </li>
      </ul>
      <p v-else class="management-empty">暂无账号操作记录</p>
    </section>

    <div id="prediction-records" class="account-records" :inert="switchingSession" :aria-busy="switchingSession">
      <PredictionHistory :key="sessionRevision" />
    </div>
  </div>
  <section v-else class="panel account-login" aria-labelledby="login-title">
    <div class="login-heading">
      <span class="profile-avatar"><UserRound :size="23" :stroke-width="1.7" /></span>
      <div>
        <h1 id="login-title">登录禾见账号</h1>
        <p>请使用管理员创建并启用的账号登录。</p>
      </div>
    </div>
    <form ref="accountForm" class="login-form" @submit.prevent="login">
      <div class="auth-fields">
        <label class="field"><span>邮箱</span><input v-model.trim="email" type="email" maxlength="120" autocomplete="username" required :disabled="busy" placeholder="name@example.com"></label>
        <label class="field"><span>密码</span><input v-model="password" type="password" minlength="8" maxlength="128" autocomplete="current-password"
          required :disabled="busy" placeholder="请输入密码"></label>
      </div>
      <div class="account-actions">
        <button type="submit" class="primary-button" :disabled="busy">{{ busy ? '正在登录…' : '登录账户' }}<ArrowRight :size="16" /></button>
      </div>
    </form>
    <p v-if="errorMessage" class="form-error account-feedback" role="alert">{{ errorMessage }}</p>
    <p v-if="notice" class="form-success account-feedback" role="status">{{ notice }}</p>
    <p v-if="workspace.profile?.admin_setup_required" class="form-error account-feedback" role="status">
      管理员尚未初始化。请平台维护人员在 .env.local 设置 AGRI_ADMIN_EMAIL 和 AGRI_ADMIN_PASSWORD 后重启服务。
    </p>
  </section>
</template>

<style scoped>
.account-panel { margin-bottom: var(--space-4); padding: var(--space-4) var(--space-5); }
.account-login { width: 100%; padding: var(--space-5); }
.login-heading { display: flex; align-items: center; gap: var(--space-3); }
.login-heading h1 { color: var(--ink); font-size: var(--text-xl); }
.login-heading p { margin-top: 4px; color: var(--ink-3); font-size: var(--text-sm); }
.login-form { display: grid; gap: var(--space-4); margin-top: var(--space-5); }
.login-form .auth-fields { display: grid; grid-template-columns: 1fr; }
.login-form .account-actions > button { width: 100%; justify-content: center; }
.account-toolbar, .account-tools, .account-identity, .account-count { display: flex; align-items: center; }
.account-toolbar { justify-content: space-between; flex-wrap: wrap; gap: var(--space-3) var(--space-5); }
.account-identity { min-width: 0; gap: var(--space-3); }
.account-identity h2 { color: var(--ink); font-size: var(--text-xl); overflow-wrap: anywhere; }
.account-identity p { margin-top: 3px; color: var(--ink-3); font-size: var(--text-xs); overflow-wrap: anywhere; }
.account-tools { flex-wrap: wrap; gap: var(--space-2) var(--space-4); }
.account-count { gap: 6px; color: var(--ink-2); font-size: var(--text-xs); }
.account-count strong { padding-inline: 2px; color: var(--brand-ink); font-size: var(--text-lg); font-variant-numeric: tabular-nums; }
.role-badge, .status-badge { border-radius: 999px; padding: 4px 9px; color: var(--brand-ink); background: var(--brand-soft); font-size: var(--text-xs); font-weight: 700; white-space: nowrap; }
.status-badge[data-active="false"] { color: var(--ink-2); background: var(--surface-sunken); }
.account-actions { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
.account-management { margin-bottom: var(--space-4); padding: var(--space-4) var(--space-5); }
.management-heading, .management-tools, .management-pagination, .audit-heading { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
.management-heading { flex-wrap: wrap; margin-bottom: var(--space-3); }
.management-heading h2, .audit-heading h3 { color: var(--ink); font-size: var(--text-lg); }
.management-heading p, .audit-heading span { margin-top: 4px; color: var(--ink-3); font-size: var(--text-xs); }
.account-search, .management-tools, .management-pagination { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
.account-search input { width: min(260px, 60vw); min-height: 40px; border: 1px solid var(--border); border-radius: var(--r-sm); padding: 0 10px; color: var(--ink); background: var(--surface); }
.management-list { display: grid; gap: var(--space-2); }
.management-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--space-3); border: 1px solid var(--border); border-radius: var(--r-md); padding: var(--space-3); }
.management-user { display: grid; min-width: 190px; gap: 3px; }
.management-user strong { color: var(--ink); font-size: var(--text-sm); }
.management-user span { color: var(--ink-2); font-size: var(--text-xs); overflow-wrap: anywhere; }
.management-user small, .management-pagination span { color: var(--ink-3); font-size: var(--text-xs); }
.reset-password-form { display: flex; align-items: end; flex-wrap: wrap; gap: var(--space-2); width: 100%; padding-top: var(--space-2); border-top: 1px solid var(--border); }
.reset-password-form .field { flex: 1 1 220px; }
.management-empty { padding: var(--space-4); color: var(--ink-3); text-align: center; font-size: var(--text-sm); }
.management-pagination { justify-content: center; margin-top: var(--space-3); }
.audit-heading { margin-top: var(--space-4); padding-top: var(--space-3); border-top: 1px solid var(--border); }
.audit-list { display: grid; gap: 1px; margin-top: var(--space-2); padding: 0; list-style: none; }
.audit-list li { display: grid; grid-template-columns: 90px minmax(120px, 1fr) minmax(180px, auto); align-items: center; gap: var(--space-2); padding: 8px 0; border-bottom: 1px solid var(--border); font-size: var(--text-xs); }
.audit-list li > span { color: var(--brand-ink); font-weight: 700; }
.audit-list li > strong { color: var(--ink-2); overflow-wrap: anywhere; }
.audit-list li > small { color: var(--ink-3); text-align: right; }
.account-form {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border);
}
.auth-fields { display: flex; align-items: end; flex-wrap: wrap; gap: var(--space-3); }
.auth-fields .field { flex: 1 1 150px; }
.account-feedback { width: fit-content; margin-top: var(--space-3); }
@media (max-width: 620px) {
  .account-panel { padding-inline: var(--space-3); }
  .account-login { padding: var(--space-4) var(--space-3); }
  .account-management { padding-inline: var(--space-3); }
  .account-tools { justify-content: space-between; width: 100%; }
  .auth-fields { width: 100%; }
  .account-form .account-actions { width: 100%; }
  .account-form .account-actions > :is(.primary-button, .secondary-button) { flex: 1; }
  .management-heading, .management-tools { align-items: stretch; flex-direction: column; }
  .management-tools > button { width: 100%; }
  .account-search { width: 100%; }
  .account-search input { flex: 1; width: auto; }
  .management-row { align-items: stretch; }
  .audit-list li { grid-template-columns: 1fr; gap: 3px; }
  .audit-list li > small { text-align: left; }
}
</style>

