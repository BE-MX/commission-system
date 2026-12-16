<template>
  <div class="diagnosis-page">
    <div class="diagnosis-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <header class="page-head diagnosis-head">
      <div>
        <h1>可见性与覆盖诊断</h1>
        <p>Agent 没查到时，先定位是知识库内容缺口、对客口径未核准，还是账号缺少库权限。</p>
      </div>
    </header>

    <section class="metrics-grid" aria-label="覆盖与权限概览">
      <OverviewMetricCard
        v-for="card in overviewCards"
        :key="card.key"
        :label="card.label"
        :value="card.value"
        :hint="card.hint"
        :tone="card.tone"
        :icon="METRIC_ICONS[card.key]"
      />
    </section>

    <div ref="panelRef" class="table-card diagnosis-card">
      <FilterBar
        class="toolbar"
        :loading="loading"
        :pending="hasPendingSearch"
        @search="handleSearch"
        @reset="handleReset"
      >
        <el-select
          v-model="selectedUserId"
          filterable
          remote
          reserve-keyword
          :remote-method="searchUsers"
          :loading="userSearchLoading"
          class="filter-w-lg"
          placeholder="搜索并选择待诊断账号"
          @change="handleUserChange"
          @visible-change="open => { if (!open) resetUserSearch() }"
        >
          <el-option
            v-for="u in users"
            :key="u.id"
            :label="`${u.real_name} (${u.username})${u.is_active ? '' : ' · 已停用'}`"
            :value="u.id"
          />
        </el-select>
        <el-select v-model="draftFilters.scope" class="filter-w-md" placeholder="库筛选范围">
          <el-option
            v-for="opt in DIAGNOSIS_SCOPE_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <el-input
          v-model="draftFilters.keyword"
          clearable
          prefix-icon="Search"
          class="filter-w-md"
          placeholder="搜索知识库名称或原因"
        />
        <template v-if="targetUser" #summary>
          <div class="target-summary">
            <span>诊断对象：<strong>{{ targetUser.real_name }}</strong>（{{ targetUser.username }}）</span>
            <StatusBadge :type="targetUser.is_active ? 'success' : 'danger'" size="small" effect="plain">
              {{ targetUser.is_active ? '账号启用' : '账号已停用' }}
            </StatusBadge>
            <StatusBadge :type="targetUser.has_knowledge_read ? 'info' : 'danger'" size="small" effect="plain">
              {{ targetUser.has_knowledge_read ? '持有 knowledge:read' : '缺少 knowledge:read' }}
            </StatusBadge>
            <span v-if="targetUser.department" class="muted-meta">部门：{{ targetUser.department }}</span>
          </div>
        </template>
      </FilterBar>

      <div class="action-bar">
        <span class="section-heading">知识库可见性与 ACL 依据</span>
        <TableTools
          v-model:visible-keys="visibleKeys"
          v-model:density="density"
          :columns="DIAGNOSIS_LIBRARY_COLUMNS"
          :fullscreen="isFullscreen"
          :loading="loading"
          @refresh="fetchDiagnosis()"
          @fullscreen="toggleFullscreen"
        />
      </div>

      <ListPageStatus
        v-if="libraries.length > 0"
        :error="errorMessage"
        :loading="loading"
        :has-data="libraries.length > 0"
        :paged="false"
        @retry="fetchDiagnosis()"
      />

      <el-table
        :data="libraries"
        v-loading="loading"
        border
        class="list-table"
        :class="densityClass"
        v-sticky-scrollbar
      >
        <template #empty>
          <ListPageStatus
            :error="errorMessage"
            :loading="loading"
            :has-data="false"
            :paged="false"
            @retry="fetchDiagnosis()"
          >
            <el-empty :image-size="88" :description="hasActiveFilters ? '没有符合筛选条件的知识库' : '暂无知识库记录'">
              <GlassButton v-if="hasActiveFilters" left-icon="RefreshLeft" @click="handleReset">重置筛选</GlassButton>
            </el-empty>
          </ListPageStatus>
        </template>

        <el-table-column
          v-if="visibleKeys.includes('name')"
          prop="name"
          label="知识库"
          min-width="190"
          max-width="260"
          :sortable="false"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="visibleKeys.includes('category')"
          prop="category"
          label="库类型"
          min-width="130"
          max-width="160"
          :sortable="false"
        >
          <template #default="{ row }">{{ libraryCategoryLabel(row.category) }}</template>
        </el-table-column>
        <el-table-column
          v-if="visibleKeys.includes('visibility')"
          prop="visibility"
          label="可见范围"
          min-width="190"
          max-width="240"
          :sortable="false"
        >
          <template #default="{ row }">
            <span v-if="row.managed_by">托管域：{{ row.managed_by }}</span>
            <span v-else>{{ libraryVisibilityLabel(row.visibility) }}</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="visibleKeys.includes('access_status')"
          prop="accessible"
          label="检索与可读性"
          min-width="160"
          max-width="190"
          :sortable="false"
        >
          <template #default="{ row }">
            <StatusBadge :type="libraryAccessBadge(row).type" size="small" effect="plain">
              {{ libraryAccessBadge(row).text }}
            </StatusBadge>
          </template>
        </el-table-column>
        <el-table-column
          v-if="visibleKeys.includes('published_doc_count')"
          prop="published_doc_count"
          label="发布文档"
          min-width="130"
          max-width="160"
          :sortable="false"
        />
        <el-table-column
          v-if="visibleKeys.includes('section_count')"
          prop="section_count"
          label="有效段落"
          min-width="130"
          max-width="160"
          :sortable="false"
        />
        <el-table-column
          v-if="visibleKeys.includes('reason')"
          prop="reason"
          label="权限依据 / 排除原因"
          min-width="250"
          max-width="380"
          :sortable="false"
        >
          <template #default="{ row }">
            <span class="reason-text">{{ row.reason }}</span>
          </template>
        </el-table-column>
        <el-table-column class-name="table-action-column" label="操作" min-width="220" max-width="280" fixed="right">
          <template #default="{ row }">
            <GlassButton
              v-if="row.can_toggle_visibility"
              v-permission="'knowledge:admin'"
              variant="link"
              left-icon="Switch"
              :loading="submittingId === row.id"
              @click="handleToggleVisibility(row)"
            >{{ row.visibility === 'all_readers' ? '改为仅成员' : '开放全员只读' }}</GlassButton>
            <GlassButton
              v-if="row.can_add_member"
              v-permission="'knowledge:admin'"
              variant="link"
              link-tone="primary"
              left-icon="User"
              :loading="submittingId === row.id"
              @click="handleQuickAddViewer(row)"
            >加为只读成员</GlassButton>
            <span v-if="!row.can_toggle_visibility && !row.can_add_member" class="muted-meta">—</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="table-card diagnosis-card">
      <div class="section-bar">
        <span class="section-heading">{{ categories.length ? `${categories.length} 类` : '' }}知识骨架覆盖情况（基于 sys_dict 与已发布非托管文档）</span>
        <span v-if="diagnosis?.summary?.unclassified_doc_count" class="muted-meta">
          另有未归入知识骨架文档 {{ diagnosis.summary.unclassified_doc_count }} 篇
        </span>
      </div>
      <el-table :data="categories" v-loading="loading" border class="list-table" :class="densityClass" v-sticky-scrollbar>
        <el-table-column prop="label" label="类目" min-width="160" max-width="220" :sortable="false" />
        <el-table-column prop="code" label="类目编码" min-width="160" max-width="220" :sortable="false" />
        <el-table-column prop="coverage_status" label="覆盖状态" min-width="160" max-width="190" :sortable="false">
          <template #default="{ row }">
            <StatusBadge :type="categoryCoverageBadge(row).type" size="small" effect="plain">
              {{ categoryCoverageBadge(row).text }}
            </StatusBadge>
          </template>
        </el-table-column>
        <el-table-column prop="visible_docs" label="可见 / 总文档" min-width="160" max-width="190" :sortable="false">
          <template #default="{ row }">{{ row.visible_docs }} / {{ row.total_docs }}</template>
        </el-table-column>
        <el-table-column prop="visible_sections" label="可见段落" min-width="130" max-width="160" :sortable="false" />
        <el-table-column prop="active_disclosures" label="对客口径 (生效/待审)" min-width="200" max-width="240" :sortable="false">
          <template #default="{ row }">{{ row.active_disclosures }} / {{ row.pending_disclosures }}</template>
        </el-table-column>
        <el-table-column prop="gap_hint" label="诊断说明" min-width="240" max-width="400" :sortable="false" />
      </el-table>
    </div>

    <div class="diagnosis-panels">
      <section class="table-card diagnosis-card">
        <div class="section-bar">
          <span class="section-heading">知识消费者链路与外部 MCP 工具</span>
          <span class="muted-meta">
            活跃 MCP Token {{ mcpTokens.active_count }} 个 · 最近调用 {{ formatBeijingDateTime(mcpTokens.last_used_at, { fallback: '暂无记录' }) }}
          </span>
        </div>
        <div class="diag-list">
          <div v-for="ch in channels" :key="ch.channel" class="diag-row">
            <div class="diag-row__main">
              <strong>{{ ch.label }}</strong>
              <p class="muted-meta">{{ ch.summary }} · {{ ch.note }}</p>
            </div>
            <StatusBadge :type="ch.ready ? 'success' : 'warning'" size="small" effect="plain">
              {{ ch.ready ? '可用' : '受限' }}
            </StatusBadge>
          </div>
        </div>
        <div class="diag-subhead">MCP / Agent 知识工具</div>
        <div class="diag-list">
          <div v-for="tool in tools" :key="tool.name" class="diag-row">
            <div class="diag-row__main">
              <code>{{ tool.name }}</code>
              <p class="muted-meta">{{ tool.scope }} · {{ tool.description }}</p>
            </div>
            <StatusBadge :type="tool.permitted_for_user ? 'success' : 'danger'" size="small" effect="plain">
              {{ tool.permitted_for_user ? '可调用' : '无权限' }}
            </StatusBadge>
          </div>
        </div>
      </section>

      <section class="table-card diagnosis-card">
        <div class="section-bar">
          <span class="section-heading">内置 Agent Profile 白名单与个人 MCP Token</span>
          <span class="muted-meta">仅展示 Token 备注与状态（不返回哈希与明文）</span>
        </div>
        <div class="diag-list">
          <div v-for="prof in agentProfiles" :key="`${prof.profile_key}-${prof.version}`" class="diag-row">
            <div class="diag-row__main">
              <strong>{{ prof.name }}</strong>
              <span class="muted-meta">（{{ prof.profile_key }} · v{{ prof.version }} · {{ prof.runtime }}）</span>
              <p class="muted-meta">
                知识工具：{{ prof.knowledge_tools.length ? prof.knowledge_tools.join(', ') : '未配置' }}
              </p>
            </div>
            <StatusBadge :type="prof.has_full_doc_tool ? 'danger' : 'success'" size="small" effect="plain">
              {{ prof.has_full_doc_tool ? '含整篇读取(违规)' : '仅目录与段落' }}
            </StatusBadge>
          </div>
        </div>
        <div class="diag-subhead">目标账号 MCP Token（共 {{ mcpTokens.tokens.length }} 个）</div>
        <div v-if="mcpTokens.tokens.length" class="diag-list">
          <div v-for="tk in mcpTokens.tokens" :key="tk.id" class="diag-row">
            <div class="diag-row__main">
              <strong>{{ tk.label }}</strong>
              <p class="muted-meta">最近使用：{{ formatBeijingDateTime(tk.last_used_at, { fallback: '从未使用' }) }}</p>
            </div>
            <StatusBadge :type="tk.is_active ? 'success' : 'info'" size="small" effect="plain">
              {{ tk.is_active ? '有效' : '已撤销' }}
            </StatusBadge>
          </div>
        </div>
        <p v-else class="muted-meta empty-note">该账号暂无个人 MCP access token</p>
      </section>
    </div>
  </div>
