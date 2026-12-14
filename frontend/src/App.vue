<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, Bluetooth, BookOpen, CalendarDays, ChevronDown, ChevronRight, LayoutGrid, MessageSquare, Sparkles, UserRound, Wifi } from '@lucide/vue'
import BluetoothMode from './components/BluetoothMode.vue'
import PlotNavigation from './components/PlotNavigation.vue'
import { bluetoothState } from './bluetooth'
import { currentDay, refreshHealth, refreshPlots, resetPlots, workspace } from './data'

const route = useRoute()
const router = useRouter()
const today = ref(new Date())
const failedNavigation = ref(null)
const bluetoothMode = ref(null)
const navigation = [
  { path: '/', label: '监测总览', Icon: LayoutGrid },
  { path: '/predict', label: '智能预测', Icon: Sparkles },
  { path: '/lab', label: 'AI 实验室', shortLabel: 'AI 实验室', Icon: Activity },
  { path: '/assistant', label: 'AI 农业问答', shortLabel: 'AI 问答', Icon: MessageSquare },
  { path: '/knowledge', label: '农业知识库', shortLabel: '知识库', Icon: BookOpen },
  { path: '/account', label: '用户中心', Icon: UserRound },
]
const name = computed(() => workspace.profile?.user?.nickname || '')
const assistantSession = computed(() => workspace.profile?.user?.email ?? '')
const serviceLabel = computed(() => ({ loading: '服务连接中', online: '服务在线', offline: '服务离线' })[workspace.service])
const bluetoothModeCaption = computed(() => {
  if (bluetoothState.mode !== 'bluetooth') {
    return bluetoothState.status === 'unsupported' ? '浏览器不支持蓝牙' : '点击切换到蓝牙模式'
  }
  if (bluetoothState.status === 'connected') {
    return `${bluetoothState.deviceName || 'ESP32'} · 点击切回传感器模式`
  }
  if (bluetoothState.status === 'connecting') return '正在连接蓝牙设备'
  if (bluetoothState.status === 'unsupported') return '浏览器不支持蓝牙'
  if (bluetoothState.status === 'error') return '连接失败 · 点击重试或切回传感器'
  return '蓝牙未连接 · 点击切回传感器模式'
})
function toggleMonitoringMode() {
  if (bluetoothState.mode === 'bluetooth') {
    bluetoothMode.value?.switchToSensorMode()
    return
  }
  bluetoothState.mode = 'bluetooth'
  if (route.path !== '/') void router.push('/')
  bluetoothMode.value?.open()
}
const removeNavigationError = router.onError((error, target) => {
  console.error('页面加载失败', error)
  failedNavigation.value = { name: target.name || '目标页面', href: router.resolve(target).href }
})
const removeNavigationReset = router.afterEach((_target, _from, failure) => {
  if (!failure) failedNavigation.value = null
})
let timer
watch(() => workspace.profile?.user?.email, (email, previousEmail) => {
  if (!email) {
    resetPlots()
    workspace.plots = []
    if (previousEmail && route.path !== '/account') {
      void router.replace({ path: '/account', query: { next: route.fullPath } })
    }
    return
  }
  void Promise.all([refreshHealth(), refreshPlots()])
}, { immediate: true })
onMounted(() => {
  timer = window.setInterval(async () => {
    today.value = new Date()
    if (!workspace.profile?.user) return
    await refreshHealth()
    if (workspace.service === 'online' && workspace.plotStatus === 'error' && !workspace.plotLoading) {
      refreshPlots()
    }
  }, 15000)
})
onUnmounted(() => {
  clearInterval(timer)
  removeNavigationError()
  removeNavigationReset()
})
</script>

