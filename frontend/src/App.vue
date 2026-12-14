<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Activity, BookOpen, CalendarDays, ChevronDown, ChevronRight, History, LayoutGrid, MessageSquare, Sparkles, UserRound, Wifi } from '@lucide/vue'
import PlotNavigation from './components/PlotNavigation.vue'
import { activePlot, currentDay, refreshHealth, refreshPlots, refreshProfile, workspace } from './data'

const route = useRoute()
const router = useRouter()
const today = ref(new Date())
const failedNavigation = ref(null)
const navigation = [
  { path: '/', label: '监测总览', Icon: LayoutGrid },
  { path: '/predict', label: '智能预测', Icon: Sparkles },
  { path: '/lab', label: 'AI 实验室', shortLabel: 'AI 实验室', Icon: Activity },
  { path: '/assistant', label: 'AI 农业问答', shortLabel: 'AI 问答', Icon: MessageSquare },
  { path: '/knowledge', label: '农业知识库', shortLabel: '知识库', Icon: BookOpen },
  { path: '/history', label: '预测记录', Icon: History },
  { path: '/account', label: '用户中心', Icon: UserRound },
]
const name = computed(() => workspace.profile?.user?.nickname || '体验访客')
const assistantSession = computed(() => workspace.profile?.user?.email ?? 'guest')
const serviceLabel = computed(() => ({ loading: '服务连接中', online: '服务在线', offline: '服务离线' })[workspace.service])
const sidebarTitle = '设备实时数据'
const sidebarDevice = computed(() => activePlot.value?.device_id || workspace.device || '设备')
const sidebarCaption = computed(() => {
  if (workspace.service === 'offline') return '平台连接中断'
  if (workspace.health?.broker_connected) {
    const virtual = workspace.virtualDevices.includes(sidebarDevice.value) ? '虚拟设备 · ' : ''
    return `${virtual}${sidebarDevice.value} · MQTT 已连接`
  }
  return workspace.health?.hardware_configured ? 'MQTT 未连接' : 'MQTT 未配置'
})
const removeNavigationError = router.onError((error, target) => {
  console.error('页面加载失败', error)
  failedNavigation.value = { name: target.name || '目标页面', href: router.resolve(target).href }
})
const removeNavigationReset = router.afterEach((_target, _from, failure) => {
  if (!failure) failedNavigation.value = null
})
let timer
onMounted(() => {
  refreshHealth()
  refreshPlots()
  refreshProfile().catch(() => { /* 监测页可在会话服务暂不可用时继续显示。 */ })
  timer = window.setInterval(async () => {
    today.value = new Date()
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
  <div class="app-shell">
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
        <RouterLink to="/" class="sidebar-status">
          <div class="sidebar-status-icon"><Wifi :size="16" /></div>
          <div>
            <strong>{{ sidebarTitle }}</strong>
            <small>{{ sidebarCaption }}</small>
          </div>
        </RouterLink>
        <RouterLink to="/account" class="sidebar-account">
          <span class="avatar"><UserRound :size="17" /></span>
          <span><strong>{{ name }}</strong><small>{{ workspace.profile?.user ? '已登录' : '访客模式' }}</small></span>
          <ChevronDown :size="14" class="account-chevron" />
        </RouterLink>
      </div>
    </aside>

    <div class="main-shell">
      <header class="topbar">
        <div class="breadcrumb"><span>工作台</span><ChevronRight :size="14" /><strong>{{ route.name }}</strong></div>
        <div class="topbar-info">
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
  </div>
</template>

<style scoped>
.navigation-error { margin: 0 0 12px; }
</style>

