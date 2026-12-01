<!--
  业务主管首屏（趋势与备货决策）：
  1. 大盘结构与 12 个月 B1/B3/50%幅度 堆叠趋势 + 头部集中度（Top-3）
  2. 库存健康与 ABC-XYZ 矩阵 + 三张高辨识度备货行动卡（急需提前备货 / 高周转优先 / 滞销停备）
-->
<template>
  <section class="sup-wrap">
    <!-- 宏观结构与趋势 -->
    <div class="sup-top-grid">
      <article class="sup-card">
        <header class="card-head">
          <div>
            <h3>三大类结构与近 12 个月走势</h3>
            <p>
              <template v-if="activeMonth">
                <strong>{{ activeMonth.month }}</strong>：合计 {{ kg(activeMonth.total_kg) }}（B1 {{ kg(activeMonth.B1) }} · B3 {{ kg(activeMonth.B3) }} · 50% {{ kg(activeMonth['50']) }}）
                <em v-if="activeMonth.partial" class="m-tag">截至 {{ activeMonth.days_covered }} 日</em>
                <em v-else-if="!activeMonth.credible" class="m-tag">估算月</em>
              </template>
              <template v-else>悬停或点击月份查看结构拆分；点击下方大类卡片快速切换过滤</template>
            </p>
          </div>
        </header>

        <div class="grade-strip">
          <button
            v-for="g in macro.grade_mix"
            :key="g.grade"
            type="button"
            class="grade-pill-card"
            :class="[`grade-pill-card--${g.grade}`, { 'is-active': activeGrade === g.grade }]"
            @click="$emit('select-grade', activeGrade === g.grade ? 'ALL' : g.grade)"
          >
            <span class="gp-name"><i class="g-dot" :class="`g-dot--${g.grade}`" />{{ g.label }}</span>
            <strong class="gp-share">{{ pct(g.share) }}</strong>
            <span class="gp-meta">
              {{ kg(g.kg) }}
              <em v-if="comparable" :class="g.share_change_pp > 0 ? 'is-up' : g.share_change_pp < 0 ? 'is-down' : ''">
                {{ g.share_change_pp > 0 ? '+' : '' }}{{ g.share_change_pp }}pp
              </em>
            </span>
          </button>
        </div>

        <ol class="stack-bars" @mouseleave="hoveredMonth = null">
          <li
            v-for="(m, idx) in macro.monthly_stacked"
            :key="m.month"
            :class="{ 'is-partial': m.partial, 'is-estimate': !m.credible, 'is-active': activeMonthIdx === idx }"
            @mouseenter="hoveredMonth = idx"
          >
            <button type="button" class="stack-btn" @click="pinnedMonth = pinnedMonth === idx ? null : idx">
              <span class="stack-col" :style="{ height: `${Math.max(4, (m.total_kg / maxMonthKg) * 104)}px` }">
                <i v-if="m['50'] > 0" class="seg-50" :style="{ flexGrow: m['50'] }" />
                <i v-if="m.B3 > 0" class="seg-B3" :style="{ flexGrow: m.B3 }" />
                <i v-if="m.B1 > 0" class="seg-B1" :style="{ flexGrow: m.B1 }" />
              </span>
              <small>{{ m.month.slice(5) === '01' || idx === 0 ? `${m.month.slice(2, 4)}/${m.month.slice(5)}` : m.month.slice(5) }}</small>
            </button>
          </li>
        </ol>
      </article>

      <article class="sup-card">
        <header class="card-head">
          <div>
            <h3>热销集中程度</h3>
            <p>前 3 名卖得越集中，越适合做常规现货；越分散，越适合按单定制</p>
          </div>
        </header>
        <div class="conc-list">
          <div v-for="c in macro.concentration" :key="c.dim" class="conc-row">
            <div class="conc-top">
              <strong>前 3 个{{ c.label }}占 <b>{{ pct(c.top3_share) }}</b></strong>
              <span class="conc-verdict" :class="`conc-verdict--${concVerdict(c.top3_share).tone}`">{{ concVerdict(c.top3_share).label }}</span>
            </div>
            <div class="conc-track"><i class="conc-fill" :style="{ transform: `scaleX(${Math.max(0.03, c.top3_share)})` }" /></div>
            <div class="conc-items">
              <button v-for="it in c.top3" :key="it.name" type="button" class="conc-chip" @click="$emit('open-attr', c.dim, it.name)">
                {{ it.name }} · {{ pct(it.share) }}
              </button>
              <span class="conc-total">共 {{ c.total_groups }} 种</span>
            </div>
          </div>
        </div>
      </article>
    </div>

    <!-- 库存与备货决策（需 stock:read） -->
    <template v-if="inventory.authorized">
      <div class="inv-kpi-strip">
        <div class="inv-kpi inv-kpi--danger">
          <span>急需提前备货</span>
          <strong>{{ inventory.kpis.urgent_count }}<small>款畅销低可售</small></strong>
        </div>
        <div class="inv-kpi inv-kpi--gold">
          <span>高周转优先备货</span>
          <strong>{{ inventory.kpis.high_turnover_count }}<small>款快周转稳单</small></strong>
        </div>
        <div class="inv-kpi inv-kpi--warn">
          <span>滞销建议停备</span>
          <strong>{{ inventory.kpis.slow_count }}<small>款零动销/积压</small></strong>
        </div>
        <div class="inv-kpi inv-kpi--info">
          <span>中位可售天数</span>
          <strong>{{ inventory.kpis.median_dos ?? '—' }}<small>天 · 在库 {{ count(inventory.kpis.total_enable_qty) }} / 在途 {{ count(inventory.kpis.total_in_transit_qty) }}</small></strong>
        </div>
      </div>

      <!-- 三类备货行动卡片 -->
      <div class="stock-actions-grid">
        <article class="sup-card action-card action-card--danger">
          <header class="card-head">
            <div>
              <h3>急需提前备货</h3>
              <p>A/B 级畅销且有效可售天数低于生产周期</p>
            </div>
            <GlassButton variant="link" left-icon="Box" @click="$emit('go-stock')">去备货</GlassButton>
          </header>
          <ol v-if="inventory.urgent_restock.length" class="stock-list">
            <li v-for="r in inventory.urgent_restock" :key="r.key">
              <button type="button" class="stock-row" @click="$emit('open-item', r, inventory.urgent_restock)">
                <div class="stock-main">
                  <span class="stock-name"><em class="abc-tag">{{ r.abc }}{{ r.xyz }}</em>{{ r.key }}</span>
                  <span class="stock-sub">可用 {{ count(r.enable_count) }} + 在途 {{ count(r.in_transit_qty) }} 件 · 建议补 <b>+{{ count(r.suggested_qty) }}</b></span>
                </div>
                <span class="dos-pill is-danger">可售 {{ r.dos }} 天</span>
              </button>
            </li>
          </ol>
          <p v-else class="empty-txt">当前无低于备货周期的畅销 SKU</p>
        </article>

        <article class="sup-card action-card action-card--gold">
          <header class="card-head">
            <div>
              <h3>高周转优先备货</h3>
              <p>动销快、需求较稳定（X/Y）且周转率领先</p>
            </div>
            <GlassButton variant="link" left-icon="Box" @click="$emit('go-stock')">去备货</GlassButton>
          </header>
          <ol v-if="inventory.high_turnover.length" class="stock-list">
            <li v-for="r in inventory.high_turnover" :key="r.key">
              <button type="button" class="stock-row" @click="$emit('open-item', r, inventory.high_turnover)">
                <div class="stock-main">
                  <span class="stock-name"><em class="abc-tag">{{ r.abc }}{{ r.xyz }}</em>{{ r.key }}</span>
                  <span class="stock-sub">本期 {{ count(r.sales_qty) }} 件 · 可用 {{ count(r.enable_count) }} / 在途 {{ count(r.in_transit_qty) }}</span>
                </div>
                <span class="dos-pill is-gold">{{ r.sold_out ? '售罄快周转' : `年化 ${r.annualized_turnover}×` }}</span>
              </button>
            </li>
          </ol>
          <p v-else class="empty-txt">本期暂无高周转优先项</p>
        </article>

        <article class="sup-card action-card action-card--warn">
          <header class="card-head">
            <div>
              <h3>滞销建议停备</h3>
              <p>有现货但长期零动销或走弱且可售超 180 天</p>
            </div>
            <GlassButton variant="link" left-icon="Box" @click="$emit('go-stock')">查库存</GlassButton>
          </header>
          <ol v-if="inventory.slow_stop.length" class="stock-list">
            <li v-for="r in inventory.slow_stop" :key="r.key">
              <button type="button" class="stock-row" @click="$emit('open-item', r, inventory.slow_stop)">
                <div class="stock-main">
                  <span class="stock-name"><em class="abc-tag is-muted">{{ r.abc }}{{ r.xyz }}</em>{{ r.key }}</span>
                  <span class="stock-sub">{{ r.reason }} · 本期售 {{ count(r.sales_qty) }} 件</span>
                </div>
                <span class="dos-pill is-warn">压货 {{ count(r.enable_count) }} 件</span>
              </button>
            </li>
          </ol>
          <p v-else class="empty-txt">当前无明显滞销积压 SKU</p>
        </article>
      </div>

      <!-- 备货分层矩阵（大白话标签 + 点击看明细） -->
      <article class="sup-card">
        <header class="card-head">
          <div>
            <h3>备货分层矩阵（按销量 × 稳定性）</h3>
            <p>纵向看“卖得多不多”（主力 / 腰部 / 长尾），横向看“每个月稳不稳”（稳单 / 波动 / 偶发）——点击任意格子查看具体产品明细</p>
          </div>
        </header>
        <div class="matrix-grid">
          <button
            v-for="cell in inventory.abc_xyz"
            :key="cell.code"
            type="button"
            class="matrix-cell"
            :class="`matrix-cell--${cellMeta(cell.code).tone}`"
            @click="$emit('open-stock-cell', cell.code)"
          >
            <div class="mc-top">
              <span class="mc-title-wrap">
                <strong>{{ cellMeta(cell.code).title }}</strong>
                <em class="mc-code">{{ cell.code }}</em>
              </span>
              <span class="mc-action">{{ cellMeta(cell.code).action }}<el-icon class="mc-arrow"><ArrowRight /></el-icon></span>
            </div>
            <div class="mc-nums"><b>{{ cell.count }}</b> 款 · {{ kg(cell.sales_kg) }} · 存 {{ count(cell.enable_qty) }} 件</div>
          </button>
        </div>
      </article>
    </template>

    <div v-else class="sup-card no-stock-note">
      当前账号无「销量备货一览（stock:read）」权限，已展示大盘结构趋势；如需查看库存周转与备货行动清单请联系管理员授权。
    </div>
  </section>
