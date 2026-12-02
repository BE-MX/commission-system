import { perfGoalClient as client } from './clients'

import { unwrapPerfGoalResponse, overviewPercentages, teamPercentages, rankingPercentages } from './perfGoalPayload.js'

const unwrap = promise => promise.then(unwrapPerfGoalResponse)
const options = params => ({ params, showLoading: false })

/**
 * 绩效目标管理 API。后端契约见 docs（base /api/perf-goals）：
 * roster / periods(+activate) / goals / split / team-goals(+recalc) / audits /
 * overview / trend / teams / ranking / metric-orders / reports(+resend) / reports-schedule / config
 */
export const perfGoalApi = {
  roster: (config = {}, params) => unwrap(client.get('/roster', { ...config, ...options(params) })),

  periods: (config = {}) => unwrap(client.get('/periods', { ...config, ...options() })),
  createPeriod: payload => unwrap(client.post('/periods', payload)),
  activatePeriod: id => unwrap(client.post(`/periods/${id}/activate`)),
  activePeriod: (config = {}) => unwrap(client.get('/periods/active', { ...config, ...options() })),

  goals: (periodId, params, config = {}) => unwrap(client.get(`/periods/${periodId}/goals`, { ...config, ...options(params) })),
  saveGoals: (periodId, rows) => unwrap(client.put(`/periods/${periodId}/goals`, { rows })),
  splitGoals: (periodId, payload) => unwrap(client.post(`/periods/${periodId}/split`, payload)),

  teamGoals: (periodId, params, config = {}) => unwrap(client.get(`/periods/${periodId}/team-goals`, { ...config, ...options(params) })),
  saveTeamGoals: (periodId, rows) => unwrap(client.put(`/periods/${periodId}/team-goals`, { rows })),
  recalcTeamGoals: periodId => unwrap(client.post(`/periods/${periodId}/team-goals/recalc`)),

  audits: (periodId, params, config = {}) => unwrap(client.get(`/periods/${periodId}/audits`, { ...config, ...options(params) })),

  overview: (params, config = {}) => unwrap(client.get('/overview', { ...config, ...options(params) })).then(overviewPercentages),
  trend: (params, config = {}) => unwrap(client.get('/trend', { ...config, ...options(params) })),
  teams: (params, config = {}) => unwrap(client.get('/teams', { ...config, ...options(params) })).then(teamPercentages),
  ranking: (params, config = {}) => unwrap(client.get('/ranking', { ...config, ...options(params) })).then(rankingPercentages),
  metricOrders: (params, config = {}) => unwrap(client.get('/metric-orders', { ...config, ...options(params) })),

  reports: (params, config = {}) => unwrap(client.get('/reports', { ...config, ...options(params) })),
  report: (id, config = {}) => unwrap(client.get(`/reports/${id}`, { ...config, ...options() })),
  reportBoard: (id, config = {}) => unwrap(client.get(`/reports/${id}/board`, { ...config, ...options() })),
  reportBoardImage: (id, config = {}) => client.get(`/reports/${id}/board/image`, {
    ...config, ...options(), responseType: 'blob',
  }).then(response => response.data),
  resendReport: (id, config = {}) => unwrap(client.post(`/reports/${id}/resend`, undefined, config)),
  reportSchedule: (config = {}) => unwrap(client.get('/reports-schedule', { ...config, ...options() })),

  getConfig: (config = {}) => unwrap(client.get('/config', { ...config, ...options() })),
  saveConfig: payload => unwrap(client.put('/config', payload)),
}
