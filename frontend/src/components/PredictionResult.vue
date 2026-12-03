<script setup>
import { Leaf, Sprout, Wheat } from '@lucide/vue'
import { cropName, yieldPerMu } from '../data'

defineProps({ result: { type: Object, required: true } })
</script>

<template>
  <div class="result-content">
    <div v-if="result.yield_kg_ha != null" class="yield-box">
      <span class="yield-icon"><Wheat :size="21" /></span>
      <div>
        <span>预测产量 · {{ cropName(result.yield_crop) }}</span>
        <div class="yield-number"><strong>{{ yieldPerMu(result.yield_kg_ha) }}</strong><small>kg/亩</small></div>
        <small class="subtle">{{ result.yield_kg_ha.toLocaleString('zh-CN') }} kg/公顷</small>
      </div>
    </div>
    <template v-if="result.recommendations.length">
      <div class="section-title result-subheading"><Leaf :size="16" /><h3>推荐作物</h3></div>
      <div class="crop-rankings">
        <div v-for="item in result.recommendations" :key="item.crop" class="crop-ranking">
          <Sprout :size="15" /><strong>{{ cropName(item.crop) }}</strong>
          <div class="crop-track" :aria-label="`随机森林分类得分 ${Math.round(item.score * 100)}%`">
            <span :style="{ width: `${item.score * 100}%` }"></span>
          </div>
          <span>{{ (item.score * 100).toFixed(1) }}%</span>
        </div>
      </div>
    </template>
    <p class="result-note" v-if="result.kind !== 'recommendation' && result.yield_kg_ha == null">
      {{ result.pesticide_kg_ha == null ? '填写农药用量并选择支持的作物后可估算产量。' : '可在预测表单中选择支持的作物来估算产量。' }}
    </p>
    <section v-if="result.optimization_advice?.length" class="optimization-advice" aria-labelledby="advice-title">
      <div class="section-title result-subheading"><Leaf :size="16" /><h3 id="advice-title">种植优化建议</h3></div>
      <ul>
        <li v-for="(item, index) in result.optimization_advice" :key="index">{{ item }}</li>
      </ul>
    </section>
    <p class="result-note">
      <span v-if="result.recommendations.length">
        {{ { kaggle: '作物推荐基于 Kaggle 数据', synthetic: '作物推荐基于合成样本', csv: '作物推荐基于配置的 CSV' }[result.model_data] }} · {{ result.model_version }}
      </span>
      <span v-if="result.yield_model_version">
        {{ result.yield_model_data === 'synthetic' ? '产量基于合成样本' : '产量基于配置的 CSV' }} · {{ result.yield_model_version }}
      </span>
      <span v-if="result.yield_r2_cv != null">产量模型五折均值 · R² {{ result.yield_r2_cv.toFixed(4) }} · RMSE {{ result.yield_rmse_cv_kg_ha.toLocaleString('zh-CN') }} kg/ha</span>
    </p>
  </div>
</template>

