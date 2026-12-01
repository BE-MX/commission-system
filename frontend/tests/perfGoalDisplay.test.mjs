import test from 'node:test'
import assert from 'node:assert/strict'
import { paceDescription, rateChangeDescription, sprintEmptyDescription, warningDescription, findTargetGroups } from '../src/views/perf-goal/displayText.js'

test('percentage-point wording distinguishes direction, near-zero and unknown without a double minus sign', () => {
  assert.equal(paceDescription(-19), '较时间进度落后 19.0 个百分点')
  assert.equal(paceDescription(12.94), '较时间进度领先 12.9 个百分点')
  assert.equal(paceDescription(-0.01), '与时间进度持平')
  assert.equal(paceDescription(null), '时间进度对比待确认')
  assert.equal(rateChangeDescription(-13), '较上期降低 13.0 个百分点')
  assert.equal(rateChangeDescription(0), '较上期持平')
  assert.equal(rateChangeDescription(undefined), '')
})
test('warning description uses plain Chinese without repeating salesperson name or raw metric keys', () => {
  assert.equal(
    warningDescription({ name: '毕晓珍', summary: '新签客户已完成 1 个（目标 10 个），还差 9 个，按目前进度年底预计约完成 20%' }),
    '新签客户已完成 1 个（目标 10 个），还差 9 个，按目前进度年底预计约完成 20%',
  )
  assert.equal(
    warningDescription({ name: '毕晓珍', text: '毕晓珍：GMV已完成 1,000 美元（目标 3,000 美元）' }),
    'GMV已完成 1,000 美元（目标 3,000 美元）',
  )
  assert.match(
    warningDescription({ metric: 'gmv', achieved: 1000, target: 3000, gap: 2000, projected_rate: 50, remaining_workdays: 10 }),
    /^GMV已完成 1,000 美元（目标 3,000 美元），还差 2,000 美元，按目前进度预计约完成 50%$/,
  )
  assert.match(
    warningDescription({ metric: 'new_sign', achieved: 0, target: 5, gap: 5, projected_rate: 0, remaining_workdays: 10 }),
    /目前还未完成（目标 5 个），还差 5 个/,
  )
  assert.match(
    warningDescription({ metric: 'new_sign', achieved: 2, target: 5, gap: 3, projected_rate: 40, remaining_workdays: 0 }),
    /最终完成 40%（未达标）/,
  )
})
test('empty warnings do not promise completion when targets or timing are missing', () => {
  assert.match(sprintEmptyDescription({}, 80), /数据尚不完整/)
  assert.match(sprintEmptyDescription({ gmv: {} }, 80), /数据尚不完整/)
  assert.match(sprintEmptyDescription({ gmv: { target: 0, rate: null } }, 80), /还没设置目标/)
  assert.match(sprintEmptyDescription({ gmv: { target: 100, rate: 50 } }, null), /时间进度待确认/)
  assert.match(sprintEmptyDescription({ gmv: { target: 100, rate: 0 } }, 0), /还没开始/)
  assert.match(sprintEmptyDescription({ gmv: { target: 100, rate: null } }, 50), /数据尚不完整/)
  assert.equal(sprintEmptyDescription({ gmv: { target: 100, rate: 130 } }, 80), '当前范围各项进度正常，暂无需要特别提醒的项目。')
})
test('local person search narrows visible members while retaining all members for subtotals and validation', () => {
  const groups = [{ name: 'Alpha', members: [{ user_id: 1, name: 'Ann' }, { user_id: 2, name: 'Ben' }] }, { name: '未分组', members: [{ user_id: 3, name: '陈一' }] }]
  const before = JSON.stringify(groups)
  const result = findTargetGroups(groups, ' ann ')
  assert.deepEqual(result[0].members.map(person => person.user_id), [1])
  assert.equal(result[0].allMembers, groups[0].members)
  assert.deepEqual(findTargetGroups(groups, 'ALPHA')[0].members, groups[0].members)
  assert.equal(findTargetGroups(groups, '陈')[0].name, '未分组')
  assert.deepEqual(findTargetGroups(groups, 'missing'), [])
  assert.equal(findTargetGroups(groups, ''), groups)
  assert.equal(JSON.stringify(groups), before)
})
