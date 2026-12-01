<template>
  <div class="perm-workbench" :class="{ readonly: matrix.readonly }">
    <!-- 左侧 12 业务域快速导航 -->
    <PermissionCategoryRail :matrix="matrix" :is-filtering="isFiltering" @select="selectGroup" />

    <!-- 右侧搜索筛选条 + 权限矩阵表 -->
    <div class="matrix-pane">
      <div class="matrix-toolbar">
        <el-input
          v-model="matrix.searchText"
          class="matrix-search"
          placeholder="搜索模块、权限名、业务域或权限码…"
          clearable
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>

        <div class="filter-pills" role="group" aria-label="权限状态筛选">
          <button
            v-for="opt in statusOptions"
            :key="opt.key"
            type="button"
            class="pill"
            :class="{ on: matrix.statusFilter === opt.key }"
            @click="matrix.statusFilter = opt.key"
          >
            {{ opt.label }}
            <span v-if="opt.badge != null" class="pill-badge">{{ opt.badge }}</span>
          </button>
        </div>

        <div class="toolbar-spacer" />

        <button
          v-if="treeGroups.length > 1 && !searching"
          type="button"
          class="util-btn"
          @click="toggleExpandAll"
        >
          {{ allGroupsFolded ? '展开分组' : '收起分组' }}
        </button>

        <button
          type="button"
          class="util-btn"
          :class="{ on: matrix.showCodes }"
          :aria-pressed="matrix.showCodes"
          @click="matrix.showCodes = !matrix.showCodes"
        >
          编码
        </button>
      </div>

      <div ref="scrollRef" class="matrix-scroll">
        <table class="perm-matrix">
          <thead>
            <tr>
              <th class="col-mod">
                <div class="th-mod">
                  <span>功能模块</span>
                  <button
                    v-if="!matrix.readonly"
                    type="button"
                    class="cb"
                    :class="matrix.allState"
                    :aria-checked="ariaChecked(matrix.allState)"
                    role="checkbox"
                    aria-label="切换当前视图全部权限"
                    @click="matrix.toggleAll()"
                  />
                </div>
              </th>
              <th v-for="col in columns" :key="col.key" class="col-std">
                <div class="th-col">
                  <span>{{ col.label }}</span>
                  <button
                    v-if="!matrix.readonly"
                    type="button"
                    class="cb"
                    :class="matrix.colState(col.key)"
                    :aria-checked="ariaChecked(matrix.colState(col.key))"
                    role="checkbox"
                    :aria-label="`切换当前视图全部${col.label}权限`"
                    @click="matrix.toggleCol(col.key)"
                  />
                </div>
              </th>
              <th class="col-special">
                <div class="th-special">
                  <span>数据范围与专项操作</span>
                  <span class="legend">
                    <i class="legend-dot scope" />范围
                    <i class="legend-dot action" />专项
                  </span>
                </div>
              </th>
            </tr>
          </thead>

          <tbody>
            <template v-for="group in treeGroups" :key="group.key">
              <tr class="grp" @click="toggleFoldGroup(group.key)">
                <td :colspan="columns.length + 2">
                  <div class="grp-line">
                    <span class="chev" :class="{ open: isGroupOpen(group.key) }" />
                    <span class="grp-name">{{ group.label }}</span>
                    <span class="gcnt">已启用 {{ groupSelected(group) }} / {{ groupTotal(group) }}</span>
                    <span v-if="!matrix.readonly && groupChanged(group) > 0" class="gchg">
                      变更 {{ groupChanged(group) }}
                    </span>
                    <button
                      v-if="!matrix.readonly"
                      type="button"
                      class="cb grp-cb"
                      :class="matrix.rowsState(group.rows)"
                      :aria-checked="ariaChecked(matrix.rowsState(group.rows))"
                      role="checkbox"
                      :aria-label="`切换${group.label}全部权限`"
                      @click.stop="matrix.toggleRows(group.rows)"
                    />
                  </div>
                </td>
              </tr>

              <template v-if="isGroupOpen(group.key)">
                <tr
                  v-for="item in group.visible"
                  :key="item.row.prefix"
                  :data-prefix="item.row.prefix"
                  :class="{
                    'child-row': item.depth > 0,
                    'focused-row': matrix.focusedPrefix === item.row.prefix,
                    'changed-row': !matrix.readonly && matrix.rowHasChanges(item.row),
                  }"
                >
                  <td class="col-mod" :class="{ child: item.depth > 0 }">
                    <div class="mod-cell">
                      <button
                        v-if="item.childCount"
                        type="button"
                        class="chev-btn"
                        :aria-expanded="item.open"
                        :aria-label="item.open ? '收起子模块' : '展开子模块'"
                        @click="toggleFoldDomain(item.row.prefix)"
                      >
                        <span class="chev" :class="{ open: item.open }" />
                      </button>
                      <span v-else-if="!item.depth" class="chev-slot" />
                      <span v-else class="tree-tick" aria-hidden="true" />

                      <div class="mod-title">
                        <span class="nm">{{ item.row.label }}</span>
                        <span
                          v-if="item.childCount && !item.open"
                          class="fold-hint"
                          @click="toggleFoldDomain(item.row.prefix)"
                        >+{{ item.childCount }} 子项</span>
                        <span v-if="matrix.showCodes" class="mod-code">{{ item.row.prefix }}</span>
                      </div>

                      <span class="cnt" :class="{ active: matrix.rowSelectedCount(item.row) > 0 }">
                        {{ matrix.rowSelectedCount(item.row) }}/{{ item.row.perms.length }}
                      </span>

                      <button
                        v-if="!matrix.readonly"
                        type="button"
                        class="cb"
                        :class="matrix.rowState(item.row)"
                        :aria-checked="ariaChecked(matrix.rowState(item.row))"
                        role="checkbox"
                        :aria-label="`切换${item.row.label}全部权限`"
                        @click="onToggleRow(item)"
                      />
                    </div>
                  </td>

                  <td v-for="col in columns" :key="col.key" class="col-std">
                    <el-tooltip
                      v-if="item.row.cells[col.key]"
                      :content="cellTip(item.row.cells[col.key])"
                      placement="top"
                      :show-after="220"
                    >
                      <button
                        type="button"
                        class="cb"
                        :class="[
                          {
                            on: matrix.isSelected(item.row.cells[col.key]),
                            diff: matrix.isTemplateDiff(item.row.cells[col.key]),
                          },
                          diffClass(item.row.cells[col.key]),
                        ]"
                        :aria-checked="matrix.isSelected(item.row.cells[col.key]) ? 'true' : 'false'"
                        role="checkbox"
                        :aria-label="cellTip(item.row.cells[col.key])"
                        :disabled="matrix.readonly"
                        @click="matrix.toggleCell(item.row.cells[col.key])"
                      />
                    </el-tooltip>
                    <span v-else class="na" aria-hidden="true">—</span>
                  </td>

                  <td class="col-special">
                    <div v-if="item.row.specials.length" class="special-list">
                      <el-tooltip
                        v-for="p in item.row.specials"
                        :key="p.id"
                        :content="cellTip(p)"
                        placement="top"
                        :show-after="220"
                      >
                        <button
                          type="button"
                          class="chip"
                          :class="[
                            {
                              on: matrix.isSelected(p),
                              scope: isDataScopePerm(p),
                              diff: matrix.isTemplateDiff(p),
                            },
                            diffClass(p),
                          ]"
                          :aria-pressed="matrix.isSelected(p)"
                          :disabled="matrix.readonly"
                          @click="matrix.toggleCell(p)"
                        >
                          <span class="chip-mark" aria-hidden="true">{{ matrix.isSelected(p) ? '✓' : '+' }}</span>
                          <span class="chip-text">{{ specialChipLabel(p) }}</span>
                          <i class="chip-kind">{{ isDataScopePerm(p) ? '范围' : '专项' }}</i>
                          <code v-if="matrix.showCodes" class="chip-code">{{ p.code.split(':')[1] }}</code>
                        </button>
                      </el-tooltip>
                    </div>
                    <span v-else class="none">—</span>
                  </td>
                </tr>
              </template>
            </template>

            <tr v-if="!treeGroups.length">
              <td :colspan="columns.length + 2" class="empty-cell">
                <div class="empty-box">
                  <p class="empty-text">{{ emptyText }}</p>
                  <button
                    v-if="isFiltering || matrix.activeGroupKey !== 'all'"
                    type="button"
                    class="empty-reset"
                    @click="clearFilters"
                  >
                    清空筛选查看全部
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import PermissionCategoryRail from './PermissionCategoryRail.vue'
import {
  MATRIX_COLUMNS,
  PAGE_PARENTS,
  isDataScopePerm,
  specialChipLabel,
} from '../composables/usePermissionMatrix'