</template>

<script setup>
import { Collection, DataAnalysis, Document, Key } from '@element-plus/icons-vue'

import FilterBar from '@/components/FilterBar.vue'
import OverviewMetricCard from '@/components/OverviewMetricCard.vue'
import TableTools from '@/components/TableTools.vue'
import { formatBeijingDateTime } from '@/utils/datetime'
import {
  DIAGNOSIS_LIBRARY_COLUMNS,
  DIAGNOSIS_SCOPE_OPTIONS,
  categoryCoverageBadge,
  libraryAccessBadge,
  libraryCategoryLabel,
  libraryVisibilityLabel,
  useCoverageDiagnosis,
} from './composables/useCoverageDiagnosis.js'

const METRIC_ICONS = {
  libraries: Collection,
  sections: Document,
  categories: DataAnalysis,
  agents: Key,
}

const {
  panelRef,
  density,
  densityClass,
  visibleKeys,
  isFullscreen,
  toggleFullscreen,
  selectedUserId,
  draftFilters,
  hasPendingSearch,
  hasActiveFilters,
  loading,
  userSearchLoading,
  errorMessage,
  submittingId,
  diagnosis,
  users,
  targetUser,
  overviewCards,
  libraries,
  categories,
  tools,
  channels,
  mcpTokens,
  agentProfiles,
  fetchDiagnosis,
  searchUsers,
  resetUserSearch,
  handleUserChange,
  handleSearch,
  handleReset,
  handleToggleVisibility,
  handleQuickAddViewer,
} = useCoverageDiagnosis()
</script>

