<!--
<template>
  <section v-if="gate.open" class="qr-gate" :class="'state-' + gate.state" aria-label="门口核验屏">
    <div class="qr-gate-top">
      <span class="qr-pill-tag">门口核验模式</span>
      <button type="button" class="qr-gate-btn" @click="gate.open = false">退出门禁屏</button>
    </div>
    <div class="qr-gate-center">
      <div class="qr-gate-circle">
        <svg v-if="gate.state === 'ok'" width="54" height="54" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round">
          <path class="qr-svg-draw" d="M5 13l4.2 4.2L19 7.5" />
        </svg>
        <svg v-else-if="gate.state === 'bad'" width="54" height="54" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round">
          <path class="qr-svg-draw" d="M7 7l10 10M17 7 7 17" />
        </svg>
        <svg v-else width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="M4 7V5a1 1 0 0 1 1-1h2M17 4h2a1 1 0 0 1 1 1v2M20 17v2a1 1 0 0 1-1 1h-2M7 20H5a1 1 0 0 1-1-1v-2" />
          <path d="M7 12h10" />
        </svg>
      </div>
      <div class="qr-gate-big">{{ gate.title }}</div>
      <div class="qr-gate-detail">{{ gate.detail }}</div>
    </div>
  </section>
</template>
-->

<script setup>

// defineProps({
//   gate: { type: Object, required: true },
// })
</script>
