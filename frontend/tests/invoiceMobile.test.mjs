import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { baseParse } from '@vue/compiler-dom'
import { parse, compileTemplate, compileScript } from '@vue/compiler-sfc'
import { parseExpression } from '@babel/parser'
import * as Vue from 'vue'
import { viewController } from './helpers/viewController.mjs'

const read = path => readFileSync(new URL(`../src/views/${path}`, import.meta.url), 'utf8')
const manage = read('invoice/InvoiceManage.vue')
const mobile = name => read(`invoice/mobile/${name}`)
const directive = (node, name) => node.props?.find(prop => prop.type === 7 && prop.name === name)
function walk(node, fn, ancestors = []) { fn(node, ancestors); for (const child of node.children || []) walk(child, fn, [...ancestors, node]) }
function policies(source) {
  const ast = baseParse(source), result = []
  walk(ast, (node, ancestors) => {
    if (node.type !== 1) return
    const event = node.props.find(prop => prop.type === 7 && prop.name === 'on' && ['click', 'command'].includes(prop.arg?.content))
    if (!event?.exp) return
    let handler = event.exp.content.replace("$emit('shipment', row)", 'shipmentInvoice = row').replace("$emit('reconcile', row.id)", 'customerReconcileId = row.id')
    const context = [...ancestors, node].flatMap(parent => (parent.props || []).filter(prop => prop.type === 7 && ['if', 'else-if', 'permission', 'any-permission'].includes(prop.name)).map(prop => `${prop.name}:${prop.exp.content}`)).sort()
    result.push({ handler, context, disabled: directive(node, 'bind') && node.props.find(prop => prop.type === 7 && prop.arg?.content === 'disabled')?.exp?.content || '' })
  })
  const clean = value => Array.isArray(value) ? value.map(clean) : value && typeof value === 'object'
    ? Object.fromEntries(Object.entries(value).filter(([key]) => !['start', 'end', 'loc', 'extra', 'comments'].includes(key)).map(([key, entry]) => [key, clean(entry)])) : value
  const canonical = value => value ? JSON.stringify(clean(parseExpression(value))) : ''
  for (const item of result) {
    item.handler = canonical(item.handler)
    item.context = item.context.map(value => { const i = value.indexOf(':'); return value.slice(0, i + 1) + canonical(value.slice(i + 1)) }).sort()
    item.disabled = canonical(item.disabled)
  }
  return result.sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)))
}

