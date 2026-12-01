<template>
  <div class="navview">
    <div class="navtree-pane">
      <div class="nav-controls">
        <el-input v-model="searchText" placeholder="搜索菜单名称或路径…" clearable>
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="nav-filter-row">
          <div class="nav-pills" role="group" aria-label="菜单可见性筛选">
            <button
              v-for="opt in visOptions"
              :key="opt.key"
              type="button"
              class="nav-pill"
              :class="{ on: visFilter === opt.key }"
              @click="visFilter = opt.key"
            >
              {{ opt.label }}
            </button>
          </div>
          <span class="nav-summary">可见 {{ visiblePageCount }}/{{ totalPageCount }}</span>
        </div>
      </div>

      <div class="navtree">
        <template v-for="group in filteredNavGroups" :key="group.key">
          <div class="nav-group" :class="{ exempt: group.exempt }">{{ group.title }}</div>
          <button
            v-for="page in group.pages"
            :key="page.key"
            type="button"
            class="nav-item"
            :class="{ on: current?.key === page.key }"
            @click="currentKey = page.key"
          >
            <span class="nav-status" :class="page.satisfied ? 'ok' : 'no'">
              {{ page.satisfied ? '✓' : '✗' }}
            </span>
            <span class="nav-title">{{ page.title }}</span>
          </button>
        </template>
        <div v-if="!filteredNavGroups.length" class="nav-empty">
          没有匹配的导航菜单
        </div>
      </div>
    </div>

    <div class="navdetail">
      <template v-if="current">
        <div class="detail-head">
          <div class="pg-line">
            <span class="pg">{{ current.title }}</span>
            <span class="state-badge" :class="current.satisfied ? 'ok' : 'no'">
              {{ current.satisfied ? '✓ 当前勾选可见' : '✗ 当前勾选不可见' }}
            </span>
          </div>
          <div class="path">
            {{ current.groupTitle }} · {{ current.path }}
            <template v-if="current.name"> · {{ current.name }}</template>
          </div>
        </div>

        <div v-if="current.exempt" class="exempt-note">
          此入口不在侧边导航中（豁免登记）：{{ current.note }}
        </div>

        <div class="req-section">
          <div class="req">
            <template v-if="current.required.length">
              满足以下任一权限即可访问该页面{{ canToggle ? '（点击可直接开启或关闭）' : '' }}：
            </template>
            <template v-else-if="current.external">
              外链条目（新标签页打开），无独立权限——可见性跟随所在分组的权限门槛
            </template>
            <template v-else>
              无独立权限要求，所有登录用户可见
            </template>
          </div>

          <div v-if="current.required.length" class="perm-cards">
            <div
              v-for="code in current.required"
              :key="code"
              class="perm-card"
              :class="{ on: selectedSet.has(code) }"
            >
              <button
                type="button"
                class="perm-toggle"
                :disabled="!canToggle"
                :aria-pressed="selectedSet.has(code)"
                @click="onToggle(code)"
              >
                <span class="perm-check" :class="{ on: selectedSet.has(code) }">
                  {{ selectedSet.has(code) ? '✓' : '' }}
                </span>
                <span class="perm-info">
                  <span class="perm-label">{{ displayLabel(code) }}</span>
                  <span class="perm-meta">{{ moduleLabel(code) }} · {{ code }}</span>
                </span>
              </button>
              <button
                type="button"
                class="locate-btn"
                @click="$emit('locate', code)"
              >
                矩阵定位
              </button>
            </div>
          </div>

          <div v-if="current.required.length && !current.satisfied" class="warn-box">
            当前勾选集合未包含上述任一权限，「{{ current.title }}」不会出现在该用户的侧边栏菜单中。
          </div>
        </div>
      </template>

      <div v-else class="detail-empty">
        从左侧选择一个导航菜单项，查看其可见性与所需权限
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { NAV_ENTRIES, MENU_GROUPS } from '@/config/navigation'
import { PREFIX_LABELS } from '../composables/permissionCatalog'

const props = defineProps({
  /** 当前勾选的权限 code 数组 */
  selectedCodes: { type: Array, default: () => [] },
  /** code → 中文 label 映射 */
  labelMap: { type: Object, default: () => ({}) },
  /** 只读模式下不可在预览页直接切换勾选 */
  readonly: { type: Boolean, default: false },
})

const emit = defineEmits(['locate', 'toggle'])

const currentKey = ref(null)
const searchText = ref('')
const visFilter = ref('all')

