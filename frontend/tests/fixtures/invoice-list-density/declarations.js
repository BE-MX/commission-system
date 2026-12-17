import { currentBeijingDateTime } from '../../../src/utils/datetime'

function sampleOptions(count, ...examples) {
  return [...examples.map(([value, label]) => ({ value, label: value + ' · ' + label })),
    ...Array.from({ length: count - examples.length }, (_, i) => ({
      value: 'TEST' + i, label: 'TEST' + i + ' · 模拟选项 ' + i,
    }))]
}

const dFields = [
  { key: 'tradeMode', label: '监管方式', required: true, options: sampleOptions(105, ['0110', '一般贸易'], ['3010', '货样广告品']) },
  { key: 'cutMode', label: '征免性质代码', required: true, options: sampleOptions(115, ['101', '一般征税']) },
  { key: 'tradeAreaCode', label: '贸易国别', required: true, options: sampleOptions(267, ['USA', '美国']) },
  { key: 'contrNo', label: '合同协议号', help: '一般贸易必填，最多 32 个字符。', required: false },
  { key: 'districtCode', label: '境内货源地', required: true, item: true, options: sampleOptions(1068, ['37169', '菏泽']) },
  { key: 'dutyMode', label: '征免方式', item: true, required: true, default: '1', options: sampleOptions(9, ['1', '照章征税']) },
]

const hsFields = [
  ['model', '规格型号'], ['knockdownUnit', '成交单位'], ['unitLegalFirst', '第一法定单位'],
  ['qtyLegalFirst', '第一法定数量'], ['unitLegalSecond', '第二法定单位'], ['qtyLegalSecond', '第二法定数量'],
].map(([key, label], index) => ({ key, label, required: index < 4, item: true }))

const choices = [
  ['无品牌', '境内自主品牌', '境内收购品牌', null, '境外品牌'],
  ['不享惠', '享惠', '不能确定是否享惠'],
]
const elements = ['品牌类型', '出口享惠情况', '制作材料', '长度（英寸）', 'GTIN', 'CAS', '其他'].map((label, index) => ({
  key: 'element' + (index + 2), label, required: index < 4,
  options: choices[index]?.flatMap((label, value) => label ? [{ label, value: String(value) }] : []) || [],
}))
export const hsSamples = [
  { hs_code: '6704200000', name_cn: '人发制假发', restricted: false },
  { hs_code: '6704110000', name_cn: '合成纤维制整顶假发', restricted: true },
].map(entry => ({ ...entry, elements, unit1: '035', unit1_name: '千克', unit2: '', unit2_name: '' }))

export function mockDeclarations(rows, state) {
  const records = new Map()
  return (request, key, action, data, auto) => {
    const body = request.data ? JSON.parse(request.data) : {}
    if (action === 'hs-code' && body.codes) return { items: hsSamples.filter(entry => body.codes.includes(entry.hs_code)) }
    if (action === 'hs-code') return { items: hsSamples.filter(entry => body.code
      ? entry.hs_code.startsWith(body.code) : entry.name_cn.includes(body.name)) }
    const created = data.shipments.filter(row => row.status === 'created')
    const shipments = created.map(({ id, tracking_no, carrier }) => ({
      id, tracking_no, carrier, channel: key === '7' && id === 1 ? 'DHL普货' : rows[key - 1].express_channel,
      status: records.get(key + '-' + id)?.status || 'new',
    }))
    const shipment = shipments.find(row => row.id === (body.shipment_id ?? request.params?.shipment_id)) || shipments[0]
    const response = { sandbox: data.sandbox, invoice_no: data.invoice_no, shipments, selected: null }
    if (!shipment) return response
    const id = key + '-' + shipment.id
    const manual = shipment.channel === 'FEDEX9610'
    const kind = shipment.channel.endsWith('9610') ? '9610' : shipment.channel === 'DHL报关' ? 'D' : 'C'
    const hs_lookup = shipment.channel === 'FEDEX普货'
    if (!records.has(id)) records.set(id, {
      ...shipment, shipment_id: shipment.id, kind, manual, account_label: created.find(s => s.id === shipment.id).dhl_account_label,
      revision: '1', events: [], status: id === '7-1' ? 'completed' : 'new',
      hs_lookup, fields: kind === 'D' ? dFields : hs_lookup ? hsFields : kind === '9610' ? [{ key: 'platform', label: '电商平台', required: true, options: [{ value: 'shop', label: '独立站' }] },
        { key: 'sizing', label: '规格', item: true, required: true, help: '请填写长度' }] : [],
      form: { order_no: 'ORDER-' + id, weight_kg: '0.30', currency: 'USD', extra: kind === 'D' ? { tradeMode: '0110', cutMode: '101', tradeAreaCode: '', contrNo: '' } : { platform: 'shop' },
        items: [{ description: 'Hair extensions', name_cn: hs_lookup ? '' : '发帘', hs_code: hs_lookup ? '6704200000' : '67042000', origin: 'CN',
          quantity: 2, unit_price: '25.00', weight_kg: '0.20', extra: kind === 'D' ? { districtCode: '', dutyMode: '1' } : hs_lookup ? { knockdownUnit: '011' } : { sizing: '14 in' } }] },
    })
    const record = records.get(id)
    if (auto) {
      record.status = ['blocked', 'needs_input'].includes(auto.status) ? 'draft' : auto.status
      record.issues = auto.issues
      if (auto.status === 'blocked') record.submit_blocker = auto.message
      if (auto.status === 'rejected') record.message = auto.message
    }
    if (action) {
      record.issues = []
      state.writes.push({ url: request.url, body })
      if (body.revision !== record.revision) throw new Error('Stale revision')
      record.revision = String(Number(record.revision) + 1)
      if (body.form) record.form = body.form
      record.status = { save: 'draft', submit: 'pending', refresh: 'completed', manual: body.outcome }[action]
      record.receipt = body.receipt
      record.message = body.note || ''
      record.updated_at = currentBeijingDateTime()
      record.events.unshift({ status: record.status, created_at: record.updated_at, message: record.message })
    }
    record.can_refresh = record.status === 'pending' && record.carrier === 'FEDEX'
    record.can_record = (manual || record.status === 'pending') && !record.can_refresh && record.status !== 'recorded'
    shipment.status = record.status
    response.selected = record
    return structuredClone(response)
  }
}
