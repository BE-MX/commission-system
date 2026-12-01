<!--
  产品风向标 2.0 · 结论驾驶舱：
  - 顶层双视角切换（选品风向 / 趋势与备货），按权限自动定位默认视角，可一键互切
  - 复杂分析留给系统（BCG 四象限、地域偏好倍数 Lift、阿里/TM vs 自主开发渠道亲和度、ABC-XYZ 备货与周转），
    首屏直接呈现带色块与图标的总结结论，完整明细下沉至按需抽屉
  - 默认看全公司大盘并内置个人差距对照，顶部提供「仅看我的」一键切纯个人口径
-->
<template>
  <div class="radar-page">
    <div class="radar-aurora lg-aurora" aria-hidden="true">
      <div class="lg-aurora__blob lg-aurora__blob--gold" />
      <div class="lg-aurora__blob lg-aurora__blob--amber" />
      <div class="lg-aurora__blob lg-aurora__blob--peach" />
    </div>

    <header class="radar-head">
      <div class="head-left">
        <SegmentedControl
          v-if="roleViews.length"
          :model-value="filters.roleView"
          :options="roleViews"
          aria-label="产品风向标视角"
          @change="setRoleView"
        />
        <div class="grade-pills" role="group" aria-label="产品大类范围">
          <button
            v-for="g in GRADE_OPTIONS"
            :key="g.value"
            type="button"
            class="grade-pill"
            :class="{ 'is-active': filters.grade === g.value }"
            :aria-pressed="filters.grade === g.value"
            @click="selectGrade(g.value)"
          >
            {{ g.label }}
            <small v-if="g.value !== 'ALL' && tabKg(g.value) !== null" :class="{ 'is-stale': tabs.days !== filters.window }">{{ kg(tabKg(g.value)) }}</small>
          </button>
        </div>
      </div>

      <div class="head-right">
        <SegmentedControl v-model="filters.window" :options="WINDOW_OPTIONS" size="sm" aria-label="统计时间窗口" @change="onScopeSwitch" />
        <el-select
          v-if="canReadAll"
          v-model="filters.scopeKey"
          clearable
          filterable
          placeholder="对照：我"
          class="radar-scope-select"
          @change="() => load('scope')"
        >
          <el-option-group v-if="scopes.teams.length" label="按团队">
            <el-option v-for="t in scopes.teams" :key="`team:${t}`" :label="`${t} 团队`" :value="`team:${t}`" />
          </el-option-group>
          <el-option-group v-if="scopes.users.length" label="按业务员">
            <el-option v-for="u in scopes.users" :key="`user:${u.user_id}`" :label="u.team ? `${u.name}（${u.team}）` : u.name" :value="`user:${u.user_id}`" />
          </el-option-group>
        </el-select>

        <button
          v-if="canToggleOnlyMine"
          type="button"
          class="mine-toggle"
          :class="{ 'is-active': filters.onlyMine }"
          :aria-pressed="filters.onlyMine"
          @click="toggleOnlyMine"
        >
          {{ filters.onlyMine ? `仅看${shareLabel}（已开）` : `仅看${shareLabel}` }}
        </button>

        <el-popover placement="bottom-end" :width="340" trigger="click">
          <template #reference>
            <button type="button" class="rule-trigger" aria-label="查看口径与算法说明"><el-icon><QuestionFilled /></el-icon></button>
          </template>
          <div class="rule-popover">
            <p v-if="radar"><strong>统计周期：</strong>{{ shortDate(radar.window.current[0]) }} ~ {{ shortDate(radar.window.current[1]) }}（对比前 {{ radar.window.days }} 天）</p>
            <p><strong>渠道归并：</strong>阿里/TM（TM咨询+阿里询盘+信保）、自主开发（社媒开发+转介绍）、其他渠道。</p>
            <p><strong>地域偏好倍数：</strong>某地区该属性占比 ÷ 全公司占比，≥1.2× 标为明显偏好（单国客户数 &lt;3 自动隐藏）。</p>
            <p v-if="radar?.inventory?.authorized"><strong>备货与周转：</strong>有效可售天数 = (可用+在途) ÷ 日均销量；备货分层按销量（主力/腰部/长尾）× 近 6 个完整月稳定度（稳单/波动/偶发）自动归类。</p>
            <p v-if="radar?.unclassified?.kg"><strong>未归类：</strong>本期另有 {{ kg(radar.unclassified.kg) }}（配件/费用等）未计入三大类。</p>
          </div>
        </el-popover>
      </div>
    </header>

    <ListPageStatus v-if="error" :error="error" :loading="loading" :has-data="!!radar" :paged="false" @retry="() => load('scope')" />

    <div v-if="loading && !radar" class="radar-skeleton" aria-busy="true" aria-label="正在加载产品风向标">
      <div class="sk-kpis"><div v-for="n in 4" :key="n" class="radar-card sk-box"><span class="sk-bar sk-w-40" /><span class="sk-bar sk-h-lg sk-w-70" /></div></div>
      <div class="sk-grid"><div v-for="n in 2" :key="n" class="radar-card sk-box"><span class="sk-bar sk-w-40" /><span v-for="r in 4" :key="r" class="sk-bar" /></div></div>
    </div>

    <div v-if="radar" class="radar-body" :class="{ 'is-scope-busy': scopeLoading }" :aria-busy="scopeLoading">
      <!-- 首屏 3 秒结论速览条 -->
      <section v-if="radar.headlines?.length" class="headline-strip" aria-label="核心风向结论">
        <div v-for="(item, idx) in radar.headlines" :key="idx" class="headline-chip" :class="`headline-chip--${item.tone}`">
          <span class="hl-badge">{{ item.label }}</span>
          <span class="hl-text">{{ item.text }}</span>
        </div>
      </section>

      <div class="collapse-shell" :class="{ 'is-open': !comparable }">
        <div class="collapse-inner">
          <div class="ref-banner" role="status">
            <el-icon><WarningFilled /></el-icon>
            <span>对比期含旧库估算数据（本期确切 {{ percent(radar.credibility.current.credible_share) }}，上期 {{ percent(radar.credibility.previous.credible_share) }}），涨跌仅供参考</span>
          </div>
        </div>
      </div>

      <!-- 核心指标卡 -->
      <section class="radar-summary" :class="{ 'is-three': !showShareCard }" :aria-label="`${radar.grade_label} 总览`">
        <div class="summary-card">
          <span class="summary-label">{{ radar.only_mine ? `${shareLabel}本期销量` : `${radar.grade_label} 本期销量` }}</span>
          <strong class="summary-value">{{ kg(radar.summary.kg) }}<small>{{ count(radar.summary.quantity) }} 件</small></strong>
        </div>
        <div class="summary-card">
          <span class="summary-label">上期销量</span>
          <strong class="summary-value">{{ kg(radar.summary.prev_kg) }}</strong>
        </div>
        <div class="summary-card">
          <span class="summary-label">变化<em v-if="!comparable" class="ref-pill">参考</em></span>
          <strong class="summary-value" :class="deltaClass(radar.summary.delta_kg)">
            {{ deltaText(radar.summary.delta_kg) }}<small>{{ growthText(summaryRow) }}</small>
          </strong>
        </div>
        <div v-if="showShareCard" class="summary-card">
          <span class="summary-label">{{ shareLabel }}的份额</span>
          <strong v-if="radar.summary.my_kg !== null" class="summary-value">
            {{ kg(radar.summary.my_kg) }}<small>{{ radar.only_mine ? '当前仅看本人订单' : `占 ${percent(radar.summary.my_share)}` }}</small>
          </strong>
          <strong v-else class="summary-value is-muted">—<small>右上可切换团队或业务员</small></strong>
        </div>
      </section>

      <!-- 按角色视角呈现核心决策驾驶舱 -->
      <template v-if="filters.roleView === 'sales' && radar.selection">
        <RadarSelectionView
          :selection="radar.selection"
          :view="filters.view"
          :view-options="VIEW_OPTIONS"
          :comparable="comparable"
          :has-share="radar.share_scope.mode !== 'none'"
          :only-mine="radar.only_mine"
          :excluded-qty="radar.summary.excluded_quantity"
          :group-count="radar.summary.group_count"
          :busy="viewLoading"
          @change-view="onViewChange"
          @open-item="openItem"
          @open-ranking="openRanking"
        />
      </template>

      <template v-else-if="filters.roleView === 'supervisor' && radar.macro">
        <RadarSupervisorView
          :macro="radar.macro"
          :inventory="radar.inventory"
          :active-grade="filters.grade"
          :comparable="comparable"
          @select-grade="selectGrade"
          @open-item="openItem"
          @open-attr="openAttr"
          @open-stock-cell="openStockCell"
          @go-stock="goStockOverview"
        />
      </template>

      <RadarRegionalChannel
        :regional="radar.regional"
        :channels="radar.channels"
        :comparable="comparable"
        :has-share="radar.share_scope.mode !== 'none'"
        :only-mine="radar.only_mine"
        :share-label="shareLabel"
        @open-attr="openAttr"
        @open-segment="openSegment"
      />

      <!-- AI 深度分析：具体大类下按需展开，不抢首屏 -->
      <RadarInsightCard
        v-if="radar.grade !== 'ALL'"
        :insight="insight"
        :grade-label="radar.grade_label"
        :window-days="radar.window.days"
        :html="insightHtml"
        :content-key="insightContentKey"
        :stale="insightStale"
        :in-cooldown="inCooldown"
        :cooldown-seconds="cooldownRemainingSeconds"
        :disabled="loading"
        @explain="explain"
      />
      <div v-else class="radar-card ai-grade-prompt">
        <span>需要大类级 AI 深度总结？切换具体大类即可生成：</span>
        <div class="ai-grade-btns">
          <button v-for="g in ['B1', 'B3', '50']" :key="g" type="button" class="grade-pill" @click="selectGrade(g)">
            查看 {{ g === '50' ? '50%幅度' : g }} AI 分析
          </button>
        </div>
      </div>
    </div>

    <RadarRankingDrawer
      v-if="radar?.selection"
      :visible="rankingVisible"
      :dim-title="dimTitle"
      :dims="radar?.dims || []"
      :dim-labels="radar?.dim_labels || {}"
      :table="table"
      :quick-filter-counts="quickFilterCounts"
      :filtered-rows="filteredRows"
      :paged-rows="pagedRows"
      :comparable="comparable"
      :show-my-share="radar?.summary?.my_kg !== null"
      :only-mine="!!radar?.only_mine"
      :share-label="shareLabel"
      @update:visible="rankingVisible = $event"
      @sort="onSort"
      @reset="resetTableFilters"
      @open-item="openItem"
    />

    <RadarSegmentDrawer
      :segment="segment"
      @update:visible="segment.visible = $event"
      @change-dim="changeSegmentDim"
      @retry="openSegment(segment.type, segment.value, segment.label, segment.dim)"
      @open-item="openItem"
    />

    <RadarStockCellDrawer
      v-if="radar?.inventory?.authorized"
      :stock-cell="stockCell"
      @update:visible="stockCell.visible = $event"
      @retry="openStockCell(stockCell.cell)"
      @open-item="openItem"
      @go-stock="goStockOverview"
    />

    <RadarDetailDrawer
      :detail="detail"
      :title="detailTitle"
      :customer-link="customerLink"
      :can-see-customers="canSeeCustomers"
      :can-pivot-to-spec="Boolean(radar?.selection)"
      :too-many-models="tooManyModels"
      :model-count="linkModels.length"
      :max-link-models="MAX_LINK_MODELS"
      @update:visible="detail.visible = $event"
      @retry="openItem({ values: detail.values })"
      @drill-down="drillDown"
      @drill-back="drillBack"
      @step="stepDetail"
      @go-customers="goCustomers"
      @pivot-spec="pivotToSpecFilter"
    />
  </div>
