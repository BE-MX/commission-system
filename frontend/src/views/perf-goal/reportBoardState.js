import { metricMeta } from './helpers.js'
import { formatMoney } from '../../utils/money.js'

// Monthly reports track three figures, in the order managers read them.
export const METRICS = [
  { key: 'new_sign', name: '新签客户', money: false },
  { key: 'repeat_customers', name: '复购客户', money: false },
  { key: 'gmv', name: '业绩', money: true },
]
export const boardMetricName = key => METRICS.find(metric => metric.key === key)?.name || metricMeta(key).name
export const hasBoardNumber = value => typeof value === 'number' && Number.isFinite(value)

export function boardMetricValue(key, value, { compact = false } = {}) {
  if (!hasBoardNumber(value)) return '—'
  if (!metricMeta(key).money) return `${formatMoney(value, 0)} 个`
  if (compact && Math.abs(value) >= 10000) {
    const wan = value / 10000
    // Phones need short figures: whole 万 from 1,000万 up, otherwise one decimal without a trailing zero.
    const text = Math.abs(wan) >= 1000 ? formatMoney(wan, 0) : formatMoney(wan, 1).replace(/\.0$/, '')
    return `${text} 万美元`
  }
  return `${formatMoney(value, 2)} 美元`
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
  if (rate >= 1) return { time, ahead: true, text: '已提前完成本月目标' }
  const done = Math.round(rate * 100), elapsed = Math.round(time * 100)
  if (Math.abs(rate - time) < .005) return { time, ahead: true, text: `本月已过 ${elapsed}%，完成 ${done}%，进度正常` }
  return { time, ahead: rate > time, text: `本月已过 ${elapsed}%，完成 ${done}%，${rate > time ? '跑在前面' : '进度偏慢'}` }
}

export const LEVEL_TEXT = { red: '需关注', amber: '待提速', green: '正常', none: '未设目标' }
const LEVEL_RANK = { none: 0, green: 0, amber: 1, red: 2 }

// Prefer the level the backend froze with exact decimals; otherwise apply the same rule:
// a closed month compares with the target, an open one with elapsed time.
export function boardLevel(node, cell, key) {
  const frozen = key && node?.progress?.months?.at(-1)?.metrics?.[key]?.level
  if (frozen) return frozen
  const rate = cell?.rate
  if (!hasBoardNumber(rate) || !hasBoardNumber(cell?.target) || cell.target <= 0) return 'none'
  if (rate >= 1) return 'green'
  const time = node?.time_progress
  const open = hasBoardNumber(time) && time < 1 && node.as_of !== node.end
  const pace = open ? (time > 0 ? rate / time : null) : rate
  if (pace == null) return 'none'
  const EPSILON = 1e-9 // 0.6 / 0.75 is 0.7999999999999999 in floating point
  return pace < .8 - EPSILON ? 'red' : pace < 1 - EPSILON ? 'amber' : 'green'
}

export function boardWorstLevel(levels) {
  return levels.reduce((worst, level) => LEVEL_RANK[level] > LEVEL_RANK[worst] ? level : worst, 'green')
}

export function boardAlerts(node) {
  const alerts = node?.progress?.alerts
  if (Array.isArray(alerts)) return alerts
  // Older frozen reports have no year history: fall back to this month's levels only.
  return METRICS.filter(metric => boardLevel(node, node?.metrics?.[metric.key], metric.key) === 'red')
    .map(metric => ({ metric: metric.key, level: 'red', text: `${metric.name}本月完成 ${boardRate(node.metrics[metric.key].rate)}，低于 80%` }))
}

export function boardOverall(node) {
  const alerts = boardAlerts(node)
  if (alerts.length) return boardWorstLevel(alerts.map(alert => alert.level))
  const levels = METRICS.map(metric => boardLevel(node, node?.metrics?.[metric.key], metric.key))
  return levels.every(level => level === 'none') ? 'none' : boardWorstLevel(levels)
}

