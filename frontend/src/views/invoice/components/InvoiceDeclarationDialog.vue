<template>
  <el-dialog :model-value="true" title="申报单" width="760px" append-to-body class="invoice-declaration"
    :before-close="close" :close-on-click-modal="false" :show-close="!writing" :close-on-press-escape="!writing">
    <div ref="content" class="body">
      <div class="line">
        <strong>{{ data?.invoice_no || invoice.invoice_no }}</strong>
        <StatusBadge v-if="data" :type="data.sandbox ? 'info' : 'warning'">{{ data.sandbox ? '测试环境' : '正式环境' }}</StatusBadge>
      </div>
      <p v-if="!data && busy" role="status">正在读取申报单…</p>
      <el-alert v-if="error" type="error" :title="error" :closable="false" show-icon />
      <template v-if="selected">
        <el-select v-if="data.shipments.length > 1" :model-value="selected.shipment_id"
          aria-label="选择申报运单" :disabled="!!busy" @change="change">
          <el-option v-for="row in data.shipments" :key="row.id" :value="row.id"
            :label="[row.channel || row.carrier, row.tracking_no, declarationStatus[row.status]?.label].filter(Boolean).join(' · ')" />
        </el-select>
        <div class="line" aria-live="polite">
          <strong>{{ selected.channel || selected.carrier }} · {{ selected.tracking_no }}</strong>
          <span>{{ kind }}</span>
          <StatusBadge :dictionary="declarationStatus" :value="selected.status" />
        </div>
        <div v-if="selected.account_label || selected.receipt || selected.updated_at" class="line meta">
          <span v-if="selected.account_label">月结账号 {{ selected.account_label }}</span>
          <span v-if="selected.receipt">回执 {{ selected.receipt }}</span>
          <span v-if="selected.updated_at">{{ formatBeijingDateTime(selected.updated_at) }}</span>
        </div>
        <p v-if="selected.querying" role="status">正在查询承运商回执…</p>
        <el-alert v-if="selected.message" :title="selected.message" :closable="false"
          :type="selected.status === 'rejected' ? 'error' : 'info'" />
        <el-alert v-if="selected.warning" type="warning" :title="selected.warning" :closable="false" />
        <el-alert v-if="blocker" type="warning" :title="blocker" :closable="false" />
        <el-alert v-if="issues.length" type="warning" title="请补齐或核对以下申报资料" :closable="false">
          <ul class="issues">
            <li v-for="(issue, index) in issues" :key="index">{{ issue.item ? '商品 ' + issue.item + ' · ' : '' }}{{ issue.msg }}</li>
          </ul>
        </el-alert>
        <el-alert v-else-if="initialNotice" type="warning" :title="initialNotice" :closable="false" />
        <el-alert v-if="canRecord" type="warning" :title="recordHint" :closable="false" />
        <el-form v-if="canRecord" label-position="top" :disabled="!!busy" @submit.prevent>
          <el-form-item label="官网结果" required>
            <el-radio-group v-model="record.outcome">
              <el-radio value="recorded">已完成</el-radio>
              <el-radio value="rejected">已退回</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="官网回执编号" required><el-input v-model.trim="record.receipt" maxlength="160" /></el-form-item>
          <el-form-item :required="record.outcome === 'rejected'" :label="record.outcome === 'rejected' ? '退回原因' : '备注'">
            <el-input v-model.trim="record.note" maxlength="300" />
          </el-form-item>
        </el-form>
        <div class="line totals">
          <strong>申报金额 {{ form.currency }} {{ totals.amount }}</strong>
          <span>净重合计 {{ totals.weight }} kg</span>
        </div>
        <InvoiceDeclarationForm v-model="form" :hs-rows="hsRows" :selected="selected" :editable="editable" :disabled="!editable || !!busy" />
        <details v-if="selected.events?.length">
          <summary>申报记录（{{ selected.events.length }}）</summary>
          <div v-for="(event, index) in selected.events" :key="index" class="line history">
            <span>{{ formatBeijingDateTime(event.created_at) }}</span>
            <StatusBadge :value="event.status" :dictionary="declarationStatus" />
            <span v-if="event.receipt">回执 {{ event.receipt }}</span>
            <span>{{ event.message }}</span>
          </div>
        </details>
      </template>
      <p v-else-if="data">该订单暂无已创建的运单。请先创建物流面单，再办理申报。</p>
    </div>
    <template #footer>
      <div class="dialog-footer">
        <GlassButton :disabled="writing" @click="close">关闭</GlassButton>
        <GlassButton v-if="stale" :loading="!!busy" @click="change()">重新查询</GlassButton>
        <span v-else-if="data && !selected" v-permission="'invoice_shipping:write'">
          <GlassButton variant="primary" @click="$emit('waybill')">创建物流面单</GlassButton>
        </span>
        <template v-else-if="selected">
          <GlassButton v-if="canRefresh" :disabled="!!busy" :loading="busy === 'refresh'" @click="act('refresh')">查询结果</GlassButton>
          <GlassButton v-if="editable" :disabled="!!busy" :loading="busy === 'save'" @click="act('save')">保存草稿</GlassButton>
          <GlassButton v-if="canRecord" variant="primary" :disabled="!!busy" :loading="busy === 'manual'" @click="act('manual')">登记结果</GlassButton>
          <GlassButton v-else-if="canSubmit" variant="primary" :disabled="!!busy" :loading="busy === 'submit'" @click="act('submit')">
            {{ selected.status === 'rejected' ? '重新申报' : '提交申报' }}
          </GlassButton>
        </template>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { invoiceDeclarations } from '@/api/invoiceShipping'
