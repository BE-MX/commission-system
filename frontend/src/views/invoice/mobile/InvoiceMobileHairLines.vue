<template>
  <section>
    <div class="mobile-heading">
      <h3>
        2 产品明细 <small>{{ e.hairItems.length }} 行</small>
      </h3>
      <el-dropdown trigger="click"
        ><el-button aria-label="产品明细更多操作">⋯</el-button
        ><template #dropdown
          ><el-dropdown-menu
            ><div v-permission="'invoice:write'">
              <el-dropdown-item
                :disabled="!pasteEnabled"
                @click="$emit('paste')"
                >从 Excel 粘贴</el-dropdown-item
              >
            </div>
            <el-dropdown-item
              :disabled="!canAppend || !groupRows.length"
              @click="e.copyLine"
              >复制一行</el-dropdown-item
            ><el-dropdown-item :disabled="!groupRows.length" @click="clearGroup"
              >清空当前明细</el-dropdown-item
            ></el-dropdown-menu
          ></template
        ></el-dropdown
      >
    </div>
    <small v-if="!pasteEnabled">{{
      canAppend
        ? pasteImportDisabledReason
        : '请先选择或新建一个分组，再添加或粘贴产品'
    }}</small>
    <InvoiceItemGroupTabs
      :groups="e.form.item_groups"
      :counts="e.groupCounts"
      :all-count="e.hairItems.length + (e.form.presale_history?.length || 0)"
      :selected-count="selected.length"
      v-model:active-key="e.activeGroupKey"
      @create="e.createItemGroup"
      @rename="e.renameItemGroup"
      @delete="e.deleteItemGroup"
      @move="
        (key) => {
          e.moveRowsToGroup(selected, key)
          selected = []
        }
      "
    />
    <div class="mobile-heading">
      <el-checkbox v-model="onlyShortage">仅库存不足</el-checkbox
      ><el-button v-if="e.form.id" :loading="inventoryLoading" @click="refreshInventory"
        >刷新库存</el-button
      >
    </div>
    <el-select v-model="outboundFilter" aria-label="出库状态筛选"
      ><el-option
        v-for="option in outboundOptions"
        :key="option[0]"
        :label="option[1]"
        :value="option[0]"
    /></el-select>
    <p v-if="inventoryError" role="alert">{{ inventoryError }}</p>
    <small v-if="unknownCount">{{ unknownCount }} 行库存待核验</small>
    <div v-if="selected.length" class="mobile-heading">
      <span>已选 {{ selected.length }} 行</span
      ><el-button @click="removeSelected">删除所选</el-button
      ><el-button @click="selected = []">取消选择</el-button>
    </div>
    <article
      v-for="(row, index) in visibleRows"
      :key="row._key || row.id || index"
      class="mobile-line-card"
      :class="{ 'is-shortage': stockStatus(row).shortage }"
      :data-invoice-row="index"
    >
      <div class="mobile-heading">
        <el-checkbox
          :model-value="selected.includes(row)"
          :aria-label="`选择第 ${index + 1} 行`"
          @change="(value) => select(row, value)"
        /><button type="button" class="mobile-line-title" @click="activeRow = row">
          {{ index + 1 }} ·
          {{ row.product_display || row.model || '选择产品规格' }} ›
        </button>
      </div>
      <button type="button" class="mobile-line-spec" @click="activeRow = row">
        {{
          [row.model, row.color, row.length, row.net_weight_grams]
            .filter(Boolean)
            .join(' / ') || '型号 · 色号 · 长度 · 克重'
        }}
      </button>
      <div class="mobile-heading">
        <small
          >标准价
          {{ row.standard_price == null ? '—' : precise(row.standard_price)
          }}{{
            row.color_type_source === 'inferred' ? ' · 色型推断，请核对' : ''
          }}</small
        ><StatusBadge :type="stockStatus(row).shortage ? 'danger' : 'info'"
          >库存 {{ stockStatus(row).available ?? '待核验' }}</StatusBadge
        >
      </div>
      <div class="mobile-pair">
        <el-form-item
          :label="row.price_source === 'manual' ? '客户价 · 已手改' : '客户价'"
          ><el-input-number
            v-model="row.price_per_piece"
            :min="0"
            :precision="2"
            :controls="false"
            :disabled="row.matching || row.pricing"
            @change="e.onPriceInput(row)"
            @blur="e.onPriceInput(row)"
          /><small v-if="hiddenPricePrecision(row.price_per_piece)"
            >按 {{ hiddenPricePrecision(row.price_per_piece) }} 计价</small
          ></el-form-item
        ><el-form-item
          label="数量"
          :error="e.quantityErrorRow === row ? '请填写正整数数量' : ''"
          ><el-input-number
            v-model="row.quantity"
            :min="1"
            :precision="0"
            :controls="false"
            @change="quantityChange(row)"
        /></el-form-item>
      </div>
      <p v-if="row.stock_warning" role="status">{{ row.stock_warning }}</p>
      <div class="mobile-heading">
        <small>{{ outboundStatus(row).label }}</small
        ><strong>小计 {{ money(row.total_price) }}</strong
        ><el-button aria-label="删除产品" @click="e.removeLine(row)"
          >删除</el-button
        >
      </div>
      <small
        v-for="reference in outboundStatus(row).references"
        :key="reference.id"
        >{{ reference.number || reference.id }} · {{ reference.quantity }} 件
      </small>
    </article>
    <article
      v-for="(row, index) in historyRows"
      :key="`history-${index}`"
      class="mobile-line-card"
    >
      <strong>{{ row.product_display || row.product_name }}</strong>
      <p>历史已发货 · {{ row.quantity }} 件 · {{ money(row.amount) }}</p>
      <small>历史只读明细，保留原出库记录</small>
    </article>
    <el-empty
      v-if="!visibleRows.length && !historyRows.length"
      description="当前分组没有明细"
      :image-size="48"
    />
    <el-button class="mobile-load-more" :disabled="!canAppend" @click="add"
      >＋ 添加产品</el-button
    >
    <InvoiceMobileLineSheet
      v-if="activeRow && e.hairItems.includes(activeRow)"
      :row="activeRow"
      :rows="e.hairItems"
      :editor="editor"
      :money="money"
      @close="activeRow = null"
      @navigate="activeRow = $event"
    />
  </section>
