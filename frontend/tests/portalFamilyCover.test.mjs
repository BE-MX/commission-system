import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { computed, ref, watch } from 'vue'
import { createAccessMutation } from '../src/views/portal/customerAccess.mjs'
const source = await readFile(new URL('../src/views/portal/ImageBindingDialog.vue', import.meta.url), 'utf8')
const setup = source.split('<script setup>')[1].split('</script>')[0].replace(/^import .*$/gm, '')
function dialog(props, api) {
  const events = []
  const run = new Function('computed', 'ref', 'watch', 'defineProps', 'defineEmits', 'useAuthStore', 'useListPage', 'portalAdminApi', 'createAccessMutation', 'onBeforeRouteLeave', 'onBeforeUnmount', 'onMounted', 'window', setup + '; return { load, save, state, current, selection, reference, reason, confirmed, locked }')
  const form = run(computed, ref, watch, () => props, () => (...args) => events.push(args), () => ({}), () => ({ list: ref([]), total: ref(0), loading: ref(false) }), api, createAccessMutation, () => {}, () => {}, () => {}, { addEventListener() {} })
  return { ...form, events }
}
test('family cover reads exact family and validates the family receipt without touching SKU binding', async () => {
  const calls = []
  const form = dialog({ familyCode: 'k_tip' }, {
    catalogFamily: async code => { calls.push(['read', code]); return { code, row_version: 7, cover_image_asset_id: 'old' } },
    bindFamilyImage: async (code, body, version) => { calls.push(['bind', code, body, version]); return { code, row_version: 8 } },
  })
  await form.load()
  form.selection.value = 'asset'; form.reference.value = 'asset:version'; form.reason.value = 'Approved cover'; form.confirmed.value = true
  await form.save()
  assert.equal(form.state.value, 'success')
  assert.deepEqual(calls[1], ['bind', 'k_tip', { asset_id: 'asset', asset_reference: 'asset:version', reason: 'Approved cover' }, 7])
  assert.equal(form.events.at(-1)[0], 'close')
})
test('unknown family cover save cannot repeat and requires successful read before another draft', async () => {
  let calls = 0, readFails = false
  const form = dialog({ familyCode: 'k_tip' }, {
    catalogFamily: async () => { if (readFails) throw new Error('offline'); return { code: 'k_tip', row_version: 7 } },
    bindFamilyImage: async () => { calls++; throw new Error('lost receipt') },
  })
  await form.load()
  form.selection.value = null; form.reason.value = 'Remove cover'; form.confirmed.value = true
  await form.save(); await form.save()
  assert.equal(calls, 1); assert.equal(form.locked.value, true)
  readFails = true; await form.load(); assert.equal(form.state.value, 'uncertain')
  readFails = false; await form.load(); assert.equal(form.state.value, 'idle'); assert.equal(form.selection.value, undefined)
})
test('existing item binding still uses its original read and write routes', async () => {
  const calls = []
  const form = dialog({ itemId: 'item' }, {
    catalogItem: async id => ({ id, row_version: 2 }),
    bindImage: async (...args) => { calls.push(args); return { id: 'item', row_version: 3 } },
  })
  await form.load(); form.selection.value = null; form.reason.value = 'Remove item image'; form.confirmed.value = true
  await form.save(); assert.equal(calls[0][0], 'item'); assert.equal(form.state.value, 'success')
})
