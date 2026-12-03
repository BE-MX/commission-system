import { getFilterOptions } from '@/api/stock'
import { getProgress, initProgress } from '@/api/production'

export async function loadStockFilterOptions(_, { signal }) {
  const result = await getFilterOptions({ signal, suppressToast: true })
  const data = result.data
  return Object.fromEntries(['models', 'types', 'sizes', 'colors', 'weights'].map(key => [key, data?.[key] || []]))
}

function isUnboundRoute(error) {
  const detail = error?.response?.data?.detail ?? error?.response?.data?.message ?? ''
  return error?.response?.status === 400 && String(detail).includes('未绑定工序路线')
}

export async function loadStockProgress(itemId, { signal, isCurrent }) {
  const config = { signal, suppressToast: true, suppressNotFound: true, showLoading: false }
  try {
    const result = await getProgress(itemId, config)
    return result.data ?? result
  } catch (error) {
    // Only a missing route may initialize progress. Network/server failures remain retryable.
    if (error.response?.status !== 404) throw error
    if (!isCurrent()) return null
    try {
      await initProgress(itemId, false, { suppressToast: true })
    } catch (initError) {
      // 产品未绑定工序路线时没有进度可建：按「未配置」空状态展示，而不是可重试的加载失败。
      if (isUnboundRoute(initError)) return null
      throw initError
    }
    if (!isCurrent()) return null
    const result = await getProgress(itemId, config)
    return result.data ?? result
  }
}
