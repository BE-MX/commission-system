import { METRICS, metricMeta } from './helpers.js'
import { formatMoney } from '../../utils/money.js'

export { METRICS }
export const hasBoardNumber = value => typeof value === 'number' && Number.isFinite(value)

export function boardMetricValue(key, value, { compact = false } = {}) {
  if (!hasBoardNumber(value)) return '—'
  if (!metricMeta(key).money) return `${formatMoney(value, 0)} 个`
  if (compact && Math.abs(value) >= 10000) return `${formatMoney(value / 10000, 2)} 万美元`
  return `${formatMoney(value, 2)} USD`
}

export function boardRate(value) {
  return hasBoardNumber(value) ? `${(value * 100).toFixed(1)}%` : '暂不可计算'
}

export function boardProgress(value) {
  return hasBoardNumber(value) ? Math.min(100, Math.max(0, value * 100)) : 0
}

// Follow only the frozen child tree; historical summary rows are not identities.
export function boardNodeAt(root, path = []) {
  let node = root
  for (const id of path) {
    node = node?.children?.find(child => `${child.scope}:${child.scope_id}` === id)
    if (!node) return null
  }
  return node || null
}

export const boardNodeKey = node => `${node.scope}:${node.scope_id}`

export function boardMetricDetails(node, key) {
  if (!node?.metric_details || !Object.hasOwn(node.metric_details, key)) return null
  return node.metric_details[key]
}

export function boardTargetText(key, cell) {
  if (!cell || cell.target == null) return '未设目标'
  return `目标 ${boardMetricValue(key, cell.target, { compact: true })}`
}

export function boardGapText(key, cell) {
  if (!hasBoardNumber(cell?.achieved) || !hasBoardNumber(cell?.target) || cell.target <= 0) return ''
  const gap = cell.target - cell.achieved
  if (gap === 0) return '已达目标'
  return `${gap > 0 ? '距目标还差' : '超出目标'} ${boardMetricValue(key, Math.abs(gap), { compact: true })}`
}

export function boardRankGroups(node, key) {
  const children = node?.children || []
  return ['team', 'person'].map(scope => {
    const rows = children.filter(child => child.scope === scope).map(child => ({ node: child, value: child.metrics?.[key]?.achieved, known: hasBoardNumber(child.metrics?.[key]?.achieved) }))
    rows.sort((a, b) => (hasBoardNumber(b.value) ? b.value : -Infinity) - (hasBoardNumber(a.value) ? a.value : -Infinity))
    const values = rows.map(row => row.value).filter(hasBoardNumber)
    const min = Math.min(0, ...values), max = Math.max(0, ...values)
    const span = max - min || 1
    return { scope, title: scope === 'team' ? '战队表现' : '员工表现', zero: -min / span * 100,
      rows: rows.map(row => ({ ...row, left: hasBoardNumber(row.value) ? (Math.min(0, row.value) - min) / span * 100 : 0, width: hasBoardNumber(row.value) ? Math.abs(row.value) / span * 100 : 0 })) }
  }).filter(group => group.rows.length)
}

export function boardDailyPlot(rows = []) {
  const sorted = [...rows].sort((a, b) => String(a.date).localeCompare(String(b.date)))
  const values = sorted.map(row => row.achieved).filter(hasBoardNumber)
  if (!values.length) return { rows: sorted, valid: false }
  const min = Math.min(0, ...values), max = Math.max(0, ...values)
  const span = max - min || 1
  const top = 22, height = 132, left = 18, width = 304
  const toY = value => max === min ? top + height / 2 : top + (max - value) / span * height
  const dates = sorted.map(row => Date.parse(`${row.date}T00:00:00Z`))
  const first = dates[0], last = dates.at(-1), days = (last - first) / 86400000
  const barWidth = Math.min(22, width / Math.max(1, days + 1) * .7)
  const points = sorted.map((row, index) => {
    const x = left + (days ? (dates[index] - first) / (last - first) : .5) * width
    const finite = hasBoardNumber(row.achieved)
    return { ...row, finite, x, y: finite ? Math.min(toY(0), toY(row.achieved)) : toY(0), height: finite ? Math.abs(toY(row.achieved) - toY(0)) : 0 }
  })
  return { valid: true, rows: sorted, points, zero: toY(0), min, max, barWidth }
}
