import { invoiceClient as request } from './clients'

// 后端统一 {code,message,data} 信封，拦截器返回整个信封，这里取业务数据
const unwrap = promise => promise.then(res => (res && res.data !== undefined ? res.data : res))

export const getInvoiceEditorInventory = id => unwrap(request.get(`/invoices/${id}/editor-inventory`, {
  showLoading: false, suppressToast: true,
}))

export const getInvoiceRelatedDetail = (id, source = '', config = {}) => unwrap(request.get(
  `/invoices/${id}/related-detail${source ? `/${source}` : ''}`,
  { showLoading: false, suppressToast: true, timeout: 300000, ...config },
))
export const getDocumentAnomalies = (config = {}) => unwrap(request.get('/document-anomalies', {
  showLoading: false, suppressToast: true, ...config,
}))
export const getOutboundProblems = (params, config = {}) => unwrap(request.get('/document-anomalies/outbound', {
  showLoading: false, suppressToast: true, ...config, params,
}))

export function getInvoiceAssignees() {
  return unwrap(request.get('/delegations/assignees', { showLoading: false }))
}

export function getInvoiceDelegateGrants(userId) {
  return unwrap(request.get(`/delegations/users/${userId}`, { showLoading: false }))
}

export function updateInvoiceDelegateGrants(userId, salesUserIds, receiptSalesUserIds) {
  return unwrap(request.put(`/delegations/users/${userId}`, {
    sales_user_ids: salesUserIds,
    ...(receiptSalesUserIds === undefined ? {} : { receipt_sales_user_ids: receiptSalesUserIds }),
  }, { loadingText: '正在保存代办授权...' }))
}

export function searchInvoiceCustomers(params, config = {}) {
  return unwrap(request.get('/customers/search', { ...config, params, showLoading: false }))
}

export function searchInvoiceCustomerOptions(params) {
  return unwrap(request.get('/customers/options', { params, showLoading: false }))
}

export function verifyInvoiceCustomer(params) {
  return unwrap(request.get('/customers/availability', {
    params, showLoading: false, suppressToast: true, timeout: 35000,
  }))
}

// 搜索不到客户时（OKKI 镜像同步延迟），按公司名从 OKKI 拉取该客户最新资料（含负责人）
export function syncInvoiceCustomerFromOkki(data) {
  return unwrap(request.post('/customers/sync-from-okki', data, { loadingText: '正在从 OKKI 同步客户...' }))
}

export const previewInvoiceCustomerReconcile = id => unwrap(request.post(
  `/invoices/${id}/customer-reconcile/preview`, {}, { showLoading: false, suppressToast: true, timeout: 300000 },
))
export const confirmInvoiceCustomerReconcile = (id, confirmation) => unwrap(request.post(
  `/invoices/${id}/customer-reconcile/confirm`, { confirmation }, { showLoading: false, suppressToast: true, timeout: 300000 },
))

// 联系人维度搜客户（与公司筛选联动）；private_only=仅私海
export function searchInvoiceCustomerContacts(params) {
  return unwrap(request.get('/customers/contacts', { params, showLoading: false }))
}

export function suggestInvoiceNo(params) {
  return unwrap(request.get('/invoices/suggest-no', { params, showLoading: false }))
}

export function checkInvoiceNo(params) {
  return unwrap(request.get('/invoices/check-no', { params, showLoading: false }))
}

// 同业务员同类型的上一张订单号（下单页红色提醒）
export function getPreviousInvoiceNo(params) {
  return unwrap(request.get('/invoices/previous-no', { params, showLoading: false }))
}

// 具有「跟单员」角色的在职用户（指定跟单员下拉）
export function getInvoiceMerchandisers() {
  return unwrap(request.get('/invoices/merchandiser-options', { showLoading: false }))
}

export function getCustomerContactDefaults(customerId, excludeOrderId) {
  return unwrap(request.get('/customers/contact-defaults', {
    params: { customer_id: customerId, ...(excludeOrderId ? { exclude_order_id: excludeOrderId } : {}) },
    showLoading: false,
  }))
}

export function getInvoiceProductOptions(params) {
  return unwrap(request.get('/products/filter-options', { params, showLoading: false }))
}

export function matchInvoiceProduct(params) {
  return unwrap(request.get('/products/match', { params, showLoading: false }))
}

export function getInvoiceEntryOptions() {
  return unwrap(request.get('/products/entry-options', { showLoading: false }))
}

export function previewInvoiceImport(data) {
  return unwrap(request.post('/import/preview', data, {
    loadingText: '正在校验导入明细...',
  }))
}

