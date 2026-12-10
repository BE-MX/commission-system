import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getPrintJob, getPrintJobs, getPrinterStatus, retryPrintJob } from '@/api/qrInventory'
import { parseApiDateTime } from '@/utils/datetime'
import { PROBLEM_STATUSES, TERMINAL_STATUSES, printerCopy, printProblemCopy } from './printJobCopy.js'

const FAST_POLL_MS = 800
const FAST_WINDOW_MS = 30_000
const SLOW_POLL_MS = 5_000
const PRINTER_POLL_MS = 10_000
const RECENT_PROBLEM_MS = 2 * 60 * 60 * 1000
const DISMISS_KEY = 'ark_qr_print_dismissed_v1'

function loadDismissed() {
  try { return new Set(JSON.parse(sessionStorage.getItem(DISMISS_KEY) || '[]')) } catch { return new Set() }
}

/**
 * Follows label print jobs after they are queued and keeps the warehouse printer status fresh.
 * The station never shows a print preview: the warehouse PC agent prints, this only reports.
 * `onSettled(entry)` lets the caller update its own feedback when a tracked job finishes.
 */
export function usePrintJobs({ warehouseId, onSettled }) {
  const printer = ref({ state: 'unknown', ready: false, agents: [] })
  const jobs = ref(new Map()) // id -> { job, label, trackedAt, heroSeq }
  const dismissed = ref(loadDismissed())
  const retrying = ref(new Set())
  let jobTimer = null
  let printerTimer = null
  let alive = true

  const printerInfo = computed(() => printerCopy(printer.value.state))

  const problems = computed(() => [...jobs.value.values()]
    .filter(entry => PROBLEM_STATUSES.has(entry.job.status) && !dismissed.value.has(entry.job.id))
    .sort((a, b) => b.job.id - a.job.id))

  const problemNotice = computed(() => printProblemCopy(problems.value.map(entry => entry.job)))

  function upsert(job, extra = {}) {
    const next = new Map(jobs.value)
    const prev = next.get(job.id)
    next.set(job.id, { ...prev, ...extra, job, trackedAt: prev?.trackedAt ?? extra.trackedAt ?? Date.now() })
    jobs.value = next
    return next.get(job.id)
  }

  async function refreshPrinter() {
    if (!warehouseId.value) return
    try {
      const res = await getPrinterStatus(warehouseId.value)
      if (alive) printer.value = res.data || printer.value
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

  function activeEntries() {
    return [...jobs.value.values()].filter(entry => !TERMINAL_STATUSES.has(entry.job.status))
  }

  function scheduleJobs() {
    clearTimeout(jobTimer)
    const active = activeEntries()
    if (!active.length || !alive) return
    const fast = active.some(entry => Date.now() - entry.trackedAt < FAST_WINDOW_MS)
    jobTimer = setTimeout(pollJobs, fast ? FAST_POLL_MS : SLOW_POLL_MS)
  }

  async function pollJobs() {
    const active = activeEntries()
    await Promise.all(active.map(async entry => {
      try {
        const res = await getPrintJob(entry.job.id)
        const job = res.data
        if (!job || !alive) return
        const wasActive = !TERMINAL_STATUSES.has(entry.job.status)
        const updated = upsert(job)
        if (wasActive && TERMINAL_STATUSES.has(job.status)) {
          if (job.status !== 'printed') refreshPrinter()
          onSettled?.(updated)
        }
      } catch {
        // Keep polling; a temporary network blip must not drop the job from view.
      }
    }))
    scheduleJobs()
  }

  /** Start following a job returned by a print command. Returns the printer state at that moment. */
  function track(job, { heroSeq = null, followup = '' } = {}) {
    if (!job?.id) return printer.value
    upsert(job, { heroSeq, followup, trackedAt: Date.now() })
    scheduleJobs()
    return printer.value
  }

  async function retry(jobId) {
    if (retrying.value.has(jobId)) return
    retrying.value = new Set([...retrying.value, jobId])
    try {
      const res = await retryPrintJob(jobId)
      upsert(res.data, { trackedAt: Date.now() })
      scheduleJobs()
      return { ok: true }
    } catch (err) {
      return { ok: false, message: err?.response?.data?.detail || err?.message || '重打失败，请稍后再试' }
    } finally {
      const next = new Set(retrying.value)
      next.delete(jobId)
      retrying.value = next
    }
  }

  async function retryAll() {
    const results = await Promise.all(problems.value.map(entry => retry(entry.job.id)))
    return results.find(r => r && !r.ok) || { ok: true }
  }

  function dismissAll() {
    const next = new Set(dismissed.value)
    for (const entry of problems.value) next.add(entry.job.id)
    dismissed.value = next
    try { sessionStorage.setItem(DISMISS_KEY, JSON.stringify([...next].slice(-200))) } catch { /* private mode */ }
  }

  // Pick up jobs from before a page reload (or another station on the same warehouse).
  async function loadRecent() {
    if (!warehouseId.value) return
    try {
      const res = await getPrintJobs({ warehouse_id: warehouseId.value, limit: 20 })
      const cutoff = Date.now() - RECENT_PROBLEM_MS
      for (const job of res.data || []) {
        const created = parseApiDateTime(job.created_at)?.getTime() ?? 0
        if (created < cutoff) continue
        if (PROBLEM_STATUSES.has(job.status) || !TERMINAL_STATUSES.has(job.status)) upsert(job)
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
    jobs.value = new Map()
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

  return { printer, printerInfo, problems, problemNotice, retrying, track, retry, retryAll, dismissAll, refreshPrinter }
}
