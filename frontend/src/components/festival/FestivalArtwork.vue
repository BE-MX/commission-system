<template>
  <svg class="festival-artwork" width="0" height="0" aria-hidden="true">
    <defs>
    <symbol id="festival-i-flake" viewBox="-12 -12 24 24"><path d="M0 0L0.00 -11.00M-2.99 -7.96L0.00 -5.50L2.99 -7.96M0 0L9.53 -5.50M5.39 -6.57L4.76 -2.75L8.39 -1.38M0 0L9.53 5.50M8.39 1.38L4.76 2.75L5.39 6.57M0 0L0.00 11.00M2.99 7.96L0.00 5.50L-2.99 7.96M0 0L-9.53 5.50M-5.39 6.57L-4.76 2.75L-8.39 1.38M0 0L-9.53 -5.50M-8.39 -1.38L-4.76 -2.75L-5.39 -6.57" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" fill="none"/></symbol>
    <symbol id="festival-i-star" viewBox="-10 -10 20 20"><path d="M0 -9 L2.4 -2.4 L9 0 L2.4 2.4 L0 9 L-2.4 2.4 L-9 0 L-2.4 -2.4 Z" fill="currentColor"/></symbol>
    <symbol id="festival-i-sprig" viewBox="0 0 34 20"><g fill="var(--festival-leaf)"><path d="M2 14 Q10 6 20 9 Q12 12 2 14Z"/><path d="M8 18 Q16 8 30 6 Q20 14 8 18Z" fill="var(--festival-green)"/></g><circle cx="20" cy="13" r="2.6" fill="var(--festival-berry)"/><circle cx="24" cy="15" r="2.3" fill="var(--festival-red)"/><circle cx="22.5" cy="10.5" r="2" fill="var(--festival-red-light)"/></symbol>
    <symbol id="festival-i-burst" viewBox="-20 -20 40 40"><path d="M0.00 -7.00L0.00 -17.00M3.50 -6.06L8.50 -14.72M6.06 -3.50L14.72 -8.50M7.00 -0.00L17.00 -0.00M6.06 3.50L14.72 8.50M3.50 6.06L8.50 14.72M0.00 7.00L0.00 17.00M-3.50 6.06L-8.50 14.72M-6.06 3.50L-14.72 8.50M-7.00 0.00L-17.00 0.00M-6.06 -3.50L-14.72 -8.50M-3.50 -6.06L-8.50 -14.72" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" fill="none"/><g fill="currentColor"><circle cx="0.00" cy="-19.00" r="1.1"/><circle cx="9.50" cy="-16.45" r="1.1"/><circle cx="16.45" cy="-9.50" r="1.1"/><circle cx="19.00" cy="-0.00" r="1.1"/><circle cx="16.45" cy="9.50" r="1.1"/><circle cx="9.50" cy="16.45" r="1.1"/><circle cx="0.00" cy="19.00" r="1.1"/><circle cx="-9.50" cy="16.45" r="1.1"/><circle cx="-16.45" cy="9.50" r="1.1"/><circle cx="-19.00" cy="0.00" r="1.1"/><circle cx="-16.45" cy="-9.50" r="1.1"/><circle cx="-9.50" cy="-16.45" r="1.1"/><circle r="2.4"/></g></symbol>
    <linearGradient id="festival-bowA" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--festival-bow-light)"/><stop offset="1" stop-color="var(--festival-bow-red)"/></linearGradient>
    <linearGradient id="festival-bowB" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--festival-ribbon-red)"/><stop offset="1" stop-color="var(--festival-bow-dark)"/></linearGradient>
    <linearGradient id="festival-sledGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--festival-sled-red)"/><stop offset="1" stop-color="var(--festival-ribbon-dark)"/></linearGradient>
    <linearGradient id="festival-giftShade" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="var(--festival-white)" stop-opacity=".18"/><stop offset=".6" stop-color="var(--festival-black)" stop-opacity="0"/><stop offset="1" stop-color="var(--festival-black)" stop-opacity=".28"/></linearGradient>
    <symbol id="festival-i-bow2" viewBox="0 0 120 84">
      <path d="M54 40 L38 80 L48 73 L54 83 L60 42Z M66 40 L82 80 L72 73 L66 83 L60 42Z" fill="url(#festival-bowB)"/>
      <path d="M60 36 C40 6 8 4 11 26 C14 44 40 44 60 36Z" fill="url(#festival-bowA)" stroke="var(--festival-ribbon-dark)" stroke-width="1.5"/>
      <path d="M60 36 C80 6 112 4 109 26 C106 44 80 44 60 36Z" fill="url(#festival-bowA)" stroke="var(--festival-ribbon-dark)" stroke-width="1.5"/>
      <path d="M60 36 C46 24 28 20 22 28 C30 33 46 37 60 36Z M60 36 C74 24 92 20 98 28 C90 33 74 37 60 36Z" fill="var(--festival-ribbon-dark)" opacity=".55"/>
      <path d="M20 16 C28 10 40 12 47 19 M100 16 C92 10 80 12 73 19" fill="none" stroke="var(--festival-white)" stroke-opacity=".5" stroke-width="2.2" stroke-linecap="round"/>
      <rect x="50" y="27" width="20" height="18" rx="6" fill="url(#festival-bowA)" stroke="var(--festival-ribbon-dark)" stroke-width="1.5"/>
      <path d="M54 31 h8" stroke="var(--festival-white)" stroke-opacity=".55" stroke-width="2" stroke-linecap="round"/>
    </symbol>
    <symbol id="festival-i-gift" viewBox="0 0 40 40">
      <path d="M20 11 C14 2 7 5 11 10 C13 12 17 12 20 11Z M20 11 C26 2 33 5 29 10 C27 12 23 12 20 11Z" fill="var(--rib)"/>
      <rect x="5" y="16" width="30" height="20" rx="2" fill="currentColor"/>
      <rect x="5" y="16" width="30" height="20" rx="2" fill="url(#festival-giftShade)"/>
      <rect x="3" y="11" width="34" height="7" rx="1.5" fill="currentColor"/>
      <rect x="3" y="11" width="34" height="2.2" rx="1" fill="var(--festival-white)" opacity=".28"/>
      <rect x="18" y="11" width="4" height="25" fill="var(--rib)"/>
      <circle cx="20" cy="11" r="2.4" fill="var(--rib)"/>
    </symbol>
    <symbol id="festival-i-confetti" viewBox="0 0 6 10"><rect width="6" height="10" rx="1" fill="currentColor"/></symbol>
    </defs>
  </svg>
</template>

<style scoped>
.festival-artwork { position: absolute; overflow: hidden; pointer-events: none; }
</style>
