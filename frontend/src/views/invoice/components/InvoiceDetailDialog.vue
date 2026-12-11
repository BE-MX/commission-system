<template>
  <el-dialog v-model="visible" :title="order?.invoice_no || '订单发票详情'" :width="dialogWidth" :fullscreen="mobile || fullscreen" class="invoice-detail-dialog" :class="{ 'invoice-mobile-detail': mobile }" top="3vh" destroy-on-close :close-on-click-modal="false" @closed="close">
    <template #header>
      <div class="detail-heading"><div><small>订单发票详情</small><div class="detail-title"><h2>{{ order?.invoice_no || '订单详情' }}</h2><InvoiceAnomalyBadge :anomalies="order?.anomalies || []" interactive @navigate="navigate" /></div></div><StatusBadge v-if="order" :type="detailStatus(order.sync_status).type">{{ detailStatus(order.sync_status).label }}</StatusBadge><el-button v-if="!mobile" link :aria-label="fullscreen ? '退出宽屏' : '切换宽屏'" @click="fullscreen = !fullscreen"><el-icon><FullScreen /></el-icon></el-button></div>
    </template>
    <div v-if="header.state === 'loading' && !order" class="detail-loading" role="status">正在加载订单快照与关联单据…</div>
    <div v-else-if="!order" class="detail-warning" role="alert">{{ header.message || '订单加载失败' }}<GlassButton @click="refresh">重试</GlassButton></div>
    <template v-else>
      <div class="detail-overview"><div><strong>{{ order.customer_name }}</strong><span>{{ orderTypeLabel(order.order_type) }} · {{ order.customer_grade || '未分级' }} · 业务员 {{ order.sales_user_name || '—' }}</span><StatusBadge v-if="['cancelled','cancel_pending'].includes(order.status)" :type="detailStatus(order.status).type">{{ detailStatus(order.status).label }}</StatusBadge></div><span>发票日期 {{ order.invoice_date }}</span></div>
      <div v-if="order.sync_error && ['sync_failed','sync_uncertain'].includes(order.sync_status)" class="detail-warning" role="alert">订单同步：{{ order.sync_error }}</div>
      <InvoiceRouteStatus :invoice="order" />
      <div class="detail-progress-grid">
        <div class="detail-amount"><span>{{ order.order_type === 'presale' ? '当前明细应付' : '应付合计' }} · {{ order.currency }}</span><strong>{{ formatMoney(order.total_amount) }}</strong><small>{{ order.items?.reduce((sum,r) => sum + Number(r.quantity), 0) }} 件 · {{ order.items?.length }} 行商品</small><small v-if="order.order_type === 'presale'">累计账面 {{ formatMoney(order.ledger_total_amount) }}</small></div>
        <button v-for="card in progressCards" :key="card.key" type="button" class="detail-progress-card" @click="activeTab = card.key">
          <div><span>{{ card.label }}</span><small>{{ card.stateLabel }}</small></div><strong>{{ card.progress ? `${card.progress.percentage}%` : '—' }}</strong>
          <el-progress :percentage="card.progress?.percentage || 0" :show-text="false" :status="card.stateLabel.includes('待核对') ? 'warning' : card.stateLabel.endsWith('已完成') ? 'success' : undefined" />
          <small>{{ card.description }} <span>查看详情 →</span></small>
        </button>
      </div>
      <el-tabs v-model="activeTab" class="invoice-detail-tabs">
        <el-tab-pane label="订单详情" name="order"><InvoiceDetailOrder :order="order" :disabled="loading" @updated="row => Object.assign(order, row)" :shipped="outbounds.state === 'ready' ? outbounds.summary?.by_item : null" /></el-tab-pane>
        <el-tab-pane :label="`出库单详情${outbounds.state === 'ready' ? ` (${outbounds.items?.length || 0})` : ''}`" name="outbound">
          <div v-if="outbounds.state === 'loading'" class="detail-loading" role="status">正在核验实际出库事实…</div>
          <div v-if="outbounds.state !== 'ready' && outbounds.message" class="detail-warning" role="alert">{{ outbounds.message }}</div><InvoiceDetailOutbounds v-if="outbounds.state !== 'restricted'" :panel="outbounds" />
        </el-tab-pane>
        <el-tab-pane :label="`回款单详情${receipts.state === 'ready' ? ` (${receipts.items?.length || 0})` : ''}`" name="receipt">
          <div v-if="receipts.state === 'loading'" class="detail-loading" role="status">正在核验关联回款事实…</div>
          <p v-if="receipts.state === 'ready' && receipts.source === 'background_snapshot'" class="detail-source">回款单与进度来自截至 {{ stamp(receipts) }} 的后台核验快照；按当前保存的订单金额展示，点击“刷新核验”可实时核对。</p>
          <div v-if="receipts.state !== 'ready' && receipts.message" class="detail-warning" role="alert">{{ receipts.message }}</div><InvoiceDetailReceipts v-if="receipts.state !== 'restricted'" :panel="receipts" :delegate-read-only="order.delegate_read_only || order.delegate_portal_followup" :currency="order.currency" :presale="order.order_type === 'presale'" />
        </el-tab-pane>
      </el-tabs>
    </template>
    <template #footer>
      <div v-if="mobile" class="mobile-detail-footer">
        <small>订单 {{ stamp(header) }} · 回款 {{ stamp(receipts) }} · 出库 {{ stamp(outbounds) }}</small>
        <div class="mobile-heading">
          <GlassButton :disabled="loading" @click="refresh">刷新核验</GlassButton>
          <GlassButton v-if="order && !order.delegate_read_only" v-permission="'invoice:write'" variant="primary" :disabled="loading || ['cancel_pending','cancelled'].includes(order.status) || (invoiceIsLocal(order) && order.commerce_status !== 'draft')" @click="editOrder">编辑订单</GlassButton>
          <el-dropdown trigger="click"><el-button aria-label="详情更多操作">⋯</el-button><template #dropdown><el-dropdown-menu>
            <div v-permission="'invoice:read'"><el-dropdown-item :disabled="!order" @click="$emit('print', order)">打印订单预览</el-dropdown-item></div>
            <div v-if="order?.xiaoman_order_id && !order.delegate_read_only && !order.delegate_portal_followup" v-permission="'sales_return:write'"><el-dropdown-item :disabled="loading" @click="createReturn">退货退款</el-dropdown-item></div>
            <el-dropdown-item @click="visible = false">关闭详情</el-dropdown-item>
          </el-dropdown-menu></template></el-dropdown>
        </div>
      </div>
