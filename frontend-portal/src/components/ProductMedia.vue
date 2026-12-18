<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import ProductImage from './ProductImage.vue'
import { mediaFor, selectMedia, videoFor } from '../state/productMedia.mjs'

const props = defineProps({
  variant: { type: Object, required: true },
  variants: { type: Array, required: true },
  name: { type: String, required: true },
})
const fadePhoto = defineModel('fadePhoto', { type: Boolean, required: true })
const frame = ref(null), stage = ref(null), video = ref(null)
const hasVideo = computed(() => props.variants.some(videoFor))
const list = computed(() => mediaFor(props.variant))
const wanted = ref('photo')
const current = shallowRef(list.value[0])
watch([list, wanted], ([items, kind]) => {
  current.value = selectMedia(items, kind, current.value)
}, { flush: 'sync' })
const index = computed(() => list.value.findIndex(item => item.kind === current.value.kind))
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

function go(position, animate) {
  const item = list.value[position]
  if (!item || position === index.value) return
  fadePhoto.value = animate && !reduceMotion.matches
  wanted.value = item.kind
}
async function step(event, direction) {
  const group = event.currentTarget
  go(index.value + direction, false)
  await nextTick()
  group.querySelector('[aria-current="true"]')?.focus()
}

const soundOn = ref(false), paused = ref(false), metadata = ref(false)
const waiting = ref(false), failed = ref(false), retry = ref(0)
let waitTimer, observer, inView = false, autoPaused = false, playAttempt = 0

function retryVideo() {
  // The original grant may have expired while another grade borrowed this video.
  current.value = list.value[index.value]
  retry.value++
}
watch(failed, async () => {
  if (!frame.value?.contains(document.activeElement)) return
  await nextTick()
  frame.value?.querySelector('.media-error button, .media-play')?.focus({ preventScroll: true })
})

function stopWaiting() {
  clearTimeout(waitTimer)
  waitTimer = undefined
  waiting.value = false
}
function startWaiting() {
  if (!waitTimer && !failed.value) waitTimer = setTimeout(() => { waiting.value = true }, 400)
}
function setSound(on) {
  soundOn.value = on
  video.value.muted = !on
}
async function play() {
  const player = video.value
  const attempt = ++playAttempt
  paused.value = false
  startWaiting()
  try {
    await player.play()
  } catch (error) {
    if (player !== video.value || attempt !== playAttempt || failed.value) return
    if (error.name === 'NotAllowedError' && !player.muted) {
      setSound(false)
      return play()
    }
    stopWaiting()
    paused.value = true
    if (error.name !== 'NotAllowedError' && error.name !== 'AbortError') failed.value = true
  }
}
function togglePlay() {
  if (failed.value || !video.value) return
  autoPaused = false
  if (video.value.paused) play()
  else video.value.pause()
}
function syncVisibility() {
  const player = video.value
  if (!player || failed.value) return
  if (document.hidden || !inView) {
    if (!player.paused) {
      autoPaused = true
      player.pause()
    }
  } else if (autoPaused) {
    autoPaused = false
    play()
  }
}
async function expand() {
  const player = video.value
  if (!metadata.value || !player) return
  try {
    if (player.requestFullscreen) await player.requestFullscreen()
    else player.webkitEnterFullscreen?.()
  } catch {
    // iOS can decline native fullscreen even after metadata has loaded. Keep inline playback.
  }
}

watch(video, (player, previous, onCleanup) => {
  if (!player) return
  failed.value = metadata.value = paused.value = false
  const listeners = new AbortController()
  const options = { signal: listeners.signal }
  player.addEventListener('loadedmetadata', () => { metadata.value = true }, options)
  player.addEventListener('waiting', () => { if (!player.paused) startWaiting() }, options)
  player.addEventListener('playing', () => {
    stopWaiting()
    paused.value = false
  }, options)
  player.addEventListener('pause', () => {
    if (!player.paused) return
    stopWaiting()
    paused.value = true
  }, options)
  player.addEventListener('error', () => {
    stopWaiting()
    failed.value = true
  }, options)
  onCleanup(() => {
    listeners.abort()
    stopWaiting()
    player.pause()
    player.removeAttribute('src')
    player.load()
  })
  player.defaultMuted = player.muted = !soundOn.value
  autoPaused = true
  syncVisibility()
}, { flush: 'post' })

onMounted(() => {
  if (!hasVideo.value) return
  observer = new IntersectionObserver(entries => {
    inView = entries.at(-1).isIntersecting
    syncVisibility()
  })
  observer.observe(frame.value)
  document.addEventListener('visibilitychange', syncVisibility)
})
onBeforeUnmount(() => {
  observer?.disconnect()
  document.removeEventListener('visibilitychange', syncVisibility)
})

