<template>
  <aside class="meta-panel" :class="{ 'meta-panel--drawer': inDrawer }" aria-label="文档知识属性与大纲">
    <div class="meta-tabs" role="tablist">
      <button
        type="button"
        role="tab"
        :aria-selected="activeTab === 'meta'"
        :class="{ active: activeTab === 'meta' }"
        @click="activeTab = 'meta'"
      >知识属性</button>
      <button
        type="button"
        role="tab"
        :aria-selected="activeTab === 'outline'"
        :class="{ active: activeTab === 'outline' }"
        @click="activeTab = 'outline'"
      >文档大纲</button>
    </div>

    <div v-if="activeTab === 'outline'" class="meta-outline-wrap">
      <EditorOutline :items="outline" @navigate="$emit('navigate-outline', $event)" />
    </div>

    <div v-else class="meta-body">
      <div v-if="loadError" class="meta-banner meta-banner--danger">
        <span>{{ loadError }}</span>
        <GlassButton variant="ghost" @click="loadMeta">重试</GlassButton>
      </div>

      <div v-else-if="isPendingRevision" class="meta-banner meta-banner--warning">
        当前修订正在审批中，属性已冻结；如需修改请先修改正文保存新草稿。
      </div>
      <div v-else-if="isPublishedRevision" class="meta-banner meta-banner--gold">
        当前为已发布修订（v{{ document?.version_no || 1 }}），保存属性将自动派生新草稿。
      </div>
      <div v-if="editorDirty" class="meta-banner meta-banner--warning">
        正文有未保存改动，请先保存正文草稿后再提交属性修改。
      </div>

      <el-form v-loading="loading" label-position="top" class="meta-form">
        <div class="meta-section-title">文档级属性</div>
        <el-form-item :label="options.knowledge_type.length ? `一级知识分类（${options.knowledge_type.length} 类骨架）` : '一级知识分类'">
          <el-select v-model="form.knowledge_type" filterable class="field-full" :disabled="isPendingRevision">
            <el-option v-for="opt in options.knowledge_type" :key="opt.code" :label="opt.label" :value="opt.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="知识单元类型">
          <el-select v-model="form.unit_kind" class="field-full" :disabled="isPendingRevision">
            <el-option v-for="opt in options.knowledge_unit_kind" :key="opt.code" :label="opt.label" :value="opt.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="权威等级">
          <el-select v-model="form.authority_level" class="field-full" :disabled="isPendingRevision">
            <el-option v-for="opt in options.authority_levels" :key="opt.code" :label="opt.label" :value="opt.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="适用市场">
          <el-select v-model="form.markets" multiple collapse-tags collapse-tags-tooltip class="field-full" placeholder="默认全部市场" :disabled="isPendingRevision">
            <el-option v-for="opt in options.knowledge_market" :key="opt.code" :label="opt.label" :value="opt.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="适用客群">
          <el-select v-model="form.customer_types" multiple collapse-tags collapse-tags-tooltip class="field-full" placeholder="可选客群类型" :disabled="isPendingRevision">
            <el-option v-for="opt in options.knowledge_customer_type" :key="opt.code" :label="opt.label" :value="opt.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="适用产品线">
          <el-select v-model="form.product_lines" multiple collapse-tags collapse-tags-tooltip class="field-full" placeholder="默认全部产品线" :disabled="isPendingRevision">
            <el-option v-for="opt in options.knowledge_product_line" :key="opt.code" :label="opt.label" :value="opt.code" />
          </el-select>
        </el-form-item>

        <el-form-item label="生效起始日期">
          <el-date-picker v-model="form.valid_from" type="date" value-format="YYYY-MM-DD" clearable class="field-full" placeholder="留空表示立即可用" :disabled="isPendingRevision" />
        </el-form-item>

        <el-form-item label="失效截止日期">
          <el-date-picker v-model="form.valid_until" type="date" value-format="YYYY-MM-DD" clearable class="field-full" placeholder="留空表示长期有效" :disabled="isPendingRevision" />
        </el-form-item>

        <el-form-item label="复审到期日">
          <el-date-picker v-model="form.review_due_at" type="date" value-format="YYYY-MM-DD" clearable class="field-full" placeholder="可选" :disabled="isPendingRevision" />
        </el-form-item>

        <el-form-item label="知识责任人">
          <el-select
            v-model="form.owner_user_id"
            clearable
            filterable
            remote
            reserve-keyword
            :remote-method="searchOwners"
            :loading="ownerSearchLoading"
            class="field-full"
            placeholder="搜索并指定维护人"
            :disabled="isPendingRevision"
            @visible-change="open => { if (!open) resetOwnerSearch() }"
          >
            <el-option v-for="u in options.owners" :key="u.id" :label="`${u.display_name} (${u.username})`" :value="u.id" />
          </el-select>
        </el-form-item>

        <template v-if="sections.length">
          <div class="meta-section-title meta-section-title--spaced">段落级属性（共 {{ sections.length }} 段）</div>

          <el-form-item label="选择段落">
            <el-select v-model="selectedSectionIndex" class="field-full">
              <el-option
                v-for="sec in sections"
                :key="sec.section_index"
                :label="`#${sec.section_index} ${sec.title || '导语/未命名'}`"
                :value="sec.section_index"
              />
            </el-select>
          </el-form-item>

          <template v-if="activeSection">
            <el-form-item label="受众与口径类型">
              <el-select v-model="activeSection.audience" class="field-full" :disabled="isPendingRevision">
                <el-option v-for="opt in options.audiences" :key="opt.code" :label="opt.label" :value="opt.code" />
              </el-select>
            </el-form-item>

            <div class="disclosure-card">
              <div class="disclosure-card__head">
                <StatusBadge :type="disclosureHint.tone" effect="plain">{{ disclosureHint.title }}</StatusBadge>
              </div>
              <p class="disclosure-card__text">{{ disclosureHint.text }}</p>
            </div>

            <el-form-item label="触发别名（逗号分隔）">
              <el-input v-model="activeSection.aliasesText" placeholder="如：#1B, 自然黑, Natural Black" :disabled="isPendingRevision" />
            </el-form-item>

            <template v-if="activeSection.audience === 'customer_request'">
              <el-form-item label="标准英文译文">
                <el-input v-model="activeSection.en_text" type="textarea" :rows="3" placeholder="输入经审核的标准英文对外原话" :disabled="isPendingRevision" />
              </el-form-item>
              <el-form-item>
                <el-checkbox v-model="activeSection.is_en_verified" :disabled="isPendingRevision">
                  英文译文已人工核验（未勾选则扩展禁止一键复制）
                </el-checkbox>
              </el-form-item>
            </template>

            <el-form-item label="段落生效起始日">
              <el-date-picker v-model="activeSection.valid_from" type="date" value-format="YYYY-MM-DD" clearable class="field-full" placeholder="跟随文档有效期" :disabled="isPendingRevision" />
            </el-form-item>

            <el-form-item label="段落失效截止日">
              <el-date-picker v-model="activeSection.valid_until" type="date" value-format="YYYY-MM-DD" clearable class="field-full" placeholder="跟随文档有效期" :disabled="isPendingRevision" />
            </el-form-item>
          </template>
        </template>
      </el-form>

      <div class="meta-footer">
        <GlassButton
          variant="primary"
          class="field-full"
          :loading="saving"
          :disabled="!canEditMeta || editorDirty || isPendingRevision"
          @click="saveMeta"
        >保存知识属性</GlassButton>
      </div>
    </div>
  </aside>