const props = defineProps({
  matrix: { type: Object, required: true },
})

const columns = MATRIX_COLUMNS
const scrollRef = ref(null)

// ── 折叠状态（纯视图态）──────────────────────────────────
const foldedGroups = ref(new Set())
const foldedDomains = ref(new Set())
const searching = computed(() => !!(props.matrix.searchText || '').trim())
const isFiltering = computed(() => searching.value || props.matrix.statusFilter !== 'all')

const statusOptions = computed(() => {
  const list = [
    { key: 'all', label: '全部' },
    { key: 'selected', label: '已开启', badge: props.matrix.selectedCount },
    { key: 'unselected', label: '未开启' },
  ]
  if (!props.matrix.readonly && props.matrix.changedCount > 0) {
    list.push({ key: 'changed', label: '本次变更', badge: props.matrix.changedCount })
  }
  return list
})

const emptyText = computed(() => {
  if (searching.value) return `没有匹配「${props.matrix.searchText}」的模块或权限`
  if (props.matrix.statusFilter === 'selected') return '当前筛选范围内尚未开启任何权限'
  if (props.matrix.statusFilter === 'changed') return '当前没有未保存的权限变更'
  return '当前分组下暂无权限'
})

function selectGroup(key) {
  props.matrix.activeGroupKey = key
  props.matrix.focusedPrefix = ''
  if (scrollRef.value) scrollRef.value.scrollTop = 0
}

