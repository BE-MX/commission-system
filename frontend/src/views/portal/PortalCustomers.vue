<script setup>
import { computed, nextTick, onBeforeUnmount, ref, toRaw, watch } from 'vue'
import { View } from '@element-plus/icons-vue'
import DetailDrawer from '@/components/DetailDrawer.vue'
import TableTools from '@/components/TableTools.vue'
import { useListPage } from '@/composables/useListPage'
import { useTableView } from '@/composables/useTableView'
import { msgError } from '@/utils/feedback'
import { formatBeijingDate } from '@/utils/datetime'
import { useAuthStore } from '@/stores/auth'
import { portalAdminApi } from '@/api/portal'
import CustomerSettingsDialog from './CustomerSettingsDialog.vue'
import AccessActionDialog from './AccessActionDialog.vue'
import MappingDialog from './MappingDialog.vue'
import OnboardingDialog from './OnboardingDialog.vue'
import CatalogAccessDialog from './CatalogAccessDialog.vue'
import PriceWorkbenchDialog from './PriceWorkbenchDialog.vue'
import CatalogAccessMatrix from './CatalogAccessMatrix.vue'
import BindingReviewDialog from './BindingReviewDialog.vue'
import CustomerPortalConfiguration from './CustomerPortalConfiguration.vue'
import CustomerPortalNotes from './CustomerPortalNotes.vue'
import { CATALOG_GRADES, priceLabels } from './catalogAccessDraft.mjs'
import { accountStatuses } from './customerAccess.mjs'
import { ACCESS_STATUS } from './portalStatus'

const columnDefs = [
  { key: 'company', label: '客户公司' }, { key: 'status', label: '访问状态' },
  { key: 'capabilities', label: '客户能力' }, { key: 'sales-user', label: '负责业务员' },
  { key: 'catalog', label: '商品授权' }, { key: 'price', label: '定价' }, { key: 'notes', label: '注意事项' },
]
const { density, densityClass, visibleKeys, panelRef, isFullscreen, toggleFullscreen } = useTableView('portal-customers', columnDefs)
const capabilityText = row => row.capabilities.can_order ? '查价与下单' : row.capabilities.can_view_price ? '仅查价' : '仅查看目录'
// A deactivated or deleted salesperson has no name; keep the ID visible so ownership is still traceable.
const salesName = row => row.sales_user_name || `未知业务员（ID ${row.sales_user_id}）`
function seriesHighlights(summary) {
  const { families, visible_count: visible, published_total: total } = summary
  if (visible > 0 && visible === total) return '全部系列和等级'
  const count = group => Object.values(group.cells).reduce((total, cell) => total + cell.granted, 0)
  return [...families].sort((left, right) => count(right) - count(left)).slice(0, 2).map(group => {
    const grades = Object.keys(group.cells).map(key => CATALOG_GRADES[key]).filter(Boolean)
    return grades.length ? `${group.name}（${grades.join('/')}）` : group.name
  }).join('、') + (families.length > 2 ? `等 ${families.length} 个系列` : '')
}
const pageRefresh = { get value() { return { $el: panelRef.value?.querySelector('.action-bar button[aria-label="刷新"]:not([disabled])') } } }

