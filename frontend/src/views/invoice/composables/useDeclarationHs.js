import { effectScope, onScopeDispose, reactive, shallowReactive, watch } from 'vue'

const units = [['First', 'unit1', '第一'], ['Second', 'unit2', '第二']]
const exact = code => /^\d{10}$/.test(code)
const text = value => String(value ?? '').trim()

function derived(item, unit) {
  if (!unit) return ''
  if (unit === '035') return text(item.weight_kg)
  return unit === text(item.extra.knockdownUnit) ? text(item.quantity) : ''
}

export function checkHs(item, match) {
  if (!exact(item.hs_code)) return '请填写十位 HS 编码。'
  if (!match || match.hs_code !== item.hs_code) return '请先查询并核对 HS 编码。'
  if (match.restricted) return '该编码受限，无法提交申报。'
  for (const [suffix, key, label] of units) {
    const unit = match[key] || ''
    const qty = text(item.extra['qtyLegal' + suffix])
    if (text(item.extra['unitLegal' + suffix]) !== unit || (!unit && qty)) return '请核对' + label + '法定单位和数量。'
    if (unit && (!/^\d{1,10}(?:\.\d{1,5})?$/.test(qty) || !(Number(qty) > 0))) {
      return label + '法定数量须大于零，整数最多十位，小数最多五位。'
    }
    if (unit && unit === text(item.extra.knockdownUnit) && Number(qty) !== Number(item.quantity)) {
      return label + '法定数量须与成交数量一致。'
    }
    const expected = derived(item, unit)
    if (expected && Number(qty) !== Number(expected)) return label + '法定数量应为 ' + expected + '。'
  }
  const values = (item.extra.model || '').split('|')
  if (!match.elements.length || values.length !== match.elements.length) return '请核对申报要素的数量和顺序。'
  for (const [index, field] of match.elements.entries()) {
    const value = values[index].trim()
    if (field.required && !value) return '请填写' + field.label + '。'
    if (value && field.options?.length && !field.options.some(option => String(option.value) === value)) {
      return '请重新选择' + field.label + '。'
    }
  }
  return ''
}

function rowLookup(item, request) {
  const state = reactive({
    match: null, candidates: [], pending: false, lookupError: '', invalid: {}, search, edit,
    get fieldError() {
      const index = Object.keys(this.invalid)[0]
      return index === undefined ? '' : (this.match?.elements[index]?.label || '申报要素') + '内不能填写竖线。'
    },
    get error() { return this.fieldError || this.lookupError },
  })
  const previousFacts = new Map()
  const codeFields = ['model', 'qtyLegalFirst', 'unitLegalFirst', 'qtyLegalSecond', 'unitLegalSecond']
  const auto = {}
  let controller, nameQuery, autoName, previousCode = item.hs_code
  const extra = item.extra
  function updateQty() {
    if (!state.match || state.match.restricted) return
    for (const [suffix, key] of units) {
      const unit = state.match[key]
      const qty = 'qtyLegal' + suffix
      if (unit !== extra['unitLegal' + suffix]) continue
      if (!text(extra[qty]) || auto[qty] === extra[qty]) extra[qty] = auto[qty] = derived(item, unit)
    }
  }
  function edit(index, value) {
    const parts = (extra.model || '').split('|')
    if (value?.includes('|')) {
      state.invalid[index] = value
      return
    }
    delete state.invalid[index]
    parts[index] = value
    extra.model = state.match.elements.map((_, i) => parts[i] || '').join('|')
  }
  function apply(match) {
    state.match = match
    if (match.restricted) return
    if (!text(item.name_cn) || item.name_cn === autoName) item.name_cn = match.name_cn
    // Drafts persist the name only. An unchanged official name follows its HS code.
    autoName = item.name_cn === match.name_cn ? match.name_cn : undefined
    for (const [suffix, key] of units) {
      if (!text(extra['unitLegal' + suffix])) extra['unitLegal' + suffix] = match[key] || ''
    }
    updateQty()
    const parts = (extra.model || '').split('|')
    if (parts.length < match.elements.length) extra.model = match.elements.map((_, i) => parts[i] || '').join('|')
  }
  function reset() {
    controller?.abort()
    nameQuery = false
    state.pending = false
    state.lookupError = ''
    state.candidates = []
  }
  async function search(byName = false) {
    reset()
    nameQuery = byName
    const name = byName ? text(item.name_cn) : ''
    const code = byName ? '' : item.hs_code
    if (byName ? name.length < 2 || name.length > 100 : !/^\d{4,10}$/.test(code)) {
      state.lookupError = byName ? '请输入 2 至 100 个字的中文品名。' : '请输入 4 至 10 位数字。'
      return
    }
    if (exact(code)) state.match = null
    controller = new AbortController()
    const { signal } = controller
    state.pending = true
    try {
      const { items } = await request({ code, name }, signal)
      if (signal.aborted) return
      if (exact(code)) {
        const match = items.find(entry => entry.hs_code === code)
        if (match) apply(match)
        else state.lookupError = '未找到该编码，请核对或按品名查询。'
      } else if (!items.length) state.lookupError = '未找到匹配编码，请调整关键词。'
      else state.candidates = items
    } catch (error) {
      if (signal.aborted) return
      const detail = error.response?.data?.detail
      state.lookupError = (typeof detail === 'string' ? detail : detail?.message) || '查询失败，请稍后重试。'
    } finally {
      if (!signal.aborted) state.pending = false
    }
  }
  watch(() => item.name_cn, () => { if (nameQuery) reset() }, { flush: 'sync' })
  watch(() => item.hs_code, code => {
    reset()
    state.match = null
    if (code !== previousCode && exact(previousCode)) {
      const facts = {}
      for (const key of codeFields) {
        if (extra[key] !== auto[key]) facts[key] = extra[key]
        extra[key] = ''
        delete auto[key]
      }
      previousFacts.set(previousCode, { facts, invalid: state.invalid })
      state.invalid = {}
      if (item.name_cn === autoName) item.name_cn = ''
    }
    previousCode = code
    if (exact(code)) {
      const prior = previousFacts.get(code)
      if (prior) {
        const { facts, invalid } = prior
        state.invalid = invalid
        for (const key of codeFields) if (!text(extra[key]) && facts[key]) extra[key] = facts[key]
      }
      search()
    }
  }, { immediate: true, flush: 'sync' })
  watch(() => [item.quantity, item.weight_kg, extra.knockdownUnit, extra.unitLegalFirst, extra.unitLegalSecond], updateQty)
  onScopeDispose(reset)
  return state
}

