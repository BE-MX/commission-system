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
  const day = preview ?? currentBeijingDate(now)
  const monthDay = day.slice(5)
  const festival = FESTIVALS.find(({ start, end }) => monthDay >= start && monthDay <= end)
  return festival ? { ...festival, day, year: day.slice(0, 4) } : null
}

export function canPlayFestival({ theme, userId, hidden, reducedMotion }) {
  return Boolean(theme && userId != null && !hidden && !reducedMotion)
}

export function claimFestivalDay(storage, userId, day, { preview = false } = {}) {
  const account = encodeURIComponent(userId)
  const key = preview ? `ark_festival_played:preview:${day}:${account}` : `ark_festival_played:${account}`
  const lastDay = storage.getItem(key)
  if (lastDay && lastDay >= day) return false
  storage.setItem(key, day)
  return true
}

export function festivalDensity(width, hardwareConcurrency, deviceMemory, forceLite = false) {
  const small = width <= 640
  return { small, lite: small || forceLite || (hardwareConcurrency || 8) <= 4 || (deviceMemory || 8) <= 4 }
}
