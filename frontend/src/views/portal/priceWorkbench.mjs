import { groupKey, groupLabel, CATALOG_GRADES } from './catalogAccessDraft.mjs'

export const PRICE_MODES = {
  standard: '按标准价 ±%', current: '在现价上 ±%', delta: '加减金额', set: '设为单价', clear: '清除专属价',
}
export const PRICE_REASONS = {
  standard: '缺标准价，先到标准价格表补价',
  accessory: '配件缺少有效标准价或商品资料',
  rule: '客户规则需核对',
  identity: '商品定价资料需核对',
  amount: '规则算出的价格超出可报价范围',
}
export const OPEN_REQUEST_LABELS = {
  submitted: '已提交，待发提案',
  awaiting_customer: '提案待客户确认',
  ready_for_review: '客户已确认，待审核生成 PI',
}

const MAX = 999999999999n
const SCALE = 10000n
const PERCENT = 100n * SCALE
const units = value => value == null ? null : decimalUnits(value)
const abs = n => n < 0n ? -n : n

function decimalUnits(value) {
  const text = String(value).trim().replace(/[０-９．＋－]/g, char => char.normalize('NFKC'))
  if (!/^[+-]?\d+(\.\d{1,4})?$/.test(text)) return null
  const [whole, fraction = ''] = text.replace(/^[+-]/, '').split('.')
  const digits = whole.replace(/^0+(?=\d)/, '')
  if (digits.length > 8) return null
  return (BigInt(digits) * SCALE + BigInt(fraction.padEnd(4, '0'))) * (text.startsWith('-') ? -1n : 1n)
}

function fixed(amount) {
  const value = abs(amount)
  const prefix = amount < 0n ? '-' : ''
  return `${prefix}${value / SCALE}.${String(value % SCALE).padStart(4, '0')}`
}

export function money(value) {
  if (value == null) return '—'
  const [whole, fraction = ''] = String(value).split('.')
  return `${whole}.${fraction.padEnd(2, '0').replace(/(\d{2})0+$/, '$1')}`
}

export function parsePrice(raw) {
  if (!String(raw).trim()) return { value: null }
  const text = String(raw).trim().replace(/[０-９．＋－]/g, char => char.normalize('NFKC'))
  const [whole, fraction = ''] = text.replace(/^0+(?=\d)/, '').split('.')
  if (!/^[+-]?\d+(\.\d+)?$/.test(text)) return { reason: '请用数字和小数点填写，例如 48.29。' }
  if (text.startsWith('-')) return { reason: '单价须大于 0。' }
  if (whole.replace(/^\+/, '').length > 8) return { reason: '单价的整数部分最多 8 位。' }
  if (fraction.length > 4) return { reason: '单价最多保留 4 位小数。' }
  const result = decimalUnits(text)
  if (result == null || result <= 0n) return { reason: '单价须大于 0。' }
  return { value: fixed(result) }
}

export function percentagePrice(basis, rate) {
  const raw = basis * (PERCENT + rate)
  if (raw <= 0n) return 0n
  const step = raw >= 10n * SCALE * PERCENT ? 100n : 10n
  const divisor = PERCENT * step
  return ((raw * 2n + divisor) / (divisor * 2n)) * step
}

export const specific = (row, draft) => draft.get(row.id)?.unit_price ?? (draft.has(row.id) ? null : row.unit_price)

export function effective(row, draft) {
  if (!draft.has(row.id)) return row.quote_amount
  if (row.override_unavailable) return null
  return specific(row, draft) ?? row.default_amount
}

export function priceReason(row, draft) {
  if (!draft.has(row.id)) return row.quote_reason
  if (effective(row, draft) !== null) return null
  return row.override_unavailable || 'amount'
}

export function priceComparison(row, draft) {
  const override = specific(row, draft)
  const before = row.quote_amount
  const after = effective(row, draft)
  const comparable = override ?? after
  const standard = units(row.standard_price)
  const amount = units(comparable)
  const previous = units(before), next = units(after)
  const delta = previous != null && next != null ? next - previous : 0n
  return { row, before, after, comparable, priceChanged: override !== row.unit_price,
    below: standard != null && amount != null && amount < standard,
    large: previous != null && abs(delta) * 5n > previous,
    direction: delta > 0n ? 1 : delta < 0n ? -1 : 0 }
}

export function displayedPercentage(row, draft) {
  const change = draft.get(row.id)
  if (!change) return row.percentage
  if (!change.recalculate) return change.percentage && { ...change.percentage, applied_standard: row.standard_price }
  return { ...row.percentage, applied_standard: row.standard_price }
}

export function relative(price, standard, places = 1) {
  if (price == null || standard == null) return null
  const base = units(standard)
  const factor = 10n ** BigInt(places)
  const numerator = (units(price) - base) * 100n * factor
  const rounded = (2n * abs(numerator) + base) / (2n * base)
  return Number(numerator < 0n ? -rounded : rounded) / Number(factor)
}

export const percentText = value => value == null ? '—' : `${value > 0 ? '+' : ''}${value}%`
export function rateRange(rates) {
  if (!rates.length) return '—'
  const low = Math.min(...rates), high = Math.max(...rates)
  return low === high ? percentText(low) : `${percentText(low)} 至 ${percentText(high)}`
}

