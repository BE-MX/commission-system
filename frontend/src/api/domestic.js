import { newRequestKey } from '../utils/requestKey.js'
import { requestReviewsChanged } from '@/utils/domesticReviewEvents'
// 内贸订单 API（响应拦截器已解包信封，调用方取数用 res.data）
import { domesticClient } from './clients'

// 与后端 constants.py 同一套口径
export const PRODUCT_TYPE_LABELS = { cap: '头套', piece: '发片' }
export const ORDER_STATUS = [
  { value: 0, label: '草稿', tag: 'warning' },
  { value: 1, label: '生产中', tag: '' },
  { value: 2, label: '已完成', tag: 'success' },
  { value: 3, label: '已发货', tag: 'info' },
  { value: 4, label: '已终止', tag: 'danger' },
  { value: 5, label: '待审核', tag: 'warning' },
  { value: 6, label: '已驳回', tag: 'danger' },
]
export const ORDER_STATUS_LABELS = Object.fromEntries(ORDER_STATUS.map(s => [s.value, s.label]))
export const ORDER_STATUS_TAGS = Object.fromEntries(ORDER_STATUS.map(s => [s.value, s.tag]))
export const ITEM_STATUS_LABELS = { 0: '生产中', 1: '已完工', 2: '已发货' }

// 与后端 constants.SETTLE_MODES 同口径：credit 客户先下单后付款，余额可为负（欠款）
export const SETTLE_MODE_LABELS = { prepay: '先充值后下单', credit: '先下单后付款' }

// 明细图文四区：文字字段 + 对应图片字段，下单表单与详情抽屉共用这份定义
export const DETAIL_SECTIONS = [
  { key: 'hairstyle', imageKey: 'hairstyle_images', label: '发型', placeholder: '如：马姐旗袍直发' },
  { key: 'color', imageKey: 'color_images', label: '颜色', placeholder: '如：自然色' },
  { key: 'style_requirement', imageKey: 'style_images', label: '发型要求', placeholder: '如：精致到位，直接试戴直接卖' },
  { key: 'remark', imageKey: 'remark_images', label: '备注', placeholder: '如：鬓角宽一点' },
]

// ── 值域与路线 ──
export function getOptions() {
  return domesticClient.get('/options')
}

export function getProcessRoutes() {
  return domesticClient.get('/process-routes')
}

export function getDomesticRouteRules(routeId, config = {}) {
  return domesticClient.get(`/process-routes/${routeId}/rules`, { ...config, showLoading: false })
}

export function saveDomesticRouteRules(routeId, rules) {
  return domesticClient.put(`/process-routes/${routeId}/rules`, { rules })
}

export function saveDomesticRouteConfiguration(routeId, steps, rules) {
  return domesticClient.put(`/process-routes/${routeId}/configuration`, { steps, rules })
}

export function listProcessWorkers(processId) {
  return domesticClient.get('/process-workers', { params: { process_id: processId } })
}

// 报工幂等键：提交失败重试时复用同一个值，服务端不会重复累加数量
export function newRequestId() { return newRequestKey() }

// ── 客户 ──
export function listCustomers(params, config = {}) {
  return domesticClient.get('/customers', { ...config, params })
}

// 客户表单下拉值域（来源/门店类型/等级/客户状态字典 + 归属销售用户）
export function getCustomerOptions() {
  return domesticClient.get('/customers/options')
}

// 《莱莎客户信息录入表》批量导入（仅 domestic:admin）
export function importCustomers(file) {
  const form = new FormData()
  form.append('file', file)
  return domesticClient.post('/customers/import', form, { headers: { 'Content-Type': 'multipart/form-data' } })
}

export function createCustomer(data) {
  return domesticClient.post('/customers', data)
}

export function updateCustomer(id, data) {
  return domesticClient.put(`/customers/${id}`, data)
}

// 从公海认领：归属给自己，仅重置跟进倒计时，订单倒计时不重置；有可用余额时受保护
export function claimCustomer(id) {
  return domesticClient.post(`/customers/${id}/claim`)
}

export function deleteCustomer(id) {
  return domesticClient.delete(`/customers/${id}`)
}

// 充值改为「申请+审核」：必须附银行流水/转账截图（图片或 PDF），审核通过才入账
export function rechargeCustomer(id, { amount, remark, request_id, file }) {
  const form = new FormData()
  form.append('amount', amount)
  form.append('request_id', request_id)
  if (remark) form.append('remark', remark)
  form.append('file', file)
  return requestReviewsChanged(domesticClient.post(`/customers/${id}/recharges`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }))
}

// 期初初始化（仅 admin，且无流水时才可用）与临时调整（余额增减/等级覆盖，审核通过后生效）
export function initializeCustomer(id, data) {
  return domesticClient.post(`/customers/${id}/initialize`, data)
}