const auth = useAuthStore(), listError = ref(''), detailError = ref(''), notice = ref('')
const detail = ref(null), detailVisible = ref(false), detailLoading = ref(false), accountPage = ref(1), accountPageSize = ref(20)
const deliveryOpen = ref(false), priceAccess = ref(null), priceSetup = ref(null)
let priceRefresh = Promise.resolve(), priceFocusSequence = 0
const canManagePrice = row => row.status !== 'review_required' && auth.hasPermission('portal_access:admin')
function openPrice(row, origin = 'detail') {
  ++priceFocusSequence
  priceRefresh = Promise.resolve()
  priceAccess.value = { id: row.id, company_display_name: row.company_display_name, origin,
    start: { missing: origin === 'list', itemIds: origin === 'setup' ? [...priceSetup.value.itemIds] : [] } }
}
function priceChanged(text, pricedIds) {
  priceRefresh = changed(text)
  const setup = priceSetup.value
  if (setup && setup.id === priceAccess.value?.id) {
    const priced = new Set(pricedIds)
    const itemIds = setup.itemIds.filter(id => !priced.has(id))
    priceSetup.value = itemIds.length ? { ...setup, itemIds } : null
  }
}
async function closePrice() {
  const closing = priceAccess.value
  priceAccess.value = null
  const current = ++priceFocusSequence
  await priceRefresh
  await nextTick()
  if (!closing || disposed || current !== priceFocusSequence || priceAccess.value || otherCustomerDialogOpen()) return
  const buttons = [...(pageRoot.value?.querySelectorAll('button[data-price-entry]') || [])]
  const entry = buttons.find(button => button.dataset.priceEntry === closing.origin && button.dataset.priceAccess === closing.id)
  const listFallback = [...(pageRoot.value?.querySelectorAll('button[data-portal-access]') || [])]
    .find(button => button.dataset.portalAccess === closing.id)
  const fallback = detailVisible.value && detail.value?.id === closing.id
    ? buttons.find(button => button.dataset.priceEntry === 'detail' && button.dataset.priceAccess === closing.id)
    : listFallback || pageRefresh.value?.$el
  const button = [entry, fallback].find(candidate => candidate?.isConnected && !candidate.disabled && candidate.getClientRects().length)
  button?.focus()
}
const copySource = ref(null), copyLoading = ref(false)
let copyGeneration = 0, copyController
function cancelCopy() { copyGeneration++; copyController?.abort(); copyLoading.value = false }
const action = ref(null), mappingAccess = ref(null), onboardingVisible = ref(false), catalogAccess = ref(null), bindingAccess = ref(null)
const otherCustomerDialogOpen = () => deliveryOpen.value || action.value || mappingAccess.value
  || onboardingVisible.value || catalogAccess.value || bindingAccess.value
