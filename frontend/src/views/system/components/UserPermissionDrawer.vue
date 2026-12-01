<template>
  <DetailDrawer
    :model-value="modelValue"
    width="1160px"
    :with-header="false"
    flush
    class="perm-drawer"
    @update:model-value="v => $emit('update:modelValue', v)"
  >
    <div class="drawer-shell">
      <div class="drawer-head">
        <div class="head-left">
          <span class="title">有效权限预览</span>
          <span class="user-tag">{{ user?.real_name || user?.username }}</span>
          <span class="roles-line">
            <template v-if="userRoles.length">
              <StatusBadge v-for="r in userRoles" :key="r.id" size="small" effect="plain" class="role-item">{{ r.label }}</StatusBadge>
              <span class="hint">多角色并集 · 共 {{ matrix.selectedCount }} / {{ matrix.totalCount }} 项</span>
            </template>
            <span v-else class="hint">未分配角色，暂无权限</span>
          </span>
        </div>

        <div class="head-right">
          <div class="mode-tabs" role="tablist" aria-label="权限预览视图">
            <button
              type="button"
              role="tab"
              class="mode-tab"
              :class="{ on: activeTab === 'matrix' }"
              :aria-selected="activeTab === 'matrix'"
              @click="activeTab = 'matrix'"
            >
              按功能模块
            </button>
            <button
              type="button"
              role="tab"
              class="mode-tab"
              :class="{ on: activeTab === 'nav' }"
              :aria-selected="activeTab === 'nav'"
              @click="activeTab = 'nav'"
            >
              按导航菜单预览
            </button>
          </div>

          <button
            type="button"
            class="close-btn"
            aria-label="关闭抽屉"
            @click="$emit('update:modelValue', false)"
          >
            <el-icon><Close /></el-icon>
          </button>
        </div>
      </div>

      <div class="drawer-body" v-loading="loading || matrix.loading">
        <div v-if="previewResource.errorMessage.value" class="error-wrap">
          <ListPageStatus :error="previewResource.errorMessage.value" :loading="loading" @retry="loadPreview" />
        </div>
        <PermissionMatrixTab v-show="activeTab === 'matrix'" :matrix="matrix" />
        <PermissionNavTab
          v-if="activeTab === 'nav'"
          :selected-codes="matrix.selectedCodesList"
          :label-map="matrix.codeLabelMap"
          readonly
          @locate="onLocate"
        />
      </div>
    </div>
  </DetailDrawer>
</template>

<script setup>
import { ref, watch } from 'vue'
import ListPageStatus from '@/components/ListPageStatus.vue'
import { useAsyncResource } from '@/composables/useAsyncResource'
import { getRoleList } from '@/api/userManagement'
import { usePermissionMatrix } from '../composables/usePermissionMatrix'
import PermissionMatrixTab from './PermissionMatrixTab.vue'
import PermissionNavTab from './PermissionNavTab.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  /** 用户行数据（需含 role_ids；缺失时按 roles 名称匹配） */
  user: { type: Object, default: null },
})
defineEmits(['update:modelValue'])

const activeTab = ref('matrix')
const matrix = usePermissionMatrix({ readonly: true, defaultStatusFilter: 'selected' })
const previewResource = useAsyncResource(async (user, { signal }) => {
  if (!user) return []
  if (!matrix.allPerms.length && !await matrix.loadPermissions()) throw matrix.error
  const roles = (await getRoleList({ signal, suppressToast: true })).data || []
  const roleIds = (user.role_ids || []).map(Number)
  return roleIds.length
    ? roles.filter(role => roleIds.includes(Number(role.id)))
    : roles.filter(role => (user.roles || []).includes(role.name) || (user.roles || []).includes(role.label))
}, { initialData: [] })
const loading = previewResource.loading
const userRoles = previewResource.data

async function loadPreview() {
  activeTab.value = 'matrix'
  matrix.initSelection([])
  const user = props.modelValue ? props.user : null
  if (!await previewResource.load(user, { clear: true }) || !props.modelValue) return
  const union = new Set()
  userRoles.value.forEach(role => (role.permission_ids || []).forEach(id => union.add(Number(id))))
  matrix.initSelection([...union])
}

function onLocate(code) {
  activeTab.value = 'matrix'
  matrix.locatePermission(code)
}

watch(() => [props.modelValue, props.user], loadPreview, { deep: true })
</script>

<style scoped>
.drawer-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--card-bg);
}

.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--border-color);
  background: var(--toolbar-bg);
  flex-wrap: wrap;
}

.head-left,
.head-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.title {
  font-weight: 700;
  font-size: 15px;
  color: var(--text-primary);
}

.user-tag {
  font-size: 12px;
  font-weight: 600;
  background: var(--tag-gold-bg);
  color: var(--tag-gold-text);
  border: 1px solid var(--tag-gold-border);
  border-radius: 9999px;
  padding: 3px 10px;
}

.roles-line {
  font-size: 12px;
  color: var(--text-secondary);
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.role-item {
  margin-right: 2px;
}

.hint {
  color: var(--text-muted);
}

.mode-tabs {
  display: inline-flex;
  gap: 2px;
  padding: 3px;
  border-radius: 9px;
  background: var(--tag-neutral-bg);
  border: 1px solid var(--border-color);
}

.mode-tab {
  padding: 5px 12px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--motion-fast) ease, color var(--motion-fast) ease;
}

.mode-tab.on {
  background: var(--card-bg);
  color: var(--tag-gold-text);
  font-weight: 600;
  box-shadow: var(--card-shadow);
}

.close-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text-secondary);
  cursor: pointer;
  transition: background-color var(--motion-fast) ease, color var(--motion-fast) ease;
}

@media (hover: hover) and (pointer: fine) {
  .close-btn:hover {
    background: var(--button-quiet-hover);
    color: var(--text-primary);
  }
}

.drawer-body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.error-wrap {
  padding: 16px 20px 0;
}

@media (prefers-reduced-motion: reduce) {
  .mode-tab,
  .close-btn {
    transition: none;
  }
}
</style>
