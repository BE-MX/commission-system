import { domesticFollowupClient as client } from './clients'

// 页面自己给反馈（utils/feedback），不走全局 loading / toast
const quiet = { showLoading: false, suppressToast: true }
const data = res => res.data
const get = (url, params, options) => client.get(url, { ...quiet, ...options, params }).then(data)
const post = (url, body) => client.post(url, body, quiet).then(data)

export const followupApi = {
  config: () => get('/config'),
  saveConfig: body => client.put('/config', body, quiet).then(data),
  templates: () => get('/templates'),
  template: (code, version) => get(`/templates/${code}`, version ? { version } : undefined),
  templateVersions: code => get(`/admin/templates/${code}/versions`),
  saveTemplate: (code, body) => client.put(`/admin/templates/${code}`, body, quiet).then(data),
  dicts: () => get('/dicts'),
  users: q => get('/users', { q }),
  searchCustomers: q => get('/customers/search', { q }),
  createProspect: body => post('/customers/prospect', typeof body === 'string' ? { shop_name: body } : body),
  prepContext: (customerId, sourceTaskId) => get(`/customers/${customerId}/prep-context`, sourceTaskId ? { source_task_id: sourceTaskId } : undefined),
  preps: customerId => get(`/customers/${customerId}/preps`),
  prep: id => get(`/preps/${id}`),
  createPrep: body => post('/preps', body),
  updatePrep: (id, body) => client.put(`/preps/${id}`, body, quiet).then(data),
  generatePrepStrategy: id => post(`/preps/${id}/strategy`, {}),
  prepStrategy: id => get(`/preps/${id}/strategy`),
  prepFeedback: (id, feedback) => post(`/preps/${id}/feedback`, { feedback }),
  abandonPrep: id => post(`/preps/${id}/abandon`, {}),
  clonePrep: (id, body) => post(`/preps/${id}/clone`, body),
  timeline: (customerId, params, options) => get(`/customers/${customerId}/timeline`, params, options),
  customerOverview: (params, options) => get('/customer-overview', params, options),
  customerSummary: (id, options) => get(`/customers/${id}/overview`, undefined, options),
  updateCustomerContact: (id, body) => client.put(`/customers/${id}/contact`, body, quiet).then(data),
  updateCustomerDeal: (id, body) => client.put(`/customers/${id}/deal-status`, body, quiet).then(data),
  collaboration: (id, options) => get(`/collaboration/${id}`, undefined, options),
  collaborationAction: (id, body) => post(`/collaboration/${id}/actions`, body),
  collaborationCandidates: (id, purpose) => get(`/collaboration/${id}/candidates`, { purpose }),
  collaborationTasks: (id, action) => get(`/collaboration/${id}/tasks`, { action }),
  collaborationEvents: (id, params, options) => get(`/collaboration/${id}/events`, params, options),
  collaborationScopes: (params, options) => get('/collaboration/settings/scopes', params, options),
  collaborationUsers: q => get('/collaboration/settings/users', { q }),
  collaborationThresholds: () => get('/collaboration/settings/thresholds'),
  saveCollaborationThresholds: body => client.put('/collaboration/settings/thresholds', body, quiet).then(data),
  addCollaborationScope: body => post('/collaboration/settings/scopes', body),
  removeCollaborationScope: id => client.delete(`/collaboration/settings/scopes/${id}`, quiet).then(data),
  collaborationInitialization: (params, options) => get('/collaboration/initialize', params, options),
  initializeCollaboration: items => post('/collaboration/initialize', { items }),
  collaborationCoordination: (params, options) => get('/collaboration/coordination', params, options),
  upload(file) {
    const form = new FormData()
    form.append('file', file)
    return client.post('/attachments', form, { ...quiet, headers: { 'Content-Type': 'multipart/form-data' } }).then(data)
  },
  // 截图走鉴权端点，<img src> 不带 token：取 blob 转 object URL（memory feedback_iframe-auth-vhtml）
  async attachmentUrl(id) {
    const res = await client.get(`/attachments/${id}/file`, { ...quiet, responseType: 'blob' })
    return URL.createObjectURL(res.data)
  },
  // 录音最大 200MB：单独放宽超时并回报进度；转写在办公室异步完成，前端只轮询状态
  uploadRecording(file, { followupId, hotwords, onProgress } = {}) {
    const form = new FormData()
    form.append('file', file)
    if (followupId) form.append('followup_id', followupId)
    if (hotwords) form.append('hotwords', hotwords)
    return client.post('/recordings', form, {
      ...quiet, timeout: 15 * 60 * 1000, headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: e => onProgress?.(e.total ? Math.round(e.loaded * 100 / e.total) : 0),
    }).then(data)
  },
  recording: id => get(`/recordings/${id}`),
  retryRecording: id => post(`/recordings/${id}/retry`, {}),
  organizeRecording: id => post(`/recordings/${id}/organize`, {}),
  downloadTranscript: id => client.get(`/recordings/${id}/transcript.txt`, { ...quiet, responseType: 'blob' }),
  directSave: body => post('/followups', body),
  followups: (params, options) => get('/followups', params, options),
  followupAuthors: (params, options) => get('/followups/authors', params, options),
  followup: id => get(`/followups/${id}`),
  editFollowup: (id, body) => client.put(`/followups/${id}`, body, quiet).then(data),
  followupHistory: id => get(`/followups/${id}/history`),
  createDraft: body => post('/drafts', body),
  drafts: params => get('/drafts', params),
  draft: id => get(`/drafts/${id}`),
  confirmDraft: (id, body) => post(`/drafts/${id}/confirm`, body),
  discardDraft: id => client.delete(`/drafts/${id}`, quiet).then(data),
  tasks: params => get('/tasks', params),
  deleteTask: id => client.delete(`/tasks/${id}`, quiet).then(data),
  summary: params => get('/tasks/summary', params),
  snooze: (id, days) => post(`/tasks/${id}/snooze`, { days }),
  completeAction: (id, body) => post(`/tasks/${id}/complete`, body),
  updateAction: (id, body) => client.put(`/tasks/${id}`, body, quiet).then(data),
  cancelAction: (id, body) => post(`/tasks/${id}/cancel`, body),
  receiptOk: (id, requestId) => post(`/tasks/${id}/receipt-ok`, { request_id: requestId }),
  items: params => get('/items', params),
  resolveItem: (id, body) => post(`/items/${id}/resolve`, body),
  transferItem: (id, body) => post(`/items/${id}/transfer`, body),
  personalStats: params => get('/stats/personal', params),
  teamStats: params => get('/stats/team', params),
  statsRhythm: params => get('/stats/rhythm', params),
  missingToday: () => get('/stats/missing-today'),
  statsDrilldown: params => get('/stats/drilldown', params),
  churnMap: params => get('/stats/churn-map', params),
  insights: params => get('/insights', params),
  refreshInsights: body => post('/insights/refresh', body),
  insightRefreshStatus: id => get(`/insights/jobs/${id}`),
  insightFeedback: (id, feedback) => post(`/insights/${id}/feedback`, { feedback }),
  adoptInsight: (id, note) => post(`/insights/${id}/adopt`, { note }),
  insightToTask: (id, body) => post(`/insights/${id}/to-task`, body),
}

// request.js 的响应拦截器已经把 axios 响应换成 {code,message,data} 信封，这里再取一层 .data，
// 调用方拿到的就是业务数据本身，不要再写 (await followupApi.x()).data（同 domesticDecision.js 用法）
export function apiError(error, fallback = '操作失败') {
  return error?.response?.data?.detail || error?.response?.data?.message || fallback
}
