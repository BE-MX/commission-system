import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

import {
  hasImportedBatch,
  isBlankInvoiceLine,
  mapPreviewRowToInvoiceLine,
  parseInvoiceClipboard,
} from '../src/views/invoice/composables/useInvoicePasteImport.js'
import { normalizeHairRow } from '../src/views/invoice/composables/invoiceEditorState.js'


test('parses the standard six-column clipboard format', () => {
  const result = parseInvoiceClipboard([
    'Product\tLength\tColor\tWeight\tQuantity\tUnit Price',
    'Standard Double Drawn Genius Weft\t18\t#1B\t100g\t2\t36.00',
  ].join('\n'))

  assert.deepEqual(result.rows, [{
    source_row: 2,
    product: 'Standard Double Drawn Genius Weft',
    length: '18',
    color: '#1B',
    weight: '100g',
    quantity: '2',
    unit_price: '36.00',
  }])
  assert.deepEqual(result.ignoredHeaders, [])
})


test('prefers Product over the composed Product_name column in historical templates', () => {
  const result = parseInvoiceClipboard([
    'Product_name\tProduct\tNet Weight Grams\tLength\tColor\tQuantity\tPrice/Piece\tTotal',
    '组合产品名称\tStandard Double Drawn Genius Weft\t100g\t18\t#1B\t2\t36.00\t72.00',
  ].join('\n'))

  assert.equal(result.rows[0].product, 'Standard Double Drawn Genius Weft')
  assert.equal(result.rows[0].weight, '100g')
  assert.equal(result.rows[0].unit_price, '36.00')
  assert.deepEqual(result.ignoredHeaders, ['Product_name', 'Total'])
})


test('keeps quoted multiline Excel product names in their original rows and columns', () => {
  const result = parseInvoiceClipboard([
    'Product\tWeight\tCurl\tColor\tLength\tQuantity\tUnit Price\tTotal Price (USD)',
    '"Genius Weft\nDouble Drawn"\t100g\t"Body\tWave"\t#1B\t18"\t2\t36.00\t72.00',
    '\t\t\t\t\t\t\t',
    '"Genius Weft\r\nExtra ""Fine"""\t50g\tStraight\t#2\t20\t3\t25.00\t75.00',
  ].join('\r\n'))

  assert.deepEqual(result.rows, [
    { source_row: 2, product: 'Genius Weft\nDouble Drawn', length: '18"', color: '#1B', weight: '100g', quantity: '2', unit_price: '36.00' },
    { source_row: 4, product: 'Genius Weft\r\nExtra "Fine"', length: '20', color: '#2', weight: '50g', quantity: '3', unit_price: '25.00' },
  ])
  assert.deepEqual(result.ignoredHeaders, ['Curl', 'Total Price (USD)'])
})


test('accepts six columns without a header and reports positional recognition', () => {
  const result = parseInvoiceClipboard(
    'Standard Double Drawn Genius Weft\t18\t#1B\t100g\t2\t36.00',
  )

  assert.equal(result.rows[0].source_row, 1)
  assert.match(result.warnings[0], /标准列顺序/)
})


test('ignores blank rows but rejects missing required headers and short rows', () => {
  const withBlanks = parseInvoiceClipboard([
    '',
    'Product\tLength\tColor\tWeight\tQuantity\tUnit Price',
    '',
    'Genius Weft\t18\t#1B\t100g\t1\t20',
    '',
  ].join('\n'))
  assert.equal(withBlanks.rows.length, 1)

  assert.throws(
    () => parseInvoiceClipboard('Product\tLength\tColor\nGenius Weft\t18\t#1B'),
    /缺少必填列/,
  )
  assert.throws(
    () => parseInvoiceClipboard('Product\tLength\tColor\tWeight\tQuantity\tUnit Price\nGenius Weft\t18'),
    /列数不足/,
  )
})


test('rejects batches over 200 rows', () => {
  const header = 'Product\tLength\tColor\tWeight\tQuantity\tUnit Price'
  const row = 'Genius Weft\t18\t#1B\t100g\t1\t20'
  assert.throws(() => parseInvoiceClipboard([header, ...Array(201).fill(row)].join('\n')), /最多导入 200 行/)
})


test('openCreate seeded blank line is recognized so import can replace it', () => {
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ quantity: 1, item_type: 'stock' })), true)
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ quantity: 1, item_type: 'custom' })), true)
})


