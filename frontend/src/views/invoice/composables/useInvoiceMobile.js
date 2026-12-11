import { onScopeDispose, ref } from 'vue'

export function useInvoiceMobile() {
  const media = window.matchMedia('(max-width: 640px)')
  const isMobile = ref(media.matches)
  const update = (event) => {
    isMobile.value = event.matches
  }
  media.addEventListener('change', update)
  onScopeDispose(() => media.removeEventListener('change', update))
  return isMobile
}
