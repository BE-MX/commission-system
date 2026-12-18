<template>
  <div class="knowledge-updates-page">
    <div class="updates-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora--gold" />
      <div class="lg-aurora__blob lg-aurora--amber" />
      <div class="lg-aurora__blob lg-aurora--peach" />
    </div>

    <div ref="panelRef" class="table-card updates-panel">
      <FilterBar class="toolbar" :loading="loading" :pending="listPageState.hasPendingSearch.value" @search="handleSearch" @reset="handleReset">
        <el-input v-model="filters.q" placeholder="搜索标题或内容" clearable prefix-icon="Search" class="filter-w-lg" />
        <el-select v-model="filters.status" placeholder="处理状态" clearable class="filter-w-sm">
          <el-option v-for="(value, key) in KNOWLEDGE_UPDATE_STATUSES" :key="key" :label="value.label" :value="key" />
        </el-select>
      </FilterBar>

      <div class="action-bar">
        <span class="open-count">未处理 {{ openCount }} 项</span>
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

      <ListPageStatus v-if="listPageState.hasData.value" :error="listPageState.errorMessage.value" :loading="loading" :has-data="listPageState.hasData.value" :data-page="listPageState.dataPage.value" @retry="fetchList" />
      <el-table
        :data="list"
        v-loading="loading"
        border
        class="list-table"
        :class="densityClass"
        :max-height="isFullscreen ? undefined : 640"
        v-sticky-scrollbar
        @sort-change="handleSortChange($event.order ? { sort_field: $event.prop, sort_order: $event.order === 'ascending' ? 'asc' : 'desc' } : {})"
      >
        <template #empty>
          <ListPageStatus :error="listPageState.errorMessage.value" :loading="loading" :has-data="false" @retry="fetchList">
            <el-empty :image-size="96" :description="hasActiveFilters ? '没有符合条件的待更新事项' : '暂无待更新事项'">
              <GlassButton v-if="hasActiveFilters" left-icon="RefreshLeft" @click="handleReset">重置筛选</GlassButton>
            </el-empty>
          </ListPageStatus>
        </template>
        <el-table-column sortable="custom" v-if="visibleKeys.includes('source')" prop="source_type" label="来源" min-width="125" max-width="160">
          <template #default="{ row }">
            <StatusBadge size="small" effect="plain" :type="knowledgeUpdateSource(row.source_type).tagType">{{ knowledgeUpdateSource(row.source_type).label }}</StatusBadge>
          </template>
        </el-table-column>
        <el-table-column sortable="custom" v-if="visibleKeys.includes('title')" prop="title" label="标题" min-width="220" max-width="360" show-overflow-tooltip />
        <el-table-column v-if="visibleKeys.includes('documents')" label="可能受影响的文档" min-width="240" max-width="420">
          <template #default="{ row }">
            <div v-if="knowledgeUpdateAffectedDocuments(row).length" class="document-refs">
              <span v-for="document in knowledgeUpdateAffectedDocuments(row)" :key="document.id" class="document-ref" :title="document.title">{{ document.title }}</span>
            </div>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column sortable="custom" v-if="visibleKeys.includes('created')" prop="created_at" label="时间" min-width="170" max-width="210" show-overflow-tooltip>
          <template #default="{ row }">{{ formatBeijingDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column sortable="custom" v-if="visibleKeys.includes('status')" prop="status" label="状态" min-width="110" max-width="140">
          <template #default="{ row }">
            <StatusBadge size="small" effect="plain" :type="knowledgeUpdateStatus(row.status).tagType">{{ knowledgeUpdateStatus(row.status).label }}</StatusBadge>
          </template>
        </el-table-column>
        <el-table-column class-name="table-action-column" label="操作" min-width="260" max-width="360" fixed="right">
          <template #default="{ row }">
            <GlassButton v-permission="'knowledge:admin'" variant="link" left-icon="EditPen" @click="openEditor(row)">去编辑器</GlassButton>
            <GlassButton v-if="row.status === 'open'" v-permission="'knowledge:admin'" variant="link" link-tone="success" left-icon="CircleCheck" :loading="processingId === row.id" @click="handleDone(row)">已处理</GlassButton>
            <GlassButton v-if="row.status === 'open'" v-permission="'knowledge:admin'" variant="link" link-tone="warning" left-icon="CircleClose" :loading="processingId === row.id" @click="handleIgnore(row)">忽略</GlassButton>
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
        @current-change="handlePageChange"
        @size-change="handleSizeChange"
      />
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useTableView } from '@/composables/useTableView'
import { formatBeijingDateTime } from '@/utils/datetime'
import { useKnowledgeUpdateItems } from './composables/useKnowledgeUpdateItems.js'
import {
  KNOWLEDGE_UPDATE_STATUSES,
  knowledgeUpdateAffectedDocuments,
  knowledgeUpdateSource,
  knowledgeUpdateStatus,
} from './knowledgeUpdateState.js'

const {
  listPageState, loading, list, total, page, pageSize, filters, openCount, processingId,
  fetchList, handleSearch, handleReset, handlePageChange, handleSizeChange, handleSortChange,
  handleDone, handleIgnore, openEditor,
} = useKnowledgeUpdateItems()

const columnDefs = [
  { key: 'source', label: '来源' },
  { key: 'title', label: '标题' },
  { key: 'documents', label: '可能受影响的文档' },
  { key: 'created', label: '时间' },
  { key: 'status', label: '状态' },
]
const { density, densityClass, visibleKeys, panelRef, isFullscreen, toggleFullscreen } = useTableView('knowledge-update-items', columnDefs)
const hasActiveFilters = computed(() => Boolean(filters.q || filters.status !== 'open'))
</script>

<style scoped>
.knowledge-updates-page { position: relative; }
.updates-aurora { inset: -24px -28px; }
.knowledge-updates-page .updates-panel { position: relative; z-index: 1; border: 1px solid var(--dash-glass-border); border-radius: var(--dash-card-radius); background: var(--dash-glass-bg); box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight); overflow: hidden; }
.open-count { color: var(--text-secondary); font-size: 13px; }
.document-refs { display: flex; flex-wrap: wrap; gap: 4px 8px; }
.document-ref { max-width: 100%; overflow: hidden; color: var(--color-primary-text); font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }
.muted { color: var(--text-muted); }
</style>