function clearFilters() {
  props.matrix.searchText = ''
  props.matrix.statusFilter = 'all'
  props.matrix.activeGroupKey = 'all'
  props.matrix.focusedPrefix = ''
}

function toggleFoldGroup(key) {
  if (searching.value) return
  const next = new Set(foldedGroups.value)
  next.has(key) ? next.delete(key) : next.add(key)
  foldedGroups.value = next
}

function toggleFoldDomain(prefix) {
  if (searching.value) return
  const next = new Set(foldedDomains.value)
  next.has(prefix) ? next.delete(prefix) : next.add(prefix)
  foldedDomains.value = next
}

const allGroupsFolded = computed(() =>
  treeGroups.value.length > 0 && treeGroups.value.every(g => foldedGroups.value.has(g.key)))

function toggleExpandAll() {
  if (allGroupsFolded.value) {
    foldedGroups.value = new Set()
  } else {
    foldedGroups.value = new Set(treeGroups.value.map(g => g.key))
  }
}

/** 勾选父域行时若子页折叠着，自动展开——避免“以为勾了整域”的误读 */
function onToggleRow(item) {
  props.matrix.toggleRow(item.row)
  if (item.childCount && !item.open) toggleFoldDomain(item.row.prefix)
}

function isGroupOpen(key) {
  if (searching.value || props.matrix.activeGroupKey !== 'all') return true
  return !foldedGroups.value.has(key)
}