<style scoped>
.diagnosis-page { position: relative; display: grid; gap: 16px; padding: 20px; min-height: calc(100vh - var(--header-height)); background: var(--page-bg); }
.diagnosis-head { position: relative; z-index: 1; }
.diagnosis-head h1 { margin: 0 0 4px; font-family: var(--font-display); font-size: 22px; color: var(--text-primary); }
.diagnosis-head p { margin: 0; font-size: 13px; color: var(--text-secondary); }
.metrics-grid { position: relative; z-index: 1; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }
.diagnosis-card { position: relative; z-index: 1; display: grid; gap: 12px; }
.target-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 13px; color: var(--text-secondary); }
.section-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 12px 16px 0; }
.section-heading { font-family: var(--font-display); font-weight: 700; font-size: 14px; color: var(--text-primary); }
.muted-meta { margin: 0; font-size: 12px; color: var(--text-secondary); }
.reason-text { font-size: 13px; color: var(--text-secondary); }
.diagnosis-panels { position: relative; z-index: 1; display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }
.diag-list { display: grid; gap: 8px; padding: 0 16px 14px; }
.diag-subhead { padding: 8px 16px 0; border-top: 1px solid var(--border-color); font-size: 13px; font-weight: 600; color: var(--text-primary); }
.diag-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 10px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-md); background: var(--card-bg); transition: border-color var(--motion-fast) var(--ease-out-strong); }
.diag-row__main { min-width: 0; display: grid; gap: 4px; color: var(--text-primary); font-size: 13px; }
.diag-row__main code { font-family: var(--font-mono); font-size: 12px; }
.empty-note { padding: 0 16px 16px; }
@media (prefers-reduced-motion: reduce) { .diag-row { transition: none; } }
</style>
