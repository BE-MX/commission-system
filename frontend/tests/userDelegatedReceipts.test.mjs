import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { computed, ref } from 'vue'

const page = readFileSync(new URL('../src/views/system/UserManagement.vue', import.meta.url), 'utf8')
const source = page.slice(page.indexOf('const dialogVisible = ref(false)'), page.indexOf('// ── 重置密码'))
const row = id => ({ id, username: `user${id}`, real_name: `用户${id}`, role_ids: [] })
const candidates = [10, 20, 30].map(id => ({ id, username: `sales${id}`, real_name: `业务员${id}` }))
const flush = async () => { await Promise.resolve(); await Promise.resolve() }
const deferred = () => {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

function harness(overrides = {}) {
  const writes = []
  const warnings = []
  const deps = {
    ref, computed, saving: ref(false), deptOptions: ref([]),
    fetchRoles() {}, fetchDeptOptions() {}, loadProcessBindings() {}, loadAllProcesses() {},
    getInvoiceDelegateGrants: async () => ({ sales_user_ids: [10, 20], receipt_sales_user_ids: [10], candidates }),
    updateUser: async (...args) => { writes.push(['user', ...args]) },
    updateInvoiceDelegateGrants: async (...args) => { writes.push(['grants', ...args]) },
    createUser: async (...args) => { writes.push(['create', ...args]) },
    msgWarning: text => warnings.push(text), msgSuccessText() {},
    refreshUpdate: async () => {}, refreshCreate: async () => {},
    ...overrides,
  }
  const state = new Function(...Object.keys(deps), `${source}\nreturn {
    form, dialogVisible, delegateCandidates, delegateGrantStatus, receiptDelegateCandidates,
    openCreateDialog, openEditDialog, loadInvoiceDelegateGrants, clearRemovedReceiptDelegations, submitForm,
  }`)(...Object.values(deps))
  return { ...state, writes, warnings }
}

test('receipt options stay within delegated salespeople and removing delegation revokes receipt selection', async () => {
  const state = harness()
  state.openEditDialog(row(1))
  await flush()
  assert.deepEqual(state.receiptDelegateCandidates.value.map(user => user.id), [10, 20])
  state.form.value.invoice_delegate_sales_user_ids = [20]
  state.clearRemovedReceiptDelegations()
  assert.deepEqual(state.form.value.invoice_delegate_receipt_sales_user_ids, [])
  state.form.value.invoice_delegate_sales_user_ids = [10, 20]
  assert.deepEqual(state.form.value.invoice_delegate_receipt_sales_user_ids, [])
  state.form.value.invoice_delegate_receipt_sales_user_ids = [20, 30]
  await state.submitForm()
  assert.deepEqual(state.writes[1], ['grants', 1, [10, 20], [20]])
})

test('existing order delegation does not grant receipt registration when receipt field is absent', async () => {
  const state = harness({ getInvoiceDelegateGrants: async () => ({ sales_user_ids: [10], candidates }) })
  state.openEditDialog(row(1))
  await flush()
  assert.deepEqual(state.form.value.invoice_delegate_receipt_sales_user_ids, [])
  await state.submitForm()
  assert.deepEqual(state.writes[1], ['grants', 1, [10], []])
})

test('pending and failed grant loads cannot save empty assignments and failure can be retried', async () => {
  const pending = deferred()
  let attempt = 0
  const state = harness({ getInvoiceDelegateGrants: () => ++attempt === 1 ? pending.promise : Promise.resolve({ sales_user_ids: [20], receipt_sales_user_ids: [20], candidates }) })
  state.openEditDialog(row(1))
  await state.submitForm()
  assert.equal(state.delegateGrantStatus.value, 'loading')
  assert.deepEqual(state.writes, [])
  pending.reject(new Error('unavailable'))
  await flush()
  await state.submitForm()
  assert.equal(state.delegateGrantStatus.value, 'error')
  assert.deepEqual(state.writes, [])
  await state.loadInvoiceDelegateGrants(1)
  await state.submitForm()
  assert.deepEqual(state.writes[1], ['grants', 1, [20], [20]])
})

test('switching dialogs clears previous data and ignores stale successful and failed loads', async () => {
  const loads = [deferred(), deferred(), deferred()]
  let index = 0
  const state = harness({ getInvoiceDelegateGrants: () => loads[index++].promise })
  state.openEditDialog(row(1))
  state.openEditDialog(row(2))
  loads[1].resolve({ sales_user_ids: [20], receipt_sales_user_ids: [20], candidates })
  await flush()
  loads[0].resolve({ sales_user_ids: [10], receipt_sales_user_ids: [10], candidates })
  await flush()
  assert.deepEqual(state.form.value.invoice_delegate_sales_user_ids, [20])
  state.openEditDialog(row(3))
  assert.deepEqual(state.delegateCandidates.value, [])
  assert.deepEqual(state.form.value.invoice_delegate_receipt_sales_user_ids, [])
  state.openCreateDialog()
  loads[2].reject(new Error('stale failure'))
  await flush()
  assert.equal(state.delegateGrantStatus.value, 'idle')
  assert.deepEqual(state.delegateCandidates.value, [])
})

test('saving captures original user and grants even if another dialog opens before the first write returns', async () => {
  const update = deferred()
  const grants = []
  const state = harness({
    updateUser: () => update.promise,
    updateInvoiceDelegateGrants: async (...args) => { grants.push(args) },
  })
  state.openEditDialog(row(1))
  await flush()
  const saving = state.submitForm()
  state.dialogVisible.value = false
  state.openEditDialog(row(2))
  await flush()
  state.form.value.invoice_delegate_receipt_sales_user_ids = [20]
  update.resolve()
  await saving
  assert.deepEqual(grants, [[1, [10, 20], [10]]])
  assert.equal(state.dialogVisible.value, true)
})

test('API sends explicit receipt revocation but preserves omitted field for existing callers', async () => {
  const api = readFileSync(new URL('../src/api/invoice.js', import.meta.url), 'utf8')
  const code = api.slice(api.indexOf('export function updateInvoiceDelegateGrants'), api.indexOf('export function searchInvoiceCustomers')).replace('export function', 'function')
  const writes = []
  const update = new Function('request', 'unwrap', `${code}; return updateInvoiceDelegateGrants`)(
    { put: async (...args) => { writes.push(args) } }, value => value,
  )
  await update(7, [10], [10])
  await update(7, [10], [])
  await update(7, [10])
  assert.deepEqual(writes.map(args => args[1]), [
    { sales_user_ids: [10], receipt_sales_user_ids: [10] },
    { sales_user_ids: [10], receipt_sales_user_ids: [] },
    { sales_user_ids: [10] },
  ])
  assert.equal(writes[0][0], '/delegations/users/7')
})