<template>
  <div v-if="!workspace.profile?.user" class="login-shell">
    <header class="login-shell-header">
      <RouterLink to="/account" class="brand" aria-label="禾见账号登录">
        <img src="/favicon.svg" alt="" width="40" height="40">
        <span>
          <strong>禾见</strong>
          <small>智慧农业预测平台</small>
        </span>
      </RouterLink>
    </header>
    <main class="login-content" id="main-content" tabindex="-1">
      <RouterView v-if="route.path === '/account'" />
      <p v-else class="login-status" role="status">正在检查账号登录状态…</p>
    </main>
  </div>

  <div v-else class="app-shell">
    <a class="skip-link" href="#main-content">跳到主要内容</a>
    <aside class="sidebar">
      <RouterLink to="/" class="brand" aria-label="禾见首页">
        <img src="/favicon.svg" alt="" width="40" height="40">
        <span>
          <strong>禾见</strong>
          <small>智慧农业预测平台</small>
        </span>
      </RouterLink>
      <nav class="nav-list" aria-label="主导航">
        <span class="nav-heading">工作台</span>
        <RouterLink v-for="item in navigation" :key="item.path" :to="item.path" class="nav-link">
          <component :is="item.Icon" :size="18" :stroke-width="1.8" />
          <span class="nav-full">{{ item.label }}</span>
          <span class="nav-short">{{ item.shortLabel || item.label }}</span>
          <ChevronRight :size="14" class="nav-chevron" />
        </RouterLink>
      </nav>

      <div class="sidebar-bottom">
        <button type="button" class="sidebar-status" aria-haspopup="dialog" @click="toggleMonitoringMode">
          <div class="sidebar-status-icon">
            <Bluetooth v-if="bluetoothState.mode === 'bluetooth'" :size="17" />
            <Wifi v-else :size="17" />
          </div>
          <div>
            <strong>{{ bluetoothState.mode === 'bluetooth' ? '蓝牙模式' : '传感器模式' }}</strong>
            <small>{{ bluetoothModeCaption }}</small>
          </div>
        </button>
        <RouterLink to="/account" class="sidebar-account">
          <span class="avatar"><UserRound :size="17" /></span>
          <span><strong>{{ name }}</strong><small>已登录</small></span>
          <ChevronDown :size="14" class="account-chevron" />
        </RouterLink>
      </div>
    </aside>

    <div class="main-shell">
      <header class="topbar">
        <div class="breadcrumb"><span>工作台</span><ChevronRight :size="14" /><strong>{{ route.name }}</strong></div>
        <div class="topbar-info">
          <button type="button" class="bluetooth-mobile-trigger"
            :aria-label="bluetoothState.mode === 'bluetooth' ? '切换回传感器模式' : '切换到蓝牙模式'"
            aria-haspopup="dialog" :data-connected="bluetoothState.status === 'connected'"
            :title="`${bluetoothState.mode === 'bluetooth' ? '蓝牙模式' : '传感器模式'} · ${bluetoothModeCaption}`"
            @click="toggleMonitoringMode">
            <Bluetooth v-if="bluetoothState.mode === 'bluetooth'" :size="17" />
            <Wifi v-else :size="17" />
            <i class="status-dot"></i>
          </button>
          <div class="service-tag" role="status" :data-status="workspace.service"><i class="status-dot"></i>{{ serviceLabel }}</div>
          <span class="topbar-date"><CalendarDays :size="15" />{{ currentDay(today) }}</span>
        </div>
      </header>
      <PlotNavigation />
      <main class="page-content" id="main-content" tabindex="-1">
        <div v-if="failedNavigation" class="notice navigation-error" role="alert">
          <span>暂时无法加载「{{ failedNavigation.name }}」。</span>
          <a :href="failedNavigation.href" class="secondary-button" target="_blank" rel="noopener">
            在新标签页打开
          </a>
        </div>
        <RouterView v-slot="{ Component, route: pageRoute }">
          <!-- 同一账号切页时保留问答，退出或切换账号时销毁旧会话的页面缓存。 -->
          <KeepAlive :key="assistantSession">
            <component v-if="pageRoute.path === '/assistant'" :is="Component" />
          </KeepAlive>
          <component v-if="pageRoute.path !== '/assistant'" :is="Component" />
        </RouterView>
      </main>
    </div>
    <BluetoothMode ref="bluetoothMode" />
  </div>
</template>

<style scoped>
.navigation-error { margin: 0 0 12px; }
.bluetooth-mobile-trigger { display: none; }
.login-shell { min-height: 100vh; display: grid; grid-template-rows: auto 1fr; background: var(--surface-muted); }
.login-shell-header { padding: var(--space-4) clamp(16px, 4vw, 56px); background: var(--sidebar); }
.login-shell-header .brand { margin: 0; }
.login-content { display: grid; place-items: center; width: min(100% - 32px, 560px); margin: 0 auto; padding: var(--space-6) 0; }
.login-status { color: var(--ink-3); font-size: var(--text-sm); }
@media (max-width: 680px) {
  .bluetooth-mobile-trigger {
    position: relative;
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    flex: 0 0 30px;
    padding: 0;
    border: 1px solid var(--border);
    border-radius: var(--r-pill);
    background: var(--surface);
    color: var(--brand-ink);
  }
  .bluetooth-mobile-trigger .status-dot {
    position: absolute;
    top: 2px;
    right: 1px;
    width: 8px;
    height: 8px;
    border: 1px solid var(--surface);
    background: #c08d3e;
  }
  .bluetooth-mobile-trigger[data-connected="true"] .status-dot { background: #4f9a69; }
}
</style>

