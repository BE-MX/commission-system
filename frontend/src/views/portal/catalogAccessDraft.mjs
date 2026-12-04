export const CATALOG_GRADES = { standard: 'Standard', super: 'Super', ultra: 'Ultra' }
export const UNCLASSIFIED = '未归类 / 配件'
export const groupLabel = item => item.family_name || UNCLASSIFIED
export const groupKey = item => item.family_code || UNCLASSIFIED
export const priceLabels = { hidden: '查价未开启', unavailable: '价格不可用', standard: '标准价', rule: '客户调价规则', specific: '专属价' }

export function matchesCatalogFilters(item, filters) {
  const { keyword, family, grade, length, weight, color_type: colorType } = filters
  return (!family || family === groupKey(item))
    && (!grade || grade === item.grade)
    && (!length || length === String(item.length ?? ''))
    && (!weight || weight === String(item.weight ?? ''))
    && (!colorType || colorType === item.color_type)
    && (!keyword.trim() || [item.model_name, item.color_name, groupLabel(item)].join(' ').toLowerCase().includes(keyword.trim().toLowerCase()))
}

export function desiredGrant(item, draft) {
  return draft.get(item.id) ?? item.granted
}

export function canChangeGrant(item, target, draft) {
  return desiredGrant(item, draft) !== target && (!target || item.granted || item.status === 'published')
}

export function accessStatus(item, draft) {
  if (draft.has(item.id)) return draft.get(item.id) ? 'add' : item.status === 'published' ? 'remove' : 'remove-withdrawn'
  return item.granted ? item.status === 'published' ? 'on' : 'withdrawn' : 'off'
}

export function changeDraft(draft, items, target) {
  const next = new Map(draft)
  for (const item of items) {
    if (target === undefined || target === item.granted) next.delete(item.id)
    else if (canChangeGrant(item, target, draft)) next.set(item.id, target)
  }
  return next
}

export function catalogImpact(items, draft) {
  const groups = new Map()
  const matrixDelta = new Map()
  const retainedPrices = []
  let added = 0, removed = 0, visible = 0, retained = 0, withdrawnRemoved = 0
  let byDefaultPrice = 0, withoutStandardPrice = 0
  for (const item of items) {
    const published = item.status === 'published'
    if (desiredGrant(item, draft)) {
      if (published) visible++
      else retained++
    }
    if (!draft.has(item.id)) continue
    const add = draft.get(item.id)
    const key = `${groupKey(item)}|${item.grade || 'unclassified'}`
    const group = groups.get(key) || { key, name: groupLabel(item), grade: item.grade, added: 0, removed: 0 }
    if (add) {
      added++
      group.added++
      if (!item.has_standard_price) withoutStandardPrice++
      if (item.has_retained_price) retainedPrices.push(item)
      else if (item.has_standard_price) byDefaultPrice++
    } else {
      removed++
      group.removed++
      if (!published) withdrawnRemoved++
    }
    if (published) {
      const delta = matrixDelta.get(key) || { added: 0, removed: 0 }
      if (add) delta.added++
      else delta.removed++
      matrixDelta.set(key, delta)
    }
    groups.set(key, group)
  }
  return { groups: [...groups.values()], matrixDelta, retainedPrices, added, removed, visible, retained,
    withdrawnRemoved, byDefaultPrice, withoutStandardPrice }
}

export function signed(value) { return value > 0 ? `+${value}` : String(value) }
export function ruleText(rule) {
  if (!rule) return '未设置'
  return `标准价 ${signed(rule.value)}${rule.type === 'percent' ? '%' : ' 美元'}`
}