test('the same media query as MainLayout switches only the presentation and unregisters its listener', t => {
  const source = read('invoice/composables/useInvoiceMobile.js').replace(/import[^\n]+\n/, '').replace('export ', '')
  let listener, removed
  const media = { matches: true, addEventListener(name, fn) { assert.equal(name, 'change'); listener = fn }, removeEventListener(name, fn) { removed = fn } }
  const scope = Vue.effectScope()
  const isMobile = scope.run(() => new Function('window', 'ref', 'onScopeDispose', `${source}; return useInvoiceMobile()`)(
    { matchMedia(query) { assert.equal(query, '(max-width: 640px)'); return media } }, Vue.ref, Vue.onScopeDispose,
  ))
  assert.equal(isMobile.value, true)
  listener({ matches: false }); assert.equal(isMobile.value, false)
  listener({ matches: true }); assert.equal(isMobile.value, true)
  scope.stop(); assert.equal(removed, listener)
  const ast = baseParse(parse(manage).descriptor.template.content)
  let mobileNode, desktopNode
  walk(ast, node => { if (node.tag === 'InvoiceMobilePage') mobileNode = node; if (!desktopNode && node.tag === 'template' && directive(node, 'else')) desktopNode = node })
  assert.equal(directive(mobileNode, 'if').exp.content, 'isMobile')
  assert.ok(desktopNode.children.some(node => node.tag === 'el-drawer'))
  assert.equal((manage.match(/= useInvoiceEditor\(/g) || []).length, 1)
  assert.equal((manage.match(/= useInvoiceManagePage\(/g) || []).length, 1)
})

test('every mobile row command retains all desktop visibility, permission and disabled predicates', () => {
  const start = manage.indexOf('<div class="table-actions">')
  const end = manage.indexOf('\n            </div>', start) + '\n            </div>'.length
  const desktop = policies(manage.slice(start, end))
  const phone = policies(parse(mobile('InvoiceMobileOrderActions.vue')).descriptor.template.content)
  assert.ok(desktop.length === 14, 'exercise every command including exceptional and destructive actions')
  assert.deepEqual(phone, desktop)
  for (const item of phone.filter(item => /openEdit|validateAndSync|removeInvoice/.test(item.handler))) assert.ok(item.context.some(value => value.startsWith('permission:')))
})

test('mobile components use the passed editor instance and existing field/settlement callbacks', () => {
  for (const name of readdirSync(new URL('../src/views/invoice/mobile/', import.meta.url)).filter(name => name.endsWith('.vue'))) {
    assert.doesNotMatch(mobile(name), /\buseInvoice(?:Editor|ManagePage)\s*\(/, name)
    assert.doesNotMatch(mobile(name), /axios|JSON\.parse\(JSON\.stringify\(.*form|structuredClone\(.*form/, name)
  }
  assert.doesNotMatch(mobile('InvoiceMobileOrderActions.vue'), /shipmentInvoice =|customerReconcileId =/)
  const fields = mobile('InvoiceMobileEditorFields.vue')
  assert.match(fields, /const e = reactive\(props.editor\)/)
  assert.match(fields, /<InvoiceOrderCustomerFields/)
  assert.match(fields, /v-model:selected-customer="e.selectedCustomer"/)
  assert.doesNotMatch(fields, /disabled=.*form.id/)
  assert.match(mobile('InvoiceMobileHairLines.vue'), /e.onPriceInput\(row\)/)
  assert.match(mobile('InvoiceMobileEditor.vue'), /<InvoiceSettlementFields/)
  assert.match(mobile('InvoiceMobileList.vue'), /column.key === 'created_by' \? 'created_by_name' : column.key/)
})

test('Excel paste is inside both more menus, with customer and group prerequisites', () => {
  for (const name of ['InvoiceMobileEditor.vue', 'InvoiceMobileHairLines.vue']) {
    const ast = baseParse(parse(mobile(name)).descriptor.template.content)
    let count = 0
    walk(ast, (node, ancestors) => {
      if (node.type === 2 && node.content.includes('从 Excel 粘贴')) { count++; assert.ok(ancestors.some(parent => parent.tag === 'el-dropdown-item')); assert.ok(ancestors.some(parent => parent.tag === 'el-dropdown')) }
    })
    assert.equal(count, 1)
    assert.match(mobile(name), /props.canPasteImport &&/)
  }
  assert.doesNotMatch(mobile('InvoiceMobileEditor.vue'), /InvoiceScreenshotImport|旧版入口/)
})

test('route row is hidden on mobile unless capability is explicitly true or invoice is local', () => {
  const source = read('commerce-transition/InvoiceRouteField.vue')
  const expr = source.match(/<section v-show="([^"]+)"/)[1]
  const visible = new Function('mobile', 'resource', 'invoiceIsLocal', 'form', `return ${expr}`)
  for (const permission of [undefined, false, true]) for (const local of [false, true]) {
    assert.equal(visible(true, { data: { value: { capabilities: { local_new_orders: permission } } } }, () => local, {}), permission === true || local)
    assert.equal(visible(false, { data: { value: {} } }, () => local, {}), true)
  }
})

function listHarness(t) {
  const page = { invoices: Vue.ref([{ id: 1 }]), dataPage: Vue.ref(1), page: Vue.ref(1), loading: Vue.ref(false), appliedSort: Vue.ref({}), appliedSearchForm: Vue.ref({ keyword: 'saved' }), filters: Vue.reactive({ keyword: 'unsubmitted' }) }
  page.handlePageChange = async value => { page.page.value = value; page.dataPage.value = value; page.invoices.value = [{ id: value }] }
  return { page, ...viewController(t, '../../src/views/invoice/mobile/InvoiceMobileList.vue', 'rows, loadMore, tags', { '@props': { page, editor: {}, shipmentCapabilities: {} } }).vm }
}
test('load more appends successful pages, deduplicates rows and refresh restarts from page one', async t => {
  const h = listHarness(t)
  await Vue.nextTick(); assert.deepEqual(h.rows.value.map(row => row.id), [1])
  await h.loadMore(); assert.deepEqual(h.rows.value.map(row => row.id), [1, 2])
  h.page.invoices.value = [{ id: 2, refreshed: true }]
  await Vue.nextTick(); await Vue.nextTick()
  assert.deepEqual(h.rows.value.map(row => row.id), [1])
  assert.equal(h.page.page.value, 1)
})
test('scope invalidation clears all cached mobile pages and tags use applied filters', async t => {
  const h = listHarness(t)
  await Vue.nextTick(); await h.loadMore()
  assert.equal(h.tags.value[0].label, 'saved')
  h.page.invoices.value = []
  await Vue.nextTick(); assert.equal(h.rows.value.length, 0)
})

test('all mobile templates compile, including multiline event expressions', () => {
  for (const name of readdirSync(new URL('../src/views/invoice/mobile/', import.meta.url)).filter(name => name.endsWith('.vue'))) {
    const { descriptor, errors } = parse(mobile(name))
    assert.deepEqual(errors, [], name)
    assert.deepEqual(compileTemplate({ source: descriptor.template.content, filename: name, id: name }).errors, [], name)
  }
})

test('native buttons cannot submit an enclosing invoice form', () => {
  for (const name of readdirSync(new URL('../src/views/invoice/mobile/', import.meta.url)).filter(name => name.endsWith('.vue'))) {
    walk(baseParse(parse(mobile(name)).descriptor.template.content), node => {
      if (node.tag === 'button') assert.equal(node.props.find(prop => prop.type === 6 && prop.name === 'type')?.value.content, 'button', name)
    })
  }
})

// 审查回归：共享组件模板里引用的函数必须都在脚本绑定中（曾漏掉 loadSemifinished，桌面「重新计算」点击报错）
test('shared desktop components bind every function their templates call', () => {
  for (const path of ['invoice/components/InvoiceHairTable.vue', 'invoice/components/InvoiceDetailDialog.vue', 'commerce-transition/LocalInvoiceLines.vue', 'invoice/mobile/InvoiceMobileLineSheet.vue']) {
    const { descriptor } = parse(read(path))
    const bindings = compileScript(descriptor, { id: 'x' }).bindings
    const ast = baseParse(descriptor.template.content)
    walk(ast, node => {
      for (const prop of node.props || []) {
        if (prop.type !== 7 || prop.name !== 'on' || !prop.exp) continue
        const call = prop.exp.content.match(/^\s*(?:\([^)]*\)\s*=>\s*|\w+\s*=>\s*)?([A-Za-z_$][\w$]*)\s*\(/)
        if (call && !['$emit', 'emit'].includes(call[1])) assert.ok(call[1] in bindings, `${path}: ${call[1]} is not bound`)
      }
    })
  }
  assert.match(read('invoice/components/InvoiceHairTable.vue'), /@click="loadSemifinished\(row\)"/)
})

// 审查回归：手机样式全局注入，必须挂在手机根类下，不能污染其他页面同名类（如外汇结算页的 .mobile-section）
test('mobile stylesheets only target invoice mobile surfaces', () => {
  for (const name of ['invoice-mobile.css', 'invoice-mobile-list.css']) {
    const css = mobile(name).replace(/\/\*[\s\S]*?\*\//g, '')
    for (const match of css.matchAll(/(?:^|[{};])\s*([^{};@][^{};]*)\{/g)) {
      const selectors = match[1].trim()
      if (selectors.startsWith('@') || /^(from|to|\d+%)$/.test(selectors)) continue
      let depth = 0, current = ''
      for (const ch of `${selectors},`) {
        if (ch === '(') depth++
        if (ch === ')') depth--
        if (ch === ',' && depth === 0) { assert.match(current, /invoice-mobile/, `${name}: ${current.trim()}`); current = '' } else current += ch
      }
    }
  }
})

// 审查回归：保存或同步任务进行中时，顶栏粘贴入口与表单一起禁用；Curl 只选不重新匹配
test('header paste entries follow the form lock and Curl does not rematch products', () => {
  const editor = mobile('InvoiceMobileEditor.vue')
  assert.match(editor, /const formLocked = computed\(\(\) => Boolean\(e\.editorBusy \|\| invoiceSyncTaskBlocked\(e\.form\.sync_task\)\)\)/)
  assert.match(editor, /:disabled="formLocked"\s+@click="\$emit\('whole-paste'\)"/)
  assert.match(editor, /:disabled="formLocked \|\| !pasteEnabled"/)
  const sheet = mobile('InvoiceMobileLineSheet.vue')
  const curl = sheet.slice(sheet.indexOf('v-model="row.curl"'), sheet.indexOf('</el-select', sheet.indexOf('v-model="row.curl"')))
  assert.doesNotMatch(curl, /allow-create|@change/)
})
