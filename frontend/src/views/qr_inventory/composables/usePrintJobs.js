import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getPrintJob, getPrintJobs, getPrinterStatus, retryPrintJob } from '@/api/qrInventory'
import { parseApiDateTime } from '@/utils/datetime'
import { FINAL_STATUSES, PROBLEM_STATUSES, printerCopy, printProblemCopy } from './printJobCopy.js'

const FAST_POLL_MS = 800
const FAST_WINDOW_MS = 30_000
const SLOW_POLL_MS = 5_000
const UNCERTAIN_WATCH_MS = 15 * 60 * 1000
const PRINTER_POLL_MS = 10_000
const RECENT_PROBLEM_MS = 2 * 60 * 60 * 1000
const DISMISS_KEY = 'ark_qr_print_dismissed_v1'

function loadDismissed() {
  try { return new Set(JSON.parse(sessionStorage.getItem(DISMISS_KEY) || '[]')) } catch { return new Set() }
}

/**
 * Follows label print jobs after they are queued and keeps the warehouse printer status fresh.
 * The station never shows a print preview: the warehouse PC agent prints, this only reports.
 * `onSettled(entry)` fires once per new outcome (printed / failed / expired / uncertain) of a job
 * this page started, so the caller can update its own feedback.
 * Responses that arrive after the warehouse changed are dropped.
 */
