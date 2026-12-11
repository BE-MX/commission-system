import { randomBytes, randomUUID } from 'node:crypto'
import makeWASocket, { BufferJSON, DEFAULT_CONNECTION_CONFIG, DisconnectReason, fetchLatestWaWebVersion } from 'baileys'
import pino from 'pino'
import qrcode from 'qrcode'
import { authState } from './auth-state.js'
import { error } from './crypto.js'
import { Projector, phone } from './projection.js'
import { diagnostic as defaultDiagnostic } from './diagnostics.js'

const INGEST_EVENTS = ['messages.upsert', 'messages.update', 'messages.delete', 'messaging-history.set',
  'messaging-history.status', 'chats.upsert', 'chats.update', 'chats.delete', 'contacts.upsert', 'contacts.update', 'lid-mapping.update']
const HISTORY_COLLECTIONS = ['lidPnMappings', 'contacts', 'chats', 'messages']
// Widening gaps after a 405: retries stay sparse enough not to look like a reconnect loop,
// yet cover an overnight outage. protected_retry_count is the number of attempts consumed.
const PROTECTED_RETRY_DELAYS_MS = [1, 2, 4, 8].map(hours => hours * 60 * 60 * 1000)
const PROTECTED_RETRY_PENDING = 'connection_405_retry_pending'
// Codes during a recovery probe that are a verdict on the account rather than on the network.
const PROTECTED_RETRY_STOP_CODES = ['authorization_denied', 'authorization_changed']
// A probe that neither logs in nor closes (keepalive frames keep it alive) must not hold the account forever.
const PROTECTED_PROBE_TIMEOUT_MS = 2 * 60 * 1000
// WhatsApp rejects logins from a retired Web client revision with 405, so the revision follows web.whatsapp.com
// instead of the constant baked into the installed Baileys release.
const WA_VERSION_TTL_MS = 6 * 60 * 60 * 1000
const WA_VERSION_FAILURE_BACKOFF_MS = 10 * 60 * 1000
const WA_VERSION_FORCE_COOLDOWN_MS = 60 * 1000
// Login rejections that get the widening delayed retries instead of an immediate permanent stop: a 405, and a 500
// only when Baileys raised it for a WebSocket/proxy failure. A protocol stream error 500 (bad-session) is a
// verdict on the binding and keeps the permanent stop, otherwise it would reconnect every hour forever.
const retryableLoginFailure = (code, err) => err?.httpHandshake === true || code === 405
  || (code === 500 && typeof err?.message === 'string' && err.message.startsWith('WebSocket Error'))
const compareVersions = (a, b) => { for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] - b[i]; return 0 }
const validVersion = value => Array.isArray(value) && value.length === 3 && value.every(part => Number.isSafeInteger(part) && part >= 0)
export const waWebVersionSource = dispatcher => () =>
  fetchLatestWaWebVersion({ dispatcher, signal: AbortSignal.timeout(10000) })
// Contention that clears by itself; anything else from the store at the due time is a real fault.
const isContention = err => ['lease_busy', 'account_operation_busy'].includes(err?.code)
  || (err?.code === 'ERR_SQLITE_ERROR' && [5, 6].includes(err.errcode & 0xff)) // SQLITE_BUSY / SQLITE_LOCKED
const logger = pino({ level: 'silent' }) // Upstream debug records can contain keys/bodies/QR; never enable them here.

const serializedBytes = value => Buffer.byteLength(JSON.stringify(value, BufferJSON.replacer))
// Baileys consolidates history records into one event. Measure records individually
// to avoid materializing a second copy of the entire batch as a JSON string.
function measureEvent(kind, value, maxEventBytes, maxHistoryBatchBytes) {
  if (kind !== 'messaging-history.set') {
    const bytes = serializedBytes(value)
    return { bytes, limit: maxEventBytes, threshold: 'event_bytes' }
  }
  let bytes = 0
  for (const field of HISTORY_COLLECTIONS) {
    for (const record of value[field] || []) {
      const recordBytes = serializedBytes(record)
      if (recordBytes > maxEventBytes) return { bytes: recordBytes, limit: maxEventBytes, threshold: 'history_record_bytes' }
      bytes += recordBytes
      if (bytes > maxHistoryBatchBytes) return { bytes, limit: maxHistoryBatchBytes, threshold: 'history_batch_bytes' }
    }
  }
  return { bytes, limit: maxHistoryBatchBytes, threshold: 'history_batch_bytes' }
}

// Successful QR pairing in Baileys rc14 stores me.id without setting registered.
const hasLinkedCredentials = credentials => credentials?.registered === true || Boolean(credentials?.me?.id)

export function classifyDisconnect(code) {
  if (code === DisconnectReason.loggedOut) return 'reauth_required'
  if (code === DisconnectReason.connectionReplaced) return 'blocked'
  if (code === DisconnectReason.restartRequired) return 'restart'
  // 502/504 come from a gateway or the office proxy, not from a verdict on the account.
  if ([DisconnectReason.connectionClosed, DisconnectReason.connectionLost, DisconnectReason.timedOut,
    DisconnectReason.unavailableService, 502, 504].includes(code)) return 'transient'
  return 'protected_pause'
}

export function backendAuthorizer(baseUrl, apiKey, fetcher = fetch, diagnostic = defaultDiagnostic) {
  const url = new URL(baseUrl)
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw error('invalid_ark_api_base_url', 500)
  return async uid => {
    const started = performance.now()
    let phase = 'request', httpStatus = null, failure = 'transport'
    try {
      const response = await fetcher(`${url.href.replace(/\/$/, '')}/api/whatsapp/internal/accounts/${encodeURIComponent(uid)}/authorization`,
        { headers: { Authorization: `Bearer ${apiKey}` }, signal: AbortSignal.timeout(5000), redirect: 'error' })
      phase = 'response'; httpStatus = response.status
      if (!response.ok) { failure = 'http_error'; throw error('authorization_unavailable', 503) }
      failure = 'invalid_response'
      const result = await response.json()
      const auth = result.code === 200 ? result.data : null
      phase = 'validation'; failure = 'denied'
      if (!auth?.allowed || auth.provider !== 'baileys' || !Number.isSafeInteger(auth.ark_user_id) || auth.ark_user_id < 1
        || !Number.isSafeInteger(auth.session_generation) || auth.session_generation < 1
        || !String(auth.consent_version || '')) throw error('authorization_denied', 403)
      return { ...auth, consent_version: String(auth.consent_version) }
    } catch (err) {
      diagnostic('authorization_failed', uid, { phase, http_status: httpStatus,
        failure: ['TimeoutError', 'AbortError'].includes(err.name) ? 'timeout' : failure,
        transport_code: err.cause?.code || err.code, elapsed_ms: performance.now() - started })
      throw error(err.code === 'authorization_denied' ? err.code : 'authorization_unavailable', err.code === 'authorization_denied' ? 403 : 503)
    }
  }
}

