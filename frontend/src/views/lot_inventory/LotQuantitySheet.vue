<template>
  <dialog ref="dialog" class="lot-sheet" :class="{ 'lot-sheet-instant': instant }" @cancel.prevent="$emit('close')" @click.self="$emit('close')">
    <form class="lot-sheet-body" @submit.prevent="$emit('submit')">
      <div class="lot-section-head"><h2>{{ title }}</h2><button type="button" class="lot-icon" aria-label="关闭" :disabled="busy" @click="$emit('close')"><Close /></button></div>
      <div class="lot-stock">
        <strong>{{ info.model || info.product_name }}</strong>
        <span>{{ [specs(info), info.place_name].filter(Boolean).join(' · ') }}</span>
        <span class="lot-batch">{{ info.batch_no }}</span>
        <dl v-if="state.action !== 'print'">
          <div><dt>在库</dt><dd>{{ info.on_hand }}</dd></div>
          <div><dt>已冻结</dt><dd>{{ info.frozen }}</dd></div>
          <div><dt>批次可出</dt><dd>{{ info.available }}</dd></div>
        </dl>
        <small v-if="info.reserved && state.action !== 'print'">本产品还有 {{ info.reserved }}{{ unit }}被订单占用</small>
      </div>
      <p v-if="arrival" class="lot-inline-info">{{ arrival.note_no }} · 第 {{ arrival.line_no }} 行 · 已收 {{ arrival.received }}/{{ arrival.quantity }}{{ unit }}</p>
      <div v-if="['freeze', 'unfreeze'].includes(state.action)" class="lot-segment">
        <button type="button" :disabled="retrying" :aria-pressed="state.action === 'freeze'" @click="changeLock('freeze')">冻结</button>
        <button type="button" :disabled="retrying" :aria-pressed="state.action === 'unfreeze'" @click="changeLock('unfreeze')">解冻</button>
      </div>
      <label v-if="state.action === 'print'">打印张数<input v-model.number="state.copies" type="number" inputmode="numeric" :readonly="retrying" :min="1" :max="500" required /></label>
      <label v-else-if="state.action !== 'relocate'">
        {{ state.action === 'count' ? '实盘数' : '数量' }}（{{ unit }}）
        <input v-model.number="state.quantity" class="lot-number" type="number" inputmode="numeric" :readonly="retrying" :min="state.action === 'count' ? 0 : 1" :max="maxQuantity" required />
        <small v-if="maxQuantity < 2147483647">现在最多 {{ maxQuantity }}{{ unit }}</small>
        <small v-if="state.action === 'count'">与在库相差 {{ difference > 0 ? '+' : '' }}{{ difference }}{{ unit }}</small>
      </label>
      <label v-if="isInbound || state.action === 'relocate'">
        仓位
        <select v-model="state.place_id" :disabled="lockedPlace || retrying" required>
          <option :value="null" disabled>选择仓位</option>
          <option v-for="place in places" :key="place.id" :value="place.id">{{ place.name }}</option>
        </select>
        <small v-if="lockedPlace">整批搬位请使用「改仓位」</small>
      </label>
      <label v-if="state.action !== 'print' && state.action !== 'relocate'">
        {{ reasonRequired ? '原因' : '备注（选填）' }}
        <input v-model="state.reason" :readonly="retrying" :required="reasonRequired" maxlength="500" :list="state.action === 'freeze' ? 'lot-freeze-reasons' : undefined" />
        <datalist id="lot-freeze-reasons"><option value="质量问题" /><option value="拍照领用" /><option value="待检" /></datalist>
      </label>
      <template v-if="isInbound && canPrint">
        <label class="lot-check"><input v-model="printTogether" type="checkbox" :disabled="retrying" @change="state.copies = printTogether ? 1 : null" />同时打印标签</label>
        <label v-if="printTogether">打印张数<input v-model.number="state.copies" type="number" inputmode="numeric" :readonly="retrying" :min="1" :max="500" required /></label>
      </template>
      <button v-if="info.lot_id && info.place_id && !arrival && state.action !== 'relocate' && state.action !== 'print' && canWrite"
        class="lot-link" type="button" :disabled="busy || retrying" @click="$emit('relocate')">改仓位</button>
      <p v-if="error" class="lot-feedback lot-feedback-error" role="alert">{{ error }}</p>
      <button type="submit" class="lot-primary lot-commit" :disabled="busy || !canWrite">{{ busy ? '正在处理…' : retrying ? '重试上次提交' : confirmLabel }}</button>
    </form>
  </dialog>
</template>

<script setup>
import { specs } from './lotSpecs'
import { computed, onMounted, ref } from 'vue'
import { Close } from '@element-plus/icons-vue'

const props = defineProps({ info: Object, state: Object, places: Array, arrival: Object, busy: Boolean,
  error: String, retrying: Boolean, instant: Boolean, canWrite: Boolean, canPrint: Boolean })
defineEmits(['close', 'submit', 'relocate'])
const dialog = ref(null)
const printTogether = ref(Boolean(props.state.copies))
const labels = { inbound_adjust: '调整入库', inbound_arrival: '到货入库', outbound_adjust: '调整出库', freeze: '冻结', unfreeze: '解冻',
  count: '盘点核对', print: '打印标签', relocate: '改仓位' }
const title = computed(() => labels[props.state.action])
const isInbound = computed(() => props.state.action.startsWith('inbound_'))
const lockedPlace = computed(() => isInbound.value && !!(props.info.on_hand && props.info.place_id))
const unit = computed(() => props.info.unit === 'gram' ? '克' : '件')
const reasonRequired = computed(() => ['outbound_adjust', 'freeze', 'unfreeze', 'count'].includes(props.state.action))
const difference = computed(() => Number(props.state.quantity) - props.info.on_hand)
const maxQuantity = computed(() => {
  if (props.arrival) return props.arrival.quantity - props.arrival.received
  if (props.state.action === 'unfreeze') return props.info.frozen
  if (['freeze', 'outbound_adjust'].includes(props.state.action)) return props.info.adjustment_max
  return 2147483647
})
const confirmLabel = computed(() => {
  if (props.state.action === 'print') return `打印 ${props.state.copies || 0} 张`
  if (props.state.action === 'count') return '保存盘点'
  if (props.state.action === 'relocate') return '确认改仓位'
  return `确认${isInbound.value ? '入库' : title.value} ${props.state.quantity || 0}${unit.value}`
})
function changeLock(action) {
  props.state.action = action
  props.state.quantity = action === 'unfreeze' ? props.info.frozen : Math.min(1, props.info.adjustment_max)
}
onMounted(() => dialog.value.showModal())
</script>
