import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'
const require = createRequire(import.meta.url)
const vueUrl = pathToFileURL(require.resolve('vue/dist/vue.runtime.esm-bundler.js')).href
let serial = 0
const tick = () => new Promise(resolve => setTimeout(resolve, 0))
async function mountScript(file, context, exports) {
  const key = `__perfRosterTest${serial++}`
  globalThis[key] = context
  let source = fs.readFileSync(new URL(`../src/views/perf-goal/${file}`, import.meta.url), 'utf8').match(/<script setup>([\s\S]*?)<\/script>/)[1]
  source = source.replace(/import \{ ([^}]+) \} from 'vue'/, (_, names) => `import { ${names.replace(/onBeforeUnmount,?\s*/, '')} } from '${vueUrl}'; const onBeforeUnmount = () => {}`)
  source = source.replace(/import .* from '@\/api\/perfGoal'/, `const perfGoalApi = globalThis.${key}.api`)
  source = source.replace(/import .* from '@\/stores\/auth'/, `const useAuthStore = () => globalThis.${key}.auth`)
  source = source.replace(/import .* from '@\/utils\/datetime'/, "const currentBeijingDate = () => '2026-12-02'")
  source = source.replace(/import .* from '(\.\/?[^']*)'/g, (_, specifier) => '') // component imports
  // Keep local business helpers as actual modules.
  source = `import { perfViewAccess, selectedPerfRange } from '${new URL('../src/views/perf-goal/viewState.js', import.meta.url).href}';\nimport { fmtInt, fmtUsd } from '${new URL('../src/views/perf-goal/helpers.js', import.meta.url).href}';\nconst defineProps = () => globalThis.${key}.props;\n${source}\nexport { ${exports.join(', ')} }`
  const module = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`)
  await tick(); await tick()
  return module
}
function dashboardContext(user, roster) {
  const calls = []
  const api = Object.fromEntries(['overview', 'trend', 'teams', 'ranking'].map(name => [name, async params => { calls.push({ name, params }); return {} }]))
  api.activePeriod = async () => ({ id: 1, year: 2026 })
  api.roster = async (config, params) => { assert.equal(params.analysis_only, true); return roster }
  return { calls, api, auth: { user, hasPermission: () => true } }
}
test('dashboard starts with an empty state and no analysis requests for a salesperson without goals', async () => {
  const context = dashboardContext({ id: 1 }, { teams: [], unassigned: [{ user_id: 1, listed: false, name: 'No target' }] })
  const view = await mountScript('PerfDashboard.vue', context, ['ready', 'noAnalysisPeople', 'overviewError', 'personOptions', 'changePeriodType'])
  assert.equal(view.ready.value, true)
  assert.equal(view.noAnalysisPeople.value, true)
  assert.equal(view.overviewError.value, '')
  assert.deepEqual(view.personOptions.value, [])
  view.changePeriodType('month'); await tick()
  assert.deepEqual(context.calls, [])
})
test('a captain without personal goals retains team analysis and only targeted people are selectable', async () => {
  const context = dashboardContext({ id: 1 }, { captain_department_id: 10, teams: [{ department_id: 10, captain_user_id: 1, name: 'Team', members: [{ user_id: 1, listed: false }, { user_id: 2, listed: true, name: 'Targeted' }] }] })
  const view = await mountScript('PerfDashboard.vue', context, ['scope', 'scopeId', 'personOptions', 'changeScope'])
  assert.equal(view.scope.value, 'team'); assert.equal(view.scopeId.value, 10)
  assert.deepEqual(view.personOptions.value.map(person => person.user_id), [2])
  assert.deepEqual(context.calls.map(call => call.name), ['overview', 'trend', 'teams', 'ranking'])
  view.changeScope('person'); await tick()
  assert.equal(view.scopeId.value, 2)
})
test('detail filters leave target eligibility to the server after changing person, team, dates and clearing filters', async () => {
  const calls = []
  const context = { props: { presetUserId: null, presetDepartmentId: null, periodRange: ['2026-01-01', '2026-12-02'] }, api: { metricOrders: async params => { calls.push(params); return { items: [], total: 0 } } } }
  const view = await mountScript('components/MetricOrderTabs.vue', context, ['setFilter'])
  for (const [key, value] of [['userId', 2], ['userId', null], ['departmentId', 10], ['departmentId', null], ['range', ['2025-01-01', '2025-12-31']]]) { view.setFilter(key, value); await tick() }
  assert.equal(calls.length, 6)
  assert.ok(calls.every(call => !Object.hasOwn(call, 'listed_only')))
  assert.equal(calls.at(-1).date_from, '2025-01-01')
})

test('an empty team preserves captain access but produces no analysis requests', async () => {
  const context = dashboardContext({ id: 1 }, { captain_department_id: 10, teams: [] })
  const view = await mountScript('PerfDashboard.vue', context, ['access', 'noAnalysisPeople', 'changePeriodType'])
  assert.equal(view.access.value.compare, true)
  assert.equal(view.noAnalysisPeople.value, true)
  view.changePeriodType('quarter'); await tick()
  assert.deepEqual(context.calls, [])
})

test('empty first captain team cannot expose a second team after analysis filtering', async () => {
  const { perfViewAccess } = await import('../src/views/perf-goal/viewState.js')
  const access = perfViewAccess({ id: 1 }, { captain_department_id: 10, teams: [{ department_id: 20, captain_user_id: 1, members: [{ user_id: 2, listed: true }] }] })
  assert.deepEqual(access.teams, [])
  assert.deepEqual(access.people, [])
  assert.equal(access.defaultScope, 'person')
  assert.equal(access.defaultId, null)
})

test('a historical refund team remains analyzable without exposing the target owner in another team', async () => {
  const context = dashboardContext({ id: 1 }, { captain_department_id: 10, teams: [{ department_id: 10, name: 'Original team', members: [] }, { department_id: 20, name: 'Current team', members: [{ user_id: 2, listed: true, name: 'Transferred owner' }] }] })
  const view = await mountScript('PerfDashboard.vue', context, ['scope', 'scopeId', 'noAnalysisPeople', 'personOptions', 'teamOptions', 'changeScope'])
  assert.equal(view.scope.value, 'team')
  assert.equal(view.scopeId.value, 10)
  assert.equal(view.noAnalysisPeople.value, false)
  assert.deepEqual(view.teamOptions.value.map(team => team.department_id), [10])
  assert.deepEqual(view.personOptions.value, [])
  assert.deepEqual(context.calls.map(call => call.name), ['overview', 'trend', 'teams', 'ranking'])
  assert.equal(context.calls.find(call => call.name === 'overview').params.scope_id, 10)
  view.changeScope('person'); await tick()
  assert.equal(view.noAnalysisPeople.value, true)
  assert.equal(context.calls.length, 4)
  const calls = []
  await mountScript('components/MetricOrderTabs.vue', { props: { presetUserId: null, presetDepartmentId: 10, periodRange: ['2026-01-01', '2026-12-02'] }, api: { metricOrders: async params => { calls.push(params); return { items: [], total: 0 } } } }, ['setFilter'])
  assert.equal(calls[0].department_id, 10)
  assert.equal(calls[0].user_id, undefined)
})

test('management can select a historical-only team while a regular untargeted user stays empty', async () => {
  const roster = { teams: [{ department_id: 10, name: 'Refund only', members: [] }], unassigned: [] }
  const manager = dashboardContext({ id: 9, roles: ['supervisor'] }, roster)
  const view = await mountScript('PerfDashboard.vue', manager, ['noAnalysisPeople', 'teamOptions', 'personOptions', 'changeScope', 'scopeId'])
  assert.equal(view.noAnalysisPeople.value, false)
  assert.deepEqual(view.personOptions.value, [])
  view.changeScope('team'); await tick()
  assert.equal(view.scopeId.value, 10)
  assert.equal(view.noAnalysisPeople.value, false)
  const regular = dashboardContext({ id: 3 }, roster)
  const regularView = await mountScript('PerfDashboard.vue', regular, ['noAnalysisPeople'])
  assert.equal(regularView.noAnalysisPeople.value, true)
  assert.deepEqual(regular.calls, [])
})