watch(otherCustomerDialogOpen, open => { if (open) ++priceFocusSequence }, { flush: 'sync' })
let listController, detailController, listSequence = 0, detailSequence = 0, disposed = false, detailId = ''
const mappingTrigger = ref(null), pageRoot = ref(null), detailContent = ref(null), detailRefresh = ref(null), onboardingTrigger = ref(null)
let onboardingRefresh = Promise.resolve(), onboardingFocusSequence = 0, onboardingCreatedId = null
let actionRefresh = Promise.resolve(), actionFocusSequence = 0, actionRefreshed = false, actionDenied = false
let mappingRefresh = Promise.resolve(), mappingFocusSequence = 0
const catalogTrigger = ref(null), bindingTrigger = ref(null)
let reviewRefresh = Promise.resolve(), reviewFocusSequence = 0, reviewRefreshed = false, reviewDenied = false
function openReview(type) {
  ++reviewFocusSequence; reviewRefresh = Promise.resolve(); reviewRefreshed = false; reviewDenied = false
  const target = type === 'catalog' ? catalogAccess : bindingAccess
  target.value = { id: detail.value.id, company_display_name: detail.value.company_display_name }
}
function reviewChanged(text) { reviewRefreshed = true; reviewRefresh = Promise.resolve(changed(text)) }
function hideReviewPrivate() { reviewDenied = true; hideCustomerPrivate() }
async function closeReview(type) {
  const target = type === 'catalog' ? catalogAccess : bindingAccess, id = target.value?.id, denied = reviewDenied, refreshed = reviewRefreshed
  target.value = null
  const current = ++reviewFocusSequence
  await reviewRefresh
  await nextTick()
  if (!id || disposed || current !== reviewFocusSequence || catalogAccess.value || bindingAccess.value || action.value || mappingAccess.value || onboardingVisible.value) return
  let button
  if (detailVisible.value && detail.value?.id === id) {
    button = (type === 'catalog' ? catalogTrigger : bindingTrigger).value?.$el
    if (!button?.isConnected || button.disabled || !button.getClientRects().length) button = detailRefresh.value?.$el
  }
  else if (!detailVisible.value) button = denied && !refreshed ? pageRefresh.value?.$el : [...(pageRoot.value?.querySelectorAll('button[data-portal-access]') || [])].find(el => el.dataset.portalAccess === id) || pageRefresh.value?.$el
  if (button?.isConnected && !button.disabled) button.focus()
}
function openMapping() { ++mappingFocusSequence; mappingRefresh = Promise.resolve(); mappingAccess.value = { id: detail.value.id, company_display_name: detail.value.company_display_name } }
function mappingChanged() { mappingRefresh = Promise.resolve(changed('')) }
async function closeMapping() {
  const id = mappingAccess.value?.id
  mappingAccess.value = null
  const current = ++mappingFocusSequence
  await mappingRefresh
  await nextTick()
  if (disposed || current !== mappingFocusSequence || !detailVisible.value || detail.value?.id !== id || mappingAccess.value || action.value || onboardingVisible.value || catalogAccess.value || bindingAccess.value) return
  const button = mappingTrigger.value?.$el
  if (button?.isConnected) button.focus()
}
const message = e => e?.response?.data?.message || '读取失败，请重试。'
const { list, total, page, pageSize, loading, searchForm, appliedSearchForm, hasPendingSearch, fetchList, handleSearch, handleReset, handlePageChange, handleSizeChange } = useListPage(async params => {
  const current = ++listSequence
  listController?.abort(); listController = new AbortController()
  list.value = []; total.value = 0; listError.value = ''
  try {
    const result = await portalAdminApi.customers(params, listController.signal)
    return !disposed && current === listSequence ? result : { items: [], total: 0 }
  } catch (e) {
    if (!disposed && current === listSequence) listError.value = message(e)
    return { items: [], total: 0 }
  }
}, { searchForm: { keyword: '', status: '' } })
const hasAppliedFilters = computed(() => Boolean(appliedSearchForm.value.keyword || appliedSearchForm.value.status))
async function loadDetail(id = detailId, pageNumber = accountPage.value) {
  if (!id) return
  const current = ++detailSequence
  detailController?.abort(); detailController = new AbortController()
  if (id !== detailId) detail.value = null
  detailId = id; accountPage.value = pageNumber; detailError.value = ''; detailLoading.value = true; detailVisible.value = true
  try {
    const data = await portalAdminApi.customer(id, { page: pageNumber, page_size: accountPageSize.value }, detailController.signal)
    if (!disposed && current === detailSequence) detail.value = data
  } catch (e) {
    if (!disposed && current === detailSequence) {
      detailError.value = message(e)
      if ([401, 403, 404].includes(e?.response?.status)) detail.value = null
    }
  }
  finally { if (current === detailSequence) detailLoading.value = false }
}
function openDetail(id) { notice.value = ''; priceSetup.value = null; loadDetail(id, 1) }
function clearDetail() { ++reviewFocusSequence; ++onboardingFocusSequence; ++actionFocusSequence; ++mappingFocusSequence; ++priceFocusSequence; ++detailSequence; detailController?.abort(); detail.value = null; detailError.value = ''; detailLoading.value = false; detailId = '' }
watch(detailVisible, value => { if (!value) clearDetail() })
function openAction(type, account = null) {
  ++actionFocusSequence; actionRefresh = Promise.resolve(); actionRefreshed = false; actionDenied = false
  notice.value = ''
  action.value = { type, access: structuredClone(toRaw(detail.value)), account: account && structuredClone(toRaw(account)) }
}
function changed(text) { notice.value = text; return Promise.all([fetchList(), detailId ? loadDetail() : undefined]) }
function actionChanged(text) { actionRefreshed = true; actionRefresh = Promise.resolve(changed(text)) }
function hideActionPrivate() { actionDenied = true; hideCustomerPrivate() }
function hideCustomerPrivate() {
  ++listSequence; listController?.abort(); list.value = []; total.value = 0; listError.value = ''; notice.value = ''
  detailVisible.value = false; clearDetail()
}
async function closeAction() {
  const closing = action.value, denied = actionDenied, refreshed = actionRefreshed
  action.value = null
  const current = ++actionFocusSequence
  await actionRefresh
  await nextTick()
  if (!closing || disposed || current !== actionFocusSequence || action.value || mappingAccess.value || onboardingVisible.value || catalogAccess.value || bindingAccess.value) return
  let button
  if (detailVisible.value && detail.value?.id === closing.access.id) {
    const buttons = [...(detailContent.value?.querySelectorAll('button[data-portal-action]') || [])]
    button = buttons.find(el => el.dataset.portalAction === closing.type && (el.dataset.portalAccount || '') === (closing.account?.id || '') && !el.disabled)
      || buttons.find(el => el.dataset.portalAction === 'createAccount' && !el.dataset.portalAccount && !el.disabled)
      || detailRefresh.value?.$el
  } else if (!detailVisible.value) {
    button = denied && !refreshed ? pageRefresh.value?.$el
      : [...(pageRoot.value?.querySelectorAll('button[data-portal-access]') || [])].find(el => el.dataset.portalAccess === closing.access.id) || pageRefresh.value?.$el
  }
  if (button?.isConnected && !button.disabled) button.focus()
}
async function openCopy(id) {
  if (copyLoading.value || onboardingVisible.value) return
  const current = ++copyGeneration
  copyController?.abort(); copyController = new AbortController(); copyLoading.value = true
  notice.value = ''
  const identity = auth.accessToken
  try {
    const source = await portalAdminApi.customer(id, { page: 1, page_size: 1 }, copyController.signal)
    if (disposed || current !== copyGeneration || identity !== auth.accessToken) return
    openOnboarding(); copySource.value = source
  } catch (e) { if (!disposed && current === copyGeneration && identity === auth.accessToken) { notice.value = message(e); msgError(notice.value) } }
  finally { if (current === copyGeneration) copyLoading.value = false }
}
function openOnboarding() { cancelCopy(); copySource.value = null; ++onboardingFocusSequence; onboardingRefresh = Promise.resolve(); onboardingCreatedId = null; onboardingVisible.value = true }
function created({ id, recovered, copied }) {
  notice.value = copied ? '客户访问已复制，新采购账号可使用邮箱和密码登录。' : recovered ? '已找到现有客户授权，请核对当前设置；此查询不证明先前命令执行结果。' : '客户授权草稿已创建。请核对后设置为启用，再创建采购账号。'
  onboardingCreatedId = id; onboardingRefresh = Promise.all([fetchList(), loadDetail(id, 1)])
}
async function closeOnboarding() {
  cancelCopy()
  onboardingVisible.value = false
  const current = ++onboardingFocusSequence, id = onboardingCreatedId
  await onboardingRefresh
  await nextTick()
  if (disposed || current !== onboardingFocusSequence || onboardingVisible.value || action.value || mappingAccess.value || catalogAccess.value || bindingAccess.value) return
  const button = id && detailVisible.value && detail.value?.id === id ? detailRefresh.value?.$el : !detailVisible.value ? onboardingTrigger.value?.$el : null
  if (button?.isConnected && !button.disabled) button.focus()
}
function clearPrivate() {
  cancelCopy()
  ++reviewFocusSequence; reviewRefresh = Promise.resolve()
  ++onboardingFocusSequence; onboardingRefresh = Promise.resolve(); onboardingCreatedId = null
  ++actionFocusSequence; actionRefresh = Promise.resolve()
  ++mappingFocusSequence; mappingRefresh = Promise.resolve()
  ++listSequence; listController?.abort(); list.value = []; total.value = 0; listError.value = ''; notice.value = ''; deliveryOpen.value = false; priceAccess.value = null; priceSetup.value = null; copySource.value = null; action.value = null; mappingAccess.value = null; onboardingVisible.value = false; catalogAccess.value = null; bindingAccess.value = null
  detailVisible.value = false; clearDetail()
}
watch(() => [auth.accessToken, auth.user], clearPrivate)
onBeforeUnmount(() => { disposed = true; clearPrivate() })
</script>

