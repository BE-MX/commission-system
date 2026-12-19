<template>
  <section v-if="rows.length || (ready && note.editable && note.delivery_no && !note.duplicate)" class="station-card local-arrival-review">
    <div class="section-heading">
      <h2>{{ rows.length ? '方舟到货收货' : '方舟本地收货' }}</h2>
      <button v-if="rows.length" type="button" class="station-link" :disabled="busy" @click="printArrival">打印到货单</button>
      <button v-else-if="!open" type="button" class="station-link" @click="start">确认收货批次</button>
    </div>
    <div v-if="rows.length" class="local-arrival-rows">
      <div v-for="row in rows" :key="row.line_id"><b>第 {{ row.line_no }} 行 · {{ row.batch_no }}</b><span>{{ row.received }}/{{ row.quantity }}{{ row.unit === 'gram' ? '克' : '件' }}</span></div>
      <router-link :to="{ path: '/inventory/scanner', query: { arrival: note.inbound_no, warehouse: note.local_warehouse_id } }">到扫码仓收货</router-link>
    </div>
    <form v-else-if="open" class="local-arrival-fields" @submit.prevent="confirm">
      <label>收货仓库<select v-model="warehouseId" required><option v-for="warehouse in warehouses" :key="warehouse.id" :value="warehouse.id">{{ warehouse.name }}</option></select></label>
      <p v-if="!draft.length">此单没有待核对的到货行。</p>
      <fieldset v-for="line in draft" :key="line.line_id">
        <legend>第 {{ line.line_no }} 行</legend>
        <label class="local-arrival-include"><input v-model="line.included" type="checkbox" />本行收货</label>
        <template v-if="line.included">
        <label>产品
          <input v-model="line.query" autocomplete="off" placeholder="搜索 SKU 编码或型号" @change="search(line)" />
        </label>
        <label>SKU
          <select v-model.number="line.sku_id" required>
            <option :value="null" disabled>选择产品规格</option>
            <option v-for="row in line.results" :key="row.sku_id" :value="row.sku_id">{{ row.product_name }} · {{ row.size }} · {{ row.color }} · {{ row.sku_code }}</option>
          </select>
        </label>
        <label>生产批次号<input v-model.trim="line.batch_no" maxlength="24" required /></label>
        <label>应收数量<input v-model.number="line.quantity" type="number" min="1" inputmode="numeric" required /></label>
        <label>关联生产明细 ID（选填）<input v-model.number="line.production_item_id" type="number" min="1" inputmode="numeric" /></label>
        </template>
      </fieldset>
      <button class="submit-button" type="submit" :disabled="busy || !draft.some(line => line.included)">{{ busy ? '正在确认…' : '确认并转待收货' }}</button>
    </form>
    <p v-if="error" class="station-error" role="alert">{{ error }}</p>
  </section>
</template>
<script setup>
import { ref, watch } from 'vue'
import { lotInventory } from '@/api/lotInventory'
import { factoryInboundApi } from '@/api/factoryInbound'
const props = defineProps({ note: { type: Object, required: true } })
const emit = defineEmits(['confirmed'])
const ready = ref(false), open = ref(false), busy = ref(false), error = ref('')
const rows = ref([]), warehouses = ref([]), warehouseId = ref(null), draft = ref([])
const failure = err => err?.response?.data?.detail || err?.message || '操作失败，请重试'
let loadSequence = 0
async function load() {
  const sequence = ++loadSequence
  if (props.note.local_warehouse_id) {
    try {
      const result = await factoryInboundApi.localReceipt(props.note.id)
      if (sequence === loadSequence) rows.value = result.data
    } catch (cause) { if (sequence === loadSequence) error.value = failure(cause) }
  } else if (props.note.editable) {
    try {
      const { data } = await lotInventory.station()
      if (sequence !== loadSequence) return
      warehouses.value = data.warehouses.filter(row => row.tracked)
      warehouseId.value = warehouses.value[0]?.id ?? null
      ready.value = data.phase === 'local_only' && warehouses.value.length > 0
    } catch { if (sequence === loadSequence) ready.value = false }
  }
}
function start() {
  draft.value = props.note.lines.filter(line => !line.batch_id && line.match_status !== 'skipped')
    .map(line => ({ line_id: line.id, line_no: line.line_no, sku_id: null, included: Boolean(line.selected), batch_no: line.values?.production_batch || '',
      quantity: Number(line.values?.quantity) || 1, production_item_id: null, query: '', results: [] }))
  open.value = true
}
async function search(line) {
  try {
    line.results = (await lotInventory.search(warehouseId.value, line.query)).data
    if (line.results.length === 1) line.sku_id = line.results[0].sku_id
  } catch (cause) { error.value = failure(cause) }
}
async function confirm() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const lines = draft.value.filter(line => line.included).map(({ line_id, sku_id, batch_no, quantity, production_item_id }) =>
      ({ line_id, sku_id, batch_no, quantity, production_item_id: production_item_id || null }))
    const result = await factoryInboundApi.confirmLocalReceipt(props.note.id, { version: props.note.version, warehouse_id: warehouseId.value, lines })
    rows.value = result.data
    open.value = false
    emit('confirmed')
  } catch (cause) { error.value = failure(cause) }
  finally { busy.value = false }
}
async function printArrival() {
  const win = window.open('', '_blank')
  if (!win) { error.value = '浏览器阻止了打印窗口，请允许弹出窗口后重试'; return }
  busy.value = true
  try {
    const { default: QRCode } = await import('qrcode')
    const document = win.document
    document.title = props.note.inbound_no
    const heading = document.createElement('h1')
    heading.textContent = `到货入库单 ${props.note.inbound_no}`
    document.body.append(heading)
    const style = document.createElement('style')
    style.textContent = 'body{font:16px system-ui}section{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid gray;break-inside:avoid}canvas{width:100px;height:100px}'
    document.head.append(style)
    for (const row of rows.value) {
      const entry = document.createElement('section'), canvas = document.createElement('canvas'), label = document.createElement('p')
      label.textContent = `第 ${row.line_no} 行 · ${row.sku_code} · ${row.batch_no} · 应收 ${row.quantity}`
      await QRCode.toCanvas(canvas, row.code, { width: 120 })
      entry.append(label, canvas)
      document.body.append(entry)
    }
    win.opener = null
    win.focus()
    win.print()
  } catch (cause) { win.close(); error.value = failure(cause) }
  finally { busy.value = false }
}
watch(() => [props.note.id, props.note.local_warehouse_id], load, { immediate: true })
</script>
<style scoped>
.local-arrival-fields, .local-arrival-fields label, .local-arrival-fields fieldset, .local-arrival-rows { display: grid; gap: 8px; }
.local-arrival-fields fieldset { border: 1px solid var(--border-color); border-radius: 8px; }
.local-arrival-fields input, .local-arrival-fields select { min-height: 42px; padding: 6px; border: 1px solid var(--border-color); border-radius: 8px; font: inherit; }
.local-arrival-fields label.local-arrival-include { display: flex; align-items: center; }
.local-arrival-rows > div { display: flex; gap: 8px; justify-content: space-between; }
</style>
