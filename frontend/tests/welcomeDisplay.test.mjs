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

function pendingWelcome({ allowShow = true, allowPrepare = true, festival = false, hidden = false, onShow } = {}) {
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
    waitForVisible: () => festival && hidden,
    load: () => new Promise((resolve, reject) => loads.push({ resolve, reject })),
    show(intro, current) {
      shown.push({ intro, current })
      return onShow?.(intro, current)
    },
    timers,
  })
  return {
    opening, loads, shown, fire: () => deadline?.(),
    hasDeadline: () => !!deadline,
    changeVisibility(value) {
      hidden = value
      opening.syncVisibility()
    },
  }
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

test('a background festival tab starts the normal preparation and 600 ms countdown when first visible', async () => {
  const welcome = pendingWelcome({ festival: true, hidden: true })
  welcome.opening.schedule()
  assert.equal(welcome.loads.length, 0)
  assert.equal(welcome.hasDeadline(), false)
  welcome.fire()
  assert.equal(welcome.shown.length, 0)

  welcome.changeVisibility(false)
  await Promise.resolve()
  assert.equal(welcome.loads.length, 1)
  assert.equal(welcome.hasDeadline(), true)
  assert.equal(welcome.shown.length, 0)
  welcome.loads[0].resolve('festive intro')
  await Promise.resolve()
  welcome.fire()
  assert.deepEqual(welcome.shown.map(({ intro }) => intro), ['festive intro'])
})

test('hiding during festival preparation cancels the countdown and leaving cancels the wait', async () => {
  const welcome = pendingWelcome({ festival: true })
  welcome.opening.schedule()
  assert.equal(welcome.loads.length, 1)
  welcome.changeVisibility(true)
  assert.equal(welcome.hasDeadline(), false)
  welcome.fire()
  assert.equal(welcome.shown.length, 0)
  welcome.changeVisibility(false)
  await Promise.resolve()
  assert.equal(welcome.loads.length, 2)
  assert.equal(welcome.hasDeadline(), true)
  welcome.changeVisibility(true)
  welcome.opening.cancel()
  welcome.changeVisibility(false)
  await Promise.resolve()
  assert.equal(welcome.hasDeadline(), false)
  assert.equal(welcome.loads.length, 2)
})

test('an ordinary day still opens after the normal delay in a background tab', () => {
  const welcome = pendingWelcome({ allowPrepare: false, hidden: true })
  welcome.opening.schedule()
  assert.equal(welcome.hasDeadline(), true)
  welcome.fire()
  assert.deepEqual(welcome.shown.map(({ intro }) => intro), [null])
})

test('switching away while opening is awaiting the daily claim invalidates that attempt', async () => {
  let finishClaim
  const welcome = pendingWelcome({
    festival: true,
    onShow: () => new Promise(resolve => { finishClaim = resolve }),
  })
  welcome.opening.schedule()
  welcome.loads[0].resolve('festive intro')
  await Promise.resolve()
  welcome.fire()
  assert.equal(welcome.shown[0].current(), true)
  welcome.changeVisibility(true)
  assert.equal(welcome.shown[0].current(), false)
  finishClaim()
  await Promise.resolve()
  welcome.changeVisibility(false)
  assert.equal(welcome.hasDeadline(), true)
  assert.equal(welcome.loads.length, 2)
})
