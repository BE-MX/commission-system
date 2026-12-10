// Pure wording for label printing, shared by the scanner station and the admin print log.
// Every message says what happened and what to do next.

// Final: nothing will change without a person. Uncertain is not final: a late report may still arrive.
export const FINAL_STATUSES = new Set(['printed', 'failed', 'expired'])
export const PROBLEM_STATUSES = new Set(['failed', 'expired', 'uncertain'])
export const RETRYABLE_STATUSES = new Set(['printed', 'failed', 'expired', 'uncertain'])

const PRINTER_COPY = {
  ready: { tone: 'ok', short: '打印机就绪', detail: '点打印后，标签会直接从仓库打印机出纸' },
  printer_offline: { tone: 'warn', short: '打印机离线', detail: '打印电脑在线，但打印机没有就绪：检查打印机电源、USB 线和标签纸' },
  agent_offline: { tone: 'warn', short: '打印电脑离线', detail: '连接打印机的电脑没开机或打印程序没运行：打开那台电脑即可，打印程序会随开机自动运行' },
  not_installed: { tone: 'warn', short: '未连接打印机', detail: '这个仓库还没有装打印程序：在连接打印机的电脑上运行 install.bat' },
  unknown: { tone: 'idle', short: '检查打印机…', detail: '正在确认打印机状态' },
}

export function printerCopy(state) {
  return PRINTER_COPY[state] || PRINTER_COPY.unknown
}

export const JOB_STATUS_TEXT = {
  queued: '排队中',
  printing: '打印中',
  printed: '已交给打印机',
  failed: '失败',
  expired: '已过期未打印',
  uncertain: '结果未知',
}

export function jobStatusText(status) {
  return JOB_STATUS_TEXT[status] || status || '—'
}

export function jobStatusTone(status) {
  if (status === 'printed') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'expired' || status === 'uncertain') return 'warning'
  return 'info'
}

/** Feedback right after a print command. `what` names the labels, e.g. "3 张标签". */
export function queuedCopy(what, printerState) {
  const noun = String(what || '标签').trim()
  if (printerState === 'ready') return { type: 'ok', title: `正在打印${/^\d/.test(noun) ? ' ' : ''}${noun}` }
  return {
    type: 'warn',
    title: `${noun}${/[\w-]$/.test(noun) ? ' ' : ''}已排队 · ${printerCopy(printerState).short}`,
    hint: '接好打印机后 30 分钟内会自动打出，不用重新点',
  }
}

/** One line summarising unfinished print jobs, or null when everything printed. */
export function printProblemCopy(jobs) {
  if (!jobs.length) return null
  const labels = jobs.reduce((sum, job) => sum + (job.label_count || 0), 0)
  if (jobs.length === 1) {
    const job = jobs[0]
    if (job.status === 'uncertain') {
      const why = job.last_error ? `${job.last_error}。` : ''
      return { text: `${labels} 张标签不确定打出了没有`, hint: `${why}看一眼打印机：一张都没出再点重打；缺几张就用补打换码`, action: '重打' }
    }
    if (job.status === 'expired') {
      return { text: `${labels} 张标签排队超过 30 分钟没打`, hint: '打印机接好后点重打', action: '重打' }
    }
    return { text: `${labels} 张标签没打出来`, hint: `${job.last_error || '打印机出了问题'}，处理好后点重打`, action: '重打' }
  }
  const uncertain = jobs.some(job => job.status === 'uncertain')
  if (uncertain) {
    return { text: `${jobs.length} 批共 ${labels} 张标签没有确认打出`, hint: '看一眼打印机：没出纸的再重打，已经出了的点不用了', action: '全部重打' }
  }
  return { text: `${jobs.length} 批共 ${labels} 张标签没打出来`, hint: `${jobs.find(job => job.last_error)?.last_error || '打印机出了问题'}，处理好后点全部重打`, action: '全部重打' }
}
