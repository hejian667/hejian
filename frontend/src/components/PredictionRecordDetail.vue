<script setup>
import { computed } from 'vue'
import { Radar } from '@lucide/vue'
import { cropName, dateLabel, manualPredictionMetrics } from '../data'
import ParameterRadar from './ParameterRadar.vue'
import PlantingPlan from './PlantingPlan.vue'
import PredictionResult from './PredictionResult.vue'

const props = defineProps({ record: { type: Object, required: true } })
const number = new Intl.NumberFormat('zh-CN', { maximumSignificantDigits: 16 })
const values = computed(() => ({ ...props.record.features, pesticide_kg_ha: props.record.pesticide_kg_ha }))
const fields = computed(() => manualPredictionMetrics.filter(({ key }) => values.value[key] != null))
// 硬件估产快照可能附带 pH，雷达图仅显示实际参与估产的参数。
const radarFields = computed(() => fields.value.filter(({ key }) => props.record.kind !== 'yield' || key !== 'ph'))
const inputCrop = computed(() => props.record.input_crop ?? (props.record.kind === 'yield' ? props.record.yield_crop : null))
</script>

<template>
  <div class="record-detail-layout">
    <div>
      <section class="record-result" aria-labelledby="record-result-title">
        <h3 id="record-result-title">预测结果</h3>
        <PredictionResult :result="record" />
      </section>
      <section class="record-input" aria-labelledby="record-input-title">
        <div class="record-input-heading">
          <h3 id="record-input-title">输入快照</h3>
          <span v-if="record.sampled_at">采样于 {{ dateLabel(record.sampled_at) }}</span>
        </div>
        <dl class="preview-readings">
          <div v-if="record.plot_name"><dt>所属地块</dt><dd>{{ record.plot_name }}</dd></div>
          <div v-if="inputCrop"><dt>作物种类</dt><dd>{{ cropName(inputCrop) }}</dd></div>
          <div v-for="field in fields" :key="field.key">
            <dt>{{ field.label }}<template v-if="record.kind === 'yield' && field.key === 'ph'">（采样）</template></dt>
            <dd>{{ number.format(values[field.key]) }} <small v-if="field.unit">{{ field.unit }}</small></dd>
          </div>
        </dl>
      </section>
    </div>

    <figure class="record-radar" aria-labelledby="record-radar-title">
      <div class="section-title"><Radar :size="17" /><h3 id="record-radar-title">参数雷达图</h3></div>
      <ParameterRadar :fields="radarFields" :values="values" />
      <figcaption>各轴独立缩放，标签显示当时的输入值和单位。</figcaption>
    </figure>
    <PlantingPlan v-if="record.planting_plan" :key="record.id" :record="record" class="record-plan" />
  </div>
</template>

<style scoped>
.record-detail-layout { display: grid; grid-template-columns: minmax(0, 1.16fr) minmax(0, 1fr); align-items: start; gap: 16px; }
.record-detail-layout h3 { color: var(--heading); font-size: 14px; }
.record-result > h3 { margin-bottom: 11px; }
.record-input { margin-top: 18px; }
.record-input-heading { display: flex; flex-wrap: wrap; align-items: baseline; gap: 5px 10px; }
.record-input-heading > span, .record-radar figcaption { color: #576d60; font-size: 11px; }
.preview-readings { margin: 10px 0 0; }
.preview-readings dd { min-width: 0; margin: 0; color: #254637; font-size: 14px; font-weight: 680; line-height: 1.3; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.record-radar { min-width: 0; margin: 0; padding: 14px 12px 13px; border: 1px solid #e3ebe2; border-radius: 10px; background: #fbfcfa; }
.record-radar figcaption { text-align: center; line-height: 1.5; }
.record-plan { grid-column: 1 / -1; }
@media (max-width: 690px) {
  .record-detail-layout { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 370px) {
  .preview-readings { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
