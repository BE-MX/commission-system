<template>
  <div class="shipping-calculator">
    <div v-if="!ready" class="calculator-state">
      <p v-if="timedOut" role="alert">暂时无法打开运费计算工具，请检查网络后再试。</p>
      <p v-else role="status">正在加载运费计算工具…</p>
      <a class="calculator-link" :href="SHIPPING_CALCULATOR_URL" target="_blank" rel="noopener noreferrer">在新窗口打开</a>
    </div>
    <iframe ref="frame" :src="SHIPPING_CALCULATOR_URL" :class="{ 'is-loading': !ready }" title="运费计算工具"
      referrerpolicy="origin" sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox" />
  </div>
</template>

<script setup>
import { onBeforeMount, onBeforeUnmount, ref } from 'vue'
import { isShippingCalculatorReady, SHIPPING_CALCULATOR_URL } from './shippingCalculatorFrame'

const frame = ref(null)
const ready = ref(false)
const timedOut = ref(false)
let loadTimer

function handleFrameMessage(event) {
  if (!isShippingCalculatorReady(event, frame.value?.contentWindow)) return
  clearTimeout(loadTimer)
  ready.value = true
}

// Cross-origin iframe load events also fire for browser error pages.
onBeforeMount(() => {
  window.addEventListener('message', handleFrameMessage)
  loadTimer = setTimeout(() => { timedOut.value = true }, 8000)
})
onBeforeUnmount(() => {
  clearTimeout(loadTimer)
  window.removeEventListener('message', handleFrameMessage)
})
</script>

<style scoped>
div.shipping-calculator {
  --calculator-inline-inset: 28px;
  position: relative;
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

.shipping-calculator iframe.is-loading { visibility: hidden; }

.calculator-state {
  position: absolute;
  inset: 0;
  display: grid;
  justify-items: center;
  align-content: center;
  height: 100%;
  gap: 12px;
  padding-inline: 16px;
  text-align: center;
  color: var(--text-secondary);
}

.calculator-link { color: var(--el-color-primary); }

@media (max-width: 640px) {
  div.shipping-calculator {
    --calculator-inline-inset: 10px;
    margin-block: -12px;
  }
}
</style>
