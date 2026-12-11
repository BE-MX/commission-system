import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { EventEmitter } from 'node:events'
import { Manager, backendAuthorizer, classifyDisconnect, waWebVersionSource } from '../src/manager.js'
import { error } from '../src/crypto.js'
import { encryptionKey, authorization, fakeManager, fixture, message, tick, sleep } from './fixtures.mjs'

test('authorization is validated before initial socket; denied/unknown fail closed', async t => {
  const { manager, sockets, setAuthorization, store } = fakeManager(t)
  setAuthorization({ ...authorization, allowed: false })
  await assert.rejects(manager.start('account_a'), /authorization_denied/)
  assert.equal(sockets.length, 0)
  setAuthorization({ ...authorization, ark_user_id: 8 })
  await assert.rejects(manager.start('account_a'), /authorization_changed/)
  assert.equal(sockets.length, 0)
  assert.equal(store.account('account_a').ark_user_id, 7)
})

test('periodic owner denial closes socket and cancels events within configured interval', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t, { authInterval: 30, leaseTTL: 100 })
  const entry = await manager.start('account_a')
  setAuthorization({ ...authorization, allowed: false })
  await sleep(70)
  assert.equal(entry.stopped, true)
  assert.equal(sockets[0].closed, true)
  assert.equal(sockets[0].ev.listenerCount('messages.upsert'), 0)
  assert.equal(store.account('account_a').status, 'paused')
  sockets[0].ev.emit('messages.upsert', { messages: [message('late')] })
  assert.equal(store.entities('account_a', 'message').length, 0)
  assert.equal(store.account('account_a').coverage.gap_reason, 'authorization_denied')
  assert.equal(manager.resumeTimers.size, 0)
})

test('one unavailable check inside the lease grace keeps collecting without renewing', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const { manager, store, sockets, setAuthorization } = fakeManager(t, { authInterval: 1000, leaseTTL: 3000 })
  const entry = await manager.start('account_a')
  const leaseExpiry = () => store.db.prepare('SELECT expires FROM leases WHERE uid=?').get('account_a').expires
  const expiresBeforeTimeout = leaseExpiry()
  setAuthorization(error('authorization_unavailable', 503))
  t.mock.timers.tick(1000)
  await tick()
  assert.equal(entry.stopped, false)
  assert.equal(entry.authFailures, 1)
  assert.equal(leaseExpiry(), expiresBeforeTimeout)
  setAuthorization({ ...authorization })
  t.mock.timers.tick(1000)
  await tick()
  assert.equal(entry.stopped, false)
  assert.equal(entry.authFailures, 0)
  assert.equal(sockets.length, 1)
  assert.notEqual(store.account('account_a').status, 'paused')
})

test('sustained Ark outage waits without withdrawing consent and resumes automatically', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t, { authInterval: 30, leaseTTL: 100,
    resumeBase: 40, random: () => 0.5 })
  const entry = await manager.start('account_a')
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  await tick()
  setAuthorization(error('authorization_unavailable', 503))
  await sleep(90)
  assert.equal(entry.stopped, true)
  assert.equal(sockets[0].closed, true)
  const waiting = store.account('account_a')
  assert.equal(waiting.status, 'active')
  assert.equal(waiting.connection_state, 'authorization_wait')
  assert.equal(waiting.needs_user_action, false)
  assert.equal(waiting.coverage.gap_reason, 'authorization_unavailable')
  sockets[0].ev.emit('messages.upsert', { messages: [message('during-outage')] })
  assert.equal(store.entities('account_a', 'message').length, 0)
  setAuthorization({ ...authorization })
  await sleep(120)
  assert.equal(sockets.length, 2)
  assert.equal(manager.entries.get('account_a').stopped, false)
  sockets[1].ev.emit('connection.update', { connection: 'open' })
  await tick()
  assert.equal(manager.resumeTimers.size, 0)
  assert.equal(store.account('account_a').connection_state, 'connected')
})

test('explicit pause cancels a scheduled automatic resume', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t, { authInterval: 30, leaseTTL: 100, resumeBase: 40 })
  await manager.start('account_a')
  setAuthorization(error('authorization_unavailable', 503))
  await sleep(90)
  assert.equal(manager.resumeTimers.size, 1)
  await manager.pause('account_a')
  assert.equal(manager.resumeTimers.size, 0)
  setAuthorization({ ...authorization })
  await sleep(120)
  assert.equal(sockets.length, 1)
  assert.equal(store.account('account_a').status, 'paused')
})

function disconnect(socket, statusCode) {
  socket.ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode } } } })
}

async function pauseLinkedAccountOn405(manager, sockets) {
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  disconnect(sockets[0], 405)
  await tick()
}

const HOUR = 3_600_000

test('a 405 protection stop retries four times at 1, 2, 4 and 8 hour gaps, then waits for the owner', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: new Date('2026-12-01T23:30:00+08:00') })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  assert.equal(store.account('account_a').connection_state, 'protected_pause')
  for (const [attempt, gap] of [[1, 1], [2, 2], [3, 4], [4, 8]]) {
    t.mock.timers.tick(gap * HOUR - 1)
    await tick()
    assert.equal(sockets.length, attempt, `attempt ${attempt} not before its gap`)
    t.mock.timers.tick(1)
    await tick()
    assert.equal(sockets.length, attempt + 1, `attempt ${attempt} opens a socket`)
    assert.equal(sockets[attempt].config.auth.creds.me.id, sockets[0].user.id)
    assert.equal(store.account('account_a').status, 'paused')
    assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')
    disconnect(sockets[attempt], 405)
    await tick()
  }
  t.mock.timers.tick(48 * HOUR)
  await tick()
  assert.equal(sockets.length, 5)
  const final = store.account('account_a')
  assert.equal(final.connection_state, 'protected_pause')
  assert.equal(final.last_error_code, 'protected_pause')
  assert.equal(final.needs_user_action, true)
})

