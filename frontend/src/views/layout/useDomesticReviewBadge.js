import { ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { getCustomerRequestPendingCount } from '@/api/domestic'
import { useScopedPolling } from '@/composables/useForegroundPolling'
import { DOMESTIC_REVIEW_CHANGED } from '@/utils/domesticReviewEvents'

export function useDomesticReviewBadge() {
  const auth = useAuthStore()
  // null means no count has been confirmed for the current identity yet.
  const count = ref(null)
  useScopedPolling({
    auth,
    allowed: () => auth.hasAnyPermission(['domestic:review', 'domestic:admin', 'domestic:recharge']),
    intervalMs: 60000,
    changeEvent: DOMESTIC_REVIEW_CHANGED,
    load: async signal => {
      const result = await getCustomerRequestPendingCount({ signal })
      const nextCount = result.data?.count
      if (!Number.isSafeInteger(nextCount) || nextCount < 0) throw new Error('Invalid pending review count')
      return nextCount
    },
    apply: value => { count.value = value },
    reset: () => { count.value = null },
    onError: error => console.warn('Pending review count unavailable', error?.response?.status || error?.message || 'network'),
  })
  return count
}
