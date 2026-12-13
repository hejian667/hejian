<script setup>
import { computed, ref, useId } from 'vue'
import { Bug, CalendarDays, Download, Droplets, Leaf, Sprout, Wheat } from '@lucide/vue'
import { sourceLabel } from '../data'

const props = defineProps({ record: { type: Object, required: true } })
const headingId = useId()
const selected = ref(0)
const plan = computed(() => props.record.planting_plan)
const stage = computed(() => plan.value.stages[selected.value])
const interval = computed(() => {
  const [first, last] = stage.value.irrigation.check_days
  return first === last ? first : `${first}–${last}`
})
</script>

<template>
  <section class="panel planting-plan" :aria-labelledby="headingId">
    <header class="plan-header">
      <span class="feature-icon"><Sprout :size="21" /></span>
      <div>
        <h3 :id="headingId">{{ plan.crop_name }}全周期种植方案</h3>
        <p>{{ plan.scope }} · {{ sourceLabel(record.source, record.device_id) }}</p>
      </div>
      <a :href="`/api/predictions/${record.id}/planting-plan.txt`" class="secondary-button plan-download" download>
        <Download :size="16" />导出方案 TXT
      </a>
    </header>

    <div class="planting-window">
      <CalendarDays :size="20" />
      <div>
        <h4>{{ plan.window.operation }}窗口</h4>
        <p><strong>{{ plan.window.period }}</strong></p>
        <p>{{ plan.window.conditions }}</p>
      </div>
    </div>

    <details class="plan-details">
      <summary>本次参数与管理调整</summary>
      <dl class="field-notes">
        <div v-for="note in plan.field_notes" :key="note.topic">
          <dt>{{ note.topic }}</dt>
          <dd>{{ note.text }}</dd>
        </div>
      </dl>
    </details>

    <div class="plan-stages">
      <div class="stage-select" role="group" aria-label="生长阶段">
        <button v-for="(item, index) in plan.stages" :key="item.name" type="button"
          :aria-pressed="selected === index" @click="selected = index">{{ item.name }}</button>
      </div>

      <div class="stage-body" aria-live="polite">
        <h4>{{ stage.name }} <span>{{ stage.timing }}</span></h4>
        <div class="stage-operations">
          <section>
            <h5><Leaf :size="16" />施肥安排</h5>
            <p v-if="stage.fertilizer.applications">
              <strong>本阶段 {{ stage.fertilizer.applications }} 次</strong>
              <span class="dose">
                单次 N {{ stage.fertilizer.per_application[0] }} /
                P₂O₅ {{ stage.fertilizer.per_application[1] }} /
                K₂O {{ stage.fertilizer.per_application[2] }} {{ plan.fertilizer_unit }}
              </span>
            </p>
            <p v-else><strong>本阶段 0 次常规施肥</strong></p>
            <p>{{ stage.fertilizer.instructions }}</p>
          </section>
          <section>
            <h5><Droplets :size="16" />灌溉周期</h5>
            <p><strong>每 {{ interval }} 天巡查</strong></p>
            <p>{{ stage.irrigation.instructions }}</p>
          </section>
          <section>
            <h5><Bug :size="16" />病虫害与预防</h5>
            <p><strong>{{ stage.risks.join('、') }}</strong></p>
            <p>{{ stage.prevention }}</p>
          </section>
        </div>
      </div>
    </div>

    <div class="harvest-note">
      <Wheat :size="20" />
      <div><h4>采收建议</h4><p>{{ plan.harvest }}</p></div>
    </div>

    <p class="plan-basis">{{ plan.application_basis }}</p>
    <details class="plan-details plan-references">
      <summary>参考资料 · {{ plan.knowledge_version }}</summary>
      <ul>
        <li v-for="reference in plan.references" :key="reference.url">
          <a :href="reference.url" target="_blank" rel="noopener noreferrer">{{ reference.title }}</a>
        </li>
      </ul>
    </details>
  </section>
</template>

<style scoped>
.planting-plan {
  display: grid;
  min-width: 0;
  gap: 14px;
  padding: clamp(14px, 1.8vw, 24px);
}
.plan-header { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 11px; }
.plan-header > div { flex: 1 1 240px; min-width: 0; }
.planting-plan .plan-header h3 { color: var(--heading); font-size: 19px; }
.plan-header p { margin-top: 4px; color: #4d6557; font-size: 12px; line-height: 1.5; }
.plan-download { white-space: nowrap; }
.planting-window, .harvest-note {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 8px;
  background: #eff6ea;
  color: var(--green-dark);
}
.harvest-note { background: #f7f4eb; color: #6a5428; }
.planting-plan h4, .planting-plan h5 { margin: 0; color: inherit; font-size: 14px; }
.planting-window p, .harvest-note p { margin-top: 4px; font-size: 13px; line-height: 1.6; }
.plan-details {
  padding: 9px 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  color: #3d5949;
  font-size: 12px;
}
.plan-details summary { cursor: pointer; font-weight: 690; }
.plan-details summary:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; }
.field-notes { display: grid; gap: 8px; margin: 11px 0 2px; }
.field-notes dt { font-weight: 700; }
.field-notes dd { margin: 2px 0 0; line-height: 1.64; }
.plan-stages { min-width: 0; border: 1px solid #dce8d9; border-radius: 9px; overflow: hidden; }
.stage-select { display: flex; flex-wrap: wrap; gap: 5px; padding: 7px; background: #f0f5ee; }
.stage-select button {
  flex: 1 1 auto;
  padding: 7px 10px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #365a47;
  font-size: 12px;
  font-weight: 670;
}
.stage-select button:hover { background: #e2eddf; }
.stage-select button[aria-pressed="true"] { background: var(--green-dark); color: white; }
.stage-select button:focus-visible { outline-offset: 1px; }
.stage-body { display: grid; gap: 9px; padding: 12px; color: var(--heading); }
.stage-body h4 { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 9px; font-size: 15px; }
.stage-body h4 span { color: #4f685a; font-size: 12px; font-weight: 500; }
.stage-operations { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.stage-operations > section { min-width: 0; padding: 10px; border-radius: 7px; background: #f4f7f3; }
.stage-operations h5 { display: flex; gap: 6px; align-items: center; font-size: 13px; }
.stage-operations p { margin-top: 5px; color: #435d4e; font-size: 12px; line-height: 1.65; }
.stage-operations strong { color: var(--heading); }
.dose { display: block; font-variant-numeric: tabular-nums; }
.plan-basis { color: #4d6557; font-size: 12px; line-height: 1.6; }
.plan-references ul { margin: 8px 0 2px; padding-inline-start: 19px; line-height: 1.75; }
.plan-references a { text-decoration: underline; text-underline-offset: 2px; }
@media (max-width: 680px) {
  .stage-operations { grid-template-columns: minmax(0, 1fr); }
}
</style>