<template>
  <section ref="pageRoot" class="portal-page portal-customers">
    <div class="portal-aurora lg-aurora" aria-hidden="true"><div class="lg-aurora__blob lg-aurora__blob--gold" /><div class="lg-aurora__blob lg-aurora__blob--amber" /><div class="lg-aurora__blob lg-aurora__blob--peach" /></div>
    <header class="page-header"><div><h2>客户访问与采购账号</h2><p>管理客户查价、下单和登录资格，变更按方舟当前客户归属生效。</p></div></header>
    <div ref="panelRef" class="table-card portal-panel">
      <FilterBar label="客户访问筛选" :loading="loading" :pending="hasPendingSearch" @search="handleSearch" @reset="handleReset">
        <el-input v-model="searchForm.keyword" maxlength="100" clearable aria-label="搜索客户" placeholder="公司名称或完整 OKKI 公司 ID" class="filter-w-lg" />
        <el-select v-model="searchForm.status" aria-label="访问状态" placeholder="全部状态" clearable class="filter-w-sm"><el-option v-for="(entry, value) in ACCESS_STATUS" :key="value" :label="entry.label" :value="value" /></el-select>
      </FilterBar>
      <div class="action-bar">
        <GlassButton v-permission="'portal_access:admin'" ref="onboardingTrigger" variant="primary" left-icon="Plus" @click="openOnboarding">开通客户门户</GlassButton>
        <TableTools v-model:visible-keys="visibleKeys" v-model:density="density" :columns="columnDefs" :fullscreen="isFullscreen" :loading="loading" @refresh="fetchList" @fullscreen="toggleFullscreen" />
      </div>
      <el-alert v-if="listError" :title="listError" type="error" :closable="false" show-icon class="panel-alert" />
      <el-table v-loading="loading" :data="list" border class="list-table" :class="densityClass" :max-height="isFullscreen ? undefined : 640" v-sticky-scrollbar>
        <template #empty><el-empty v-if="!loading && !listError" :image-size="96" :description="hasAppliedFilters ? '没有符合条件的客户授权' : '暂无数据'"><GlassButton v-if="hasAppliedFilters" left-icon="RefreshLeft" @click="handleReset">重置筛选</GlassButton></el-empty></template>
        <el-table-column v-if="visibleKeys.includes('company')" prop="company_display_name" label="客户公司" min-width="144" max-width="360">
          <template #default="{ row }"><strong class="company-name">{{ row.company_display_name }}</strong><small class="summary-line">方舟客户 {{ row.canonical_customer_id }}</small></template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('status')" prop="status" label="访问状态" min-width="132" max-width="180"><template #default="{ row }"><StatusBadge :value="row.status" :dictionary="ACCESS_STATUS" effect="plain" /></template></el-table-column>
        <el-table-column v-if="visibleKeys.includes('capabilities')" label="客户能力" min-width="132" max-width="220" :sort-by="capabilityText" show-overflow-tooltip><template #default="{ row }">{{ capabilityText(row) }}</template></el-table-column>
        <el-table-column v-if="visibleKeys.includes('sales-user')" label="负责业务员" min-width="148" max-width="180" :sort-by="salesName" show-overflow-tooltip><template #default="{ row }">{{ salesName(row) }}</template></el-table-column>
        <el-table-column v-if="visibleKeys.includes('catalog')" prop="catalog_summary.visible_count" label="商品授权" min-width="170">
          <template #default="{ row }">
            <el-popover :width="404" placement="top-start" :trigger="['hover', 'focus']" :show-after="250" teleported popper-class="portal-catalog-popover">
              <template #reference><GlassButton variant="link" @click="openDetail(row.id)">{{ row.catalog_summary.visible_count }} 个可见</GlassButton></template>
              <CatalogAccessMatrix :families="row.catalog_summary.families" />
            </el-popover>
            <small v-if="row.catalog_summary.retained_count" class="summary-line">保留 {{ row.catalog_summary.retained_count }} 个已下架</small>
            <small v-if="row.catalog_summary.families.length" class="summary-line series-summary" :title="seriesHighlights(row.catalog_summary)">{{ seriesHighlights(row.catalog_summary) }}</small>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('price')" prop="price_summary.specific_count" label="定价" min-width="125">
          <template #default="{ row }">
            <strong>{{ priceLabels[row.price_summary.method] }}</strong>
            <small v-if="row.price_summary.method === 'specific'" class="summary-line">{{ row.price_summary.specific_count }}/{{ row.catalog_summary.visible_count }} 个</small>
            <small v-if="row.price_summary.missing_specific_count" class="summary-line price-warning">
              另 {{ row.price_summary.missing_specific_count }} 个未设专属价，按标准价
              <GlassButton v-if="canManagePrice(row)" v-permission="'portal_access:admin'" variant="link" link-tone="warning"
                data-price-entry="list" :data-price-access="row.id" @click="openPrice(row, 'list')">去设价</GlassButton>
            </small>
            <small v-else-if="row.price_summary.method === 'specific' && row.price_summary.has_customer_rule && row.price_summary.without_specific_count" class="summary-line">其余按客户规则</small>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('notes')" prop="note_summary.latest.created_at" label="注意事项" min-width="155">
          <template #default="{ row }">
            <template v-if="row.note_summary.latest">
              <span class="note-preview" :title="row.note_summary.latest.content">{{ row.note_summary.latest.content }}</span>
              <small class="summary-line">{{ row.note_summary.latest.author }} · {{ formatBeijingDate(row.note_summary.latest.created_at) }} · 共 {{ row.note_summary.count }} 条</small>
            </template>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" fixed="right" min-width="120" max-width="220" class-name="table-action-column" :sortable="false"><template #default="{ row }"><GlassButton v-permission="'portal_access:read'" variant="link" :left-icon="View" :data-portal-access="row.id" @click="openDetail(row.id)">管理</GlassButton><GlassButton v-permission="'portal_access:admin'" variant="link" :disabled="row.status !== 'enabled' || copyLoading" @click="openCopy(row.id)" left-icon="Edit">复制</GlassButton></template></el-table-column>
      </el-table>
      <el-pagination class="pager" :current-page="page" :page-size="pageSize" :total="total" :page-sizes="[20, 50, 100]" layout="total, sizes, prev, pager, next" @current-change="handlePageChange" @size-change="handleSizeChange" />
    </div>
    <DetailDrawer v-model="detailVisible" title="客户访问与账号" :width="760" :loading="detailLoading" class="portal-customer-drawer">
      <div ref="detailContent">
      <el-alert v-if="detailError" :title="detailError" type="error" :closable="false" />
      <el-alert v-if="notice" :title="notice" type="info" :closable="false" />
      <template v-if="detail">
        <div class="drawer-title"><h3>{{ detail.company_display_name }}</h3><StatusBadge :value="detail.status" :dictionary="ACCESS_STATUS" effect="plain" /></div>
        <p>方舟客户 {{ detail.canonical_customer_id }} · 负责业务员 {{ salesName(detail) }}</p>
        <div class="drawer-title">
          <p>查价 {{ detail.capabilities.can_view_price ? '已允许' : '未允许' }} · 下单 {{ detail.capabilities.can_order ? '已允许' : '未允许' }}</p>
          <GlassButton ref="detailRefresh" variant="ghost" left-icon="Refresh" :disabled="detailLoading" @click="loadDetail()">刷新详情</GlassButton>
        </div>
        <el-alert v-if="detail.status === 'review_required'" title="客户身份或归属需要复核，普通启停不能解除此状态。" type="error" :closable="false" />
        <CustomerPortalConfiguration :detail="detail">
          <template #catalog>
            <GlassButton ref="catalogTrigger" :disabled="auth.hasPermission('portal_access:admin') && detail.status === 'review_required'"
              @click="openReview('catalog')">{{ auth.hasPermission('portal_access:admin') ? '管理商品授权' : '查看商品授权' }}</GlassButton>
          </template>
          <template #prices>
            <GlassButton data-price-entry="detail" :data-price-access="detail.id" @click="openPrice(detail)">{{ canManagePrice(detail) ? '管理商品价格' : '查看商品价格' }}</GlassButton>
          </template>
          <template #price-setup>
            <div v-if="priceSetup?.id === detail.id && (priceSetup.itemIds.length || priceSetup.restored) && canManagePrice(detail)"
              class="price-setup" role="status">
              <span v-if="priceSetup.itemIds.length">刚授权的 {{ priceSetup.itemIds.length }} 个商品还没有专属价。</span>
              <span v-if="priceSetup.restored">已恢复 {{ priceSetup.restored }} 个商品原有的专属价。</span>
              <GlassButton v-if="priceSetup.itemIds.length" v-permission="'portal_access:admin'" variant="primary"
                data-price-entry="setup" :data-price-access="detail.id" @click="openPrice(detail, 'setup')">给这 {{ priceSetup.itemIds.length }} 个商品设价</GlassButton>
            </div>
          </template>
        </CustomerPortalConfiguration>
        <CustomerPortalNotes :key="detail.id" :access-id="detail.id" :notes="detail.notes" @changed="changed('')" @denied="hideCustomerPrivate" />
        <h3>采购账号 <small>共 {{ detail.accounts.total }} 个</small></h3>
        <p>公司成员共享该公司的订单。账号密码、账号状态和成员关系均须有效。</p>
        <GlassButton v-permission="'portal_access:admin'" variant="primary" :disabled="detail.status !== 'enabled'"
          data-portal-action="createAccount" @click="openAction('createAccount')">创建采购账号</GlassButton>
        <el-empty v-if="!detail.accounts.items.length" :image-size="72" description="暂无采购账号，可在启用客户后创建账号" />
        <article v-for="account in detail.accounts.items" :key="account.id" class="account-card">
          <strong>{{ account.contact_name || '采购联系人' }}</strong><p>{{ account.email }}</p>
          <p>{{ accountStatuses[account.status] || '状态待核实' }} · {{ account.password_configured ? '已设置密码' : '待设置密码' }} · 成员{{ accountStatuses[account.membership_status] || account.membership_status }}</p>
          <div v-permission="'portal_access:admin'" class="actions">
            <GlassButton data-portal-action="account" :data-portal-account="account.id" @click="openAction('account', account)">{{ account.status === 'active' ? '停用账号' : '恢复账号' }}</GlassButton>
            <GlassButton data-portal-action="password" :data-portal-account="account.id" @click="openAction('password', account)">设置密码</GlassButton>
          </div>
        </article>
        <el-pagination class="pager" :current-page="accountPage" v-model:page-size="accountPageSize" :page-sizes="[20, 50, 100]" :total="detail.accounts.total" layout="total, sizes, prev, pager, next" @current-change="value => loadDetail(detailId, value)" @size-change="loadDetail(detailId, 1)" />
        <h3>其他设置</h3>
        <div class="actions">
          <span v-permission="'portal_access:admin'" class="actions">
            <GlassButton :disabled="detail.status === 'review_required'" data-portal-action="access" @click="openAction('access')">设置客户访问</GlassButton>
            <GlassButton @click="deliveryOpen = true">客户地址</GlassButton>
            <GlassButton ref="bindingTrigger" @click="openReview('binding')">归属与身份复核</GlassButton>
          </span>
          <GlassButton v-permission="'portal_mapping:read'" @click="$router.push({ name: 'PortalCustomerPreview', params: { accessId: detail.id } })">预览客户目录</GlassButton>
          <GlassButton ref="mappingTrigger" v-permission="'portal_mapping:read'" @click="openMapping">型号颜色映射</GlassButton>
        </div>
      </template>
      <GlassButton v-else-if="!detailLoading" left-icon="Refresh" @click="loadDetail()">刷新详情</GlassButton>
      </div>
    </DetailDrawer>
    <BindingReviewDialog v-if="bindingAccess" :access="bindingAccess" @close="closeReview('binding')" @changed="reviewChanged" @denied="hideReviewPrivate" />
    <CustomerSettingsDialog v-if="deliveryOpen && detail" :access="detail" @close="deliveryOpen = false" @changed="changed" />
    <CatalogAccessDialog v-if="catalogAccess" :access="catalogAccess" @close="closeReview('catalog')" @changed="reviewChanged" @denied="hideReviewPrivate" @price-setup="priceSetup = $event" />
    <PriceWorkbenchDialog v-if="priceAccess" :access="priceAccess" :start="priceAccess.start" @close="closePrice" @changed="priceChanged" @denied="hideCustomerPrivate" />
    <OnboardingDialog v-if="onboardingVisible" :key="copySource?.id || 'new'" :source="copySource" @close="closeOnboarding" @created="created" @denied="hideCustomerPrivate" />
    <MappingDialog v-if="mappingAccess" :access="mappingAccess" @close="closeMapping" @changed="mappingChanged" />
    <AccessActionDialog v-if="action" :access="action.access" :action="action.type" :account="action.account" @close="closeAction" @changed="actionChanged" @denied="hideActionPrivate" />
  </section>