test('a dropped recovery probe or an unreachable Ark uses the next attempt instead of giving up', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets, setAuthorization } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(sockets.length, 2)
  disconnect(sockets[1], 428) // connectionClosed: transient network drop
  await tick()
  assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')

  setAuthorization(error('authorization_unavailable', 503))
  t.mock.timers.tick(2 * HOUR)
  await tick()
  assert.equal(sockets.length, 2, 'no socket without a live authorization')
  assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')

  setAuthorization({ ...authorization })
  t.mock.timers.tick(4 * HOUR)
  await tick()
  assert.equal(sockets.length, 3)
  sockets[2].ev.emit('connection.update', { connection: 'open' })
  assert.equal(store.account('account_a').connection_state, 'connected')
})

test('restartRequired during a recovery probe reopens without dropping the pending code', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  disconnect(sockets[1], 515)
  await tick()
  assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')
  t.mock.timers.tick(100)
  await tick()
  assert.equal(sockets.length, 3)
  sockets[2].ev.emit('connection.update', { connection: 'open' })
  assert.equal(store.account('account_a').connection_state, 'connected')
})

test('a shutdown mid-attempt keeps the booked next attempt for restore()', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets, onCleanup } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  const authorize = manager.authorize
  let answer
  manager.authorize = () => new Promise(resolve => { answer = resolve })
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(typeof answer, 'function', 'attempt is waiting on Ark')
  manager.shutdown()
  const booked = store.account('account_a').protected_retry_at_ms
  assert.equal(booked, Date.now() + 2 * HOUR)
  const restored = new Manager(store, { authorize, socketFactory: manager.socketFactory })
  onCleanup(() => restored.shutdown())
  assert.equal(restored.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')
  await restored.restore()
  assert.equal(restored.resumeTimers.get('account_a').protectedRetryAt, booked)
  answer({ ...authorization })
  await tick()
  assert.equal(sockets.length, 1, 'the abandoned attempt opens nothing after shutdown')
})

test('socket start errors and 502/504 handshakes during an attempt move on to the next attempt', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  const factory = manager.socketFactory
  manager.socketFactory = () => { throw Object.assign(new Error('reset'), { code: 'ECONNRESET' }) }
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')
  manager.socketFactory = factory
  t.mock.timers.tick(2 * HOUR)
  await tick()
  assert.equal(sockets.length, 2)
  disconnect(sockets[1], 502)
  await tick()
  assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')
  t.mock.timers.tick(4 * HOUR)
  await tick()
  assert.equal(sockets.length, 3)
  disconnect(sockets[2], 504)
  await tick()
  t.mock.timers.tick(8 * HOUR)
  await tick()
  assert.equal(sockets.length, 4)
})

test('a locked store at the due time keeps the retry and tries again shortly', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t, { resumeBase: 1000 })
  await pauseLinkedAccountOn405(manager, sockets)
  const acquire = store.acquire.bind(store)
  let locked = true
  store.acquire = (...args) => {
    if (locked) { locked = false; throw Object.assign(new Error('database is locked'), { code: 'ERR_SQLITE_ERROR', errcode: 5 }) }
    return acquire(...args)
  }
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(sockets.length, 1)
  assert.equal(manager.resumeTimers.size, 1)
  t.mock.timers.tick(1000)
  await tick()
  assert.equal(sockets.length, 2)
})

test('a probe that never logs in or closes gives up at its deadline and uses the next attempt', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(sockets.length, 2)
  disconnect(sockets[1], 515) // restartRequired reopens inside the same deadline
  await tick()
  t.mock.timers.tick(100)
  await tick()
  assert.equal(sockets.length, 3)
  t.mock.timers.tick(2 * 60 * 1000)
  await tick()
  assert.equal(sockets[2].closed, true)
  assert.equal(manager.metadata(store.account('account_a')).last_error_code, 'connection_405_retry_pending')
  t.mock.timers.tick(2 * HOUR)
  await tick()
  assert.equal(sockets.length, 4)
})

test('a non-contention store fault at the due time ends the retries with an explicit code', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t, { resumeBase: 1000 })
  await pauseLinkedAccountOn405(manager, sockets)
  const acquire = store.acquire.bind(store)
  let faults = 1
  store.acquire = (...args) => {
    if (faults-- > 0) throw Object.assign(new Error('readonly'), { code: 'ERR_SQLITE_ERROR', errcode: 8 })
    return acquire(...args)
  }
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(manager.resumeTimers.size, 0)
  assert.equal(store.account('account_a').last_error_code, 'protected_retry_failed')
  t.mock.timers.tick(48 * HOUR)
  await tick()
  assert.equal(sockets.length, 1)
})

test('an unwritable attempt outcome keeps a timer on the booked time', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  const booked = store.account('account_a').protected_retry_at_ms
  const patch = store.patchAccount.bind(store)
  store.patchAccount = () => { throw Object.assign(new Error('locked'), { code: 'ERR_SQLITE_ERROR', errcode: 5 }) }
  disconnect(sockets[1], 502)
  await tick()
  store.patchAccount = patch
  assert.equal(sockets[1].closed, true)
  assert.equal(manager.resumeTimers.get('account_a').protectedRetryAt, booked)
  t.mock.timers.tick(2 * HOUR)
  await tick()
  assert.equal(sockets.length, 3)
})

test('a denial on the last attempt records the reason instead of the pending code', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets, setAuthorization } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  for (const [index, gap] of [[1, 1], [2, 2], [3, 4]]) {
    t.mock.timers.tick(gap * HOUR)
    await tick()
    disconnect(sockets[index], 405)
    await tick()
  }
  setAuthorization({ ...authorization, allowed: false })
  t.mock.timers.tick(8 * HOUR)
  await tick()
  assert.equal(store.account('account_a').last_error_code, 'authorization_denied')
  assert.equal(sockets.length, 4)
})

test('a denied or changed grant at the due time ends the retries and reports it', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  for (const value of [{ ...authorization, allowed: false }, { ...authorization, consent_version: '2' }]) {
    const { manager, store, sockets, setAuthorization } = fakeManager(t)
    await pauseLinkedAccountOn405(manager, sockets)
    setAuthorization(value)
    t.mock.timers.tick(HOUR)
    await tick()
    const account = store.account('account_a')
    assert.notEqual(manager.metadata(account).last_error_code, 'connection_405_retry_pending')
    assert.equal(account.protected_retry_at_ms, null)
    setAuthorization({ ...authorization })
    t.mock.timers.tick(48 * HOUR)
    await tick()
    assert.equal(sockets.length, 1)
    manager.shutdown()
  }
})

