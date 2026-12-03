<script setup>
import { ArrowRight } from '@lucide/vue'
import PredictionHistory from '../components/PredictionHistory.vue'
</script>

<template>
  <div>
    <div class="page-heading secondary-heading">
      <h1>预测记录</h1>
      <RouterLink to="/predict" class="primary-button">新建预测<ArrowRight :size="16" /></RouterLink>
    </div>
    <PredictionHistory follow-plot />
  </div>
</template>