const visOptions = [
  { key: 'all', label: '全部' },
  { key: 'visible', label: '可见' },
  { key: 'hidden', label: '不可见' },
]

const canToggle = computed(() => !props.readonly)
const selectedSet = computed(() => new Set(props.selectedCodes))

/** 页面可见所需权限：菜单级优先，回退路由级（anyPermission 语义，单权限视为长度 1 的任一） */
function requiredOf(entry) {
  const m = entry.menu || {}
  if (m.anyPermission?.length) return m.anyPermission
  if (m.permission) return [m.permission]
  if (entry.anyPermission?.length) return entry.anyPermission
  if (entry.permission) return [entry.permission]
  return []
}

/** NAV_ENTRIES 之外的权限入口豁免登记（反查视角盲区补齐） */
const EXEMPT_PAGES = [
  {
    key: 'exempt-expo-kiosk',
    title: '展会试戴 Kiosk',
    path: '/expo/kiosk',
    name: 'ExpoKiosk',
    required: ['expo:write'],
    exempt: true,
    note: '展位 iPad 全屏页在 router 顶层注册，取消 expo:write 菜单无变化但展位设备会被拦截',
  },
]

function satisfied(required) {
  if (!required.length) return true
  return required.some(code => selectedSet.value.has(code))
}

function buildPage(entry, groupTitle) {
  const required = requiredOf(entry)
  return {
    key: entry.name || entry.path,
    title: entry.menu?.title || entry.title,
    groupTitle,
    path: entry.path,
    name: entry.name,
    required,
    satisfied: satisfied(required),
    exempt: false,
    external: entry.external === true,
  }
}

const navGroups = computed(() => {
  const groups = []
  const topPages = NAV_ENTRIES.filter(e => e.menu && !e.menu.group && !e.hideInMenu)
  if (topPages.length) {
    groups.push({
      key: '_top',
      title: '顶级入口',
      pages: topPages.map(e => buildPage(e, '顶级入口')),
    })
  }
  for (const [key, group] of Object.entries(MENU_GROUPS)) {
    const pages = NAV_ENTRIES
      .filter(e => e.menu?.group === key && !e.hideInMenu)
      .map(e => buildPage(e, group.title))
    if (pages.length) groups.push({ key, title: group.title, pages })
  }
  groups.push({
    key: '_exempt',
    title: '豁免登记 · 导航之外',
    exempt: true,
    pages: EXEMPT_PAGES.map(p => ({ ...p, groupTitle: '豁免登记', satisfied: satisfied(p.required) })),
  })
  return groups
})

const allPages = computed(() => navGroups.value.flatMap(g => g.pages))
const totalPageCount = computed(() => allPages.value.length)
const visiblePageCount = computed(() => allPages.value.filter(p => p.satisfied).length)

const filteredNavGroups = computed(() => {
  const q = searchText.value.trim().toLowerCase()
  return navGroups.value
    .map(g => ({
      ...g,
      pages: g.pages.filter(p => {
        if (visFilter.value === 'visible' && !p.satisfied) return false
        if (visFilter.value === 'hidden' && p.satisfied) return false
        if (!q) return true
        return p.title.toLowerCase().includes(q)
          || g.title.toLowerCase().includes(q)
          || p.path.toLowerCase().includes(q)
          || p.required.some(c => c.toLowerCase().includes(q) || (props.labelMap[c] || '').toLowerCase().includes(q))
      }),
    }))
    .filter(g => g.pages.length > 0)
})

const current = computed(() => {
  for (const g of filteredNavGroups.value) {
    const hit = g.pages.find(p => p.key === currentKey.value)
    if (hit) return hit
  }
  return filteredNavGroups.value[0]?.pages[0] || null
})

watch(filteredNavGroups, groups => {
  if (!groups.length) return
  const exists = groups.some(g => g.pages.some(p => p.key === currentKey.value))
  if (!exists) currentKey.value = groups[0].pages[0]?.key || null
}, { immediate: true })

function displayLabel(code) {
  return props.labelMap[code] || code
}

function moduleLabel(code) {
  const prefix = String(code || '').split(':')[0]
  return PREFIX_LABELS[prefix] || prefix
}

function onToggle(code) {
  if (!canToggle.value) return
  emit('toggle', code)
}
</script>

<style scoped>
.navview {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  height: 100%;
  min-height: 0;
  background: var(--card-bg);
}

.navtree-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--border-color);
  background: var(--toolbar-bg);
}

