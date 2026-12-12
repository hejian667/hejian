import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import '@fontsource-variable/dm-sans/wght.css'
import './style.css'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', name: '监测总览', component: () => import('./pages/Dashboard.vue') },
    { path: '/predict', name: '智能预测', component: () => import('./pages/Predict.vue') },
    { path: '/lab', name: '本地 AI 实验室', component: () => import('./pages/AILab.vue') },
    { path: '/assistant', name: 'AI 农业问答助手', component: () => import('./pages/Assistant.vue') },
    { path: '/knowledge', name: '农业知识库', component: () => import('./pages/Knowledge.vue') },
    { path: '/history', name: '预测记录', component: () => import('./pages/History.vue') },
    { path: '/account', name: '用户中心', component: () => import('./pages/Account.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

createApp(App).use(router).mount('#app')

