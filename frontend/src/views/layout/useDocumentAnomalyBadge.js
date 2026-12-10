import { ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { getDocumentAnomalies } from '@/api/invoice'
import { useScopedPolling } from '@/composables/useForegroundPolling'
import { mergeAnomalyOverview } from '@/views/invoice/composables/invoiceDetailState'

const permissions = ['invoice:read', 'invoice:write', 'invoice:sync', 'receipt:read', 'receipt:write', 'receipt:admin', 'shipping_inspection:read', 'shipping_inspection:write', 'shipping_inspection:admin']

export function useDocumentAnomalyBadge() {
  const auth = useAuthStore()
  const overview = ref({})
  useScopedPolling({
    auth,
    allowed: () => auth.hasAnyPermission(permissions),
    intervalMs: 30000,
    changeEvent: 'ark-document-anomalies-changed',
    load: signal => getDocumentAnomalies({ signal }),
    apply: data => { overview.value = mergeAnomalyOverview(overview.value, data.domains) },
    reset: () => { overview.value = {} },
    onError: () => { overview.value = mergeAnomalyOverview(overview.value, {}) },
  })
  return overview
}
