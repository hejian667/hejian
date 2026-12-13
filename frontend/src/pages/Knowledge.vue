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
    <p v-if="loading" class="panel knowledge-empty is-loading" role="status">正在加载资料…</p>
    <div v-else-if="errorMessage" class="panel knowledge-empty is-error" role="alert">
      <p>{{ errorMessage }}</p>
      <button type="button" class="secondary-button" @click="search">重新加载</button>
    </div>
    <div v-else-if="!visibleItems.length" class="panel knowledge-empty">
      <Sprout :size="26" class="state-icon" />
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
.knowledge-search { padding: var(--space-5); }
.search-form label { display: block; margin-bottom: var(--space-2); color: var(--ink); font-size: var(--text-sm); font-weight: 700; }
.search-controls { display: flex; gap: var(--space-2); }
.search-input {
  display: flex;
  flex: 1;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  min-height: var(--control-h);
  padding: 0 var(--space-3);
  border: 1px solid var(--border-strong);
  border-radius: var(--r-sm);
  background: var(--surface);
  color: var(--ink-3);
  transition: border-color var(--transition);
}
.search-input:hover { border-color: #b4c8b7; }
.search-input:focus-within { border-color: var(--focus); outline: 2px solid var(--focus); outline-offset: 1px; }
.search-input input { flex: 1; min-width: 0; height: calc(var(--control-h) - 2px); padding: 0; border: 0; outline: 0; background: transparent; color: var(--ink); font-size: var(--text-sm); }
.search-input input::placeholder { color: var(--ink-4); }
.category-list { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-4); }
.category-list button {
  min-height: var(--control-h-sm);
  padding: 0 var(--space-3);
  border: 1px solid var(--border-strong);
  border-radius: var(--r-pill);
  background: var(--surface-muted);
  color: var(--ink-2);
  font-size: var(--text-xs);
  transition: background var(--transition), border-color var(--transition), color var(--transition);
}
.category-list button:hover { background: var(--brand-soft); border-color: #b9d0bb; }
.category-list button[aria-pressed="true"] { border-color: var(--brand); background: var(--brand-soft); color: var(--brand-ink); font-weight: 700; }
.knowledge-heading { display: flex; align-items: center; justify-content: space-between; margin: var(--space-6) 0 var(--space-3); color: var(--ink-3); font-size: var(--text-xs); }
.knowledge-heading h2 { display: flex; align-items: center; gap: var(--space-2); color: var(--ink); font-size: var(--text-lg); }
.knowledge-heading svg { color: var(--brand); }
.knowledge-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-4); }
.knowledge-card { display: flex; flex-direction: column; padding: var(--space-5); transition: border-color var(--transition); }
.knowledge-card:hover { border-color: var(--border-strong); }
.category-label {
  align-self: flex-start;
  padding: 3px 9px;
  border-radius: var(--r-pill);
  background: var(--brand-soft);
  color: var(--brand-ink);
  font-size: var(--text-2xs);
  font-weight: 700;
}
.knowledge-card h3 { margin: var(--space-3) 0 var(--space-2); color: var(--ink); font-size: var(--text-lg); line-height: 1.4; }
.summary, .scope { color: var(--ink-2); font-size: var(--text-sm); line-height: var(--leading-relaxed); }
.scope { margin-top: var(--space-3); color: var(--ink-3); font-size: var(--text-xs); }
.scope strong { margin-right: 7px; color: var(--ink-2); }
.knowledge-empty { gap: var(--space-3); padding: var(--space-7) var(--space-4); }
.knowledge-empty.is-error { color: var(--danger); }
@media (max-width: 740px) {
  .knowledge-grid { grid-template-columns: minmax(0, 1fr); gap: var(--space-3); }
  .knowledge-search, .knowledge-card { padding: var(--space-4); }
}
@media (max-width: 420px) {
  .search-controls { flex-direction: column; align-items: stretch; }
  .search-controls .primary-button { width: 100%; }
}
</style>
