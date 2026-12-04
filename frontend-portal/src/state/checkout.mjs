import { PortalError } from '../api/client.mjs'

const blankDelivery = () => ({ contact_name: '', phone: '', address_line1: '', address_line2: '', city: '', region: '', postal_code: '', country_code: '' })
const pending = status => ['submitting', 'checking', 'uncertain'].includes(status)
const fail = (code, message) => { throw new PortalError(code, message) }
const exactLimit = limit => Number.isSafeInteger(limit) && limit >= 0 && limit < 100
const validLimit = limit => limit === '100+' || exactLimit(limit)
const freeze = value => {
  if (value && typeof value === 'object') { Object.values(value).forEach(freeze); Object.freeze(value) }
  return value
}
export function minimumQuantity(item) {
  const { min_order_qty: minimum, step_qty: step } = item
  if (!Number.isSafeInteger(minimum) || !Number.isSafeInteger(step) || minimum < 1 || step < 1) return null
  const value = Math.ceil(minimum / step) * step
  return value <= 10000 ? value : null
}
export function quantityFor(item, raw) {
  if (!(typeof raw === 'number' || typeof raw === 'string') || !/^[1-9][0-9]*$/.test(String(raw))) fail('INVALID_QUANTITY', 'Enter a whole quantity greater than zero.')
  const value = Number(raw)
  if (!Number.isSafeInteger(value) || value > 10000 || minimumQuantity(item) === null || value < item.min_order_qty || value % item.step_qty) {
    fail('INVALID_QUANTITY', `Request at least ${minimumQuantity(item) ?? 'the minimum'} in multiples of ${item.step_qty}, up to 10,000.`)
  }
  return value
}
export function additionalQuantity(item, lines) {
  if (!exactLimit(item.max_order_qty)) return item.max_order_qty === '100+' ? '100+' : null
  const minimum = minimumQuantity(item)
  if (minimum === null) return 0
  const existing = lines.find(line => line.item_id === item.item_id)?.quantity ?? 0
  const remaining = Math.floor((item.max_order_qty - existing) / item.step_qty) * item.step_qty
  return remaining >= minimum ? remaining : 0
}

export function additionalStockLabel(additional) {
  if (additional === '100+') return '100+ available at last check'
  if (additional === 0) return 'Last check: below the minimum to add'
  return exactLimit(additional) ? `Up to ${additional} more at last check` : ''
}

export function stockLimitLabel(limit) {
  if (limit === '100+') return '100+ available at last check'
  if (limit === 0) return 'Out of stock at last check'
  return exactLimit(limit) ? `Max ${limit} at last check` : ''
}

export function stockLimitFrom(error, itemId) {
  return error?.code === 'STOCK_CHANGED' ? error.issues?.find(issue => issue?.item_id === itemId &&
    issue.code === 'STOCK_CHANGED' && validLimit(issue.max_order_qty))?.max_order_qty : undefined
}
// Ark business datetimes without offsets are always Beijing time, never browser-local.
export function quoteDeadline(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})?$/.test(value)) return NaN
  return Date.parse(/(Z|[+-]\d{2}:\d{2})$/.test(value) ? value : value + '+08:00')
}
function validQuote(quote, now) {
  if (!quote?.quote_id || !/^[a-f0-9]{64}$/i.test(quote.content_hash) || quote.currency !== 'USD' || quote.status !== 'valid' || !(quoteDeadline(quote.expires_at) > now) || !quote.items?.length) fail('QUOTE_UNAVAILABLE', 'This quote is unavailable or has expired. Request a fresh review.')
}

