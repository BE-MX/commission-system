<template>
  <p v-if="!canWrite" class="lot-notice">按单拣货需要库存操作权限，请联系管理员。</p>
  <div v-else class="outbound">
    <div v-if="order" class="lot-section-head">
      <div><h2>{{ order.outbound_no }}</h2><span>已拣齐 {{ done }} / {{ rows.length }} 行</span></div>
      <button class="lot-link" type="button" :disabled="locked" @click="changeOrder">换单</button>
    </div>
    <StationScanner v-if="camera" @decoded="decoded" @cancel="camera = false" />
    <div v-else-if="complete" class="lot-feedback" role="status">
      <CircleCheckFilled /><strong>本单已拣齐</strong><span>正式发货后扣减库存</span>
      <button class="lot-primary" type="button" :disabled="locked" @click="changeOrder">下一单</button>
    </div>
    <div v-else class="lot-scan" :aria-busy="busy">
      <img class="lot-parcel" src="/lot-icons/scan.svg" alt="" />
      <div>
        <h1>{{ selectedLine ? '扫第 ' + selectedNumber + ' 行批次标签' : order ? '扫产品批次标签' : '扫出库单二维码' }}</h1>
        <p>{{ order ? '核对数量后登记拣货，正式发货后扣库存' : '请扫方舟出库单右上角，再扫产品标签' }}</p>
      </div>
      <button class="lot-primary" type="button" :disabled="locked" @click="camera = true"><Camera />摄像头扫码</button>
    </div>
    <div v-if="!target && error" class="lot-feedback lot-feedback-error" role="alert">
      {{ error }}<button v-if="intent" type="button" :disabled="busy" @click="submit()">重试原请求</button>
    </div>
    <div v-if="message || last" class="lot-feedback" role="status">
      <span>{{ message || ('上次登记 ' + last.label) }}</span>
      <button v-if="last" class="lot-link" type="button" :disabled="locked" @click="submit(true)">撤销本次</button>
    </div>
    <p v-if="syncError" role="alert">{{ syncError }}</p>
    <details v-if="order?.my_picks?.length" class="my-picks">
      <summary>我的拣货记录（{{ order.my_picks.length }}）</summary>
      <div v-for="pick in registrations" :key="pick.pick_id" class="lot-section-head">
        <span>第 {{ pick.line.number }} 行 · {{ pick.line.model || pick.line.product_name }} · {{ specs(pick.line) }}
          <b>批次 {{ pick.batch_no }} · {{ pick.quantity }}{{ pick.line.unit === 'gram' ? '克' : '件' }}</b>
        </span>
        <button type="button" class="lot-link" :disabled="locked" @click="submit(true, pick.pick_id)">撤销</button>
      </div>
    </details>
    <div v-if="order" class="pick-list">
      <div class="pick-line pick-header"><span>产品规格</span><span>应出</span><span>已拣</span><span>待拣</span></div>
      <div v-for="row in rows" :key="row.invoice_item_id" class="pick-line" :class="{ finished: !row.remaining }">
        <div><strong>{{ row.number }}. {{ row.model || row.product_name }}</strong>
          <small>{{ specs(row) }} · {{ row.unit === 'gram' ? '克' : '件' }}</small>
          <button v-if="duplicateSkus.has(row.sku_id) && (row.remaining || selectedLine === row.invoice_item_id)"
            class="lot-link" type="button" :disabled="locked" :aria-pressed="selectedLine === row.invoice_item_id"
            @click="selectedLine = selectedLine === row.invoice_item_id ? null : row.invoice_item_id">
            {{ selectedLine === row.invoice_item_id ? '取消指定' : '指定此行' }}
          </button>
        </div>
        <span>{{ row.ordered }}</span><span>{{ row.picked }}</span>
        <b v-if="row.remaining">{{ row.remaining }}</b><b v-else aria-label="待拣 0">已齐</b>
      </div>
    </div>
    <dialog v-if="target" ref="dialog" class="lot-sheet lot-sheet-instant" @cancel.prevent="dismiss">
      <form class="lot-sheet-body" @submit.prevent="submit()">
        <div class="lot-section-head">
          <h2>确认拣货</h2>
          <button type="button" class="lot-link" :disabled="busy || !!intent" @click="dismiss">取消</button>
        </div>
        <div class="lot-stock">
          <span>出库单 {{ order.outbound_no }} · 第 {{ line.number }} 行</span>
          <strong>{{ line.model || target.product_name }}</strong>
          <span>{{ specs(line) }}</span><span>批次 {{ target.batch_no }}</span>
          <dl><div><dt>本行待拣</dt><dd>{{ target.remaining }}</dd></div>
            <div><dt>批次可出</dt><dd>{{ target.available }}</dd></div>
            <div><dt>本次最多</dt><dd>{{ target.maximum }}</dd></div></dl>
        </div>
        <label>本次拣货数量（{{ unit }}）
          <input ref="amount" v-model.number="quantity" class="lot-number" type="number" inputmode="numeric"
            required min="1" :max="target.maximum" :readonly="busy || !!intent" />
        </label>
        <div v-if="error" class="lot-feedback lot-feedback-error" role="alert">{{ error }}</div>
        <button class="lot-primary" type="submit" :disabled="busy">
          {{ busy ? '正在登记…' : intent ? '重试原请求' : '确认拣货 ' + quantity + unit }}
        </button>
      </form>
    </dialog>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { Camera, CircleCheckFilled } from '@element-plus/icons-vue'
