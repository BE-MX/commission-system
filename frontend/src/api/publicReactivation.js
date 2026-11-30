import { publicReactivationClient } from './clients'

// 统一信封 {code, message, data}：返回 data 部分
const unwrap = promise => promise.then(response => response.data)
const enc = value => encodeURIComponent(String(value))

export const publicReactivationApi = {
  batches: (config = {}) => unwrap(publicReactivationClient.get('/batches', config)),
  batchMembers: (batchId, config = {}) => unwrap(publicReactivationClient.get(`/batches/${enc(batchId)}/members`, config)),
  overview: (config = {}) => unwrap(publicReactivationClient.get('/overview', config)),
  qualify: (id, data, config = {}) => unwrap(publicReactivationClient.post(`/items/${enc(id)}/qualify`, data, config)),
  items: (params, config = {}) => unwrap(publicReactivationClient.get('/items', { ...config, params })),
  item: (id, config = {}) => unwrap(publicReactivationClient.get(`/items/${enc(id)}`, config)),
  enroll: (data, config = {}) => unwrap(publicReactivationClient.post('/items', data, config)),
  startSequence: (id, data, config = {}) => unwrap(publicReactivationClient.post(`/items/${enc(id)}/sequence`, data, config)),
  approveStep: (id, data, config = {}) => unwrap(publicReactivationClient.post(`/steps/${enc(id)}/approve`, data, config)),
  checkInStep: (id, data, config = {}) => unwrap(publicReactivationClient.post(`/steps/${enc(id)}/check-in`, data, config)),
  upgrade: (id, config = {}) => unwrap(publicReactivationClient.post(`/items/${enc(id)}/upgrade`, null, config)),
}
