import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive, watch } from 'vue'
import { mountComponent } from './helpers/mountComponent.mjs'
import { createFestivalState } from '../src/components/festival/festivalState.js'
import { FESTIVAL_DISABLED_KEY } from '../src/components/festival/festivalCalendar.js'

function eventSource() {
  const events = new Map()
  return {
    addEventListener(type, callback) {
      if (!events.has(type)) events.set(type, new Set())
      events.get(type).add(callback)
    },
    removeEventListener(type, callback) { events.get(type)?.delete(callback) },
    count(type) { return events.get(type)?.size ?? 0 },
    dispatch(type, event = {}) { events.get(type)?.forEach(callback => callback(event)) },
  }
}

function storage() {
  const values = new Map()
  return {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    keys: () => [...values.keys()],
  }
}

function browserFixture({ now = '2026-12-25T04:00:00Z', localStorage = storage(), locks } = {}) {
  let time = Date.parse(now)
  let timerId = 0
  const timers = new Map()
  const motion = { ...eventSource(), matches: false }
  return {
    ...eventSource(),
    document: { ...eventSource(), hidden: false },
    localStorage, sessionStorage: storage(), motion,
    navigator: { locks }, innerWidth: 1440,
    Date: class extends Date { constructor() { super(time) } },
    matchMedia: () => motion,
    setTimeout(callback, delay) {
      const id = ++timerId
      timers.set(id, { callback, at: time + delay })
      return id
    },
    clearTimeout(id) { timers.delete(id) },
    pendingTimers: () => timers.size,
    advance(ms) {
      const until = time + ms
      let next = [...timers].sort((a, b) => a[1].at - b[1].at)[0]
      while (next && next[1].at <= until) {
        const [id, { at, callback }] = next
        timers.delete(id)
        time = at
        callback()
        next = [...timers].sort((a, b) => a[1].at - b[1].at)[0]
      }
      time = until
    },
  }
}

function mountFestival(t, options = {}) {
  const browser = browserFixture(options)
  const route = reactive({ query: options.query ?? {} })
  const auth = reactive({ user: { id: 12, roles: options.roles ?? [] } })
  let state
  let themeChanges = 0
  const component = {
    setup() {
      state = createFestivalState({ browser, route, auth, development: options.development })
      watch(state.theme, () => themeChanges++, { flush: 'sync' })
      return () => null
    },
  }
  let cleanup
  const unmount = () => {
    cleanup?.()
    cleanup = null
  }
  mountComponent({ after: callback => { cleanup = callback } }, component)
  t.after(unmount)
  return { state, browser, route, unmount, themeChanges: () => themeChanges }
}

const valid = () => true

test('listeners live only with the scope and the same Beijing day keeps its theme identity', t => {
  const { state, browser, unmount, themeChanges } = mountFestival(t)
  const theme = state.theme.value
  assert.equal(browser.count('focus'), 1)
  assert.equal(browser.count('storage'), 1)
  assert.equal(browser.document.count('visibilitychange'), 1)
  assert.equal(browser.motion.count('change'), 1)
  browser.advance(1000)
  browser.dispatch('focus')
  browser.document.dispatch('visibilitychange')
  assert.equal(state.theme.value, theme)
  assert.equal(themeChanges(), 0)
  assert.equal(state.startScene('welcome', valid), true)
  assert.equal(browser.count('keydown'), 1)
  assert.equal(browser.count('click'), 1)
  unmount()
  assert.equal(state.scene.value, null)
  assert.equal(browser.count('focus'), 0)
  assert.equal(browser.count('storage'), 0)
  assert.equal(browser.count('click'), 0)
  assert.equal(browser.count('keydown'), 0)
  assert.equal(browser.document.count('visibilitychange'), 0)
  assert.equal(browser.motion.count('change'), 0)
  assert.equal(browser.pendingTimers(), 0)
})

test('natural completion permits one desktop navigation continuation, which also cleans itself up', t => {
  const { state, browser } = mountFestival(t)
  assert.equal(state.canPlayWelcome(), true)
  assert.equal(state.startScene('welcome', valid), true)
  assert.equal(state.canPlayWelcome(), false)
  browser.advance(2799)
  assert.equal(state.scene.value, 'welcome')
  browser.advance(1)
  assert.equal(state.scene.value, null)
  assert.equal(browser.count('click'), 0)
  assert.equal(state.startScene('shell', valid), true)
  browser.advance(2250)
  assert.equal(state.scene.value, null)
  assert.equal(state.startScene('shell', valid), false)
})

