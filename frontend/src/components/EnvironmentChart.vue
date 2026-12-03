<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { LineChart } from 'echarts/charts'
import { AxisPointerComponent, GridComponent, TooltipComponent } from 'echarts/components'
import { use, init } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { minuteLabel, timeLabel } from '../data'

use([LineChart, AxisPointerComponent, GridComponent, TooltipComponent, CanvasRenderer])
const props = defineProps({
  readings: { type: Array, required: true },
  hours: { type: Number, required: true },
})
const element = ref()
const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
const series = [
  { key: 'temperature', name: '空气温度', unit: '°C', axis: 0, grid: 0, color: '#a95d32', line: 'solid' },
  { key: 'humidity', name: '空气湿度', unit: '%RH', axis: 1, grid: 0, color: '#367a92', line: 'dashed' },
  { key: 'ph', name: '土壤 pH', unit: '', axis: 2, grid: 1, color: '#805da1', line: 'solid' },
]
const label = computed(() => {
  const latest = props.readings.at(-1)
  if (!latest) return '温度、湿度和土壤 pH 时序图'
  return `温度、湿度和土壤 pH 时序图。最新读数 ${series.map(({ key, name, unit }) =>
    `${name} ${latest[key]}${unit ? ` ${unit}` : ''}`).join('，')}`
})
let chart
let observer

function draw() {
  const last = props.readings.at(-1)
  if (!chart || !last) return
  const end = Date.parse(last.sampled_at)
  const start = end - props.hours * 3600000
  const xAxis = {
    type: 'time',
    min: start,
    max: end,
    splitNumber: 5,
    axisTick: { show: false },
    axisLine: { lineStyle: { color: '#dfe8e0' } },
    axisLabel: { color: '#52695d', fontSize: 11, hideOverlap: true, formatter: minuteLabel },
    splitLine: { show: false },
  }
  const valueAxis = {
    type: 'value',
    scale: true,
    splitNumber: 3,
    axisLabel: { color: '#52695d', fontSize: 11 },
    splitLine: { lineStyle: { color: '#e5ede5', type: 'dashed' } },
  }

  // 温湿度共用时间轴，pH 使用下方独立量程，横向定位到同一时刻。
  chart.setOption({
    animation: !motion.matches,
    animationDuration: 430,
    animationDurationUpdate: 420,
    animationEasingUpdate: 'cubicOut',
    textStyle: { fontFamily: 'DM Sans Variable, Microsoft YaHei, sans-serif' },
    grid: [
      { top: 12, left: 42, right: 45, height: '48%', outerBoundsMode: 'none' },
      { top: '62%', left: 42, right: 45, bottom: 24, outerBoundsMode: 'none' },
    ],
    axisPointer: { link: [{ xAxisIndex: [0, 1] }], label: { show: false } },
    tooltip: {
      trigger: 'axis',
      confine: true,
      renderMode: 'richText',
      axisPointer: { type: 'line', lineStyle: { color: '#9ab0a1', type: 'dashed' } },
      backgroundColor: '#fff',
      borderColor: '#e4ede6',
      textStyle: { color: '#213f32', fontSize: 12 },
      formatter: (items) => {
        if (!items.length) return ''
        return [
          timeLabel(items[0].value[0]),
          ...items.map(({ seriesName, value, seriesIndex }) => {
            const unit = series[seriesIndex].unit
            return `${seriesName}  ${value[1]}${unit ? ` ${unit}` : ''}`
          }),
        ].join('\n')
      },
    },
    xAxis: [
      { ...xAxis, gridIndex: 0, axisLabel: { show: false } },
      { ...xAxis, gridIndex: 1 },
    ],
    yAxis: [
      {
        ...valueAxis,
        axisLabel: { ...valueAxis.axisLabel, color: series[0].color, formatter: '{value}°' },
      },
      {
        ...valueAxis,
        position: 'right',
        axisLabel: { ...valueAxis.axisLabel, color: series[1].color, formatter: '{value}%' },
        splitLine: { show: false },
      },
      {
        ...valueAxis,
        gridIndex: 1,
        minInterval: 0.01,
        splitNumber: 2,
        axisLabel: { ...valueAxis.axisLabel, color: series[2].color, formatter: (value) => value.toFixed(2) },
      },
    ],
    series: series.map(({ key, name, axis, grid, color, line }) => ({
      id: key,
      name,
      type: 'line',
      xAxisIndex: grid,
      yAxisIndex: axis,
      symbol: 'circle',
      symbolSize: (_value, { dataIndex }) => props.readings.length < 3 || dataIndex === props.readings.length - 1 ? 6 : 0,
      lineStyle: { color, width: 2, type: line },
      areaStyle: key === 'temperature' ? { color: 'rgba(224, 180, 136, .24)' } : undefined,
      itemStyle: { color },
      data: props.readings.map((reading) => [Date.parse(reading.sampled_at), reading[key]]),
    })),
  })
}

onMounted(() => {
  chart = init(element.value)
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(element.value)
  draw()
})
watch([() => props.readings, () => props.hours], draw)
onUnmounted(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<template>
  <div ref="element" class="environment-chart" role="img" :aria-label="label"></div>
</template>