export function adjustCustomer(id, data) {
  return requestReviewsChanged(domesticClient.post(`/customers/${id}/adjust`, data))
}

export function uploadAdjustmentVoucher(id, file, onProgress, signal) {
  const form = new FormData()
  form.append('file', file)
  return domesticClient.post(`/customers/${id}/adjustment-vouchers`, form, {
    timeout: 300000, showLoading: false, signal,
    onUploadProgress: event => { if (event.total) onProgress(Math.round(event.loaded * 100 / event.total)) },
  })
}

// ── 充值/调整申请审核 ──
export function listCustomerRequests(params, config = {}) {
  return domesticClient.get('/customer-requests', { ...config, params })
}

export function approveCustomerRequest(id, remark) {
  return requestReviewsChanged(domesticClient.post(`/customer-requests/${id}/approve`, { remark: remark || null }))
}

export function rejectCustomerRequest(id, remark) {
  return requestReviewsChanged(domesticClient.post(`/customer-requests/${id}/reject`, { remark: remark || null }))
}

export function withdrawCustomerRequest(id) {
  return requestReviewsChanged(domesticClient.post(`/customer-requests/${id}/withdraw`))
}

export function resubmitCustomerRequest(id, data, file) {
  const form = new FormData()
  form.append('data', JSON.stringify(data))
  if (file) form.append('file', file)
  return requestReviewsChanged(domesticClient.post(`/customer-requests/${id}/resubmit`, form))
}

export function withdrawOrderReview(id, review_version) {
  return requestReviewsChanged(domesticClient.post(`/orders/${id}/withdraw-review`, { review_version }))
}

// 凭证走鉴权端点，<img>/新窗口不带 token —— 取 blob 转 object URL（同参考图做法）
export async function fetchVoucherBlob(requestId) {
  const res = await domesticClient.get(`/customer-requests/${requestId}/voucher`, { responseType: 'blob' })
  return { url: URL.createObjectURL(res.data), isImage: (res.data.type || '').startsWith('image/') }
}

const adjustmentVoucherBlob = (url, signal) => domesticClient.get(url, {
  responseType: 'blob', showLoading: false, suppressToast: true, signal,
}).then(res => res.data)

export const fetchRequestAdjustmentVoucher = (requestId, index, signal) =>
  adjustmentVoucherBlob(`/customer-requests/${requestId}/adjustment-vouchers/${index}`, signal)

export const fetchLedgerAdjustmentVoucher = (customerId, ledgerId, index, signal) =>
  adjustmentVoucherBlob(`/customers/${customerId}/balance-ledger/${ledgerId}/adjustment-vouchers/${index}`, signal)

export function listCustomerBalanceLedger(id, params, config = {}) {
  return domesticClient.get(`/customers/${id}/balance-ledger`, { ...config, params, showLoading: false })
}

// ── 产品与工艺映射 ──
export function listProducts(params, config = {}) {
  return domesticClient.get('/products', { ...config, params })
}

export function updateProductBasePrice(productId, originalPrice) {
  return domesticClient.put(`/products/${productId}/base-price`, { original_price: originalPrice })
}

export function getProductBasePriceImpact(productId) {
  return domesticClient.get(`/products/${productId}/base-price-impact`)
}

export function deleteProductBasePrice(productId) {
  return domesticClient.delete(`/products/${productId}/base-price`)
}

export function quoteDomesticPrices(data) {
  return domesticClient.post('/pricing/quote', data)
}

export function rebindProductRoute(productId, routeId) {
  return domesticClient.put(`/products/${productId}/route`, { route_id: routeId })
}

export function listCraftRoutes() {
  return domesticClient.get('/craft-routes')
}

export function upsertCraftRoute(data) {
  return domesticClient.post('/craft-routes', data)
}

export function deleteCraftRoute(id) {
  return domesticClient.delete(`/craft-routes/${id}`)
}

// ── 订单 ──
export function createOrder(data, config) {
  return domesticClient.post('/orders', data, config)
}

export function listOrders(params, config = {}) {
  return domesticClient.get('/orders', { ...config, params, showLoading: false })
}

export function getOrder(id) {
  return domesticClient.get(`/orders/${id}`)
}

export function exportOrder(orderId) {
  return domesticClient.get(`/orders/${orderId}/export`, { responseType: 'blob' })
}

export function addDraftOrderItem(orderId, data) {
  return domesticClient.post(`/orders/${orderId}/items`, data, { params: { draft_only: true } })
}

export function updateOrder(id, data) {
  return domesticClient.put(`/orders/${id}`, data)
}

export function submitDraftOrder(id, data, config) {
  return domesticClient.post(`/orders/${id}/submit`, data, config)
}

