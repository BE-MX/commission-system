<template>
  <div class="disclosure-page">
    <div class="disclosure-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <div ref="panelRef" class="table-card disclosure-panel">
      <div class="toolbar">
        <el-select v-model="statusFilter" class="filter-w-md" @change="reloadRows(true)">
          <el-option
            v-for="opt in DISCLOSURE_STATUS_OPTIONS"
            :key="opt.value || 'all'"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <el-input
          v-model="keyword"
          clearable
          class="filter-w-lg"
          placeholder="搜索文档标题、段落内容或别名"
        />
        <GlassButton variant="primary" left-icon="Search" @click="reloadRows(false)">查询</GlassButton>
        <GlassButton left-icon="RefreshLeft" @click="resetFilters">重置</GlassButton>
      </div>

      <div class="action-bar">
        <GlassButton
          v-permission="'knowledge_disclosure:review'"
          variant="secondary"
          left-icon="Upload"
          :loading="submitting"
          @click="handleImportProfile"
        >按哈希同步历史绑定</GlassButton>
        <TableTools
          v-model:visible-keys="visibleKeys"
          v-model:density="density"
          :columns="DISCLOSURE_COLUMN_DEFS"
          :fullscreen="isFullscreen"
          :loading="listResource.loading.value"
          @refresh="reloadRows(false)"
          @fullscreen="toggleFullscreen"
        />
      </div>

      <ListPageStatus
        v-if="listResource.hasData.value"
        :paged="false"
        :error="listResource.errorMessage.value"
        :loading="listResource.loading.value"
        :has-data="listResource.hasData.value"
        @retry="reloadRows(false)"
      />

      <el-table
        :data="displayRows"
        v-loading="listResource.loading.value"
        border
        class="list-table"
        :class="densityClass"
        :max-height="isFullscreen ? undefined : 640"
        v-sticky-scrollbar
      >
        <template #empty>
          <ListPageStatus
            :paged="false"
            :error="listResource.errorMessage.value"
            :loading="listResource.loading.value"
            @retry="reloadRows(false)"
          >
            <el-empty :image-size="96" description="暂无对客口径审批记录" />
          </ListPageStatus>
        </template>

        <el-table-column
          v-if="visibleKeys.includes('document_title')"
          prop="document_title"
          label="文档与段落"
          min-width="240"
          max-width="360"
          sortable
        >
          <template #default="{ row }">
            <div class="doc-cell">
              <div class="doc-cell__title">
                <strong>{{ row.document_title }}</strong>
                <StatusBadge v-if="row.is_mandatory" type="danger" size="small" effect="plain">必带红线</StatusBadge>
              </div>
              <div class="doc-cell__meta">第 {{ row.section_index }} 段 · v{{ row.version_no }} {{ row.section_title }}</div>
              <div class="doc-cell__snippet">{{ row.section_text || '（修订待回填或未检索到段落正文）' }}</div>
              <div v-if="row.return_note" class="doc-cell__note">备注：{{ row.return_note }}</div>
            </div>
          </template>
        </el-table-column>

        <el-table-column
          v-if="visibleKeys.includes('library_name')"
          prop="library_name"
          label="知识库"
          min-width="140"
          max-width="220"
          show-overflow-tooltip
          sortable
        />

        <el-table-column
          v-if="visibleKeys.includes('purpose')"
          prop="purpose"
          label="用途"
          min-width="120"
          max-width="160"
          sortable
        >
          <template #default="{ row }">
            <span>{{ row.purpose === 'constraint' ? '红线约束' : row.purpose === 'method' ? '话术示范' : row.purpose === 'blocked' ? '已屏蔽' : '对客事实' }}</span>
          </template>
        </el-table-column>

        <el-table-column
          v-if="visibleKeys.includes('status')"
          prop="status"
          label="状态"
          min-width="120"
          max-width="150"
          sortable
        >
          <template #default="{ row }">
            <StatusBadge
              :type="row.status === 'active' ? 'success' : row.status === 'needs_review' ? 'warning' : row.status === 'blocked' ? 'danger' : 'info'"
              size="small"
              effect="plain"
            >{{ row.status === 'active' ? '已生效' : row.status === 'needs_review' ? '待重审' : row.status === 'returned' ? '已退回' : row.status === 'blocked' ? '已熔断' : '已退役' }}</StatusBadge>
          </template>
        </el-table-column>

        <el-table-column
          v-if="visibleKeys.includes('authorities')"
          prop="is_shareable"
          label="对客授权"
          min-width="160"
          max-width="240"
          sortable
        >
          <template #default="{ row }">
            <div class="auth-flags">
              <span>{{ row.is_shareable ? '可复制原话' : '仅内部参考' }}</span>
              <span v-if="row.has_price_authority"> · 含报价背书</span>
              <div v-if="row.aliases?.length" class="doc-cell__meta">别名：{{ row.aliases.join('、') }}</div>
            </div>
          </template>
        </el-table-column>

        <el-table-column
          v-if="visibleKeys.includes('updated_at')"
          prop="updated_at"
          label="更新时间"
          min-width="160"
          max-width="220"
          show-overflow-tooltip
          sortable
        />

        <el-table-column class-name="table-action-column" label="操作" min-width="240" max-width="320" fixed="right">
          <template #default="{ row }">
            <GlassButton
              v-permission="'knowledge_disclosure:review'"
              variant="link"
              left-icon="Check"
              @click="openApprove(row)"
            >核准</GlassButton>
            <GlassButton
              v-permission="'knowledge_disclosure:review'"
              variant="link"
              link-tone="warning"
              left-icon="Back"
              @click="promptReturn(row)"
            >退回</GlassButton>
            <GlassButton
              v-if="row.status !== 'blocked'"
              v-permission="'knowledge_disclosure:review'"
              variant="link"
              link-tone="danger"
              left-icon="CircleClose"
              @click="handleBlock(row)"
            >熔断</GlassButton>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="approveDialog" title="核准对客知识口径" width="640px">
      <el-form v-if="activeItem" label-position="top">
        <el-form-item label="文档段落">
          <div class="preview-box">{{ activeItem.document_title }} · 第 {{ activeItem.section_index }} 段</div>
        </el-form-item>
        <el-form-item label="外发权限">
          <el-checkbox v-model="approveForm.is_shareable">允许业务员及扩展一键复制对客原话</el-checkbox>
          <el-checkbox v-model="approveForm.has_price_authority">授予金额背书权限（自动回复可引用此段报价）</el-checkbox>
        </el-form-item>
        <el-form-item label="触发别名（逗号分隔）">
          <el-input v-model="approveForm.aliasesText" placeholder="如：#1B, 自然黑, Natural Black" />
        </el-form-item>
        <el-form-item label="适用场景说明">
          <el-input v-model="approveForm.applicability" maxlength="240" placeholder="说明该口径适用或前置限制条件" />
        </el-form-item>
        <el-form-item label="有效期（可选，YYYY-MM-DD）">
          <el-input v-model="approveForm.valid_until" placeholder="留空表示长期有效，如 2027-12-31" />
        </el-form-item>
      </el-form>
      <template #footer>
        <GlassButton variant="ghost" @click="approveDialog = false">取消</GlassButton>
        <GlassButton variant="primary" :loading="submitting" @click="submitApprove">确认核准生效</GlassButton>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import TableTools from '@/components/TableTools.vue'
