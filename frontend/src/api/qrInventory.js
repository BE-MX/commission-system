import { qrInventoryClient as api } from './clients'

const quiet = { suppressToast: true }

// export const getQrStatus = (config = {}) => api.get('/status', config)
// export const resolveQrCode = (code, config = {}) => api.get('/resolve', { ...quiet, ...config, params: { code } })
export const getPlaces = (params = {}, config = {}) => api.get('/places', { ...config, params })
export const createPlace = (body, config = {}) => api.post('/places', body, config)
// export const getSkuCards = (params = {}, config = {}) => api.get('/sku-cards', { ...config, params })
// export const createSkuCard = (body, config = {}) => api.post('/sku-cards', body, config)
// export const getLabels = (params = {}, config = {}) => api.get('/labels', { ...config, params })
// export const inboundPrint = (body, config = {}) => api.post('/inbound/print', body, { ...quiet, ...config })
// export const inboundConfirm = (body, config = {}) => api.post('/inbound/confirm', body, { ...quiet, ...config })
// export const outboundCommit = (body, config = {}) => api.post('/outbound/commit', body, { ...quiet, ...config })
// export const transferCommit = (body, config = {}) => api.post('/transfer/commit', body, { ...quiet, ...config })
// export const reprintReplace = (body, config = {}) => api.post('/reprint', body, { ...quiet, ...config })
// export const gateVerify = (code, config = {}) => api.post('/gate/verify', { code }, { ...quiet, ...config })
// export const getCounts = (params = {}, config = {}) => api.get('/counts', { ...config, params })
// export const submitBlindCount = (body, config = {}) => api.post('/counts', body, { ...quiet, ...config })
// export const decideBlindCount = (countId, body, config = {}) => api.post(`/counts/${countId}/decision`, body, config)
// export const openingCommit = (body, config = {}) => api.post('/opening', body, config)
export const getPrintJobs = (params = {}, config = {}) => api.get('/print-jobs', { ...config, params })
// export const checkInvariants = (warehouseId, config = {}) =>
//   api.get('/invariants', { ...config, params: { warehouse_id: warehouseId } })
export const getPrintJob = (jobId, config = {}) => api.get(`/print-jobs/${jobId}`, { ...quiet, ...config })
export const retryPrintJob = (jobId, body, config = {}) => api.post(`/print-jobs/${jobId}/retry`, body, { ...quiet, ...config })
export const getPrinterStatus = (warehouseId, config = {}) =>
  api.get('/printer-status', { ...quiet, ...config, params: { warehouse_id: warehouseId } })
