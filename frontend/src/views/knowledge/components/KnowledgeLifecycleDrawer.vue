<template>
  <DetailDrawer
    :model-value="modelValue"
    title="版本治理与下游影响面"
    width="760px"
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div v-if="document" class="lifecycle-body">
      <div class="doc-summary">
        <div>
          <strong>{{ document.title }}</strong>
          <p class="doc-meta">
            当前状态：{{ docStatusText }} ·
            发布修订：{{ document.published_revision_id ? `#${document.published_revision_id}` : '无（草稿）' }}
          </p>
        </div>
        <GlassButton
          v-if="document.published_revision_id"
          v-permission="'knowledge:admin'"
          variant="danger"
          left-icon="Remove"
          :loading="acting"
          @click="handleWithdraw"
        >紧急下架当前发布</GlassButton>
      </div>

      <el-tabs v-model="activeTab">
        <el-tab-pane label="文档修订历史" name="revisions">
          <ListPageStatus
            :paged="false"
            :loading="revisionsResource.loading.value"
            :error="revisionsResource.errorMessage.value"
            :has-data="revisionsResource.hasData.value"
            @retry="loadRevisions"
          />
          <el-empty v-if="revisionsResource.isEmpty.value" description="暂无修订记录" />
          <article v-for="rev in revisions" :key="rev.revision_id" class="rev-card">
            <div class="rev-head">
              <div class="rev-title">
                <strong>v{{ rev.version_no }} · 修订 #{{ rev.revision_id }}</strong>
                <StatusBadge v-if="rev.is_published" effect="plain" type="success">当前已发布</StatusBadge>
                <StatusBadge v-if="rev.is_draft" effect="plain" type="info">当前草稿</StatusBadge>
                <StatusBadge
                  v-for="flag in rev.flags"
                  :key="flag.id"
                  effect="plain"
                  :type="flag.flag === 'tainted' ? 'danger' : 'warning'"
                >{{ flag.flag === 'tainted' ? '已污染 tainted' : '已下架 withdrawn' }}</StatusBadge>
              </div>
              <div class="rev-actions">
                <GlassButton variant="ghost" @click="inspectImpact(rev)">影响面</GlassButton>
                <GlassButton
                  v-permission="'knowledge:admin'"
                  variant="secondary"
                  :disabled="isTainted(rev) || acting"
                  @click="handleRevert(rev)"
                >回滚为草稿</GlassButton>
                <GlassButton
                  v-if="isTainted(rev)"
                  v-permission="'knowledge:admin'"
                  variant="ghost"
                  :disabled="acting"
                  @click="handleUntaint(rev.revision_id)"
                >解除污染</GlassButton>
                <GlassButton
                  v-else
                  v-permission="'knowledge:admin'"
                  variant="danger"
                  :disabled="acting"
                  @click="handleTaint(rev)"
                >标记污染</GlassButton>
              </div>
            </div>
            <p class="rev-meta">{{ rev.title }} · 创建时间：{{ formatBeijingDateTime(rev.created_at) }}</p>
            <p v-for="flag in rev.flags" :key="`r-${flag.id}`" class="flag-reason">
              [{{ flag.flag }}] {{ flag.reason }}
            </p>
          </article>
        </el-tab-pane>

        <el-tab-pane label="下游影响面（只读）" name="impact">
          <el-alert
            title="影响面仅汇总历史引用并提示负责人，不会跨模块写入非法状态。"
            type="info"
            :closable="false"
            show-icon
          />
          <ListPageStatus
            :paged="false"
            :loading="impactResource.loading.value"
            :error="impactResource.errorMessage.value"
            :has-data="Boolean(impactData)"
            @retry="reloadImpact"
          />
          <el-empty v-if="!impactResource.loading.value && !impactData" description="请从修订历史中选择一个版本查看下游影响面" />
          <div v-if="impactData" class="impact-panel">
            <div class="impact-metrics">
              <article><span>开发信草稿/队列</span><strong>{{ impactData.mail_outreach?.count ?? 0 }}</strong></article>
              <article><span>客户背调引用</span><strong>{{ impactData.sales_research?.count ?? 0 }}</strong></article>
              <article><span>消息助手运行</span><strong>{{ impactData.whatsapp_assistant?.count ?? 0 }}</strong></article>
              <article><span>生效对客口径</span><strong>{{ impactData.whatsapp_reply?.active_disclosures ?? 0 }}</strong></article>
            </div>
            <div v-if="impactData.owners_to_notify?.length" class="impact-section">
              <strong>建议通知负责人</strong>
              <ul class="impact-list">
                <li v-for="owner in impactData.owners_to_notify" :key="owner.user_id">
                  {{ owner.real_name || owner.username }}（涉及域：{{ owner.domains.join('、') }}）
                </li>
              </ul>
            </div>
            <div v-if="impactData.mail_outreach?.items?.length" class="impact-section">
              <strong>开发信引用（沿用 knowledge_changed 复查）</strong>
              <ul class="impact-list">
                <li v-for="item in impactData.mail_outreach.items" :key="`m-${item.message_id}`">
                  {{ item.customer_name || '（无客户查看权限）' }} · {{ item.subject }} · 状态：{{ item.status }}
                </li>
              </ul>
            </div>
            <div v-if="impactData.sales_research?.items?.length" class="impact-section">
              <strong>销售研究引用</strong>
              <ul class="impact-list">
                <li v-for="item in impactData.sales_research.items" :key="`s-${item.task_id}`">
                  {{ item.customer_name || '（无客户查看权限）' }} · 任务 #{{ item.task_id }} · 审核状态：{{ item.result_review_status }}
                </li>
              </ul>
            </div>
            <div v-if="impactData.whatsapp_assistant?.items?.length" class="impact-section">
              <strong>消息助手分析记录</strong>
              <ul class="impact-list">
                <li v-for="item in impactData.whatsapp_assistant.items" :key="`w-${item.run_uid}`">
                  {{ item.run_uid }} · 状态：{{ item.status }} · 负责人：{{ item.owner_name }}
                </li>
              </ul>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="污染与下架名单" name="flags">
          <ListPageStatus
            :paged="false"
            :loading="flagsResource.loading.value"
            :error="flagsResource.errorMessage.value"
            :has-data="flagsResource.hasData.value"
            @retry="loadFlags"
          />
          <el-empty v-if="flagsResource.isEmpty.value" description="暂无下架或污染标记记录" />
          <article v-for="item in flags" :key="item.id" class="rev-card">
            <div class="rev-head">
              <div class="rev-title">
                <strong>{{ item.document_title }} · v{{ item.version_no }}</strong>
                <StatusBadge effect="plain" :type="item.flag === 'tainted' ? 'danger' : 'warning'">
                  {{ item.flag === 'tainted' ? '已污染 tainted' : '已下架 withdrawn' }}
                </StatusBadge>
              </div>
              <GlassButton
                v-if="item.flag === 'tainted'"
                v-permission="'knowledge:admin'"
                variant="ghost"
                :disabled="acting"
                @click="handleUntaint(item.revision_id)"
              >解除污染</GlassButton>
            </div>
            <p class="rev-meta">{{ item.library_name }} · 操作人：{{ item.created_by_name }} · {{ formatBeijingDateTime(item.created_at) }}</p>
            <p class="flag-reason">{{ item.reason }}</p>
          </article>
        </el-tab-pane>
      </el-tabs>
    </div>
  </DetailDrawer>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useAsyncResource } from '@/composables/useAsyncResource'