</template>

<script setup>
import EditorOutline from './EditorOutline.vue'
import { useKnowledgeMetaPanel } from '../composables/useKnowledgeMetaPanel.js'

const props = defineProps({
  document: { type: Object, default: null },
  canSave: { type: Boolean, default: false },
  editorDirty: { type: Boolean, default: false },
  outline: { type: Array, default: () => [] },
  inDrawer: { type: Boolean, default: false },
})
const emit = defineEmits(['navigate-outline', 'meta-saved'])

const {
  activeTab,
  loading,
  ownerSearchLoading,
  saving,
  loadError,
  options,
  form,
  sections,
  selectedSectionIndex,
  activeSection,
  canEditMeta,
  isPendingRevision,
  isPublishedRevision,
  disclosureHint,
  loadMeta,
  saveMeta,
  searchOwners,
  resetOwnerSearch,
} = useKnowledgeMetaPanel(props, emit)
</script>

<style scoped>
.meta-panel { display: flex; min-width: 0; min-height: 0; flex-direction: column; border-left: 1px solid var(--border-color); background: var(--card-bg); }
.meta-panel--drawer { height: 100%; border-left: 0; }
.meta-tabs { display: grid; flex: 0 0 auto; grid-template-columns: 1fr 1fr; border-bottom: 1px solid var(--border-color); background: var(--toolbar-bg); }
.meta-tabs button { height: 38px; border: 0; border-bottom: 2px solid transparent; color: var(--text-secondary); background: transparent; cursor: pointer; font-size: 13px; font-weight: 600; transition: color var(--motion-fast) var(--ease-out-strong), border-color var(--motion-fast) var(--ease-out-strong); }
.meta-tabs button.active { border-bottom-color: var(--color-primary); color: var(--color-primary-text); background: var(--card-bg); }
.meta-tabs button:focus-visible { outline: 2px solid var(--color-primary); outline-offset: -2px; }
.meta-outline-wrap { min-height: 0; flex: 1; overflow: auto; }
.meta-outline-wrap :deep(.editor-outline) { border-left: 0; }
.meta-body { display: flex; min-height: 0; flex: 1; flex-direction: column; overflow-y: auto; padding: 14px; gap: 10px; }
.meta-form { display: flex; flex-direction: column; gap: 4px; }
.meta-section-title { padding-bottom: 6px; border-bottom: 1px solid var(--border-color); color: var(--text-primary); font-size: 13px; font-weight: 700; }
.meta-section-title--spaced { margin-top: 8px; }
.meta-banner { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 10px; border-radius: var(--radius-md, 8px); font-size: 12px; line-height: 1.5; }
.meta-banner--warning { border: 1px solid var(--tag-warning-border); color: var(--tag-warning-text); background: var(--tag-warning-bg); }
.meta-banner--danger { border: 1px solid var(--tag-danger-border); color: var(--tag-danger-text); background: var(--tag-danger-bg); }
.meta-banner--gold { border: 1px solid var(--tag-gold-border); color: var(--tag-gold-text); background: var(--tag-gold-bg); }
.disclosure-card { margin-bottom: 12px; padding: 10px; border: 1px solid var(--border-color); border-radius: var(--radius-md, 8px); background: var(--toolbar-bg); }
.disclosure-card__head { margin-bottom: 6px; }
.disclosure-card__text { margin: 0; color: var(--text-secondary); font-size: 12px; line-height: 1.5; }
.meta-footer { margin-top: auto; padding-top: 8px; border-top: 1px solid var(--border-color); }
.field-full { width: 100%; }
@media (hover: hover) and (pointer: fine) { .meta-tabs button:hover { color: var(--text-primary); } }
@media (prefers-reduced-motion: reduce) { .meta-tabs button { transition: none; } }
</style>