<div v-else class="dialog-footer detail-footer"><small>订单 {{ stamp(header) }} · 回款 {{ stamp(receipts) }} · 出库 {{ stamp(outbounds) }}</small><GlassButton v-if="order?.xiaoman_order_id && !order.delegate_read_only && !order.delegate_portal_followup" v-permission="'sales_return:write'" :disabled="loading" @click="createReturn">退货退款</GlassButton><GlassButton :disabled="loading" @click="refresh">{{ loading && order ? '正在刷新' : '刷新核验' }}</GlassButton><GlassButton v-permission="'invoice:read'" :disabled="!order" @click="$emit('print', order)">打印订单预览</GlassButton><GlassButton @click="visible = false">关闭详情</GlassButton></div>
    </template>
  </el-dialog>
</template>
<script setup>
import { invoiceIsLocal } from '@/views/commerce-transition/routeState'
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { FullScreen } from '@element-plus/icons-vue'
import GlassButton from '@/components/GlassButton.vue'
import InvoiceRouteStatus from '@/views/commerce-transition/InvoiceRouteStatus.vue'
import InvoiceAnomalyBadge from './InvoiceAnomalyBadge.vue'
import InvoiceDetailOrder from './InvoiceDetailOrder.vue'
import InvoiceDetailOutbounds from './InvoiceDetailOutbounds.vue'
import InvoiceDetailReceipts from './InvoiceDetailReceipts.vue'
import { detailStatus, orderTypeLabel } from './invoiceDetailLabels'
import { progressValue, detailProgressLabel } from '../composables/invoiceDetailState'
import { useInvoiceDetail } from '../composables/useInvoiceDetail'
import { formatInvoiceDateTime } from '../composables/invoiceDateTime'
import { formatMoney } from '@/utils/money'
const props = defineProps({ mobile: Boolean })
const emit = defineEmits(['print', 'edit'])
function editOrder() { const id = order.value?.id; visible.value = false; emit('edit', id) }
const { visible, order, activeTab, fullscreen, header, receipts, outbounds, loading, open, close, refresh } = useInvoiceDetail()
const router = useRouter()
function createReturn() { if (order.value?.delegate_read_only || order.value?.delegate_portal_followup) return; const orderId = order.value?.xiaoman_order_id; if (orderId) { visible.value = false; router.push({ path: '/invoice/sales-returns', query: { order_id: orderId } }) } }
const dialogWidth = 'min(1200px, calc(100vw - 24px))'
function navigate(domain) { activeTab.value = {order:'order',outbound:'outbound',receipt:'receipt'}[domain] }
const progressCards = computed(() => [
  {key:'receipt',label:'回款进度',panel:receipts.value,n:receipts.value.summary?.effective_amount,d:receipts.value.summary?.total_amount,description:receipts.value.source === 'background_snapshot' ? `快照 ${stamp(receipts.value)} · 生效含费 / 当前订单金额` : order.value?.order_type === 'presale' ? '财务生效商品款 / 商品应收' : '财务生效含费金额 / 应付合计'},
  {key:'outbound',label:'出库进度',panel:outbounds.value,n:outbounds.value.summary?.shipped_quantity,d:outbounds.value.summary?.ordered_quantity,description:'检验提交完成数量 / 订单数量'},
].map(card => { const progress = progressValue(card.n,card.d,card.panel.state); return {...card,progress,stateLabel:detailProgressLabel(card.panel, card.key)} }))
function stamp(panel) { return panel.checked_at ? formatInvoiceDateTime(panel.checked_at) : panel.state === 'restricted' ? '无权限' : panel.state === 'loading' ? '核验中' : '未核验' }
defineExpose({ open })
</script>
<style src="./invoice-detail.css"></style>
