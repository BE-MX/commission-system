<template>
  <dialog ref="dialog" class="station-lot-dialog" @cancel.prevent="close">
    <div class="station-lot-content">
      <div class="section-heading"><h2>扫码出库</h2><button type="button" class="station-link" :disabled="busy" @click="close">关闭</button></div>
      <StationScanner v-if="camera" @decoded="scanned" @cancel="camera = false" />
      <form v-if="!target" @submit.prevent="scanned(code)">
        <label>批次标签<input v-model.trim="code" autocomplete="off" placeholder="扫描或输入标签码" required /></label>
        <button class="station-secondary" type="button" :disabled="busy || camera" @click="camera = true">打开摄像头</button>
        <button class="submit-button" type="submit" :disabled="busy || !code">查找批次</button>
      </form>
      <form v-else @submit.prevent="confirm">
        <p><b>{{ target.product_name }}</b> · {{ target.batch_no }}</p>
        <p>本行还需 {{ target.remaining }}{{ unit }} · 本批次可出 {{ target.available }}{{ unit }}</p>
        <label>本次出库数量（{{ unit }}）<input v-model.number="quantity" type="number" inputmode="numeric" :readonly="!!intent" :min="1" :max="target.maximum" required /></label>
        <small>最多 {{ target.maximum }}{{ unit }}</small>
        <button class="submit-button" type="submit" :disabled="busy">{{ busy ? '正在处理…' : intent ? '重试上次提交' : `确认出库 ${quantity || 0}${unit}` }}</button>
      </form>
      <p v-if="error" class="station-error" role="alert">{{ error }}</p>
    </div>
  </dialog>
</template>
<script setup>
import { computed, onMounted, ref } from 'vue'
import { stationApi } from '@/api/shippingStation'
import { newRequestKey } from '@/utils/requestKey'
import { useLotScan } from '@/views/lot_inventory/useLotScan'
import StationScanner from './StationScanner.vue'
const props = defineProps({ sessionId: String, itemId: Number, initialCode: String })
const emit = defineEmits(['close', 'picked'])
const dialog = ref(null), camera = ref(!props.initialCode), code = ref(''), error = ref('')
const target = ref(null), quantity = ref(0), busy = ref(false)
const unit = computed(() => target.value?.unit === 'gram' ? '克' : '件')
const intent = ref(null)
function close() {
  if (busy.value) return
  if (intent.value) {
    error.value = '上次扫码出库结果未确认，请重试上次提交'
    return
  }
  emit('close')
}
const message = err => err?.response?.data?.detail?.message || err?.message || '扫码出库失败'
async function scanned(raw) {
  if (!raw || busy.value || intent.value) return
  camera.value = false
  busy.value = true
  error.value = ''
  try {
    code.value = raw
    const { data } = await stationApi.previewLot(props.sessionId, { code: raw, item_id: props.itemId })
    target.value = data
    quantity.value = data.maximum
  } catch (cause) { target.value = null; error.value = message(cause) }
  finally { busy.value = false }
}
async function confirm() {
  if (busy.value) return
  intent.value ||= { request_id: newRequestKey(), code: code.value, invoice_item_id: target.value.invoice_item_id, quantity: quantity.value }
  busy.value = true
  error.value = ''
  try {
    const { data } = await stationApi.confirmLot(props.sessionId, intent.value)
    emit('picked', data)
  } catch (cause) {
    const status = cause.response?.status
    if (status >= 400 && status < 500) { intent.value = null; target.value = null }
    error.value = intent.value ? '结果未确认，再次确认将重试原请求' : message(cause)
  } finally { busy.value = false }
}
useLotScan(scanned)
onMounted(() => { dialog.value.showModal(); if (props.initialCode) void scanned(props.initialCode) })
</script>
<style scoped>
.station-lot-dialog { width: min(480px, calc(100% - 20px)); padding: 0; border: 1px solid var(--border-color); border-radius: 16px; color: var(--text-primary); background: var(--card-bg); }
.station-lot-dialog::backdrop { background: rgb(0 0 0 / 40%); }
.station-lot-content, form, label { display: grid; gap: 10px; }
.station-lot-content { padding: 16px; }
input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid var(--border-color); border-radius: 8px; }
</style>