export function typicalMarkups(rows) {
  const groups = new Map()
  for (const row of rows) {
    if (row.status !== 'published' || !row.family_code || !row.unit_price || row.quote_amount == null) continue
    const rate = relative(row.unit_price, row.standard_price, 0)
    if (rate == null) continue
    const key = groupKey(row)
    const info = groups.get(key) || { name: groupLabel(row), rates: new Map(), count: 0 }
    info.rates.set(rate, (info.rates.get(rate) || 0) + 1)
    info.count++
    groups.set(key, info)
  }
  return new Map([...groups].flatMap(([key, info]) => {
    const common = [...info.rates].find(([, count]) => count * 2 > info.count)
    return common ? [[key, { name: info.name, rate: common[0] }]] : []
  }))
}

export function suggestedRate(scope, typical) {
  const codes = new Set(scope.filter(row => row.status === 'published').map(groupKey))
  if (codes.size !== 1) return null
  return typical.get([...codes][0])?.rate ?? null
}

export function draftTokens(row, change) {
  if (!change) return ''
  const { unit_price, percentage, recalculate } = change
  return JSON.stringify([unit_price, percentage?.mode, percentage?.percent, percentage?.basis_price, recalculate || false])
}

export function stagePrice(draft, row, change) {
  const existing = row.percentage
  const percentage = change?.percentage
  const sameBasis = percentage?.mode === existing?.mode && percentage?.percent === existing?.percent
    && (percentage?.basis_price || row.standard_price) === existing?.basis && row.standard_price === existing?.standard
  const onlySavedPrice = change?.unit_price === row.unit_price && (!percentage || sameBasis) && !change?.recalculate
  if (!change || onlySavedPrice) draft.delete(row.id)
  else draft.set(row.id, change)
}

export function priceImpact(rows, draft, openRequests = []) {
  const impact = { up: 0, down: 0, clear: 0, below: [], large: [], groups: [], priced: new Set(), visible: 0, specific: 0 }
  const groups = new Map()
  for (const row of rows) {
    const next = specific(row, draft)
    if (row.status === 'published') {
      impact.visible++
      if (next != null) impact.specific++
    }
    if (!draft.has(row.id)) continue
    const comparison = priceComparison(row, draft)
    const { before, after } = comparison
    const key = `${groupKey(row)}|${row.grade || 'unclassified'}`
    const group = groups.get(key) || { key, name: [groupLabel(row), CATALOG_GRADES[row.grade]].filter(Boolean).join(' · '), count: 0, before: [], after: [] }
    group.count++
    for (const [side, amount] of [['before', before], ['after', after]]) {
      const rate = relative(amount, row.standard_price)
      if (rate != null) group[side].push(rate)
    }
    groups.set(key, group)
    if (!comparison.priceChanged) continue
    impact.priced.add(row.id)
    if (next == null) impact.clear++
    if (comparison.below) impact.below.push(comparison)
    if (comparison.direction > 0) impact.up++
    if (comparison.direction < 0) impact.down++
    if (comparison.large) impact.large.push(comparison)
  }
  impact.groups = [...groups.values()]
  impact.requests = openRequests.flatMap(request => {
    const matched = request.item_ids.filter(id => impact.priced.has(id)).length
    return matched ? [{ ...request, matched }] : []
  })
  impact.risky = Boolean(impact.below.length || impact.large.length || impact.requests.length)
  return impact
}

export function planBatch(scope, draft, mode, value) {
  const result = { changes: [], missingStandard: 0, noQuote: 0, withdrawn: 0, same: 0, error: '' }
  const rate = mode === 'clear' ? null : decimalUnits(value)
  if (mode !== 'clear' && rate == null) {
    result.error = String(value).trim() ? '请填写数字，整数最多 8 位，小数最多 4 位。' : '请输入调价数值。'
    return result
  }
  for (const row of scope) {
    if (row.status !== 'published') { result.withdrawn++; continue }
    const change = { unit_price: null }
    if (mode !== 'clear') {
      const basis = mode === 'standard' ? row.standard_price : effective(row, draft)
      if (mode !== 'set' && basis == null) {
        if (row.standard_price == null && (!row.override_unavailable || ['standard', 'accessory'].includes(row.override_unavailable))) result.missingStandard++
        else result.noQuote++
        continue
      }
      if (mode === 'current' && row.standard_price == null) { result.missingStandard++; continue }
      const next = mode === 'set' ? rate : mode === 'delta' ? units(basis) + rate : percentagePrice(units(basis), rate)
      if (next <= 0n || next > MAX) {
        result.error = '有商品的计算结果超出可保存范围，单价须大于 0，整数最多 8 位。'
        continue
      }
      change.unit_price = fixed(next)
      if (mode === 'standard' || mode === 'current') {
        change.percentage = { mode, percent: fixed(rate) }
        if (mode === 'current') change.percentage.basis_price = basis
      }
    }
    const nextDraft = new Map(draft.has(row.id) ? [[row.id, draft.get(row.id)]] : [])
    stagePrice(nextDraft, row, change)
    if (draftTokens(row, draft.get(row.id)) === draftTokens(row, nextDraft.get(row.id))) { result.same++; continue }
    result.changes.push({ row, change: nextDraft.get(row.id) })
  }
  const preview = new Map()
  for (const { row, change } of result.changes) if (change) preview.set(row.id, change)
  result.impact = priceImpact(result.changes.map(entry => entry.row), preview)
  result.unquotable = result.changes.filter(({ row }) => effective(row, preview) == null).length
  return result
}
