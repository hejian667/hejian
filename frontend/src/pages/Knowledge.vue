<script setup>
import { computed, onMounted, ref } from 'vue'
import { BookOpen, Search, Sprout } from '@lucide/vue'
import KnowledgeSources from '../components/KnowledgeSources.vue'
import { api } from '../data'

const query = ref('')
const category = ref('全部')
const items = ref([])
const categories = ref(['全部'])
const loading = ref(true)
const errorMessage = ref('')
let requestNumber = 0

const visibleItems = computed(() => category.value === '全部'
  ? items.value : items.value.filter((item) => item.category === category.value))

async function search() {
  const request = ++requestNumber
  loading.value = true
  errorMessage.value = ''
  try {
    const params = new URLSearchParams()
    if (query.value.trim()) params.set('q', query.value.trim())
    const result = await api(`/knowledge${params.size ? `?${params}` : ''}`)
    if (request !== requestNumber) return
    items.value = result.items
    if (!query.value.trim()) {
      categories.value = ['全部', ...new Set(result.items.map((item) => item.category))]
    }
  } catch (error) {
    if (request === requestNumber) errorMessage.value = error.message
  } finally {
    if (request === requestNumber) loading.value = false
  }
}

function clearSearch() {
  query.value = ''
  category.value = '全部'
  search()
}

onMounted(search)
</script>

<template>
  <div class="knowledge-page">
    <header class="page-heading">
      <div>
        <h1>农业知识库</h1>
        <p>查阅作物管理与农技要点，了解资料的适用范围和原文出处。</p>
      </div>
    </header>

    <section class="panel knowledge-search" aria-label="搜索农业知识">
      <form class="search-form" @submit.prevent="search">
        <label for="knowledge-query">搜索农技资料</label>
        <div class="search-controls">
          <div class="search-input">
            <Search :size="18" />
            <input id="knowledge-query" v-model="query" type="search" maxlength="160"
              placeholder="输入作物或问题，例如水稻灌溉">
          </div>
          <button class="primary-button" type="submit" :disabled="loading">搜索</button>
        </div>
      </form>
      <div class="category-list" aria-label="资料分类">
        <button v-for="item in categories" :key="item" type="button"
          :aria-pressed="category === item" @click="category = item">{{ item }}</button>
      </div>
    </section>

    <div class="knowledge-heading">
      <h2><BookOpen :size="18" />农技资料</h2>
      <span v-if="!loading && !errorMessage">{{ visibleItems.length }} 条</span>
    </div>
    <p v-if="loading" class="panel knowledge-empty" role="status">正在加载资料…</p>
    <div v-else-if="errorMessage" class="panel knowledge-empty" role="alert">
      <p>{{ errorMessage }}</p>
      <button type="button" class="secondary-button" @click="search">重新加载</button>
    </div>
    <div v-else-if="!visibleItems.length" class="panel knowledge-empty">
      <Sprout :size="26" />
      <p>没有找到相关资料，试试其他作物或主题。</p>
      <button type="button" class="secondary-button" @click="clearSearch">查看全部资料</button>
    </div>
    <div v-else class="knowledge-grid">
      <article v-for="item in visibleItems" :key="item.id" class="panel knowledge-card">
        <span class="category-label">{{ item.category }}</span>
        <h3>{{ item.title }}</h3>
        <p class="summary">{{ item.summary }}</p>
        <p class="scope"><strong>适用范围</strong>{{ item.scope }}</p>
        <KnowledgeSources :sources="item.sources" />
      </article>
    </div>
  </div>
</template>

<style scoped>
.knowledge-search { padding: 18px; }
.search-form label { display: block; margin-bottom: 8px; color: var(--heading); font-size: 13px; font-weight: 700; }
.search-controls { display: flex; gap: 8px; }
.search-input { display: flex; flex: 1; align-items: center; gap: 8px; min-width: 0; padding: 0 12px; border: 1px solid #dbe7da; border-radius: 8px; color: #738779; }
.search-input:focus-within { border-color: #739a7c; }
.search-input input { flex: 1; min-width: 0; height: 40px; padding: 0; border: 0; outline: 0; background: transparent; color: var(--heading); font-size: 13px; }
.category-list { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 14px; }
.category-list button { padding: 6px 11px; border: 1px solid #e2ebe1; border-radius: 20px; background: #f7f9f6; color: #546b5a; font-size: 12px; }
.category-list button[aria-pressed="true"] { border-color: #316a4d; background: #eaf3e8; color: #285b3d; font-weight: 700; }
.knowledge-heading { display: flex; align-items: center; justify-content: space-between; margin: 23px 0 11px; color: #6b7f70; font-size: 12px; }
.knowledge-heading h2 { display: flex; align-items: center; gap: 8px; color: var(--heading); font-size: 16px; }
.knowledge-heading svg { color: #4e7859; }
.knowledge-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 13px; }
.knowledge-card { padding: 17px; }
.category-label { display: inline-block; padding: 4px 8px; border-radius: 6px; background: #edf5e9; color: #477052; font-size: 10px; font-weight: 700; }
.knowledge-card h3 { margin: 10px 0 8px; color: var(--heading); font-size: 16px; line-height: 1.4; }
.summary, .scope { color: #496255; font-size: 13px; line-height: 1.75; }
.scope { margin-top: 10px; color: #718076; font-size: 11px; }
.scope strong { margin-right: 7px; color: #526a59; }
.knowledge-empty { display: grid; justify-items: center; gap: 12px; padding: 35px 15px; color: #657a6c; font-size: 13px; text-align: center; }
@media (max-width: 740px) {
  .knowledge-grid { grid-template-columns: minmax(0, 1fr); }
  .knowledge-search, .knowledge-card { padding: 14px; }
}
</style>
