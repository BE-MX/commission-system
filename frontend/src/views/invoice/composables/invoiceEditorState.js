import { alibabaOrderError, alibabaOrderRequired, normalizeDiscount, paymentChannelError, paypalInvoiceError } from './invoiceSettlement.js'
import { currentBeijingDate } from '../../../utils/datetime.js'

export const INVOICE_NO_MAX_LENGTH = 64

export function inspectionRequirement(form) {
  return form.inspection_requirement ?? (form.okki_new_deal === 1 ? 'detail' : 'single')
}

export function invoiceRequiredIssues(form) {
  const issues = []
  const add = (field, label, message = `请填写${label}`) => issues.push({ field, label, message })
  const local = (form.transaction_route || form.transaction_mode) === 'local'
  const hasCustomer = Boolean(local ? form.local_customer_id : form.customer_id)
  if (!form.customer_grade) {
    add(hasCustomer ? 'customer_grade' : 'customer_id', hasCustomer ? '客户等级' : '客户与客户等级',
      hasCustomer ? '请选择客户等级' : '请先选择客户，再选择客户等级')
  }
  for (const [field, label] of [['contact_name', '联系人'], ['contact_phone', '电话'], ['contact_email', '邮箱'], ['delivery_address', '收货地址']]) {
    if (!String(form[field] || '').trim()) add(field, label)
  }
  if (!form.express_channel) add('express_channel', '快递渠道', '请选择快递渠道')
  else {
    const channelError = paymentChannelError(form.internal_payment_method, form.express_channel)
    if (channelError) add('express_channel', '快递渠道', channelError)
  }
  if (alibabaOrderRequired(form)) {
    const error = alibabaOrderError(form)
    if (error) add('alibaba_order_no', '阿里信保订单号', error)
  }
  const paypalError = paypalInvoiceError(form)
  if (paypalError) add('paypal_invoice_no', 'PayPal账单号', paypalError)
  return issues
}

export function screenshotOrderName(preview = {}) {
  const extracted = String(preview?.extraction?.order_name || '').trim()
  const patched = String(preview?.invoice_patch?.source_order_name || '').trim()
  return extracted || patched
}

export function screenshotInvoiceNo(preview = {}) {
  return screenshotOrderName(preview).slice(0, INVOICE_NO_MAX_LENGTH)
}

// Only the editor consumes the pending projection; other order readers keep contract quantities.
export function invoiceEditableItems(data = {}) {
  return data.presale_pending_items ?? data.items ?? []
}

export function presaleHistoryNeedsArchiving(data = {}) {
  return Array.isArray(data.presale_pending_items)
    && (data.presale_history || []).some(row => row.archived === false)
}

export function emptyInvoiceForm() {
  return {
    receipt_draft: null, receipt_uploading: false, receipt_proof_dirty: false,
    receipt_order_dirty: false, receipt_action_open: false, receipt_action_busy: false,
    receipt_remark_editing: false, receipt_remark_saving: false,
    presale_edit_blocked_reason: null, presale_history: [], presale_pending_items: null,
    local_deposit_amount: 0, local_deposit_charge: 0, commercial_source: 'unknown', is_private_order: false,
    local_customer_id: null, transaction_route: 'legacy', authority_epoch: null, commerce_status: 'draft', shadow_status: null,
    id: null, invoice_no: '', order_type: 'stock', sales_user_id: null, customer_id: '', customer_name: '',
    status: 'draft', sync_status: 'not_synced', sync_task: null, sync_error: null, synced_at: null,
    xiaoman_order_id: null, xiaoman_order_no: null, linked_sync_id: null,
    customer_grade: null,
    contact_name: '', contact_phone: '', contact_email: '', delivery_address: '',
    sales_user_name: '', sales_phone: '', sales_email: '',
    invoice_date: currentBeijingDate(), currency: 'USD', express_channel: '',
    merchandiser_id: null, merchandiser_name: '',
    shipping_fee: 0, surcharge_name: '', surcharge_amount: 0, payment_term: '',
    alibaba_order_no: '',
    paypal_invoice_no: '',
    internal_payment_method: '', internal_discount: 0, packaging_quantity: 0,
    internal_accessory: 0, internal_received: null, internal_balance: null,
    internal_shipping_type: '', okki_new_deal: 1, okki_free_shipping: 1,
    okki_first_return: 0, inspection_requirement: null, remark: '', delegate_read_only: false, delegate_portal_followup: false, source_type: 'manual', source_order_id: null,
    source_order_no: null, source_order_name: null, source_image_sha256: null,
    source_preview_token: null, items: [], item_groups: [], item_groups_version: null,
  }
}