test('a recovered account starts a later 405 from the first one-hour gap again', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  disconnect(sockets[1], 405)
  await tick()
  t.mock.timers.tick(2 * HOUR)
  await tick()
  sockets[2].ev.emit('connection.update', { connection: 'open' })
  assert.equal(store.account('account_a').protected_retry_count, 0)
  assert.equal('protected_retry_count' in manager.metadata(store.account('account_a')), false)
  disconnect(sockets[2], 405)
  await tick()
  t.mock.timers.tick(HOUR)
  await tick()
  assert.equal(sockets.length, 4)
})

test('a connector restart preserves the original 405 retry time and a successful retry resumes collection', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: new Date('2026-12-01T08:00:00+08:00') })
  const { manager, store, sockets, onCleanup } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  manager.shutdown()
  t.mock.timers.tick(1_800_000)
  const restored = new Manager(store, { authorize: manager.authorize, socketFactory: manager.socketFactory })
  onCleanup(() => restored.shutdown())
  await restored.restore()
  t.mock.timers.tick(1_799_999)
  await tick()
  assert.equal(sockets.length, 1)
  t.mock.timers.tick(1)
  await tick()
  assert.equal(sockets.length, 2)
  sockets[1].ev.emit('connection.update', { connection: 'open' })
  sockets[1].ev.emit('messages.upsert', { messages: [message('after-recovery')] })
  assert.equal(store.account('account_a').connection_state, 'connected')
  assert.equal(store.account('account_a').coverage.gap_reason, 'protected_pause')
  assert.equal(store.feed('account_a', 0, 100, 'message').items[0].payload.external_message_id, 'after-recovery')
})

test('manual pause, revoke, changed authorization and changed generation prevent a pending 405 retry', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  for (const change of ['manual-pause', 'manual-revoke', 'owner-denied', 'consent-changed', 'generation-changed']) {
    const { manager, sockets, store, setAuthorization } = fakeManager(t)
    await pauseLinkedAccountOn405(manager, sockets)
    assert.equal(store.account('account_a').connection_state, 'protected_pause')
    if (change === 'manual-pause') await manager.pause('account_a')
    if (change === 'manual-revoke') await manager.revoke('account_a')
    if (change === 'owner-denied') setAuthorization({ ...authorization, allowed: false })
    if (change === 'consent-changed') setAuthorization({ ...authorization, consent_version: '2' })
    if (change === 'generation-changed') setAuthorization({ ...authorization, session_generation: 2 })
    t.mock.timers.tick(3_600_000)
    await tick()
    assert.equal(sockets.length, 1, change)
    assert.equal(store.account('account_a').status, 'paused', change)
    manager.shutdown()
  }
})

test('a manual resume takes over the pending 405 retry', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, sockets, store } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  await manager.reauthorize('account_a')
  assert.equal(sockets.length, 2)
  sockets[1].ev.emit('connection.update', { connection: 'open' })
  t.mock.timers.tick(3_600_000)
  await tick()
  assert.equal(sockets.length, 2)
  assert.equal(store.account('account_a').connection_state, 'connected')
})

test('405 during first pairing and other protective stops do not schedule a retry', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  for (const code of [405, 403, 440]) {
    const { manager, sockets } = fakeManager(t)
    await manager.start('account_a')
    if (code !== 405) {
      sockets[0].ev.emit('creds.update', { registered: true })
      sockets[0].ev.emit('connection.update', { connection: 'open' })
    }
    disconnect(sockets[0], code)
    await tick()
    t.mock.timers.tick(3_600_000)
    await tick()
    assert.equal(sockets.length, 1, String(code))
    manager.shutdown()
  }
})

test('a burst of 65 events is persisted in source order without a pending memory queue', async t => {
  const { manager, store, sockets } = fakeManager(t)
  await manager.start('account_a')
  for (let i = 0; i < 65; i++) {
    sockets[0].ev.emit('messages.upsert', { messages: [message(`burst-${i}`)] })
  }
  assert.equal(sockets[0].closed, false)
  assert.deepEqual(store.feed('account_a', 0, 100, 'message').items.map(item => item.payload.external_message_id),
    Array.from({ length: 65 }, (_, i) => `burst-${i}`))
})

test('the initial history batch can contain more than 8 MiB of provider metadata', async t => {
  const { manager, store, sockets } = fakeManager(t)
  await manager.start('account_a')
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  const jpegThumbnail = Buffer.alloc(128 * 1024, 7)
  const messages = Array.from({ length: 70 }, (_, i) => ({
    ...message(`history-${i}`),
    message: { imageMessage: { caption: `Synthetic caption ${i}`, jpegThumbnail } },
  }))
  sockets[0].ev.emit('messaging-history.set', { messages, isLatest: true, progress: 100 })
  assert.equal(store.account('account_a').connection_state, 'connected')
  assert.equal(store.account('account_a').history_state, 'partial')
  assert.equal(store.account('account_a').history_batch_complete, true)
  assert.equal(store.feed('account_a', 0, 100, 'message').items.length, messages.length)
})

test('an oversized synchronization record still pauses and preserves previously committed messages', async t => {
  const events = []
  const { manager, store, sockets } = fakeManager(t, { maxEventBytes: 4096, diagnostic: (...event) => events.push(event) })
  await manager.start('account_a')
  sockets[0].ev.emit('messages.upsert', { messages: [message('accepted')] })
  sockets[0].ev.emit('messaging-history.set', { messages: [message('excess', 'synthetic oversized text '.repeat(300))] })
  assert.equal(store.account('account_a').last_error_code, 'backpressure_gap')
  assert.equal(store.account('account_a').sync_state, 'paused')
  assert.deepEqual(store.entities('account_a', 'message').map(m => m.external_message_id), ['accepted'])
  assert.equal(sockets[0].closed, true)
  assert.equal(events.find(([name]) => name === 'ingest_capacity')?.[2].threshold, 'history_record_bytes')
  assert.equal(JSON.stringify(events).includes('synthetic oversized text'), false)
})