export function previewInvoiceScreenshot(formData, orderType = 'stock') {
  return unwrap(request.post('/import/screenshot/preview', formData, {
    params: { order_type: orderType },
    headers: { 'Content-Type': 'multipart/form-data' },
    loadingText: 'AI 正在识别 OKKI 订单截图...',
  }))
}

export function resolveInvoiceScreenshot(data) {
  return unwrap(request.post('/import/screenshot/resolve', data, {
    loadingText: '正在重新校验识别结果...',
  }))
}

export function createInvoiceFromScreenshot(data) {
  return unwrap(request.post('/import/screenshot/create', data, {
    loadingText: '正在创建截图来源发票...',
  }))
}

export function listInvoices(params, config = {}) {
  return unwrap(request.get('/invoices', { ...config, params, showLoading: false }))
}

export function getInvoiceSummary(params, config = {}) {
  return unwrap(request.get('/invoices/summary', { ...config, params, showLoading: false }))
}

export function getStockMonthlyReport(month, config = {}) {
  return unwrap(request.get('/invoices/stock-monthly', { ...config, params: { month }, showLoading: false }))
}

export function downloadStockMonthlyExcel(month, team = '', config = {}) {
  return request.get('/invoices/stock-monthly/export', {
    params: team ? { month, team } : { month },
    responseType: 'blob',
    loadingText: '正在导出库存月报...',
    ...config,
  })
}

export function getInvoice(id) {
  return unwrap(request.get(`/invoices/${id}`))
}

export function createInvoice(data) {
  return unwrap(request.post('/invoices', data, { loadingText: '正在保存发票...' }))
}

export function updateInvoice(id, data) {
  return unwrap(request.put(`/invoices/${id}`, data, { loadingText: '正在保存发票...' }))
}

export function updateInvoiceItemGroups(id, data) {
  return unwrap(request.patch(`/invoices/${id}/item-groups`, data, { loadingText: '正在保存明细分组...' }))
}

export function updateInvoiceRemark(id, data) {
  return unwrap(request.patch(`/invoices/${id}/remark`, data, { showLoading: false, suppressToast: true }))
}

export function deleteInvoice(id) {
  return unwrap(request.delete(`/invoices/${id}`, { loadingText: '正在删除发票...' }))
}

export function previewInvoiceDeletion(id) {
  return unwrap(request.get(`/invoices/${id}/deletion`, { showLoading: false, timeout: 300000 }))
}

export function deleteInvoiceWithRelated(id, data) {
  return unwrap(request.post(`/invoices/${id}/deletion`, data, {
    showLoading: false, suppressToast: true, timeout: 300000,
  }))
}

export function validateInvoice(id, options = {}) {
  return unwrap(request.post(`/invoices/${id}/validate`, null, { loadingText: '正在校验发票...', ...options }))
}

export function syncInvoice(id, options = {}) {
  return unwrap(request.post(`/invoices/${id}/sync`, null, {
    showLoading: false, ...options, headers: { ...options.headers, Prefer: 'respond-async' },
  }))
}

export function getInvoiceSyncTask(id, options = {}) {
  return unwrap(request.get(`/invoices/${id}/sync-task`, { showLoading: false, ...options }))
}

export function resolveInvoiceSyncUncertain(id, data) {
  return unwrap(request.post(`/invoices/${id}/sync-uncertain/resolve`, data, {
    loadingText: '正在处理待核对状态...',
  }))
}

export function getInvoiceSyncLogs(id) {
  return unwrap(request.get(`/invoices/${id}/sync-logs`, { showLoading: false }))
}

// ── 价格 ─────────────────────────────────────────────

export function resolveInvoicePrice(params) {
  return unwrap(request.get('/price/resolve', { params, showLoading: false }))
}

export function listStdPrices(params, config = {}) {
  return unwrap(request.get('/price/std', { ...config, params, showLoading: false }))
}

export function upsertStdPrice(data) {
  return unwrap(request.post('/price/std', data, { loadingText: '正在保存价格...' }))
}

export function deleteStdPrice(id) {
  return unwrap(request.delete(`/price/std/${id}`))
}

export function searchAccessoryCandidates(params, config = {}) {
  return unwrap(request.get('/price/accessory-candidates', { ...config, params, showLoading: false }))
}

export function listAccessoryPrices(params, config = {}) {
  return unwrap(request.get('/price/accessories', { ...config, params, showLoading: false }))
}

export function saveAccessoryPrice(data) {
  return unwrap(request.post('/price/accessories', data, { loadingText: '正在保存配件价格...' }))
}

export function deleteAccessoryPrice(id) {
  return unwrap(request.delete(`/price/accessories/${id}`))
}