export function usePrintJobs({ warehouseId, onSettled }) {
  const printer = ref({ state: 'unknown', ready: false, agents: [] })
  const jobs = ref(new Map()) // id -> { job, trackedAt, heroSeq, followup, announced }
  const dismissed = ref(loadDismissed())
  const retrying = ref(new Set())
  const retryError = ref('')
  let jobTimer = null
  let printerTimer = null
  let alive = true

  const printerInfo = computed(() => printerCopy(printer.value.state))

  const problems = computed(() => [...jobs.value.values()]
    .filter(entry => PROBLEM_STATUSES.has(entry.job.status) && !dismissed.value.has(entry.job.id))
    .sort((a, b) => b.job.id - a.job.id))

  const problemNotice = computed(() => printProblemCopy(problems.value.map(entry => entry.job)))

  const sameWarehouse = wh => alive && wh === warehouseId.value

  function upsert(job, extra = {}) {
    if (!job || job.warehouse_id !== warehouseId.value) return null
    const next = new Map(jobs.value)
    const prev = next.get(job.id)
    next.set(job.id, { ...prev, ...extra, job, trackedAt: extra.trackedAt ?? prev?.trackedAt ?? Date.now() })
    jobs.value = next
    return next.get(job.id)
  }

  async function refreshPrinter() {
    const wh = warehouseId.value
    if (!wh) return
    try {
      const res = await getPrinterStatus(wh)
      if (sameWarehouse(wh) && res.data) printer.value = res.data
    } catch {
      // Status is advisory; a failed refresh keeps the last known state.
    }
  }

  function schedulePrinter() {
    clearTimeout(printerTimer)
    printerTimer = setTimeout(async () => {
      if (document.visibilityState === 'visible') await refreshPrinter()
      if (alive) schedulePrinter()
    }, PRINTER_POLL_MS)
  }

  // Uncertain jobs are still watched for a while: a late success report clears the warning.
  function watched(entry) {
    if (FINAL_STATUSES.has(entry.job.status)) return false
    if (entry.job.status === 'uncertain') return Date.now() - entry.trackedAt < UNCERTAIN_WATCH_MS
    return true
  }

  function scheduleJobs() {
    clearTimeout(jobTimer)
    if (!alive) return
    const active = [...jobs.value.values()].filter(watched)
    if (!active.length) return
    const fast = active.some(entry => entry.job.status !== 'uncertain' && Date.now() - entry.trackedAt < FAST_WINDOW_MS)
    jobTimer = setTimeout(pollJobs, fast ? FAST_POLL_MS : SLOW_POLL_MS)
  }

  function settle(entry) {
    if (!entry || !PROBLEM_STATUSES.has(entry.job.status) && entry.job.status !== 'printed') return
    if (entry.announced === entry.job.status) return
    upsert(entry.job, { announced: entry.job.status })
    if (entry.job.status !== 'printed') refreshPrinter()
    if (entry.heroSeq != null) onSettled?.(entry)
  }

  async function pollJobs() {
    const wh = warehouseId.value
    const active = [...jobs.value.values()].filter(watched)
    await Promise.all(active.map(async entry => {
      try {
        const res = await getPrintJob(entry.job.id)
        if (!sameWarehouse(wh)) return
        settle(upsert(res.data))
      } catch {
        // Keep polling; a temporary network blip must not drop the job from view.
      }
    }))
    if (sameWarehouse(wh)) scheduleJobs()
  }

  /** Start following a job returned by a print command. */
  function track(job, { heroSeq = null, followup = '' } = {}) {
    if (!job?.id) return
    upsert(job, { heroSeq, followup, trackedAt: Date.now(), announced: null })
    scheduleJobs()
  }

  async function retry(entry) {
    const job = entry.job
    if (retrying.value.has(job.id)) return { ok: true }
    const wh = warehouseId.value
    retrying.value = new Set([...retrying.value, job.id])
    try {
      const res = await retryPrintJob(job.id, {
        expected_status: job.status,
        expected_attempt: job.attempt_count || 0,
      })
      if (sameWarehouse(wh)) upsert(res.data, { trackedAt: Date.now(), heroSeq: null, announced: null })
      return { ok: true }
    } catch (err) {
      // The job moved on (e.g. a late success arrived): show its real state instead of retrying blindly.
      try {
        const fresh = await getPrintJob(job.id)
        if (sameWarehouse(wh)) upsert(fresh.data, { trackedAt: Date.now() })
      } catch { /* keep the old row */ }
      return { ok: false, message: err?.response?.data?.detail || err?.message || '重打失败，请稍后再试' }
    } finally {
      const next = new Set(retrying.value)
      next.delete(job.id)
      retrying.value = next
      scheduleJobs()
    }
  }

  async function retryAll() {
    retryError.value = ''
    const results = await Promise.all(problems.value.map(entry => retry(entry)))
    const failed = results.find(r => r && !r.ok)
    if (failed) retryError.value = failed.message
    return failed || { ok: true }
  }

  function dismissAll() {
    retryError.value = ''
    const next = new Set(dismissed.value)
    for (const entry of problems.value) next.add(entry.job.id)
    dismissed.value = next
    try { sessionStorage.setItem(DISMISS_KEY, JSON.stringify([...next].slice(-200))) } catch { /* private mode */ }
  }

  // Pick up jobs from before a page reload (or another station on the same warehouse).
  async function loadRecent() {
    const wh = warehouseId.value
    if (!wh) return
    try {
      const res = await getPrintJobs({ warehouse_id: wh, limit: 20 })
      if (!sameWarehouse(wh)) return
      const cutoff = Date.now() - RECENT_PROBLEM_MS
      for (const job of res.data || []) {
        const created = parseApiDateTime(job.created_at)?.getTime() ?? 0
        if (created < cutoff || jobs.value.has(job.id)) continue
        if (!FINAL_STATUSES.has(job.status) || PROBLEM_STATUSES.has(job.status)) upsert({ ...job, warehouse_id: wh })
      }
      scheduleJobs()
    } catch {
      // Not critical: new jobs are still tracked.
    }
  }

  function onVisible() {
    if (document.visibilityState === 'visible') refreshPrinter()
  }

  watch(warehouseId, () => {
    clearTimeout(jobTimer)
    jobs.value = new Map()
    retryError.value = ''
    printer.value = { state: 'unknown', ready: false, agents: [] }
    refreshPrinter()
    loadRecent()
  })

  onMounted(() => {
    refreshPrinter()
    loadRecent()
    schedulePrinter()
    document.addEventListener('visibilitychange', onVisible)
  })
  onBeforeUnmount(() => {
    alive = false
    clearTimeout(jobTimer)
    clearTimeout(printerTimer)
    document.removeEventListener('visibilitychange', onVisible)
  })

  return {
    printer, printerInfo, problems, problemNotice, retrying, retryError,
    track, retryAll, dismissAll, refreshPrinter,
  }
}