test('oversized live events and oversized history batches stop before projecting any record', async t => {
  for (const [kind, threshold] of [['messages.upsert', 'event_bytes'], ['messaging-history.set', 'history_batch_bytes']]) {
    const events = []
    const { manager, store, sockets } = fakeManager(t, { maxEventBytes: 4096, maxHistoryBatchBytes: 4096,
      diagnostic: (...event) => events.push(event) })
    await manager.start('account_a')
    const messages = [message('one', 'a'.repeat(2500)), message('two', 'b'.repeat(2500))]
    sockets[0].ev.emit(kind, { messages, isLatest: true })
    assert.equal(store.account('account_a').last_error_code, 'backpressure_gap')
    assert.equal(store.account('account_a').history_state, 'not_started')
    assert.equal(store.entities('account_a', 'message').length, 0)
    const [, , size] = events.find(([name]) => name === 'ingest_capacity') || []
    assert.equal(size?.threshold, threshold)
    assert.equal(size?.limit, 4096)
    assert.ok(size.bytes > size.limit)
  }
})

test('disk quota persists a safe gap marker while rolling back all projected event content', async t => {
  const { manager, store, sockets } = fakeManager(t)
  await manager.start('account_a')
  store.maxBytes = 1024
  sockets[0].ev.emit('messages.upsert', { messages: [message('quota')] })
  assert.equal(store.account('account_a').last_error_code, 'disk_capacity')
  assert.equal(store.entities('account_a', 'message').length, 0)
})

test('auth CAS/store failure protects the connection rather than issuing new identity', async t => {
  const { manager, store, sockets } = fakeManager(t)
  const entry = await manager.start('account_a')
  const revision = store.authGet(entry.lease, 'creds', ['current']).current.revision
  store.authSet(entry.lease, { creds: { current: { registered: true, immutable: 'existing-identity' } } }, { 'creds:current': revision })
  sockets[0].ev.emit('creds.update', { registered: true })
  assert.equal(entry.stopped, true)
  assert.equal(store.account('account_a').last_error_code, 'auth_cas_conflict')
  const lease = store.acquire('account_a')
  assert.equal(store.authGet(lease, 'creds', ['current']).current.value.immutable, 'existing-identity')
  store.release(lease)
})

test('disconnect classification, transient restart and timer cancellation are bounded', async t => {
  assert.equal(classifyDisconnect(401), 'reauth_required')
  assert.equal(classifyDisconnect(440), 'blocked')
  assert.equal(classifyDisconnect(515), 'restart')
  assert.equal(classifyDisconnect(408), 'transient')
  assert.equal(classifyDisconnect(500), 'protected_pause')
  assert.equal(classifyDisconnect(502), 'transient')
  assert.equal(classifyDisconnect(504), 'transient')
  const { manager, store, sockets } = fakeManager(t, { retryBase: 20, maxRetries: 1, random: () => 0 })
  const entry = await manager.start('account_a')
  sockets[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 408 } } } })
  await sleep(50)
  assert.equal(sockets.length, 2)
  assert.equal(sockets[0].ev.listenerCount('connection.update'), 0)
  sockets[1].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 408 } } } })
  await tick()
  assert.equal(entry.stopped, true)
  assert.equal(store.account('account_a').last_error_code, 'reconnect_exhausted')
  assert.equal(store.account('account_a').connection_state, 'authorization_wait')
  assert.equal(store.account('account_a').needs_user_action, false)
  assert.equal(manager.resumeTimers.size, 1)
  await sleep(50)
  assert.equal(sockets.length, 2)
})

test('a successful open resets the consecutive reconnect budget', async t => {
  const { manager, store, sockets } = fakeManager(t, { retryBase: 10, maxRetries: 1, random: () => 0 })
  const entry = await manager.start('account_a')
  for (let round = 0; round < 3; round++) {
    const socket = sockets.at(-1)
    socket.ev.emit('connection.update', { connection: 'open' })
    await tick()
    assert.equal(entry.retries, 0)
    socket.ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 408 } } } })
    await sleep(40)
  }
  assert.equal(entry.stopped, false)
  assert.equal(sockets.length, 4)
  assert.notEqual(store.account('account_a').last_error_code, 'reconnect_exhausted')
})

test('loggedOut clears unusable auth and requires rebind; replaced remains protected', async t => {
  const { manager, store, sockets } = fakeManager(t)
  const entry = await manager.start('account_a')
  sockets[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 401 } } } })
  await tick()
  assert.equal(store.account('account_a').connection_state, 'reauth_required')
  assert.equal(store.account('account_a').needs_user_action, true)
  assert.equal(store.db.prepare('SELECT COUNT(*) AS count FROM auth').get().count, 0)
  assert.equal(entry.stopped, true)
})

test('explicit rebind with fresh_credentials discards old credentials so a new QR decides the number', async t => {
  const { manager, store, sockets } = fakeManager(t)
  const request = { account_uid: 'account_a', bind_session_uid: 'bind_first', ark_user_id: 7, provider: 'baileys', consent_version: '1' }
  await manager.bind(request)
  sockets[0].ev.emit('creds.update', { registered: true, me: { id: '15550001111@s.whatsapp.net' } })
  await tick()
  const countAuth = () => store.db.prepare("SELECT COUNT(*) AS count FROM auth WHERE uid='account_a'").get().count
  assert.ok(countAuth() > 0)
  await manager.bind({ ...request, bind_session_uid: 'bind_second', fresh_credentials: true })
  assert.equal(sockets.length, 2)
  assert.equal(sockets[1].config.auth.creds.registered, false)
  assert.equal(sockets[1].config.auth.creds.me, undefined)
})

