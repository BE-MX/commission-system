<template>
  <div class="disclosure-page">
    <div class="disclosure-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <div ref="panelRef" class="table-card disclosure-panel">
      <FilterBar
        class="toolbar"
        :loading="loading"
        :pending="listPageState.hasPendingSearch.value"
        @search="listPageState.handleSearch"
        @reset="listPageState.handleReset"
      >
        <el-select v-model="filters.status" clearable class="filter-w-md" placeholder="全部状态（默认隐藏已退役）">
          <el-option
            v-for="opt in DISCLOSURE_STATUS_OPTIONS"
            :key="opt.value || 'all'"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <el-input
          v-model="filters.keyword"
          clearable
          prefix-icon="Search"
          class="filter-w-lg"
          placeholder="搜索文档标题、段落内容或别名"
        />
        <el-checkbox v-model="filters.include_retired">显示已退役</el-checkbox>
      </FilterBar>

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
          :loading="loading"
          @refresh="listPageState.fetchList()"
          @fullscreen="toggleFullscreen"
        />
      </div>

      <ListPageStatus
        v-if="listPageState.hasData.value"
        :error="listPageState.errorMessage.value"
        :loading="loading"
        :has-data="listPageState.hasData.value"
        :data-page="listPageState.dataPage.value"
        @retry="listPageState.fetchList()"
      />

      <el-table
        :data="rows"
        v-loading="loading"
        border
        class="list-table"
        :class="densityClass"
        :max-height="isFullscreen ? undefined : 640"
        @sort-change="onSortChange"
        v-sticky-scrollbar
      >
        <template #empty>
          <ListPageStatus
            :error="listPageState.errorMessage.value"
            :loading="loading"
            :has-data="false"
            @retry="listPageState.fetchList()"
          >
            <el-empty :image-size="96" :description="hasActiveFilters ? '没有符合条件的记录' : '暂无对客口径审批记录'">
              <GlassButton v-if="hasActiveFilters" left-icon="RefreshLeft" @click="listPageState.handleReset()">重置筛选</GlassButton>
            </el-empty>
          </ListPageStatus>
        </template>

        <el-table-column
          v-if="visibleKeys.includes('document_title')"
          prop="document_title"
          label="文档与段落"
          min-width="240"
          max-width="360"
          sortable="custom"
        >
          <template #default="{ row }">
            <div class="doc-cell">
              <div class="doc-cell__title">
                <strong>{{ row.document_title }}</strong>
                <StatusBadge v-if="row.is_mandatory" type="danger" size="small" effect="plain">必带红线</StatusBadge>
              </div>
              <div class="doc-cell__meta">第 {{ row.section_index }} 段 · v{{ row.version_no }} {{ row.section_title }}</div>
              <div class="doc-cell__snippet">{{ row.section_text || '（尚未绑定当前段落或待重绑）' }}</div>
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
          sortable="custom"
        />

        <el-table-column
          v-if="visibleKeys.includes('purpose')"
          prop="purpose"
          label="用途"
          min-width="120"
          max-width="160"
          sortable="custom"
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
          sortable="custom"
        >
          <template #default="{ row }">
            <StatusBadge
              :type="row.status === 'active' ? 'success' : row.status === 'needs_review' ? 'warning' : row.status === 'blocked' ? 'danger' : 'info'"
              size="small"
              effect="plain"
            >{{ disclosureStatusMeta(row.status).text }}</StatusBadge>
          </template>
        </el-table-column>

        <el-table-column
          v-if="visibleKeys.includes('authorities')"
          prop="is_shareable"
          label="对客授权"
          min-width="170"
          max-width="260"
          sortable="custom"
        >
          <template #default="{ row }">
            <div class="auth-flags">
              <span>{{ row.is_shareable ? '可复制原话' : '仅内部参考' }}</span>
              <span v-if="row.has_price_authority"> · 含报价背书</span>
              <div class="doc-cell__meta">有效期：{{ formatBeijingDate(row.valid_until, { fallback: '长期有效' }) }}</div>
              <div v-if="row.aliases?.length" class="doc-cell__meta">别名：{{ row.aliases.join('、') }}</div>
            </div>
          </template>
        </el-table-column>

        <el-table-column
          v-if="visibleKeys.includes('updated_at')"
          prop="updated_at"
          label="更新时间"
          min-width="170"
          max-width="220"
          show-overflow-tooltip
          sortable="custom"
        >
          <template #default="{ row }">{{ formatBeijingDateTime(row.updated_at) }}</template>
        </el-table-column>

        <el-table-column class-name="table-action-column" label="操作" min-width="240" max-width="320" fixed="right">
          <template #default="{ row }">
            <GlassButton
              v-if="canApproveRow(row)"
              v-permission="'knowledge_disclosure:review'"
              variant="link"
              left-icon="Check"
              @click="openApprove(row)"
            >核准</GlassButton>
            <GlassButton
              v-if="canReturnRow(row)"
              v-permission="'knowledge_disclosure:review'"
              variant="link"
              link-tone="warning"
              left-icon="Back"
              @click="promptReturn(row)"
            >退回</GlassButton>
            <GlassButton
              v-if="canBlockRow(row)"
              v-permission="'knowledge_disclosure:review'"
              variant="link"
              link-tone="danger"
              left-icon="CircleClose"
              @click="handleBlock(row)"
            >熔断</GlassButton>
            <span v-if="!canApproveRow(row) && !canReturnRow(row) && !canBlockRow(row)" class="retired-hint">已退役</span>
          </template>
        </el-table-column>
      </el-table>

      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100]"
        layout="total, sizes, prev, pager, next"
        class="pager"
        @current-change="listPageState.handlePageChange"
        @size-change="listPageState.handleSizeChange"
      />
    </div>

    <el-dialog v-model="approveDialog" title="核准对客知识口径" width="640px">
      <el-form v-if="activeItem" label-position="top">
        <el-form-item label="文档段落">
          <div class="preview-box">{{ activeItem.document_title }} · 第 {{ activeItem.section_index }} 段</div>
        </el-form-item>
        <el-form-item v-if="activeItem.available_sections?.length" label="绑定目标段落（原段落未匹配时请重新指定）">
          <el-select v-model="approveForm.section_index" class="field-full">
            <el-option
              v-for="sec in activeItem.available_sections"
              :key="sec.section_index"
              :label="`第 ${sec.section_index} 段 · ${sec.title}`"
              :value="sec.section_index"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="外发权限">
          <el-checkbox v-model="approveForm.is_shareable" :disabled="!canShareActiveItem()">
            允许业务员及扩展一键复制对客原话
          </el-checkbox>
          <el-checkbox v-model="approveForm.has_price_authority">
            授予金额背书权限（自动回复可引用此段报价）
          </el-checkbox>
        </el-form-item>
        <el-form-item label="触发别名（逗号分隔）">
          <el-input v-model="approveForm.aliasesText" placeholder="如：#1B, 自然黑, Natural Black" />
        </el-form-item>
        <el-form-item label="适用场景说明">
          <el-input v-model="approveForm.applicability" maxlength="240" placeholder="说明该口径适用或前置限制条件" />
        </el-form-item>
        <el-form-item label="有效期（可选，北京时间）">
          <el-date-picker
            v-model="approveForm.valid_until"
            type="date"
            value-format="YYYY-MM-DD"
            clearable
            placeholder="留空表示长期有效"
            class="field-full"
          />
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
import FilterBar from '@/components/FilterBar.vue'
import TableTools from '@/components/TableTools.vue'
import { formatBeijingDate, formatBeijingDateTime } from '@/utils/datetime'
import { promptAction } from '@/utils/feedback'
import {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  canApproveRow,
  canBlockRow,
  canReturnRow,
  disclosureStatusMeta,
  useDisclosureReview,
} from './composables/useDisclosureReview.js'