.nav-controls {
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.nav-filter-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.nav-pills {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border-radius: 8px;
  background: var(--tag-neutral-bg);
  border: 1px solid var(--border-color);
}

.nav-pill {
  border: none;
  border-radius: 6px;
  background: transparent;
  padding: 3px 9px;
  font-size: 12px;
  color: var(--text-secondary);
  cursor: pointer;
}

.nav-pill.on {
  background: var(--card-bg);
  color: var(--text-primary);
  font-weight: 600;
  box-shadow: var(--card-shadow);
}

.nav-summary {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}

.navtree {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px 10px 16px;
}

.nav-group {
  font-size: 11px;
  font-weight: 700;
  color: var(--tag-gold-text);
  padding: 10px 8px 4px;
}

.nav-group.exempt {
  color: var(--tag-danger-text);
}

.nav-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  font-size: 13px;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  transition: background-color var(--motion-fast) ease, border-color var(--motion-fast) ease;
}

@media (hover: hover) and (pointer: fine) {
  .nav-item:hover {
    background: var(--card-bg);
  }
}

.nav-item.on {
  background: var(--tag-gold-bg);
  border-color: var(--tag-gold-border);
  font-weight: 600;
}

.nav-status {
  width: 16px;
  text-align: center;
  font-weight: 700;
  flex: none;
}

.nav-status.ok {
  color: var(--tag-success-text);
}

.nav-status.no {
  color: var(--border-hover);
}

.nav-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-empty {
  padding: 28px 12px;
  text-align: center;
  font-size: 13px;
  color: var(--text-muted);
}

/* ── 右侧详情 ── */
.navdetail {
  padding: 22px 26px;
  overflow-y: auto;
}

.detail-head {
  padding-bottom: 14px;
  border-bottom: 1px solid var(--border-color);
  margin-bottom: 16px;
}

.pg-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.pg {
  font-size: 16px;
  font-weight: 700;
  color: var(--text-primary);
}

.state-badge {
  font-size: 12px;
  font-weight: 600;
  padding: 2px 10px;
  border-radius: 9999px;
}

.state-badge.ok {
  background: var(--tag-success-bg);
  color: var(--tag-success-text);
  border: 1px solid var(--tag-success-border);
}

.state-badge.no {
  background: var(--tag-neutral-bg);
  color: var(--tag-neutral-text);
  border: 1px solid var(--tag-neutral-border);
}

.path {
  margin-top: 6px;
  font-size: 12px;
  font-family: var(--font-mono);
  color: var(--text-muted);
}

.exempt-note {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--tag-danger-bg);
  border: 1px solid var(--tag-danger-border);
  color: var(--tag-danger-text);
  font-size: 12px;
  line-height: 1.6;
  margin-bottom: 14px;
}

.req {
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 12px;
}

.perm-cards {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.perm-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: 10px;
  background: var(--toolbar-bg);
  transition: background-color var(--motion-fast) ease, border-color var(--motion-fast) ease;
}

.perm-card.on {
  background: var(--tag-gold-bg);
  border-color: var(--tag-gold-border);
}

.perm-toggle {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0;
  border: none;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.perm-toggle:disabled {
  cursor: default;
}

.perm-check {
  width: 18px;
  height: 18px;
  border-radius: 5px;
  border: 1.5px solid var(--border-hover);
  background: var(--card-bg);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
  color: var(--card-bg);
  flex: none;
}

.perm-check.on {
  background: var(--color-primary);
  border-color: var(--color-primary);
}

.perm-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.perm-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.perm-meta {
  font-size: 11px;
  color: var(--text-muted);
  font-family: var(--font-mono);
}

.locate-btn {
  flex: none;
  padding: 5px 10px;
  border: 1px solid var(--border-color);
  border-radius: 7px;
  background: var(--card-bg);
  color: var(--button-primary-text);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.warn-box {
  margin-top: 16px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--tag-warning-bg);
  border: 1px solid var(--tag-warning-border);
  color: var(--tag-warning-text);
  font-size: 12px;
  line-height: 1.6;
}

.detail-empty {
  color: var(--text-muted);
  font-size: 13px;
  padding: 40px 0;
  text-align: center;
}

@media (max-width: 820px) {
  .navview {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 260px minmax(0, 1fr);
  }

  .navtree-pane {
    border-right: none;
    border-bottom: 1px solid var(--border-color);
  }
}

@media (prefers-reduced-motion: reduce) {
  .nav-item,
  .perm-card {
    transition: none;
  }
}
</style>
