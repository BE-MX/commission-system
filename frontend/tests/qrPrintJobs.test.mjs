import assert from 'node:assert/strict'
import test from 'node:test'
import {
  FINAL_STATUSES,
  PROBLEM_STATUSES,
  jobStatusText,
  printProblemCopy,
  printerCopy,
  queuedCopy,
  retryConfirmCopy,
  retryRequestBody,
  uncertainCopy,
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
  for (const state of ['printer_offline', 'agent_offline', 'not_installed', 'paused']) {
    const copy = printerCopy(state)
    assert.equal(copy.tone, 'warn')
    assert.ok(copy.detail.length > 10)
  }
  assert.equal(printerCopy('ready').tone, 'ok')
  assert.equal(printerCopy('something-new').short, '检查打印机…')
})

test('one-tap reprint only covers batches that never reached paper', () => {
  assert.equal(printProblemCopy([]), null)
  assert.deepEqual(printProblemCopy([{ status: 'failed', label_count: 3, last_error: '发送到打印机失败' }]), {
    text: '3 张标签没打出来', hint: '发送到打印机失败，处理好后点重打', action: '重打',
  })
  assert.match(printProblemCopy([{ status: 'expired', label_count: 1 }]).text, /超过 30 分钟/)
  const many = printProblemCopy([{ status: 'failed', label_count: 2 }, { status: 'expired', label_count: 4, last_error: null }])
  assert.equal(many.text, '2 批共 6 张标签没打出来')
  assert.equal(many.action, '全部重打')
  // Uncertain batches never join the one-tap reprint.
  assert.equal(printProblemCopy([{ status: 'uncertain', label_count: 2 }]), null)
  assert.equal(printProblemCopy([{ status: 'uncertain', label_count: 1 }, { status: 'failed', label_count: 2 }]).text, '2 张标签没打出来')
  // A batch holding a replaced code can never be re-queued, so it is not offered.
  assert.equal(printProblemCopy([{ status: 'failed', label_count: 2, retryable: false }]), null)
})

test('each uncertain batch explains what to check and both answers', () => {
  const copy = uncertainCopy({ id: 41, reason: 'lot_label', status: 'uncertain', label_count: 2, last_error: '打印机缺纸；已停止这批打印，请看一眼打印机有没有出纸' }, '14:05')
  assert.equal(copy.text, '#41 · 14:05 · 生产批次标签：2 张标签不确定打出了没有')
  assert.match(copy.hint, /^打印机缺纸/)
  assert.match(copy.hint, /没出纸，重打/)
  assert.match(copy.hint, /按实际张数补打/)
  assert.match(uncertainCopy({ label_count: 1 }).hint, /没有回报结果/)
})

test('uncertain stays watched while failed and expired are final', () => {
  assert.ok(PROBLEM_STATUSES.has('uncertain') && !FINAL_STATUSES.has('uncertain'))
  assert.ok(FINAL_STATUSES.has('failed') && FINAL_STATUSES.has('expired') && FINAL_STATUSES.has('printed'))
  assert.ok(!FINAL_STATUSES.has('queued') && !FINAL_STATUSES.has('printing'))
  assert.equal(jobStatusText('printed'), '已交给打印机')
  assert.equal(jobStatusText('uncertain'), '结果未知')
})

test('admin reprint sends the duplicate confirmation whenever it asked for one', () => {
  for (const status of ['printed', 'uncertain']) {
    const row = { id: 7, status, label_count: 3, attempt_count: 2 }
    assert.ok(retryConfirmCopy(row))
    assert.deepEqual(retryRequestBody(row), { expected_status: status, expected_attempt: 2, confirm_duplicate: true })
  }
  for (const status of ['failed', 'expired']) {
    const row = { id: 8, status, label_count: 1 }
    assert.equal(retryConfirmCopy(row), null)
    assert.deepEqual(retryRequestBody(row), { expected_status: status, expected_attempt: 0, confirm_duplicate: false })
  }
})


test('confirmed LOT copies are reusable but missing receipts require checking paper', () => {
  const row = { reason: 'lot_label', label_count: 15, delivered_count: 12, status: 'uncertain', attempt_count: 2 }
  assert.match(retryConfirmCopy(row).message, /3 张未确认/)
  assert.equal(retryRequestBody(row).confirm_duplicate, true)
  const small = { ...row, status: 'printed', label_count: 12 }
  assert.equal(retryConfirmCopy(small), null)
  assert.equal(retryRequestBody(small).confirm_duplicate, false)
  assert.match(retryConfirmCopy({ ...row, status: 'printed' }).message, /全部 15 张/)
  assert.equal(retryRequestBody({ ...row, status: 'printed' }).confirm_duplicate, true)
  assert.match(retryConfirmCopy({ ...row, label_count: 500, delivered_count: 0 }).message, /12 张未确认，另有 488 张尚未发送/)
})

test('retired goods are not presented as queued for a physical printer', () => {
  assert.equal(jobStatusText('retired'), '旧标签已停用')
})
