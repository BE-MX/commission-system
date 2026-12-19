<!--
<template>

-->
<!-- Batches that did not print. Never-printed batches re-queue in one tap; uncertain ones are answered
       one by one after a look at the printer, so a reprint can never duplicate labels by surprise. --><!--
  <div class="qr-collapse" :class="{ open }">
    <div class="qr-collapse-inner">
      <div class="qr-print-stack" role="alert">
        <div v-if="shownNotice" class="qr-banner is-warn qr-print-banner">
          <div class="qr-print-text">
            <b>{{ shownNotice.text }}</b>
            <span>{{ prints.retryError.value || shownNotice.hint }}</span>
          </div>
          <div class="qr-print-actions">
            <button type="button" class="qr-banner-btn" :disabled="busy" @click="prints.dismissSafe()">不用了</button>
            <button v-permission="'inventory:print'" type="button" class="qr-banner-btn solid" :disabled="busy" @click="prints.retrySafe()">
              {{ busy ? '正在重打…' : shownNotice.action }}
            </button>
          </div>
        </div>
        <div v-for="row in shownRows" :key="row.id" class="qr-banner is-warn qr-print-banner">
          <div class="qr-print-text">
            <b>{{ row.text }}</b>
            <span>{{ (!shownNotice && prints.retryError.value) || row.hint }}</span>
          </div>
          <div class="qr-print-actions">
            <button type="button" class="qr-banner-btn" :disabled="busy" @click="prints.dismissOne(row.id)">已出纸</button>
            <button v-permission="'inventory:print'" type="button" class="qr-banner-btn solid" :disabled="busy" @click="prints.retryUncertain(row.id)">
              没出纸，重打
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
-->

<script setup>

// import { computed, ref, watch } from 'vue'

// const props = defineProps({ prints: { type: Object, required: true } })

// const MAX_ROWS = 3
// const notice = computed(() => props.prints.problemNotice.value)
// const rows = computed(() => props.prints.uncertainRows.value.slice(0, MAX_ROWS))
// const open = computed(() => Boolean(notice.value) || rows.value.length > 0)
// const busy = computed(() => props.prints.retrying.value.size > 0)

// // Keep the last content while the bar collapses so it does not go blank mid-animation.
// const lastNotice = ref(null)
// const lastRows = ref([])
// watch([notice, rows], ([n, r]) => {
//   if (n || r.length) {
//     lastNotice.value = n
//     lastRows.value = r
//   }
// })
// const shownNotice = computed(() => (open.value ? notice.value : lastNotice.value))
// const shownRows = computed(() => (open.value ? rows.value : lastRows.value))
</script>
