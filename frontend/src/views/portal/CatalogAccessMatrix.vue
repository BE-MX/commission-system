<script setup>
import { CATALOG_GRADES, UNCLASSIFIED } from './catalogAccessDraft.mjs'

const props = defineProps({
  families: { type: Array, required: true },
  interactive: Boolean,
  family: { type: String, default: '' },
  grade: { type: String, default: '' },
  delta: { type: Map, default: () => new Map() },
  label: { type: String, default: '系列与等级授权分布' },
})
const emit = defineEmits(['filter'])
const codeOf = group => group.code || UNCLASSIFIED
const spansGrades = group => 'unclassified' in group.cells
const cellKeys = group => spansGrades(group) ? ['unclassified'] : Object.keys(CATALOG_GRADES)
const filterGrade = grade => grade === 'unclassified' ? '' : grade
const cell = (group, grade) => group.cells[grade]
const change = (group, grade) => props.delta.get(`${codeOf(group)}|${grade}`)
const active = (group, grade = '') => props.family === codeOf(group) && props.grade === grade
const filter = (group, grade = '') => emit('filter', active(group, grade) ? '' : codeOf(group), active(group, grade) ? '' : grade)
function changeLabel(group, grade) {
  const diff = change(group, grade)
  return [diff?.added ? `+${diff.added}` : '', diff?.removed ? `−${diff.removed}` : ''].filter(Boolean).join(' ')
}
</script>

<template>
  <div v-if="families.length" class="catalog-matrix-scroll" tabindex="0" :aria-label="label">
    <table class="catalog-matrix" :class="{ 'catalog-matrix--workspace': interactive }">
      <thead>
        <tr><th scope="col">系列</th><th v-for="label in CATALOG_GRADES" :key="label" scope="col">{{ label }}</th></tr>
      </thead>
      <tbody>
        <tr v-for="group in families" :key="codeOf(group)">
          <th scope="row">
            <button v-if="interactive" class="matrix-name" type="button" :aria-pressed="active(group)" @click="filter(group)">{{ group.name }}</button>
            <span v-else class="matrix-truncate" :title="group.name">{{ group.name }}</span>
            <span v-if="group.status === 'disabled'" class="matrix-disabled" title="客户前台在「其他」中显示这些商品">系列未启用</span>
          </th>
          <td v-for="gradeKey in cellKeys(group)" :key="gradeKey" :colspan="spansGrades(group) ? 3 : 1">
            <button v-if="interactive && cell(group, gradeKey)" class="matrix-cell" type="button"
              :aria-label="!$slots.cell ? `${group.name} ${CATALOG_GRADES[gradeKey] || ''}，已授权 ${cell(group, gradeKey).granted} 项，共 ${cell(group, gradeKey).total} 项` : undefined"
              :aria-pressed="active(group, filterGrade(gradeKey))" @click="filter(group, filterGrade(gradeKey))">
              <slot name="cell" :group="group" :grade="gradeKey" :cell="cell(group, gradeKey)">
                <span>{{ cell(group, gradeKey).granted }} / {{ cell(group, gradeKey).total }} <small>{{ changeLabel(group, gradeKey) }}</small></span>
              </slot>
              <progress :value="cell(group, gradeKey).granted" :max="cell(group, gradeKey).total" aria-hidden="true" />
            </button>
            <span v-else-if="cell(group, gradeKey)" class="matrix-count">{{ cell(group, gradeKey).granted }}</span>
            <span v-else class="matrix-empty" aria-label="无商品">—</span>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
  <p v-else class="matrix-no-data">暂无在售授权商品</p>
</template>

<style scoped>
.catalog-matrix-scroll { max-width: 100%; overflow: auto; }
.catalog-matrix { width: 100%; table-layout: fixed; border-collapse: separate; border-spacing: 4px 3px; text-align: center; font-size: 12px; }
.catalog-matrix th { color: var(--text-secondary); font-weight: 600; }
.catalog-matrix th:first-child { width: 43%; text-align: left; }
.catalog-matrix--workspace { min-width: 460px; }
.catalog-matrix--workspace th:first-child { width: 200px; }
.catalog-matrix td { padding: 0; }
.matrix-truncate { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.matrix-name { width: 100%; text-align: left; background: transparent; border: 0; color: var(--text-primary); padding: 4px 6px; cursor: pointer; font: inherit; overflow-wrap: anywhere; }
.matrix-disabled { display: inline-block; margin: 0 0 2px 5px; color: var(--text-tertiary); font-size: 11px; }
.matrix-cell, .matrix-count, .matrix-empty { display: block; padding: 3px 6px; border-radius: 5px; }
.matrix-cell { width: 100%; border: 1px solid var(--border-color); background: var(--card-bg); color: var(--text-primary); font: inherit; cursor: pointer; }
.matrix-cell small, .matrix-name[aria-pressed="true"] { color: var(--color-primary-text); }
.matrix-name[aria-pressed="true"], .matrix-cell[aria-pressed="true"] { background: var(--color-primary-light); }
.matrix-cell[aria-pressed="true"] { border-color: var(--color-primary); }
.matrix-count { background: var(--color-primary-light); }
.matrix-empty { border: 1px dashed var(--border-color); color: var(--text-tertiary); }
.matrix-no-data { color: var(--text-secondary); }
progress { display: block; width: 100%; height: 3px; margin-top: 3px; accent-color: var(--color-primary); }
@media (max-width: 600px) {
  .catalog-matrix--workspace th:first-child { width: 124px; }
}
</style>
