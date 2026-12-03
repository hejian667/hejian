<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RadarChart } from 'echarts/charts'
import { RadarComponent, TooltipComponent } from 'echarts/components'
import { init, use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'

use([RadarChart, RadarComponent, TooltipComponent, CanvasRenderer])

const props = defineProps({
  fields: { type: Array, required: true },
  values: { type: Object, default: null },
  sharedMax: { type: Number, default: null },
  title: { type: String, default: '参数雷达图' },
  animate: { type: Boolean, default: false },
})
const element = ref()
const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
const references = {
  temperature: ['温度', 85], humidity: ['湿度', 100], ph: ['pH', 14],
  nitrogen: ['土壤氮', 200], phosphorus: ['土壤磷', 120], potassium: ['土壤钾', 260],
  rainfall: ['降雨量', 1200], pesticide_kg_ha: ['用药量', 1],
}
const number = new Intl.NumberFormat('zh-CN', { maximumSignificantDigits: 6 })
const axes = computed(() => props.fields.map((field) => {
  const [shortName, referenceMax] = references[field.key]
  const name = props.sharedMax && field.symbol ? `${field.symbol} ${shortName}` : shortName
  const value = props.values?.[field.key]
  const min = field.range[0]
  const max = props.sharedMax ?? Math.max(referenceMax, value ?? min)
  const unit = field.unit ? ` ${field.unit}` : ''
  return { name, label: field.label, value, min, max, unit }
}))
const summary = computed(() => props.values
  ? `${props.title}。${axes.value.map(({ label, value, unit }) => `${label} ${number.format(value)}${unit}`).join('，')}`
  : `${props.title}，等待数据`)

let chart
let observer

function render() {
  if (!chart) return
  const names = new Map(axes.value.map((axis) => [axis.name, axis]))
  const { clientWidth, clientHeight } = element.value
  // 三轴图为两侧标签留出宽度，确保窄屏也能读到养分名称和数值。
  const sharedRadius = Math.max(24, Math.min(clientHeight * 0.37, (clientWidth - 124) / Math.sqrt(3)))
  // 不同单位先映射至 0–100，再绘图。标签与提示均保留原始单位。
  const normalized = axes.value.map(({ value, min, max }) => 100 * (((value ?? min) - min) / (max - min)))
  chart.setOption({
    animation: props.animate && !motion.matches,
    animationDuration: 430,
    animationDurationUpdate: 420,
    animationEasingUpdate: 'cubicOut',
    textStyle: { fontFamily: 'DM Sans Variable, Microsoft YaHei, sans-serif' },
    tooltip: {
      show: Boolean(props.values),
      trigger: 'item',
      renderMode: 'richText',
      confine: true,
      formatter: () => axes.value.map(({ name, value, min, max, unit }) =>
        `${name}  ${number.format(value)}${unit}（${number.format(min)}–${number.format(max)}）`,
      ).join('\n'),
    },
    radar: {
      center: ['50%', props.sharedMax ? '55%' : '51%'],
      radius: props.sharedMax ? sharedRadius : (clientWidth < 375 ? '51%' : '65%'),
      splitNumber: 4,
      nameGap: 9,
      indicator: axes.value.map(({ name }) => ({ name, min: 0, max: 100 })),
      axisLine: { lineStyle: { color: '#d9e6da' } },
      splitLine: { lineStyle: { color: '#d9e6da' } },
      splitArea: { areaStyle: { color: ['#f5f8f3', '#fcfdfb'] } },
      axisName: {
        formatter: (name) => {
          const axis = names.get(name)
          return axis.value == null ? `{label|${name}}` : `{label|${name}}\n{value|${number.format(axis.value)}${axis.unit}}`
        },
        rich: {
          label: { color: '#345342', fontSize: 12, fontWeight: 650, lineHeight: 18, align: 'center' },
          value: { color: '#526e5d', fontSize: 11, lineHeight: 15, align: 'center' },
        },
      },
    },
    series: [{
      type: 'radar',
      symbolSize: 6,
      lineStyle: { color: '#307351', width: 2 },
      itemStyle: { color: '#307351' },
      areaStyle: { color: 'rgba(72, 141, 93, 0.27)' },
      data: props.values ? [{ value: normalized }] : [],
    }],
  })
}

onMounted(() => {
  chart = init(element.value)
  observer = new ResizeObserver(() => {
    chart.resize()
    render()
  })
  observer.observe(element.value)
  render()
})
watch(axes, render)
onUnmounted(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<template>
  <div ref="element" class="parameter-radar" role="img" :aria-label="summary"></div>
</template>

<style scoped>
.parameter-radar { width: 100%; height: var(--radar-height, clamp(248px, 24vw, 316px)); }
</style>
