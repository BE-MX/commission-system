import test from 'node:test'
import assert from 'node:assert/strict'
import { boardNodeAt, boardNodeKey, boardMetricDetails, boardMetricValue, boardRate, boardProgress, boardTargetText, boardGapText, boardRankGroups, boardDailyPlot } from '../src/views/perf-goal/reportBoardState.js'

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

test('missing frozen daily details stay distinct from a genuine empty contribution list', () => {
  assert.equal(boardMetricDetails({ metric_details: {} }, 'gmv'), null)
  assert.deepEqual(boardMetricDetails({ metric_details: { gmv: [] } }, 'gmv'), [])
  assert.deepEqual(boardMetricDetails({ metric_details: { gmv: [{ date: '2026-11-01', achieved: 0 }] } }, 'gmv'), [{ date: '2026-11-01', achieved: 0 }])
})

test('report units are USD and individual customers; no missing value becomes zero', () => {
  assert.equal(boardMetricValue('gmv', 123456, { compact: true }), '12.35 万美元')
  assert.equal(boardMetricValue('gmv', 12.34), '12.34 USD')
  assert.equal(boardMetricValue('new_sign', 0), '0 个')
  for (const value of [null, undefined, NaN, Infinity, '0']) assert.equal(boardMetricValue('gmv', value), '—')
  assert.equal(boardTargetText('gmv', { target: 0 }), '目标 0.00 USD')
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
  const groups = boardRankGroups({ scope: 'company', children: [row('team', 100), row('team', -100), row('team', 0), row('team', null), row('person', 1000)] }, 'gmv')
  assert.equal(groups.length, 2)
  assert.equal(groups[0].zero, 50)
  assert.deepEqual(groups[0].rows.map(row => row.value), [100, 0, -100, null])
  assert.deepEqual(groups[0].rows.map(row => [row.left, row.width]), [[50, 50], [50, 0], [0, 50], [0, 0]])
  assert.equal(groups[1].title, '员工表现')
  assert.deepEqual(boardRankGroups(null, 'gmv'), [])
  assert.equal(groups[1].rows.length, 1)
})

test('daily chart preserves positive, negative, zero and missing frozen values and real date gaps', () => {
  const plot = boardDailyPlot([{ date: '2026-11-05', achieved: -10 }, { date: '2026-11-01', achieved: 20 }, { date: '2026-11-02', achieved: 0 }, { date: '2026-11-03', achieved: null }])
  assert.equal(plot.valid, true)
  assert.equal(plot.rows[0].date, '2026-11-01')
  assert.equal(plot.points.length, 4)
  assert.ok(plot.points[0].y < plot.zero)
  assert.equal(plot.points[1].height, 0)
  assert.equal(plot.points[2].finite, false)
  assert.equal(plot.points[3].y, plot.zero)
  assert.ok(plot.points[3].height > 0)
  assert.equal(plot.points[1].x - plot.points[0].x, (plot.points[3].x - plot.points[0].x) / 4)
  assert.equal(boardDailyPlot([{ date: '2026-11-01', achieved: null }]).valid, false)
  assert.equal(boardDailyPlot([]).valid, false)
  assert.equal(boardDailyPlot([{ date: '2026-11-01', achieved: 0 }]).zero, 88)
})

test('target differences require both frozen numbers and a positive target', () => {
  assert.equal(boardGapText('new_sign', { achieved: 32, target: 40 }), '距目标还差 8 个')
  assert.equal(boardGapText('new_sign', { achieved: 86, target: 80 }), '超出目标 6 个')
  assert.equal(boardGapText('new_sign', { achieved: 0, target: 0 }), '')
  assert.equal(boardGapText('gmv', { achieved: null, target: 100 }), '')
})