export function boardYearRows(node) {
  const metrics = node?.progress?.metrics
  if (!metrics) return []
  return METRICS.filter(metric => metrics[metric.key]?.year_target != null).map(metric => {
    const cell = metrics[metric.key]
    const value = number => boardMetricValue(metric.key, number, { compact: true })
    let plan = ''
    if (hasBoardNumber(cell.behind) && hasBoardNumber(cell.planned)) {
      plan = cell.behind > 0 ? `按计划此时应完成 ${value(cell.planned)}，还少 ${value(cell.behind)}`
        : cell.behind < 0 ? `比计划多完成 ${value(-cell.behind)}` : '和计划持平'
    }
    return { ...metric, cell, level: cell.year_level || 'none', achieved: value(cell.achieved), target: value(cell.year_target),
      rate: boardRate(cell.rate), progress: boardProgress(cell.rate), plan: hasBoardNumber(cell.plan_rate) ? boardProgress(cell.plan_rate) : null,
      planText: plan, remaining: value(cell.remaining), monthlyNeed: hasBoardNumber(cell.monthly_need) ? value(cell.monthly_need) : '',
      done: hasBoardNumber(cell.remaining) && cell.remaining <= 0 }
  })
}

// One unit for the whole chart, so neighbouring bars read on the same scale.
export function boardTrendUnit(node, key) {
  if (!metricMeta(key).money) return '个'
  const values = (node?.progress?.months || []).slice(-6).map(row => Math.abs(row.metrics?.[key]?.achieved ?? 0))
  return Math.max(0, ...values) >= 10000 ? '万美元' : '美元'
}

export function boardTrend(node, key) {
  const months = (node?.progress?.months || []).slice(-6)
  const unit = boardTrendUnit(node, key)
  const divisor = unit === '万美元' ? 10000 : 1
  const values = months.flatMap(row => [row.metrics?.[key]?.achieved, row.metrics?.[key]?.target]).filter(hasBoardNumber)
  const max = Math.max(1, ...values)
  return months.map(row => {
    const cell = row.metrics?.[key] || {}
    const known = hasBoardNumber(cell.achieved)
    const label = !known ? '—' : divisor === 1 ? formatMoney(cell.achieved, 0) : formatMoney(cell.achieved / divisor, 1).replace(/\.0$/, '')
    return { month: row.month, complete: row.complete, level: cell.level || 'none', unit, negative: known && cell.achieved < 0,
      actual: known ? Math.max(0, cell.achieved) / max * 100 : 0,
      target: hasBoardNumber(cell.target) ? cell.target / max * 100 : null,
      label, rate: boardRate(cell.rate),
      targetLabel: hasBoardNumber(cell.target) ? boardMetricValue(key, cell.target, { compact: true }) : '未设目标' }
  })
}

export function boardMembers(node) {
  return (node?.people || []).map(person => {
    const levels = METRICS.map(metric => boardLevel({ ...node, progress: person.progress }, person.metrics?.[metric.key], metric.key))
    const streak = METRICS.some(metric => (person.progress?.metrics?.[metric.key]?.miss_streak || 0) >= 2)
    const level = streak ? 'red' : levels.every(level => level === 'none') ? 'none' : boardWorstLevel(levels)
    return { id: person.user_id, name: person.name, captain: person.is_captain, level,
      cells: METRICS.map((metric, index) => ({ ...metric, level: levels[index],
        achieved: boardMetricValue(metric.key, person.metrics?.[metric.key]?.achieved, { compact: true }),
        target: person.metrics?.[metric.key]?.target == null ? '未设目标' : boardMetricValue(metric.key, person.metrics[metric.key].target, { compact: true }),
        rate: boardRate(person.metrics?.[metric.key]?.rate) })) }
  }).sort((a, b) => LEVEL_RANK[b.level] - LEVEL_RANK[a.level])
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
