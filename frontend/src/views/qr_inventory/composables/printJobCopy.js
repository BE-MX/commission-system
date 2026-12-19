// Pure wording for label printing, shared by the scanner station and the admin print log.
// Every message says what happened and what to do next.

// Final: nothing will change without a person. Uncertain is not final: a late report may still arrive.
export const FINAL_STATUSES = new Set(['printed', 'failed', 'expired', 'cancelled', 'retired'])
export const PROBLEM_STATUSES = new Set(['failed', 'expired', 'uncertain'])
export const RETRYABLE_STATUSES = new Set(['printed', 'failed', 'expired', 'uncertain'])

const PRINTER_COPY = {
  ready: { tone: 'ok', short: '打印机就绪', detail: '点打印后，标签会直接从仓库打印机出纸' },
  printer_offline: { tone: 'warn', short: '打印机离线', detail: '打印电脑在线，但打印机没有就绪：检查打印机电源、USB 线和标签纸' },
  agent_offline: { tone: 'warn', short: '打印电脑离线', detail: '连接打印机的电脑没开机或打印程序没运行：打开那台电脑即可，打印程序会随开机自动运行' },
  not_installed: { tone: 'warn', short: '未绑定标签渠道', detail: '请在方舟打印助手中添加仓库渠道，并选择标签打印机' },
  paused: { tone: 'warn', short: '标签渠道已暂停', detail: '请在方舟打印助手中恢复该仓库的标签渠道' },
  unknown: { tone: 'idle', short: '检查打印机…', detail: '正在确认打印机状态' },
}

export function printerCopy(state) {
  return PRINTER_COPY[state] || PRINTER_COPY.unknown
}

export const PRINT_REASON_TEXT = { place: '库位码', lot_label: '生产批次标签' }

export const JOB_STATUS_TEXT = {
  queued: '排队中',
  printing: '打印中',
  printed: '已交给打印机',
  failed: '失败',
  expired: '已过期未打印',
  uncertain: '结果未知',
  cancelled: '已作废',
  retired: '旧标签已停用',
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

/**
 * Batches that can be re-queued in one tap: nothing of them reached paper (failed before the queue,
 * or never claimed). Uncertain batches are handled one by one after someone looks at the printer.
 */
export function printProblemCopy(jobs) {
  const safe = jobs.filter(job => job.status !== 'uncertain' && job.retryable !== false)
  if (!safe.length) return null
  const labels = safe.reduce((sum, job) => sum + (job.label_count || 0), 0)
  if (safe.length === 1 && safe[0].status === 'expired') {
    return { text: `${labels} 张标签排队超过 30 分钟没打`, hint: '打印机接好后点重打', action: '重打' }
  }
  const reason = safe.find(job => job.last_error)?.last_error || '打印机出了问题'
  if (safe.length === 1) return { text: `${labels} 张标签没打出来`, hint: `${reason}，处理好后点重打`, action: '重打' }
  return { text: `${safe.length} 批共 ${labels} 张标签没打出来`, hint: `${reason}，处理好后点全部重打`, action: '全部重打' }
}

/** One row per uncertain batch: the person looks at the printer and answers for that batch only. */
export function uncertainCopy(job, time = '') {
  const why = job.last_error ? `${job.last_error}。` : '打印电脑没有回报结果。'
  // Batch number, time and purpose let the person match this row to the paper in front of them.
  const tag = [`#${job.id}`, time, PRINT_REASON_TEXT[job.reason]].filter(Boolean).join(' · ')
  return {
    text: `${tag ? `${tag}：` : ''}${job.label_count || 0} 张标签不确定打出了没有`,
    hint: `${why}一张都没出就点「没出纸，重打」；出了或只出了几张就点「已出纸」，缺少的标签可按实际张数补打`,
  }
}

/** Confirmation the admin print log asks before re-queuing; null when re-queuing cannot duplicate labels. */
export function retryConfirmCopy(row) {
  if (row.reason === 'lot_label' && row.status === 'uncertain') {
    const remaining = row.label_count - (row.delivered_count || 0)
    const uncertain = Math.min(12, remaining)
    const unsent = remaining - uncertain
    const detail = unsent ? '，另有 ' + unsent + ' 张尚未发送' : ''
    return { title: '核对标签后再补打', message: '有 ' + uncertain + ' 张未确认' + detail + '。请检查打印机和电脑队列，确认未出纸再补打。若只缺几张，请返回扫码页按缺少张数打印。' }
  }
  if (row.reason === 'lot_label' && row.status === 'printed' && row.label_count > 12) {
    return { title: '确认整批重打？', message: '将重新打印全部 ' + row.label_count + ' 张标签。若只缺几张，请返回扫码页按缺少张数打印。' }
  }
  if (row.reason === 'lot_label') return null
  if (row.status === 'printed') {
    return { title: '重打这批标签？', message: `这批 ${row.label_count} 张标签已经交给打印机，重打会多出同样的标签。确定没拿到再重打。` }
  }
  if (row.status === 'uncertain') {
    return { title: '确认没有出纸？', message: `这批 ${row.label_count} 张标签不确定打出了没有。请先看一眼打印机，一张都没出再重打；请先核实仓位码。` }
  }
  return null
}

/** Request body for re-queuing: what the person saw, and their duplicate confirmation if one was asked. */
export function retryRequestBody(row) {
  return {
    expected_status: row.status,
    expected_attempt: row.attempt_count || 0,
    confirm_duplicate: retryConfirmCopy(row) !== null,
  }
}
