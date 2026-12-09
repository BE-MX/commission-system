import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parse } from '@vue/compiler-sfc'
import { computed, ref } from 'vue'
import { AxiosError } from 'axios'

const component = readFileSync(new URL('../src/views/invoice/components/InvoiceCustomerReconcileDialog.vue', import.meta.url), 'utf8')
const script = parse(component).descriptor.scriptSetup.content.replace(/^import .*$/gm, '')

function dialog(failure, phase) {
  const calls = [], emitted = [], success = []
  const proposal = { confirmation: 'synthetic-confirmation' }
  const load = async id => {
    calls.push(['preview', id])
    if (phase === 'preview') throw failure
    return proposal
  }
  const confirm = async (id, confirmation) => {
    calls.push(['confirm', id, confirmation])
    throw failure
  }
  const state = new Function('computed', 'ref', 'onMounted', 'defineProps', 'defineEmits',
    'previewInvoiceCustomerReconcile', 'confirmInvoiceCustomerReconcile', 'msgSuccessText',
    `${script}; return { load, confirm, preview, error, loading, saving, busy };`)(
    computed, ref, () => {}, () => ({ invoiceId: 9107 }), () => (...args) => emitted.push(args),
    load, confirm, value => success.push(value),
  )
  return { ...state, calls, emitted, success }
}

async function fail(failure, phase) {
  const state = dialog(failure, phase)
  await state.load()
  if (phase === 'confirm') await state.confirm()
  assert.equal(state.loading.value, false)
  assert.equal(state.saving.value, false)
  assert.equal(state.busy.value, false)
  assert.equal(state.preview.value, null)
  assert.deepEqual(state.emitted, [])
  assert.deepEqual(state.success, [])
  assert.deepEqual(state.calls, phase === 'confirm'
    ? [['preview', 9107], ['confirm', 9107, 'synthetic-confirmation']]
    : [['preview', 9107]])
  return state.error.value
}

for (const code of ['ECONNABORTED', 'ETIMEDOUT']) {
  test(`real preview catch translates Axios ${code} without retry`, async () => {
    const error = new AxiosError('timeout of 300000ms exceeded', code)
    assert.equal(await fail(error, 'preview'), '预览等待超时，请稍后重新预览。')
  })
  test(`real confirmation catch keeps result uncertain for Axios ${code}`, async () => {
    const error = new AxiosError('timeout of 300000ms exceeded', code)
    const message = await fail(error, 'confirm')
    assert.equal(message, '确认请求等待超时，结果暂不能确认。请先刷新订单核对，再决定是否重试。')
    assert.doesNotMatch(message, /未提交|未写入|没有提交|timeout of/)
  })
}

const business = {
  403: '原回款不在当前权限范围，请重新核对权限',
  409: '核对期间资料已变化，请重新预览',
  503: '小满资料暂不可用，请稍后重新预览',
  504: '校准暂未完成，请重新预览',
}
for (const phase of ['preview', 'confirm']) {
  for (const [status, detail] of Object.entries(business)) {
    test(`${phase} preserves HTTP ${status} business detail`, async () => {
      const error = new AxiosError(`Request failed with status code ${status}`, 'ERR_BAD_RESPONSE')
      error.response = { status: Number(status), data: { detail } }
      assert.equal(await fail(error, phase), detail)
    })
  }
}

test('business detail stays ahead of a transport timeout code', async () => {
  const error = new AxiosError('timeout of 300000ms exceeded', 'ETIMEDOUT')
  error.response = { status: 504, data: { detail: business[504] } }
  assert.equal(await fail(error, 'confirm'), business[504])
})

test('other errors keep the existing fallback and message policy', async () => {
  assert.equal(await fail(new AxiosError('Network Error', 'ERR_NETWORK'), 'confirm'), 'Network Error')
  assert.equal(await fail({}, 'preview'), '核对失败，请重新预览')
})

test('actual preview and confirm API still send once with the 300 second budget', async () => {
  const source = readFileSync(new URL('../src/api/invoice.js', import.meta.url), 'utf8')
    .replace(/^import .*$/gm, '').replaceAll('export ', '')
  const calls = []
  const request = { post: async (...args) => { calls.push(args); return { data: { code: 200, data: {} } } } }
  const api = new Function('request', `${source}; return { previewInvoiceCustomerReconcile, confirmInvoiceCustomerReconcile };`)(request)
  await api.previewInvoiceCustomerReconcile(9107)
  await api.confirmInvoiceCustomerReconcile(9107, 'synthetic-confirmation')
  assert.equal(calls.length, 2)
  assert.deepEqual(calls.map(row => row[2]), [
    { showLoading: false, suppressToast: true, timeout: 300000 },
    { showLoading: false, suppressToast: true, timeout: 300000 },
  ])
})