export function importPriceWorkbook(formData) {
  return unwrap(request.post('/price/import', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    loadingText: '正在导入价格表...',
  }))
}

export function listColorTypes(config = {}) {
  return unwrap(request.get('/price/color-types', { ...config, showLoading: false }))
}

export function upsertColorType(data) {
  return unwrap(request.post('/price/color-types', data))
}

export function deleteColorType(id) {
  return unwrap(request.delete(`/price/color-types/${id}`))
}

export function listCustomerRules(params, config = {}) {
  return unwrap(request.get('/price/customer-rules', { ...config, params, showLoading: false }))
}

export function getCustomerRule(customerId) {
  return unwrap(request.get(`/price/customer-rules/by-customer/${customerId}`, { showLoading: false }))
}

export function upsertCustomerRule(data) {
  return unwrap(request.post('/price/customer-rules', data, { loadingText: '正在保存规则...' }))
}

export function deleteCustomerRule(id) {
  return unwrap(request.delete(`/price/customer-rules/${id}`))
}

// ── 自定义产品 ────────────────────────────────────────

export function listCustomProducts(params, config = {}) {
  return unwrap(request.get('/custom-products', { ...config, params, showLoading: false }))
}

export function reconcileCustomProducts() {
  return unwrap(request.post('/custom-products/reconcile', null, { loadingText: '正在对账回填...' }))
}

// ── OKKI 推单设置 ─────────────────────────────────────

export function getXiaomanSettings() {
  return unwrap(request.get('/xiaoman/settings', { showLoading: false }))
}

export function updateXiaomanSettings(data) {
  return unwrap(request.put('/xiaoman/settings', data, { loadingText: '正在保存设置...' }))
}

export function resolveXiaomanProduct(params) {
  return unwrap(request.get('/xiaoman/settings/resolve-product', { params, showLoading: false }))
}

export function fetchXiaomanToken() {
  return unwrap(request.post('/xiaoman/settings/fetch-token', null, { loadingText: '正在向 OKKI 获取 Token...' }))
}

export function getXiaomanEnums() {
  return unwrap(request.get('/xiaoman/enums', { showLoading: false }))
}

// ── 回款日期修复 ──────────────────────────────────────

export function previewReceiptRepair(formData) {
  return unwrap(request.post('/receipt-repair/preview', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    loadingText: '正在匹配工作表...',
  }))
}

export function applyReceiptRepair(data) {
  return unwrap(request.post('/receipt-repair/apply', data, { loadingText: '正在写入修复...' }))
}

export function exportReceiptRepairUnmatched(data) {
  return request.post('/receipt-repair/export-unmatched', data, {
    responseType: 'blob',
    loadingText: '正在导出无法匹配清单...',
  })
}

// ── 导出 ─────────────────────────────────────────────

export function downloadInvoiceExcel(id, config = {}) {
  return request.get(`/invoices/${id}/export/excel`, {
    responseType: 'blob',
    loadingText: '正在导出 Excel...',
    ...config,
  })
}

export function downloadInvoicePdf(id, config = {}) {
  return request.get(`/invoices/${id}/export/pdf`, {
    responseType: 'blob',
    loadingText: '正在导出 PDF...',
    ...config,
  })
}

// 打印页在新标签打开不带 Authorization header，必须先鉴权取回 HTML 再本地打开
export function fetchInvoicePrintHtml(id) {
  return request.get(`/invoices/${id}/export/print`, { loadingText: '正在生成打印页...' })
}


export const saveInvoiceLinked = (id, body) => unwrap(request.post(`/invoices/${id}/linked-sync`, body))
export const getInvoiceLinked = (id, options = {}) => unwrap(request.get(`/invoices/${id}/linked-sync`, { showLoading: false, ...options }))
export const runInvoiceLinked = (id, operationId, recheck = false, options = {}) => unwrap(request.post(
  `/invoices/${id}/linked-sync/${operationId}/run`, null, { params: { recheck }, timeout: 300000, showLoading: false, ...options }))
export const closeInvoiceLinked = (id, operationId) => unwrap(request.post(`/invoices/${id}/linked-sync/${operationId}/close`))

export const resolveInvoiceLinked = (id, identity, body) => unwrap(request.post(`/invoices/${id}/linked-sync/${identity}/resolve`, body))

export const getInvoiceLifecycle = id => unwrap(request.get(`/invoices/${id}/lifecycle`, { showLoading: false }))
export const applyInvoiceLifecycle = (id, body) => unwrap(request.post(`/invoices/${id}/lifecycle`, body, { timeout: 180000, showLoading: false }))
