import assert from 'node:assert/strict'
import test from 'node:test'
import {
  canShowWelcome, dismissWelcomeToday, markWelcomeShown, scheduleWelcome,
} from '../src/components/welcomeDisplay.js'
import { currentBeijingDate } from '../src/utils/datetime.js'

function storageFixture(t, name) {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, name)
  const store = new Map()
  Object.defineProperty(globalThis, name, {
    value: { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) },
    configurable: true,
  })
  t.after(() => {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor)
    else delete globalThis[name]
  })
  return store
}

test('welcome respects the session and real Beijing dismissal date', t => {
  const local = storageFixture(t, 'localStorage')
  const session = storageFixture(t, 'sessionStorage')
  assert.equal(canShowWelcome(), true)
  markWelcomeShown()
  assert.equal(canShowWelcome(), false)
  session.clear()
  dismissWelcomeToday()
  assert.equal(JSON.parse(local.get('leshine_welcome_dont_show')).date, currentBeijingDate())
  assert.equal(canShowWelcome(), false)
  local.set('leshine_welcome_dont_show', '{"date":"2026-01-01"}')
  assert.equal(canShowWelcome(), true)
  local.set('leshine_welcome_dont_show', 'invalid JSON')
  assert.equal(canShowWelcome(), true)
})

function pendingWelcome({ allowShow = true, allowPrepare = true } = {}) {
  const loads = []
  const shown = []
  let deadline
  const timers = {
    setTimeout(callback, delay) {
      assert.equal(delay, 600)
      deadline = callback
      return 1
    },
    clearTimeout() { deadline = undefined },
  }
  const opening = scheduleWelcome({
    canShow: () => allowShow, canPrepare: () => allowPrepare,
    load: () => new Promise((resolve, reject) => loads.push({ resolve, reject })),
    show: (intro, current) => shown.push({ intro, current }),
    timers,
  })
  return { opening, loads, shown, fire: () => deadline?.() }
}

test('ready artwork is available for the first render at the original deadline', async () => {
  const { opening, loads, shown, fire } = pendingWelcome()
  opening.schedule()
  assert.equal(loads.length, 1)
  assert.equal(shown.length, 0)
  loads[0].resolve('festive intro')
  await Promise.resolve()
  fire()
  assert.equal(shown[0].intro, 'festive intro')
  assert.equal(shown[0].current(), true)
  opening.cancel()
  assert.equal(shown[0].current(), false)
})

test('late arrival and failed loading show a plain dialog once at the deadline', async () => {
  const late = pendingWelcome()
  late.opening.schedule()
  late.fire()
  late.loads[0].resolve('festive intro')
  await Promise.resolve()
  assert.deepEqual(late.shown.map(({ intro }) => intro), [null])

  const failed = pendingWelcome()
  failed.opening.schedule()
  failed.loads[0].reject(new Error('network'))
  await Promise.resolve()
  failed.fire()
  assert.deepEqual(failed.shown.map(({ intro }) => intro), [null])
})

test('an ineligible animation does not load and cancelled dialogs stay closed', () => {
  const dismissed = pendingWelcome({ allowShow: false })
  dismissed.opening.schedule()
  dismissed.fire()
  assert.equal(dismissed.loads.length, 0)
  assert.equal(dismissed.shown.length, 0)

  const plain = pendingWelcome({ allowPrepare: false })
  plain.opening.schedule()
  plain.fire()
  assert.equal(plain.loads.length, 0)
  assert.deepEqual(plain.shown.map(({ intro }) => intro), [null])

  const cancelled = pendingWelcome()
  cancelled.opening.schedule()
  cancelled.opening.cancel()
  cancelled.fire()
  assert.equal(cancelled.shown.length, 0)
})
