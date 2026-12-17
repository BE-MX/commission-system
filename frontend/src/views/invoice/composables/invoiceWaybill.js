import { isAmount, isEmail } from '../../../utils/validators.js'
import { statusDictionary } from '../../../utils/status.js'
import { currentBeijingDate } from '../../../utils/datetime.js'

export const waybillServices = {
  FEDEX: [
    ['INTERNATIONAL_PRIORITY', '国际优先'],
    ['INTERNATIONAL_ECONOMY', '国际经济'],
  ],
  DHL: [['P', '全球快递（P）'], ['Y', '中午 12 点前送达（Y）']],
}

export const waybillStatus = statusDictionary([
  ['creating', '建单中', 'warning'], ['uncertain', '建单结果待核实', 'warning'],
  ['created', '已创建', 'success'], ['failed', '建单失败', 'danger'],
])
export const printStatus = statusDictionary([
  ['pending', '等待打印', 'warning'], ['printing', '正在打印', 'warning'],
  ['sent', '已发送至打印机', 'success'], ['failed', '打印失败', 'danger'],
  ['cancelled', '已取消排队', 'info'], ['sandbox', '测试面单，不打印', 'info'],
])

export function hasWaybillEntry(row) {
  return !row.delegate_read_only && !row.delegate_portal_followup
    && /^(DHL|FEDEX)(普货|9610|报关)?$/i.test(String(row.shipping_carrier || row.express_channel || '').trim())
}

export const partyFields = [
  ['name', '姓名', 2], ['company', '公司', 2], ['phone', '电话', 2], ['email', '邮箱', 2],
  ['country', '国家代码', 1, '如 US'], ['state', '州 / 省', 1], ['city', '城市', 1], ['postal_code', '邮编', 1],
  ['address1', '街道地址', 2], ['address2', '补充地址', 2],
]
export function partyRequired(party, key) {
  return ['name', 'phone', 'country', 'city', 'address1'].includes(key)
    || (['state', 'postal_code'].includes(key) && /^(US|CA)$/i.test(party.country?.trim()))
}

const clean = value => String(value ?? '').trim()
const code = value => clean(value).toUpperCase()
const ascii = value => /^[ -~]+$/.test(value)
const invalidCode = value => !/^[A-Z]{2}$/.test(value)
const positiveInt = value => /^\d+$/.test(clean(value)) && Number.isSafeInteger(Number(value)) && Number(value) > 0

// Normalize only the transport fields. The invoice itself is never edited by the waybill form.
export function waybillPayload(draft, carrier, revision, previousId) {
  const errors = {}
  const body = { service: draft.service, ship_date: draft.ship_date, currency: code(draft.currency),
    revision, previous_id: previousId }
  if (!waybillServices[carrier]?.some(([value]) => value === draft.service)) errors.service = '请选择运输服务'
  if (!draft.ship_date) errors.ship_date = '请选择寄件日期'
  else if (draft.ship_date < currentBeijingDate()) errors.ship_date = '不能早于北京时间今天'
  if (!/^[A-Z]{3}$/.test(body.currency)) errors.currency = '请填三位币种代码'
  for (const party of ['recipient', 'shipper']) {
    body[party] = {}
    for (const [key, label] of partyFields) {
      const value = body[party][key] = key === 'country' ? code(draft[party][key]) : clean(draft[party][key])
      const field = party + '.' + key
      if (!value && partyRequired(draft[party], key)) errors[field] = '请填写' + label
      else if (key === 'country' && invalidCode(value)) errors[field] = '请填两位国家代码'
      else if (key === 'country' && (party === 'shipper') !== (value === 'CN')) errors[field] = '仅支持中国大陆寄往境外'
      else if (key === 'state' && partyRequired(draft[party], key) && !/^[A-Za-z]{2}$/.test(value)) errors[field] = '请填两位州省代码'
      else if (key === 'phone' && (value.length < 5 || value.length > 35)) errors[field] = '请填 5 至 35 位电话'
      else if (value.length > (key === 'postal_code' ? 15 : 100)) errors[field] = '请缩短' + label
      else if (value && !ascii(value)) errors[field] = '请用英文、数字或半角符号'
      else if (key === 'email' && !isEmail(value, { allowEmpty: true })) errors[field] = '请核对邮箱'
    }
  }
  for (const key of ['length_cm', 'width_cm', 'height_cm']) {
    if (!positiveInt(draft[key]) || Number(draft[key]) > 500) errors[key] = '请填 1 至 500 的整数'
    body[key] = Number(draft[key])
  }
  body.weight_kg = Number(draft.weight_kg)
  if (!isAmount(draft.weight_kg, { precision: 3 })) errors.weight_kg = '正数，最多三位小数'
  else if (body.weight_kg > 1000) errors.weight_kg = '不能超过 1000 kg'
  if (!draft.items.length || draft.items.length > 99) errors.items = '每票请填写 1 至 99 行商品'
  let grams = 0
  body.items = draft.items.map((item, index) => {
    const prefix = 'items.' + index + '.'
    const description = clean(item.description), origin = code(item.origin), hs_code = clean(item.hs_code)
    if (!ascii(description) || description.length > 100) errors[prefix + 'description'] = '请填英文品名，最多 100 字符'
    if (invalidCode(origin)) errors[prefix + 'origin'] = '请填两位国家代码'
    if (hs_code && !/^\d{6,12}$/.test(hs_code)) errors[prefix + 'hs_code'] = '请填 6 至 12 位数字'
    if (!positiveInt(item.quantity) || Number(item.quantity) > 999999) errors[prefix + 'quantity'] = '请填 1 至 999999 的整数'
    if (!isAmount(item.unit_price, { precision: 4 })) errors[prefix + 'unit_price'] = '正数，最多四位小数'
    if (!isAmount(item.weight_kg, { precision: 3 })) errors[prefix + 'weight_kg'] = '正数，最多三位小数'
    grams += Math.round(Number(item.weight_kg) * 1000)
    return { description, hs_code, origin, quantity: Number(item.quantity),
      unit_price: Number(item.unit_price), weight_kg: Number(item.weight_kg) }
  })
  if (!errors.weight_kg && grams > Math.round(body.weight_kg * 1000)) errors.weight_kg = '毛重不能小于商品总净重'
  return { body, errors }
}
