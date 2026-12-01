<template>
  <div class="role-page">
    <!-- 金色极光背景（纯装饰；与工作台同源 styles/liquid-glass.css） -->
    <div class="role-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <!-- 角色列表 -->
    <div ref="panelRef" class="table-card role-panel">
      <!-- 操作行（本页无筛选区）：主操作 + TableTools（Action Bar Spec） -->
      <div class="action-bar">
        <GlassButton v-permission="'role:write'" variant="primary" left-icon="Plus" @click="openCreateDialog">新增角色</GlassButton>
        <TableTools
          v-model:visible-keys="visibleKeys"
          v-model:density="density"
          :columns="columnDefs"
          :fullscreen="isFullscreen"
          :loading="loading"
          @refresh="fetchList"
          @fullscreen="toggleFullscreen"
        />
      </div>

      <ListPageStatus v-if="roleResource.hasData.value" :error="roleResource.errorMessage.value" :loading="roleResource.loading.value" :has-data="roleResource.hasData.value" @retry="reloadRows" />
      <el-table :data="tableData" v-loading="loading" border class="list-table" :class="densityClass" :max-height="isFullscreen ? undefined : 640" v-sticky-scrollbar>
        <template #empty>
          <ListPageStatus :error="roleResource.errorMessage.value" :loading="loading" @retry="reloadRows">
            <el-empty :image-size="96" description="暂无数据" />
          </ListPageStatus>
        </template>
        <el-table-column v-if="visibleKeys.includes('name')" prop="name" label="角色标识" min-width="140" max-width="210" show-overflow-tooltip sortable />
        <el-table-column v-if="visibleKeys.includes('label')" prop="label" label="角色名称" min-width="140" max-width="210" show-overflow-tooltip sortable />
        <el-table-column v-if="visibleKeys.includes('description')" prop="description" label="描述" min-width="200" max-width="300" show-overflow-tooltip />
        <el-table-column v-if="visibleKeys.includes('type')" prop="is_system" label="类型" min-width="110" max-width="150">
          <template #default="{ row }">
            <StatusBadge :type="row.is_system ? 'warning' : 'primary'" size="small" effect="plain">{{ row.is_system ? '系统' : '自定义' }}</StatusBadge>
          </template>
        </el-table-column>
        <el-table-column v-if="visibleKeys.includes('user-count')" prop="user_count" label="用户数" min-width="80" max-width="120" show-overflow-tooltip sortable />
        <el-table-column v-if="visibleKeys.includes('permission-count')" prop="permission_count" label="权限数" min-width="80" max-width="120" show-overflow-tooltip sortable />
        <el-table-column v-if="visibleKeys.includes('created-at')" prop="created_at" label="创建时间" min-width="170" max-width="260" show-overflow-tooltip sortable />
        <el-table-column class-name="table-action-column" label="操作" min-width="220" max-width="300" fixed="right">
          <template #default="{ row }">
            <GlassButton v-permission="'role:write'" variant="link" :disabled="row.name === 'super_admin'" @click="openEditDialog(row)" left-icon="Edit">
              编辑
            </GlassButton>
            <GlassButton v-permission="'role:write'" variant="link" :disabled="row.name === 'super_admin'" @click="openPermDrawer(row)" left-icon="Lock">
              权限
            </GlassButton>
            <GlassButton v-permission="'role:delete'" variant="link" link-tone="danger" :disabled="row.name === 'super_admin' || row.user_count > 0" @click="handleDelete(row)" left-icon="Delete">
              删除
            </GlassButton>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 新增/编辑基本信息 Dialog -->
    <el-dialog v-model="dialogVisible" :title="isEdit ? '编辑角色' : '新增角色'" width="640px">
      <el-form label-position="top" :model="form">
        <el-form-item label="角色标识" required>
          <el-input v-model="form.name" placeholder="英文标识，如 manager" :disabled="isEdit" />
        </el-form-item>
        <el-form-item label="角色名称" required>
          <el-input v-model="form.label" placeholder="中文名称" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" placeholder="选填" :rows="2" />
        </el-form-item>
        <el-form-item v-if="!isEdit" label="权限">
          <span class="form-tip">创建后在列表点击「权限」进入配置工作台</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <GlassButton variant="ghost" @click="dialogVisible = false">取消</GlassButton>
        <GlassButton variant="primary" :loading="saving" @click="submitForm">确定</GlassButton>
      </template>
    </el-dialog>

    <!-- 重构后的宽屏角色权限工作台抽屉 -->
    <RolePermissionDrawer
      v-model="drawerVisible"
      :role="drawerRole"
      :matrix="matrix"
      :saving="savingPerms"
      @retry="openPermDrawer(drawerRole)"
      @save="savePermissions"
    />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useAsyncResource } from '@/composables/useAsyncResource'
