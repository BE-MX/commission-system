import { computed, inject, onMounted, onBeforeUnmount, provide, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { currentBeijingDate, parseApiDateTime } from '../../utils/datetime'
import {
  canPlayFestival, claimFestivalDay, FESTIVAL_DISABLED_KEY, FESTIVAL_ENABLED,
  getFestival, parseFestivalPreview,
} from './festivalCalendar'

const festivalKey = Symbol('festival')
const INTRO_DURATION = 2800
const NAVIGATION_DURATION = 2250

// Keep a working copy when a browser disallows persistent storage.
function browserPreferenceStorage() {
  const memory = new Map()
  return {
    getItem(key) {
      try { return localStorage.getItem(key) } catch { return memory.get(key) ?? null }
    },
    setItem(key, value) {
      memory.set(key, value)
      try { localStorage.setItem(key, value) } catch { /* use this tab's copy */ }
    },
  }
}

export function provideFestival() {
  const route = useRoute()
  const auth = useAuthStore()
  const storage = browserPreferenceStorage()
  const arrival = new URLSearchParams(window.location.search)
  // The router can replace the first URL when forwarding through login.
  const preview = computed(() => parseFestivalPreview(route.query.festivalDate ?? arrival.get('festivalDate')))
  const forceLite = computed(() => (route.query.lite ?? arrival.get('lite')) === '1')
  const disabled = ref(storage.getItem(FESTIVAL_DISABLED_KEY) === '1')
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)')
  const reducedMotion = ref(motion.matches)
  const hidden = ref(document.hidden)
  const now = shallowRef(new Date())
  const festival = computed(() => FESTIVAL_ENABLED ? getFestival(now.value, preview.value) : null)
  const theme = computed(() => disabled.value ? null : festival.value)
  const userId = computed(() => auth.user?.id)
  const canPlay = computed(() => canPlayFestival({
    theme: theme.value, userId: userId.value, hidden: hidden.value, reducedMotion: reducedMotion.value,
  }))
  const occasion = computed(() => theme.value && JSON.stringify([userId.value, theme.value.day, !!preview.value]))
  const scene = ref(null)
  const welcomeActive = ref(false)
  let queuedShell = null
  let midnightTimer
  let sceneTimer

  function refreshDay() {
    now.value = new Date()
    const start = parseApiDateTime(currentBeijingDate(now.value)).getTime()
    clearTimeout(midnightTimer)
    midnightTimer = setTimeout(refreshDay, start + 86400000 - now.value.getTime() + 30)
  }

  function stopScene() {
    clearTimeout(sceneTimer)
    scene.value = null
  }

  function skip() {
    queuedShell = null
    stopScene()
  }

  function startScene(name, stillEligible) {
    const requestedOccasion = occasion.value
    function start() {
      if (!stillEligible() || !canPlay.value || scene.value || requestedOccasion !== occasion.value) return
      const continuing = name === 'shell' && queuedShell === requestedOccasion
      if (!continuing && !claimFestivalDay(storage, userId.value, theme.value.day, { preview: !!preview.value })) return
      // A desktop welcome can continue in the navigation after the dialog closes.
      queuedShell = name === 'welcome' && window.innerWidth > 640 ? requestedOccasion : null
      scene.value = name
      sceneTimer = setTimeout(stopScene, name === 'welcome' ? INTRO_DURATION : NAVIGATION_DURATION)
    }

    // Serialize the local read/write if two visible tabs open the festival together.
    if (navigator.locks) navigator.locks.request('ark-festival-playback', start)
    else start()
  }

  function discardShell() { queuedShell = null }

  function onVisibility() {
    hidden.value = document.hidden
    if (!hidden.value) refreshDay()
  }
  function onMotion(event) { reducedMotion.value = event.matches }
  function onStorage(event) {
    if (!event.key || event.key === FESTIVAL_DISABLED_KEY) {
      disabled.value = storage.getItem(FESTIVAL_DISABLED_KEY) === '1'
    }
  }
  function setDisabled(value) {
    storage.setItem(FESTIVAL_DISABLED_KEY, value ? '1' : '0')
    disabled.value = value
  }

  watch(occasion, skip, { flush: 'sync' })
  watch(canPlay, allowed => { if (!allowed) skip() }, { flush: 'sync' })
  watch(scene, (active, previous) => {
    // The card cover consumes its own clicks, while all other controls keep their ordinary click targets.
    if (active && !previous) {
      window.addEventListener('click', skip, { capture: true, passive: true })
      window.addEventListener('keydown', skip, true)
    } else if (!active && previous) {
      window.removeEventListener('click', skip, true)
      window.removeEventListener('keydown', skip, true)
    }
  }, { flush: 'sync' })

  onMounted(() => {
    refreshDay()
    document.addEventListener('visibilitychange', onVisibility)
    motion.addEventListener('change', onMotion)
    window.addEventListener('storage', onStorage)
    window.addEventListener('focus', refreshDay)
  })
  onBeforeUnmount(() => {
    skip()
    clearTimeout(midnightTimer)
    document.removeEventListener('visibilitychange', onVisibility)
    motion.removeEventListener('change', onMotion)
    window.removeEventListener('storage', onStorage)
    window.removeEventListener('focus', refreshDay)
  })

  const state = {
    festival, theme, disabled, setDisabled, canPlay, reducedMotion, scene, welcomeActive,
    startScene, skip, discardShell, forceLite,
  }
  provide(festivalKey, state)
  return state
}

export function useFestival() {
  return inject(festivalKey)
}
