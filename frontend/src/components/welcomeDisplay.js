import { currentBeijingDate } from '../utils/datetime'

const DISMISS_KEY = 'leshine_welcome_dont_show'
const SESSION_KEY = 'leshine_welcome_shown_session'

export function canShowWelcome() {
  try {
    if (sessionStorage.getItem(SESSION_KEY) === '1') return false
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
