<template>
  <span v-if="theme" class="festival-logo" :class="{ 'is-collapsed': collapsed, 'is-playing': animate }"
    :data-festival="theme.id" aria-hidden="true">
    <svg v-if="theme.id === 'xmas'" class="festival-logo-main" viewBox="0 0 20 20">
      <use href="#festival-i-star" />
    </svg>
    <svg v-else class="festival-logo-main" viewBox="0 0 40 40">
      <use href="#festival-i-burst" />
    </svg>
    <template v-if="!collapsed">
      <svg v-if="theme.id === 'xmas'" class="festival-logo-secondary" viewBox="0 0 34 20">
        <use href="#festival-i-sprig" />
      </svg>
      <svg v-else class="festival-logo-secondary" viewBox="0 0 40 40">
        <use href="#festival-i-burst" />
      </svg>
    </template>
  </span>
</template>

<script setup>
import { useFestival } from './useFestival'

const { theme } = useFestival()
defineProps({ collapsed: Boolean, animate: Boolean })
</script>

<style scoped>
.festival-logo { position: absolute; inset: 0; pointer-events: none; }
.festival-logo::before {
  content: '';
  position: absolute;
  z-index: -1;
  top: 2px;
  left: 4px;
  width: 60px;
  height: 56px;
  background: radial-gradient(circle, color-mix(in srgb, var(--festival-logo-glow) 45%, transparent), transparent 68%);
}
.festival-logo svg { position: absolute; }
.festival-logo-main { top: 6px; right: 14px; width: 36px; color: var(--festival-gold); }
.festival-logo-secondary { top: 30px; right: 48px; width: 16px; color: var(--festival-cream); opacity: .8; }
[data-festival='xmas'] { --festival-logo-glow: var(--festival-red); }
[data-festival='newyear'] { --festival-logo-glow: var(--festival-gold); }
[data-festival='xmas'] .festival-logo-main { top: 8px; right: 26px; width: 18px; }
[data-festival='xmas'] .festival-logo-secondary { top: 32px; right: 6px; width: 30px; opacity: 1; }
.festival-logo.is-collapsed .festival-logo-main { right: 0; scale: .7; transform-origin: top right; }

@media (min-width: 641px) and (prefers-reduced-motion: no-preference) {
  .is-playing .festival-logo-main {
    animation: festival-logo-burst var(--motion-festival-logo) var(--ease-out-strong) both;
  }
  .is-playing[data-festival='xmas'] .festival-logo-main {
    animation: festival-logo-twinkle var(--motion-festival-logo) var(--ease-out-strong) both;
  }
  .is-playing .festival-logo-secondary {
    animation: festival-logo-reveal var(--motion-sheet) var(--ease-out-strong) var(--motion-base) both;
  }
}
@keyframes festival-logo-burst {
  from { opacity: 0; transform: scale(.4) rotate(-30deg); }
  40% { opacity: 1; }
  to { transform: scale(1) rotate(0); }
}
@keyframes festival-logo-twinkle {
  from { opacity: 0; transform: scale(.8) rotate(-20deg); }
  55% { opacity: 1; transform: scale(1.12) rotate(6deg); }
  to { transform: scale(1) rotate(0); }
}
@keyframes festival-logo-reveal { from { opacity: 0; transform: translateY(4px); } }
</style>