// Capture horizontal swipes only. Vertical movement belongs to page scrolling.
let drag
function startDrag(event) {
  if (list.value.length < 2 || event.pointerType === 'mouse' || !event.isPrimary ||
      event.target.closest('button, .media-error')) return
  drag = { id: event.pointerId, x: event.clientX, y: event.clientY, time: performance.now(), dx: 0 }
  stage.value.classList.remove('settling')
}
function moveDrag(event) {
  if (drag?.id !== event.pointerId) return
  const dx = event.clientX - drag.x, dy = event.clientY - drag.y
  if (!drag.horizontal) {
    if (Math.hypot(dx, dy) <= 8) return
    if (Math.abs(dx) <= Math.abs(dy)) { drag = null; return }
    drag.horizontal = true
    frame.value.setPointerCapture(event.pointerId)
  }
  drag.dx = dx
  if (reduceMotion.matches) return
  const edge = dx > 0 ? index.value === 0 : index.value === list.value.length - 1
  stage.value.style.transform = `translateX(${dx * (edge ? 0.15 : 0.4)}px)`
}
function endDrag(event) {
  if (drag?.id !== event.pointerId) return
  const { dx, time, horizontal } = drag
  drag = null
  if (!horizontal) return
  const before = index.value
  const speed = Math.abs(dx) / Math.max(1, performance.now() - time)
  if (event.type === 'pointerup' && (Math.abs(dx) > 60 || speed > 0.11)) go(before + (dx < 0 ? 1 : -1), true)
  stage.value.classList.toggle('settling', index.value === before)
  stage.value.style.transform = ''
}
</script>

<template>
  <div ref="frame" class="family-image" :class="{ 'media-frame': hasVideo, 'fade-photo': fadePhoto }"
    @pointerdown="startDrag" @pointermove="moveDrag" @pointerup="endDrag" @pointercancel="endDrag">
    <div ref="stage" class="media-stage">
      <ProductImage v-if="current.kind === 'photo'" :url="current.src" :fallback-url="current.fallback"
        size="full" eager :alt="`${name}, ${variant.color_code}`" />
      <video v-else ref="video" :key="`${current.src}|${current.key}|${retry}`" class="media-video"
        :src="current.src" :poster="current.poster" :aria-label="`Video of ${variant.color_code}`"
        playsinline loop disablepictureinpicture preload="auto" @click="togglePlay"></video>
    </div>
    <template v-if="current.kind === 'video'">
      <div v-if="failed" class="media-error" role="alert">
        <span>Video unavailable.</span><button type="button" @click="retryVideo">Retry</button>
      </div>
      <template v-else>
        <button type="button" class="media-control media-play" :class="{ paused }"
          :aria-label="paused ? 'Play video' : 'Pause video'" @click="togglePlay">
          <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
            <path :d="paused ? 'M8 5.5v13l11-6.5z' : 'M7 5h3.5v14H7zM13.5 5H17v14h-3.5z'" />
          </svg>
        </button>
        <span v-if="waiting" class="media-spinner" aria-hidden="true"></span>
        <button type="button" class="media-control media-sound" aria-label="Sound" :aria-pressed="soundOn" @click="setSound(!soundOn)">
          <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" fill="currentColor" stroke="none" />
            <path :d="soundOn ? 'M15.5 9a4.5 4.5 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11' : 'M16 9.5l5 5M21 9.5l-5 5'" />
          </svg>
        </button>
        <button type="button" class="media-control media-expand" aria-label="Full screen" :disabled="!metadata" @click="expand">
          <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
          </svg>
        </button>
      </template>
    </template>
  </div>
  <div v-if="hasVideo" class="media-thumbs" role="group" aria-label="Product media"
    @keydown.left.prevent="step($event, -1)" @keydown.right.prevent="step($event, 1)">
    <button v-for="(item, position) in list" :key="item.kind" type="button" class="media-thumb"
      :aria-current="position === index" :aria-label="`${item.kind === 'photo' ? 'Photo' : 'Video'}, ${variant.color_code}`"
      @click="go(position, $event.detail > 0)">
      <ProductImage :url="item.kind === 'photo' ? item.src : item.poster" :fallback-url="item.fallback" size="thumb" alt="" />
      <span v-if="item.kind === 'video'" class="glyph" aria-hidden="true">
        <svg width="12" height="12" viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z" fill="currentColor" /></svg>
      </span>
    </button>
  </div>
</template>