/** One in-memory draft per verified session. Only submission keys may survive refresh. */
export function createCheckout({ api, submission, now = () => Date.now() }) {
  const listeners = new Set()
  let sequence = 0
  // Only automatically populated defaults follow later profile changes.
  // Manual edits and explicit repeat-request addresses belong to this draft.
  let deliverySource = 'default'
  let reordering = null
  let quantityCheck = null
  let state = freeze({ lines: [], delivery: blankDelivery(), customer_po: '', remark: '', payment_term_code: null, quote: null,
    quoting: false, checkingQuantity: false, acknowledged: false, error: null, receipt: null, submission: submission.state })
  function update(patch) { state = freeze({ ...state, ...patch }); for (const listener of listeners) listener(state) }
  function writable() {
    if (!api.session?.capabilities?.place_order) fail('ORDERING_UNAVAILABLE', 'Your access does not allow order requests. Please contact your representative.')
    if (pending(state.submission.status)) fail('SUBMISSION_PENDING', 'Confirm the previous request result before changing this selection.')
  }
  function edit(patch) {
    writable(); sequence++
    update({ ...patch, quote: null, quoting: false, acknowledged: false, error: null, receipt: null })
  }
  function cartReady() {
    writable()
    if (quantityCheck) fail('STOCK_CHECK_PENDING', 'Wait for the current stock check to finish.')
  }
  function withStockLimits(error, lines = state.lines) {
    return lines.map(line => {
      const limit = stockLimitFrom(error, line.item_id)
      return limit === undefined ? line : { ...line, max_order_qty: limit }
    })
  }
  async function checkQuantity(item, quantity, apply) {
    const check = {}
    quantityCheck = check
    sequence++
    update({ checkingQuantity: true, quoting: false })
    try {
      const result = await api.validateQuantity(item.item_id, quantity)
      if (quantityCheck !== check) return false
      if (!validLimit(result?.max_order_qty) || (exactLimit(result.max_order_qty) && result.max_order_qty < quantity)) {
        fail('INVALID_RESPONSE', 'The current stock could not be confirmed. Try again.')
      }
      apply(result.max_order_qty)
      return true
    } catch (error) {
      if (quantityCheck !== check) return false
      if (error.code === 'STOCK_CHANGED' && state.lines.some(line => line.item_id === item.item_id)) {
        edit({ lines: withStockLimits(error) })
      }
      throw error
    } finally {
      if (quantityCheck === check) {
        quantityCheck = null
        update({ checkingQuantity: false })
      }
    }
  }
  const offSubmission = submission.subscribe(value => {
    if (value.status === 'confirmed') {
      sequence++
      quantityCheck = null
      deliverySource = 'default'
      update({ submission: value, receipt: value.receipt, lines: [], delivery: blankDelivery(), customer_po: '', remark: '', payment_term_code: null, quote: null, acknowledged: false, quoting: false, checkingQuantity: false, error: null })
    } else update({ submission: value, ...(value.status === 'failed' ? { error: value.error, quote: null, acknowledged: false, lines: withStockLimits(value.error) } : {}) })
  })
  const offSession = api.subscribe(({ reason }) => {
    if (reason === 'authenticated') return
    sequence++
    quantityCheck = null
    deliverySource = 'default'
    update({ lines: [], delivery: blankDelivery(), customer_po: '', remark: '', payment_term_code: null, quote: null,
      quoting: false, checkingQuantity: false, acknowledged: false, error: null, receipt: null, submission: submission.state })
  })
  return {
    get state() { return state },
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener) },
    add(item, raw) {
      cartReady()
      if (item.unit_price == null || minimumQuantity(item) === null) fail('ITEM_UNAVAILABLE', 'This product is not available to request. Please refresh your collection.')
      const amount = quantityFor(item, raw), previous = state.lines.find(line => line.item_id === item.item_id)
      const quantity = quantityFor(item, amount + (previous?.quantity || 0))
      if (!previous && state.lines.length >= 100) fail('CART_LIMIT', 'A request can contain up to 100 different products.')
      const snapshot = Object.fromEntries(['item_id', 'model_name', 'color_name', 'customer_sku', 'length_display', 'weight_display', 'sale_unit', 'unit_price', 'min_order_qty', 'step_qty', 'unit_weight_grams'].map(key => [key, item[key]]))
      return checkQuantity(item, quantity, limit => {
        const lines = state.lines.filter(line => line.item_id !== item.item_id)
        lines.push({ ...snapshot, quantity, max_order_qty: limit })
        edit({ lines })
      })
    },
    quantity(id, raw) {
      cartReady()
      const item = state.lines.find(line => line.item_id === id)
      if (!item || item.unavailable) fail('ITEM_UNAVAILABLE', 'Remove this unavailable product, or refresh your collection before adding it again.')
      const quantity = quantityFor(item, raw)
      return checkQuantity(item, quantity, limit => edit({ lines: state.lines.map(line =>
        line.item_id === id ? { ...line, quantity, max_order_qty: limit } : line) }))
    },
    remove(id) { cartReady(); edit({ lines: state.lines.filter(line => line.item_id !== id) }) },
    defaultDelivery(delivery, expected) {
      if (!delivery || state.delivery !== expected || deliverySource !== 'default' || reordering === sequence || pending(state.submission.status) || !api.session?.capabilities?.place_order) return false
      const next = Object.fromEntries(Object.keys(blankDelivery()).map(key => [key, delivery[key] || '']))
      if (Object.keys(next).every(key => next[key] === state.delivery[key])) return false
      edit({ delivery: next })
      return true
    },
    delivery(field, value) {
      if (!(field in blankDelivery()) || typeof value !== 'string') fail('INVALID_INPUT', 'Check your delivery details.')
      edit({ delivery: { ...state.delivery, [field]: field === 'country_code' ? value.toUpperCase() : value } })
      deliverySource = 'manual'
    },
    details(field, value) {
      if (!['customer_po', 'remark'].includes(field) || typeof value !== 'string') fail('INVALID_INPUT', 'Check your request details.')
      edit({ [field]: value })
    },
    paymentTerm(code) {
      if (code !== null && (typeof code !== 'string' || !/^[a-z][a-z0-9_]{0,63}$/.test(code))) fail('INVALID_INPUT', 'Choose an available payment method.')
      edit({ payment_term_code: code })
    },
    acknowledge(value) { writable(); update({ acknowledged: value === true }) },
    async reorder(requestId, lineKeys, { replace = false, signal } = {}) {
      cartReady()
      if (signal?.aborted) fail('REQUEST_ABORTED', 'The repeat request was closed.')
      if (state.quoting) fail('QUOTE_PENDING', 'Wait for the current quote to finish.')
      if (state.lines.length && !replace) fail('REPLACEMENT_REQUIRED', 'Confirm replacement of your current selection first.')
      if (!Array.isArray(lineKeys) || !lineKeys.length || lineKeys.length > 100 || new Set(lineKeys).size !== lineKeys.length) fail('INVALID_SELECTION', 'Choose one or more different products from this request.')
      const selected = [...lineKeys], started = ++sequence
      reordering = started
      update({ quoting: true, quote: null, acknowledged: false, error: null })
      const aborted = () => {
        if (started === sequence) { sequence++; update({ quoting: false }) }
      }
      signal?.addEventListener('abort', aborted, { once: true })
      try {
        const quote = await api.reorder(requestId, selected, signal)
        if (started !== sequence || signal?.aborted) return false
        validQuote(quote, now())
        if (quote.reorder?.source_request_id !== requestId || quote.customer_po !== '' || quote.total_amount !== null || quote.fees?.status !== 'pending') fail('INVALID_RESPONSE', 'The repeat request needs a fresh review. Your existing selection has been kept.')
        const ids = new Set()
        const lines = quote.items.map(line => {
          const display = line.display_snapshot
          if (!display || !line.item_id || ids.has(line.item_id)) fail('INVALID_RESPONSE', 'The repeated selection is unavailable.')
          ids.add(line.item_id)
          const item = { item_id: line.item_id, model_name: display.model_name, color_name: display.color_name,
            customer_sku: display.customer_sku, length_display: String(display.length), weight_display: String(display.weight),
            sale_unit: display.unit, unit_price: line.unit_price, min_order_qty: line.min_order_qty, step_qty: line.step_qty,
            max_order_qty: line.max_order_qty }
          return { ...item, quantity: quantityFor(item, line.quantity) }
        })
        if (lines.length !== selected.length || !quote.delivery || typeof quote.remark !== 'string') fail('INVALID_RESPONSE', 'The repeated selection is incomplete. Please review it again.')
        writable()
        deliverySource = 'reorder'
        update({ lines, delivery: { ...blankDelivery(), ...structuredClone(quote.delivery) }, customer_po: '',
          remark: quote.remark, quote: structuredClone(quote), receipt: null, acknowledged: false })
        return true
      } finally { signal?.removeEventListener('abort', aborted); if (reordering === started) reordering = null; if (started === sequence) update({ quoting: false }) }
    },
    async quote() {
      cartReady()
      if (state.quoting) return
      if (!state.lines.length) fail('EMPTY_CART', 'Add a product to your selection first.')
      const delivery = Object.fromEntries(Object.entries(state.delivery).map(([key, value]) => [key, value.trim()]))
      if ((delivery.phone && delivery.phone.length < 3) || (delivery.country_code && !/^[A-Z]{2}$/.test(delivery.country_code))) fail('INVALID_DELIVERY', 'Check the phone and two-letter country code, or leave them blank.')
      const started = ++sequence
      const body = { items: state.lines.map(({ item_id, quantity }) => ({ item_id, quantity })), delivery, customer_po: state.customer_po, remark: state.remark }
      if (state.payment_term_code) body.payment_term_code = state.payment_term_code
      update({ quoting: true, quote: null, acknowledged: false, error: null })
      try {
        const quote = await api.quote(body)
        if (started !== sequence) return
        validQuote(quote, now())
        const limits = new Map(quote.items.map(line => [line.item_id, line.max_order_qty]))
        update({ quote: structuredClone(quote), lines: state.lines.map(line => ({ ...line, unavailable: false,
          max_order_qty: limits.get(line.item_id) ?? line.max_order_qty })) })
      } catch (error) {
        if (started === sequence && error.code !== 'STALE_SCOPE') {
          const requested = new Set(body.items.map(line => line.item_id))
          const unavailable = new Set(error.code === 'RESOURCE_NOT_FOUND' && Array.isArray(error.issues)
            ? error.issues.filter(issue => issue?.code === 'ITEM_UNAVAILABLE' && requested.has(issue.item_id)).map(issue => issue.item_id) : [])
          update({ error, lines: withStockLimits(error).map(line => unavailable.has(line.item_id) ? { ...line, unavailable: true } : line) })
        }
      }
      finally { if (started === sequence) update({ quoting: false }) }
    },
    submit() {
      cartReady()
      const quote = state.quote
      if (!quote || !(quoteDeadline(quote.expires_at) > now())) fail('QUOTE_EXPIRED', 'Your review has expired. Refresh it before submitting.')
      if (!state.acknowledged) fail('CONFIRMATION_REQUIRED', 'Confirm the reviewed products and delivery details first.')
      return submission.begin({ quote_id: quote.quote_id, quote_content_hash: quote.content_hash, customer_po: quote.customer_po, remark: quote.remark })
    },
    dispose() { sequence++; quantityCheck = null; offSession(); offSubmission(); listeners.clear() },
  }
}
