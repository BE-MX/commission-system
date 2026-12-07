<template>
  <nav class="navigation-tabs" aria-label="已打开页面" :data-festival="festivalTheme?.id">
    <div ref="tabStrip" class="tab-strip" role="tablist">
      <div
        v-for="tab in tabs"
        :key="tab.key"
        class="page-tab"
        :class="{ 'is-active': tab.key === activeKey }"
        :title="tab.title"
      >
        <button
          :id="getTabButtonId(tab.key)"
          :ref="element => setTabElement(tab.key, element)"
          class="tab-select"
          type="button"
          role="tab"
          :aria-selected="tab.key === activeKey"
          :aria-controls="tab.key === activeKey ? getTabPanelId(tab.key) : undefined"
          :tabindex="tab.key === activeKey ? 0 : -1"
          @click="$emit('select', tab.key)"
          @keydown="handleTabKeydown($event, tab.key)"
        >
          <svg v-if="festivalTheme && tab.key === activeKey" class="tab-festival-icon" aria-hidden="true"
            :viewBox="festivalTheme.id === 'xmas' ? '0 0 20 20' : '0 0 40 40'">
            <use :href="festivalTheme.id === 'xmas' ? '#festival-i-star' : '#festival-i-burst'" />
          </svg>
          <span v-else class="tab-dot" aria-hidden="true"></span>
          <span class="tab-title">{{ tab.title }}</span>
        </button>
        <button
          v-if="tab.closable"
          class="tab-close"
          type="button"
          :aria-label="`关闭${tab.title}`"
          @click.stop="$emit('close', tab.key)"
        >
          <el-icon><Close /></el-icon>
        </button>
      </div>
    </div>
  </nav>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onBeforeUpdate, onMounted, ref, watch } from 'vue'
import { Close } from '@element-plus/icons-vue'
import { getTabButtonId, getTabPanelId } from './navigationTabState'
import { useFestival } from '@/components/festival/useFestival'

const { theme: festivalTheme } = useFestival()

const props = defineProps({
  tabs: { type: Array, required: true },
  activeKey: { type: String, required: true },
})

const emit = defineEmits(['select', 'close'])

const tabElements = new Map()
const tabStrip = ref(null)
let stripResizeObserver

function setTabElement(key, element) {
  if (element) tabElements.set(key, element)
}

function handleTabKeydown(event, key) {
  const currentIndex = props.tabs.findIndex(tab => tab.key === key)
  if (currentIndex === -1) return

  let targetIndex = null
  if (event.key === 'ArrowRight') targetIndex = (currentIndex + 1) % props.tabs.length
  else if (event.key === 'ArrowLeft') targetIndex = (currentIndex - 1 + props.tabs.length) % props.tabs.length
  else if (event.key === 'Home') targetIndex = 0
  else if (event.key === 'End') targetIndex = props.tabs.length - 1

  if (targetIndex == null) return
  event.preventDefault()
  const targetKey = props.tabs[targetIndex].key
  tabElements.get(targetKey)?.focus()
  emit('select', targetKey)
}

onBeforeUpdate(() => tabElements.clear())

function revealActiveTab() {
  // Reveal the whole tab so its close button remains reachable on narrow screens.
  tabElements.get(props.activeKey)?.closest('.page-tab')?.scrollIntoView({
    behavior: 'instant',
    block: 'nearest',
    inline: 'nearest',
  })
}

watch(() => props.activeKey, async () => {
  await nextTick()
  revealActiveTab()
}, { immediate: true })

onMounted(() => {
  stripResizeObserver = new ResizeObserver(revealActiveTab)
  stripResizeObserver.observe(tabStrip.value)
})
onBeforeUnmount(() => stripResizeObserver?.disconnect())
</script>

<style scoped>
.navigation-tabs {
  min-width: 0;
  flex-shrink: 0;
  padding: 7px 18px 0;
  background: transparent;
}
.tab-strip {
  display: flex;
  min-width: 0;
  gap: 5px;
  overflow-x: auto;
  overscroll-behavior-x: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--scrollbar-thumb) transparent;
}
.page-tab {
  position: relative;
  display: inline-flex;
  min-width: 112px;
  max-width: 210px;
  height: 36px;
  flex: 0 0 auto;
  align-items: center;
  padding: 0 6px 0 0;
  border: 1px solid transparent;
  border-bottom: 0;
  border-radius: 9px 9px 0 0;
  color: var(--text-secondary);
  background: transparent;
  transition: color 0.18s ease, background-color 0.18s ease, border-color 0.18s ease;
}
.page-tab:hover { color: var(--text-primary); background: var(--color-primary-light); }
.page-tab.is-active {
  color: var(--color-primary-text);
  border-color: var(--dash-glass-nav-border);
  background: var(--dash-glass-bg-strong);
  box-shadow: inset 0 2px 0 var(--color-primary);
}
.tab-select {
  display: inline-flex;
  min-width: 0;
  height: 100%;
  flex: 1;
  align-items: center;
  gap: 7px;
  padding: 0 4px 0 10px;
  border: 0;
  color: inherit;
  background: transparent;
  font-family: var(--font-display);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.tab-select:focus-visible { outline: 2px solid var(--color-primary); outline-offset: -2px; border-radius: 7px; }
.tab-dot {
  width: 6px;
  height: 6px;
  flex: 0 0 6px;
  border-radius: 50%;
  background: var(--text-muted);
  opacity: 0.45;
}
.is-active .tab-dot { background: var(--color-primary); opacity: 1; }
.navigation-tabs[data-festival='xmas'] {
  --festival-tab-line: repeating-linear-gradient(90deg, var(--festival-red) 0 10px, var(--festival-green) 10px 20px);
  --festival-tab-icon: var(--festival-red);
}
.navigation-tabs[data-festival='newyear'] {
  --festival-tab-line: linear-gradient(90deg, var(--festival-amber), var(--festival-gold), var(--festival-cream), var(--festival-gold), var(--festival-amber));
  --festival-tab-icon: var(--festival-gold-ink);
}
.navigation-tabs[data-festival] .page-tab::before {
  content: '';
  position: absolute;
  inset: 0 8px auto;
  height: 1px;
  border-radius: 1px;
  background: var(--festival-tab-line);
  opacity: .45;
  pointer-events: none;
}
.navigation-tabs[data-festival] .page-tab.is-active { box-shadow: none; }
.navigation-tabs[data-festival] .page-tab.is-active::before {
  inset-inline: -1px;
  height: 2px;
  border-radius: 9px 9px 0 0;
  opacity: 1;
}
.tab-festival-icon { width: 12px; height: 12px; flex: none; color: var(--festival-tab-icon); pointer-events: none; }
.tab-title { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
.tab-close {
  display: inline-flex;
  width: 18px;
  height: 18px;
  flex: 0 0 18px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11px;
}
.tab-close:hover { color: var(--color-danger); background: var(--color-danger-bg); }
.tab-close:focus-visible { outline: 1px solid var(--color-primary); outline-offset: 1px; }

@media (max-width: 640px) {
  .navigation-tabs { padding-inline: 8px; }
  .page-tab { min-width: 96px; max-width: 160px; }
}
@media (prefers-reduced-motion: reduce) {
  .page-tab { transition: none; }
}
</style>
