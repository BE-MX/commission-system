import { mockDeclarations } from './declarations'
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
  const regular = '普货 / 报关 · 尾号 1100'
  const ecommerce = '跨境电商 · 尾号 4243'
  rows[0].express_channel = 'DHL普货'
  rows[1].express_channel = 'FEDEX9610'
  rows[2].express_channel = 'DHL9610'
  rows[3].express_channel = 'DHL9610'
  Object.assign(rows[6], { express_channel: 'DHL9610', commerce_status: 'confirmed' })
  rows[9].express_channel = 'DHL报关'
  const auto = new URLSearchParams(location.search).get('auto')
  const messages = {
    needs_input: '申报资料不完整，请补齐后提交。',
    blocked: '尚未开通在线申报，请联系管理员。',
    rejected: '承运商未受理，请核对申报品名。',
    pending: '已提交申报，等待承运商处理。',
    uncertain: '申报结果待核实，请勿重复提交。',
  }
  if (auto === 'needs_input') rows[0].express_channel = 'DHL报关'
  const orders = new Map()
  function initial(row, sandbox) {
    const carrier = sandbox ? 'FEDEX' : 'DHL'
    const address = { company: '', phone: '1234567890', email: '', address2: '' }
    return {
      auto_declare: Object.hasOwn(messages, auto) && row.id !== 2,
      auto_declare_hint: auto === 'blocked' ? messages.blocked : '建单后将自动填写申报单，资料完整时自动向承运商提交申报，缺项时请补齐后提交。',
      invoice_no: row.invoice_no, carrier, source_address: '1 Example Road, Miami, FL 33101, US', sandbox,
      draft: {
        shipper: { ...address, name: 'Sample Sender', country: 'CN', state: 'SD', city: 'Qingdao', postal_code: '266000', address1: '2 Sample Road' },
        recipient: { ...address, name: 'Test Customer', country: 'US', state: 'FL', city: 'Miami', postal_code: '33101', address1: '1 Example Road' },
        service: sandbox ? 'INTERNATIONAL_PRIORITY' : 'P', ship_date: currentBeijingDate(), currency: 'USD',
        items: [{ description: 'Hair extensions', hs_code: '', origin: 'CN', quantity: 2, unit_price: 25, weight_kg: 0.2 }],
        length_cm: 20, width_cm: 14, height_cm: 7, weight_kg: 0.3,
      },
      printer: 'TEST-PRINTER', revision: 'a'.repeat(64), shipment: null, shipments: [],
      dhl_account_label: sandbox || row.id === 4 ? '' : row.express_channel === 'DHL9610' ? ecommerce : regular,
      blocking_reason: row.id === 4 ? 'DHL9610 月结账号尚未开通，请联系管理员。' : '',
    }
  }
  const history = initial(rows[6], false)
  history.shipments = [regular, ''].map((dhl_account_label, index) => ({
    id: 2 - index, status: 'created', created_at: currentBeijingDateTime(), tracking_no: 'TEST-7-' + (2 - index),
    carrier: 'DHL', dhl_account_label, printer: history.printer, page_count: 2, print_job_id: (2 - index) * 100, print_status: 'sent',
  }))
  history.shipment = history.shipments[0]
  orders.set('7', history)
  const declarations = mockDeclarations(rows, state)
  const mode = new URLSearchParams(location.search).get('declarations')
  if (mode === '1' || mode === 'D') {
    if (mode === 'D') rows[0].express_channel = 'DHL报关'
    rows[4].express_channel = 'FEDEX普货'
    for (const key of [1, 2, 3, 5, 10]) {
      const sample = initial(rows[key - 1], [2, 5].includes(key))
      sample.shipment = { ...history.shipment, id: 1, tracking_no: 'TEST-' + key + '-1', carrier: sample.carrier,
        dhl_account_label: sample.dhl_account_label }
      sample.shipments = [sample.shipment]
      orders.set(String(key), sample)
    }
  }
  return async request => {
    const [, key, action, page] = request.url.split('/')
    if (!orders.has(key)) orders.set(key, initial(rows[Number(key) - 1], key === '2'))
    const data = orders.get(key)
    const selected = data.shipments.find(s => s.id === request.params?.shipment_id)
    const result = body => ({ data: body, status: 200, statusText: 'OK', headers: {}, config: request })
    if (action === 'declarations') return result({ code: 200, data: declarations(request, key, page, data) })
    if (action === 'preview') return result(await preview(selected.tracking_no + ' / ' + page))
    if (action === 'label') return result(pdf(selected.tracking_no))
    let auto_declaration = null
    if (request.method === 'post') {
      state.writes.push({ url: request.url, params: request.params, body: request.data })
      if (action === 'reprint') {
        if (selected.print_job_id !== request.params.print_job_id) throw new Error('Stale print job')
        selected.print_job_id++
        selected.print_status = 'pending'
        selected.print_error = ''
      } else {
        if (data.blocking_reason) throw new Error(data.blocking_reason)
        const id = data.shipments.length + 1
        data.shipment = { id, status: 'created', created_at: currentBeijingDateTime(), tracking_no: 'TEST-' + key + '-' + id,
          carrier: data.carrier, print_channel: data.sandbox ? '' : key === '10' ? 'OLD' : 'PACK_2',
          printer: key === '10' ? '' : data.printer, page_count: 2, print_job_id: data.sandbox ? null : id * 100,
          dhl_account_label: data.dhl_account_label,
          print_status: data.sandbox ? 'sandbox' : 'pending' }
        data.shipments.unshift(data.shipment)
        if (data.auto_declare && JSON.parse(request.data).auto_declare) {
          auto_declaration = { shipment_id: id, status: auto, message: messages[auto], issues: [] }
          if (auto === 'needs_input' && key === '1') auto_declaration.issues = [
            { item: 0, field: 'tradeAreaCode', msg: '请填写贸易国别。' },
            { item: 0, field: 'contrNo', msg: '请填写合同协议号。' },
            { item: 1, field: 'districtCode', msg: '请填写境内货源地。' },
          ]
          declarations({ params: { shipment_id: id } }, key, null, data, auto_declaration)
        }
        data.revision = String(id).padStart(64, '0')
      }
    } else {
      for (const row of data.shipments.filter(row => row.print_status === 'pending')) {
        row.print_status = key === '10' ? 'failed' : 'sent'
        if (row.print_status === 'failed') row.print_error = '模拟打印机离线'
      }
    }
    return result({ code: 200, data: { ...structuredClone(data), auto_declaration } })
  }
}