</template>

<script setup>
import { QuestionFilled, WarningFilled } from '@element-plus/icons-vue'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'
import { formatMoney } from '@/utils/money'
import RadarDetailDrawer from './components/RadarDetailDrawer.vue'
import RadarInsightCard from './components/RadarInsightCard.vue'
import RadarRankingDrawer from './components/RadarRankingDrawer.vue'
import RadarRegionalChannel from './components/RadarRegionalChannel.vue'
import RadarSegmentDrawer from './components/RadarSegmentDrawer.vue'
import RadarSelectionView from './components/RadarSelectionView.vue'
import RadarStockCellDrawer from './components/RadarStockCellDrawer.vue'
import RadarSupervisorView from './components/RadarSupervisorView.vue'
import SegmentedControl from './components/SegmentedControl.vue'
import {
  GRADE_OPTIONS, VIEW_OPTIONS, WINDOW_OPTIONS, isNewAppearance, useProductRadar,
} from './composables/useProductRadar'

const {
  filters, roleViews, radar, tabs, canReadAll, loading, scopeLoading, viewLoading, error, scopes, comparable,
  rankingVisible, table, quickFilterCounts, filteredRows, pagedRows, onSort, resetTableFilters, openRanking,
  detail, segment, stockCell, insight, inCooldown, cooldownRemainingSeconds,
  load, loadScopes, openItem, drillDown, drillBack, stepDetail, pivotToSpecFilter,
  openSegment, changeSegmentDim, openStockCell, explain, switchScope, setRoleView,
} = useProductRadar()
const router = useRouter()
const auth = useAuthStore()