test('touched or accessory lines are never treated as blank', () => {
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ quantity: 3 })), false)
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ model: 'M1' })), false)
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ color: '#1B' })), false)
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ price_per_piece: 12.5 })), false)
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ discount_amount: -1 })), false)
  assert.equal(isBlankInvoiceLine(normalizeHairRow({ product_id: 7, sku_id: 9 })), false)
  assert.equal(isBlankInvoiceLine({ product_kind: 'accessory' }), false)
})


test('maps preview rows without losing the pasted transaction price', () => {
  const line = mapPreviewRowToInvoiceLine({
    normalized: {
      product: 'Genius Weft', length: '18', color: '#1B', weight: '100g',
      quantity: 2, unit_price: '34.00',
    },
    matched_product: {
      product_id: 11, sku_id: 9011, product_name: 'Genius Weft/18/#1B/100g', model: 'GW-MODEL',
    },
    price_source: 'manual',
    standard_price: '36.00',
    customer_price: '36.00',
  }, 'batch-1', 'stock')

  assert.equal(line.product_id, 11)
  assert.equal(normalizeHairRow(line).model, 'GW-MODEL')
  assert.equal(line.price_per_piece, 34)
  assert.equal(line.price_source, 'manual')
  assert.equal(line._importBatchFingerprint, 'batch-1')
})


test('batch duplicate protection lasts only while a batch line remains', () => {
  const items = [{ _importBatchFingerprint: 'batch-1' }, { product_display: 'manual row' }]
  assert.equal(hasImportedBatch(items, 'batch-1'), true)
  assert.equal(hasImportedBatch(items.slice(1), 'batch-1'), false)
})


test('invoice editor exposes a contextual Excel paste entry and append-only integration', () => {
  const view = readFileSync(new URL('../src/views/invoice/InvoiceManage.vue', import.meta.url), 'utf8')
  const hairTable = readFileSync(new URL('../src/views/invoice/components/InvoiceHairTable.vue', import.meta.url), 'utf8')
  const hairEditor = readFileSync(new URL('../src/views/invoice/composables/useInvoiceHairItems.js', import.meta.url), 'utf8')

  assert.match(view, /InvoicePasteImport/)
  assert.match(view, /@append="appendPastedLines"/)
  // 新旧抽屉都允许在明细表直接粘贴，整单粘贴入口仍独立保留。
  assert.match(hairTable, /@click="\$emit\('paste'\)"[\s\S]*?从 Excel 粘贴/)
  assert.match(view, /@paste="pasteImportVisible = true"/)
  assert.match(view, /InvoiceWholeOrderPaste/)
  assert.match(hairEditor, /function appendImportedLines/)
  assert.match(hairEditor, /_importBatchFingerprint/)
  assert.match(hairEditor, /if \(!row\._importBatchFingerprint\)/)
})


test('paste import dialog keeps preview validation ahead of append', () => {
  const component = readFileSync(
    new URL('../src/views/invoice/components/InvoicePasteImport.vue', import.meta.url),
    'utf8',
  )
  const api = readFileSync(new URL('../src/api/invoice.js', import.meta.url), 'utf8')

  assert.match(api, /export function previewInvoiceImport/)
  assert.match(component, /粘贴数据/)
  assert.match(component, /校验与修正/)
  assert.match(component, /完成/)
  assert.match(component, /hasBlockedRows/)
  assert.match(component, /locateStatus/)
  assert.match(component, /加入当前分组/)
  assert.match(component, /visible\.value = false/)
})


test('stock warning survives Excel append without dropping SKU or quantity', () => {
  const warning = '暂无实际库存记录，可继续下单，请确认交期'
  const row = {
    normalized: { product: 'Genius Weft', length: '18', color: 'Cookies Cream', weight: '20g', quantity: 2, unit_price: 10 },
    matched_product: { product_id: 105767890099971, sku_id: 105767890100162, stock_warning: warning },
    status: 'warning', errors: [], warnings: [warning],
  }
  const line = normalizeHairRow(mapPreviewRowToInvoiceLine(row, 'stock-warning-batch', 'stock'))
  assert.equal(line.stock_warning, warning)
  assert.equal(line.sku_id, 105767890100162)
  assert.equal(line.quantity, 2)
  assert.equal(line.price_per_piece, 10)
})