import { formatBeijingDateTime } from '@/utils/datetime'
import { confirmAction, msgError, msgSuccessText, promptAction } from '@/utils/feedback'
import {
  getRevisionImpact,
  listDocumentRevisions,
  listRevisionFlags,
  revertDocument,
  taintRevision,
  untaintRevision,
  withdrawDocument,
} from '@/api/knowledge'

const props = defineProps({
  modelValue: Boolean,
  document: { type: Object, default: null },
})
const emit = defineEmits(['update:modelValue', 'changed'])

const activeTab = ref('revisions')
const acting = ref(false)
const impactRevisionId = ref(null)

const revisionsResource = useAsyncResource(
  async (docId, { signal }) => {
    if (!docId) return []
    const resp = await listDocumentRevisions(docId, { signal })
    return resp?.data || []
  },
  { initialData: [] },
)
const flagsResource = useAsyncResource(
  async (_, { signal }) => {
    const resp = await listRevisionFlags({}, { signal })
    return resp?.data || []
  },
  { initialData: [] },
)
const impactResource = useAsyncResource(
  async (revId, { signal }) => {
    if (!revId) return null
    const resp = await getRevisionImpact(revId, { signal })
    return resp?.data || null
  },
  { initialData: null },
)

const revisions = revisionsResource.data
const flags = flagsResource.data
const impactData = impactResource.data

const docStatusText = computed(() => (
  { draft: '草稿', pending: '待审批', published: '已发布' }[props.document?.status] || props.document?.status || '-'
))

function isTainted(rev) {
  return (rev.flags || []).some(item => item.flag === 'tainted')
}