const kg = value => (value === null || value === undefined ? '—' : `${formatMoney(value, 1)} kg`)
const count = value => formatMoney(value, 0)
const percent = value => (value === null || value === undefined ? '—' : `${formatMoney((Number(value) || 0) * 100, 0)}%`)
const shortDate = value => (value ? String(value).slice(5) : '')
const deltaText = value => `${value > 0 ? '+' : ''}${formatMoney(value, 1)} kg`
const trendClass = value => (value > 0 ? 'is-up' : value < 0 ? 'is-down' : '')
const deltaClass = value => (comparable.value ? trendClass(value) : 'is-ref')
const growthText = row => {
  if (row.growth === null || row.growth === undefined) return isNewAppearance(row) ? '新出现' : '—'
  return `${row.growth > 0 ? '+' : ''}${formatMoney(row.growth * 100, 0)}%`
}
const summaryRow = computed(() => {
  const s = radar.value?.summary
  return s ? { kg: s.kg, prev_kg: s.prev_kg, growth: s.growth } : { kg: 0, prev_kg: 0, growth: null }
})

const showShareCard = computed(() => radar.value?.summary?.my_kg !== null || canReadAll.value)
const shareLabel = computed(() => (radar.value?.share_scope?.mode === 'none' ? '我' : radar.value?.share_scope?.label || '我'))
const canToggleOnlyMine = computed(() => radar.value?.share_scope?.mode && radar.value.share_scope.mode !== 'none')
const tabKg = grade => tabs.value.items.find(tab => tab.grade === grade)?.kg ?? null
const dimTitle = computed(() => (radar.value ? radar.value.dims.map(d => radar.value.dim_labels[d]).join(' × ') : ''))
const detailTitle = computed(() => (detail.values ? Object.values(detail.values).join(' · ') : '详情'))