/** 分组 → 树状可见行（父行在前，PAGE_PARENTS 子行缩进挂载） */
const treeGroups = computed(() => props.matrix.filteredGroups.map(g => {
  const nodeByPrefix = new Map(g.rows.map(r => [r.prefix, { row: r, children: [] }]))
  const top = []
  for (const r of g.rows) {
    const parent = PAGE_PARENTS[r.prefix]
    if (parent && nodeByPrefix.has(parent)) {
      nodeByPrefix.get(parent).children.push(nodeByPrefix.get(r.prefix))
    } else {
      top.push(nodeByPrefix.get(r.prefix))
    }
  }
  const visible = []
  for (const n of top) {
    const open = searching.value || !foldedDomains.value.has(n.row.prefix)
    visible.push({ row: n.row, depth: 0, childCount: n.children.length, open })
    if (open) {
      n.children.forEach(c => visible.push({ row: c.row, depth: 1, childCount: 0, open: true }))
    }
  }
  return { key: g.key, label: g.label, rows: g.rows, visible }
}))

// 从导航预览跳转定位时，自动展开父模块并滚到目标行
watch(() => props.matrix.focusedPrefix, async prefix => {
  if (!prefix) return
  const parent = PAGE_PARENTS[prefix]
  if (parent && foldedDomains.value.has(parent)) {
    const next = new Set(foldedDomains.value)
    next.delete(parent)
    foldedDomains.value = next
  }
  await nextTick()
  const el = scrollRef.value?.querySelector(`tr[data-prefix="${prefix}"]`)
  el?.scrollIntoView({ block: 'center' })
})

function groupSelected(group) {
  return group.rows.reduce((sum, r) => sum + props.matrix.rowSelectedCount(r), 0)
}

function groupTotal(group) {
  return group.rows.reduce((sum, r) => sum + r.perms.length, 0)
}

function groupChanged(group) {
  return group.rows.reduce((sum, r) => sum + props.matrix.rowChangedCount(r), 0)
}

function diffClass(perm) {
  const state = props.matrix.permDiffState(perm)
  if (state === 'added') return 'is-added'
  if (state === 'removed') return 'is-removed'
  return ''
}

function ariaChecked(state) {
  if (state === 'on') return 'true'
  if (state === 'half') return 'mixed'
  return 'false'
}

function cellTip(perm) {
  const scopeTag = isDataScopePerm(perm) ? '数据范围' : (perm.kind === 'page' ? '页面访问' : '功能操作')
  return `${perm.label || specialChipLabel(perm)} · ${perm.code}（${scopeTag}）`
}
</script>

<style scoped>
.perm-workbench {
  display: grid;
  grid-template-columns: 224px minmax(0, 1fr);
  height: 100%;
  min-height: 0;
  background: var(--card-bg);
}

/* ── 右侧工作区 ── */
.matrix-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background: var(--card-bg);
}

.matrix-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--border-color);
  background: var(--card-bg);
  flex-wrap: wrap;
}

.matrix-search {
  width: 260px;
  max-width: 100%;
}

.filter-pills {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border-radius: 9px;
  background: var(--tag-neutral-bg);
  border: 1px solid var(--border-color);
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--motion-fast) ease, color var(--motion-fast) ease;
}

.pill.on {
  background: var(--card-bg);
  color: var(--text-primary);
  font-weight: 600;
  box-shadow: var(--card-shadow);
}

.pill-badge {
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  padding: 0 5px;
  border-radius: 9999px;
  background: var(--tag-gold-bg);
  color: var(--tag-gold-text);
}

.toolbar-spacer {
  flex: 1;
}

.util-btn {
  padding: 5px 10px;
  border: 1px solid var(--border-color);
  border-radius: 7px;
  background: var(--card-bg);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--motion-fast) ease, border-color var(--motion-fast) ease, color var(--motion-fast) ease;
}

.util-btn.on {
  background: var(--tag-gold-bg);
  border-color: var(--tag-gold-border);
  color: var(--tag-gold-text);
  font-weight: 600;
}

/* ── 矩阵表格 ── */
.matrix-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.perm-matrix {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 13px;
  color: var(--text-primary);
}

.perm-matrix th,
.perm-matrix td {
  border-bottom: 1px solid var(--border-color);
  padding: 9px 10px;
  vertical-align: middle;
}