function loadRevisions() {
  if (!props.document?.id) return
  return revisionsResource.load(props.document.id)
}

function loadFlags() {
  return flagsResource.load()
}

function reloadImpact() {
  if (!impactRevisionId.value) return
  return impactResource.load(impactRevisionId.value)
}

async function inspectImpact(rev) {
  impactRevisionId.value = rev.revision_id
  activeTab.value = 'impact'
  await impactResource.load(rev.revision_id)
}

async function handleWithdraw() {
  if (!props.document?.id) return
  let result
  try {
    result = await promptAction('请输入下架原因，系统将自动回退到上一已批准且未污染的修订：', '紧急下架', {
      confirmButtonText: '确认下架',
      cancelButtonText: '取消',
      inputPlaceholder: '例如：报价口径过期或存在合规风险',
    })
  } catch {
    return
  }
  const reason = (result?.value || '').trim()
  if (!reason) return msgError('请填写下架原因')
  acting.value = true
  try {
    await withdrawDocument(props.document.id, reason)
    msgSuccessText('已下架当前发布修订')
    await Promise.all([loadRevisions(), loadFlags()])
    emit('changed')
  } catch (err) {
    msgError(err?.response?.data?.detail || err?.message || '下架失败')
  } finally {
    acting.value = false
  }
}

async function handleRevert(rev) {
  if (!props.document?.id) return
  try {
    await confirmAction(`将基于 v${rev.version_no}（修订 #${rev.revision_id}）生成新草稿并走审批流程，确定继续？`, '回滚为新草稿', {
      confirmButtonText: '确认回滚',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  acting.value = true
  try {
    await revertDocument(props.document.id, rev.revision_id)
    msgSuccessText(`已从 v${rev.version_no} 生成新草稿`)
    await loadRevisions()
    emit('changed')
  } catch (err) {
    msgError(err?.response?.data?.detail || err?.message || '回滚失败')
  } finally {
    acting.value = false
  }
}

async function handleTaint(rev) {
  let result
  try {
    result = await promptAction(`标记修订 #${rev.revision_id}（v${rev.version_no}）为污染后，检索与回滚均会禁止使用：`, '标记污染', {
      confirmButtonText: '确认标记',
      cancelButtonText: '取消',
      inputPlaceholder: '请输入污染原因',
    })
  } catch {
    return
  }
  const reason = (result?.value || '').trim()
  if (!reason) return msgError('请填写污染原因')
  acting.value = true
  try {
    await taintRevision(rev.revision_id, reason)
    msgSuccessText('已标记污染修订')
    await Promise.all([loadRevisions(), loadFlags()])
    emit('changed')
  } catch (err) {
    msgError(err?.response?.data?.detail || err?.message || '标记失败')
  } finally {
    acting.value = false
  }
}

async function handleUntaint(revisionId) {
  acting.value = true
  try {
    await untaintRevision(revisionId)
    msgSuccessText('已解除污染标记')
    await Promise.all([loadRevisions(), loadFlags()])
    emit('changed')
  } catch (err) {
    msgError(err?.response?.data?.detail || err?.message || '解除失败')
  } finally {
    acting.value = false
  }
}

watch(
  () => [props.modelValue, props.document?.id],
  ([open, docId]) => {
    if (open && docId) {
      activeTab.value = 'revisions'
      impactRevisionId.value = props.document?.published_revision_id || null
      void loadRevisions()
      void loadFlags()
      if (impactRevisionId.value) void reloadImpact()
    }
  },
)
</script>

<style scoped>
.lifecycle-body { display: grid; gap: 14px; }
.doc-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  background: var(--toolbar-bg);
}
.doc-meta { margin: 4px 0 0; color: var(--text-muted); font-size: 12px; }
.rev-card {
  display: grid;
  gap: 6px;
  margin-bottom: 10px;
  padding: 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  background: var(--card-bg);
}
.rev-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.rev-title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.rev-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.rev-meta { margin: 0; color: var(--text-muted); font-size: 12px; }
.flag-reason { margin: 0; color: var(--color-danger-text); font-size: 12.5px; }
.impact-panel { display: grid; gap: 12px; margin-top: 10px; }
.impact-metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.impact-metrics article {
  display: grid;
  gap: 4px;
  padding: 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  background: var(--toolbar-bg);
}
.impact-metrics span { color: var(--text-muted); font-size: 12px; }
.impact-metrics strong { font-size: 18px; color: var(--text-primary); }
.impact-section { display: grid; gap: 6px; }
.impact-list { margin: 0; padding-left: 18px; color: var(--text-secondary); font-size: 13px; }
</style>