import { formatMoney } from '@/utils/money'
import { formatBeijingDateTime } from '@/utils/datetime'
import { confirmAction, isFeedbackCancelled, msgSuccess } from '@/utils/feedback'
import { declarationKindLabel, declarationStatus, useInvoiceDeclaration } from '../composables/useInvoiceDeclaration'
import InvoiceDeclarationForm from './InvoiceDeclarationForm.vue'

const props = defineProps({ invoice: { type: Object, required: true }, shipmentId: Number, autoDeclaration: Object })
const emit = defineEmits(['close', 'waybill', 'declaration-updated'])
const { data, selected, form, hsRows, record, editable, canRecord, canSubmit, canRefresh, dirty, busy, error, stale, read, write }
  = useInvoiceDeclaration(props.invoice.id, props.shipmentId, invoiceDeclarations)
const content = ref(null)
const opening = ref(props.autoDeclaration)
const writing = computed(() => !!busy.value && busy.value !== 'read')
const kind = computed(() => declarationKindLabel(selected.value.kind))
const totals = computed(() => {
  const { items } = form.value
  const valid = value => Number(value) > 0 && Number.isFinite(Number(value))
  const amount = items.length && items.every(item => valid(item.quantity) && valid(item.unit_price))
    ? formatMoney(items.reduce((sum, item) => sum + item.quantity * item.unit_price, 0), 4) : '—'
  const weight = items.length && items.every(item => valid(item.weight_kg))
    ? formatMoney(items.reduce((sum, item) => sum + Number(item.weight_kg), 0), 3) : '—'
  return { amount, weight }
})
const blocker = computed(() => selected.value.blocking_reason || (editable.value && !selected.value.manual && selected.value.submit_blocker))
const issues = computed(() => selected.value.issues ?? (editable.value ? opening.value?.issues : null) ?? [])
const initialNotice = computed(() => !selected.value.message && !blocker.value && editable.value && opening.value?.message)
const recordHint = computed(() => selected.value.manual
  ? '请先在承运商官网完成申报，再登记官网结果。登记不会向承运商发送资料。'
  : selected.value.status === 'pending' ? '已受理，请在承运商官网核对最终结果后登记。'
    : '提交结果待核实。请在承运商官网核对，仅在确认退回后才可重新申报。')

async function ask(message, title, confirmButtonText) {
  try {
    await confirmAction(message, title, { type: 'warning', closeOnClickModal: false, cancelButtonText: '取消', confirmButtonText })
    return true
  } catch (failure) {
    if (isFeedbackCancelled(failure)) return false
    throw failure
  }
}
function discard() {
  return !dirty.value || ask('尚未保存的修改将丢失。', '放弃修改？', '放弃修改')
}
async function close() {
  if (!writing.value && await discard()) emit('close')
}
async function change(id) {
  if (await discard()) {
    opening.value = null
    await read(id)
  }
}
function confirm(action, body) {
  const { channel, tracking_no, account_label } = selected.value
  const heading = [data.value.invoice_no, channel, tracking_no, kind.value, account_label].filter(Boolean).join(' · ')
  if (action === 'manual') {
    const effect = body.outcome === 'recorded' ? '登记完成后将锁定本单。' : '请确认官网已明确退回，登记后可修改申报资料。'
    return ask(heading + '。回执 ' + body.receipt + '。' + effect, '确认登记官网结果', '确认登记')
  }
  const effect = data.value.sandbox ? '仅向测试环境发送资料。' : '将向承运商正式提交申报资料，请确认官网未重复申报。'
  return ask(heading + '。' + body.form.items.length + ' 项商品，申报金额 ' + body.form.currency + ' ' + totals.value.amount + '，净重 ' + totals.value.weight + ' kg，毛重 ' + body.form.weight_kg + ' kg。' + effect, '确认提交申报', '确认提交')
}
async function act(action) {
  const previous = selected.value
  await write(action, confirm)
  if (previous !== selected.value) {
    opening.value = null
    emit('declaration-updated', previous.shipment_id)
  }
  if (action === 'save' && !error.value && selected.value?.status === 'draft') msgSuccess('保存申报草稿')
  await nextTick()
  content.value?.scrollIntoView({ block: 'start' })
}
onMounted(() => read())
</script>

<style scoped>
.body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; color: var(--text-primary); overflow-wrap: anywhere; }
.line { display: flex; align-items: center; gap: 8px 12px; flex-wrap: wrap; }
strong { font-size: 16px; font-variant-numeric: tabular-nums; user-select: all; }
.totals { justify-content: space-between; padding: 12px; border-radius: 8px; background: var(--el-fill-color-light); }
.meta, .history, p { color: var(--text-secondary); }
.history { margin-top: 12px; }
.issues { margin: 4px 0 0; padding-inline-start: 20px; line-height: 1.6; }
summary { cursor: pointer; }
@media (max-width: 640px) {
  :global(.el-dialog.invoice-declaration) { width: calc(100vw - 24px); padding: 0; }
  :global(.invoice-declaration .el-dialog__body) { padding: 16px; }
  :global(.invoice-declaration .el-dialog__footer) { padding: 12px 12px max(12px, env(safe-area-inset-bottom)); }
  .dialog-footer { flex-wrap: wrap; }
  .dialog-footer :deep(button) { min-height: 44px; }
  .body :deep(input) { font-size: 16px; }
}
</style>