export function normalizeHairRow(line = {}) {
  return {
    id: line.id || null,
    local_sku_id: line.local_sku_id || null, commercial_kind: line.commercial_kind || 'bulk',
    group_key: line.group_key || '',
    created_at: line.created_at || null,
    product_kind: 'hair',
    item_type: line.item_type || 'stock',
    product_id: line.product_id || null,
    sku_id: line.sku_id || null,
    custom_product_id: line.custom_product_id || null,
    product_name: line.product_name || '',
    stock_warning: line.stock_warning || '',
    available_stock: line.available_stock == null ? null : Number(line.available_stock),
    product_display: line.product_display || '',
    net_weight_grams: line.net_weight_grams || '',
    curl: line.curl || '',
    model: line.model || '',
    color: line.color || '',
    length: line.length || '',
    quantity: Number(line.quantity || 1),
    standard_price: line.standard_price == null ? null : Number(line.standard_price),
    customer_price: line.customer_price == null ? null : Number(line.customer_price),
    color_type_source: line.color_type_source || '',
    price_per_piece: line.price_per_piece == null ? null : Number(line.price_per_piece),
    discount_amount: normalizeDiscount(line.discount_amount),
    total_price: Number(line.total_price || 0),
    price_source: line.price_source || 'manual',
    semifinished_enabled: Boolean(line.semifinished_enabled),
    semifinished_plan: (line.semifinished_plan || []).map(item => ({ ...item, quantity_grams: Number(item.quantity_grams || 0) })),
    semifinished_loading: false,
    _importBatchFingerprint: line._importBatchFingerprint || '',
    options: { models: [], colors: [], sizes: [], units: [], all_models: [], all_colors: [], all_sizes: [], all_units: [] },
    matching: false,
    pricing: false,
  }
}

export function emptyHairRow(isProduction = false) {
  return {
    ...normalizeHairRow({ item_type: isProduction ? 'custom' : 'stock' }),
    quantity: null,
    discount_amount: null,
  }
}

export function isInvoicePlaceholder(row) {
  return row.product_kind !== 'accessory'
    && !row.id && !row.product_id && !row.sku_id && !row.custom_product_id
    && !row.product_name && !row.product_display && !row.model && !row.color
    && !row.length && !row.net_weight_grams && !row.curl
    && row.quantity == null && row.price_per_piece == null
    && (row.discount_amount == null || row.discount_amount === 0)
    && !row.total_price && !row.semifinished_enabled && !row.semifinished_plan?.length
    && !row._importBatchFingerprint
}

export function invoiceQuantityIssue(items, groups = []) {
  const index = items.findIndex(row => !isInvoicePlaceholder(row)
    && (!Number.isInteger(row.quantity) || row.quantity <= 0))
  if (index < 0) return null
  const row = items[index]
  const product = [row.product_name || row.product_display || row.model, row.color, row.length, row.net_weight_grams]
    .filter(Boolean).join(' / ') || '未填写产品规格'
  const group = groups.find(item => item.key === row.group_key)
  if (group) {
    const groupIndex = items.filter(item => !isInvoicePlaceholder(item) && item.group_key === group.key).indexOf(row) + 1
    return { row, message: `分组「${group.name}」第 ${groupIndex} 条明细（${product}）的数量必须填写正整数，已定位到该数量栏` }
  }
  return { row, message: `录入顺序第 ${index + 1} 条明细（${product}）的数量必须填写正整数，已定位到该数量栏` }
}

export function acceptSavedInvoiceLine(current, saved) {
  if (String(current.id) !== String(saved.id)) current.quantity_is_pending = false
  current.id = saved.id
  current.created_at = saved.created_at || current.created_at
}

