import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const root = path.resolve(import.meta.dirname, '..')
const sessionModule = await import(pathToFileURL(path.join(root, 'src/views/expo/retailTryOnSession.js')))
const legacyReturnUrl = 'https://leshine-wig-platform.pages.dev/retail'

function memoryStorage() {
  const data = new Map()
  return {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, String(value)),
  }
}

test('retail grant is captured from the fragment and never remains in the visible URL', () => {
  const storage = memoryStorage()
  let replaced = ''
  const grant = '0e68f8e0-c464-4c10-8b4f-e4e45200f90c'
  const accepted = sessionModule.captureRetailTryOnSession({
    location: {
      pathname: '/expo/retail',
      hash: `#grant=${grant}&return=${encodeURIComponent(legacyReturnUrl)}`,
    },
    history: { state: null, replaceState: (_state, _unused, url) => { replaced = url } },
    storage,
  })
  assert.equal(accepted, true)
  assert.equal(sessionModule.getRetailTryOnAuthorization(storage), `Retail ${grant}`)
  assert.equal(replaced, '/expo/retail')
})

function returnUrlFromFragment(target) {
  const storage = memoryStorage()
  sessionModule.captureRetailTryOnSession({
    location: {
      pathname: '/expo/retail',
      hash: `#${new URLSearchParams({ return: target })}`,
    },
    history: { state: null, replaceState() {} },
    storage,
  })
  return sessionModule.getRetailTryOnReturnUrl(storage)
}

for (const target of [
  'https://mall.leshine.cloud/retail',
  'https://mall.leshine.cloud/retail/orders?view=recent#current',
  `${legacyReturnUrl}/`,
  'http://localhost:5173/retail',
  'http://127.0.0.1:3000/retail/orders',
]) {
  test(`return keeps the permitted destination ${target}`, () => {
    assert.equal(returnUrlFromFragment(target), target)
  })
}

for (const target of [
  'https://other.example/retail',
  'https://mall.leshine.cloud.example/retail',
  'http://mall.leshine.cloud/retail',
  'https://mall.leshine.cloud:8443/retail',
  'https://guest@mall.leshine.cloud/retail',
  'https://mall.leshine.cloud/orders',
  `${legacyReturnUrl}-admin`,
  'http://localhost:5173/retailer',
  'ftp://localhost/retail',
  'https://mall.leshine.cloud/retail/../orders',
  `${legacyReturnUrl}/offers%2Ftoday`,
  `${legacyReturnUrl}/offers%255Ctoday`,
]) {
  test(`return falls back for the disallowed destination ${target}`, () => {
    assert.equal(returnUrlFromFragment(target), legacyReturnUrl)
  })
}

test('a direct visit without a return target keeps the legacy mall fallback', () => {
  assert.equal(sessionModule.getRetailTryOnReturnUrl(memoryStorage()), legacyReturnUrl)
})

test('retail route is public while the original kiosk route still requires expo write', () => {
  const source = fs.readFileSync(path.join(root, 'src/router/index.js'), 'utf8')
  assert.match(source, /path: '\/expo\/retail'[\s\S]*?public: true/)
  assert.match(source, /path: '\/expo\/kiosk'[\s\S]*?permission: 'expo:write'/)
})

test('retail API uses an isolated prefix and the kiosk keeps the original prefix', () => {
  const source = fs.readFileSync(path.join(root, 'src/api/clients.js'), 'utf8')
  assert.match(source, /isRetailTryOnPage\(\) \? '\/api\/expo\/retail' : '\/api\/expo'/)
  assert.match(source, /isRetailTryOnPage\(\) \? getRetailTryOnAuthorization\(\) : undefined/)
})

test('retail flow restores the claimed session and hides second-generation controls', () => {
  const flow = fs.readFileSync(path.join(root, 'src/views/expo/composables/useTryOnFlow.js'), 'utf8')
  const result = fs.readFileSync(path.join(root, 'src/views/expo/kiosk/ResultScreen.vue'), 'utf8')
  const retail = fs.readFileSync(path.join(root, 'src/views/expo/RetailTryOn.vue'), 'utf8')
  assert.match(flow, /async function resumeRetailSession\(\)/)
  assert.match(flow, /restored\.session_id/)
  assert.match(result, /v-if="!flow\.retailMode" class="actions"/)
  assert.match(retail, /useTryOnFlow\(\{ retail: true \}\)/)
  assert.match(retail, /await flow\.resumeRetailSession\(\)/)
})
