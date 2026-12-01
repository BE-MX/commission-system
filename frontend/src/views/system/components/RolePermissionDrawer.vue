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
          <span class="title">配置角色权限</span>
          <span v-if="role" class="role-tag">
            <span class="role-label">{{ role.label }}</span>
            <span class="role-code">{{ role.name }}</span>
          </span>

          <div class="mode-tabs" role="tablist" aria-label="权限配置视图">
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
        </div>

        <div class="head-right">
          <span class="sel-count">已启用 <strong>{{ matrix.selectedCount }}</strong> / {{ matrix.totalCount }}</span>
          <el-select
            v-model="matrix.templateKey"
            placeholder="套用角色模板"
            clearable
            class="template-select"
            @change="onTemplateChange"
          >
            <el-option
              v-for="t in ROLE_TEMPLATES"
              :key="t.key"
              :label="t.all ? `${t.label}（全部权限）` : t.label"
              :value="t.key"
            />
          </el-select>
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

      <div class="drawer-body" v-loading="matrix.loading">
        <div v-if="matrix.errorMessage" class="error-wrap">
          <ListPageStatus :error="matrix.errorMessage" :loading="matrix.loading" @retry="$emit('retry')" />
        </div>
        <PermissionMatrixTab v-show="activeTab === 'matrix'" :matrix="matrix" />
        <PermissionNavTab
          v-if="activeTab === 'nav'"
          :selected-codes="matrix.selectedCodesList"
          :label-map="matrix.codeLabelMap"
          @toggle="onToggleByCode"
          @locate="onLocate"
        />
      </div>

      <div class="diffbar">
        <div class="diff-left">
          <template v-if="matrix.changedCount > 0">
            <el-popover placement="top-start" :width="440" trigger="click">
              <template #reference>
                <button type="button" class="diff-trigger">
                  <span>本次变更</span>
                  <span v-if="matrix.addedItems.length" class="diff-pill add">+{{ matrix.addedItems.length }}</span>
                  <span v-if="matrix.removedItems.length" class="diff-pill del">−{{ matrix.removedItems.length }}</span>
                </button>
              </template>
              <div class="diff-pop">
                <div v-if="matrix.addedItems.length" class="diff-sec">
                  <div class="diff-sec-title add">新增 {{ matrix.addedItems.length }} 项</div>
                  <div class="diff-items">
                    <div v-for="item in matrix.addedItems" :key="item.code" class="diff-item">
                      <span>{{ item.summary }}</span>
                      <code>{{ item.code }}</code>
                    </div>
                  </div>
                </div>
                <div v-if="matrix.removedItems.length" class="diff-sec">
                  <div class="diff-sec-title del">移除 {{ matrix.removedItems.length }} 项</div>
                  <div class="diff-items">
                    <div v-for="item in matrix.removedItems" :key="item.code" class="diff-item">
                      <span>{{ item.summary }}</span>
                      <code>{{ item.code }}</code>
                    </div>
                  </div>
                </div>
              </div>
            </el-popover>

            <button type="button" class="diff-link" @click="filterToChanged">只看变更</button>
            <button type="button" class="diff-link" @click="onResetChanges">撤销变更</button>
          </template>
          <span v-else class="no-change">当前无未保存变更</span>

          <span v-if="matrix.legacySelectedCount" class="legacy-note">
            含 {{ matrix.legacySelectedCount }} 个已下架旧权限，保存时将自动清理
          </span>
        </div>

        <div class="diff-right">
          <GlassButton v-if="matrix.templateKey" variant="ghost" @click="onResetToTemplate">重置为模板</GlassButton>
          <GlassButton variant="ghost" @click="$emit('update:modelValue', false)">取消</GlassButton>
          <GlassButton
            variant="primary"
            :loading="saving"
            :disabled="matrix.loading || !!matrix.error || !matrix.hasChanges"
            @click="$emit('save')"
          >
            保存权限
          </GlassButton>
        </div>
      </div>
    </div>
  </DetailDrawer>
</template>

<script setup>
import { ref, watch } from 'vue'
import { ROLE_TEMPLATES } from '@/config/roleTemplates'
import { msgSuccess } from '@/utils/feedback'
import PermissionMatrixTab from './PermissionMatrixTab.vue'
import PermissionNavTab from './PermissionNavTab.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  role: { type: Object, default: null },
  matrix: { type: Object, required: true },
  saving: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'retry', 'save'])

const activeTab = ref('matrix')

watch(() => props.modelValue, open => {
  if (open) activeTab.value = 'matrix'
})

function onTemplateChange(key) {
  if (!key) return
  props.matrix.applyTemplate(key)
  msgSuccess(`套用模板「${props.matrix.activeTemplate?.label}」`)
}

function onResetToTemplate() {
  props.matrix.applyTemplate(props.matrix.templateKey)
  msgSuccess('重置为模板')
}

function onResetChanges() {
  props.matrix.resetChanges()
}

function filterToChanged() {
  activeTab.value = 'matrix'
  props.matrix.activeGroupKey = 'all'
  props.matrix.searchText = ''
  props.matrix.statusFilter = 'changed'
}

function onToggleByCode(code) {
  props.matrix.toggleByCode(code)
}

function onLocate(code) {
  activeTab.value = 'matrix'
  props.matrix.locatePermission(code)
}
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

.role-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 9999px;
  background: var(--tag-gold-bg);
  border: 1px solid var(--tag-gold-border);
  font-size: 12px;
}

.role-label {
  font-weight: 600;
  color: var(--tag-gold-text);
}

.role-code {
  font-family: var(--font-mono);
  font-size: 11px;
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

.sel-count {
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.sel-count strong {
  color: var(--tag-gold-text);
}

.template-select {
  width: 176px;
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

/* ── 底部变更栏 ── */
.diffbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 18px;
  background: var(--toolbar-bg);
  border-top: 1px solid var(--border-color);
  flex-wrap: wrap;
}

.diff-left,
.diff-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.diff-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: var(--card-bg);
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.diff-pill {
  padding: 1px 6px;
  border-radius: 9999px;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  font-weight: 700;
}

.diff-pill.add {
  background: var(--tag-success-bg);
  color: var(--tag-success-text);
}

.diff-pill.del {
  background: var(--tag-danger-bg);
  color: var(--tag-danger-text);
}

.diff-link {
  border: none;
  background: transparent;
  padding: 2px 4px;
  font-size: 12px;
  font-weight: 500;
  color: var(--button-primary-text);
  cursor: pointer;
}

.no-change {
  font-size: 12px;
  color: var(--text-muted);
}

.legacy-note {
  font-size: 12px;
  color: var(--tag-warning-text);
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--tag-warning-bg);
}

/* ── 变更详情 Popover ── */
.diff-pop {
  max-height: 320px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.diff-sec-title {
  font-size: 12px;
  font-weight: 700;
  margin-bottom: 6px;
}

.diff-sec-title.add {
  color: var(--tag-success-text);
}

.diff-sec-title.del {
  color: var(--tag-danger-text);
}

.diff-items {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.diff-item {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
  color: var(--text-primary);
  padding: 3px 0;
  border-bottom: 1px dashed var(--border-color);
}

.diff-item code {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
  flex: none;
}

@media (prefers-reduced-motion: reduce) {
  .mode-tab,
  .close-btn {
    transition: none;
  }
}
</style>