import { confirmAction, msgSuccess, msgError, confirmDanger } from '@/utils/feedback'
import { getRoleList, createRole, updateRole, deleteRole } from '@/api/userManagement'
import { useTableView } from '@/composables/useTableView'
import { usePermissionMatrix } from './composables/usePermissionMatrix'
import RolePermissionDrawer from './components/RolePermissionDrawer.vue'
import TableTools from '@/components/TableTools.vue'

// 列显隐元数据（TableTools 面板数据源，不驱动列渲染）
const columnDefs = [
  { key: 'name', label: '角色标识' },
  { key: 'label', label: '角色名称' },
  { key: 'description', label: '描述' },
  { key: 'type', label: '类型' },
  { key: 'user-count', label: '用户数' },
  { key: 'permission-count', label: '权限数' },
  { key: 'created-at', label: '创建时间' },
]
const { density, densityClass, visibleKeys, panelRef, isFullscreen, toggleFullscreen } = useTableView('role-management', columnDefs)

const roleResource = useAsyncResource(async (_, { signal }) => (await getRoleList({ signal, suppressToast: true })).data || [], { initialData: [] })
const tableData = roleResource.data
const loading = roleResource.loading
const reloadRows = () => roleResource.load()
const saving = ref(false)
const fetchList = reloadRows

// ── 新增 / 编辑基本信息 ─────────────────────────────
const dialogVisible = ref(false)
const isEdit = ref(false)
const editRoleId = ref(null)
const form = ref({ name: '', label: '', description: '', permission_ids: [] })

function openCreateDialog() {
  isEdit.value = false
  editRoleId.value = null
  form.value = { name: '', label: '', description: '', permission_ids: [] }
  dialogVisible.value = true
}

function openEditDialog(row) {
  isEdit.value = true
  editRoleId.value = row.id
  form.value = {
    name: row.name,
    label: row.label,
    description: row.description || '',
    permission_ids: (row.permission_ids || []).map(Number),
  }
  dialogVisible.value = true
}

async function submitForm() {
  if (!form.value.label) {
    msgError('请填写角色名称')
    return
  }
  if (!isEdit.value && !form.value.name) {
    msgError('请填写角色标识')
    return
  }
  saving.value = true
  try {
    if (isEdit.value) {
      await updateRole(editRoleId.value, {
        label: form.value.label,
        description: form.value.description || null,
        permission_ids: form.value.permission_ids,
      })
      msgSuccess('更新')
    } else {
      await createRole(form.value)
      msgSuccess('创建')
    }
    dialogVisible.value = false
    fetchList()
  } catch {
    // handled by interceptor
  } finally {
    saving.value = false
  }
}

// ── 权限矩阵抽屉 ────────────────────────────────────
const matrix = usePermissionMatrix()
const drawerVisible = ref(false)
const drawerRole = ref(null)
const savingPerms = ref(false)

let permissionDrawerRequest = 0
async function openPermDrawer(row) {
  const request = ++permissionDrawerRequest
  matrix.initSelection([])
  drawerRole.value = row
  drawerVisible.value = true
  if (!matrix.allPerms.length && !await matrix.loadPermissions()) return false
  if (request !== permissionDrawerRequest || !drawerVisible.value || drawerRole.value?.id !== row.id) return false
  matrix.initSelection(row.permission_ids || [])
  return true
}

