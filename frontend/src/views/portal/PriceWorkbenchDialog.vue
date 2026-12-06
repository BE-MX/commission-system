<script setup>
import CatalogAccessMatrix from './CatalogAccessMatrix.vue'
import PriceWorkbenchConfirm from './PriceWorkbenchConfirm.vue'
import PriceWorkbenchTable from './PriceWorkbenchTable.vue'
import { CATALOG_GRADES, ruleText } from './catalogAccessDraft.mjs'
import { percentText, PRICE_MODES, rateRange } from './priceWorkbench.mjs'
import { usePriceWorkbench } from './usePriceWorkbench'

const props = defineProps({ access: { type: Object, required: true }, start: { type: Object, default: () => ({}) } })
const emit = defineEmits(['close', 'changed', 'denied'])
const {
  data, state, loading, error, failure, draft, invalid, pending, selected, undoStack, filters, tab, narrowed,
  overview, batch, batchPanel, recoveryBanner, priceTable, confirmOpen, acknowledged, confirmError, reason, sending, recovery,
  closeLocked, frozen, editable, items, visible, hasRule, defaultLabel, typical, missing, driftRows, suggestedMissing,
  views, rows, selectedOutside, scope, scopedSpecific, filterOptions, filterChips, resetKey, impact,
  canSave, plan, scopeTypical, overviewGroups, unavailableCount, load, resetFilters, openBatch, closeBatch,
  showMissing, showDrift, showChanged, setMatrixFilters, select, keepInScope, stage, undo, edit, commit, applyBatch, openConfirm,
  save, close, beforeClose, discard,
} = usePriceWorkbench(props, emit)
const narrowedLabel = { recent: '本次新授权、还没有专属价', missing: '未设专属价的在售商品', drift: '已偏离设定比例' }
function recalculate(rows, single = false) {
  const entries = rows.filter(row => row.recalculated_price != null)
    .map(row => ({ row, change: { unit_price: row.recalculated_price, recalculate: true } }))
  if (!entries.length) return
  stage(entries, `已按原比例重算 ${entries.length} 个商品（未保存）`)
  if (!single) showChanged()
}
</script>