</template>
<script setup>
import { computed, reactive, ref, watch } from 'vue'
import InvoiceItemGroupTabs from '../components/InvoiceItemGroupTabs.vue'
import InvoiceMobileLineSheet from './InvoiceMobileLineSheet.vue'
import { ALL_ITEM_GROUPS } from '../composables/useInvoiceItemGroups'
import { useInvoiceStockShortage } from '../composables/useInvoiceStockShortage'
import { useInvoiceProductionMaterials } from '../composables/useInvoiceProductionMaterials'
import { getInvoiceEditorInventory } from '@/api/invoice'
import { hiddenPricePrecision } from '../composables/invoiceSettlement'
import { confirmDanger, isFeedbackCancelled } from '@/utils/feedback'
const props = defineProps({
  editor: Object,
  money: Function,
  canPasteImport: Boolean,
  pasteImportDisabledReason: String,
})
defineEmits(['paste'])
const e = reactive(props.editor),
  activeRow = ref(null),
  selected = ref([]),
  outboundFilter = ref('all')
const stockProps = reactive({
  invoiceId: computed(() => e.form.id),
  active: computed(() => e.drawerVisible),
  items: computed(() => e.hairItems),
})
const {
  onlyShortage,
  stockStatus,
  outboundStatus,
  filteredItems,
  unknownCount,
  loading: inventoryLoading,
  error: inventoryError,
  refreshInventory,
} = useInvoiceStockShortage(stockProps, getInvoiceEditorInventory)
const canAppend = computed(() =>
  e.form.item_groups.some((group) => group.key === e.activeGroupKey),
)
const pasteEnabled = computed(() => props.canPasteImport && canAppend.value)
const groupRows = computed(() =>
  e.activeGroupKey === ALL_ITEM_GROUPS
    ? e.hairItems
    : e.hairItems.filter((row) => row.group_key === e.activeGroupKey),
)
const visibleRows = computed(() =>
  filteredItems.value.filter(
    (row) =>
      groupRows.value.includes(row) &&
      (outboundFilter.value === 'all' ||
        outboundStatus(row).code === outboundFilter.value),
  ),
)
const historyRows = computed(() =>
  (e.form.presale_history || []).filter(
    (row) =>
      !onlyShortage.value &&
      (e.activeGroupKey === ALL_ITEM_GROUPS ||
        row.group_key === e.activeGroupKey) &&
      ['all', 'shipped'].includes(outboundFilter.value),
  ),
)
const outboundOptions = [
  ['all', '全部出库状态'],
  ['none', '未加入出库单'],
  ['allocated', '已加入待发货'],
  ['partial', '部分发货'],
  ['shipped', '已发货'],
  ['unknown', '状态待核对'],
]
const precise = (value) => hiddenPricePrecision(value) || props.money(value)
function select(row, value) {
  selected.value = value
    ? [...selected.value, row]
    : selected.value.filter((item) => item !== row)
}
async function removeRows(rows) {
  try {
    await confirmDanger('删除', `${rows.length} 行产品明细`)
    e.removeLines(rows)
    selected.value = []
  } catch (error) {
    if (!isFeedbackCancelled(error)) throw error
  }
}
const removeSelected = () => removeRows(selected.value)
const clearGroup = () => removeRows(groupRows.value)
function add() {
  e.addBlankLine()
  activeRow.value = e.hairItems.at(-1)
}
const { onQuantityChange: quantityChange } = useInvoiceProductionMaterials(
  e.updateLineTotal,
)
watch([() => e.activeGroupKey, onlyShortage, outboundFilter], () => {
  selected.value = []
})
watch(
  () => e.hairItems.length,
  () => {
    selected.value = selected.value.filter((row) => e.hairItems.includes(row))
    onlyShortage.value = false
    outboundFilter.value = 'all'
  },
)
watch(
  () => e.quantityErrorRow,
  (row) => {
    if (row && e.hairItems.includes(row)) {
      e.activeGroupKey = row.group_key || ALL_ITEM_GROUPS
      onlyShortage.value = false
      outboundFilter.value = 'all'
      activeRow.value = row
    }
  },
)
</script>