</template>

<script setup>
import { ArrowRight } from '@element-plus/icons-vue'
import { computed, ref } from 'vue'

import { formatMoney } from '@/utils/money'
import { STOCK_MATRIX_META } from '../composables/stockMatrixMeta'

const props = defineProps({
  macro: { type: Object, required: true },
  inventory: { type: Object, required: true },
  activeGrade: { type: String, default: 'ALL' },
  comparable: { type: Boolean, default: true },
})
defineEmits(['select-grade', 'open-item', 'open-attr', 'open-stock-cell', 'go-stock'])

const hoveredMonth = ref(null)
const pinnedMonth = ref(null)
const activeMonthIdx = computed(() => (hoveredMonth.value !== null ? hoveredMonth.value : pinnedMonth.value))
const activeMonth = computed(() => (activeMonthIdx.value !== null ? props.macro.monthly_stacked?.[activeMonthIdx.value] ?? null : null))
const maxMonthKg = computed(() => Math.max(1, ...(props.macro.monthly_stacked || []).map(m => Number(m.total_kg || 0))))

const kg = v => `${formatMoney(v, 1)} kg`
const count = v => formatMoney(v, 0)
const pct = v => `${formatMoney((Number(v) || 0) * 100, 0)}%`
const cellMeta = code => STOCK_MATRIX_META[code] || { title: code, action: '', tone: 'neutral' }
function concVerdict(share) {
  if (share >= 0.6) return { label: '高度集中 · 适合常备', tone: 'gold' }
  if (share >= 0.35) return { label: '较集中 · 挑主力备', tone: 'success' }
  return { label: '较分散 · 按单为主', tone: 'neutral' }
}
</script>

