import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

import {
  EXPRESS_CHANNEL_OPTIONS,
  PAYMENT_METHOD_OPTIONS,
  PAYMENT_METHOD_RATES,
  calculateBalance,
  calculateInvoiceTotal,
  calculateLineTotal,
  applyTotalDiscountToRows,
  computeHandlingFee,
  handlingFeeRate,
  paymentChannelError,
  PAYMENT_CHANNEL_GROUPS,
  channelsForPayment,
  paymentMethodGroupsFor,
  reconcileChannelForPayment,
  normalizeStoredExpressChannel,
  normalizeDiscount,
  settlementMatchesTotal,
  splitDiscountCents,
} from '../src/views/invoice/composables/invoiceSettlement.js'

const invoiceView = readFileSync(
  new URL('../src/views/invoice/InvoiceManage.vue', import.meta.url),
  'utf8',
)
const orderFields = readFileSync(
  new URL('../src/views/invoice/components/InvoiceOrderCustomerFields.vue', import.meta.url),
  'utf8',
)
const invoiceEditor = readFileSync(
  new URL('../src/views/invoice/composables/useInvoiceEditor.js', import.meta.url),
  'utf8',
)
const settlementFields = readFileSync(
  new URL('../src/views/invoice/components/InvoiceSettlementFields.vue', import.meta.url),
  'utf8',
)
const handlingFeeHint = readFileSync(
  new URL('../src/views/invoice/components/InvoiceHandlingFeeHint.vue', import.meta.url),
  'utf8',
)
const legacySettlementFields = readFileSync(
  new URL('../src/views/invoice/components/legacy/InvoiceLegacySettlementFields.vue', import.meta.url),
  'utf8',
)
const legacyDrawer = readFileSync(
  new URL('../src/views/invoice/components/legacy/InvoiceLegacyDrawer.vue', import.meta.url),
  'utf8',
)
const summaryCard = readFileSync(
  new URL('../src/views/invoice/components/InvoiceSummaryCard.vue', import.meta.url),
  'utf8',
)
const hairTable = readFileSync(
  new URL('../src/views/invoice/components/InvoiceHairTable.vue', import.meta.url),
  'utf8',
)
const totalsFooter = readFileSync(
  new URL('../src/views/invoice/components/InvoiceTotalsFooter.vue', import.meta.url),
  'utf8',
)

test('settlement and accessory numeric controls fill their bounded containers', () => {
  assert.match(settlementFields, /\.sgrid :deep\(\.el-input-number\)[^}]*width:\s*100%/s)
  // 预付款/手续费/折扣；运费与包装统一在左侧物流区录入。
  const numericControls = settlementFields.match(/<el-input-number\b/g) || []
  assert.equal(numericControls.length, 3)
})