test('bind is stable, QR is memory-only and restored credentials do not force QR', async t => {
  const { manager, store, sockets, filename, onCleanup } = fakeManager(t)
  const request = { account_uid: 'account_a', bind_session_uid: 'bind_operation', ark_user_id: 7, provider: 'baileys', consent_version: '1' }
  const session = await manager.bind(request)
  assert.equal(session.account_uid, 'account_a')
  sockets[0].ev.emit('connection.update', { qr: 'SYNTHETIC_QR_PRIVATE' })
  await tick()
  assert.ok(manager.session('bind_operation').qr_code_url)
  const serialized = JSON.stringify(store.entities('account_a', 'bind'))
  assert.equal(serialized.includes('qr_code_url'), false)
  assert.equal(serialized.includes('SYNTHETIC_QR_PRIVATE'), false)
  for (const suffix of ['', '-wal']) assert.equal(readFileSync(filename + suffix).includes(Buffer.from('SYNTHETIC_QR_PRIVATE')), false)
  const again = await manager.bind(request)
  assert.equal(again.bind_session_uid, session.bind_session_uid)
  assert.equal(sockets.length, 1)
  sockets[0].ev.emit('creds.update', { registered: true })
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  await tick()
  assert.equal(manager.session('bind_operation').qr_code_url, null)
  const oldPrivate = sockets[0].config.auth.creds.noiseKey.private
  manager.shutdown()
  const restoredSockets = []
  const restored = new Manager(store, { authorize: async () => ({ ...authorization }), socketFactory: config => {
    const socket = { ev: sockets[0].ev, config, user: sockets[0].user, end() {} }
    restoredSockets.push(socket); return socket
  } })
  onCleanup(() => restored.shutdown())
  await restored.restore()
  assert.equal(restoredSockets.length, 1)
  assert.deepEqual(restoredSockets[0].config.auth.creds.noiseKey.private, oldPrivate)
  assert.equal(restoredSockets[0].config.auth.creds.registered, true)
  assert.equal(restored.session('bind_operation').qr_code_url, null)
  assert.equal(store.account('account_a').coverage.gap_reason, 'connector_restart_gap')
})

test('revoke pauses collection before logout and clears local credentials without claiming unproven peer acknowledgment', async t => {
  const { manager, store, sockets } = fakeManager(t)
  await manager.start('account_a')
  sockets[0].logout = async () => {
    assert.equal(store.account('account_a').status, 'revoking')
    assert.equal(sockets[0].closed, false)
    assert.equal(sockets[0].ev.listenerCount('messages.upsert'), 0)
    assert.ok(store.db.prepare('SELECT COUNT(*) AS count FROM auth').get().count > 0)
    sockets[0].ev.emit('messages.upsert', { messages: [message('logout-late')] })
  }
  const result = await manager.revoke('account_a')
  assert.equal(result.status, 'paused')
  assert.equal(result.revoke_state, 'remote_unconfirmed')
  assert.equal(result.local_credentials_cleared, true)
  assert.equal(result.logout_state, 'not_sent_no_identity')
  assert.equal(sockets[0].closed, true)
  assert.equal(store.entities('account_a', 'message').length, 0)
  assert.equal(store.db.prepare('SELECT COUNT(*) AS count FROM auth').get().count, 0)
  assert.throws(() => store.feed('account_a'), /account_paused/)
})

test('offline or failed logout retains remote_unconfirmed and requires phone-side action', async t => {
  const { manager, store, sockets } = fakeManager(t)
  await manager.start('account_a')
  sockets[0].logout = async () => { throw new Error('synthetic-network-unavailable') }
  const result = await manager.revoke('account_a')
  assert.equal(result.status, 'paused')
  assert.equal(result.revoke_state, 'remote_unconfirmed')
  assert.equal(result.needs_user_action, true)
  assert.equal(store.db.prepare('SELECT COUNT(*) AS count FROM auth').get().count, 0)
})

test('reauthorization changes consent while preserving registered auth and republishes only current consent', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t)
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: true })
  sockets[0].ev.emit('messages.upsert', { messages: [message('consented')] })
  const privateKey = sockets[0].config.auth.creds.noiseKey.private
  await manager.pause('account_a')
  assert.throws(() => store.feed('account_a'), /account_paused/)
  setAuthorization({ ...authorization, consent_version: '2', crm_shared: true })
  const account = await manager.reauthorize('account_a')
  assert.equal(account.consent_version, '2')
  assert.equal(account.crm_shared, true)
  assert.deepEqual(sockets[1].config.auth.creds.noiseKey.private, privateKey)
  const changes = store.feed('account_a').items
  assert.equal(changes.every(item => item.consent_version === '2' && item.payload.consent_version === '2'), true)
  assert.equal(changes.some(item => item.kind === 'message' && item.payload.external_message_id === 'consented'), true)
})

test('reauthorizing unregistered account requires explicit rebind without silently creating a socket', async t => {
  const { manager, sockets } = fakeManager(t)
  const result = await manager.reauthorize('account_a')
  assert.equal(result.last_error_code, 'rebind_required')
  assert.equal(result.needs_user_action, true)
  assert.equal(sockets.length, 0)
})

test('backend callback validation uses real envelope and denies unknown provider and failed requests', async () => {
  let requestedUrl
  const check = backendAuthorizer('http://127.0.0.1:8001/', 'synthetic-key', async (url, options) => {
    requestedUrl = url
    assert.equal(options.headers.Authorization, 'Bearer synthetic-key')
    assert.equal(options.redirect, 'error')
    return { ok: true, async json() { return { code: 200, data: { ...authorization } } } }
  })
  assert.equal((await check('account_a')).ark_user_id, 7)
  assert.equal(requestedUrl, 'http://127.0.0.1:8001/api/whatsapp/internal/accounts/account_a/authorization')
  for (const data of [{ ...authorization, allowed: false }, { ...authorization, provider: 'wwebjs' }, {}]) {
    const denied = backendAuthorizer('http://localhost', 'synthetic-key', async () => ({ ok: true, json: async () => ({ code: 200, data }) }))
    await assert.rejects(denied('account_a'), /authorization_denied/)
  }
  const unavailable = backendAuthorizer('http://localhost', 'synthetic-key', async () => { throw new Error('network') })
  await assert.rejects(unavailable('account_a'), /authorization_unavailable/)
})

test('an async QR callback from an old socket cannot mutate the reconnecting socket', async t => {
  let resolveQR
  const { manager, sockets, store } = fakeManager(t, { encodeQR: () => new Promise(resolve => { resolveQR = resolve }), retryBase: 20 })
  await manager.start('account_a')
  sockets[0].ev.emit('connection.update', { qr: 'OLD_SYNTHETIC_QR' })
  sockets[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { output: { statusCode: 408 } } } })
  await sleep(50)
  assert.equal(sockets.length, 2)
  resolveQR('data:image/png;base64,OLD')
  await tick()
  assert.equal(manager.entries.get('account_a').qr, null)
  assert.equal(store.account('account_a').connection_state, 'reconnecting')
})

