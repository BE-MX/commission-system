import test from 'node:test'
import assert from 'node:assert/strict'
import { METRICS, boardNodeAt, boardNodeKey, boardMetricValue, boardRate, boardProgress, boardTargetText, boardGapText, boardPace, boardTeamRanking, boardSalesRows, boardLevel, boardAlerts, boardOverall, boardYearRows, boardTrend, boardMembers } from '../src/views/perf-goal/reportBoardState.js'

test('report navigation follows frozen children and supports direct unassigned people', () => {
  const person = { scope: 'person', scope_id: '7', children: [] }
  const team = { scope: 'team', scope_id: '7', children: [person] }
  const root = { scope: 'company', scope_id: 'all', children: [team, person], people: [{ scope: 'person', scope_id: '99' }] }
  assert.equal(boardNodeAt(root, [boardNodeKey(team), boardNodeKey(person)]), person)
  assert.equal(boardNodeAt(root, [boardNodeKey(person)]), person)
  assert.equal(boardNodeAt(root, ['person:99']), null)
  assert.equal(boardNodeAt(null), null)
  assert.equal(boardNodeAt(root, ['team:missing']), null)
})

test('report units are 美元 and individual customers; no missing value becomes zero', () => {
  assert.equal(boardMetricValue('gmv', 123456, { compact: true }), '12.3 万美元')
  assert.equal(boardMetricValue('gmv', 2000000, { compact: true }), '200 万美元')
  assert.equal(boardMetricValue('gmv', 20800000, { compact: true }), '2,080 万美元')
  assert.equal(boardMetricValue('gmv', 12.34), '12.34 美元')
  assert.equal(boardMetricValue('new_sign', 0), '0 个')
  for (const value of [null, undefined, NaN, Infinity, '0']) assert.equal(boardMetricValue('gmv', value), '—')
  assert.equal(boardTargetText('gmv', { target: 0 }), '目标 0.00 美元')
  assert.equal(boardTargetText('gmv', { target: null }), '未设目标')
})

test('ratio progress converts once and caps only the bar, retaining overachievement text', () => {
  assert.equal(boardRate(1.075), '107.5%')
  assert.equal(boardProgress(1.075), 100)
  assert.equal(boardRate(0), '0.0%')
  assert.equal(boardProgress(-0.5), 0)
  assert.equal(boardRate(null), '暂不可计算')
})

test('rank bars share a signed scale within their comparison group and never turn missing values into zero', () => {
  const row = (scope, achieved) => ({ scope, scope_id: String(achieved), metrics: { gmv: { achieved } } })
  const teams = boardTeamRanking({ scope: 'company', children: [row('team', 100), row('team', -100), row('team', 0), row('team', null), row('person', 1000)] }, 'gmv')
  assert.equal(teams.zero, 50)
  assert.deepEqual(teams.rows.map(row => row.value), [100, 0, -100, null])
  assert.deepEqual(teams.rows.map(row => [row.left, row.width]), [[50, 50], [50, 0], [0, 50], [0, 0]])
  assert.deepEqual(teams.rows.map(row => row.rank), [1, 2, 3, null])
  const tied = boardTeamRanking({ children: [row('team', 5), row('team', 5), row('team', 1)] }, 'gmv')
  assert.deepEqual(tied.rows.map(row => row.rank), [1, 1, 3])
  assert.deepEqual(boardTeamRanking(null, 'gmv').rows, [])
})

