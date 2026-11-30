import { customerHubClient } from './clients'

// 公海批次的两阶段背调：列出待触发的初步通过客户，并由用户手动触发详细背调
const unwrap = promise => promise.then(response => response.data)
const options = { showLoading: false, suppressToast: true }
const enc = value => encodeURIComponent(String(value))

export const publicPoolDetailedApi = {
  batches: params => unwrap(customerHubClient.get('/public-pool/batches', { ...options, params })),
  awaiting: batchId => unwrap(customerHubClient.get(`/public-pool/batches/${enc(batchId)}/awaiting-detailed`, options)),
  trigger: taskId => unwrap(customerHubClient.post(`/public-pool/tasks/${enc(taskId)}/trigger-detailed`, null, options)),
}
