<template>
  <div class="festival-drift" aria-hidden="true">
    <svg v-for="particle in particles" :key="particle.index" :viewBox="particle.viewBox" :style="particle.style">
      <use :href="`#festival-i-${particle.icon}`" />
    </svg>
  </div>
</template>

<script setup>
import { useFestival } from './useFestival'
import { festivalDensity } from './festivalCalendar'

const { theme, forceLite } = useFestival()
const { lite } = festivalDensity(window.innerWidth, navigator.hardwareConcurrency, navigator.deviceMemory, forceLite.value)
const count = lite ? 8 : 14
let seed = 7
function random() {
  seed = (seed * 9301 + 49297) % 233280
  return seed / 233280
}

const christmas = theme.value.id === 'xmas'
const particles = Array.from({ length: count }, (_, index) => {
  const icon = christmas ? (index % 2 ? 'flake' : 'star') : (index % 3 ? 'confetti' : 'star')
  const viewBoxes = { flake: '0 0 24 24', star: '0 0 20 20', confetti: '0 0 6 10' }
  return {
    index, icon, viewBox: viewBoxes[icon],
    style: {
      '--drift-x': `${(index + random()) / count * 100}%`,
      '--drift-size': `${9 + random() * 5}px`,
      '--drift-duration': `${1500 + random() * 480}ms`,
      '--drift-delay': `${random() * 260}ms`,
      '--drift-slide': `${(random() - .5) * 40}px`,
      '--drift-turn': `${(random() - .5) * 300}deg`,
      color: icon === 'flake' ? 'var(--festival-snow-muted)' : 'var(--festival-gold)',
    },
  }
})
</script>

<style scoped>
.festival-drift { position: absolute; inset: 0; z-index: 3; overflow: hidden; pointer-events: none; }
.festival-drift svg {
  position: absolute;
  top: -14px;
  left: var(--drift-x);
  width: var(--drift-size);
  height: var(--drift-size);
  opacity: 0;
  animation: festival-nav-fall var(--drift-duration) cubic-bezier(.3, .1, .5, 1) var(--drift-delay) both;
}
@keyframes festival-nav-fall {
  from { opacity: 0; transform: translate(0, 0) rotate(0); }
  15% { opacity: .95; }
  75% { opacity: .9; }
  to { opacity: 0; transform: translate(var(--drift-slide), 112px) rotate(var(--drift-turn)); }
}
</style>
