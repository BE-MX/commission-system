import assert from 'node:assert/strict'
import test from 'node:test'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { loadComponent, slotShell } from './helpers/mountComponent.mjs'
import * as money from '../src/utils/money.js'
import * as polling from '../src/views/invoice/composables/linkedSyncPolling.js'
import * as syncTaskState from '../src/views/invoice/composables/invoiceSyncTaskState.js'

const LinkedSyncResult = loadComponent('../../src/views/invoice/components/LinkedSyncResult.vue', {
  '../../../utils/money.js': money,
  '../composables/linkedSyncPolling.js': polling,
  '../composables/invoiceSyncTaskState.js': syncTaskState,
})

function renderResult(status, steps) {
  const before = { total_amount: 1116.25, surcharge_amount: 0, currency: 'USD' }
  const after = { ...before, total_amount: 1102.50 }
  const app = createSSRApp(LinkedSyncResult, { operation: { status, before, after, steps } })
  app.component('StatusBadge', slotShell)
  app.component('el-button', slotShell)
  app.directive('permission', {})
  return renderToString(app)
}

const reasons = {
  amount_mismatch: '小满订单金额 1,116.25 与方舟 1,102.50 不一致',
  readback_unavailable: '暂时无法读取小满订单或回款资料，请稍后重新核对关联单据',
  readback_needs_review: '小满订单币种与方舟不一致，请人工核对小满原单',
}

for (const [category, message] of Object.entries(reasons)) {
  test(`linked receipt shows the ${category} reason and allows read-only reconciliation`, async () => {
    const html = await renderResult('manual', {
      order: { status: 'done' },
      receipt: { status: 'manual', category, message },
    })
    assert.ok(html.includes(message))
    assert.ok(html.includes('重新核对关联单据'))
  })
}

test('accepted update with failed verification shows the difference without offering another send', async () => {
  const html = await renderResult('uncertain', {
    order: { status: 'failed', category: 'amount_mismatch', message: reasons.amount_mismatch },
  })
  assert.ok(html.includes(reasons.amount_mismatch))
  assert.ok(html.includes('小满已受理本次更新'))
  assert.ok(!html.includes('继续未完成的同步'))
})

test('accepted update shows both amount and exchange rate differences with the recovery instruction', async () => {
  const rateDifference = '小满原单兑人民币汇率已变为 7.113，方舟推送的是 7.103'
  const instruction = '请在小满将兑人民币汇率改回 7.103 后，再回方舟确认（核实原订单更新结果）'
  const html = await renderResult('uncertain', {
    order: { status: 'failed', category: 'amount_mismatch', message: [reasons.amount_mismatch, rateDifference, instruction].join('。') },
  })
  assert.ok(html.includes(reasons.amount_mismatch))
  assert.ok(html.includes(rateDifference))
  assert.ok(html.includes(instruction))
})

for (const [category, message] of [
  ['negative_original_addition', '小满原单附加费为 -2.25（低于 0），方舟不会自动覆盖，请人工核对后处理'],
  ['invalid_original_addition', '小满附加费金额格式异常，请人工核对原单'],
  ['invalid_original_exchange_rate', '小满原单缺少兑人民币汇率，请人工核对原单'],
]) test(`${category} shows the reason and offers only manual completion`, async () => {
  const html = await renderResult('uncertain', {
    order: { status: 'manual', category, message },
  })
  assert.ok(html.includes(message))
  assert.ok(html.includes('人工核对后结束'))
  assert.ok(!html.includes('继续未完成的同步'))
  assert.ok(!html.includes('小满已受理本次更新'))
  assert.ok(!html.includes('同步结果不确定'))
})
