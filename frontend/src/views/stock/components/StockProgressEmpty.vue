<template>
  <el-empty :image-size="72" :description="descriptions[reason]">
    <template v-if="reason === PROGRESS_EMPTY.UNBOUND">
      <router-link v-if="canBindRoute" to="/production/products" class="empty-link">去产品管理绑定工序路线</router-link>
      <span v-else class="empty-hint">请联系生产管理员绑定工序路线</span>
    </template>
    <span v-else-if="reason === PROGRESS_EMPTY.NO_STEPS" class="empty-hint">请联系生产管理员配置工序</span>
  </el-empty>
</template>

<script setup>
import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { PROGRESS_EMPTY } from '../composables/stockResources'

defineProps({
  reason: { type: String, required: true },
})

const authStore = useAuthStore()
const canBindRoute = computed(() => authStore.hasPermission('production_product:read') && authStore.hasPermission('production:write'))
const descriptions = {
  [PROGRESS_EMPTY.UNBOUND]: '该产品还没有绑定工序路线',
  [PROGRESS_EMPTY.NO_STEPS]: '已绑定的工序路线尚未配置工序',
  [PROGRESS_EMPTY.NOT_STARTED]: '该产品在本单中还没有开始记录工序进度',
}
</script>

<style scoped>
.empty-link { color: var(--button-primary-text); font-weight: 500; }
.empty-hint { font-size: 13px; color: var(--text-muted); }
</style>