</template>

<style scoped src="./portal-page.css"></style>
<style scoped>
.panel-alert { margin: 12px 14px 0; width: auto; }
p, small { color: var(--text-secondary); overflow-wrap: anywhere; }
.drawer-title { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
h3 { margin: 20px 0 8px; font-family: var(--font-display); font-size: 15px; font-weight: 700; color: var(--text-primary); }
.drawer-title h3 { margin: 0; }
.price-setup { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; padding: 8px 10px; margin-top: 8px; background: var(--tag-warning-bg); color: var(--color-warning-text); border-radius: var(--card-radius); }
.el-alert { margin-bottom: 12px; }
.account-card { border: 1px solid var(--border-color); padding: 14px 16px; border-radius: var(--card-radius); margin: 12px 0; font-size: 13px; background: var(--card-bg); }
.account-card p { margin: 6px 0; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
.actions .actions { margin: 0; }
.company-name, .summary-line { display: block; white-space: normal; overflow-wrap: anywhere; }
.series-summary { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.price-warning { color: var(--color-warning-text); }
.note-preview { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; white-space: pre-line; overflow-wrap: anywhere; }
.portal-customers, .portal-panel { min-width: 0; }
</style>
<style>
.portal-catalog-popover { max-width: calc(100vw - 24px); }
@media (max-width: 600px) {
  .el-drawer.portal-customer-drawer { max-width: 100vw; }
}
</style>
