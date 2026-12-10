import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ACTION_LABELS,
  CODE_ACTION_LABELS,
  PAGE_PARENTS,
  PERMISSION_GROUPS,
  PREFIX_LABELS,
  formatPermissionSummary,
  isDataScopePerm,
  specialChipLabel,
} from '../src/views/system/composables/permissionCatalog.js'

const authServicePy = readFileSync(
  new URL('../../backend/app/auth/service.py', import.meta.url),
  'utf8',
).replace(/\r\n/g, '\n')

function extractActiveBackendSeeds() {
  const start = authServicePy.indexOf('seeds = [')
  const end = authServicePy.indexOf('    ]\n    # upsert', start)
  assert.ok(start >= 0 && end > start, 'seeds list should exist in backend/app/auth/service.py')
  const block = authServicePy.slice(start, end)
  return [...block.matchAll(/\(\s*"([\w]+:[\w]+)"\s*,\s*"([\w]+)"\s*,\s*"([\w]+)"\s*,\s*"([^"]+)"\s*,?\s*\)/g)]
    .map(([, code, module, action, label]) => ({ code, module, action, label }))
}

test('every active backend permission prefix has a Chinese label and explicit business domain group', () => {
  const seeds = extractActiveBackendSeeds()
  assert.ok(seeds.length >= 290, `expected >= 290 active seeds, got ${seeds.length}`)

  const prefixes = [...new Set(seeds.map(s => s.code.split(':')[0]))]
  const missingLabels = prefixes.filter(pf => !PREFIX_LABELS[pf])
  assert.deepEqual(missingLabels, [], 'all active prefixes must have Chinese labels')

  const seen = new Set()
  const duplicates = []
  for (const group of PERMISSION_GROUPS) {
    for (const pf of group.prefixes) {
      if (seen.has(pf)) duplicates.push(pf)
      seen.add(pf)
    }
  }
  assert.deepEqual(duplicates, [], 'no prefix should appear in multiple groups')

  const missingGroups = prefixes.filter(pf => !seen.has(pf))
  assert.deepEqual(missingGroups, [], 'no active prefix should fall into an uncategorized bucket')
})

test('every non-standard permission action has a short Chinese chip label', () => {
  const seeds = extractActiveBackendSeeds()
  const std = new Set(['read', 'write', 'delete', 'admin', 'manage'])
  const unmapped = seeds
    .filter(s => !std.has(s.code.split(':')[1]))
    .filter(s => !CODE_ACTION_LABELS[s.code] && !ACTION_LABELS[s.code.split(':')[1]])
    .map(s => s.code)
  assert.deepEqual(unmapped, [], 'every special permission action should have a concise Chinese chip label')
})

test('key business domains stay in intuitive navigation-aligned groups', () => {
  const groupOf = prefix => PERMISSION_GROUPS.find(g => g.prefixes.includes(prefix))?.key
  assert.equal(PREFIX_LABELS.festival, '采购节看板')
  assert.equal(groupOf('festival'), 'trade_orders')
  assert.equal(PREFIX_LABELS.receipt, '订单回款单')
  assert.equal(groupOf('receipt'), 'trade_orders')
  assert.equal(PREFIX_LABELS.expo_store, '试戴门店管理')
  assert.equal(groupOf('expo_store'), 'expo_marketing')
  assert.equal(PREFIX_LABELS.card, '名片管家')
  assert.equal(PREFIX_LABELS.design_image, 'AI 生图工作台')
  assert.equal(PREFIX_LABELS.customer_image, '客户产品效果图')
  assert.equal(groupOf('customer_image'), 'design_creative')
  assert.equal(PREFIX_LABELS.domestic, '内贸订单')
  assert.equal(groupOf('domestic'), 'domestic_business')
  assert.equal(PREFIX_LABELS.portal_order, '客户下单请求')
  assert.equal(groupOf('portal_order'), 'customer_portal')
})

test('special action chip labels and data scope detection behave accurately', () => {
  assert.equal(specialChipLabel({ code: 'ai:invoke', action: 'invoke' }), 'AI 调用')
  assert.equal(specialChipLabel({ code: 'agent_runtime:invoke', action: 'invoke' }), 'Agent 调用')
  assert.equal(specialChipLabel({ code: 'shipping_inspection:inspection_read_all', action: 'inspection_read_all' }), '全部验货单')
  assert.equal(specialChipLabel({ code: 'customer:manage_dnc', action: 'manage_dnc' }), '禁联设置')
  assert.equal(isDataScopePerm({ code: 'invoice:read_all', action: 'read_all', kind: 'data' }), true)
  assert.equal(isDataScopePerm({ code: 'aftersales:read_all', action: 'read_all', kind: 'action' }), true)
  assert.equal(isDataScopePerm({ code: 'invoice:write', action: 'write', kind: 'action' }), false)
  assert.equal(
    formatPermissionSummary({ code: 'invoice:read', label: '查看订单发票（本人/代办）' }),
    '查看订单发票（本人/代办）',
  )
  assert.equal(
    formatPermissionSummary({ code: 'domestic:read_all', label: '查看全部内贸订单' }),
    '查看全部内贸订单',
  )
  assert.equal(
    formatPermissionSummary({ code: 'invoice_price:read', label: '查看价格配置' }),
    '价格与产品配置 · 查看价格配置',
  )
})

test('child prefixes reference parent prefixes in the same group (except virtual colorwork)', () => {
  const groupOf = prefix => PERMISSION_GROUPS.find(g => g.prefixes.includes(prefix))?.key
  for (const [child, parent] of Object.entries(PAGE_PARENTS)) {
    if (parent === 'colorwork') continue
    assert.equal(
      groupOf(child),
      groupOf(parent),
      `child ${child} and parent ${parent} should belong to the same group`,
    )
  }
})