test('failed republishing leaves consent-changing account protected and cache inaccessible', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t)
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: true })
  sockets[0].ev.emit('messages.upsert', { messages: [message('cache')] })
  await manager.pause('account_a')
  setAuthorization({ ...authorization, consent_version: '2' })
  store.maxRows = 1
  await assert.rejects(manager.reauthorize('account_a'), /retention_capacity/)
  assert.equal(store.account('account_a').status, 'paused')
  assert.equal(store.account('account_a').last_error_code, 'retention_capacity')
  assert.throws(() => store.feed('account_a'), /account_paused/)
  assert.equal(sockets.length, 1)
})

test('pre-socket restore with Ark unavailable records a wait gap and resumes once Ark answers', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t, { resumeBase: 30, random: () => 0.5 })
  const lease = store.acquire('account_a')
  store.patchAccount(lease, { status: 'active', connection_state: 'connected', sync_state: 'collecting' })
  store.release(lease)
  setAuthorization(error('authorization_unavailable', 503))
  await manager.restore()
  assert.equal(sockets.length, 0)
  assert.equal(store.account('account_a').status, 'active')
  assert.equal(store.account('account_a').connection_state, 'authorization_wait')
  assert.equal(store.account('account_a').coverage.gap_reason, 'authorization_unavailable')
  setAuthorization({ ...authorization })
  await sleep(80)
  assert.equal(sockets.length, 1)
})

test('pre-socket restore denial still replaces stale connected metadata with a safe paused gap', async t => {
  const { manager, store, sockets, setAuthorization } = fakeManager(t)
  const lease = store.acquire('account_a')
  store.patchAccount(lease, { status: 'active', connection_state: 'connected', sync_state: 'collecting' })
  store.release(lease)
  setAuthorization({ ...authorization, allowed: false })
  await manager.restore()
  assert.equal(sockets.length, 0)
  assert.equal(store.account('account_a').status, 'paused')
  assert.equal(store.account('account_a').connection_state, 'protected_pause')
  assert.equal(store.account('account_a').coverage.gap_reason, 'authorization_denied')
  assert.equal(manager.resumeTimers.size, 0)
})

test('a known device identity only proves logout request_sent, never remote device removal', async t => {
  const { manager, store, sockets } = fakeManager(t)
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: true, me: { id: '15550001111@s.whatsapp.net' } })
  const result = await manager.revoke('account_a')
  assert.equal(result.logout_state, 'request_sent')
  assert.equal(result.revoke_state, 'remote_unconfirmed')
  assert.equal(result.local_credentials_cleared, true)
  assert.equal(store.account('account_a').status, 'paused')
})

const refreshNode = tag => ({ tag: 'notification', attrs: { type: 'companion_reg_refresh' }, content: [{ tag, attrs: {} }] })
const qrFor = (ref, adv) => `https://wa.me/settings/linked_devices#${ref},NOISE,IDENTITY,${adv},PLATFORM`
const advOf = entry => Buffer.from(entry.qr.url.split(',')[1], 'base64').toString().split(',')[3]
function pairingManager(t) {
  const fake = fakeManager(t)
  const original = fake.manager.socketFactory
  fake.manager.socketFactory = config => { const socket = original(config); socket.ws = new EventEmitter(); return socket }
  return fake
}

for (const child of ['companion_reg_refresh', 'pair-device-rotate-qr']) test(`${child} rotates and persists the adv secret and re-renders the same ref (Baileys#2737)`, async t => {
  {
    const { manager, store, sockets } = pairingManager(t)
    const uid = 'account_a'
    const entry = await manager.start(uid)
    const socket = sockets.at(-1)
    const original = socket.config.auth.creds.advSecretKey
    socket.ev.emit('connection.update', { qr: qrFor('REF1', original) })
    await tick(); await tick()
    assert.equal(advOf(entry), original)
    socket.ws.emit('CB:notification,type:companion_reg_refresh', refreshNode(child))
    await tick(); await tick()
    const rotated = socket.config.auth.creds.advSecretKey
    assert.notEqual(rotated, original)
    assert.equal(Buffer.from(rotated, 'base64').length, 32)
    // Persisted under the manager's fenced lease so pair-success HMAC verifies against the advertised secret.
    assert.equal(store.authGet(entry.lease, 'creds', ['current']).current.value.advSecretKey, rotated)
    assert.equal(advOf(entry), rotated)
    assert.ok(entry.qr.url && Buffer.from(entry.qr.url.split(',')[1], 'base64').toString().includes('#REF1,'))
    // rc14's ref timer captured the old secret; its next QR must still advertise the new one.
    socket.ev.emit('connection.update', { qr: qrFor('REF2', original) })
    await tick(); await tick()
    assert.equal(advOf(entry), rotated)
    assert.equal(entry.stopped, false)
  }
})

test('refresh is ignored without an accepted child or once the session has an identity', async t => {
  const { manager, sockets } = pairingManager(t)
  const entry = await manager.start('account_a')
  const socket = sockets[0]
  const creds = socket.config.auth.creds
  const original = creds.advSecretKey
  socket.ev.emit('connection.update', { qr: qrFor('REF1', original) })
  await tick(); await tick()
  socket.ws.emit('CB:notification,type:companion_reg_refresh', refreshNode('something_else'))
  socket.ws.emit('CB:notification,type:companion_reg_refresh', { tag: 'notification', content: 'PRIVATE_NODE' })
  await tick()
  assert.equal(creds.advSecretKey, original)
  creds.me = { id: '15550001111:1@s.whatsapp.net' }
  socket.ws.emit('CB:notification,type:companion_reg_refresh', refreshNode('companion_reg_refresh'))
  await tick()
  assert.equal(creds.advSecretKey, original)
  assert.equal(entry.stopped, false)
})

const OLD = [2, 3000, 1043857760]
const NEW = [2, 3000, 1058535688]
function versionFeed(...answers) {
  const calls = []
  const source = async () => {
    calls.push(Date.now())
    const next = answers.length > 1 ? answers.shift() : answers[0]
    if (next instanceof Error) throw next
    return next
  }
  return { source, calls }
}

