import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { currentBeijingDate, parseApiDateTime } from '../../utils/datetime.js'
import {
  canPlayFestival, claimFestivalDay, FESTIVAL_DISABLED_KEY, FESTIVAL_ENABLED,
  festivalPreviewQuery, getFestival, hasPlayedFestivalDay,
} from './festivalCalendar.js'

const INTRO_DURATION = 2800
const NAVIGATION_DURATION = 2250

// Keep a working copy when a browser disallows persistent storage.
function browserPreferenceStorage(browser, name) {
  const memory = new Map()
  return {
    getItem(key) {
      try { return browser[name].getItem(key) } catch { return memory.get(key) ?? null }
    },
    setItem(key, value) {
      memory.set(key, value)
      try { browser[name].setItem(key, value) } catch { /* use this page's copy */ }
    },
  }
}

export function createFestivalState({ route, auth, redirectQuery = () => undefined, development, browser = window }) {
  const storage = browserPreferenceStorage(browser, 'localStorage')
  const previewStorage = browserPreferenceStorage(browser, 'sessionStorage')
  const previewOptions = computed(() => festivalPreviewQuery(route.query, redirectQuery(), development, auth.user))
  const preview = computed(() => previewOptions.value.preview)
  const forceLite = computed(() => previewOptions.value.forceLite)
  const disabled = ref(storage.getItem(FESTIVAL_DISABLED_KEY) === '1')
  const motion = browser.matchMedia('(prefers-reduced-motion: reduce)')
  const reducedMotion = ref(motion.matches)
  const hidden = ref(browser.document.hidden)
  const realDay = ref(currentBeijingDate(new browser.Date()))
  const effectiveDay = computed(() => preview.value ?? realDay.value)
  const festival = computed(() => FESTIVAL_ENABLED ? getFestival(effectiveDay.value) : null)
  const theme = computed(() => disabled.value ? null : festival.value)
  const userId = computed(() => auth.user?.id)
  const canPlay = computed(() => canPlayFestival({
    theme: theme.value, userId: userId.value, hidden: hidden.value, reducedMotion: reducedMotion.value,
  }))
  const occasion = computed(() => theme.value && JSON.stringify([userId.value, theme.value.day, !!preview.value]))
  const scene = ref(null)
  const welcomeActive = ref(false)
  let mounted = false
  let queuedShell = null
  let midnightTimer
  let sceneTimer

  function refreshDay() {
    const now = new browser.Date()
    realDay.value = currentBeijingDate(now)
    const start = parseApiDateTime(realDay.value).getTime()
    browser.clearTimeout(midnightTimer)
    midnightTimer = browser.setTimeout(refreshDay, start + 86400000 - now.getTime() + 30)
  }

  function stopScene() {
    browser.clearTimeout(sceneTimer)
    scene.value = null
  }

  function skip() {
    queuedShell = null
    stopScene()
  }

  function canPlayWelcome() {
    const simulated = !!preview.value
    return canPlay.value && !scene.value && !hasPlayedFestivalDay(
      simulated ? previewStorage : storage, userId.value, effectiveDay.value, simulated,
    )
  }

  function startScene(name, stillEligible) {
    const requestedOccasion = occasion.value
    let attempted = false
    let started = false
    function startOnce() {
      if (attempted) return started
      attempted = true
      if (!mounted || !stillEligible() || !canPlay.value || scene.value || requestedOccasion !== occasion.value) return false
      const continuing = name === 'shell' && queuedShell === requestedOccasion
      const simulated = !!preview.value
      if (!continuing && !claimFestivalDay(
        simulated ? previewStorage : storage, userId.value, effectiveDay.value, { preview: simulated },
      )) return false
      queuedShell = name === 'welcome' && browser.innerWidth > 640 ? requestedOccasion : null
      scene.value = name
      sceneTimer = browser.setTimeout(stopScene, name === 'welcome' ? INTRO_DURATION : NAVIGATION_DURATION)
      started = true
      return true
    }

    // Serialize persistent claims across tabs without making the dialog wait for a busy lock.
    try {
      const locks = browser.navigator.locks
      if (!locks || preview.value) return startOnce()
      const lockName = `ark-festival-playback:${encodeURIComponent(userId.value)}`
      return locks.request(lockName, { ifAvailable: true }, lock => lock ? startOnce() : false).catch(startOnce)
    } catch {
      return startOnce()
    }
  }

  function discardShell() { queuedShell = null }

  function onVisibility() {
    hidden.value = browser.document.hidden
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
      browser.addEventListener('click', skip, { capture: true, passive: true })
      browser.addEventListener('keydown', skip, true)
    } else if (!active && previous) {
      browser.removeEventListener('click', skip, true)
      browser.removeEventListener('keydown', skip, true)
    }
  }, { flush: 'sync' })

  onMounted(() => {
    mounted = true
    refreshDay()
    browser.document.addEventListener('visibilitychange', onVisibility)
    motion.addEventListener('change', onMotion)
    browser.addEventListener('storage', onStorage)
    browser.addEventListener('focus', refreshDay)
  })
  onBeforeUnmount(() => {
    mounted = false
    skip()
    browser.clearTimeout(midnightTimer)
    browser.document.removeEventListener('visibilitychange', onVisibility)
    motion.removeEventListener('change', onMotion)
    browser.removeEventListener('storage', onStorage)
    browser.removeEventListener('focus', refreshDay)
  })

  return {
    festival, theme, realDay, hidden, disabled, setDisabled, canPlay, canPlayWelcome, scene, welcomeActive,
    startScene, skip, discardShell, forceLite,
  }
}
