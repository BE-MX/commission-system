import { inject, onActivated, onDeactivated, provide, ref } from 'vue'

const pageActive = Symbol('invoiceSyncPageActive')

// Rows can first mount while a late list response updates the cached page.
export function provideInvoiceSyncActivity() {
  const active = ref(true)
  provide(pageActive, active)
  onDeactivated(() => { active.value = false })
  onActivated(() => { active.value = true })
}

export function useInvoiceSyncActivity() {
  return inject(pageActive)
}