// Share exact lookups only within a shipment and a single turn. Each consumer still
// guards its own row, and the transport is cancelled only when all consumers leave.
function batchExact(lookup) {
  const pending = new Map()
  async function send(shipment_id, codes, requests) {
    const controller = new AbortController()
    function cancel() {
      if (requests.every(r => r.signal.aborted)) controller.abort()
    }
    for (const r of requests) r.signal.addEventListener('abort', cancel)
    try {
      const query = codes.length === 1 ? { code: codes[0], name: '' } : { codes }
      const result = await lookup({ shipment_id, ...query }, controller.signal)
      for (const r of requests) r.resolve(result)
    } catch (error) {
      for (const r of requests) r.reject(error)
    } finally {
      for (const r of requests) r.signal.removeEventListener('abort', cancel)
    }
  }
  function flush(shipment_id) {
    const requests = pending.get(shipment_id)
    pending.delete(shipment_id)
    const active = requests.filter(r => !r.signal.aborted)
    for (const r of requests) if (r.signal.aborted) r.resolve({ items: [] })
    const codes = [...new Set(active.map(r => r.code))]
    for (let i = 0; i < codes.length; i += 20) {
      const group = codes.slice(i, i + 20)
      send(shipment_id, group, active.filter(r => group.includes(r.code)))
    }
  }
  return (shipment_id, query, signal) => {
    if (!exact(query.code)) return lookup({ shipment_id, ...query }, signal)
    if (!pending.has(shipment_id)) {
      pending.set(shipment_id, [])
      queueMicrotask(() => flush(shipment_id))
    }
    return new Promise((resolve, reject) => pending.get(shipment_id).push({ code: query.code, signal, resolve, reject }))
  }
}

// Keep row state out of the draft payload and attached to the original item when rows move.
export function useDeclarationHs(form, selected, editable, lookup) {
  const rows = shallowReactive(new Map())
  const scopes = new Map()
  const request = batchExact(lookup)
  function remove(item) {
    scopes.get(item).stop()
    scopes.delete(item)
    rows.delete(item)
  }
  watch(() => editable.value && selected.value?.hs_lookup && form.value ? [...form.value.items] : [], items => {
    for (const item of scopes.keys()) if (!items.includes(item)) remove(item)
    const shipment_id = selected.value?.shipment_id
    for (const item of items) {
      if (scopes.has(item)) continue
      const scope = effectScope(true)
      scopes.set(item, scope)
      rows.set(item, scope.run(() => rowLookup(item, (query, signal) => request(shipment_id, query, signal))))
    }
  })
  onScopeDispose(() => { for (const item of scopes.keys()) remove(item) })
  return rows
}