test('sales ranking uses the selected frozen roster, keeps ties, and excludes missing values from rank', () => {
  const person = (id, achieved, target, rate) => ({ user_id: id, name: String(id), metrics: { gmv: { achieved, target, rate } } })
  const anEmployee = person(1, 185000, 200000, .925)
  const zero = person(2, 0, 0, null)
  const tied = person(3, 185000, 150000, 1.23333)
  const missing = person(4, null, null, null)
  const negative = person(5, -100, null, null)
  const team = { scope: 'team', people: [person(1, 138000, 200000, .69)] }
  const company = { scope: 'company', children: [team], people: [missing, anEmployee, negative, zero, tied] }
  const rows = boardSalesRows(company, 'gmv')
  assert.deepEqual(rows.map(row => [row.id, row.rank]), [[1, 1], [3, 1], [2, 3], [5, 4], [4, null]])
  assert.equal(rows[0].cell, anEmployee.metrics.gmv)
  assert.equal(boardSalesRows(team, 'gmv')[0].cell.achieved, 138000)
  assert.deepEqual(boardSalesRows({ scope: 'company' }, 'gmv'), [])
  assert.equal(boardSalesRows({ scope: 'person', scope_id: '1', scope_name: '示例', metrics: anEmployee.metrics }, 'gmv')[0].rank, null)
})

test('target differences require both frozen numbers and a positive target', () => {
  assert.equal(boardGapText('new_sign', { achieved: 32, target: 40 }), '还差 8 个')
  assert.equal(boardGapText('new_sign', { achieved: 86, target: 80 }), '超出 6 个')
  assert.equal(boardGapText('new_sign', { achieved: 0, target: 0 }), '')
  assert.equal(boardGapText('gmv', { achieved: null, target: 100 }), '')
})

test('pace only applies while the period is open and compares completion with elapsed time', () => {
  const open = { as_of: '2026-11-20', end: '2026-11-30', time_progress: .6 }
  assert.equal(boardPace({ ...open, as_of: '2026-11-30' }, .5), null)
  assert.equal(boardPace({ ...open, time_progress: null }, .5), null)
  assert.deepEqual(boardPace(open, .5), { time: .6, ahead: false, text: '本月已过 60%，完成 50%，进度偏慢' })
  assert.equal(boardPace(open, .7).text, '本月已过 60%，完成 70%，跑在前面')
  assert.equal(boardPace(open, 1.2).text, '已提前完成本月目标')
  assert.doesNotMatch(boardPace(open, .5).text, /百分点|pp/)
  assert.equal(boardPace(open, null).text, '')
})

test('monthly reports track new customers, repeat customers and sales in plain Chinese', () => {
  assert.deepEqual(METRICS.map(metric => [metric.key, metric.name]), [['new_sign', '新签客户'], ['repeat_customers', '复购客户'], ['gmv', '业绩']])
})

test('levels: closed months compare with the target, open months with elapsed time', () => {
  const closed = { as_of: '2026-11-30', end: '2026-11-30', time_progress: 1 }
  const open = { as_of: '2026-11-20', end: '2026-11-30', time_progress: .6 }
  assert.equal(boardLevel(closed, { rate: .79, target: 10 }), 'red')
  assert.equal(boardLevel(closed, { rate: .8, target: 10 }), 'amber')
  assert.equal(boardLevel(closed, { rate: 1, target: 10 }), 'green')
  assert.equal(boardLevel(open, { rate: .5, target: 10 }), 'amber')
  assert.equal(boardLevel(open, { rate: .6, target: 10 }), 'green')
  assert.equal(boardLevel(open, { rate: .4, target: 10 }), 'red')
  assert.equal(boardLevel(closed, { rate: null, target: null }), 'none')
  assert.equal(boardLevel(closed, { rate: 0, target: 0 }), 'none')
  assert.equal(boardLevel({ ...open, time_progress: .75 }, { rate: .6, target: 10 }), 'amber') // exactly 80% of pace
  const frozen = { ...closed, progress: { months: [{ metrics: { gmv: { level: 'amber' } } }] } }
  assert.equal(boardLevel(frozen, { rate: .5, target: 10 }, 'gmv'), 'amber')
  assert.equal(boardLevel(frozen, { rate: .5, target: 10 }, 'new_sign'), 'red')
})