const insightHtml = computed(() => DOMPurify.sanitize(marked.parse(insight.data?.content || '', { gfm: true, breaks: true })))
const insightContentKey = computed(() => `${radar.value?.grade}-${radar.value?.window?.days}-${insight.data?.created_at || ''}`)
const insightStale = computed(() => {
  const saved = insight.data?.summary_kg
  const current = radar.value?.summary?.kg
  return Boolean(insight.data?.reused && saved !== null && saved !== undefined && current !== undefined && Math.abs(saved - current) >= 0.05)
})

const canSeeCustomers = computed(() => auth.hasPermission('order_intelligence:read'))
const MAX_LINK_MODELS = 20
const linkModels = computed(() => detail.data?.models || [])
const tooManyModels = computed(() => linkModels.value.length > MAX_LINK_MODELS)
const customerLink = computed(() => {
  if (!detail.data || !canSeeCustomers.value || !linkModels.value.length || tooManyModels.value) return null
  const color = detail.data.values.color
  return { path: '/invoice/order-intelligence', query: { tab: 'customers', ...(color ? { colors: color } : {}), models: linkModels.value } }
})
const goCustomers = () => customerLink.value && router.push(customerLink.value)
const goStockOverview = () => router.push('/stock/overview')

function selectGrade(grade) {
  if (filters.grade === grade) return
  filters.grade = grade
  onScopeSwitch()
}
function onViewChange(view) {
  filters.view = view
  load('view')
}
function toggleOnlyMine() {
  filters.onlyMine = !filters.onlyMine
  load('scope')
}
function openAttr(dim, name) {
  openItem({ key: name, values: { [dim]: name } }, [])
}
function onScopeSwitch() {
  switchScope()
  load('scope')
  if (canReadAll.value) loadScopes()
}

