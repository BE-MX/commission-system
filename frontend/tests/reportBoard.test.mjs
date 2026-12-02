import test from 'node:test'
import assert from 'node:assert/strict'
import { boardNodeAt, boardNodeKey, boardMetricValue, boardRate, boardProgress, boardTargetText, boardGapText, boardPace, boardTeamRanking, boardSalesRows } from '../src/views/perf-goal/reportBoardState.js'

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
  assert.deepEqual(boardPace(open, .5), { time: .6, ahead: false, text: '比时间进度慢 10.0 个百分点' })
  assert.equal(boardPace(open, .7).text, '比时间进度快 10.0 个百分点')
  assert.equal(boardPace(open, 1.2).text, '已提前达成目标')
  assert.equal(boardPace(open, null).text, '')
})