function buildDiffHtml() {
  const esc = s => String(s).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))
  const renderItems = items => `
    <div style="margin:6px 0 12px;max-height:160px;overflow-y:auto;line-height:1.7;color:var(--text-secondary);font-size:12px">
      ${items.map(item => `<div>${esc(item.summary)} <span style="color:var(--text-muted);font-family:var(--font-mono)">(${esc(item.code)})</span></div>`).join('')}
    </div>`

  let html = ''
  if (matrix.addedItems.length) {
    html += `<div style="color:var(--tag-success-text);font-weight:600">新增 ${matrix.addedItems.length} 项</div>${renderItems(matrix.addedItems)}`
  }
  if (matrix.removedItems.length) {
    html += `<div style="color:var(--tag-danger-text);font-weight:600">移除 ${matrix.removedItems.length} 项</div>${renderItems(matrix.removedItems)}`
  }
  if (matrix.legacySelectedCount) {
    html += `<div style="color:var(--tag-warning-text);font-size:12px">另有 ${matrix.legacySelectedCount} 个已下架旧权限将自动移除</div>`
  }
  return html || '<div>无权限增减</div>'
}

async function savePermissions() {
  if (matrix.loading || matrix.error) return
  try {
    await confirmAction(buildDiffHtml(), `确认保存「${drawerRole.value.label}」的权限变更？`, {
      dangerouslyUseHTMLString: true,
      confirmButtonText: '确认保存',
      cancelButtonText: '再看看',
      type: 'warning',
      customStyle: { maxWidth: '560px' },
    })
  } catch { return }

  savingPerms.value = true
  try {
    await updateRole(drawerRole.value.id, {
      label: drawerRole.value.label,
      description: drawerRole.value.description || null,
      permission_ids: matrix.selectedIdList,
    })
    msgSuccess('保存')
    drawerVisible.value = false
    fetchList()
  } catch {
    // handled by interceptor
  } finally {
    savingPerms.value = false
  }
}

// ── 删除 ────────────────────────────────────────────
async function handleDelete(row) {
  try {
    await confirmDanger('删除', `角色 ${row.label}`)
  } catch { return }

  try {
    await deleteRole(row.id)
    msgSuccess('删除')
    fetchList()
  } catch {
    // handled by interceptor
  }
}

onMounted(fetchList)
</script>

<style scoped>
/* 极光层（.lg-aurora，与工作台同源）定位上下文 */
.role-page {
  position: relative;
}

/* 极光外溢一圈，盖住 main-content 的 24/28 padding 环（同工作台） */
.role-aurora {
  inset: -24px -28px;
}

/* 内容压到极光之上。必须点名内容块，不能用 > :not(.lg-aurora) */
.role-page .role-panel {
  position: relative;
  z-index: 1;
}

.form-tip {
  font-size: 12px;
  color: var(--text-secondary);
}

/* 表格面板：同款渐变玻璃（scoped 覆盖全局 .table-card 的白底） */
.role-panel {
  border: 1px solid var(--dash-glass-border);
  border-radius: var(--dash-card-radius);
  background: var(--dash-glass-bg);
  box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight);
}

/* 表格融进玻璃 */
.role-panel :deep(.el-table) {
  --el-table-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-header-bg-color: rgba(255, 255, 255, 0.5);
  --el-table-row-hover-bg-color: rgba(255, 255, 255, 0.7);
  background: transparent;
}

/* 右侧固定操作列：磨砂但不透明的暖白，表头/hover 态同步 */
.role-panel :deep(.el-table-fixed-column--right) {
  background-color: rgba(249, 244, 234, 0.97);
}
.role-panel :deep(th.el-table-fixed-column--right) {
  background-color: rgba(246, 239, 226, 0.98);
}
.role-panel :deep(.el-table__body tr:hover > td.el-table-fixed-column--right) {
  background-color: rgba(245, 236, 220, 0.98);
}
</style>
