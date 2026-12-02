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

export function boardTargetText(key, cell) {
  if (!cell || cell.target == null) return '未设目标'
  return `目标 ${boardMetricValue(key, cell.target, { compact: true })}`
}

export function boardGapText(key, cell) {
  if (!hasBoardNumber(cell?.achieved) || !hasBoardNumber(cell?.target) || cell.target <= 0) return ''
  const gap = cell.target - cell.achieved
  if (gap === 0) return '刚好达标'
  return `${gap > 0 ? '还差' : '超出'} ${boardMetricValue(key, Math.abs(gap), { compact: true })}`
}

// Pace compares completion with elapsed working time while the period is open.
export function boardPace(node, rate) {
  const time = node?.time_progress
  if (!hasBoardNumber(time) || time >= 1 || node.as_of === node.end) return null
  if (!hasBoardNumber(rate)) return { time, text: '' }
  if (rate >= 1) return { time, ahead: true, text: '已提前达成目标' }
  const points = Math.abs(rate - time) * 100
  if (points < .05) return { time, ahead: true, text: '与时间进度持平' }
  return { time, ahead: rate > time, text: `比时间进度${rate > time ? '快' : '慢'} ${points.toFixed(1)} 个百分点` }
}

function descendingValue(a, b) {
  if (!hasBoardNumber(b)) return hasBoardNumber(a) ? -1 : 0
  return hasBoardNumber(a) ? b - a : 1
}

export function boardTeamRanking(node, key) {
  const teams = (node?.children || []).filter(child => child.scope === 'team')
  const rows = teams.map(team => ({ node: team, value: team.metrics?.[key]?.achieved }))
  rows.sort((a, b) => descendingValue(a.value, b.value))
  const values = rows.map(row => row.value).filter(hasBoardNumber)
  const min = Math.min(0, ...values), max = Math.max(0, ...values)
  const span = max - min || 1
  let rank = 0
  return {
    zero: -min / span * 100,
    rows: rows.map((row, index) => {
      const known = hasBoardNumber(row.value)
      if (known && (index === 0 || row.value !== rows[index - 1].value)) rank = index + 1
      return { ...row, known, rank: known ? rank : null, left: known ? (Math.min(0, row.value) - min) / span * 100 : 0,
        width: known ? Math.abs(row.value) / span * 100 : 0 }
    }),
  }
}

export function boardSalesRows(node, key) {
  if (!node) return []
  if (node.scope === 'person') {
    return [{ id: node.scope_id, name: node.scope_name, cell: node.metrics?.[key], rank: null }]
  }
  // The company's own frozen roster has company-wide totals. A nested
  // team member's figures are scoped to that team's work and must stay there.
  const rows = (node.people || []).map(person => ({
    id: person.user_id, name: person.name, team: person.team_name, cell: person.metrics?.[key],
  }))
  rows.sort((a, b) => descendingValue(a.cell?.achieved, b.cell?.achieved))
  let rank = 0
  return rows.map((row, index) => {
    const achieved = row.cell?.achieved
    if (!hasBoardNumber(achieved)) return { ...row, rank: null }
    if (index === 0 || achieved !== rows[index - 1].cell?.achieved) rank = index + 1
    return { ...row, rank }
  })
}