import { promptAction } from '@/utils/feedback'
import { DISCLOSURE_COLUMN_DEFS, DISCLOSURE_STATUS_OPTIONS, useDisclosureReview } from './composables/useDisclosureReview.js'

const {
  density,
  densityClass,
  visibleKeys,
  panelRef,
  isFullscreen,
  toggleFullscreen,
  statusFilter,
  keyword,
  listResource,
  approveDialog,
  activeItem,
  submitting,
  approveForm,
  reloadRows,
  resetFilters,
  filteredRows,
  openApprove,
  submitApprove,
  handleReturn,
  handleBlock,
  handleImportProfile,
} = useDisclosureReview()

const displayRows = computed(() => filteredRows())

async function promptReturn(row) {
  try {
    const { value } = await promptAction('请输入退回给作者修改的具体原因：', '退回对客口径', {
      confirmButtonText: '退回修改',
      inputPlaceholder: '例如：缺少英文标准翻译或条件描述不明确',
    })
    await handleReturn(row, value)
  } catch {
    // cancelled by user
  }
}

onMounted(() => {
  reloadRows(true)
})
</script>

<style scoped>
.disclosure-page { position: relative; min-height: calc(100vh - var(--topbar-height, 64px)); padding: 20px; background: var(--page-bg); }
.disclosure-panel { position: relative; z-index: 1; }
.doc-cell { display: grid; gap: 4px; }
.doc-cell__title { display: flex; align-items: center; gap: 8px; color: var(--text-primary); }
.doc-cell__meta { color: var(--text-secondary); font-size: 12px; }
.doc-cell__snippet { color: var(--text-regular); font-size: 13px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.doc-cell__note { color: var(--color-danger); font-size: 12px; }
.auth-flags { display: grid; gap: 4px; color: var(--text-regular); font-size: 13px; }
.preview-box { padding: 8px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-md); color: var(--text-primary); background: var(--toolbar-bg); }
</style>
