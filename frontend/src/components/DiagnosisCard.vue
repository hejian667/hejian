<script setup>
import { computed } from 'vue'
import { ScanLine, ZoomIn } from '@lucide/vue'

const props = defineProps({
  diagnosis: { type: Object, required: true },
  demo: Boolean,
})
defineEmits(['preview'])
const visualization = computed(() => {
  const image = props.diagnosis.visualization_base64 || props.diagnosis.heatmap_base64
  return image ? `data:image/jpeg;base64,${image}` : ''
})
const isDetection = computed(() => props.diagnosis.model_type === 'detection')
const visualizationTitle = computed(() => isDetection.value ? '病害检测框' : 'Grad-CAM 关注区域')

const controlSections = [
  { key: 'agricultural_control', title: '农业防治' },
  { key: 'chemical_control', title: '化学防治' },
  { key: 'precautions', title: '注意事项' },
]
</script>

<template>
  <section class="diagnosis-card" aria-label="病虫害识别结果">
    <div class="diagnosis-title">
      <span><ScanLine :size="16" />{{ demo ? '样例识别' : '初步识别' }}</span>
      <strong>{{ diagnosis.top3?.[0]?.name || diagnosis.suspect }}</strong>
    </div>
    <div v-if="diagnosis.top3?.length" class="leaf-results">
      <button v-if="visualization" type="button" class="heatmap" :title="`放大${visualizationTitle}`"
        :aria-label="`放大${visualizationTitle}`" @click="$emit('preview', visualization)">
        <img :src="visualization" :alt="`${visualizationTitle}叠图`" width="128" height="128" loading="lazy">
        <ZoomIn :size="18" />
      </button>
      <div class="ranking">
        <h3>{{ isDetection ? 'YOLOv8n · 检测置信度' : 'MobileNetV3 · Top-3' }}</h3>
        <ol>
          <li v-for="candidate in diagnosis.top3" :key="candidate.label">
            <span :title="candidate.label">{{ candidate.name }}</span>
            <strong>{{ (candidate.prob * 100).toFixed(1) }}%</strong>
            <div class="score" aria-hidden="true"><i :style="{ width: `${candidate.prob * 100}%` }"></i></div>
          </li>
        </ol>
        <small v-if="isDetection">显示各类别最高检测框的置信度，不代表患病概率。</small>
        <small v-else>分数仅在前三类内归一化，不能作为确诊概率。</small>
      </div>
    </div>
    <dl v-else class="diagnosis-metrics">
      <div><dt>照片发病程度</dt><dd>{{ diagnosis.severity }}</dd></div>
      <div>
        <dt>{{ demo ? '演示置信度' : '模型估计置信度' }}</dt>
        <dd>{{ diagnosis.confidence == null ? '无法估计' : `${Math.round(diagnosis.confidence * 100)}%` }}</dd>
      </div>
    </dl>
    <p class="diagnosis-evidence">{{ diagnosis.evidence }}</p>
    <div class="diagnosis-controls">
      <div v-for="section in controlSections" :key="section.key">
        <h3>{{ section.title }}</h3>
        <ul><li v-for="(line, index) in diagnosis[section.key]" :key="index">{{ line }}</li></ul>
        <a v-if="demo && section.key === 'chemical_control'"
          href="https://www.icama.cn/BasicdataSystem/pesticideRegistration/tagview.do?pdno=PD20080506"
          target="_blank" rel="noopener noreferrer" class="diagnosis-reference">查看农业农村部农药登记标签</a>
      </div>
    </div>
  </section>
</template>

<style scoped>
.diagnosis-card { margin-top: var(--space-3); border: 1px solid var(--border); border-radius: var(--r-md); overflow: hidden; background: var(--surface); }
.diagnosis-title { display: flex; align-items: center; flex-wrap: wrap; gap: 5px var(--space-4); padding: var(--space-3); background: var(--brand-soft); }
.diagnosis-title span { display: inline-flex; align-items: center; gap: 5px; color: var(--ink-2); font-size: var(--text-2xs); }
.diagnosis-title strong { color: var(--brand-ink); font-size: var(--text-md); }
.leaf-results { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); padding: var(--space-3) var(--space-3) var(--space-1); }
.heatmap { position: relative; width: min(128px, 100%); padding: 0; border: 0; border-radius: var(--r-sm); overflow: hidden; cursor: zoom-in; }
.heatmap img { display: block; width: 100%; height: auto; }
.heatmap svg { position: absolute; right: 4px; bottom: 4px; padding: 2px; background: var(--surface); color: var(--ink); border-radius: var(--r-xs); }
.ranking { flex: 1 1 195px; min-width: 0; color: var(--ink-2); font-size: var(--text-xs); }
.ranking h3 { font-size: var(--text-xs); color: var(--ink); }
.ranking ol { display: grid; gap: 5px; margin: 5px 0; padding: 0; list-style: none; }
.ranking li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 6px; font-variant-numeric: tabular-nums; }
.score { grid-column: 1 / -1; height: 4px; border-radius: 2px; background: var(--surface-sunken); overflow: hidden; }
.score i { display: block; height: 100%; background: var(--ink-4); }
.ranking li:first-child .score i { background: var(--brand); }
.ranking small { color: var(--ink-3); font-size: var(--text-2xs); }
.diagnosis-metrics { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-5); margin: 0; padding: var(--space-3) var(--space-3) var(--space-1); }
.diagnosis-metrics dt { color: var(--ink-3); font-size: var(--text-2xs); }
.diagnosis-metrics dd { margin: 1px 0 0; color: var(--ink); font-size: var(--text-md); font-weight: 700; }
.diagnosis-evidence { padding: 6px var(--space-3) var(--space-3); color: var(--ink-2); font-size: var(--text-xs); line-height: var(--leading-relaxed); }
.diagnosis-controls { display: grid; gap: var(--space-2); padding: var(--space-3); border-top: 1px solid var(--border); }
.diagnosis-controls h3 { color: var(--ink); font-size: var(--text-xs); }
.diagnosis-controls ul { margin: 3px 0 0; padding-left: 17px; color: var(--ink-2); font-size: var(--text-xs); line-height: var(--leading-relaxed); }
.diagnosis-controls li + li { margin-top: 3px; }
.diagnosis-reference { display: inline-block; margin-top: 4px; color: var(--brand); font-size: var(--text-2xs); text-decoration: underline; text-underline-offset: 2px; }
</style>
