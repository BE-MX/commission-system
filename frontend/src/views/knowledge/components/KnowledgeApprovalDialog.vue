<template>
  <el-dialog
    :model-value="modelValue"
    :title="detail?.title || '审批文档'"
    width="760px"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <ListPageStatus :paged="false" :error="readError" :loading="readLoading" :has-data="!!detail" @retry="$emit('retry')" />
    <div v-if="detail" class="review-detail">
      <div class="review-meta">冻结修订 v{{ detail.version_no }} · 提交人 ID {{ detail.submitted_by }}</div>
      <KnowledgeDocumentPreview :content="detail.content_json" />
      <section v-if="detail.ai_sources?.length" class="review-sources">
        <strong>AI 优化引用来源</strong>
        <ul>
          <li v-for="source in detail.ai_sources" :key="source.revision_id">
            {{ source.library_name }} / {{ source.title }}（修订 {{ source.revision_id }}）
          </li>
        </ul>
        <el-checkbox
          v-if="detail.requires_cross_library_confirmation"
          v-model="crossLibraryConfirmed"
        >我已核对跨知识库来源及其访问权限</el-checkbox>
      </section>
      <section v-if="detail.pending_disclosures?.length" class="review-sources">
        <strong>对客知识口径变更（共 {{ detail.pending_disclosures.length }} 项）</strong>
        <ul class="disc-list">
          <li v-for="disc in detail.pending_disclosures" :key="`${disc.section_index}-${disc.content_hash}`" class="disc-item">
            <div class="disc-item__head">
              <span>第 {{ disc.section_index }} 段 · {{ disc.title }}</span>
              <span class="disc-item__kind">（{{ disc.change_kind === 'mandatory_recheck' ? '必带红线重审' : disc.change_kind === 'content_changed' ? '正文已变' : disc.change_kind === 'new_customer_request' ? '新申请对客' : '哈希继承不变' }}）</span>
              <StatusBadge v-if="disc.is_mandatory" type="danger" size="small" effect="plain">必带红线</StatusBadge>
              <StatusBadge v-if="disc.is_shareable" type="success" size="small" effect="plain">允许外发原话</StatusBadge>
              <StatusBadge v-if="disc.has_price_authority" type="warning" size="small" effect="plain">金额背书</StatusBadge>
            </div>
            <p class="disc-item__snippet">{{ disc.snippet || '（无正文摘要）' }}</p>
          </li>
        </ul>
        <el-checkbox
          v-if="detail.can_approve_disclosures"
          v-model="approveDisclosures"
        >发布文档同时核准哈希未变的对客口径（正文变更或新申请项将在发布后进入专项审批）</el-checkbox>
        <div v-else class="review-meta">发布后将进入「对客口径审批」队列等待专项审批。</div>
      </section>
    </div>
    <template #footer>
      <GlassButton variant="ghost" :disabled="!detail || readLoading || !!readError" @click="$emit('reject')">驳回</GlassButton>
      <GlassButton
        variant="primary"
        :disabled="!detail || readLoading || !!readError || (detail?.requires_cross_library_confirmation && !crossLibraryConfirmed)"
        @click="$emit('approve', detail?.pending_disclosures?.length && detail?.can_approve_disclosures ? { crossLibraryConfirmed, approveDisclosures } : crossLibraryConfirmed)"
      >{{ approveDisclosures && detail?.can_approve_disclosures ? '发布文档并核准对客口径' : '批准并发布此版本' }}</GlassButton>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import KnowledgeDocumentPreview from './KnowledgeDocumentPreview.vue'

const props = defineProps({
  modelValue: Boolean,
  readError: String,
  readLoading: Boolean,
  detail: { type: Object, default: null },
})
defineEmits(['update:modelValue', 'approve', 'reject', 'retry'])
const crossLibraryConfirmed = ref(false)
const approveDisclosures = ref(false)

watch(
  () => [props.modelValue, props.detail?.id],
  () => {
    crossLibraryConfirmed.value = false
    approveDisclosures.value = false
  },
)
</script>

<style scoped>
.review-detail { display: grid; gap: 12px; }
.review-meta { color: var(--text-muted-blue); font-size: 13px; }
.review-sources { padding: 12px 14px; border: 1px solid var(--border-color); border-radius: var(--radius-md, 10px); color: var(--text-secondary); background: var(--toolbar-bg); }
.review-sources ul { margin: 8px 0 10px; padding-left: 20px; }
.disc-list { list-style: none; padding-left: 0; display: grid; gap: 8px; }
.disc-item { padding: 8px 10px; border: 1px solid var(--border-color); border-radius: var(--radius-sm, 6px); background: var(--card-bg); }
.disc-item__head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: var(--text-primary); font-weight: 500; }
.disc-item__kind { color: var(--text-muted); font-size: 12px; font-weight: 400; }
.disc-item__snippet { margin: 6px 0 0; color: var(--text-secondary); font-size: 12.5px; line-height: 1.5; }
</style>