onMounted(async () => {
  await load('scope')
  if (radar.value?.share_scope?.can_read_all) loadScopes()
})
</script>

<style scoped>
.radar-page { position: relative; display: flex; flex-direction: column; gap: 12px; }
.radar-aurora { inset: -24px -28px; }
.radar-head, .radar-skeleton, .radar-body { position: relative; z-index: 1; }
.radar-body { display: flex; flex-direction: column; gap: 12px; transition: opacity var(--motion-fast) var(--ease-out-strong); }
.radar-body.is-scope-busy { opacity: 0.55; transition-delay: 120ms; pointer-events: none; }

.radar-head { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: center; justify-content: space-between; }
.head-left, .head-right { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.radar-scope-select { width: 152px; }

.grade-pills { display: inline-flex; flex-wrap: wrap; gap: 6px; }
.grade-pill, .mine-toggle { display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 11px; border: 1px solid var(--border-color); border-radius: 999px; background: var(--card-bg); color: var(--text-secondary); font-family: var(--font-display); font-size: 12px; font-weight: 600; cursor: pointer; font-variant-numeric: tabular-nums; transition: background-color var(--motion-fast) ease, border-color var(--motion-fast) ease, color var(--motion-fast) ease, transform var(--motion-press) var(--ease-out-strong); }
.grade-pill small { color: var(--text-muted); font-family: var(--font-body); font-size: 11px; font-weight: 400; transition: opacity var(--motion-fast) ease; }
.grade-pill small.is-stale { opacity: 0.45; }
.grade-pill.is-active, .mine-toggle.is-active { border-color: var(--tag-gold-border); background: var(--tag-gold-bg); color: var(--tag-gold-text); }
.grade-pill.is-active small { color: var(--tag-gold-text); }
.grade-pill:active, .mine-toggle:active { transform: scale(0.97); }
.grade-pill:focus-visible, .mine-toggle:focus-visible, .rule-trigger:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.rule-trigger { display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; border: 1px solid var(--border-color); border-radius: 8px; background: var(--card-bg); color: var(--text-secondary); cursor: pointer; }
.rule-popover p { margin: 0 0 8px; font-size: 12px; line-height: 1.6; color: var(--text-secondary); }
.rule-popover p:last-child { margin-bottom: 0; }
.rule-popover strong { color: var(--text-primary); }

.headline-strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px; }
.headline-chip { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border-radius: 12px; border: 1px solid var(--border-color); font-size: 13px; line-height: 1.45; font-variant-numeric: tabular-nums; }
.headline-chip--gold { background: var(--tag-gold-bg); border-color: var(--tag-gold-border); }
.headline-chip--success { background: var(--tag-success-bg); border-color: var(--tag-success-border); }
.headline-chip--info { background: var(--tag-info-bg); border-color: var(--tag-info-border); }
.headline-chip--warning { background: var(--tag-warning-bg); border-color: var(--tag-warning-border); }
.headline-chip--danger { background: var(--tag-danger-bg); border-color: var(--tag-danger-border); }
.hl-badge { padding: 2px 7px; border-radius: 6px; font-family: var(--font-display); font-size: 11px; font-weight: 700; white-space: nowrap; flex-shrink: 0; background: rgba(255, 255, 255, 0.72); color: var(--text-primary); }
.hl-text { color: var(--text-primary); font-weight: 500; }

