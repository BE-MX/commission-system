import { lotInventoryClient as api } from './clients'

const quiet = { suppressToast: true, showLoading: false }
const read = (path, params) => api.get(path, { ...quiet, params })
const write = (path, body) => api.post(path, body, quiet)

export const lotInventory = {
  station: () => read('/station'),
  places: warehouse_id => read('/places', { warehouse_id }),
  search: (warehouse_id, q, signal) => api.get('/search', { ...quiet, params: { warehouse_id, q }, signal }),
  voiceSearch: (warehouse_id, text, signal, typed = false) => api.post('/voice/search', { warehouse_id, text, typed }, { ...quiet, signal }),
  resolve: (warehouse_id, identity) => read('/resolve', { warehouse_id, ...identity }),
  arrivals: (warehouse_id, query) => read('/arrivals', { warehouse_id, ...query }),
  balances: (warehouse_id, query = {}) => read('/balances', { warehouse_id, ...query }),
  history: (warehouse_id, query = {}) => read('/history', { warehouse_id, ...query }),
  outbound: body => write('/outbound/view', body),
  previewPick: body => write('/outbound/preview', body),
  pick: body => write('/outbound/pick', body),
  undoPick: body => write('/outbound/undo', body),
  operation: body => write('/operations', body),
  undo: body => write('/undo', body),
  freezeForOpening: body => write('/cutover/freeze', body),
  cutover: body => write('/cutover', body),
  reconcile: warehouse_id => read('/reconcile', { warehouse_id }),
}
