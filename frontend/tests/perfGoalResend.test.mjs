import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { deliverySummary, reportResendFeedback, resendReportWithFeedback } from '../src/views/perf-goal/reportDelivery.js'

test('successful work notices mean DingTalk acceptance, while webhook success means sent', () => {
  const result = reportResendFeedback({ deliveries: [{ channel: 'worknotice', status: 'sent' }] })
  assert.equal(result.type, 'success')
  assert.match(result.text, /钉钉已受理/)
  assert.doesNotMatch(result.text, /已送达|已收到/)
  assert.equal(deliverySummary({ channel: 'webhook', status: 'sent' }), '群机器人 · 已发送')
})

test('delivery failure includes the actual channel and reason, even alongside success', () => {
  const result = reportResendFeedback({ deliveries: [
    { channel: 'worknotice', status: 'sent' },
    { channel: 'webhook', status: 'failed', last_error: '机器人未配置' },
  ] })
  assert.equal(result.type, 'error')
  assert.match(result.text, /群机器人 · 发送失败：机器人未配置/)
})

test('uncertain, sending, pending, missing records and unknown states never imply success', () => {
  for (const status of ['uncertain', 'sending', 'pending', 'unknown', undefined]) {
    const result = reportResendFeedback({ deliveries: [{ channel: 'worknotice', status }] })
    assert.equal(result.type, 'warning', String(status))
  }
  for (const report of [null, {}, { deliveries: [] }]) {
    assert.match(reportResendFeedback(report).text, /暂无投递记录.*待核对/)
    assert.equal(reportResendFeedback(report).type, 'warning')
  }
})

test('409 history refusal and network ambiguity show exactly one warning and no success', async () => {
  for (const error of [
    { response: { status: 409, data: { detail: '该报告已发送，本次未重复发送' } } },
    new Error('Network Error'),
  ]) {
    const notices = []
    const api = { resendReport: async (id, config) => {
      assert.equal(id, 12)
      assert.equal(config.suppressToast, true)
      throw error
    } }
    assert.equal(await resendReportWithFeedback(12, api, (...notice) => notices.push(notice)), null)
    assert.equal(notices.length, 1)
    assert.equal(notices[0][0], 'warning')
    assert.doesNotMatch(notices[0][1], /已重新推送/)
  }
})

function componentHarness(file, api, notices) {
  const source = fs.readFileSync(new URL(`../src/views/perf-goal/${file}`, import.meta.url), 'utf8')
  const script = source.match(/<script setup>([\s\S]*?)<\/script>/)[1].replace(/^import .*$/gm, '')
  const deps = {
    ref: value => ({ value }), computed: fn => ({ get value() { return fn() } }), onMounted: () => {},
    defineExpose: () => {}, defineEmits: () => () => {}, perfGoalApi: api,
    notifyFeedback: (...notice) => notices.push(notice), resendReportWithFeedback,
  }
  const expose = file === 'ReportCenter.vue' ? '{ resend, preview, previewVisible, ledger, resending }' : '{ resend, resending }'
  return Function(...Object.keys(deps), `${script}\nreturn ${expose}`)(...Object.values(deps))
}

for (const file of ['ReportCenter.vue', 'components/DeliveryLedger.vue']) {
  test(`${file}: real handler reports returned failure and refreshes instead of showing false success`, async () => {
    const notices = [], calls = []
    const report = { id: 12, deliveries: [{ channel: 'worknotice', status: 'failed', last_error: '接收人未绑定' }] }
    const api = {
      resendReport: async (id, config) => { calls.push('send'); assert.equal(config.suppressToast, true); return report },
      report: async () => { calls.push('preview'); return report },
      reports: async () => { calls.push('list'); return { rows: [report], total: 1 } },
    }
    const component = componentHarness(file, api, notices)
    if (component.preview) {
      component.preview.value = { id: 12 }; component.previewVisible.value = true
      component.ledger.value = { reload: async () => calls.push('list') }
    }
    await component.resend({ id: 12 })
    assert.deepEqual(notices, [['error', '补发结果：钉钉工作通知 · 发送失败：接收人未绑定']])
    assert.ok(calls.includes('list'))
    if (component.preview) {
      assert.ok(calls.includes('preview'))
      assert.equal(component.preview.value, report)
    }
  })

  test(`${file}: rejected resend refreshes the list and never leaves loading stuck`, async () => {
    const notices = [], calls = []
    const api = {
      resendReport: async () => { throw { response: { status: 409, data: { detail: '该报告已发送，本次未发送' } } } },
      report: async () => ({ id: 12, deliveries: [{ channel: 'worknotice', status: 'sent' }] }),
      reports: async () => { calls.push('list'); return { rows: [], total: 0 } },
    }
    const component = componentHarness(file, api, notices)
    if (component.preview) {
      component.preview.value = { id: 12 }; component.previewVisible.value = true
      component.ledger.value = { reload: async () => calls.push('list') }
    }
    await component.resend({ id: 12 })
    assert.deepEqual(notices, [['warning', '该报告已发送，本次未发送']])
    assert.ok(calls.includes('list'))
    assert.ok(!component.resending.value)
  })
}

test('resend API forwards silent feedback config to the shared HTTP client', async () => {
  let source = fs.readFileSync(new URL('../src/api/perfGoal.js', import.meta.url), 'utf8')
  source = source.replace("import { perfGoalClient as client } from './clients'", 'const client = { post: async (url, data, config) => ({ code: 200, data: { url, config } }) }')
  source = source.replace("from './perfGoalPayload.js'", `from '${new URL('../src/api/perfGoalPayload.js', import.meta.url).href}'`)
  const { perfGoalApi } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`)
  assert.deepEqual(await perfGoalApi.resendReport(12, { suppressToast: true }), {
    url: '/reports/12/resend', config: { suppressToast: true },
  })
})
