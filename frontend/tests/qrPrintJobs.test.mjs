import assert from 'node:assert/strict'
import test from 'node:test'
import {
  PROBLEM_STATUSES,
  TERMINAL_STATUSES,
  jobStatusText,
  printProblemCopy,
  printerCopy,
  queuedCopy,
} from '../src/views/qr_inventory/composables/printJobCopy.js'

test('print command feedback depends on whether a printer can take it now', () => {
  assert.deepEqual(queuedCopy('3 张标签', 'ready'), { type: 'ok', title: '正在打印 3 张标签' })
  const queued = queuedCopy('3 张标签', 'agent_offline')
  assert.equal(queued.type, 'warn')
  assert.equal(queued.title, '3 张标签已排队 · 打印电脑离线')
  assert.match(queued.hint, /30 分钟内会自动打出/)
  assert.equal(queuedCopy('新标签 U-7K3M9QX2-4', 'printer_offline').title, '新标签 U-7K3M9QX2-4 已排队 · 打印机离线')
})

test('every printer state tells the person what to do next', () => {
  for (const state of ['printer_offline', 'agent_offline', 'not_installed']) {
    const copy = printerCopy(state)
    assert.equal(copy.tone, 'warn')
    assert.ok(copy.detail.length > 10)
  }
  assert.equal(printerCopy('ready').tone, 'ok')
  assert.equal(printerCopy('something-new').short, '检查打印机…')
})

test('problem notice covers failed, uncertain and expired jobs', () => {
  assert.equal(printProblemCopy([]), null)
  assert.deepEqual(printProblemCopy([{ status: 'failed', label_count: 3, last_error: '打印机缺纸' }]), {
    text: '3 张标签没打出来', hint: '打印机缺纸', action: '重打',
  })
  assert.match(printProblemCopy([{ status: 'uncertain', label_count: 2 }]).hint, /没出纸再点重打/)
  assert.match(printProblemCopy([{ status: 'expired', label_count: 1 }]).text, /超过 30 分钟/)
  const many = printProblemCopy([{ status: 'failed', label_count: 2 }, { status: 'expired', label_count: 4 }])
  assert.equal(many.text, '2 批共 6 张标签没打出来')
  assert.equal(many.action, '全部重打')
})

test('status sets stay consistent with the backend display statuses', () => {
  for (const status of PROBLEM_STATUSES) assert.ok(TERMINAL_STATUSES.has(status))
  assert.ok(!TERMINAL_STATUSES.has('queued') && !TERMINAL_STATUSES.has('printing'))
  assert.equal(jobStatusText('printed'), '已出纸')
  assert.equal(jobStatusText('uncertain'), '结果未知')
})
