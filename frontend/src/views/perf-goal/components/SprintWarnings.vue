<template>
  <div class="pg-card pg-sprint-summary" :class="{ 'pg-sprint-attention': warnings.length }">
    <div class="pg-card-title"><h2>{{ warnings.length ? `需关注 ${warnings.length} 项` : '进度提醒' }}</h2><span v-if="warnings.length" class="pg-note">按目前进度估算，以下目标偏慢，建议重点跟进</span></div>
    <p v-if="!warnings.length" class="pg-context-note">{{ sprintEmptyDescription(metrics, timeProgress) }}</p>
    <ul v-else class="pg-sprint-list">
      <li v-for="(w, i) in shownWarnings" :key="`${w.user_id}-${w.metric}-${i}`">
        <strong>{{ w.name || '当前范围' }}</strong>
        <span>{{ warningDescription(w) }}</span>
      </li>
    </ul>
    <GlassButton v-if="warnings.length > 3" variant="link" :aria-expanded="expanded" @click="expanded = !expanded">{{ expanded ? '收起其余提醒' : `展开其余 ${warnings.length - 3} 项提醒` }}</GlassButton>
  </div>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { sprintEmptyDescription, warningDescription } from '../displayText'
const props = defineProps({ warnings: { type: Array, default: () => [] }, metrics: { type: Object, default: () => ({}) }, timeProgress: { type: Number, default: null } })
const expanded = ref(false)
const shownWarnings = computed(() => expanded.value ? props.warnings : props.warnings.slice(0, 3))
watch(() => props.warnings, () => { expanded.value = false })
</script>
