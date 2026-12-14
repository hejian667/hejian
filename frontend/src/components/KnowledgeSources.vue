<script setup>
import { ExternalLink } from '@lucide/vue'

defineProps({
  sources: { type: Array, required: true },
})
</script>

<template>
  <div v-if="sources.length" class="knowledge-sources">
    <span class="source-heading">参考资料</span>
    <ul>
      <li v-for="source in sources" :key="source.id">
        <a :href="source.url" target="_blank" rel="noopener noreferrer">
          {{ source.title }} <ExternalLink :size="12" />
        </a>
        <small>{{ source.publisher }} · {{ source.published_on }}</small>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.knowledge-sources { margin-top: var(--space-3); padding-top: var(--space-3); border-top: 1px solid var(--border); font-size: var(--text-xs); }
.source-heading { color: var(--ink-2); font-weight: 700; }
ul { display: grid; gap: var(--space-2); margin: var(--space-2) 0 0; padding: 0; list-style: none; }
li { min-width: 0; }
a { color: var(--brand); line-height: var(--leading-normal); overflow-wrap: anywhere; }
a:hover { text-decoration: underline; text-underline-offset: 2px; }
small { display: block; margin-top: 2px; color: var(--ink-3); font-size: var(--text-2xs); line-height: var(--leading-normal); }
</style>