for (const [label, event, details] of [
  ['Esc', 'keydown', { key: 'Escape' }],
  ['another key', 'keydown', { key: 'Space' }],
  ['the card cover', 'click', { target: { className: 'festival-cover' } }],
]) {
  test(`${label} skips the welcome and drops its navigation continuation`, t => {
    const { state, browser } = mountFestival(t)
    assert.equal(state.startScene('welcome', valid), true)
    browser.dispatch(event, details)
    assert.equal(state.scene.value, null)
    assert.equal(browser.count('click'), 0)
    assert.equal(browser.count('keydown'), 0)
    assert.equal(state.startScene('shell', valid), false)
  })
}

test('Beijing midnight switches the date and stops an old scene', t => {
  const { state, browser, themeChanges } = mountFestival(t, { now: '2026-12-25T15:59:59Z' })
  assert.equal(state.realDay.value, '2026-12-25')
  assert.equal(state.startScene('welcome', valid), true)
  browser.advance(1030)
  assert.equal(state.realDay.value, '2026-12-26')
  assert.equal(state.scene.value, null)
  assert.equal(state.theme.value, null)
  assert.equal(themeChanges(), 1)
})

test('preview follows the current route and stores playback only in the current tab', t => {
  const { state, browser, route } = mountFestival(t, {
    development: true, query: { festivalDate: '2027-01-02', lite: '1' },
  })
  assert.equal(state.realDay.value, '2026-12-25')
  assert.equal(state.theme.value.id, 'newyear')
  assert.equal(state.forceLite.value, true)
  assert.equal(state.startScene('welcome', valid), true)
  assert.equal(browser.sessionStorage.keys().length, 1)
  assert.equal(browser.localStorage.keys().length, 0)
  route.query = {}
  assert.equal(state.scene.value, null)
  assert.equal(state.theme.value.id, 'xmas')
  assert.equal(state.forceLite.value, false)
  assert.equal(state.canPlayWelcome(), true)
})

test('tabs sync preference changes and re-read persistent play claims', t => {
  const localStorage = storage()
  const first = mountFestival(t, { localStorage })
  const second = mountFestival(t, { localStorage })
  second.state.startScene('welcome', valid)
  first.state.setDisabled(true)
  second.browser.dispatch('storage', { key: FESTIVAL_DISABLED_KEY })
  assert.equal(second.state.theme.value, null)
  assert.equal(second.state.scene.value, null)
  first.state.setDisabled(false)
  second.browser.dispatch('storage', { key: FESTIVAL_DISABLED_KEY })
  assert.equal(second.state.theme.value.id, 'xmas')
  assert.equal(first.state.canPlayWelcome(), false)
  assert.equal(first.state.startScene('welcome', valid), false)
})

test('a busy browser lock lets exactly one concurrent tab play without delaying the other', async t => {
  const localStorage = storage()
  let locked = false
  const locks = {
    async request(name, options, callback) {
      assert.equal(name, 'ark-festival-playback:12')
      assert.deepEqual(options, { ifAvailable: true })
      if (locked) return callback(null)
      locked = true
      try {
        await Promise.resolve()
        return callback({})
      } finally {
        locked = false
      }
    },
  }
  const first = mountFestival(t, { localStorage, locks })
  const second = mountFestival(t, { localStorage, locks })
  const results = await Promise.all([
    first.state.startScene('welcome', valid),
    second.state.startScene('welcome', valid),
  ])
  assert.deepEqual(results, [true, false])
  assert.equal(second.state.scene.value, null)
  assert.equal(localStorage.keys().length, 1)
})

for (const [label, locks] of [
  ['unavailable', undefined],
  ['synchronous error', { request() { throw new Error('lock failed') } }],
  ['asynchronous rejection', { request() { return Promise.reject(new Error('lock failed')) } }],
  ['rejection after claiming', { async request(_name, _options, callback) { callback({}); throw new Error('lock failed') } }],
]) {
  test(`lock ${label} still starts exactly one scene`, async t => {
    const { state, browser } = mountFestival(t, { locks })
    assert.equal(await state.startScene('welcome', valid), true)
    assert.equal(state.scene.value, 'welcome')
    assert.equal(browser.pendingTimers(), 2)
    assert.equal(await state.startScene('welcome', valid), false)
    assert.equal(browser.localStorage.keys().length, 1)
  })
}
