<template>
  <span class="report-ring" :class="{ 'is-complete': complete, 'is-unknown': !known }"
    :style="{ width: size + 'px', height: size + 'px' }" aria-hidden="true">
    <svg :viewBox="`0 0 ${size} ${size}`" :width="size" :height="size">
      <circle class="report-ring-track" :cx="center" :cy="center" :r="radius" :stroke-width="stroke" />
      <circle v-if="known && share > 0" class="report-ring-fill" :cx="center" :cy="center" :r="radius"
        :stroke-width="stroke" :stroke-dasharray="circumference"
        :style="{ '--ring-length': circumference + 'px', '--ring-offset': circumference * (1 - share) + 'px' }" />
      <line v-if="paceMark" class="report-ring-pace" :x1="paceMark.x1" :y1="paceMark.y1" :x2="paceMark.x2" :y2="paceMark.y2" />
    </svg>
    <span class="report-ring-center"><slot>{{ complete ? '✓' : '' }}</slot></span>
  </span>
</template>

<script setup>
import { computed } from 'vue'
import { hasBoardNumber } from '../reportBoardState.js'

const props = defineProps({
  rate: { type: Number, default: null },
  pace: { type: Number, default: null },
  size: { type: Number, default: 44 },
  stroke: { type: Number, default: 5 },
})

const center = computed(() => props.size / 2)
const radius = computed(() => (props.size - props.stroke) / 2)
const circumference = computed(() => 2 * Math.PI * radius.value)
const known = computed(() => hasBoardNumber(props.rate))
const share = computed(() => known.value ? Math.min(1, Math.max(0, props.rate)) : 0)
const complete = computed(() => known.value && props.rate >= 1)
// A short tick across the ring marks where elapsed working time says we should be.
const paceMark = computed(() => {
  if (!hasBoardNumber(props.pace) || !known.value || complete.value) return null
  const angle = props.pace * Math.PI * 2 // the svg is already rotated to start at 12 o'clock
  const inner = radius.value - props.stroke * .9, outer = radius.value + props.stroke * .9
  const at = r => [center.value + r * Math.cos(angle), center.value + r * Math.sin(angle)]
  const [x1, y1] = at(inner), [x2, y2] = at(outer)
  return { x1, y1, x2, y2 }
})
</script>

<style scoped>
.report-ring { position: relative; display: inline-grid; place-items: center; flex: 0 0 auto; color: var(--ring-fill, var(--rb-ink)); }
.report-ring.is-complete { color: var(--ring-done, var(--rb-gold)); }
.report-ring svg { position: absolute; inset: 0; width: 100%; height: 100%; transform: rotate(-90deg); overflow: visible; }
.report-ring-track { fill: none; stroke: var(--ring-track, var(--rb-track)); }
.report-ring.is-unknown .report-ring-track { stroke-dasharray: 2 4; }
.report-ring-fill {
  fill: none; stroke: currentColor; stroke-linecap: butt; stroke-dashoffset: var(--ring-offset);
  animation: report-ring-fill 480ms cubic-bezier(.23, 1, .32, 1) both;
}
.report-ring-pace { stroke: var(--ring-pace, var(--rb-gold)); stroke-width: 3; stroke-linecap: round; }
.report-ring-center { position: relative; display: grid; place-items: center; text-align: center; line-height: 1.1; font-weight: 700; }
@keyframes report-ring-fill { from { stroke-dashoffset: var(--ring-length); } }
@media (prefers-reduced-motion: reduce) { .report-ring-fill { animation: none; } }
</style>
