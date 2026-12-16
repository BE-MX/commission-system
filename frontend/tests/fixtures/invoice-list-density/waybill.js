import { currentBeijingDate, currentBeijingDateTime } from '../../../src/utils/datetime'

function preview(label) {
  const canvas = document.createElement('canvas')
  canvas.width = 600
  canvas.height = 720
  const ctx = canvas.getContext('2d')
  ctx.fillStyle = 'white'
  ctx.fillRect(0, 0, 600, 720)
  ctx.fillStyle = 'black'
  ctx.font = 'bold 36px sans-serif'
  ctx.fillText('SAMPLE ONLY', 32, 70)
  ctx.fillText(label, 32, 160)
  ctx.fillText('NOT FOR SHIPPING', 32, 620)
  return new Promise(resolve => canvas.toBlob(resolve))
}

function pdf(label) {
  const content = 'BT /F 18 Tf 20 370 Td (SAMPLE ONLY ' + label + ') Tj ET'
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 500] /Contents 4 0 R /Resources << /Font << /F 5 0 R >> >> >>',
    '<< /Length ' + content.length + ' >>\nstream\n' + content + '\nendstream',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
  let file = '%PDF-1.4\n', table = 'xref\n0 6\n0000000000 65535 f \n'
  objects.forEach((obj, index) => {
    table += String(file.length).padStart(10, '0') + ' 00000 n \n'
    file += (index + 1) + ' 0 obj\n' + obj + '\nendobj\n'
  })
  return new Blob([file, table, 'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + file.length + '\n%%EOF'], { type: 'application/pdf' })
}

// No network requests, carrier credentials, print jobs or actual charges.
export function mockWaybill(rows, state) {
  rows[0].express_channel = 'DHL普货'
  rows[1].express_channel = 'FEDEX9610'
  rows[9].express_channel = 'DHL报关'
  const orders = new Map()
  function initial(row, sandbox) {
    const carrier = sandbox ? 'FEDEX' : 'DHL'
    const address = { company: '', phone: '1234567890', email: '', address2: '' }
    return {
      invoice_no: row.invoice_no, carrier, source_address: '1 Example Road, Miami, FL 33101, US', sandbox,
      draft: {
        shipper: { ...address, name: 'Sample Sender', country: 'CN', state: 'SD', city: 'Qingdao', postal_code: '266000', address1: '2 Sample Road' },
        recipient: { ...address, name: 'Test Customer', country: 'US', state: 'FL', city: 'Miami', postal_code: '33101', address1: '1 Example Road' },
        service: sandbox ? 'INTERNATIONAL_PRIORITY' : 'P', ship_date: currentBeijingDate(), currency: 'USD',
        items: [{ description: 'Hair extensions', hs_code: '', origin: 'CN', quantity: 2, unit_price: 25, weight_kg: 0.2 }],
        length_cm: 20, width_cm: 14, height_cm: 7, weight_kg: 0.3,
      },
      printer: 'TEST-PRINTER', revision: 'a'.repeat(64), shipment: null, shipments: [], blocking_reason: '',
    }
  }
  return async request => {
    const [, key, action, page] = request.url.split('/')
    if (!orders.has(key)) orders.set(key, initial(rows[Number(key) - 1], key === '2'))
    const data = orders.get(key)
    const selected = data.shipments.find(s => s.id === request.params?.shipment_id)
    const result = body => ({ data: body, status: 200, statusText: 'OK', headers: {}, config: request })
    if (action === 'preview') return result(await preview(selected.tracking_no + ' / ' + page))
    if (action === 'label') return result(pdf(selected.tracking_no))
    if (request.method === 'post') {
      state.writes.push({ url: request.url, params: request.params, body: request.data })
      if (action === 'reprint') {
        if (selected.print_job_id !== request.params.print_job_id) throw new Error('Stale print job')
        selected.print_job_id++
        selected.print_status = 'pending'
        selected.print_error = ''
      } else {
        const id = data.shipments.length + 1
        data.shipment = { id, status: 'created', created_at: currentBeijingDateTime(), tracking_no: 'TEST-' + key + '-' + id,
          carrier: data.carrier, print_channel: data.sandbox ? '' : key === '10' ? 'OLD' : 'PACK_2',
          printer: key === '10' ? '' : data.printer, page_count: 2, print_job_id: data.sandbox ? null : id * 100,
          print_status: data.sandbox ? 'sandbox' : 'pending' }
        data.shipments.unshift(data.shipment)
        data.revision = String(id).padStart(64, '0')
      }
    } else {
      for (const row of data.shipments.filter(row => row.print_status === 'pending')) {
        row.print_status = key === '10' ? 'failed' : 'sent'
        if (row.print_status === 'failed') row.print_error = '模拟打印机离线'
      }
    }
    return result({ code: 200, data: structuredClone(data) })
  }
}
