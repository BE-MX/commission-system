<template>
  <div class="shipping-calculator">
    <p v-if="loading" class="calculator-state" role="status">正在加载运费计算工具…</p>
    <div v-else-if="error" class="calculator-state" role="alert">
      <p>运费计算工具加载失败，请重试。</p>
      <el-button @click="load">重试</el-button>
    </div>
    <iframe v-else :srcdoc="documentHtml" title="运费计算工具"
      sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { getShippingCalculatorBundle } from '@/api/shippingCalculator'
import { buildCalculatorDocument } from './shippingCalculatorDocument'

const documentHtml = ref('')
const loading = ref(true)
const error = ref(false)

async function load() {
  loading.value = true
  error.value = false
  try {
    documentHtml.value = buildCalculatorDocument(await getShippingCalculatorBundle())
  } catch (failure) {
    error.value = true
    console.warn('运费计算工具加载失败', failure?.message)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
div.shipping-calculator {
  --calculator-inline-inset: 28px;
  height: calc(100dvh - var(--navigation-chrome-height));
  min-height: 360px;
  width: calc(100% + 2 * var(--calculator-inline-inset));
  max-width: none;
  margin: -24px calc(-1 * var(--calculator-inline-inset));
  background: var(--page-bg);
}

.shipping-calculator iframe {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
  color-scheme: light dark;
}

.calculator-state {
  display: grid;
  justify-items: center;
  align-content: center;
  height: 100%;
  gap: 12px;
  color: var(--text-secondary);
}

@media (max-width: 640px) {
  div.shipping-calculator {
    --calculator-inline-inset: 10px;
    margin-block: -12px;
  }
}
</style>
