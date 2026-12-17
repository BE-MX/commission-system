<template>
  <el-dialog :model-value="true" title="物流面单" width="760px" append-to-body class="invoice-waybill"
    :close-on-click-modal="false" :close-on-press-escape="!writing" :show-close="!writing" @close="$emit('close')">
    <div ref="content" class="waybill-body">
      <div class="heading">
        <strong>{{ data?.invoice_no || invoice.invoice_no }}</strong>
        <strong v-if="carrier">{{ carrier }}</strong>
        <StatusBadge v-if="data" :type="data.sandbox ? 'info' : 'warning'">{{ data.sandbox ? '测试环境' : '正式环境' }}</StatusBadge>
      </div>
      <p v-if="!data && loading" role="status">正在查询运单…</p>
      <el-alert v-if="error" type="error" :title="error" :closable="false" show-icon />
      <el-alert v-if="uncertain" type="warning" title="尚未确认本次建单结果，请先查询，切勿重复下单。" :closable="false" />
      <template v-if="data">
        <el-select v-if="shipments.length > 1 && !adding" :model-value="selected.id" :disabled="busy"
          aria-label="查看本单历史运单" @change="select">
          <el-option v-for="row in shipments" :key="row.id" :value="row.id" :label="historyLabel(row)" />
        </el-select>
        <el-alert v-if="data.blocking_reason" type="warning" :title="data.blocking_reason" :closable="false" />
        <template v-if="selected && !adding">
          <div class="heading" aria-live="polite">
            <StatusBadge :value="selected.status" :dictionary="waybillStatus" />
            <strong v-if="selected.tracking_no" class="tracking">{{ selected.tracking_no }}</strong>
            <span v-if="selected.reference && selected.status !== 'created'">参考号 {{ selected.reference }}</span>
            <span v-if="shipmentAccount">{{ draft ? '上次建单' : '运单' }}月结账号 {{ shipmentAccount }}</span>
            <StatusBadge v-if="selected.print_status" :value="selected.print_status" :dictionary="printStatus" />
            <span v-if="selected.print_channel && !data.sandbox">打印渠道 {{ selected.print_channel }}</span>
            <span v-if="selected.printer && !data.sandbox">{{ selected.printer }}</span>
          </div>
          <el-alert v-if="autoDeclaration && canDeclare" :type="autoDeclaration.status === 'pending' ? 'info' : 'warning'"
            :title="'建单时的申报结果 · ' + autoDeclaration.message" :closable="false" />
          <div v-if="selected.status === 'created' && canDeclare">
            <GlassButton :disabled="busy" @click="$emit('declaration', selected.id)">打开申报单</GlassButton>
          </div>
          <el-alert v-if="selected.error" type="error" :title="selected.error" :closable="false" />
          <el-alert v-if="selected.status === 'uncertain'" type="warning" :closable="false"
            title="请联系物流负责人向承运商核对是否已生成运单。核实前不能重复建单。" />
          <el-alert v-if="selected.print_status === 'pending' && !selected.printer" type="warning" :closable="false"
            title="打印助手暂未就绪，恢复后会自动打印。如需手动打印，请先在服务器端取消排队。" />
          <el-alert v-if="selected.print_error" type="warning" :title="selected.print_error" :closable="false" />
          <InvoiceLabelPreview v-if="selected.status === 'created'" :key="selected.id"
            :invoice-id="invoice.id" :shipment="selected" />
        </template>
        <template v-if="draft">
          <el-alert v-if="additional" type="warning" :closable="false"
            :title="previousHint + '请只填写这次寄出的商品、数量和重量，避免重复发货。'" />
          <strong v-if="draftAccount">本次月结账号 {{ draftAccount }}</strong>
          <p>运费寄付，关税由收件人支付。收寄信息请用英文填写。{{ printHint }}</p>
          <InvoiceWaybillForm v-model="draft" v-model:errors="errors" :data="data" :disabled="writing" />
        </template>
      </template>
    </div>
    <template #footer>
      <div class="dialog-footer">
        <GlassButton :disabled="writing" @click="$emit('close')">关闭</GlassButton>
        <GlassButton v-if="adding" :disabled="writing" @click="select(latest.id)">返回原运单</GlassButton>
        <GlassButton v-if="!draft" :loading="loading" :disabled="writing" @click="read()">查询结果</GlassButton>
        <span v-permission="'invoice:write'">
          <span v-permission="'invoice_shipping:write'" class="writes">
            <GlassButton v-if="draft" variant="primary" :loading="writing" @click="write('create')">创建运单</GlassButton>
            <template v-else>
              <GlassButton v-if="canReprint" :disabled="loading" :loading="writing" @click="write('reprint')">重印面单</GlassButton>
              <GlassButton v-if="canAdd" :disabled="busy" @click="startAnother">再建一票</GlassButton>
            </template>
          </span>
        </span>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { invoiceShipping } from '@/api/invoiceShipping'