test('sockets log in with the live WhatsApp Web revision, shared and cached across accounts', async t => {
  const feed = versionFeed({ version: NEW, isLatest: true })
  const { manager, sockets } = fakeManager(t, { versionSource: feed.source })
  const [first, second] = await Promise.all([manager.resolveVersion(), manager.resolveVersion()])
  assert.deepEqual(first, { version: NEW, source: 'live' })
  assert.equal(second, first)
  await manager.start('account_a')
  assert.deepEqual(sockets[0].config.version, NEW)
  assert.equal(feed.calls.length, 1, 'one lookup serves concurrent callers and the next socket')
})

test('an unavailable lookup keeps the last good revision; without one Baileys keeps its default', async t => {
  t.mock.timers.enable({ apis: ['Date'] })
  const feed = versionFeed({ version: NEW, isLatest: true }, { version: OLD, isLatest: false }, new Error('offline'))
  const { manager } = fakeManager(t, { versionSource: feed.source })
  assert.equal((await manager.resolveVersion()).source, 'live')
  t.mock.timers.tick(7 * 3_600_000)
  assert.deepEqual(await manager.resolveVersion(), { version: NEW, source: 'cache' })
  assert.deepEqual(await manager.resolveVersion(), { version: NEW, source: 'cache' }, 'failure backoff avoids refetching')
  assert.equal(feed.calls.length, 2)

  const bare = fakeManager(t, { versionSource: versionFeed(new Error('offline')).source })
  assert.deepEqual(await bare.manager.resolveVersion(), { version: null, source: 'baileys_default' })
  await bare.manager.start('account_a')
  assert.equal('version' in bare.sockets[0].config, false)
})

test('a 405 on a retired revision reconnects at once with the newer revision instead of pausing', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const feed = versionFeed({ version: OLD, isLatest: true }, { version: NEW, isLatest: true })
  const { manager, store, sockets } = fakeManager(t, { versionSource: feed.source })
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  disconnect(sockets[0], 405)
  await tick(); await tick()
  assert.notEqual(store.account('account_a').connection_state, 'protected_pause')
  t.mock.timers.tick(100)
  await tick()
  assert.equal(sockets.length, 2)
  assert.deepEqual(sockets[1].config.version, NEW)
  sockets[1].ev.emit('connection.update', { connection: 'open' })
  assert.equal(store.account('account_a').connection_state, 'connected')
})

test('a 405 with an unchanged revision keeps the protective stop and its delayed retries', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const feed = versionFeed({ version: NEW, isLatest: true })
  const { manager, store, sockets } = fakeManager(t, { versionSource: feed.source })
  await pauseLinkedAccountOn405(manager, sockets)
  await tick()
  assert.equal(sockets.length, 1)
  assert.equal(store.account('account_a').last_error_code, 'connection_405_retry_pending')
  assert.equal(feed.calls.length, 2, 'the 405 forced one fresh lookup')
})

test('a second 405 within one login does not refresh again; recovery probes use the newer revision', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const feed = versionFeed({ version: OLD, isLatest: true }, { version: NEW, isLatest: true })
  const { manager, store, sockets } = fakeManager(t, { versionSource: feed.source })
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  disconnect(sockets[0], 405)
  await tick(); await tick()
  t.mock.timers.tick(100)
  await tick()
  disconnect(sockets[1], 405)
  await tick(); await tick()
  assert.equal(store.account('account_a').last_error_code, 'connection_405_retry_pending')
  t.mock.timers.tick(3_600_000)
  await tick(); await tick()
  assert.equal(sockets.length, 3)
  assert.deepEqual(sockets[2].config.version, NEW)
})

const closeWith = (socket, statusCode, message) => socket.ev.emit('connection.update',
  { connection: 'close', lastDisconnect: { error: { message, output: { statusCode } } } })

test('a WebSocket/proxy 500 gets the delayed retries; a protocol bad-session 500 stays stopped', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  for (const [message, retried] of [['WebSocket Error (Proxy connection ended before receiving CONNECT response)', true],
    ['Stream Errored (bad-session)', false]]) {
    const { manager, store, sockets } = fakeManager(t)
    await manager.start('account_a')
    sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
    sockets[0].ev.emit('connection.update', { connection: 'open' })
    closeWith(sockets[0], 500, message)
    await tick()
    assert.equal(store.account('account_a').last_error_code, retried ? 'connection_405_retry_pending' : 'protected_pause', message)
    t.mock.timers.tick(3_600_000)
    await tick()
    assert.equal(sockets.length, retried ? 2 : 1, message)
    if (retried) {
      sockets[1].ev.emit('connection.update', { connection: 'open' })
      closeWith(sockets[1], 500, 'Stream Errored (bad-session)')
      await tick()
      t.mock.timers.tick(48 * 3_600_000)
      await tick()
      assert.equal(sockets.length, 2, 'a bad-session after a recovered login does not loop hourly')
    }
    manager.shutdown()
  }
})

test('authorization withdrawn while the revision lookup is in flight opens no socket', async t => {
  let answer
  const { manager, sockets, setAuthorization } = fakeManager(t,
    { versionSource: () => new Promise(resolve => { answer = resolve }) })
  const started = manager.start('account_a').catch(err => err)
  await tick()
  assert.equal(typeof answer, 'function')
  setAuthorization({ ...authorization, allowed: false })
  answer({ version: NEW, isLatest: true })
  assert.match(String((await started)?.code), /authorization_denied/)
  assert.equal(sockets.length, 0)
})

test('a socket on the Baileys default revision does not insta-retry when the lookup returns that same revision', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const feed = versionFeed(new Error('offline'), { version: OLD, isLatest: true })
  const { manager, store, sockets } = fakeManager(t, { versionSource: feed.source })
  t.mock.timers.tick(120_000)
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
  sockets[0].ev.emit('connection.update', { connection: 'open' })
  t.mock.timers.tick(60_000)
  disconnect(sockets[0], 405)
  await tick(); await tick()
  t.mock.timers.tick(100)
  await tick()
  assert.equal(sockets.length, 1)
  assert.equal(store.account('account_a').last_error_code, 'connection_405_retry_pending')
  assert.equal(feed.calls.length, 2, 'the cooldown had passed, so the 405 really looked the revision up again')
})

