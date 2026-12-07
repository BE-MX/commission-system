import { currentBeijingDate } from '../../utils/datetime.js'

const FESTIVALS = [
  { id: 'xmas', start: '12-25', end: '12-25', name: '圣诞节', greeting: 'Merry Christmas · 圣诞快乐' },
  { id: 'newyear', start: '01-01', end: '01-04', name: '元旦', greeting: 'Happy New Year · 新年快乐' },
]

export const FESTIVAL_ENABLED = true
export const FESTIVAL_DISABLED_KEY = 'ark_festival_disabled'

export function parseFestivalPreview(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const date = new Date(`${value}T12:00:00+08:00`)
  return Number.isNaN(date.getTime()) || currentBeijingDate(date) !== value ? null : value
}

export function getFestival(now, preview = null) {
  const day = preview ?? (typeof now === 'string' ? now : currentBeijingDate(now))
  const monthDay = day.slice(5)
  const festival = FESTIVALS.find(({ start, end }) => monthDay >= start && monthDay <= end)
  return festival ? { ...festival, day, year: day.slice(0, 4) } : null
}

export function canPlayFestival({ theme, userId, hidden, reducedMotion }) {
  return Boolean(theme && userId != null && !hidden && !reducedMotion)
}

export function festivalPreviewQuery(query, redirectQuery, development, user) {
  const roles = user?.roles
  const isAdmin = Array.isArray(roles) && roles.some(role => role === 'admin' || role === 'super_admin')
  if (!development && !isAdmin) return { preview: null, forceLite: false }
  return {
    preview: parseFestivalPreview(query.festivalDate ?? redirectQuery?.festivalDate),
    forceLite: (query.lite ?? redirectQuery?.lite) === '1',
  }
}

function playbackKey(userId, day, preview) {
  const account = encodeURIComponent(userId)
  return preview ? `ark_festival_played:preview:${day}:${account}` : `ark_festival_played:${account}`
}

export function hasPlayedFestivalDay(storage, userId, day, preview = false) {
  const lastDay = storage.getItem(playbackKey(userId, day, preview))
  return Boolean(lastDay && lastDay >= day)
}

export function claimFestivalDay(storage, userId, day, { preview = false } = {}) {
  if (hasPlayedFestivalDay(storage, userId, day, preview)) return false
  storage.setItem(playbackKey(userId, day, preview), day)
  return true
}

export function festivalDensity(width, hardwareConcurrency, deviceMemory, forceLite = false) {
  const small = width <= 640
  const fewCores = hardwareConcurrency > 0 && hardwareConcurrency <= 4
  const lowMemory = deviceMemory > 0 && deviceMemory <= 4
  return { small, lite: small || forceLite || fewCores || lowMemory }
}