.perm-matrix thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--table-header-bg);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  border-bottom: 1px solid var(--border-hover);
}

.col-mod {
  min-width: 240px;
  width: 260px;
  text-align: left;
  padding-left: 16px;
}

.col-std {
  width: 68px;
  min-width: 64px;
  text-align: center;
}

.col-special {
  min-width: 240px;
  text-align: left;
}

.th-mod {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.th-col {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
}

.th-special {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.legend {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  font-weight: 500;
  color: var(--text-muted);
}

.legend-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 9999px;
  margin-right: 3px;
}

.legend-dot.scope {
  background: var(--tag-info-solid);
}

.legend-dot.action {
  background: var(--tag-gold-solid);
}

/* ── 分组条 ── */
tr.grp td {
  background: var(--color-gold-soft);
  padding: 0;
  cursor: pointer;
  user-select: none;
}

.grp-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 16px;
}

.grp-name {
  font-size: 12px;
  font-weight: 700;
  color: var(--tag-gold-text);
}

.gcnt {
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}

.gchg {
  font-size: 11px;
  font-weight: 600;
  padding: 1px 7px;
  border-radius: 9999px;
  background: var(--tag-success-bg);
  color: var(--tag-success-text);
}

.grp-cb {
  margin-left: auto;
}

/* ── 模块行与树状缩进 ── */
.perm-matrix tbody tr:not(.grp):hover {
  background: var(--table-row-hover);
}

.perm-matrix tbody tr.changed-row td:first-child {
  box-shadow: inset 3px 0 0 var(--tag-success-solid);
}

.perm-matrix tbody tr.focused-row {
  background: var(--tag-gold-bg);
}

.mod-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.mod-title {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: baseline;
  gap: 6px;
  flex-wrap: wrap;
}

.nm {
  font-weight: 600;
  color: var(--text-primary);
}

td.col-mod.child .nm {
  font-weight: 400;
  color: var(--text-secondary);
}

.mod-code {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
}

.cnt {
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
  flex: none;
  margin-right: 4px;
}

.cnt.active {
  color: var(--tag-gold-text);
  font-weight: 600;
}

.chev-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  cursor: pointer;
  flex: none;
}

.chev {
  width: 0;
  height: 0;
  border-top: 4px solid transparent;
  border-bottom: 4px solid transparent;
  border-left: 5px solid var(--text-muted);
  display: inline-block;
  flex: none;
  transition: transform var(--motion-fast) var(--ease-out-strong);
}

.chev.open {
  transform: rotate(90deg);
}

.chev-slot {
  display: inline-block;
  width: 18px;
  flex: none;
}

.tree-tick {
  display: inline-block;
  width: 10px;
  height: 10px;
  margin: 0 2px 4px 12px;
  border-left: 1.5px solid var(--border-hover);
  border-bottom: 1.5px solid var(--border-hover);
  border-bottom-left-radius: 4px;
  flex: none;
}

.fold-hint {
  font-size: 11px;
  color: var(--tag-gold-text);
  background: var(--tag-gold-bg);
  border-radius: 9999px;
  padding: 0 7px;
  cursor: pointer;
  user-select: none;
}

/* ── 三态 Checkbox ── */
.cb {
  display: inline-block;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 1.5px solid var(--border-hover);
  border-radius: 5px;
  position: relative;
  vertical-align: middle;
  background: var(--card-bg);
  cursor: pointer;
  flex: none;
  transition: transform var(--motion-press) var(--ease-out-strong),
    background-color var(--motion-fast) ease,
    border-color var(--motion-fast) ease;
}

.cb:focus-visible {
  outline: 2px solid var(--button-primary);
  outline-offset: 2px;
}

.perm-workbench:not(.readonly) .cb:active {
  transform: scale(0.9);
}

.cb.on {
  background: var(--color-primary);
  border-color: var(--color-primary);
}

.cb.on::after {
  content: "";
  position: absolute;
  left: 5px;
  top: 2px;
  width: 4px;
  height: 8px;
  border: solid var(--card-bg);
  border-width: 0 2px 2px 0;
  transform: rotate(40deg);
}

