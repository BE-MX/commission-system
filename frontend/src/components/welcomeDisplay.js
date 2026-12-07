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

export function scheduleWelcome({ canShow, canPrepare, load, show, timers = globalThis }) {
  let timer
  let pending

  function cancel() {
    timers.clearTimeout(timer)
    pending = null
  }

  function schedule() {
    cancel()
    if (!canShow()) return
    const attempt = { intro: null }
    pending = attempt
    if (canPrepare()) load().then(intro => { attempt.intro = intro }, () => {})
    timer = timers.setTimeout(() => {
      if (pending !== attempt) return
      // Take the prepared result once. A late download cannot cover an open dialog.
      show(attempt.intro, () => pending === attempt)
    }, 600)
  }

  return { schedule, cancel }
}
