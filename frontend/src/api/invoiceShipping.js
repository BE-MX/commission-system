import { invoiceShippingClient as client } from './clients'

const options = { showLoading: false, suppressToast: true }
const writeOptions = { ...options, timeout: 90000 }
export const invoiceShipping = {
  async read(id, signal) {
    return (await client.get(`/${id}`, { ...options, signal })).data
  },
  async create(id, body) {
    return (await client.post(`/${id}`, body, body.auto_declare ? { ...writeOptions, timeout: 120000 } : writeOptions)).data
  },
  async reprint(id, shipment_id, print_job_id) {
    return (await client.post(`/${id}/reprint`, null, { ...writeOptions, params: { shipment_id, print_job_id } })).data
  },
  preview(id, shipment_id, page, signal) {
    return client.get(`/${id}/preview/${page}`, { ...options, signal, params: { shipment_id }, responseType: 'blob' })
  },
  label(id, shipment_id, signal) {
    return client.get(`/${id}/label`, { ...options, signal, params: { shipment_id }, responseType: 'blob' })
  },
}

export const invoiceDeclarations = {
  async lookupHs(id, body, signal) {
    return (await client.post(`/${id}/declarations/hs-code`, body, { ...options, signal })).data
  },
  async read(id, shipment_id, signal) {
    return (await client.get(`/${id}/declarations`, { ...options, signal, params: { shipment_id } })).data
  },
  async write(id, action, body) {
    return (await client.post(`/${id}/declarations/${action}`, body, writeOptions)).data
  },
}
