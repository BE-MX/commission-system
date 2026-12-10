import { createApp, h } from 'vue'
import { createRouter, createMemoryHistory, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import '../../../src/styles/tokens.css'
import { perfGoalApi } from '../../../src/api/perfGoal.js'
import ReportBoard from '../../../src/views/perf-goal/ReportBoard.vue'

const metrics = { gmv: { achieved: 1864000, target: 2000000, rate: .932 }, new_sign: { achieved: 0, target: 0, rate: null }, repeat_customers: { achieved: 86, target: 80, rate: 1.075 }, repeat_amount: { achieved: -12.34, target: null, rate: null } }
const base = { period_label: '2026 年 11 月', start: '2026-11-01', end: '2026-11-30', as_of: '2026-11-30', time_progress: 1, metrics, attainment: { gmv: { achieved: 0, total: 0, percentage: null }, new_sign: { achieved: 0, total: 0, percentage: null } } }
const month = (m, newSign, level) => ({ month: m, complete: true, metrics: {
  new_sign: { achieved: newSign, target: 10, rate: newSign / 10, level }, repeat_customers: { achieved: 8, target: 8, rate: 1, level: 'green' },
  gmv: { achieved: 1800000, target: 2000000, rate: .9, level: 'amber' } } })
const progress = {
  level: 'red', months_left: 1,
  months: [month(6, 11, 'green'), month(7, 10, 'green'), month(8, 12, 'green'), month(9, 10, 'green'), month(10, 7, 'red'), month(11, 0, 'red')],
  alerts: [{ metric: 'new_sign', level: 'red', text: '新签客户本月只完成 0%，低于 80%' }, { metric: 'new_sign', level: 'red', text: '新签客户已连续 2 个月没完成目标' },
    { metric: 'gmv', level: 'amber', text: '业绩全年进度比计划少 120 万美元' }, { metric: 'repeat_customers', level: 'amber', text: '复购客户全年进度比计划少 3 个' }],
  metrics: {
    new_sign: { year_target: 120, achieved: 95, rate: .7917, planned: 110, plan_rate: .9167, behind: 15, remaining: 25, monthly_need: 25, miss_streak: 2, year_level: 'amber' },
    repeat_customers: { year_target: 100, achieved: 86, rate: .86, planned: 89, plan_rate: .89, behind: 3, remaining: 14, monthly_need: 14, miss_streak: 0, year_level: 'amber' },
    gmv: { year_target: 24000000, achieved: 20800000, rate: .8667, planned: 22000000, plan_rate: .9167, behind: 1200000, remaining: 3200000, monthly_need: 3200000, miss_streak: 0, year_level: 'amber' } } }
const person = { ...base, scope: 'person', scope_id: '1', scope_name: '示例员工', children: [] }
const teamMember = { user_id: 1, name: '示例员工', team_name: '示例战队', metrics, progress }
const secondSeller = { user_id: 2, name: '直属示例', team_name: '', metrics: { ...metrics, gmv: { achieved: 950000, target: 800000, rate: 1.1875 }, repeat_customers: { achieved: 103, target: 100, rate: 1.03 } } }
const missingSeller = { user_id: 3, name: '缺项示例', team_name: '', metrics: { ...metrics, gmv: { achieved: null, target: null, rate: null } } }
const team = { ...base, scope: 'team', scope_id: '1', scope_name: '示例战队', progress, people: [teamMember], children: [person],
  follow_ups: [{ kind: 'person', name: '示例员工', team: '示例战队', items: [{ metric: 'new_sign', streak: 2, text: '新签客户连续 2 个月没完成目标' }] }] }
perfGoalApi.reportBoard = async id => {
  if (id === 'error') throw { response: { status: 403 } }
  if (id === 'historical') return { source: 'frozen_text', content_md: '历史文字报告', root: { ...base, scope: 'company', scope_id: 'all', scope_name: '历史公司', children: [], metric_details: {} } }
  if (id === 'historical-summary') {
    const historicalTeam = { ...team, people: [], metric_details: {}, children: [] }
    return { source: 'matched_snapshot', root: { ...base, scope: 'company', scope_id: 'all', scope_name: '历史公司', people: [teamMember], children: [historicalTeam], metric_details: {} } }
  }
  if (id === 'unavailable') return { source: 'unavailable', root: null, notice: '此报告无法匹配冻结数据。' }
  if (id === 'person') return { source: 'frozen_report', root: person }
  if (id === 'slow') await new Promise(resolve => setTimeout(resolve, 400))
  if (id === 'live') {
    const live = { ...base, as_of: '2026-11-20', time_progress: .6, remaining_workdays: 8, metrics: { ...metrics, gmv: { achieved: 1000000, target: 2000000, rate: .5 } } }
    return { source: 'frozen_report', root: { ...live, scope: 'company', scope_id: 'all', scope_name: '示例公司', people: [teamMember, secondSeller], children: [team] } }
  }
  const attainment = { ...base.attainment, gmv: { achieved: 1, total: 2, percentage: 50 } }
  const highlight = { metric: 'repeat_customers', achieved: 86, target: 80, rate: 1.075, gap: 6 }
  return { source: 'frozen_report', notice: '示例数据 · 自动验证', advice: { summary: '新签连续两个月没完成，复购稳定。', suggestions: ['本周梳理重点客户，至少新增 3 个有效商机', '下月新签不少于 12 个'] }, root: { ...base, progress, follow_ups: team.follow_ups, attainment, highlight, scope: 'company', scope_id: 'all', scope_name: '示例公司', people: [teamMember, secondSeller, missingSeller], children: [team, { ...team, progress: undefined, scope_id: '2', scope_name: '负值战队', metrics: { ...metrics, gmv: { achieved: -20000, target: 100000, rate: -.2 } } }, { ...team, progress: undefined, scope_id: '3', scope_name: '缺项战队', metrics: { ...metrics, gmv: { achieved: null, target: null, rate: null } } }] } }
}
const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:id', component: ReportBoard }] })
await router.push('/1')
const app = createApp({ render: () => h(RouterView) })
app.use(router).use(ElementPlus).mount('#app')
window.reportBoardTestRouter = router
