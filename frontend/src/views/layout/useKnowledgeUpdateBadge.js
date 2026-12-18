import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { listKnowledgeUpdateItems } from '@/api/knowledge'
import { isAccessDenied } from '@/utils/errors'
import { KNOWLEDGE_UPDATE_CHANGED_EVENT } from '@/utils/knowledgeUpdateEvents'

export function useKnowledgeUpdateBadge() {
  const auth = useAuthStore()
  const count = ref(null)
  let controller

  async function refresh() {
    controller?.abort()
    if (!auth.user || !auth.hasPermission('knowledge:admin') || document.hidden) {
      count.value = null
      return
    }
    const current = new AbortController()
    controller = current
    try {
      const response = await listKnowledgeUpdateItems(
        { status: 'open', page: 1, page_size: 1 },
        { signal: current.signal, suppressToast: true },
      )
      const next = response.data?.open_count
      if (!current.signal.aborted && Number.isSafeInteger(next) && next >= 0) count.value = next
    } catch (error) {
      if (current.signal.aborted) return
      if (isAccessDenied(error)) count.value = null
      else console.warn('Knowledge update count unavailable', error?.response?.status || error?.message || 'network')
    }
  }

  function onVisible() {
    if (!document.hidden) void refresh()
  }

  watch(() => [auth.user?.id, auth.user?.permissions], () => { void refresh() }, { immediate: true, flush: 'sync' })
  onMounted(() => {
    window.addEventListener(KNOWLEDGE_UPDATE_CHANGED_EVENT, refresh)
    document.addEventListener('visibilitychange', onVisible)
  })
  onBeforeUnmount(() => {
    controller?.abort()
    window.removeEventListener(KNOWLEDGE_UPDATE_CHANGED_EVENT, refresh)
    document.removeEventListener('visibilitychange', onVisible)
  })
  return count
}