.collapse-shell { display: grid; grid-template-rows: 0fr; opacity: 0; transition: grid-template-rows var(--motion-fast) var(--ease-out-strong), opacity var(--motion-fast) var(--ease-out-strong); }
.collapse-shell.is-open { grid-template-rows: 1fr; opacity: 1; transition: grid-template-rows var(--motion-base) var(--ease-out-strong), opacity var(--motion-base) var(--ease-out-strong); }
.collapse-inner { overflow: hidden; min-height: 0; }
.ref-banner { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border: 1px solid var(--tag-warning-border); border-radius: 10px; background: var(--tag-warning-bg); color: var(--tag-warning-text); font-size: 12px; }

.radar-summary { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.radar-summary.is-three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.summary-card, .radar-card { padding: 13px 16px; border: 1px solid var(--dash-glass-border); border-radius: var(--dash-card-radius); background: var(--dash-glass-bg); box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight); }
.summary-label { display: inline-flex; align-items: center; gap: 6px; color: var(--text-secondary); font-size: 12px; }
.ref-pill { padding: 1px 6px; border-radius: 4px; background: var(--tag-warning-bg); color: var(--tag-warning-text); font-style: normal; font-size: 10px; font-weight: 700; }
.summary-value { display: block; margin-top: 5px; font-family: var(--font-display); font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; line-height: 1.2; }
.summary-value small { margin-left: 8px; color: var(--text-secondary); font-family: var(--font-body); font-size: 12px; font-weight: 400; }
.is-up { color: var(--color-success-text); }
.is-down { color: var(--color-danger); }
.is-ref, .is-muted { color: var(--text-secondary); }

.ai-grade-prompt { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; font-size: 13px; color: var(--text-secondary); }
.ai-grade-btns { display: flex; flex-wrap: wrap; gap: 8px; }

.radar-skeleton { display: flex; flex-direction: column; gap: 12px; }
.sk-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.sk-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.sk-box { display: flex; flex-direction: column; gap: 10px; }
.sk-bar { display: block; height: 14px; width: 100%; border-radius: 6px; background: var(--border-color); opacity: 0.5; animation: radar-pulse 1.4s ease-in-out infinite; }
.sk-h-lg { height: 24px; }
.sk-w-40 { width: 40%; }
.sk-w-70 { width: 70%; }
@keyframes radar-pulse { 0%, 100% { opacity: 0.35; } 50% { opacity: 0.7; } }

@media (max-width: 1080px) {
  .radar-summary, .radar-summary.is-three, .sk-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .sk-grid { grid-template-columns: 1fr; }
}
@media (max-width: 768px) {
  .radar-aurora { inset: 0; }
  .summary-value { font-size: 18px; }
  .summary-value small { display: block; margin-left: 0; margin-top: 2px; }
  .radar-scope-select { width: 100%; }
}
@media (prefers-reduced-motion: reduce) {
  .radar-body.is-scope-busy { transition-delay: 0ms; }
  .sk-bar { animation: none; opacity: 0.45; }
  .grade-pill:active, .mine-toggle:active { transform: none; }
}
</style>