import StationScanner from '@/views/shipping/components/StationScanner.vue'
import { useLotScan } from './useLotScan'
import { useOutboundPick } from './useOutboundPick'
import { specs } from './lotSpecs'

const props = defineProps({ warehouseId: Number, canWrite: Boolean })
const emit = defineEmits(['locked', 'tone', 'changed'])
const camera = ref(false), dialog = ref(null), amount = ref(null)
const { order, target, quantity, last, selectedLine, busy, intent, message, error, syncError, rows, done, complete,
  clear, dismiss, scan, submit } = useOutboundPick(props, emit)
const byId = computed(() => new Map(rows.value.map(row => [row.invoice_item_id, row])))
const line = computed(() => byId.value.get(target.value?.invoice_item_id) || {})
const selectedNumber = computed(() => byId.value.get(selectedLine.value)?.number)
const duplicateSkus = computed(() => {
  const seen = new Set(), duplicates = new Set()
  for (const row of rows.value) {
    if (seen.has(row.sku_id)) duplicates.add(row.sku_id)
    seen.add(row.sku_id)
  }
  return duplicates
})
const registrations = computed(() => (order.value?.my_picks || []).map(pick => ({
  ...pick, line: byId.value.get(pick.invoice_item_id),
})))
const unit = computed(() => target.value?.unit === 'gram' ? '克' : '件')
const locked = computed(() => busy.value || !!intent.value || !!target.value)
watch(dialog, node => {
  if (node) { node.showModal(); amount.value?.select() }
}, { flush: 'post' })
function changeOrder() {
  camera.value = false
  clear()
}
function decoded(code) {
  camera.value = false
  void scan(code)
}
useLotScan(decoded)
</script>

<style scoped>
.outbound { display: grid; gap: 14px; min-width: 0; }
.outbound h2, .pick-line strong { overflow-wrap: anywhere; }
.my-picks summary { cursor: pointer; padding: 12px 0; color: var(--lot-selected-ink); font-weight: 600; }
.my-picks b { display: block; }
.my-picks button { flex-shrink: 0; }
.my-picks span { overflow-wrap: anywhere; }
.pick-line {
  display: grid; grid-template-columns: minmax(0, 1fr) repeat(3, minmax(56px, 13%));
  align-items: center; gap: 7px; padding: 15px 6px; text-align: right;
  border-bottom: 1px solid var(--lot-line); font-size: 20px; font-variant-numeric: tabular-nums;
}
.pick-line > :first-child { text-align: left; }
.pick-line small { display: block; margin-top: 4px; font-size: 17px; color: var(--lot-muted); }
.pick-line b { color: var(--lot-selected-ink); }
.pick-header { font-size: 16px; color: var(--lot-muted); padding-block: 8px; }
.finished b { color: var(--lot-ok-ink); background: var(--lot-ok); border-radius: 8px; padding: 5px; text-align: center; font-size: 15px; }
.lot-feedback { flex-wrap: wrap; }
.lot-feedback svg { width: 24px; }
@media (max-width: 600px) {
  .pick-line { grid-template-columns: minmax(0, 1fr) repeat(3, minmax(43px, 16%)); font-size: 16px; gap: 4px; padding-inline: 0; }
  .pick-line small, .finished b, .pick-header { font-size: 14px; }
  .pick-line span, .pick-line b { overflow-wrap: anywhere; max-width: 15vw; }
}
</style>