<template>
  <el-dialog :model-value="true" append-to-body class="portal-price-workbench" width="1120px"
    :title="state === 'denied' ? '商品价格 · 权限需要核对' : `${editable ? '商品价格' : '查看商品价格'} · ${access.company_display_name}`"
    :close-on-click-modal="false" :close-on-press-escape="!closeLocked && !confirmOpen" :show-close="!closeLocked"
    :before-close="beforeClose" @update:model-value="value => { if (!value) emit('close') }">
    <div class="price-workspace" :aria-busy="loading || sending || undefined">
      <div v-if="recovery" ref="recoveryBanner" tabindex="-1" role="alert" class="price-note" :class="state === 'uncertain' ? 'danger-note' : 'warning-note'">
        <span>{{ state === 'uncertain' ? '保存结果未确认。请先读取当前价格核对结果，避免重复提交。' : failure }}</span>
        <GlassButton :loading="loading" @click="load">{{ state === 'uncertain' ? '读取当前价格并放弃草稿' : '读取最新价格（放弃草稿）' }}</GlassButton>
      </div>
      <div v-if="error" class="price-note danger-note" role="alert">
        <span>{{ error }}</span><GlassButton v-if="!recovery && state !== 'denied'" :loading="loading" @click="load">重新读取</GlassButton>
      </div>
      <template v-if="loading && !data"><p role="status">正在读取商品价格…</p><el-skeleton :rows="6" /></template>
      <template v-if="data">
        <div v-if="data.status === 'review_required'" class="price-note danger-note">客户身份待复核，完成复核后才能调整价格。</div>
        <div v-if="data.rule_unavailable" class="price-note danger-note">客户调价规则需要核对，目前所有商品都无法报价。请在「订单发票 · 价格配置」中核对。</div>
        <div v-if="!data.can_view_price" class="price-note">客户尚未开启查价，暂时看不到这些价格。</div>
        <div v-if="missing.length && editable && !frozen && tab !== 'default' && !narrowed && !batch" class="price-note warning-note">
          <span>{{ missing.length }} 个在售商品没有专属价，按标准价报价。</span>
          <GlassButton @click="showMissing(false)">只看这 {{ missing.length }} 个</GlassButton>
          <GlassButton variant="primary" @click="showMissing(true)">{{ suggestedMissing == null ? '给它们设价' : `按标准价 ${percentText(suggestedMissing)} 给它们设价` }}</GlassButton>
        </div>
        <div v-if="driftRows.length" class="price-note warning-note" aria-label="在售商品的设定比例">
          <span>{{ driftRows.length }} 个商品已偏离设定比例</span>
          <GlassButton :disabled="frozen" @click="showDrift">查看</GlassButton>
          <GlassButton v-if="editable && driftRows.some(row => row.recalculated_price != null)"
            variant="primary" :disabled="frozen" @click="recalculate(driftRows)">按原比例重算</GlassButton>
        </div>
        <section class="price-overview">
          <div class="overview-head">
            <strong>价格概览</strong>
            <span class="overview-count">在售已授权 {{ visible.length }} 个<template v-if="items.length > visible.length">（另保留 {{ items.length - visible.length }} 个已下架）</template> · 专属价 {{ impact.specific }} 个
              <template v-if="unavailableCount"> · <span class="warning">{{ unavailableCount }} 个无法报价</span></template>
            </span>
            <GlassButton variant="link" :disabled="Boolean(batch)" :aria-expanded="overview" @click="overview = !overview">{{ overview ? '收起概览' : '展开概览' }}</GlassButton>
          </div>
          <template v-if="overview">
            <CatalogAccessMatrix :families="overviewGroups" interactive label="系列与等级价格分布" :family="filters.family" :grade="filters.grade" @filter="setMatrixFilters">
              <template #cell="{ group, grade, cell }">
                <span class="visually-hidden">{{ group.name }} {{ CATALOG_GRADES[grade] || '' }}，</span>专属价 <strong>{{ cell.granted }}</strong> / {{ cell.total }}
                <small class="matrix-sub">
                  {{ cell.rates.length ? rateRange(cell.rates) : cell.missing || cell.unavailable === cell.total ? '' : `按${defaultLabel}` }}
                  <span v-if="cell.unavailable" class="warning">{{ cell.unavailable }} 个无法报价</span>
                  <span v-if="cell.missing" class="warning">{{ cell.missing }} 个按标准价</span>
                  <span v-if="cell.changed">改 {{ cell.changed }}</span>
                </small>
              </template>
            </CatalogAccessMatrix>
            <small v-if="data.family_count > overviewGroups.filter(group => group.code).length">
              另有 {{ data.family_count - overviewGroups.filter(group => group.code).length }} 个系列没有在售授权
            </small>
          </template>
          <div v-else class="overview-summary">
            <template v-if="typical.size">{{ [...typical.values()].map(entry => `${entry.name} ${percentText(entry.rate)}`).join(' · ') }}</template>
            <template v-else-if="data.rule_unavailable">按客户规则（需核对）</template>
            <template v-else-if="data.rule">客户规则 {{ ruleText(data.rule) }}</template>
          </div>
        </section>
        <div class="price-tabs" role="group" aria-label="定价状态">
          <button v-for="view in views" :key="view.key" type="button" :aria-pressed="tab === view.key" @click="tab = view.key">{{ view.label }} <span>{{ view.rows.length }}</span></button>
        </div>
        <div class="price-filters">
          <el-input v-model="filters.keyword" class="price-keyword" placeholder="搜索型号或色号" aria-label="搜索型号或色号" clearable />
          <el-select v-for="field in filterOptions" :key="field.key" v-model="filters[field.key]" :aria-label="field.label" :placeholder="`全部${field.label}`" popper-class="price-workbench-popover" clearable>
            <el-option v-for="[key, text] in field.options" :key="key" :label="text" :value="key" />
          </el-select>
        </div>
        <div v-if="narrowed || filterChips.length" class="price-tools">
          <el-tag v-if="narrowed" closable @close="narrowed = ''; selected = new Set()">{{ narrowedLabel[narrowed] }}</el-tag>
          <el-tag v-for="chip in filterChips" :key="chip.key" closable @close="filters[chip.key] = ''">{{ chip.label }}</el-tag>
          <GlassButton variant="link" @click="resetFilters">清空条件</GlassButton>
        </div>
        <div v-if="editable && !frozen" class="price-tools">
          <template v-if="selected.size">
            <span>已选 {{ selected.size }} 个<template v-if="selectedOutside">，{{ selectedOutside }} 个在筛选范围外</template></span>
            <GlassButton v-if="selectedOutside" variant="link" @click="keepInScope">只保留当前筛选里的</GlassButton>
            <GlassButton v-if="rows.length > selected.size - selectedOutside" variant="link" @click="select(rows, true)">选择全部 {{ rows.length }} 个筛选结果</GlassButton>
            <GlassButton variant="link" @click="selected = new Set()">取消选择</GlassButton>
          </template>
          <span v-else-if="narrowed || filterChips.length || tab !== 'all'">筛选出 {{ rows.length }} 个，其中专属价 {{ scopedSpecific }} 个</span>
          <span v-else class="price-desktop-hint">按系列筛选、勾选商品或直接编辑单价。</span>
          <div class="price-tools-right">
            <GlassButton v-if="tab === 'changed' && !selected.size" :disabled="!rows.length"
              @click="stage(rows.map(row => ({ row })), '已撤销这些改动')">全部撤销这些改动</GlassButton>
            <template v-else>
              <GlassButton variant="primary" :disabled="!scope.length || Boolean(batch)" @click="openBatch()">{{ !selected.size && !narrowed && !filterChips.length && tab === 'all' ? '全部批量调价' : '批量调价' }}（{{ scope.length }}）</GlassButton>
              <GlassButton v-if="scopedSpecific && (selected.size || narrowed || filterChips.length || tab !== 'all')"
                :disabled="Boolean(batch)" @click="openBatch('clear')">清除专属价（{{ scopedSpecific }}）</GlassButton>
            </template>
          </div>
        </div>
        <section v-if="batch && !recovery && !confirmOpen" ref="batchPanel" class="price-batch" aria-label="批量调价">
          <div class="overview-head"><strong>批量调价 · {{ scope.length }} 个{{ selected.size ? '已选' : '筛选范围内的' }}商品</strong><GlassButton variant="link" @click="closeBatch">收起</GlassButton></div>
          <div class="price-tabs" role="group" aria-label="调价方式">
            <button v-for="(label, mode) in PRICE_MODES" :key="mode" type="button" :aria-pressed="batch.mode === mode"
              @click="batch.mode = mode; batch.value = ''">{{ label }}</button>
          </div>
          <div v-if="batch.mode !== 'clear'" class="price-tools batch-input-row">
            <el-input v-model="batch.value" inputmode="decimal" aria-label="调价数值" placeholder="例如 5 或 -3">
              <template #suffix>{{ ['standard', 'current'].includes(batch.mode) ? '%' : 'USD' }}</template>
            </el-input>
            <small v-if="['standard', 'current'].includes(batch.mode)">按计算结果四舍五入，10 美元及以上保留 2 位，以下保留 3 位。</small>
            <small v-else-if="batch.mode === 'delta'">按现价增减，最多保留 4 位小数。</small>
            <template v-if="batch.mode === 'standard' && scopeTypical.length">
              <small>同系列现有比例</small>
              <GlassButton v-for="entry in scopeTypical" :key="entry.name" variant="link" @click="batch.value = String(entry.rate)">{{ entry.name }} {{ percentText(entry.rate) }}</GlassButton>
            </template>
            <small v-if="batch.mode === 'standard' && scopeTypical.length > 1">所选商品跨系列，可按系列分别设价。</small>
          </div>
          <div class="price-preview" role="status">
            <span v-if="plan.error" class="warning">{{ plan.error }}</span>
            <template v-else>
              <strong>将改动 {{ plan.changes.length }} 个</strong>（与已保存的价格相比）
              · 涨价 {{ plan.impact.up }} · 降价 {{ plan.impact.down }}
              <span v-if="plan.impact.clear"> · 清除专属价 {{ plan.impact.clear }}</span>
              <span v-if="plan.same"> · {{ plan.same }} 个没有变化</span>
              <span v-if="plan.missingStandard" class="warning"> · {{ plan.missingStandard }} 个缺标准价，跳过</span>
              <span v-if="plan.noQuote" class="warning"> · {{ plan.noQuote }} 个当前无法报价，跳过</span>
              <span v-if="plan.unquotable" class="warning"> · {{ plan.unquotable }} 个改动后仍无法报价</span>
              <span v-if="plan.withdrawn"> · {{ plan.withdrawn }} 个已下架，跳过</span>
              <span v-if="plan.impact.below.length" class="warning"> · {{ plan.impact.below.length }} 个低于标准价</span>
              <span v-if="plan.impact.large.length" class="warning"> · {{ plan.impact.large.length }} 个变动超过 20%</span>
            </template>
          </div>
          <div class="price-tools-right">
            <GlassButton @click="closeBatch">取消</GlassButton>
            <GlassButton variant="primary" data-batch-apply :disabled="plan.error !== '' || !plan.changes.length" @click="applyBatch">应用到 {{ plan.changes.length }} 个商品</GlassButton>
          </div>
        </section>
        <PriceWorkbenchTable ref="priceTable" :rows="rows" :draft="draft" :selected="selected" :invalid="invalid" :pending="pending"
          :editable="editable" :frozen="frozen" :has-rule="hasRule" :bad-rule="data.rule_unavailable" :mixed="missing.length > 0"
          :reset-key="resetKey" :changed-tab="tab === 'changed'"
          @edit="edit" @commit="commit" @select="select" @revert="row => stage([{ row }])"
          @clear="row => stage([{ row, change: { unit_price: null } }], '已标记清除专属价（未保存）')" @recalculate="row => recalculate([row], true)" />
      </template>
    </div>
    <template #footer>
      <div class="price-tools price-footer">
        <template v-if="editable && (draft.size || invalid.size || undoStack.length)">
          <strong>本次改动 {{ draft.size }} 个 · 涨价 {{ impact.up }} · 降价 {{ impact.down }}</strong>
          <GlassButton v-if="draft.size" variant="link" @click="showChanged">查看</GlassButton>
          <GlassButton variant="link" :disabled="frozen || !undoStack.length" @click="undo">撤销上一步</GlassButton>
          <GlassButton v-if="draft.size || invalid.size" variant="link" :disabled="frozen" @click="discard">放弃全部改动</GlassButton>
        </template>
        <div class="price-tools-right">
          <GlassButton :disabled="closeLocked || confirmOpen" @click="close">关闭</GlassButton>
          <GlassButton v-if="editable" v-permission="'portal_access:admin'" variant="primary" :disabled="frozen || !(canSave || invalid.size)" @click="openConfirm">保存价格（{{ draft.size }}）</GlassButton>
        </div>
      </div>
    </template>
  </el-dialog>
  <PriceWorkbenchConfirm v-if="confirmOpen" v-model:reason="reason" v-model:acknowledged="acknowledged"
    :impact="impact" :count="draft.size" :default-label="defaultLabel" :can-view-price="data.can_view_price"
    :sending="sending" :error="confirmError" @cancel="confirmOpen = false" @save="save" />
