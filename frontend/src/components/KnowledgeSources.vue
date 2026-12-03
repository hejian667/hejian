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
.knowledge-sources { margin-top: 12px; padding-top: 10px; border-top: 1px solid #e6eee5; font-size: 12px; }
.source-heading { color: #596f5f; font-weight: 700; }
ul { display: grid; gap: 8px; margin: 7px 0 0; padding: 0; list-style: none; }
li { min-width: 0; }
a { color: #2f6a48; line-height: 1.5; overflow-wrap: anywhere; }
a:hover { text-decoration: underline; }
small { display: block; margin-top: 2px; color: #748378; font-size: 10px; line-height: 1.45; }
</style>
