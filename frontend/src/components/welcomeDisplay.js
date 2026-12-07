import { currentBeijingDate } from '../utils/datetime.js'

const DISMISS_KEY = 'leshine_welcome_dont_show'
const SESSION_KEY = 'leshine_welcome_shown_session'

export function canShowWelcome() {
  try {
    if (sessionStorage.getItem(SESSION_KEY) === '1') return false
  } catch { /* still check the daily preference */ }
  try {
    return JSON.parse(localStorage.getItem(DISMISS_KEY))?.date !== currentBeijingDate()
  } catch {
    return true
  }
}

export function dismissWelcomeToday() {
  try {
    localStorage.setItem(DISMISS_KEY, JSON.stringify({ date: currentBeijingDate() }))
  } catch { /* storage may be disabled */ }
}

export function markWelcomeShown() {
  try { sessionStorage.setItem(SESSION_KEY, '1') } catch { /* storage may be disabled */ }
}

export function scheduleWelcome({
  canShow, canPrepare, load, show, waitForVisible = () => false,
  timers = globalThis,
}) {
  let timer
  let pending
  let scheduled = false

  function clearAttempt() {
    timers.clearTimeout(timer)
    pending = null
  }

  function cancel() {
    clearAttempt()
    scheduled = false
  }

  function syncVisibility() {
    if (!scheduled) return
    if (waitForVisible()) clearAttempt()
    else if (!pending) prepare()
  }

  function prepare() {
    if (!canShow()) {
      cancel()
      return
    }
    const attempt = { intro: null }
    pending = attempt
    if (canPrepare()) load().then(intro => { attempt.intro = intro }, () => {})
    timer = timers.setTimeout(async () => {
      if (pending !== attempt) return
      if (waitForVisible()) {
        clearAttempt()
        return
      }
      // Take the prepared result once. A late download cannot cover an open dialog.
      try {
        await show(attempt.intro, () => pending === attempt && !waitForVisible())
      } finally {
        if (pending === attempt) {
          if (waitForVisible()) clearAttempt()
          else cancel()
        }
      }
    }, 600)
  }

  function schedule() {
    cancel()
    if (!canShow()) return
    scheduled = true
    syncVisibility()
  }

  return { schedule, cancel, syncVisibility }
}
