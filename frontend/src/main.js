import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import '@fontsource-variable/dm-sans/wght.css'
import './style.css'
import { refreshProfile, workspace } from './data'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', name: '监测总览', component: () => import('./pages/Dashboard.vue') },
    { path: '/predict', name: '智能预测', component: () => import('./pages/Predict.vue') },
    { path: '/lab', name: '本地 AI 实验室', component: () => import('./pages/AILab.vue') },
    { path: '/assistant', name: 'AI 农业问答助手', component: () => import('./pages/Assistant.vue') },
    { path: '/knowledge', name: '农业知识库', component: () => import('./pages/Knowledge.vue') },
    { path: '/history', redirect: to => ({ path: '/account', query: to.query, hash: '#prediction-records' }) },
    { path: '/account', name: '用户中心', component: () => import('./pages/Account.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: (to, _from, savedPosition) => {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, top: 12 }
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  if (to.path === '/account') return true
  try {
    const profile = await refreshProfile()
    if (profile.user) return true
  } catch {
    // Account.vue shows the login form and connection error when the session service is unavailable.
    workspace.profile = null
  }
  return { path: '/account', query: { next: to.fullPath } }
})

createApp(App).use(router).mount('#app')