export function buildInvoicePayload(form, hairDiscount = 0) {
  const draft = form.receipt_draft
  const payload = {
    receipt_draft: draft ? { amount: draft.amount == null ? null : String(draft.amount),
      purpose: draft.purpose || (form.order_type === 'presale' ? 'presale_deposit' : 'ordinary'),
      bank_charge: draft.bank_charge == null ? null : String(draft.bank_charge),
      collection_date: draft.collection_date || null, payment_type: draft.payment_type || null,
      attachment_ids: draft.attachment_ids || [], remark: draft.remark || "" } : null,
    invoice_no: (form.invoice_no || '').trim() || null, sales_user_id: form.sales_user_id,
    order_type: form.order_type, customer_id: form.customer_id, customer_name: form.customer_name,
    transaction_route: form.transaction_route || form.transaction_mode || 'legacy',
    expected_authority_epoch: form.authority_epoch ?? null,
    expected_commerce_version: form.commerce_version ?? null,
    local_customer_id: form.local_customer_id || null,
    ...((form.transaction_route || form.transaction_mode) === 'local' ? {
      local_deposit_amount: Number(form.local_deposit_amount || 0), local_deposit_charge: Number(form.local_deposit_charge || 0),
      commercial_source: form.commercial_source || 'unknown', is_private_order: Boolean(form.is_private_order),
    } : {}),
    customer_grade: form.customer_grade || null,
    contact_name: form.contact_name || null, contact_phone: form.contact_phone || null,
    contact_email: form.contact_email || null, delivery_address: form.delivery_address || null,
    sales_user_name: form.sales_user_name || null, sales_phone: form.sales_phone || null,
    sales_email: form.sales_email || null, invoice_date: form.invoice_date,
    merchandiser_id: form.merchandiser_id || null,
    currency: form.currency || 'USD', express_channel: form.express_channel || null,
    shipping_fee: form.order_type === 'presale' ? 0 : Number(form.shipping_fee || 0),
    surcharge_name: Number(form.surcharge_amount || 0) ? 'Handling Fee' : null,
    surcharge_amount: Number(form.surcharge_amount || 0), payment_term: form.payment_term || null,
    alibaba_order_no: !alibabaOrderRequired(form) && alibabaOrderError(form)
      ? null : String(form.alibaba_order_no || '').replace(/\s+/g, '') || null,
    paypal_invoice_no: (form.paypal_invoice_no || '').trim() || null,
    internal_payment_method: form.internal_payment_method || null, internal_discount: hairDiscount,
    packaging_quantity: Number(form.packaging_quantity || 0),
    internal_accessory: Number(form.internal_accessory || 0), internal_received: form.order_type === 'presale' ? null : form.internal_received,
    internal_balance: form.order_type === 'presale' ? null : form.internal_balance, internal_shipping_type: form.internal_shipping_type || null,
    okki_new_deal: form.okki_new_deal ?? null, okki_free_shipping: form.okki_free_shipping ?? null,
    okki_first_return: form.okki_first_return ?? null, remark: form.remark,
    inspection_requirement: inspectionRequirement(form),
    source_type: form.source_type || 'manual', source_order_id: form.source_order_id || null,
    source_order_no: form.source_order_no || null, source_order_name: form.source_order_name || null,
    source_image_sha256: form.source_image_sha256 || null,
    source_preview_token: form.source_preview_token || null,
    expected_groups_version: form.item_groups_version || null,
    item_groups: (form.item_groups || []).map((group, index) => ({
      key: String(group.key), name: String(group.name || '').trim(), sort_order: Number(group.sort_order || index + 1),
    })),
    items: form.items.filter(line => !isInvoicePlaceholder(line)).map(line => ({
      local_sku_id: line.local_sku_id || null, commercial_kind: line.commercial_kind || 'bulk',
      id: line.id || null, group_key: line.product_kind === 'accessory' ? null : line.group_key || null,
      product_kind: line.product_kind || 'hair', item_type: line.item_type,
      product_id: line.product_id, sku_id: line.sku_id, product_name: line.product_name,
      product_display: line.product_display, net_weight_grams: line.net_weight_grams,
      curl: line.curl || null, model: line.model || null, color: line.color,
      length: line.length, quantity: line.quantity, price_per_piece: line.price_per_piece,
      discount_amount: normalizeDiscount(line.discount_amount), price_source: line.price_source || 'manual',
      semifinished_enabled: Boolean(line.semifinished_enabled),
      semifinished_plan: line.semifinished_enabled
        ? (line.semifinished_plan || []).map(item => ({ material_id: item.material_id, quantity_grams: Number(item.quantity_grams) }))
        : [],
    })),
  }
  if (form.order_type === 'presale' && form.presale_edit_mode !== 'whole_order') {
    const expected = Object.fromEntries(form.items.filter(line => line.id && line.quantity_is_pending)
      .flatMap(line => {
        const history = (form.presale_history || []).find(row => String(row.id) === String(line.id) && row.archived === false)
        return history ? [[String(line.id), history.quantity]] : []
      }))
    if (Object.keys(expected).length) payload.expected_presale_shipped = expected
  }
  if (form.delegate_portal_followup) {
    delete payload.receipt_draft
    delete payload.internal_received
    delete payload.internal_balance
    delete payload.local_deposit_amount
    delete payload.local_deposit_charge
  }
  return payload
}
