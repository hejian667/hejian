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
  gap: var(--space-4);
  padding: clamp(14px, 1.8vw, 24px);
}
.plan-header { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2) var(--space-3); }
.plan-header > div { flex: 1 1 240px; min-width: 0; }
.planting-plan .plan-header h3 { color: var(--ink); font-size: var(--text-xl); }
.plan-header p { margin-top: 4px; color: var(--ink-3); font-size: var(--text-xs); line-height: var(--leading-normal); }
.plan-download { white-space: nowrap; }
.planting-window, .harvest-note {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--r-md);
  background: var(--brand-soft);
  color: var(--brand-ink);
}
.harvest-note { background: #f8f4e9; color: #6a5428; }
.planting-plan h4, .planting-plan h5 { margin: 0; color: inherit; font-size: var(--text-md); }
.planting-window p, .harvest-note p { margin-top: 4px; font-size: var(--text-sm); line-height: var(--leading-relaxed); }
.plan-details {
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  color: var(--ink-2);
  font-size: var(--text-xs);
}
.plan-details summary { cursor: pointer; font-weight: 700; }
.field-notes { display: grid; gap: var(--space-2); margin: var(--space-3) 0 var(--space-1); }
.field-notes dt { font-weight: 700; }
.field-notes dd { margin: 2px 0 0; line-height: var(--leading-relaxed); }
.plan-stages { min-width: 0; border: 1px solid var(--border); border-radius: var(--r-md); overflow: hidden; }
.stage-select { display: flex; flex-wrap: wrap; gap: 4px; padding: 6px; background: var(--surface-sunken); }
.stage-select button {
  flex: 1 1 auto;
  min-height: var(--control-h-sm);
  padding: 0 var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--r-xs);
  background: transparent;
  color: var(--brand-ink);
  font-size: var(--text-xs);
  font-weight: 700;
  transition: background var(--transition), color var(--transition);
}
.stage-select button:hover { background: #dfeadd; }
.stage-select button[aria-pressed="true"] { background: var(--brand); color: var(--on-brand); }
.stage-select button:focus-visible { outline-offset: 1px; }
.stage-body { display: grid; gap: var(--space-3); padding: var(--space-4); color: var(--ink); }
.stage-body h4 { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px var(--space-2); font-size: var(--text-lg); }
.stage-body h4 span { color: var(--ink-3); font-size: var(--text-xs); font-weight: 500; }
.stage-operations { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2); }
.stage-operations > section { min-width: 0; padding: var(--space-3); border-radius: var(--r-sm); background: var(--surface-muted); }
.stage-operations h5 { display: flex; gap: 6px; align-items: center; font-size: var(--text-sm); }
.stage-operations p { margin-top: 5px; color: var(--ink-2); font-size: var(--text-xs); line-height: var(--leading-relaxed); }
.stage-operations strong { color: var(--ink); }
.dose { display: block; font-variant-numeric: tabular-nums; }
.plan-basis { color: var(--ink-3); font-size: var(--text-xs); line-height: var(--leading-relaxed); }
.plan-references ul { margin: var(--space-2) 0 var(--space-1); padding-inline-start: 19px; line-height: 1.75; }
.plan-references a { color: var(--brand); text-decoration: underline; text-underline-offset: 2px; }
@media (max-width: 680px) {
  .stage-operations { grid-template-columns: minmax(0, 1fr); }
  .stage-body { padding: var(--space-3); }
}
</style>
