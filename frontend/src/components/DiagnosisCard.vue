<script setup>
import { ScanLine } from '@lucide/vue'

defineProps({
  diagnosis: { type: Object, required: true },
  demo: Boolean,
})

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
      <strong>{{ diagnosis.suspect }}</strong>
    </div>
    <dl class="diagnosis-metrics">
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
.diagnosis-card { margin-top: 11px; border: 1px solid #d9e6d8; border-radius: 10px; overflow: hidden; background: #fff; }
.diagnosis-title { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 14px; padding: 11px 13px; background: #e9f2e8; }
.diagnosis-title span { display: inline-flex; align-items: center; gap: 5px; color: #4b6c55; font-size: 11px; }
.diagnosis-title strong { color: #244b35; font-size: 15px; }
.diagnosis-metrics { display: flex; flex-wrap: wrap; gap: 9px 21px; margin: 0; padding: 10px 13px 4px; }
.diagnosis-metrics dt { font-size: 11px; color: var(--muted); }
.diagnosis-metrics dd { margin: 1px 0 0; color: var(--heading); font-size: 14px; font-weight: 750; }
.diagnosis-evidence { padding: 6px 13px 11px; color: #435f4e; font-size: 12px; line-height: 1.7; }
.diagnosis-controls { display: grid; gap: 9px; padding: 10px 13px 13px; border-top: 1px solid var(--line); }
.diagnosis-controls h3 { color: var(--heading); font-size: 12px; }
.diagnosis-controls ul { margin: 3px 0 0; padding-left: 17px; color: #496154; font-size: 12px; line-height: 1.65; }
.diagnosis-controls li + li { margin-top: 3px; }
.diagnosis-reference { display: inline-block; margin-top: 4px; color: #356b4c; text-decoration: underline; text-underline-offset: 2px; font-size: 11px; }
</style>