test('a 405 right after a failed lookup does not hit web.whatsapp.com again within the cooldown', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const feed = versionFeed(new Error('offline'))
  const { manager, sockets } = fakeManager(t, { versionSource: feed.source })
  t.mock.timers.tick(120_000)
  await pauseLinkedAccountOn405(manager, sockets)
  await tick()
  assert.equal(feed.calls.length, 1)
})

test('the production version source asks web.whatsapp.com through the WhatsApp proxy dispatcher', async t => {
  const dispatcher = { marker: 'proxy' }
  let seen
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    seen = { url, options }
    return new Response('self.__x={\\"client_revision\\":1058535688}', { status: 200 })
  })
  const result = await waWebVersionSource(dispatcher)()
  assert.equal(seen.url, 'https://web.whatsapp.com/sw.js')
  assert.equal(seen.options.dispatcher, dispatcher)
  assert.ok(seen.options.signal instanceof AbortSignal)
  assert.deepEqual(result, { version: NEW, isLatest: true })
})

function wsSocketFactory(manager) {
  const original = manager.socketFactory
  manager.socketFactory = config => {
    const socket = original(config)
    socket.ws = new EventEmitter()
    socket.end = function (error) {
      this.closed = true
      this.ev.emit('connection.update', { connection: 'close', lastDisconnect: { error } })
    }
    return socket
  }
}

test('a proxy answering the WebSocket upgrade with HTTP 502/500 ends the login instead of hanging', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t, { retryBase: 1000, random: () => 0.5 })
  wsSocketFactory(manager)
  await manager.start('account_a')
  sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
  let aborted = false
  sockets[0].ws.emit('unexpected-response', { destroy() { aborted = true } }, { statusCode: 502 })
  await tick()
  assert.equal(aborted, true)
  assert.equal(store.account('account_a').connection_state, 'reconnecting')
  t.mock.timers.tick(1000)
  await tick()
  assert.equal(sockets.length, 2)
  assert.equal(sockets[0].ws.listenerCount('unexpected-response'), 0, 'listeners leave with the old socket')
  sockets[1].ev.emit('connection.update', { connection: 'open' })
  sockets[1].ws.emit('unexpected-response', { destroy() {} }, { statusCode: 500 })
  await tick()
  assert.equal(store.account('account_a').last_error_code, 'connection_405_retry_pending')
})

test('an unwritable final outcome of a recovery probe falls back to the booked attempt, which records it', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  const booked = store.account('account_a').protected_retry_at_ms
  const patch = store.patchAccount.bind(store)
  const release = store.release.bind(store)
  store.patchAccount = () => { throw Object.assign(new Error('locked'), { code: 'ERR_SQLITE_ERROR', errcode: 5 }) }
  // The release throws (as under a lock) after doing its work, so the test clock does not need SQLite's real-time TTL.
  store.release = lease => { release(lease); throw Object.assign(new Error('locked'), { code: 'ERR_SQLITE_ERROR', errcode: 5 }) }
  closeWith(sockets[1], 500, 'Stream Errored (bad-session)')
  await tick()
  store.patchAccount = patch
  store.release = release
  assert.equal(manager.resumeTimers.get('account_a').protectedRetryAt, booked)
  t.mock.timers.tick(2 * HOUR)
  await tick(); await tick()
  assert.equal(sockets.length, 3)
  closeWith(sockets[2], 500, 'Stream Errored (bad-session)')
  await tick()
  assert.equal(store.account('account_a').last_error_code, 'protected_pause')
  assert.equal(store.account('account_a').protected_retry_at_ms, null)
})

test('a manual resume after an unwritten outcome is not overridden by the old booked attempt', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const { manager, store, sockets } = fakeManager(t)
  await pauseLinkedAccountOn405(manager, sockets)
  t.mock.timers.tick(HOUR)
  await tick()
  const patch = store.patchAccount.bind(store)
  let failures = 1
  store.patchAccount = (...args) => {
    if (failures-- > 0) throw Object.assign(new Error('locked'), { code: 'ERR_SQLITE_ERROR', errcode: 5 })
    return patch(...args)
  }
  closeWith(sockets[1], 500, 'Stream Errored (bad-session)')
  await tick()
  await manager.reauthorize('account_a')
  const resumed = sockets.length
  sockets[resumed - 1].ev.emit('connection.update', { connection: 'open' })
  t.mock.timers.tick(48 * HOUR)
  await tick()
  assert.equal(sockets.length, resumed)
  assert.equal(store.account('account_a').connection_state, 'connected')
})

test('an HTTP 401/440 on the WebSocket upgrade keeps the credentials and gets delayed retries', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  for (const statusCode of [401, 440]) {
    const { manager, store, sockets } = fakeManager(t)
    wsSocketFactory(manager)
    await manager.start('account_a')
    sockets[0].ev.emit('creds.update', { registered: false, me: { id: sockets[0].user.id } })
    sockets[0].ev.emit('connection.update', { connection: 'open' })
    sockets[0].ws.emit('unexpected-response', { destroy() {} }, { statusCode })
    await tick()
    const account = store.account('account_a')
    assert.equal(account.status, 'paused', String(statusCode))
    assert.equal(account.last_error_code, 'connection_405_retry_pending', String(statusCode))
    const lease = store.acquire('account_a', 'probe', 1000)
    assert.ok(store.authGet(lease, 'creds', ['current']).current, `credentials kept on ${statusCode}`)
    store.release(lease)
    manager.shutdown()
  }
})

test('an older revision never replaces a newer one or triggers an immediate reconnect', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  const feed = versionFeed({ version: NEW, isLatest: true }, { version: OLD, isLatest: true })
  const { manager, store, sockets } = fakeManager(t, { versionSource: feed.source })
  await pauseLinkedAccountOn405(manager, sockets)
  await tick()
  t.mock.timers.tick(100)
  await tick()
  assert.equal(sockets.length, 1)
  assert.equal(feed.calls.length, 2)
  assert.deepEqual(manager.cachedVersion().version, NEW)
  assert.equal(store.account('account_a').last_error_code, 'connection_405_retry_pending')
})