test('alerts come from the frozen year context, falling back to this month for older reports', () => {
  const alerts = [{ level: 'amber', text: '业绩全年进度比计划少 4 万美元' }]
  assert.equal(boardAlerts({ progress: { alerts } }), alerts)
  assert.equal(boardOverall({ progress: { alerts } }), 'amber')
  const legacy = { as_of: '2026-11-30', end: '2026-11-30', metrics: { new_sign: { rate: .5, target: 10 }, gmv: { rate: 1.1, target: 1 } } }
  assert.deepEqual(boardAlerts(legacy).map(alert => alert.text), ['新签客户本月完成 50.0%，低于 80%'])
  assert.equal(boardOverall({ metrics: {} }), 'none')
  assert.equal(boardOverall({ as_of: 'x', end: 'x', metrics: { gmv: { rate: 1, target: 1 } } }), 'green')
})

test('year rows say how far behind plan in units, and what is needed each remaining month', () => {
  const progress = { metrics: {
    new_sign: { year_target: 120, achieved: 52, rate: .4333, planned: 60, plan_rate: .5, behind: 8, remaining: 68, monthly_need: 11, year_level: 'amber' },
    repeat_customers: { year_target: null, achieved: 3 },
    gmv: { year_target: 42000000, achieved: 18600000, rate: .4429, planned: 17000000, plan_rate: .4048, behind: -1600000, remaining: 23400000, monthly_need: 3900000, year_level: 'green' } } }
  const rows = boardYearRows({ progress })
  assert.deepEqual(rows.map(row => row.key), ['new_sign', 'gmv'])
  assert.equal(rows[0].planText, '按计划此时应完成 60 个，还少 8 个')
  assert.equal(rows[0].monthlyNeed, '11 个')
  assert.equal(rows[0].plan, 50)
  assert.equal(rows[1].planText, '比计划多完成 160 万美元')
  assert.equal(rows[0].done, false)
  const ended = boardYearRows({ progress: { metrics: { new_sign: { year_target: 10, achieved: 8, remaining: 2, monthly_need: null } } } })
  assert.equal(ended[0].done, false)
  assert.equal(ended[0].monthlyNeed, '')
  assert.equal(boardYearRows({ progress: { metrics: { new_sign: { year_target: 10, achieved: 12, remaining: 0 } } } })[0].done, true)
  assert.deepEqual(boardYearRows({}), [])
})

test('trend keeps the last six months on one scale and marks the open month', () => {
  const months = Array.from({ length: 8 }, (_, i) => ({ month: i + 1, complete: i < 7, metrics: { new_sign: { achieved: i, target: 10, rate: i / 10, level: i < 7 ? 'red' : 'amber' } } }))
  const bars = boardTrend({ progress: { months } }, 'new_sign')
  assert.deepEqual(bars.map(bar => bar.month), [3, 4, 5, 6, 7, 8])
  assert.equal(bars[0].target, 100)
  assert.equal(bars[5].actual, 70)
  assert.equal(bars[5].complete, false)
  assert.equal(bars[5].label, '7')
  const money = [9000, 10000, -2000].map((achieved, i) => ({ month: i + 1, complete: true, metrics: { gmv: { achieved, target: 10000, rate: achieved / 10000 } } }))
  const sales = boardTrend({ progress: { months: money } }, 'gmv')
  assert.deepEqual(sales.map(bar => [bar.label, bar.unit]), [['0.9', '万美元'], ['1', '万美元'], ['-0.2', '万美元']])
  assert.equal(sales[2].negative, true)
  assert.equal(sales[2].actual, 0)
})

test('members put the ones needing attention first, including two-month misses', () => {
  const node = { as_of: 'x', end: 'x', people: [
    { user_id: 1, name: '达标', metrics: { new_sign: { achieved: 3, target: 3, rate: 1 } } },
    { user_id: 2, name: '连续未达标', metrics: { new_sign: { achieved: 9, target: 10, rate: .9 } }, progress: { metrics: { new_sign: { miss_streak: 2 } } } },
    { user_id: 3, name: '无目标', metrics: {} }] }
  const rows = boardMembers(node)
  assert.deepEqual(rows.map(row => [row.name, row.level]), [['连续未达标', 'red'], ['达标', 'green'], ['无目标', 'none']])
  assert.equal(rows[1].cells[0].achieved, '3 个')
  assert.equal(rows[2].cells[2].target, '未设目标')
})