.cb.half {
  background: var(--tag-gold-bg);
  border-color: var(--color-primary);
}

.cb.half::after {
  content: "";
  position: absolute;
  left: 3px;
  top: 6.5px;
  width: 9px;
  height: 2px;
  background: var(--color-primary);
}

.cb.diff {
  box-shadow: 0 0 0 2px var(--tag-gold-border);
}

.cb.is-added {
  box-shadow: 0 0 0 2px var(--tag-success-border);
}

.cb.is-removed {
  border-color: var(--tag-danger-solid);
  border-style: dashed;
  box-shadow: 0 0 0 2px var(--tag-danger-bg);
}

.na,
.none {
  color: var(--border-hover);
  font-size: 12px;
}

/* ── 专项 / 数据范围 Chip ── */
.special-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--border-color);
  border-radius: 9999px;
  background: var(--tag-neutral-bg);
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.35;
  cursor: pointer;
  user-select: none;
  transition: transform var(--motion-press) var(--ease-out-strong),
    background-color var(--motion-fast) ease,
    border-color var(--motion-fast) ease,
    color var(--motion-fast) ease;
}

.chip:focus-visible {
  outline: 2px solid var(--button-primary);
  outline-offset: 2px;
}

.perm-workbench:not(.readonly) .chip:active {
  transform: scale(0.96);
}

.chip-mark {
  font-size: 11px;
  font-weight: 700;
  opacity: 0.7;
}

.chip-kind {
  font-style: normal;
  font-size: 10px;
  font-weight: 600;
  padding: 0 5px;
  border-radius: 9999px;
  background: var(--card-bg);
  color: var(--text-muted);
}

.chip-code {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--text-muted);
}

/* 专项动作开启态（暖金） */
.chip.on {
  border-color: var(--tag-gold-border);
  background: var(--tag-gold-bg);
  color: var(--tag-gold-text);
  font-weight: 600;
}

.chip.on .chip-mark {
  opacity: 1;
}

.chip.on .chip-kind {
  background: var(--card-bg);
  color: var(--tag-gold-text);
}

/* 数据范围未开提示 + 开启态（电光蓝，清晰区分高影响读范围） */
.chip.scope .chip-kind {
  background: var(--tag-info-bg);
  color: var(--tag-info-text);
}

.chip.scope.on {
  border-color: var(--tag-info-border);
  background: var(--tag-info-bg);
  color: var(--tag-info-text);
}

.chip.scope.on .chip-kind {
  background: var(--card-bg);
  color: var(--tag-info-text);
}

.chip.diff {
  box-shadow: 0 0 0 2px var(--tag-gold-border);
}

.chip.is-added {
  box-shadow: 0 0 0 2px var(--tag-success-border);
}

.chip.is-removed {
  border-color: var(--tag-danger-border);
  border-style: dashed;
  background: var(--tag-danger-bg);
  color: var(--tag-danger-text);
}

.perm-workbench.readonly .cb,
.perm-workbench.readonly .chip {
  cursor: default;
}

/* ── 空态 ── */
.empty-cell {
  border-bottom: none;
  padding: 40px 16px;
}

.empty-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.empty-text {
  margin: 0;
  color: var(--text-muted);
  font-size: 13px;
}

.empty-reset {
  padding: 5px 14px;
  border: 1px solid var(--tag-gold-border);
  border-radius: 8px;
  background: var(--tag-gold-bg);
  color: var(--tag-gold-text);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

/* ── 窄屏自适应：左侧导航转为顶部横向滚动条 ── */
@media (max-width: 900px) {
  .perm-workbench {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr);
  }
}

@media (prefers-reduced-motion: reduce) {
  .pill,
  .util-btn,
  .chev,
  .cb,
  .chip {
    transition: none;
  }

  .perm-workbench:not(.readonly) .cb:active,
  .perm-workbench:not(.readonly) .chip:active {
    transform: none;
  }
}
</style>
