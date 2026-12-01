import { metricMeta, fmtInt } from './helpers.js'
import { formatMoney } from '../../utils/money.js'
const finite = value => value != null && Number.isFinite(Number(value))
const fmtPlainMetric = (key, value) => {
  if (!finite(value)) return '—'
  const meta = metricMeta(key)
  if (!meta.money) return `${fmtInt(value)} 个`
  const num = Number(value)
  return `${formatMoney(num, Number.isInteger(num) ? 0 : 2)} 美元`
}
const fmtPlainPct = value => {
  if (!finite(value)) return '—'
  return `${Number(value).toFixed(1).replace(/\.0$/, '')}%`
}
export function paceDescription(value, { compact = false } = {}) {
  if (!finite(value)) return compact ? '待确认' : '时间进度对比待确认'
  const amount = Math.abs(Number(value)).toFixed(1)
  if (Number(amount) === 0) return compact ? '持平' : '与时间进度持平'
  return `${compact ? '' : '较时间进度'}${Number(value) > 0 ? '领先' : '落后'} ${amount} 个百分点`
}
export function rateChangeDescription(value, label = '较上期') {
  if (!finite(value)) return ''
  const amount = Math.abs(Number(value)).toFixed(1)
  return Number(amount) === 0 ? `${label}持平` : `${label}${Number(value) > 0 ? '提高' : '降低'} ${amount} 个百分点`
}
export function warningDescription(warning = {}) {
  if (!warning) return ''
  if (warning.summary) return String(warning.summary).trim()
  if (warning.text) {
    const raw = String(warning.text).trim()
    const name = String(warning.name || '').trim()
    if (name && (raw.startsWith(`${name}：`) || raw.startsWith(`${name}:`))) {
      return raw.slice(name.length + 1).trim()
    }
    if (name && raw.startsWith(`${name} 的`)) {
      return raw.slice(name.length + 2).trim()
    }
    return raw
  }
  const label = metricMeta(warning.metric).name
  const gap = fmtPlainMetric(warning.metric, warning.gap)
  if (finite(warning.achieved) && finite(warning.target)) {
    const achieved = fmtPlainMetric(warning.metric, warning.achieved)
    const target = fmtPlainMetric(warning.metric, warning.target)
    if (warning.remaining_workdays === 0) {
      return `${label}已完成 ${achieved}（目标 ${target}），还差 ${gap}，最终完成 ${fmtPlainPct(warning.projected_rate)}（未达标）`
    }
    if (Number(warning.achieved) <= 0) {
      return `${label}目前还未完成（目标 ${target}），还差 ${gap}，建议尽快推进`
    }
    return `${label}已完成 ${achieved}（目标 ${target}），还差 ${gap}，按目前进度预计约完成 ${fmtPlainPct(warning.projected_rate)}`
  }
  return `${label}距离目标还差 ${gap}，按目前进度预计约完成 ${fmtPlainPct(warning.projected_rate)}`
}
export function sprintEmptyDescription(metrics = {}, timeProgress) {
  const cells = Object.values(metrics || {})
  if (!cells.length || cells.some(cell => cell == null || !Object.hasOwn(cell, 'target'))) return '指标数据尚不完整，暂时无法判断进度。'
  if (!cells.some(cell => cell?.target > 0)) return '当前范围还没设置目标，暂不生成进度提醒。'
  if (!finite(timeProgress)) return '时间进度待确认，暂时无法判断进度。'
  if (Number(timeProgress) <= 0) return '所选周期还没开始，暂不需要提醒。'
  if (!cells.some(cell => finite(cell?.rate))) return '完成率数据尚不完整，暂时无法判断进度。'
  return '当前范围各项进度正常，暂无需要特别提醒的项目。'
}
// Preserve complete group membership so searching never changes team subtotals.
export function findTargetGroups(groups, query) {
  const text = String(query || '').trim().toLocaleLowerCase()
  if (!text) return groups
  return groups.map(group => ({ ...group, allMembers: group.members, members: group.members.filter(person => `${group.name} ${person.name}`.toLocaleLowerCase().includes(text)) })).filter(group => group.members.length)
}
export const METRIC_GUIDE = [
  { name: 'GMV', text: '有效订单的成交总金额（单位：美元），按业绩入账日期统计。' },
  { name: '新签客户', text: '所选时间内成交新签订单的客户数量（同一客户多笔新签只算 1 个）。' },
  { name: '复购客户', text: '所选时间内产生复购订单的老客户数量（同一客户多次复购只算 1 个）。' },
  { name: '复购金额', text: '所选时间内老客户复购订单的成交总金额（单位：美元）。' },
  { name: '时间进度', text: '当前周期已过去的工作日占比；比如时间进度 80%、完成率 60%，表示落后时间进度 20 个百分点。' },
]
