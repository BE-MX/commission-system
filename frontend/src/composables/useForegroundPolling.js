import { onScopeDispose, watch } from 'vue'
import { isAccessDenied } from '../utils/errors.js'

export function pollingIdentity(auth) {
  return JSON.stringify([
    auth.user?.id,
    [...(auth.user?.roles ?? [])].sort(),
    [...(auth.user?.permissions ?? [])].sort(),
  ])
}

// Browsers may dispatch both events when returning to a tab.
export function useForegroundPolling(refresh, intervalMs) {
  let resumeTimer
  function cancelResume() {
    window.clearTimeout(resumeTimer)
    resumeTimer = undefined
  }
  function poll(...args) {
    cancelResume()
    if (!document.hidden) refresh(...args)
  }
  function resume() {
    if (document.hidden) cancelResume()
    else if (resumeTimer === undefined) resumeTimer = window.setTimeout(poll, 100)
  }

  const interval = window.setInterval(poll, intervalMs)
  window.addEventListener('focus', resume)
  document.addEventListener('visibilitychange', resume)
  onScopeDispose(() => {
    cancelResume()
    window.clearInterval(interval)
    window.removeEventListener('focus', resume)
    document.removeEventListener('visibilitychange', resume)
  })
  return poll
}

export function useScopedPolling({ auth, allowed, intervalMs, changeEvent, load, apply, reset, onError }) {
  let active, queued = false, disposed = false

  async function refresh(afterChange = false) {
    if (disposed || document.hidden || !auth.user || !allowed()) return
    if (active) {
      // A completed business change needs a read that starts after the change.
      queued ||= afterChange
      return
    }
    const controller = new AbortController()
    active = controller
    queued = false
    try {
      const data = await load(controller.signal)
      if (!controller.signal.aborted) apply(data)
    } catch (error) {
      if (controller.signal.aborted) return
      if (isAccessDenied(error)) {
        queued = false
        reset()
      } else onError(error)
    } finally {
      if (active === controller) {
        active = undefined
        if (queued) refresh()
      }
    }
  }

  const poll = useForegroundPolling(refresh, intervalMs)
  watch(() => pollingIdentity(auth), () => {
    active?.abort()
    active = undefined
    queued = false
    reset()
    poll()
  }, { immediate: true, flush: 'sync' })
  const changed = () => poll(true)
  window.addEventListener(changeEvent, changed)
  onScopeDispose(() => {
    disposed = true
    active?.abort()
    reset()
    window.removeEventListener(changeEvent, changed)
  })
}