<style scoped>
.sup-wrap { display: flex; flex-direction: column; gap: 12px; }
.sup-card { padding: 14px 16px; border: 1px solid var(--dash-glass-border); border-radius: var(--dash-card-radius); background: var(--dash-glass-bg); box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight); }
.sup-top-grid { display: grid; grid-template-columns: 1.45fr 1fr; gap: 12px; }
.card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 10px; }
.card-head h3 { margin: 0; font-family: var(--font-display); font-size: 15px; font-weight: 700; }
.card-head p { margin: 2px 0 0; color: var(--text-secondary); font-size: 12px; font-variant-numeric: tabular-nums; }
.m-tag { margin-left: 6px; padding: 1px 6px; border-radius: 4px; background: var(--tag-warning-bg); color: var(--tag-warning-text); font-style: normal; font-size: 11px; }

.grade-strip { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }
.grade-pill-card { display: flex; flex-direction: column; gap: 2px; padding: 8px 10px; border: 1px solid var(--border-color); border-radius: 10px; background: rgba(255, 255, 255, 0.65); text-align: left; cursor: pointer; font-variant-numeric: tabular-nums; transition: border-color var(--motion-fast) ease, background-color var(--motion-fast) ease, transform var(--motion-press) var(--ease-out-strong); }
.grade-pill-card.is-active { border-color: var(--color-primary); background: var(--color-gold-soft); }
.grade-pill-card:active { transform: scale(0.98); }
.gp-name { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-secondary); font-weight: 600; }
.gp-share { font-family: var(--font-display); font-size: 18px; font-weight: 700; color: var(--text-primary); }
.gp-meta { font-size: 11px; color: var(--text-secondary); }
.gp-meta em { margin-left: 4px; font-style: normal; font-weight: 600; }
.g-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; }
.g-dot--B1, .seg-B1 { background: var(--tag-gold-solid); }
.g-dot--B3, .seg-B3 { background: var(--tag-info-solid); }
.g-dot--50, .seg-50 { background: var(--tag-success-solid); }