// 优惠价订单审核：approve=通过并扣款生效；reject=驳回（remark 必填）
export function reviewOrder(id, decision, remark, review_version) {
  return domesticClient.post(`/orders/${id}/review`, { decision, remark: remark || null, review_version })
}

export function terminateOrder(id, reason) {
  return domesticClient.post(`/orders/${id}/status`, { status: 4, reason })
}

export function deleteOrder(id) {
  return domesticClient.delete(`/orders/${id}`)
}

// 订单进度小程序码：从任一明细生成，微信扫码免登录看完整订单
export function getItemWxacode(itemId) {
  return domesticClient.get(`/items/${itemId}/wxacode`)
}

// ── 明细 ──
export function updateOrderItem(itemId, data) {
  return domesticClient.put(`/items/${itemId}`, data)
}

export function deleteOrderItem(itemId) {
  return domesticClient.delete(`/items/${itemId}`)
}

export function attachItemRoute(itemId, routeId) {
  return domesticClient.post(`/items/${itemId}/attach-route`, { route_id: routeId })
}

export function terminateOrderItem(itemId, reason, qty, requestId) {
  return domesticClient.post(`/items/${itemId}/terminate`, { reason, qty, request_id: requestId })
}

export function skipAllOrderProcesses(orderId, data) {
  return domesticClient.post(`/orders/${orderId}/skip-all`, data)
}

export function shipItem(itemId, data) {
  return domesticClient.post(`/items/${itemId}/ship`, data)
}

export function getPrintCard(itemId) {
  return domesticClient.get(`/items/${itemId}/print-card`)
}

export function getItemUnitQrcodes(itemId, params) {
  return domesticClient.get(`/items/${itemId}/unit-qrcodes`, { params })
}

// ── 报工 ──
export function listReports(params) {
  return domesticClient.get('/reports', { params })
}

export function submitReport(data) {
  return domesticClient.post('/reports', data)
}

export function revokeReport(logId) {
  return domesticClient.post('/reports/revoke', { log_id: logId })
}

export function skipDomesticStep(data) {
  return domesticClient.post('/reports/skip', data)
}

export function revokeDomesticSkip(id) {
  return domesticClient.post(`/reports/skip/${id}/revoke`)
}

export function listDomesticSkips(itemId) {
  return domesticClient.get('/reports/skips', { params: { item_id: itemId } })
}

// ── 参考图 ──
export function uploadImage(file) {
  const form = new FormData()
  form.append('file', file)
  return domesticClient.post('/images', form, { headers: { 'Content-Type': 'multipart/form-data' } })
}

// 图片走鉴权端点，浏览器 <img src> 不带 token —— 一律取 blob 再转 object URL
// （同 aftersales 证据图的做法，见 memory feedback_iframe-auth-vhtml）
export async function fetchImageBlobUrl(path) {
  const res = await domesticClient.get(`/images/${path}`, { responseType: 'blob' })
  return URL.createObjectURL(res.data)
}

// 打印文档要塞进 iframe，blob URL 在跨文档场景不可靠，一律转 data URL
export async function fetchImageDataUrl(path) {
  const res = await domesticClient.get(`/images/${path}`, { responseType: 'blob' })
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result)
    reader.onerror = reject
    reader.readAsDataURL(res.data)
  })
}

export function getCustomerRequestPendingCount(config = {}) {
  return domesticClient.get('/customer-requests/pending-count', { ...config, showLoading: false, suppressToast: true })
}

// 按当前已应用筛选导出全部订单明细（不分页）。
export function exportOrderDetails(params) {
  return domesticClient.get('/orders/export-details', { params, responseType: 'blob' })
}

// Unit delivery and receipt reconciliation.
export const getShipmentCandidates = customer_id => domesticClient.get('/shipment-candidates', { params: { customer_id } })
export const getCustomerDelivery = id => domesticClient.get(`/customers/${id}/delivery`)
export const createShipment = data => domesticClient.post('/shipments', data)
export const receiveShipment = (id, data) => domesticClient.post(`/shipments/${id}/receive`, data)
export const cancelShipment = id => domesticClient.post(`/shipments/${id}/cancel`)
export function createDomesticReceipt(id, data, file) {
  const form = new FormData()
  form.append('data', JSON.stringify(data)); form.append('file', file)
  return requestReviewsChanged(domesticClient.post(`/customers/${id}/receipts`, form))
}
export const allocateDomesticReceipt = (id, data) => domesticClient.post(`/customer-requests/${id}/allocate`, data)

export const getDeliveryCustomers = (keyword = '') => domesticClient.get('/delivery-customers', { params: { keyword } })

export const allocateDomesticRecharge = (customerId, ledgerId, data) => domesticClient.post(`/customers/${customerId}/recharges/${ledgerId}/allocate`, data)