import { formatBeijingDateTime } from '@/utils/datetime'
import { confirmAction, isFeedbackCancelled } from '@/utils/feedback'
import { printStatus, waybillStatus } from '../composables/invoiceWaybill'
import { useInvoiceWaybill } from '../composables/useInvoiceWaybill'
import InvoiceLabelPreview from './InvoiceLabelPreview.vue'
import InvoiceWaybillForm from './InvoiceWaybillForm.vue'

const props = defineProps({ invoice: { type: Object, required: true } })
const emit = defineEmits(['close', 'declaration', 'auto-declaration'])
const auth = useAuthStore()
const canDeclare = computed(() => auth.hasPermission('invoice_declaration:write'))
const { data, draft, errors, error, latest, selected, shipments, loading, writing, busy, uncertain,
  autoDeclaration, clearDeclaration, canAdd, canReprint, add, read, select, submit } = useInvoiceWaybill(props.invoice.id, invoiceShipping, canDeclare)
defineExpose({ clearDeclaration })
const content = ref(null)
const adding = computed(() => draft.value && latest.value?.status === 'created')
const additional = computed(() => shipments.value.some(row => row.status === 'created'))
const previousHint = computed(() => {
  const previous = shipments.value.find(row => row.status === 'created')
  if (!previous) return ''
  const status = printStatus[previous.print_status]?.label
  return '原运单 ' + previous.tracking_no + ' 仍有效' + (status ? '，' + status : '') + '。'
})
const carrier = computed(() => draft.value ? data.value.carrier : selected.value?.carrier || data.value?.carrier)
const draftAccount = computed(() => draft.value && data.value.carrier === 'DHL' ? data.value.dhl_account_label : '')
const shipmentAccount = computed(() => selected.value?.carrier === 'DHL' ? selected.value.dhl_account_label : '')
const printHint = computed(() => data.value.sandbox ? '测试面单不会打印。' : data.value.printer
  ? '建单后自动打印至 ' + data.value.printer + '。' : '打印助手暂未就绪。面单会排队等待，恢复后自动打印。若已手动打印，请先在服务器端取消排队。')

function historyLabel(row) {
  const label = row.tracking_no || waybillStatus[row.status]?.label || '待核对'
  return [row.id === latest.value?.id ? '最新' : '', row.carrier, label, formatBeijingDateTime(row.created_at)].filter(Boolean).join(' · ')
}

async function confirm(body) {
  const { sandbox, invoice_no } = data.value
  const title = body ? (additional.value ? '确认再建一票' : '确认创建运单') : '确认重印面单'
  const message = body
    ? [invoice_no, carrier.value, body.recipient.name, body.recipient.city, body.recipient.country, body.weight_kg + ' kg'].join(' · ')
      + '。' + (draftAccount.value ? '本次月结账号 ' + draftAccount.value + '。' : '') + previousHint.value
      + '将向承运商发送收寄件信息、品名、数量、货值和原产地。'
      + (body.auto_declare ? data.value.auto_declare_hint || '建单后将自动填写申报单，校验通过后自动提交申报。' : '建单后请另行安排国内申报。')
      + (sandbox ? '仅提交测试环境，不产生正式运费。' : '正式下单可能产生运费。运费寄付，关税收方支付。') + printHint.value
    : '将重印 ' + selected.value.carrier + ' 运单 ' + selected.value.tracking_no
      + (shipmentAccount.value ? '（月结账号 ' + shipmentAccount.value + '）' : '') + '，将按当前渠道设置排队，请先确认没有重复打印。'
  try {
    await confirmAction(message, title, {
      type: 'warning', closeOnClickModal: false, cancelButtonText: '取消',
      confirmButtonText: body ? (sandbox ? '确认测试建单' : '确认付费建单') : '确认重印',
    })
    return true
  } catch (failure) {
    if (isFeedbackCancelled(failure)) return false
    throw failure
  }
}

async function startAnother() {
  add()
  await nextTick()
  content.value?.scrollIntoView({ block: 'start' })
}
async function write(action) {
  const followUp = await submit(action, confirm)
  if (followUp && canDeclare.value) emit('auto-declaration', followUp)
  await nextTick()
  const invalid = content.value?.querySelector('.el-form-item.is-error')
  if (invalid) {
    invalid.scrollIntoView({ block: 'center' })
    invalid.querySelector('input')?.focus({ preventScroll: true })
  } else if (!draft.value || error.value) content.value?.scrollIntoView({ block: 'start' })
}
onMounted(() => read())
</script>

<style scoped>
.waybill-body { display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); color: var(--text-primary); overflow-wrap: anywhere; }
.heading, .writes { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.heading { color: var(--text-secondary); }
.tracking { font-size: 16px; font-variant-numeric: tabular-nums; user-select: all; color: var(--text-primary); }
p { margin: 0; color: var(--text-secondary); line-height: 1.6; }
@media (max-width: 640px) {
  :global(.el-dialog.invoice-waybill) { width: calc(100vw - 24px); padding: 0; }
  :global(.invoice-waybill .el-dialog__body) { padding: 16px; }
  :global(.invoice-waybill .el-dialog__footer) { padding: 12px 12px max(12px, env(safe-area-inset-bottom)); }
  .dialog-footer :deep(button) { min-height: 44px; }
}
</style>