.stack-bars { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 4px; align-items: end; height: 128px; margin: 0; padding: 0; list-style: none; }
.stack-bars li { height: 100%; }
.stack-btn { display: flex; flex-direction: column; align-items: center; justify-content: flex-end; gap: 4px; width: 100%; height: 100%; padding: 0; border: 0; background: transparent; cursor: pointer; }
.stack-col { display: flex; flex-direction: column; width: 70%; border-radius: 4px 4px 0 0; overflow: hidden; transition: opacity var(--motion-fast) ease; }
.stack-bars .is-partial .stack-col { opacity: 0.65; outline: 1px dashed var(--color-primary); }
.stack-bars .is-estimate .stack-col { opacity: 0.45; }
.stack-btn small { font-size: 11px; color: var(--text-secondary); font-variant-numeric: tabular-nums; }
.stack-bars .is-active small { color: var(--text-primary); font-weight: 700; }

.conc-list { display: flex; flex-direction: column; gap: 10px; }
.conc-row { font-variant-numeric: tabular-nums; }
.conc-top { display: flex; justify-content: space-between; font-size: 12px; color: var(--text-secondary); }
.conc-top strong { color: var(--text-primary); }
.conc-top b { color: var(--color-primary-text); }
.conc-track { height: 5px; margin: 5px 0 6px; border-radius: 99px; background: var(--stats-track); overflow: hidden; }
.conc-fill { display: block; height: 100%; border-radius: 99px; background: var(--tag-gold-solid); transform-origin: 0 50%; transition: transform var(--motion-base) var(--ease-out-strong); }
.conc-items { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
.conc-chip { padding: 2px 8px; border: 1px solid var(--border-color); border-radius: 999px; background: var(--card-bg); color: var(--text-secondary); font-size: 11px; cursor: pointer; }
.conc-total { margin-left: auto; color: var(--text-muted); font-size: 11px; }
.conc-verdict { padding: 1px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.conc-verdict--gold { background: var(--tag-gold-bg); color: var(--tag-gold-text); }
.conc-verdict--success { background: var(--tag-success-bg); color: var(--tag-success-text); }
.conc-verdict--neutral { background: var(--tag-neutral-bg); color: var(--tag-neutral-text); }

.inv-kpi-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.inv-kpi { padding: 12px 14px; border: 1px solid var(--dash-glass-border); border-left-width: 4px; border-radius: var(--dash-card-radius); background: var(--dash-glass-bg); box-shadow: var(--dash-glass-shadow); font-variant-numeric: tabular-nums; }
.inv-kpi--danger { border-left-color: var(--tag-danger-solid); }
.inv-kpi--gold { border-left-color: var(--tag-gold-solid); }
.inv-kpi--warn { border-left-color: var(--tag-warning-solid); }
.inv-kpi--info { border-left-color: var(--tag-info-solid); }
.inv-kpi span { font-size: 12px; color: var(--text-secondary); }
.inv-kpi strong { display: block; margin-top: 4px; font-family: var(--font-display); font-size: 22px; font-weight: 700; }
.inv-kpi small { margin-left: 6px; font-family: var(--font-body); font-size: 11px; font-weight: 400; color: var(--text-secondary); }

.stock-actions-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.action-card { border-top-width: 3px; }
.action-card--danger { border-top-color: var(--tag-danger-solid); }
.action-card--gold { border-top-color: var(--tag-gold-solid); }
.action-card--warn { border-top-color: var(--tag-warning-solid); }
.stock-list { margin: 0; padding: 0; list-style: none; }
.stock-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; padding: 8px 6px; border: 0; border-bottom: 1px solid var(--border-color); border-radius: 6px; background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; font-variant-numeric: tabular-nums; transition: background-color var(--motion-fast) ease; }
.stock-list li:last-child .stock-row { border-bottom-color: transparent; }
@media (hover: hover) and (pointer: fine) { .stock-row:hover { background: var(--color-gold-soft); } }
.stock-row:active { background: var(--color-warning-bg); }
.stock-main { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.stock-name { display: flex; align-items: center; gap: 6px; overflow: hidden; font-size: 12px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.stock-sub { font-size: 11px; color: var(--text-secondary); }
.stock-sub b { color: var(--tag-danger-text); }
.abc-tag { padding: 1px 5px; border-radius: 4px; background: var(--tag-gold-bg); color: var(--tag-gold-text); font-style: normal; font-size: 10px; font-weight: 700; flex-shrink: 0; }
.abc-tag.is-muted { background: var(--tag-neutral-bg); color: var(--tag-neutral-text); }
.dos-pill { padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; flex-shrink: 0; }
.dos-pill.is-danger { background: var(--tag-danger-bg); color: var(--tag-danger-text); }
.dos-pill.is-gold { background: var(--tag-gold-bg); color: var(--tag-gold-text); }
.dos-pill.is-warn { background: var(--tag-warning-bg); color: var(--tag-warning-text); }

.matrix-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.matrix-cell { display: flex; flex-direction: column; width: 100%; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--border-color); text-align: left; font: inherit; font-variant-numeric: tabular-nums; cursor: pointer; transition: border-color var(--motion-fast) ease, box-shadow var(--motion-fast) ease, transform var(--motion-press) var(--ease-out-strong); }
@media (hover: hover) and (pointer: fine) {
  .matrix-cell:hover { border-color: var(--color-primary); box-shadow: var(--card-shadow-hover); }
  .matrix-cell:hover .mc-arrow { color: var(--color-primary-text); transform: translateX(2px); }
}
.matrix-cell:active { transform: scale(0.985); }
.matrix-cell:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.matrix-cell--gold { background: var(--tag-gold-bg); border-color: var(--tag-gold-border); }
.matrix-cell--success { background: var(--tag-success-bg); border-color: var(--tag-success-border); }
.matrix-cell--warn { background: var(--tag-warning-bg); border-color: var(--tag-warning-border); }
.matrix-cell--neutral { background: var(--tag-neutral-bg); }
.mc-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; width: 100%; }
.mc-title-wrap { display: inline-flex; align-items: baseline; gap: 5px; }
.mc-top strong { font-family: var(--font-display); font-size: 14px; font-weight: 700; color: var(--text-primary); }
.mc-code { font-style: normal; font-size: 10px; color: var(--text-muted); font-weight: 600; }
.mc-action { display: inline-flex; align-items: center; gap: 3px; font-size: 11px; color: var(--text-secondary); font-weight: 600; }
.mc-arrow { font-size: 11px; color: var(--text-muted); transition: transform var(--motion-press) var(--ease-out-strong), color var(--motion-fast) ease; }
.mc-nums { margin-top: 5px; font-size: 12px; color: var(--text-secondary); }
.mc-nums b { color: var(--text-primary); }

.is-up { color: var(--color-success-text); }
.is-down { color: var(--color-danger); }
.empty-txt, .no-stock-note { margin: 8px 0 0; color: var(--text-secondary); font-size: 13px; }

@media (max-width: 1180px) {
  .sup-top-grid, .stock-actions-grid { grid-template-columns: 1fr; }
  .inv-kpi-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  .matrix-grid { grid-template-columns: 1fr; }
  .grade-strip { grid-template-columns: 1fr; }
}
</style>
