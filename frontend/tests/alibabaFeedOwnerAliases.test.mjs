import test from 'node:test'
import assert from 'node:assert/strict'
import { aliasRows, validateAliases } from '../src/views/alibaba_feed/ownerAliases.js'
test('owner aliases preserve exact names and require explicit eligible assignment', () => {
  const pilot = { source: { owner_aliases: { ' Rina ': 1 } }, owner_alias: ' Rina ', user_id: 1, staff: [{ id: 1 }, { id: 2 }] }
  const rows = aliasRows(pilot.source.owner_aliases)
  assert.deepEqual(rows, [{ name: ' Rina ', userId: 1 }])
  assert.equal(validateAliases([...rows, { name: 'Rina', userId: 2 }], pilot), '')
  assert.match(validateAliases([...rows, { name: ' Rina ', userId: 2 }], pilot), /重复/)
  assert.match(validateAliases([...rows, { name: '  ', userId: 2 }], pilot), /完整/)
  assert.match(validateAliases([...rows, { name: 'Alice', userId: null }], pilot), /选择/)
  assert.match(validateAliases([...rows, { name: 'Alice', userId: 99 }], pilot), /在职/)
  assert.match(validateAliases([], pilot), /必须保留/)
  assert.match(validateAliases([{ name: ' Rina ', userId: 2 }], pilot), /必须保留/)
})
test('existing former staff mapping may be retained or removed', () => {
  const pilot = { source: { owner_aliases: { Alice: 99 } }, staff: [{ id: 2 }] }
  assert.equal(validateAliases(aliasRows(pilot.source.owner_aliases), pilot), '')
  assert.equal(validateAliases([], pilot), '')
})
