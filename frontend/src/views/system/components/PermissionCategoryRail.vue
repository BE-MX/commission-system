<template>
  <aside class="cat-rail" aria-label="权限业务域导航">
    <button
      type="button"
      class="cat-item cat-all"
      :class="{ active: matrix.activeGroupKey === 'all' }"
      @click="$emit('select', 'all')"
    >
      <span class="cat-name">全部业务域</span>
      <span class="cat-meta">
        <span v-if="!matrix.readonly && matrix.changedCount" class="cat-dot" aria-hidden="true" />
        <span class="cat-count" :class="{ nonzero: matrix.selectedCount > 0 }">
          {{ matrix.selectedCount }}/{{ matrix.totalCount }}
        </span>
      </span>
    </button>

    <div class="cat-divider" />

    <div class="cat-list">
      <button
        v-for="cat in matrix.categoryStats"
        :key="cat.key"
        type="button"
        class="cat-item"
        :class="{
          active: matrix.activeGroupKey === cat.key,
          dimmed: isFiltering && cat.matchedRows === 0,
        }"
        @click="$emit('select', cat.key)"
      >
        <span class="cat-name">{{ cat.label }}</span>
        <span class="cat-meta">
          <span
            v-if="!matrix.readonly && cat.changed > 0"
            class="cat-dot"
            :title="`本域有 ${cat.changed} 项未保存变更`"
          />
          <span v-if="isFiltering && cat.matchedRows > 0" class="cat-match">{{ cat.matchedRows }}</span>
          <span v-else class="cat-count" :class="{ nonzero: cat.selected > 0 }">
            {{ cat.selected }}/{{ cat.total }}
          </span>
        </span>
      </button>
    </div>
  </aside>
</template>

<script setup>
defineProps({
  matrix: { type: Object, required: true },
  isFiltering: { type: Boolean, default: false },
})
defineEmits(['select'])
</script>

<style scoped>
.cat-rail {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--border-color);
  background: var(--toolbar-bg);
  padding: 12px 10px;
  overflow: hidden;
}

.cat-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.cat-divider {
  height: 1px;
  background: var(--border-color);
  margin: 8px 6px;
  flex: none;
}

.cat-item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  text-align: left;
  cursor: pointer;
  transition: background-color var(--motion-fast) ease, color var(--motion-fast) ease, border-color var(--motion-fast) ease;
}

.cat-item.cat-all {
  font-weight: 600;
  color: var(--text-primary);
}

@media (hover: hover) and (pointer: fine) {
  .cat-item:hover {
    background: var(--card-bg);
    color: var(--text-primary);
  }
}

.cat-item.active {
  background: var(--tag-gold-bg);
  border-color: var(--tag-gold-border);
  color: var(--tag-gold-text);
  font-weight: 600;
}

.cat-item.dimmed {
  opacity: 0.45;
}

.cat-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cat-meta {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: none;
}

.cat-dot {
  width: 6px;
  height: 6px;
  border-radius: 9999px;
  background: var(--tag-success-solid);
}

.cat-count {
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}

.cat-count.nonzero {
  color: var(--tag-gold-text);
  font-weight: 600;
}

.cat-match {
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  padding: 0 6px;
  border-radius: 9999px;
  background: var(--tag-info-bg);
  color: var(--tag-info-text);
}

@media (max-width: 900px) {
  .cat-rail {
    border-right: none;
    border-bottom: 1px solid var(--border-color);
    padding: 8px 12px;
    flex-direction: row;
    align-items: center;
    gap: 6px;
    overflow-x: auto;
  }

  .cat-divider {
    width: 1px;
    height: 18px;
    margin: 0 2px;
  }

  .cat-list {
    flex-direction: row;
    overflow-y: visible;
    overflow-x: visible;
    gap: 6px;
  }

  .cat-item {
    width: auto;
    flex: none;
    padding: 5px 10px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cat-item {
    transition: none;
  }
}
</style>
