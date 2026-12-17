<template>
  <div class="mobile-order-actions">
    <el-button
      v-if="!row.delegate_read_only"
      v-permission="'invoice:write'"
      link
      type="primary"
      :disabled="
        isInvoiceDeleting(row.id) ||
        ['cancel_pending', 'cancelled'].includes(row.status) ||
        (invoiceIsLocal(row) && row.commerce_status !== 'draft')
      "
      @click="openEdit(row.id)"
    >
      <el-icon><Edit /></el-icon>
      编辑
    </el-button>
    <GlassButton
      v-if="
        !row.delegate_read_only &&
        !row.delegate_portal_followup &&
        invoiceIsLocal(row)
      "
      v-permission="'invoice:read'"
      variant="link"
      left-icon="Box"
      @click="
        router.push({
          path: '/invoice/native',
          query: { invoice: String(row.id) },
        })
      "
      >履约</GlassButton
    >
    <el-button
      v-permission="'invoice:sync'"
      v-if="!row.delegate_read_only && !invoiceIsLocal(row)"
      link
      type="warning"
      :loading="isInvoiceSyncing(row.id)"
      :disabled="
        isInvoiceDeleting(row.id) ||
        ['cancel_pending', 'cancelled'].includes(row.status) ||
        invoiceSyncTaskBlocked(row.sync_task)
      "
      @click="validateAndSync(row.id)"
    >
      <el-icon><Refresh /></el-icon>
      {{
        row.sync_task?.status === 'failed'
          ? '重新同步'
          : invoiceSyncTaskText(row.sync_task) ||
            (isInvoiceSyncing(row.id) ? '同步中' : '同步')
      }}
    </el-button>
    <!-- 与桌面一致：待核对是独立入口，不嵌在「更多」菜单里 -->
    <el-dropdown
      v-if="
        !row.delegate_read_only &&
        !row.delegate_portal_followup &&
        !invoiceIsLocal(row) &&
        row.sync_status === 'sync_uncertain'
      "
      v-permission="'invoice:admin'"
      trigger="click"
      @command="(command) => resolveUncertain(row, command)"
    >
      <el-button link type="danger"
        ><el-icon><Check /></el-icon>处理待核对</el-button
      >
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item
            v-if="!row.xiaoman_order_id"
            command="bind_order"
            >绑定已生成订单</el-dropdown-item
          >
          <el-dropdown-item
            v-if="!row.xiaoman_order_id"
            command="confirm_not_created"
            >确认未生成并允许重试</el-dropdown-item
          >
          <el-dropdown-item
            v-if="row.xiaoman_order_id"
            command="confirm_existing"
            >核实原订单更新结果</el-dropdown-item
          >
        </el-dropdown-menu>
      </template>
    </el-dropdown>
    <el-dropdown trigger="click" placement="bottom-end">
      <el-button link
        >更多<el-icon><ArrowDown /></el-icon
      ></el-button>
      <template #dropdown>
        <el-dropdown-menu>
          <!-- el-dropdown-item 渲染为 Fragment，权限指令挂不上；与同菜单其他项一样用 div 包裹 -->
          <div v-if="hasWaybillEntry(row)" v-permission="'invoice:write'" role="none">
            <div v-permission="'invoice_shipping:write'" role="none">
              <el-dropdown-item :disabled="isInvoiceDeleting(row.id)" @click="$emit('waybill', row)">物流面单</el-dropdown-item>
            </div>
            <div v-permission="'invoice_declaration:write'" role="none">
              <el-dropdown-item :disabled="isInvoiceDeleting(row.id)" @click="$emit('declaration', row)">申报单</el-dropdown-item>
            </div>
          </div>
          <div
            v-if="
              !row.delegate_read_only &&
              !row.delegate_portal_followup &&
              row.order_type === 'presale' &&
              !invoiceIsLocal(row)
            "
            v-permission="'shipment:write'"
            role="none"
          >
          <el-dropdown-item
            :disabled="
              !shipmentCapabilities.enabled ||
              row.sync_status !== 'synced' ||
              ['cancel_pending', 'cancelled'].includes(row.status)
            "
            :icon="Box"
            @click="$emit('shipment', row)"
            >生成出库单</el-dropdown-item
          >
          </div>

          <div
            v-if="
              !row.delegate_read_only &&
              !row.delegate_portal_followup &&
              !invoiceIsLocal(row) &&
              row.order_type === 'stock' &&
              row.xiaoman_order_id &&
              ['manual', 'okki_screenshot', 'external_api'].includes(
                row.source_type,
              )
            "
            v-permission="'invoice:write'"
            role="none"
          >
            <div v-permission="'receipt:admin'" role="none">
              <div v-permission="'shipping_inspection:admin'" role="none">
                <el-dropdown-item
                  :disabled="
                    isInvoiceSyncing(row.id) || isInvoiceDeleting(row.id)
                  "
                  @click="$emit('reconcile', row.id)"
                  >从小满同步客户</el-dropdown-item
                >
              </div>
            </div>
          </div>
          <el-dropdown-item
            v-if="
              !row.delegate_read_only &&
              !row.delegate_portal_followup &&
              invoiceIsLocal(row)
            "
            @click="
              router.push({
                path: '/invoice/native',
                query: { invoice: String(row.id) },
              })
            "
            >订单履约与资金</el-dropdown-item
          >
          <el-dropdown-item :icon="Download" @click="handleExport('excel', row)"
            >导出 Excel</el-dropdown-item
          >
          <el-dropdown-item :icon="Download" @click="handleExport('pdf', row)"
            >导出 PDF</el-dropdown-item
          >
          <el-dropdown-item :icon="Download" @click="handleExport('print', row)"
            >打印 / 预览</el-dropdown-item
          >
          <div v-permission="'invoice:read'" role="none">
            <el-dropdown-item :icon="Document" @click="openSyncLogs(row)"
              >日志</el-dropdown-item
            >
          </div>
          <div
            v-if="
              !row.delegate_read_only &&
              !row.delegate_portal_followup &&
              !invoiceIsLocal(row)
            "
            v-permission="'invoice:admin'"
            role="none"
          >
            <el-dropdown-item
              :disabled="isInvoiceDeleting(row.id)"
              @click="openLifecycle(row)"
              >取消 / 恢复</el-dropdown-item
            >
          </div>
          <div
            v-if="
              !row.delegate_read_only &&
              !row.delegate_portal_followup &&
              !invoiceIsLocal(row)
            "
            v-permission="'invoice:delete'"
            role="none"
          >
            <el-dropdown-item
              v-if="
                usesRelatedInvoiceDeletion(row) && row.status !== 'cancelled'
              "
              divided
              class="invoice-danger-action"
              :aria-busy="isInvoiceDeleting(row.id)"
              :disabled="isInvoiceDeleting(row.id) || isInvoiceSyncing(row.id)"
              @click="removeInvoice(row)"
            >
              <el-icon><Delete /></el-icon>
              {{
                isInvoiceDeleting(row.id)
                  ? '处理中'
                  : row.status === 'cancel_pending'
                    ? '继续删除'
                    : '删除'
              }}
            </el-dropdown-item>
            <el-dropdown-item
              v-if="
                !usesRelatedInvoiceDeletion(row) &&
                !['cancel_pending', 'cancelled'].includes(row.status)
              "
              divided
              class="invoice-danger-action"
              :aria-busy="isInvoiceDeleting(row.id)"
              :disabled="isInvoiceDeleting(row.id) || isInvoiceSyncing(row.id)"
              @click="removeInvoice(row)"
            >
              <el-icon><Delete /></el-icon>
              删除
            </el-dropdown-item>
          </div>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </div>
</template>
<script setup>
import { useRouter } from 'vue-router'
import { hasWaybillEntry } from '../composables/invoiceWaybill'
import {
  ArrowDown,
  Box,
  Check,
  Delete,
  Document,
  Download,
  Edit,
  Refresh,
} from '@element-plus/icons-vue'
import { invoiceIsLocal } from '@/views/commerce-transition/routeState'
import {
  invoiceSyncTaskBlocked,
  invoiceSyncTaskText,
} from '../composables/invoiceSyncTaskState'
const props = defineProps({
  row: Object,
  page: Object,
  editor: Object,
  shipmentCapabilities: Object,
})
const emit = defineEmits(['shipment', 'waybill', 'declaration', 'reconcile', 'lifecycle'])
const router = useRouter()
const {
  isInvoiceDeleting,
  isInvoiceSyncing,
  validateAndSync,
  resolveUncertain,
  handleExport,
  openSyncLogs,
  usesRelatedInvoiceDeletion,
  removeInvoice,
} = props.page
const { openEdit } = props.editor
const openLifecycle = (row) => emit('lifecycle', row)
</script>
