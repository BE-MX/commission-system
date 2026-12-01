<template>
  <el-drawer
    :model-value="modelValue"
    :title="title"
    :size="width"
    :class="['detail-drawer', { 'detail-drawer--flush': flush }]"
    append-to-body
    destroy-on-close
    @update:model-value="v => $emit('update:modelValue', v)"
    @closed="$emit('closed')"
  >
    <div v-loading="loading" class="detail-drawer-body">
      <slot />
    </div>
    <template v-if="$slots.footer" #footer>
      <div class="detail-drawer-footer"><slot name="footer" /></div>
    </template>
  </el-drawer>
</template>

<script setup>
/**
 * 详情抽屉骨架（2026-07-03 治理 F-6）。
 * 只封装抽屉外壳（标题/宽度/loading/底部操作区），内容完全自由——
 * 参照已成功的 components/design/RequestDetailDrawer.vue 泛化。新页面统一用它。
 */
defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '详情' },
  width: { type: [String, Number], default: 640 },
  loading: { type: Boolean, default: false },
  flush: { type: Boolean, default: false },
})
defineEmits(['update:modelValue', 'closed'])
</script>

<style scoped>
.detail-drawer-body { min-height: 120px; height: 100%; display: flex; flex-direction: column; }
.detail-drawer-footer { display: flex; justify-content: flex-end; gap: 10px; }
.detail-drawer-footer { flex-wrap: wrap; }
</style>

<style>
.el-drawer.detail-drawer {
  max-width: calc(100vw - 24px);
  transition: transform var(--motion-sheet) var(--ease-drawer), opacity var(--motion-fast) ease;
}
.el-drawer.detail-drawer--flush .el-drawer__body {
  padding: 0;
}
.el-drawer-fade-leave-active .el-drawer.detail-drawer {
  transition: transform 240ms var(--ease-out-strong), opacity var(--motion-fast) ease;
}
</style>
