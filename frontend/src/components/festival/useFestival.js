import { defineAsyncComponent, inject, provide } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { createFestivalState } from './festivalState'

const festivalKey = Symbol('festival')
export const loadFestivalArtwork = () => import('./FestivalArtwork.vue')
export const FestivalArtwork = defineAsyncComponent(loadFestivalArtwork)

export function provideFestival({ login = false } = {}) {
  const route = useRoute()
  const router = useRouter()
  const auth = useAuthStore()
  const redirectQuery = () => {
    const redirect = route.query.redirect
    if (login && typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')) {
      return router.resolve(redirect).query
    }
  }
  const state = createFestivalState({ route, auth, redirectQuery, development: import.meta.env.DEV })
  provide(festivalKey, state)
  return state
}

export function useFestival() {
  return inject(festivalKey)
}
