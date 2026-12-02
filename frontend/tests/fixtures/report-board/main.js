import { createApp, h } from 'vue'
import { createRouter, createMemoryHistory, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import '../../../src/styles/tokens.css'
import { perfGoalApi } from '../../../src/api/perfGoal.js'
import ReportBoard from '../../../src/views/perf-goal/ReportBoard.vue'

const metrics = { gmv: { achieved: 1864000, target: 2000000, rate: .932 }, new_sign: { achieved: 0, target: 0, rate: null }, repeat_customers: { achieved: 86, target: 80, rate: 1.075 }, repeat_amount: { achieved: -12.34, target: null, rate: null } }
const base = { period_label: '2026 年 11 月', start: '2026-11-01', end: '2026-11-30', as_of: '2026-11-30', time_progress: 1, metrics, metric_details: { gmv: [{ date: '2026-11-02', achieved: 1864000 }, { date: '2026-11-05', achieved: -20000 }, { date: '2026-11-07', achieved: 0 }, { date: '2026-11-10', achieved: null }], new_sign: [] } }
const person = { ...base, scope: 'person', scope_id: '1', scope_name: '示例员工', children: [] }
const team = { ...base, scope: 'team', scope_id: '1', scope_name: '示例战队', children: [person] }
perfGoalApi.reportBoard = async id => {
  if (id === 'error') throw { response: { status: 403 } }
  if (id === 'historical') return { source: 'frozen_text', content_md: '历史文字报告', root: { ...base, scope: 'company', scope_id: 'all', scope_name: '历史公司', children: [], metric_details: {} } }
  if (id === 'historical-summary') {
    const historicalPerson = { ...person, metric_details: {} }
    const historicalTeam = { ...team, metric_details: {}, children: [historicalPerson] }
    return { source: 'matched_snapshot', root: { ...base, scope: 'company', scope_id: 'all', scope_name: '历史公司', children: [historicalTeam], metric_details: {} } }
  }
  if (id === 'unavailable') return { source: 'unavailable', root: null, notice: '此报告无法匹配冻结数据。' }
  if (id === 'long' || id === 'missing') return { source: 'snapshot', root: { ...base, scope: 'person', scope_id: 'long', scope_name: '长周期验证', children: [], metric_details: { gmv: id === 'missing' ? [{ date: '2026-11-01', achieved: null }] : Array.from({ length: 30 }, (_, index) => ({ date: `2026-11-${String(index + 1).padStart(2, '0')}`, achieved: index % 3 === 0 ? -100 : 200 })) } } }
  if (id === 'slow') await new Promise(resolve => setTimeout(resolve, 400))
  return { source: 'snapshot', notice: '示例数据 · 自动验证', root: { ...base, scope: 'company', scope_id: 'all', scope_name: '示例公司', children: [team, { ...team, scope_id: '2', scope_name: '负值战队', metrics: { ...metrics, gmv: { achieved: -20000, target: 100000, rate: -.2 } } }, { ...team, scope_id: '3', scope_name: '缺项战队', metrics: { ...metrics, gmv: { achieved: null, target: null, rate: null } } }, { ...person, scope_id: '4', scope_name: '直属示例' }] } }
}
const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:id', component: ReportBoard }] })
await router.push('/1')
const app = createApp({ render: () => h(RouterView) })
app.use(router).use(ElementPlus).mount('#app')
window.reportBoardTestRouter = router