const {
  density,
  densityClass,
  visibleKeys,
  panelRef,
  isFullscreen,
  toggleFullscreen,
  listPageState,
  filters,
  rows,
  total,
  page,
  pageSize,
  loading,
  hasActiveFilters,
  approveDialog,
  activeItem,
  submitting,
  approveForm,
  canShareActiveItem,
  openApprove,
  submitApprove,
  handleReturn,
  handleBlock,
  handleImportProfile,
} = useDisclosureReview()

function onSortChange({ prop, order }) {
  listPageState.handleSortChange(
    order ? { sort_field: prop, sort_order: order === 'ascending' ? 'asc' : 'desc' } : {},
  )
}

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
</script>

<style scoped>
.disclosure-page { position: relative; min-height: calc(100vh - var(--topbar-height, 64px)); padding: 20px; background: var(--page-bg); }
.disclosure-panel { position: relative; z-index: 1; }
.doc-cell { display: grid; gap: 4px; }
.doc-cell__title { display: flex; align-items: center; gap: 8px; color: var(--text-primary); }
.doc-cell__meta { color: var(--text-secondary); font-size: 12px; }
.doc-cell__snippet { color: var(--text-secondary); font-size: 13px; line-height: 1.5; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.doc-cell__note { color: var(--color-danger); font-size: 12px; }
.auth-flags { display: grid; gap: 4px; color: var(--text-secondary); font-size: 13px; }
.retired-hint { color: var(--text-muted); font-size: 12px; }
.preview-box { padding: 8px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-md); color: var(--text-primary); background: var(--toolbar-bg); }
.field-full { width: 100%; }
</style>
