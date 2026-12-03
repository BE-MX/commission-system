import { getFilterOptions } from '@/api/stock'
import { getProgress, initProgress } from '@/api/production'

export async function loadStockFilterOptions(_, { signal }) {
  const result = await getFilterOptions({ signal, suppressToast: true })
  const data = result.data
  return Object.fromEntries(['models', 'types', 'sizes', 'colors', 'weights'].map(key => [key, data?.[key] || []]))
}

export const PROGRESS_EMPTY = Object.freeze({
  UNBOUND: 'unbound',
  NO_STEPS: 'no-steps',
  NOT_STARTED: 'not-started',
})

function initFailureReason(error) {
  const status = error?.response?.status
  const detail = String(error?.response?.data?.detail ?? error?.response?.data?.message ?? '')
  if (status === 403) return PROGRESS_EMPTY.NOT_STARTED
  if (status === 400 && detail.includes('未绑定工序路线')) return PROGRESS_EMPTY.UNBOUND
  if (status === 400 && detail.includes('没有配置任何工序')) return PROGRESS_EMPTY.NO_STEPS
  return null
}

export async function loadStockProgressState(itemId, { signal, isCurrent }, { showAllEmptyStates = true } = {}) {
  const config = { signal, suppressToast: true, suppressNotFound: true, showLoading: false }
  const read = async () => {
    const result = await getProgress(itemId, config)
    const progress = result.data ?? result
    return { progress, empty: progress?.steps?.length ? null : PROGRESS_EMPTY.NO_STEPS }
  }
  try {
    return await read()
  } catch (error) {
    // Only a missing record may initialize progress. Network/server failures remain retryable.
    if (error?.response?.status !== 404) throw error
    if (!isCurrent()) return null
    try {
      await initProgress(itemId, false, { suppressToast: true })
    } catch (initError) {
      const empty = initFailureReason(initError)
      if (empty && (showAllEmptyStates || empty === PROGRESS_EMPTY.UNBOUND)) return { progress: null, empty }
      throw initError
    }
    if (!isCurrent()) return null
    return read()
  }
}

// 安全库存设置、生产订单管理仍使用原来的数据契约。
export async function loadStockProgress(itemId, context) {
  const state = await loadStockProgressState(itemId, context, { showAllEmptyStates: false })
  return state?.progress ?? null
}
