import { productImageSource } from './productImage.mjs'

const videoPath = /^\/api\/portal\/v1\/catalog\/videos\/[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\?version=[1-9]\d*$/

export function videoFor({ video_url: src, video_poster_url, video_key: key }) {
  if (typeof src !== 'string' || !videoPath.test(src)) return null
  const poster = productImageSource(video_poster_url, 'full')
  if (poster !== src.replace('?', '/poster?') + '&size=full') return null
  return { kind: 'video', src, poster, key }
}

export function mediaFor(variant) {
  const photo = { kind: 'photo', src: variant.image_url, fallback: variant.swatch_url }
  const video = videoFor(variant)
  return video ? [photo, video] : [photo]
}

// Keep the requested kind across temporary photo-only variants. For a borrowed
// video retain the playing element's URL too, since assigning src restarts it.
export function selectMedia(list, wanted, previous) {
  const next = list.find(item => item.kind === wanted) ?? list[0]
  if (next.kind === 'video' && previous?.kind === 'video') {
    const same = next.key && previous.key ? next.key === previous.key : next.src === previous.src
    if (same) return previous
  }
  return next
}