test('freight is entered below the express channel and the settlement pane only reads it', () => {
  const logistics = invoiceView.slice(invoiceView.indexOf('物流与备注（'), invoiceView.indexOf('<aside class="pane pane-side">'))
  assert.match(logistics, /label="快递渠道"[\s\S]*label="运费"[\s\S]*v-model="form.shipping_fee"[\s\S]*label="指定跟单员"/)
  assert.match(logistics, /v-model="form.shipping_fee"\s+:disabled="form.order_type === 'presale'"[\s\S]*:min="0" :precision="2"/)
  assert.match(settlementFields, /readonly-label">运费<\/span>\s*<strong class="readonly-value">\{\{ money\(form.shipping_fee \|\| 0\) \}\}<\/strong>/)
  assert.doesNotMatch(settlementFields, /v-model="form.shipping_fee"/)
})

test('settlement options use the approved fixed values', () => {
  // 3 个店铺信保各拆便捷发货/报关（8 项）+ 现金/支付宝/微信/对公转账（莱莎/旭和）（2026-09-23 增补）
  assert.deepEqual(PAYMENT_METHOD_OPTIONS, [
    'PayPal',
    '大莱莎信保（便捷发货）', '大莱莎信保（报关）',
    '小莱莎信保（便捷发货）', '小莱莎信保（报关）',
    '新莱莎信保（便捷发货）', '新莱莎信保（报关）',
    'TT',
    '现金', '支付宝', '微信', '对公转账（莱莎）', '对公转账（旭和）',
  ])
  assert.deepEqual(EXPRESS_CHANNEL_OPTIONS, ['DHL普货', 'FEDEX普货', '顺丰', '自提', '货代/海运', 'DHL9610', 'FEDEX9610', 'DHL报关', 'FEDEX报关', '其他快递'])
  // 新增付款方式均无自动费率：手续费手填
  for (const method of ['现金', '支付宝', '微信', '对公转账（莱莎）', '对公转账（旭和）']) {
    assert.equal(handlingFeeRate(method), null)
  }
})

// 2026-11-24 规则表：付款方式分组 → 可选渠道，其他快递任何付款方式可选
const CHANNEL_RULES = {
  normal: { methods: ['PayPal', 'TT', '现金', '支付宝', '微信'], channels: ['DHL普货', 'FEDEX普货', '顺丰', '自提', '货代/海运'] },
  convenient: { methods: ['大莱莎信保（便捷发货）', '小莱莎信保（便捷发货）', '新莱莎信保（便捷发货）'], channels: ['DHL9610', 'FEDEX9610'] },
  customs: { methods: ['大莱莎信保（报关）', '小莱莎信保（报关）', '新莱莎信保（报关）', '对公转账（莱莎）', '对公转账（旭和）'], channels: ['DHL报关', 'FEDEX报关'] },
}

test('payment groups cover every payment option exactly once', () => {
  const methods = PAYMENT_CHANNEL_GROUPS.flatMap(group => group.methods)
  assert.deepEqual([...methods].sort(), [...PAYMENT_METHOD_OPTIONS].sort())
  assert.equal(new Set(methods).size, methods.length)
  for (const group of PAYMENT_CHANNEL_GROUPS) assert.deepEqual(
    { methods: group.methods, channels: group.channels }, CHANNEL_RULES[group.key])
})

test('frontend rule table matches the backend shipping policy', () => {
  const policy = readFileSync(new URL('../../backend/app/invoice/shipping_policy.py', import.meta.url), 'utf8')
  const tuples = [...policy.matchAll(/"(methods|channels)": \(([^)]*)\)/g)]
    .map(([, kind, body]) => [kind, [...body.matchAll(/"([^"]+)"/g)].map(match => match[1])])
  const expected = PAYMENT_CHANNEL_GROUPS.flatMap(group => [['methods', group.methods], ['channels', group.channels]])
  assert.deepEqual(tuples, expected)
  assert.match(policy, /ANY_CHANNEL = "其他快递"/)
})

test('payment and channel follow the group table; 其他快递 fits every payment', () => {
  for (const [key, rule] of Object.entries(CHANNEL_RULES)) {
    for (const method of rule.methods) {
      for (const channel of EXPRESS_CHANNEL_OPTIONS) {
        const expected = channel !== '其他快递' && !rule.channels.includes(channel)
          && !(method === 'PayPal' && channel === 'DHL9610')
        assert.equal(Boolean(paymentChannelError(method, channel)), expected, `${key}: ${method} / ${channel}`)
      }
      const extra = method === 'PayPal' ? ['DHL9610'] : []
      assert.deepEqual(channelsForPayment(method), [...rule.channels, ...extra, '其他快递'])
    }
  }
  // 存量 DHL/FEDEX 视同普货
  assert.equal(paymentChannelError('TT', 'DHL'), '')
  assert.match(paymentChannelError('大莱莎信保（报关）', 'FEDEX'), /只能选择快递渠道：DHL报关、FEDEX报关、其他快递/)
  assert.match(paymentChannelError('大莱莎信保（便捷发货）', ''), /须选择快递渠道/)
  assert.equal(paymentChannelError('PayPal', ''), '')
  // 未选/未登记付款方式：只限制 9610 与报关渠道
  assert.equal(paymentChannelError(null, null), '')
  assert.equal(paymentChannelError(null, 'DHL普货'), '')
  assert.equal(paymentChannelError(null, '顺丰'), '')
  assert.equal(paymentChannelError(null, 'DHL 报关'), '')
  assert.equal(paymentChannelError('大莱莎信保（报关）', 'DHL 报关'), '')
  assert.match(paymentChannelError(null, 'FEDEX9610'), /须配合付款方式「信保便捷发货」/)
  assert.match(paymentChannelError(null, 'DHL9610'), /须配合付款方式「信保便捷发货」或「PayPal」/)
  assert.match(paymentChannelError('', 'DHL报关'), /须配合付款方式「信保报关 \/ 对公转账」/)
  assert.equal(channelsForPayment(''), null)
  // 未登记但含「便捷发货」沿用 9610 口径
  assert.match(paymentChannelError('任意便捷发货方式', 'DHL普货'), /只能选择快递渠道/)
  assert.equal(paymentChannelError('任意便捷发货方式', '其他9610渠道'), '')
})

test('changing payment keeps the carrier when possible, otherwise clears with a notice', () => {
  assert.deepEqual(reconcileChannelForPayment('大莱莎信保（便捷发货）', 'DHL普货'),
    { channel: 'DHL9610', notice: '快递渠道已从「DHL普货」自动改为「DHL9610」' })
  assert.equal(reconcileChannelForPayment('对公转账（旭和）', 'FEDEX9610').channel, 'FEDEX报关')
  assert.equal(reconcileChannelForPayment('PayPal', 'DHL').channel, 'DHL')
  assert.deepEqual(reconcileChannelForPayment('PayPal', 'DHL9610'), { channel: 'DHL9610', notice: '' })
  assert.equal(reconcileChannelForPayment('TT', 'DHL9610').channel, 'DHL普货')
  assert.equal(reconcileChannelForPayment('TT', 'DHL报关').channel, 'DHL普货')
  const cleared = reconcileChannelForPayment('小莱莎信保（报关）', '顺丰')
  assert.equal(cleared.channel, '')
  assert.match(cleared.notice, /「顺丰」不适用于付款方式「小莱莎信保（报关）」/)
  for (const channel of ['其他快递', '', 'DHL9610']) {
    assert.deepEqual(reconcileChannelForPayment('新莱莎信保（便捷发货）', channel), { channel, notice: '' })
  }
  assert.deepEqual(reconcileChannelForPayment('', '顺丰'), { channel: '顺丰', notice: '' })
})

test('payment options put the group matching the chosen channel first', () => {
  assert.deepEqual(paymentMethodGroupsFor('').map(group => group.label), ['普通付款', '信保便捷发货', '信保报关 / 对公转账'])
  assert.deepEqual(paymentMethodGroupsFor('其他快递').map(group => group.label), ['普通付款', '信保便捷发货', '信保报关 / 对公转账'])
  const groups = paymentMethodGroupsFor('DHL报关')
  assert.deepEqual(groups.map(group => group.label),
    ['信保报关 / 对公转账（适用「DHL报关」）', '普通付款（选了会改渠道）', '信保便捷发货（选了会改渠道）'])
  assert.deepEqual(groups.flatMap(group => group.methods).sort(), [...PAYMENT_METHOD_OPTIONS].sort())
  const dhl9610Groups = paymentMethodGroupsFor('DHL9610')
  assert.deepEqual(dhl9610Groups[1], { label: '普通付款（适用「DHL9610」）', methods: ['PayPal'] })
  assert.deepEqual(dhl9610Groups[2], { label: '普通付款（选了会改渠道）', methods: ['TT', '现金', '支付宝', '微信'] })
})

test('stored legacy channels load as ordinary cargo without changing other channels', () => {
  assert.equal(normalizeStoredExpressChannel('DHL'), 'DHL普货')
  assert.equal(normalizeStoredExpressChannel('FEDEX'), 'FEDEX普货')
  assert.equal(normalizeStoredExpressChannel(null), '')
  for (const channel of [...EXPRESS_CHANNEL_OPTIONS, '历史自定义渠道']) {
    assert.equal(normalizeStoredExpressChannel(channel), channel)
  }
})

test('handling fee rate: paypal 5%, 便捷发货 3%, TT 0, 报关/未选 manual', () => {
  assert.equal(handlingFeeRate('PayPal'), 0.05)
  assert.equal(handlingFeeRate('大莱莎信保（便捷发货）'), 0.03)
  assert.equal(handlingFeeRate('小莱莎信保（便捷发货）'), 0.03)
  assert.equal(handlingFeeRate('新莱莎信保（便捷发货）'), 0.03)
  assert.equal(handlingFeeRate('TT'), 0)
  // 报关与未选：null = 不自动算、手填
  assert.equal(handlingFeeRate('大莱莎信保（报关）'), null)
  assert.equal(handlingFeeRate(''), null)
  assert.equal(handlingFeeRate(undefined), null)
  // 每个便捷发货项都有费率、每个报关项都手填
  for (const method of PAYMENT_METHOD_OPTIONS) {
    if (method.includes('便捷发货')) assert.equal(PAYMENT_METHOD_RATES[method], 0.03)
    if (method.includes('报关')) assert.equal(method in PAYMENT_METHOD_RATES, false)
  }
})

test('computeHandlingFee = rate x base with currency rounding', () => {
  assert.equal(computeHandlingFee(0.05, 1000), 50)
  assert.equal(computeHandlingFee(0.03, 980), 29.4)
  assert.equal(computeHandlingFee(0, 1000), 0)
  // 分位四舍五入：0.05 * 333.33 = 16.6665 → 16.67
  assert.equal(computeHandlingFee(0.05, 333.33), 16.67)
})

test('order total (base) excludes the handling fee for auto-calc', () => {
  // 基数 = 产品+包装+运费（handling=0），不含手续费 → 破循环依赖
  assert.equal(calculateInvoiceTotal(900, 20, 80, 0), 1000)
  // 应付合计（结算/导出口径）仍含手续费
  assert.equal(calculateInvoiceTotal(900, 20, 80, 50), 1050)
})

test('editor wires payment-method auto-calc and base amount', () => {
  assert.match(invoiceEditor, /formBaseAmount/)
  assert.match(invoiceEditor, /handlingFeeRate/)
  assert.match(invoiceEditor, /handlingFeeTouched/)
  assert.match(invoiceEditor, /onPaymentMethodChange/)
  assert.match(settlementFields, /@change="onPaymentMethodChange"/)
  assert.match(settlementFields, /@change="onHandlingFeeInput"/)
})

test('switching to a manual/no-rate method clears the stale auto handling fee', () => {
  // P1-A：切到报关/清空付款方式时清掉别的方法公式留下的自动残值
  assert.match(invoiceEditor, /if \(rate == null\) \{\s*\n\s*\/\/[^\n]*\n\s*form\.surcharge_amount = 0/)
})

test('both settlement layouts offer a dedicated handling fee recalculation button', () => {
  for (const fields of [settlementFields, legacySettlementFields]) {
    assert.match(fields, /<InvoiceHandlingFeeHint[^>]*:on-recalculate="onRecalculateHandlingFee"/)
    assert.doesNotMatch(fields, /重选付款方式可重算/)
  }
  for (const view of [invoiceView, legacyDrawer]) {
    assert.match(view, /:on-recalculate-handling-fee="editor\.recalculateHandlingFee"/)
  }
  assert.match(handlingFeeHint, /<el-button v-if="needsRecalculation"[^>]*native-type="button"[^>]*@click="onRecalculate">按费率重算/)
  assert.match(handlingFeeHint, /computeHandlingFee\(rate\.value, base\)/)
  assert.match(handlingFeeHint, /if \(rate\.value == null\) return null/)
  assert.match(handlingFeeHint, /expectedFee\.value != null[\s\S]*Math\.abs\(Number\(props\.form\.surcharge_amount \|\| 0\) - expectedFee\.value\) > 0\.005/)
  assert.match(handlingFeeHint, /if \(needsRecalculation\.value\)/)
  assert.doesNotMatch(handlingFeeHint, /重选付款方式可重算|onPaymentMethodChange|express_channel/)
})

test('footer marks the handling fee as Ark-only', () => {
  assert.match(totalsFooter, /订单金额（不含手续费）/)
  assert.match(totalsFooter, /应付合计/)
  assert.match(totalsFooter, /仅方舟记录/)
  assert.match(invoiceView, /:base-amount="formBaseAmount"/)
})

test('first-return shows the customer last order date reference', () => {
  assert.match(invoiceView, /:last-order-date="lastOrderDate"/)
  assert.match(orderFields, /上次订单成交日期/)
})

test('line discounts are negative and invoice totals do not subtract them twice', () => {
  assert.equal(normalizeDiscount(5), -5)
  assert.equal(normalizeDiscount(-5), -5)
  assert.equal(normalizeDiscount(0), 0)
  assert.equal(calculateLineTotal(2, 10, 5), 15)
  assert.equal(calculateInvoiceTotal(90, 3, 7, 2), 102)
})

test('balance is derived from the grand total with currency rounding', () => {
  assert.equal(calculateBalance(100, 30), 70)
  assert.equal(calculateBalance(100, 0), 100)
  assert.equal(calculateBalance(10.01, 0.02), 9.99)
  assert.equal(calculateBalance(100, null), null)
})

test('settlement validation rejects missing, excessive, and mismatched amounts', () => {
  assert.equal(settlementMatchesTotal(100, null, null), true)
  assert.equal(settlementMatchesTotal(100, 30, 70), true)
  assert.equal(settlementMatchesTotal(100, 30, 60), false)
  assert.equal(settlementMatchesTotal(100, 110, -10), false)
  assert.equal(settlementMatchesTotal(100, 30, null), false)
})

test('settlement inputs live in the side pane; derived amounts moved to the summary card', () => {
  const sideStart = invoiceView.indexOf('<aside class="pane pane-side">')
  assert.ok(sideStart >= 0)
  const sidePane = invoiceView.slice(sideStart)
  assert.ok(sidePane.includes('<InvoiceSummaryCard'), 'summary card should sit in the side pane')
  assert.ok(sidePane.includes('<InvoiceSettlementFields'), 'settlement inputs should sit in the side pane')
  assert.ok(sidePane.includes('<InvoiceReceiptFields'), 'receipt card should sit in the side pane')
  assert.doesNotMatch(invoiceView, /<el-collapse[^>]*class="internal-collapse"/)
  assert.match(settlementFields, /<el-select v-model="form\.internal_payment_method"/)
  assert.match(settlementFields, /label="预付款"/)
  assert.match(settlementFields, /label="尾款"/)
  assert.match(settlementFields, /根据订单总额与预付款自动计算/)
  assert.match(settlementFields, /readonly-label">包装费用<\/span>/)
  assert.match(settlementFields, /label="手续费"/)
  // 快递渠道移到底部「物流与备注」卡：必填横向单选，不再出现在结算卡
  assert.doesNotMatch(settlementFields, /v-model="form\.express_channel"/)
  assert.match(invoiceView, /<InvoiceExpressChannelPicker v-model="form\.express_channel" :payment-method="form\.internal_payment_method"/)
  // 总折扣录入框：默认=产品行折扣合计，手改后均分到产品行
  assert.match(settlementFields, /label="折扣"/)
  assert.match(settlementFields, /:model-value="totalDiscount"/)
  assert.match(settlementFields, /@change="onTotalDiscountChange"/)
  assert.match(invoiceView, /:total-discount="formHairDiscountAbs"/)
  assert.match(invoiceView, /:on-total-discount-change="applyTotalDiscount"/)
  // 只读推导金额不再伪装成输入框，集中展示在金额汇总卡
  assert.doesNotMatch(settlementFields, /label="头发金额"|label="头发折扣"|label="配件金额"|label="配件折扣"/)
  assert.match(summaryCard, /头发金额/)
  assert.match(summaryCard, /头发折扣/)
  assert.match(summaryCard, /配件金额/)
  assert.match(summaryCard, /配件折扣/)
  assert.match(invoiceView, /:hair-amount="formHairPrice"/)
  assert.doesNotMatch(invoiceView, /v-model="form\.internal_discount"/)
  assert.doesNotMatch(invoiceView, /label="[^"]+（(?:Hair Price|Discount|Packaging|Shipping Fee|Handling Fee)）"/)
})

test('order subsection only contains the approved fields', () => {
  const start = orderFields.indexOf('<div class="fgrid-c3 subdiv">订单信息</div>')
  const end = orderFields.indexOf('<div class="fgrid-c3 contact-details-heading">', start)
  const orderSection = orderFields.slice(start, end)
  assert.match(orderSection, /label="订单号\/发票号"/)
  assert.match(orderSection, /label="下单日期"/)
  assert.match(orderSection, /label="币种"/)
  assert.match(orderSection, /label="小满标记"[^>]*required/)
  // 备注移到底部「物流与备注」卡
  assert.doesNotMatch(orderSection, /label="快递渠道"|label="运费"|label="附加费"|label="付款条款"|label="备注"/)
})

test('total discount splits evenly across lines with the remainder on the last line', () => {
  assert.deepEqual(splitDiscountCents(1000, 3), [333, 333, 334])
  assert.deepEqual(splitDiscountCents(500, 2), [250, 250])
  assert.deepEqual(splitDiscountCents(0, 3), [0, 0, 0])
  assert.deepEqual(splitDiscountCents(100, 0), [])
  // 负数输入按绝对值处理（折扣内部存负值，录入框用正数）
  assert.deepEqual(splitDiscountCents(-999, 2), [499, 500])
  assert.match(invoiceEditor, /function applyTotalDiscount/)
  assert.match(invoiceEditor, /没有可分摊折扣的产品行/)
})

test('entered total discount updates eligible product rows and their totals', () => {
  const rows = [
    { quantity: 2, price_per_piece: 20, discount_amount: 0, total_price: 40 },
    { quantity: 1, price_per_piece: 30, discount_amount: 0, total_price: 30 },
    { quantity: null, price_per_piece: null, discount_amount: null, total_price: 0 },
  ]
  assert.equal(applyTotalDiscountToRows(rows, 10.01), 2)
  assert.deepEqual(rows.map(row => row.discount_amount), [-5, -5.01, null])
  assert.deepEqual(rows.map(row => row.total_price), [35, 24.99, 0])
  assert.equal(applyTotalDiscountToRows(rows, 0), 2)
  assert.deepEqual(rows.map(row => row.discount_amount), [0, 0, null])
  assert.equal(applyTotalDiscountToRows([rows[2]], 8), 0)
})

test('product discount precedes TotalPrice and packaging quantity precedes its fee', () => {
  // 折扣列按需显示（v-if 在 label 前），仍须排在 TotalPrice 之前
  const discountIndex = hairTable.indexOf('label="折扣"')
  const totalPriceIndex = hairTable.indexOf('<el-table-column label="小计"')
  assert.ok(discountIndex >= 0 && discountIndex < totalPriceIndex)
  assert.match(hairTable, /v-model="row\.discount_amount"/)
  const packagingQuantityIndex = settlementFields.indexOf('readonly-label">包装数量</span>')
  const packagingFeeIndex = settlementFields.indexOf('readonly-label">包装费用</span>')
  assert.ok(packagingQuantityIndex >= 0 && packagingQuantityIndex < packagingFeeIndex)

  for (const label of ['头发金额', '头发折扣', '配件金额', '配件折扣', '包装费用', '运费', '手续费']) {
    assert.ok(summaryCard.includes(label), `${label} should appear in the summary card`)
  }
  assert.doesNotMatch(summaryCard, /Hair Price|Line Discount|Packaging|Shipping Fee|Handling Fee/)
  // 页脚只留合计口径：订单金额（不含手续费） · 手续费 → 应付合计
  for (const label of ['订单金额（不含手续费）', '手续费', '应付合计']) {
    assert.ok(totalsFooter.includes(label), `${label} should stay in the footer`)
  }
})

test('new invoices take the salesperson snapshot from the selected assignee', () => {
  assert.match(invoiceEditor, /form\.sales_user_name = selected\.username \|\| ''/)
  assert.match(invoiceEditor, /form\.sales_user_id = me\?\.id \|\| salesUserOptions\.value\[0\]\?\.id/)
  assert.doesNotMatch(invoiceEditor, /form\.sales_user_name = me\.real_name/)
})


test('read-only logistics fees use plain values instead of imitating editable inputs', () => {
  const readout = settlementFields.match(/<div class="readonly-field">[\s\S]*?包装与运费请在物流与备注区修改/)?.[0] || ''
  assert.equal((readout.match(/class="readonly-field"/g) || []).length, 3)
  assert.ok(readout.includes('form.packaging_quantity'))
  assert.ok(readout.includes('money(form.internal_accessory || 0)'))
  assert.ok(readout.includes('money(form.shipping_fee || 0)'))
  assert.doesNotMatch(readout, /<el-input/)
})