</template>

<style scoped>
.price-workspace { min-width: 0; display: flex; flex-direction: column; flex: 1; gap: 8px; }
.price-overview, .price-batch { background: var(--color-primary-light); border-radius: var(--card-radius); padding: 8px 10px; }
.overview-head, .price-tools, .price-tools-right, .price-tabs, .price-note { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 8px; }
.overview-head > button { margin-left: auto; }
.overview-head span, .overview-summary, small, .price-tools { color: var(--text-secondary); }
.overview-summary:empty { display: none; }
.matrix-sub { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px; }
.price-tools-right { margin-left: auto; justify-content: flex-end; }
.price-note { background: var(--color-primary-light); border-radius: var(--card-radius); padding: 8px 10px; }
.warning-note { background: var(--tag-warning-bg); color: var(--color-warning-text); }
.danger-note { background: var(--tag-danger-bg); color: var(--color-danger-text); }
.warning { color: var(--color-warning-text); }
.price-tabs button { border: 1px solid var(--border-color); background: var(--card-bg); color: var(--text-secondary); border-radius: 7px; cursor: pointer; font: inherit; padding: 4px 9px; }
.price-tabs button[aria-pressed="true"] { border-color: var(--color-primary); background: var(--color-primary-light); color: var(--color-primary-text); }
.price-tabs button span { font-size: 12px; }
.price-filters { display: grid; grid-template-columns: minmax(140px, 1.8fr) repeat(5, minmax(0, 1fr)); gap: 6px; }
.price-batch { display: grid; gap: 8px; }
.batch-input-row .el-input { width: 165px; }
.price-preview { padding: 6px 8px; border-radius: 6px; background: var(--card-bg); color: var(--text-primary); }
[data-batch-apply] { scroll-margin-bottom: 8px; }
.price-footer button { margin: 0; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 760px) {
  .price-filters { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .price-keyword { grid-column: 1 / -1; }
  .overview-count { order: 1; flex-basis: 100%; }
  .price-overview .overview-head { gap: 2px 8px; }
  .price-note { padding: 6px 8px; gap: 4px 6px; }
  .price-note button { min-height: 32px; height: auto; padding: 3px 10px; }
  .price-desktop-hint { display: none; }
}
</style>
<style>
.portal-price-workbench.el-dialog { max-width: calc(100vw - 20px); height: calc(100dvh - 24px); margin: 12px auto; }
.portal-price-workbench .el-dialog__body { min-height: 0; flex: 1; overflow-y: auto; display: flex; padding-top: 8px; padding-bottom: 8px; }
.portal-price-workbench .el-dialog__header { padding-bottom: 6px; }
.portal-price-workbench .el-dialog__footer { padding-top: 8px; }
@media (prefers-color-scheme: dark) {
  .portal-price-workbench .el-tag {
    --el-tag-bg-color: var(--color-primary-light);
    --el-tag-border-color: var(--border-color);
    --el-tag-text-color: var(--color-primary-text);
    --el-tag-hover-color: var(--color-primary-text);
  }
  :is(.portal-price-workbench, .price-confirm) {
    --button-surface: var(--row-hover);
    --button-text: var(--text-primary);
    --button-border: var(--border-color);
    --button-quiet-hover: var(--price-workbench-quiet-hover);
    --button-disabled-bg: var(--price-workbench-disabled-bg);
    --button-disabled-text: var(--text-tertiary);
    --button-primary-text: var(--color-primary-text);
    --button-primary-text-hover: var(--login-gold-light);
    --button-primary-text-active: var(--login-gold-light);
  }
}
@media (max-width: 760px) {
  .portal-price-workbench.el-dialog { --el-dialog-padding-primary: 0px; }
  .portal-price-workbench .el-dialog__body, .portal-price-workbench .el-dialog__header, .portal-price-workbench .el-dialog__footer { padding-left: 10px; padding-right: 10px; }
  .portal-price-workbench .el-dialog__header { padding-top: 14px; }
  .portal-price-workbench .el-dialog__footer { padding-bottom: 10px; }
}
</style>