export class Manager {
  constructor(store, { authorize, socketFactory = makeWASocket, encodeQR = qrcode.toDataURL,
    authInterval = 10000, leaseTTL = 30000, maxEventBytes = 8 * 1024 ** 2, maxHistoryBatchBytes = 64 * 1024 ** 2,
    maxRetries = 5, retryBase = 1000, random = Math.random, agent, dispatcher,
    resumeBase = 5000, resumeMax = 300000, probeTimeout = PROTECTED_PROBE_TIMEOUT_MS, versionSource = null,
    diagnostic = defaultDiagnostic } = {}) {
    if (!authorize) throw error('authorizer_required', 500)
    if (authInterval > 15000 || authInterval < 20 || leaseTTL <= authInterval * 2) throw error('invalid_lease_interval', 500)
    Object.assign(this, { store, authorize, socketFactory, encodeQR, authInterval, leaseTTL,
      maxEventBytes, maxHistoryBatchBytes, maxRetries, retryBase, random, agent, dispatcher,
      resumeBase, resumeMax, probeTimeout, versionSource, diagnostic })
    // Consecutive unavailable checks tolerated while the lease is still valid; renewal stops meanwhile,
    // so the fence expires (and collection stops) no later than one lease TTL after the last success.
    this.authGrace = Math.max(0, Math.floor(leaseTTL / authInterval) - 2)
    this.projector = new Projector(store)
    this.entries = new Map()
    this.sessions = new Map()
    this.pending = new Map()
    this.resumeTimers = new Map()
    this.holder = randomUUID()
    this.closed = false
    this.waVersion = null
    this.versionFetch = null
    this.versionFailedAt = -Infinity
    this.versionForcedAt = -Infinity
    for (const account of store.accounts()) for (const session of store.entities(account.account_uid, 'bind')) {
      delete session.source_revision
      this.sessions.set(session.bind_session_uid, session)
    }
  }
  async authorized(uid, expected) {
    const auth = await this.authorize(uid)
    if (!auth?.allowed || auth.provider !== 'baileys' || !Number.isSafeInteger(auth.ark_user_id) || auth.ark_user_id < 1
      || !Number.isSafeInteger(auth.session_generation) || auth.session_generation < 1 || !String(auth.consent_version || '')) throw error('authorization_denied', 403)
    auth.consent_version = String(auth.consent_version)
    if (expected && (auth.ark_user_id !== expected.ark_user_id || auth.session_generation !== expected.session_generation
      || auth.consent_version !== String(expected.consent_version))) throw error('authorization_changed', 403)
    return auth
  }
  // One shared lookup for all accounts: cached, single-flight, and a failed lookup keeps the last good revision.
  resolveVersion({ force = false } = {}) {
    if (!this.versionSource) return Promise.resolve({ version: null, source: 'baileys_default' })
    if (this.versionFetch) return this.versionFetch
    const now = Date.now()
    const due = force ? now - this.versionForcedAt >= WA_VERSION_FORCE_COOLDOWN_MS && now - this.versionFailedAt >= WA_VERSION_FORCE_COOLDOWN_MS
      : now - this.versionFailedAt >= WA_VERSION_FAILURE_BACKOFF_MS && (!this.waVersion || now - this.waVersion.at >= WA_VERSION_TTL_MS)
    if (!due) return Promise.resolve(this.cachedVersion())
    if (force) this.versionForcedAt = now
    this.versionFetch = this.fetchVersion().finally(() => { this.versionFetch = null })
    return this.versionFetch
  }
  async fetchVersion() {
    try {
      const result = await this.versionSource()
      if (result?.isLatest === true && validVersion(result.version)) {
        // A stale CDN/edge answer must not roll the shared revision back or refresh its age.
        if (this.waVersion && compareVersions(result.version, this.waVersion.version) < 0) {
          console.warn('connector_wa_version_older_answer')
          this.versionFailedAt = Date.now()
          return this.cachedVersion()
        }
        this.waVersion = { version: [...result.version], at: Date.now() }
        return { version: this.waVersion.version, source: 'live' }
      }
      console.warn('connector_wa_version_unavailable')
    } catch (err) { console.warn(`connector_wa_version_fetch_failed:${err.code || err.name || 'unknown'}`) }
    this.versionFailedAt = Date.now()
    return this.cachedVersion()
  }
  cachedVersion() {
    return this.waVersion ? { version: this.waVersion.version, source: 'cache' } : { version: null, source: 'baileys_default' }
  }
  exclusive(uid, fn) {
    if (this.pending.has(uid)) throw error('account_operation_busy')
    const work = Promise.resolve().then(fn)
    this.pending.set(uid, work)
    return work.finally(() => this.pending.delete(uid))
  }
  async bind(request) {
    const uid = request.account_uid
    if (!/^[A-Za-z0-9_-]{1,100}$/.test(uid || '') || !Number.isSafeInteger(request.ark_user_id) || request.ark_user_id < 1
      || request.provider !== 'baileys' || !String(request.consent_version || '')) throw error('invalid_bind_request', 400)
    const bindUid = request.bind_session_uid || `bind_${randomUUID()}`
    if (!/^[A-Za-z0-9_-]{1,100}$/.test(bindUid)) throw error('invalid_bind_session_uid', 400)
    return this.exclusive(uid, async () => {
      const auth = await this.authorized(uid)
      if (auth.ark_user_id !== request.ark_user_id || auth.consent_version !== String(request.consent_version)) throw error('owner_or_consent_mismatch', 403)
      const existingSession = this.sessions.get(bindUid)
      if (existingSession) {
        if (existingSession.account_uid !== uid || existingSession.ark_user_id !== request.ark_user_id) throw error('bind_session_conflict')
        if (existingSession.session_generation !== auth.session_generation || existingSession.consent_version !== auth.consent_version) throw error('bind_session_expired')
        return this.session(bindUid)
      }
      this.cancelResume(uid)
      this.stop(uid)
      this.store.configure(uid, auth, { freshCredentials: request.fresh_credentials === true })
      const session = { bind_session_uid: bindUid, account_uid: uid, ark_user_id: request.ark_user_id,
        session_generation: auth.session_generation, consent_version: auth.consent_version,
        status: 'pending', created_at: new Date().toISOString() }
      this.sessions.set(bindUid, session)
      try { await this.start(uid, { session, freshBind: true, auth }) }
      catch (err) { session.status = 'error'; throw err }
      return this.session(bindUid)
    })
  }
  session(bindUid) {
    const session = this.sessions.get(bindUid)
    if (!session) throw error('bind_session_not_found', 404)
    const entry = this.entries.get(session.account_uid)
    const account = this.store.account(session.account_uid)
    const current = session.session_generation === account?.session_generation && session.consent_version === account?.consent_version
    const qr = current && entry?.session?.bind_session_uid === bindUid && entry.qr && entry.qr.expires > Date.now() ? entry.qr : null
    const status = !current ? 'expired' : ['active', 'paused', 'blocked', 'revoking', 'revoked', 'revoke_pending', 'reconnect_required'].includes(account?.status) ? account.status : session.status
    return { ...session, status,
      qr_code_url: qr?.url || null, expires_at: qr ? new Date(qr.expires).toISOString() : null, account: this.metadata(account) }
  }
  metadata(account) {
    if (!account) throw error('account_not_found', 404)
    const safe = { ...account, connector_status: account.connection_state, last_error: account.last_error_code || null }
    delete safe.self_jid
    delete safe.protected_retry_at_ms
    delete safe.protected_retry_count
    if (account.last_error_code === PROTECTED_RETRY_PENDING && !account.protected_retry_at_ms
      && !this.pending.has(account.account_uid) && !this.entries.get(account.account_uid)?.recoveringProtection) {
      // A restart after claiming the attempt must neither retry nor leave Ark waiting for it.
      safe.last_error = safe.last_error_code = 'protected_pause'
    }
    if (safe.self_identity?.session_generation !== account.session_generation) delete safe.self_identity
    return safe
  }
  recordSelfIdentity(entry, me) {
    const normalize = (value, domain) => {
      if (typeof value !== 'string') return null
      const id = value.replace(/:[0-9]+@/, '@').replace(/@c\.us$/, '@s.whatsapp.net')
      return (domain === 'lid' ? /^[0-9]{1,30}@lid$/ : /^[0-9]{6,15}@s\.whatsapp\.net$/).test(id) ? id : null
    }
    const identity = { session_generation: entry.lease.generation,
      pn_jid: normalize(me?.id, 'pn'), lid_jid: normalize(me?.lid, 'lid') }
    if (JSON.stringify(this.store.account(entry.uid).self_identity) !== JSON.stringify(identity)) {
      this.store.patchAccount(entry.lease, { self_identity: identity })
    }
  }
  async readable(uid) {
    const account = this.store.account(uid)
    if (!account) throw error('account_not_found', 404)
    try { await this.authorized(uid, account) }
    catch (err) {
      // A slow/unreachable Ark only fails this read; it is not evidence of withdrawn consent.
      if (err.code !== 'authorization_unavailable') this.protect(this.entries.get(uid), err.code)
      throw err
    }
    if (['paused', 'revoking', 'revoked'].includes(account.status)) throw error(account.status === 'revoked' ? 'revoked' : 'account_paused', 403)
    return account
  }
  async start(uid, { session = null, freshBind = false, auth = null, protectedLease = null } = {}) {
    if (this.closed) throw error('connector_stopping', 503)
    if (this.entries.has(uid)) return this.entries.get(uid)
    const account = this.store.account(uid)
    if (!account) throw error('account_not_found', 404)
    const allowed = auth || await this.authorized(uid, account)
    if (this.closed) throw error('connector_stopping', 503)
    if (allowed.session_generation !== account.session_generation || allowed.ark_user_id !== account.ark_user_id
      || String(allowed.consent_version) !== account.consent_version) throw error('authorization_changed', 403)
    const lease = protectedLease || this.store.acquire(uid, this.holder, this.leaseTTL)
    session ||= [...this.sessions.values()].filter(value => value.account_uid === uid && value.session_generation === account.session_generation
      && value.consent_version === account.consent_version).sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1) || null
    const entry = { uid, lease, session, freshBind, stopped: false, collecting: !protectedLease,
      recoveringProtection: Boolean(protectedLease),
      retries: 0, authFailures: 0, listeners: [], socket: null, qr: null, validating: false, epoch: 0 }
    this.entries.set(uid, entry)
    if (protectedLease) {
      // One deadline per probe; restartRequired reopens inside it rather than extending it.
      entry.probeTimer = setTimeout(() => {
        if (!entry.stopped && entry.recoveringProtection) this.protectRecovery(entry, 'recovery_timeout')
      }, this.probeTimeout)
      entry.probeTimer.unref?.()
    }
    try {
      if (!protectedLease) this.store.patchAccount(lease, { status: freshBind ? 'binding' : account.status,
        connection_state: 'connecting', sync_state: 'collecting', needs_user_action: false, last_error_code: null,
        protected_retry_at_ms: null, protected_retry_count: 0 })
      if (session) this.store.transaction(() => {
        this.store.fence(lease)
        this.store.putEntity(lease, 'bind', session.bind_session_uid, session, {}, true)
      })
      entry.heartbeat = setInterval(() => { void this.checkAuthorization(entry) }, this.authInterval)
      await this.openSocket(entry)
      return entry
    } catch (err) { this.fail(entry, err.code || 'socket_start_failed'); throw err }
  }
  async openSocket(entry) {
    if (entry.opening || entry.stopped) return
    entry.opening = true
    try {
    // The revision lookup can take seconds; do it first so the authorization recheck stays right before the socket.
    const wa = await this.resolveVersion()
    if (entry.stopped) return
    await this.authorized(entry.uid, this.store.account(entry.uid)) // Recheck immediately before every socket construction.
    if (entry.stopped) return
    this.store.renew(entry.lease)
    const credentials = this.store.authGet(entry.lease, 'creds', ['current']).current?.value
    if (!entry.freshBind && !entry.recoveringProtection && hasLinkedCredentials(credentials)) {
      await this.projector.refreshMetadata(entry.lease, () => this.authorized(entry.uid, this.store.account(entry.uid)))
    }
    if (entry.stopped) return
    // Record the revision the socket really uses, including Baileys' own default, so a 405 compares like with like.
    entry.waVersion = (wa.version || DEFAULT_CONNECTION_CONFIG.version).join('.')
    const auth = authState(this.store, entry.lease, err => this.protect(entry, err.code || 'auth_store_failed'))
    entry.auth = auth.state
    this.recordSelfIdentity(entry, auth.state.creds.me)
    const pairing = () => ({ registered: auth.state.creds.registered === true, has_identity: Boolean(auth.state.creds.me) })
    let lastPairing = pairing()
    this.diagnostic('socket_start', entry.uid, { ...lastPairing, wa_version: entry.waVersion, version_source: wa.source })
    let socket
    try {
      socket = this.socketFactory({ auth: auth.state, logger, agent: this.agent, fetchAgent: this.agent,
      options: { dispatcher: this.dispatcher },
      ...(wa.version ? { version: wa.version } : {}), markOnlineOnConnect: false, syncFullHistory: true,
      shouldSyncHistoryMessage: () => true, emitOwnEvents: true, fireInitQueries: true,
      getMessage: async () => undefined, connectTimeoutMs: 20000, defaultQueryTimeoutMs: 20000 })
    } catch (err) {
      // Provider/network errors carry arbitrary codes; classify them so recovery treats them as retryable.
      console.warn(`connector_socket_factory_failed:${err.code || 'unknown'}`)
      throw error('socket_start_failed', 503)
    }
    entry.socket = socket
    const epoch = ++entry.epoch
    // rc14 has no handler for companion_reg_refresh: the server retires the adv secret the QR
    // advertises, the phone then reports a failed link and pair-success never arrives
    // (WhiskeySockets/Baileys#2737, unmerged PR #2765). Mirror WA Web: rotate the secret,
    // persist it, and re-render the current ref. Never touch a session that already has me.
    const refreshEvent = 'CB:notification,type:companion_reg_refresh'
    const refresh = node => {
      if (entry.stopped || entry.socket !== socket) return
      this.diagnostic('companion_reg_refresh', entry.uid, pairing())
      try { this.rotatePairingSecret(entry, socket, auth, node, epoch) }
      catch (err) { this.protect(entry, err.code || 'auth_store_failed') }
    }
    // Baileys re-emits ws 'unexpected-response', and ws only fails the handshake itself when nobody listens, so a
    // proxy/gateway answering the upgrade with a plain HTTP status (500/502/504...) would hang the login forever.
    // End it with that status so the normal disconnect classification applies.
    const unexpected = (request, response) => {
      if (entry.stopped || entry.socket !== socket) return
      const statusCode = Number.isInteger(response?.statusCode) ? response.statusCode : 500
      try { request?.destroy?.() } catch { console.warn('connector_unexpected_response_abort_failed') }
      void socket.end(Object.assign(new Error(`WebSocket Error (Unexpected server response: ${statusCode})`),
        { output: { statusCode }, httpHandshake: true }))
    }
    entry.wsListeners = []
    if (socket.ws?.on && socket.ws?.off) {
      for (const [name, handler] of [[refreshEvent, refresh], ['unexpected-response', unexpected]]) {
        socket.ws.on(name, handler)
        entry.wsListeners.push({ socket: socket.ws, name, handler })
      }
    }
    const on = (name, handler) => { socket.ev.on(name, handler); entry.listeners.push([name, handler]) }
    on('creds.update', update => {
      if (entry.stopped) return
      try {
        auth.saveCreds(update)
        this.recordSelfIdentity(entry, auth.state.creds.me)
        const current = pairing()
        if (current.registered !== lastPairing.registered || current.has_identity !== lastPairing.has_identity) {
          this.diagnostic('pairing_credentials', entry.uid, current)
        }
        lastPairing = current
      } catch (err) { this.protect(entry, err.code || 'auth_store_failed') }
    })
    on('connection.update', update => { void this.connection(entry, update, epoch).catch(err => this.protect(entry, err.code || 'connection_update_failed')) })
    for (const name of INGEST_EVENTS) on(name, value => this.ingest(entry, name, value))
    } finally { entry.opening = false }
  }
  ingest(entry, kind, value) {
    if (entry.stopped || !entry.collecting) return
    let size
    try { size = measureEvent(kind, value, this.maxEventBytes, this.maxHistoryBatchBytes) }
    catch { this.protect(entry, 'invalid_event'); return }
    if (size.bytes > size.limit) {
      this.diagnostic('ingest_capacity', entry.uid, size)
      this.protect(entry, 'backpressure_gap'); return
    }
    // SQLite projection is synchronous. Commit in emission order before Baileys can
    // deliver another event, without building a second, deferred in-memory queue.
    try { this.projector.ingest(entry.lease, kind, value, randomUUID(), size.bytes) }
    catch (err) { this.protect(entry, err.code || 'event_store_failed') }
  }
  async checkAuthorization(entry) {
    if (entry.stopped || entry.validating) return
    entry.validating = true
    try {
      await this.authorized(entry.uid, this.store.account(entry.uid))
      entry.authFailures = 0
      if (!entry.stopped) this.store.renew(entry.lease)
    } catch (err) {
      const code = err.code || 'authorization_unavailable'
      // Transient: skip renewal but keep collecting inside the still-valid lease.
      if (code === 'authorization_unavailable' && ++entry.authFailures <= this.authGrace) return
      this.fail(entry, code)
    }
    finally { entry.validating = false }
  }
  async connection(entry, update, epoch = entry.epoch) {
    if (entry.stopped || epoch !== entry.epoch) return
    this.store.fence(entry.lease)
    if (update.qr) {
      if (entry.recoveringProtection) { this.protect(entry, 'reauth_required', 'reconnect_required'); return }
      // rc14 captures the adv secret once per pair-device; after a rotation its next ref would
      // re-advertise the retired secret. Always render with the current one.
      const parts = update.qr.split(',')
      if (parts.length === 5 && entry.auth?.creds.advSecretKey && !entry.auth.creds.me) parts[3] = entry.auth.creds.advSecretKey
      update = { ...update, qr: parts.join(',') }
      entry.qrRaw = update.qr
      const qrUrl = await this.encodeQR(update.qr)
      if (entry.stopped || epoch !== entry.epoch) return
      entry.qr = { url: qrUrl, expires: Date.now() + 60000 }
      clearTimeout(entry.qrTimer)
      entry.qrTimer = setTimeout(() => { entry.qr = null }, 60000)
      this.store.patchAccount(entry.lease, { status: 'binding', connection_state: 'qr_ready', needs_user_action: true })
      this.diagnostic('qr_ready', entry.uid)
    }
    if (update.connection === 'open') {
      this.clearQR(entry)
      entry.versionRetried = false
      entry.retries = 0 // Budget bounds consecutive failures, not the lifetime of a healthy session.
      this.cancelResume(entry.uid)
      const me = entry.socket.user || {}
      this.store.patchAccount(entry.lease, { status: 'active', connection_state: 'connected', sync_state: 'collecting',
        needs_user_action: false, last_error_code: null, protected_retry_at_ms: null, protected_retry_count: 0, self_jid: me.id || null,
        phone_number: phone(me.id), display_name: me.name || null })
      entry.recoveringProtection = false
      clearTimeout(entry.probeTimer)
      entry.collecting = true
      if (entry.session) entry.session.status = 'active'
      this.diagnostic('connection_open', entry.uid, { registered: entry.auth?.creds.registered, has_identity: Boolean(entry.auth?.creds.me) })
    }
    if (update.connection !== 'close') return
    const code = update.lastDisconnect?.error?.output?.statusCode || update.lastDisconnect?.error?.statusCode
    const disconnectError = update.lastDisconnect?.error
    // An HTTP status on the WebSocket upgrade comes from a proxy/gateway, never from WhatsApp's session protocol:
    // a 401 there must not be read as loggedOut (which wipes valid credentials), nor a 440 as replaced.
    const classification = disconnectError?.httpHandshake === true
      ? ([408, 429, 502, 503, 504].includes(code) ? 'transient' : 'protected_pause') : classifyDisconnect(code)
    this.diagnostic('connection_closed', entry.uid, { status_code: code, classification,
      registered: entry.auth?.creds.registered, has_identity: Boolean(entry.auth?.creds.me) })
    this.detachSocket(entry)
    this.clearQR(entry)
    // A revision refresh only answers WhatsApp's own login rejection, not an HTTP 405 from a proxy.
    if (code === 405 && disconnectError?.httpHandshake !== true && !entry.versionRetried
      && await this.retryWithNewerVersion(entry)) return
    if (['reauth_required', 'blocked', 'protected_pause'].includes(classification)) {
      if (classification === 'reauth_required') this.store.clearAuth(entry.lease)
      if (entry.recoveringProtection && retryableLoginFailure(code, disconnectError)) { this.protectRecovery(entry, classification); return }
      const shouldRetry = retryableLoginFailure(code, disconnectError) && !entry.recoveringProtection && hasLinkedCredentials(entry.auth?.creds)
        && this.store.account(entry.uid).status === 'active'
      this.protect(entry, classification, classification === 'reauth_required' ? 'reconnect_required' : 'paused',
        shouldRetry ? Date.now() + PROTECTED_RETRY_DELAYS_MS[0] : null, 0)
      return
    }
    // A recovery probe is not a reconnect loop: a dropped probe waits for the next scheduled attempt.
    // restartRequired is part of a normal login and reopens immediately below.
    if (entry.recoveringProtection && classification !== 'restart') { this.protectRecovery(entry, 'protected_pause'); return }
    if (++entry.retries > this.maxRetries) { this.fail(entry, 'reconnect_exhausted'); return }
    // Ark keeps polling a recovering account only while it reports the pending code.
    // A recovering account keeps its protected_pause/pending state so Ark keeps polling and a crash
    // mid-probe still finds the booked next attempt in restore().
    this.store.patchAccount(entry.lease, entry.recoveringProtection ? { sync_state: 'idle' }
      : { connection_state: 'reconnecting', sync_state: 'idle', last_error_code: classification })
    const delay = classification === 'restart' ? 100 : Math.min(30000, this.retryBase * 2 ** (entry.retries - 1)) * (0.75 + this.random() * 0.5)
    entry.retryTimer = setTimeout(() => {
      if (!entry.stopped) void this.openSocket(entry).catch(err => this.fail(entry, err.code || 'socket_start_failed'))
    }, delay)
  }
  clearQR(entry) { entry.qr = null; entry.qrRaw = null; clearTimeout(entry.qrTimer) }
  // A 405 right after login usually means this client revision was retired. Reconnect once at once, but only
  // when a newer revision is actually known; an unchanged revision points elsewhere (e.g. egress IP) and keeps
  // the protective stop instead of hammering WhatsApp.
  async retryWithNewerVersion(entry) {
    const previous = entry.waVersion
    const wa = await this.resolveVersion({ force: true })
    if (entry.stopped || this.entries.get(entry.uid) !== entry) return true
    // Only a strictly newer revision justifies an immediate reconnect; equal or older points elsewhere.
    if (!wa.version || compareVersions(wa.version, previous.split('.').map(Number)) <= 0) return false
    const next = wa.version.join('.')
    entry.versionRetried = true
    this.diagnostic('wa_version_refresh', entry.uid, { wa_version: next, version_source: wa.source })
    if (!entry.recoveringProtection) this.store.patchAccount(entry.lease, { connection_state: 'reconnecting', sync_state: 'idle' })
    entry.retryTimer = setTimeout(() => {
      if (!entry.stopped) void this.openSocket(entry).catch(err => this.fail(entry, err.code || 'socket_start_failed'))
    }, 100)
    return true
  }
  rotatePairingSecret(entry, socket, auth, node, epoch) {
    const creds = auth.state.creds
    if (creds.me || creds.registered) return
    const children = Array.isArray(node?.content) ? node.content : []
    if (!children.some(child => ['companion_reg_refresh', 'pair-device-rotate-qr'].includes(child?.tag))) return
    auth.saveCreds({ advSecretKey: randomBytes(32).toString('base64') })
    // Re-render the ref already on screen; connection() substitutes the new secret and the
    // upstream ref timer is left alone so no server-allotted ref is consumed.
    if (typeof entry.qrRaw !== 'string' || entry.socket !== socket) return
    void this.connection(entry, { qr: entry.qrRaw }, epoch).catch(err => this.protect(entry, err.code || 'connection_update_failed'))
  }
  detachSocket(entry, close = true) {
    const socket = entry.socket
    if (!socket) return
    for (const listener of entry.wsListeners || []) listener.socket.off(listener.name, listener.handler)
    entry.wsListeners = []
    entry.epoch++
    for (const [name, handler] of entry.listeners) socket.ev.off(name, handler)
    entry.listeners = []
    if (close) { try { socket.end(new Error('connector_controlled_close')) } catch { console.warn('connector_socket_close_failed') } }
    entry.socket = null
  }
  stop(uid, { preserveSocket = false } = {}) {
    const entry = this.entries.get(uid)
    if (!entry) return null
    entry.collecting = false; entry.stopped = true
    clearInterval(entry.heartbeat); clearTimeout(entry.retryTimer); clearTimeout(entry.probeTimer); this.clearQR(entry)
    this.detachSocket(entry, !preserveSocket)
    this.entries.delete(uid)
    if (!preserveSocket) this.store.release(entry.lease)
    return entry
  }
  protect(entry, code, status = 'paused', retryAt = null, retryCount = 0) {
    if (!entry || entry.stopped) return
    this.diagnostic('protected_pause', entry.uid, { reason: code })
    let saved
    try {
      const account = this.store.fence(entry.lease)
      saved = this.store.patchAccount(entry.lease, { status, connection_state: code === 'reauth_required' ? 'reauth_required' : 'protected_pause',
        sync_state: 'paused', last_error_code: retryAt === null ? code : PROTECTED_RETRY_PENDING,
        protected_retry_at_ms: retryAt, ...(retryAt === null ? {} : { protected_retry_count: retryCount }),
        needs_user_action: true, coverage: { ...account.coverage, gap_reason: code } })
    } catch (err) { console.warn(`connector_protection_failed:${err.code || 'store_error'}`) }
    const recovering = entry.recoveringProtection
    // stop() unregisters the entry before releasing the lease; a locked store failing the release must not skip
    // the scheduling below (the lease then simply expires).
    try { this.stop(entry.uid) } catch (err) { console.warn(`connector_protection_release_failed:${err.code || 'store_error'}`) }
    if (saved && retryAt !== null) this.scheduleResume(entry.uid, retryAt)
    // A recovery probe's outcome could not be written: the attempt already booked its successor on disk, so run
    // that one. It re-verifies everything and records a final outcome (QR, bad-session...) through the normal path,
    // and a manual resume/pause/revoke meanwhile changes the state so the booked attempt no longer matches.
    else if (!saved && recovering) this.keepBookedRetry(entry.uid)
  }
  keepBookedRetry(uid, attempt = 1) {
    if (this.closed) return
    let booked = null
    try { booked = this.protectedRetryAt(this.store.account(uid)) }
    catch (err) {
      console.warn(`connector_protection_readback_failed:${err.code || 'store_error'}`)
      if (attempt < 8) {
        const timer = setTimeout(() => this.keepBookedRetry(uid, attempt + 1), Math.min(this.resumeMax, this.resumeBase * 2 ** (attempt - 1)))
        timer.unref?.()
      }
      return
    }
    if (booked !== null && !this.entries.has(uid)) this.scheduleResume(uid, booked)
  }
  // A failed recovery attempt schedules the next one until the attempts run out.
  protectRecovery(entry, code) {
    const count = this.store.account(entry.uid)?.protected_retry_count || 0
    const retryAt = count < PROTECTED_RETRY_DELAYS_MS.length ? Date.now() + PROTECTED_RETRY_DELAYS_MS[count] : null
    this.protect(entry, code, 'paused', retryAt, count)
  }
  protectOffline(uid, code) {
    if (!this.store.account(uid)) return
    let lease
    try {
      lease = this.store.acquire(uid, this.holder, this.leaseTTL)
      const account = this.store.account(uid)
      this.store.patchAccount(lease, { status: 'paused', connection_state: 'protected_pause', sync_state: 'paused',
        last_error_code: code, protected_retry_at_ms: null, needs_user_action: true, coverage: { ...account.coverage, gap_reason: code } })
    } catch (err) { console.warn(`connector_offline_protection_failed:${err.code || 'store_error'}`) }
    finally { if (lease) this.store.release(lease) }
  }
  // Transient failures (Ark unreachable, network flapping) keep status/consent untouched so Ark does not
  // read them back as a withdrawal; collection stops and a bounded backoff restart is scheduled.
  fail(entry, code) {
    const transient = ['authorization_unavailable', 'reconnect_exhausted'].includes(code)
    if (!entry.recoveringProtection && transient) this.suspend(entry, code)
    else if (entry.recoveringProtection && (transient || code === 'socket_start_failed')) this.protectRecovery(entry, code)
    else this.protect(entry, code)
  }
  suspend(entry, code) {
    if (!entry || entry.stopped) return
    this.diagnostic('collection_wait', entry.uid, { reason: code })
    try {
      const account = this.store.fence(entry.lease)
      this.store.patchAccount(entry.lease, { connection_state: 'authorization_wait', sync_state: 'idle',
        last_error_code: code, needs_user_action: false, coverage: { ...account.coverage, gap_reason: code } })
    } catch (err) { console.warn(`connector_wait_failed:${err.code || 'store_error'}`) }
    this.stop(entry.uid)
    this.scheduleResume(entry.uid)
  }
  waitOffline(uid, code) {
    let lease
    try {
      lease = this.store.acquire(uid, this.holder, this.leaseTTL)
      const account = this.store.account(uid)
      this.store.patchAccount(lease, { connection_state: 'authorization_wait', sync_state: 'idle',
        last_error_code: code, needs_user_action: false, coverage: { ...account.coverage, gap_reason: code } })
    } catch (err) { console.warn(`connector_offline_wait_failed:${err.code || 'store_error'}`) }
    finally { if (lease) this.store.release(lease) }
    this.scheduleResume(uid)
  }
  scheduleResume(uid, protectedRetryAt = null, minimumDelay = 0) {
    if (this.closed) return
    const previous = this.resumeTimers.get(uid)
    clearTimeout(previous?.timer)
    const attempt = (previous?.attempt || 0) + 1
    const delay = protectedRetryAt === null
      ? Math.min(this.resumeMax, this.resumeBase * 2 ** (attempt - 1)) * (0.75 + this.random() * 0.5)
      : Math.max(minimumDelay, protectedRetryAt - Date.now())
    const state = { attempt, protectedRetryAt }
    state.timer = setTimeout(() => { void this.resume(uid, state) }, delay)
    state.timer.unref?.()
    this.resumeTimers.set(uid, state)
  }
  cancelResume(uid) {
    clearTimeout(this.resumeTimers.get(uid)?.timer)
    this.resumeTimers.delete(uid)
  }
  async resume(uid, state) {
    if (this.closed || this.resumeTimers.get(uid) !== state) return
    if (state.protectedRetryAt !== null) {
      try {
        await this.exclusive(uid, () => this.retryProtected(uid, state.protectedRetryAt))
      } catch (err) {
        if (this.resumeTimers.get(uid) !== state) return
        console.warn(`connector_protected_retry_failed:${err.code || 'start_failed'}`)
        // Lease contention or a locked SQLite file before the attempt was claimed: keep the booked
        // time and back off, so Ark never polls a pending account that has no timer behind it.
        if (isContention(err) && !this.closed) {
          let pending = state.protectedRetryAt
          try { pending = this.protectedRetryAt(this.store.account(uid)) }
          catch (readErr) { console.warn(`connector_protected_retry_readback_failed:${readErr.code || 'store_error'}`) }
          if (pending !== null) {
            this.scheduleResume(uid, pending, Math.min(this.resumeMax, this.resumeBase * 2 ** (state.attempt - 1)))
            return
          }
        } else if (!this.closed) this.settleProtectedRetry(uid, state.protectedRetryAt)
      }
      if (this.resumeTimers.get(uid) === state) this.cancelResume(uid)
      return
    }
    const account = this.store.account(uid)
    // Only accounts still owned by an active consent are resumed; explicit pause/revoke/denial win.
    if (!account || !['active', 'binding'].includes(account.status) || this.entries.has(uid)) { this.cancelResume(uid); return }
    try {
      await this.exclusive(uid, () => this.start(uid))
    } catch (err) {
      if (this.resumeTimers.get(uid) !== state) return // start()'s own failure path already rescheduled.
      if (['authorization_unavailable', 'lease_busy', 'account_operation_busy', 'reconnect_exhausted'].includes(err.code)) {
        this.scheduleResume(uid)
        return
      }
      this.cancelResume(uid)
      if (!this.entries.has(uid)) this.protectOffline(uid, err.code || 'start_failed')
    }
  }
  // A non-transient fault at the due time ends the retries with an explicit code, so Ark stops waiting.
  settleProtectedRetry(uid, retryAt) {
    try {
      if (this.entries.has(uid) || this.protectedRetryAt(this.store.account(uid)) !== retryAt) return
      this.protectOffline(uid, 'protected_retry_failed')
    } catch (err) { console.warn(`connector_protected_retry_settle_failed:${err.code || 'store_error'}`) }
  }
  protectedRetryAt(account) {
    return account?.status === 'paused' && account.connection_state === 'protected_pause'
      && account.last_error_code === PROTECTED_RETRY_PENDING && Number.isSafeInteger(account.protected_retry_at_ms)
      ? account.protected_retry_at_ms : null
  }
  async retryProtected(uid, retryAt) {
    if (this.closed || this.entries.has(uid) || this.protectedRetryAt(this.store.account(uid)) !== retryAt) return
    const lease = this.store.acquire(uid, this.holder, this.leaseTTL)
    try {
      const account = this.store.fence(lease)
      if (this.protectedRetryAt(account) !== retryAt) return
      // Claim this attempt and book the next one in the same write, so a crash or shutdown mid-attempt
      // leaves restore() a due time instead of silently ending the retries.
      const count = (account.protected_retry_count || 0) + 1
      const next = count < PROTECTED_RETRY_DELAYS_MS.length ? Date.now() + PROTECTED_RETRY_DELAYS_MS[count] : null
      this.store.patchAccount(lease, { protected_retry_at_ms: next, protected_retry_count: count })
      try {
        const auth = await this.authorized(uid, account)
        if (this.closed) return
        const credentials = this.store.authGet(lease, 'creds', ['current']).current?.value
        if (!hasLinkedCredentials(credentials)) {
          this.store.patchAccount(lease, { status: 'reconnect_required', connection_state: 'reauth_required',
            last_error_code: 'rebind_required', protected_retry_at_ms: null })
          return
        }
        await this.start(uid, { auth, protectedLease: lease })
      } catch (err) {
        // Failures inside start() already recorded their outcome through protect(); only failures before
        // an entry existed leave the booked state untouched and are settled here.
        const current = this.store.account(uid)
        const unsettled = current?.status === 'paused' && current.last_error_code === PROTECTED_RETRY_PENDING
          && current.protected_retry_count === count && (current.protected_retry_at_ms ?? null) === next
        if (this.closed || this.entries.has(uid) || !unsettled) throw err
        if (PROTECTED_RETRY_STOP_CODES.includes(err.code)) {
          this.store.patchAccount(lease, { last_error_code: err.code, protected_retry_at_ms: null, needs_user_action: true })
        } else if (next !== null) {
          this.scheduleResume(uid, next)
        } else {
          this.store.patchAccount(lease, { last_error_code: 'protected_pause', needs_user_action: true })
        }
        throw err
      }
    } finally {
      if (this.entries.get(uid)?.lease !== lease) {
        // shutdown() may close the store while Ark answers; the lease then expires on its own TTL.
        try { this.store.release(lease) }
        catch (err) { console.warn(`connector_protected_retry_release_failed:${err.code || 'store_error'}`) }
      }
    }
  }
  async pause(uid) {
    return this.exclusive(uid, async () => {
      this.cancelResume(uid)
      const entry = this.entries.get(uid)
      if (entry) this.protect(entry, 'collection_paused')
      else {
        const lease = this.store.acquire(uid, this.holder, this.leaseTTL)
        try { this.store.patchAccount(lease, { status: 'paused', sync_state: 'paused', connection_state: 'paused',
          last_error_code: 'collection_paused', protected_retry_at_ms: null }) }
        finally { this.store.release(lease) }
      }
      return this.metadata(this.store.account(uid))
    })
  }
  async reauthorize(uid) {
    return this.exclusive(uid, async () => {
      this.cancelResume(uid)
      this.stop(uid)
      let auth
      try { auth = await this.authorized(uid) }
      catch (err) {
        if (err.code === 'authorization_unavailable') this.waitOffline(uid, err.code)
        else this.protectOffline(uid, err.code || 'authorization_unavailable')
        throw err
      }
      this.store.configure(uid, auth)
      const lease = this.store.acquire(uid, this.holder, this.leaseTTL)
      try {
        const credentials = this.store.authGet(lease, 'creds', ['current']).current?.value
        if (!hasLinkedCredentials(credentials)) {
          this.store.patchAccount(lease, { status: 'reconnect_required', connection_state: 'reauth_required',
            sync_state: 'paused', needs_user_action: true, last_error_code: 'rebind_required' })
          return this.metadata(this.store.account(uid))
        }
        this.store.patchAccount(lease, { status: 'active', connection_state: 'reconnecting', sync_state: 'idle',
          needs_user_action: false, last_error_code: null, protected_retry_at_ms: null })
        this.store.republish(lease)
      } catch (err) {
        const account = this.store.account(uid)
        this.store.patchAccount(lease, { status: 'paused', connection_state: 'protected_pause', sync_state: 'paused',
          last_error_code: err.code || 'reauthorize_failed', needs_user_action: true,
          coverage: { ...account.coverage, gap_reason: err.code || 'reauthorize_failed' } })
        throw err
      } finally { this.store.release(lease) }
      await this.start(uid, { auth })
      return this.metadata(this.store.account(uid))
    })
  }
  async revoke(uid) {
    return this.exclusive(uid, async () => {
      this.cancelResume(uid)
      const current = this.store.account(uid)
      if (!current) throw error('account_not_found', 404)
      if (current.status === 'revoked') return this.metadata(current)
      const entry = this.entries.get(uid)
      const socket = entry?.socket
      const lease = entry?.lease || this.store.acquire(uid, this.holder, this.leaseTTL)
      // Stop business collection and auth polling before controlled linked-device logout.
      if (entry) this.stop(uid, { preserveSocket: true })
      let logoutState = 'not_attempted_offline'
      try {
        this.store.patchAccount(lease, { status: 'revoking', sync_state: 'paused', connection_state: 'revoking', revoke_state: 'pending' })
        if (socket) {
          let timeout
          const hasIdentity = Boolean(socket.authState?.creds?.me?.id || entry?.auth?.creds?.me?.id)
          try {
            await Promise.race([socket.logout(), new Promise((resolve, reject) => {
              timeout = setTimeout(() => reject(error('logout_timeout')), 10000)
            })]); logoutState = hasIdentity ? 'request_sent' : 'not_sent_no_identity'
          } catch { logoutState = 'request_uncertain' }
          finally { clearTimeout(timeout); try { socket.end(new Error('connector_revoked')) } catch { console.warn('connector_socket_close_failed') } }
        }
        this.store.clearAuth(lease)
        // rc14 logout() resolves after a socket write; it has no peer ACK and may send nothing without me.id.
        this.store.patchAccount(lease, { status: 'paused', connection_state: 'logout_unconfirmed',
          revoke_state: 'remote_unconfirmed', logout_state: logoutState, local_credentials_cleared: true,
          last_error_code: 'remote_logout_unconfirmed', needs_user_action: true })
        return this.metadata(this.store.account(uid))
      } finally { this.store.release(lease) }
    })
  }
  async restore() {
    for (const account of this.store.accounts()) {
      const protectedRetryAt = this.protectedRetryAt(account)
      if (protectedRetryAt !== null) { this.scheduleResume(account.account_uid, protectedRetryAt); continue }
      if (!['active', 'binding'].includes(account.status)) continue
      try {
        const entry = await this.start(account.account_uid)
        if (entry.stopped || this.closed) continue
        const current = this.store.fence(entry.lease)
        this.store.patchAccount(entry.lease, { coverage: { ...current.coverage,
          gap_reason: current.coverage?.gap_reason || 'connector_restart_gap' } })
      }
      catch (err) {
        if (this.closed || !['active', 'binding'].includes(this.store.account(account.account_uid)?.status)) continue
        if (err.code === 'authorization_unavailable') this.waitOffline(account.account_uid, err.code)
        else if (err.code !== 'lease_busy') this.protectOffline(account.account_uid, err.code || 'start_failed')
        console.warn(`connector_restore_failed:${err.code || 'start_failed'}`)
      }
    }
  }
  shutdown() {
    this.closed = true
    for (const uid of [...this.resumeTimers.keys()]) this.cancelResume(uid)
    for (const uid of [...this.entries.keys()]) this.stop(uid)
  }
}
