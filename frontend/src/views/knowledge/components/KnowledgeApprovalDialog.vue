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
        <ul>
          <li v-for="disc in detail.pending_disclosures" :key="disc.section_index">
            <span>第 {{ disc.section_index }} 段 · {{ disc.title }}</span>
            <span>（{{ disc.change_kind === 'mandatory_recheck' ? '必带红线重审' : disc.change_kind === 'content_changed' ? '正文已变' : disc.change_kind === 'new_customer_request' ? '新申请对客' : '哈希继承不变' }}）</span>
          </li>
        </ul>
        <el-checkbox
          v-if="detail.can_approve_disclosures"
          v-model="approveDisclosures"
        >发布文档同时核准以上对客口径</el-checkbox>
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
</style>
