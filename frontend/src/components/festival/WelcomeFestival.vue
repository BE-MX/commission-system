<template>
  <Teleport v-if="playing" to=".festival-welcome-overlay .el-overlay-dialog">
    <div ref="screen" class="festival-screen" aria-hidden="true" />
  </Teleport>
  <div v-if="playing && showCover" ref="cover" class="festival-cover"
    :class="{ 'is-newyear': theme.id === 'newyear' }" aria-hidden="true" @click.stop="skip">
    <template v-if="theme.id === 'xmas'">
      <div class="gift-box gift-paper"><i class="gift-rib-v" /></div>
      <div class="gift-lid gift-paper">
        <i class="gift-rib-v" /><i class="gift-rib-h" />
        <svg class="gift-bow" viewBox="0 0 120 84"><use href="#festival-i-bow2" /></svg>
      </div>
      <div class="gift-glints">
        <svg v-for="(left, index) in glints" :key="left" viewBox="0 0 20 20"
          :style="{ left: `${left}%`, '--i': index }"><use href="#festival-i-star" /></svg>
      </div>
      <div class="cover-text xmas-text">MERRY CHRISTMAS<small>圣诞快乐</small></div>
    </template>
    <template v-else>
      <div class="sky" />
      <div ref="cardFirework" class="ny-burst-box" />
      <div class="ny-glow" />
      <div class="ny-year">
        <div class="ny-digits">
          <span v-for="(digit, index) in theme.year" :key="index" class="d" :style="{ '--i': index }">{{ digit }}</span>
          <div class="ny-sheen"><div class="ny-sheen-in">{{ theme.year }}</div></div>
        </div>
      </div>
      <div class="ny-rule" />
      <div class="cover-text">新年快乐 · HAPPY NEW YEAR</div>
    </template>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import { useFestival } from './useFestival'
import { festivalDensity } from './festivalCalendar'
import { playCardFirework, playFestivalScreen } from './festivalEffects'
import './festivalEffects.css'
import './festivalCover.css'

const { theme, canPlay, scene, welcomeActive, startScene, skip, forceLite } = useFestival()
const playing = computed(() => scene.value === 'welcome')
const screen = ref(null)
const cover = ref(null)
const cardFirework = ref(null)
const showCover = ref(true)
const mounted = ref(false)
const glints = [14, 28, 40, 58, 70, 84]
// Wait for the visible dialog. A background tab doesn't consume its daily play.
watchEffect(onCleanup => {
  if (!mounted.value || !canPlay.value || !welcomeActive.value) return
  let valid = true
  onCleanup(() => { valid = false })
  startScene('welcome', () => valid && welcomeActive.value)
})
onMounted(() => { mounted.value = true })

watch(screen, (element, _, onCleanup) => {
  if (!element) return
  const density = festivalDensity(element.clientWidth, navigator.hardwareConcurrency, navigator.deviceMemory, forceLite.value)
  playFestivalScreen(element, theme.value.id, density)
  onCleanup(() => element.getAnimations({ subtree: true }).forEach(animation => animation.cancel()))
}, { flush: 'post' })

watch(cover, (element, _, onCleanup) => {
  if (!element) return
  const timer = setTimeout(() => { showCover.value = false }, theme.value.id === 'xmas' ? 1250 : 1400)
  onCleanup(() => clearTimeout(timer))
}, { flush: 'post' })

watch(cardFirework, (element, _, onCleanup) => {
  if (!element) return
  playCardFirework(element)
  onCleanup(() => element.getAnimations({ subtree: true }).forEach(animation => animation.cancel()))
}, { flush: 'post' })

onBeforeUnmount(() => { if (playing.value) skip() })
</script>
