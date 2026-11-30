<!--
  选品风向（业务员首屏核心）：BCG 四象限色块决策卡（主力热销 / 爆发新星 / 我的机会款 / 降温提醒），
  每行附轻量现货状态灯（不暴露具体库存件数），点击任一项直达 12 个月走势与客户下钻抽屉。
-->
<template>
  <section class="sel-wrap" :class="{ 'is-busy': busy }" :aria-busy="busy">
    <div class="sel-bar radar-card">
      <div class="sel-bar-left">
        <span class="bar-label">选品视角</span>
        <SegmentedControl :model-value="view" :options="viewOptions" size="sm" aria-label="选品维度" @change="$emit('change-view', $event)" />
        <el-popover v-if="excludedQty" placement="bottom-start" :width="260" trigger="click">
          <template #reference>
            <button type="button" class="chip-btn">{{ count(excludedQty) }} 件缺属性未计入 <el-icon><QuestionFilled /></el-icon></button>
          </template>
          <p class="pop-note">含颜色或尺寸视角仅统计确切识别属性的订单行，其余缺属性或克重行未计入。</p>
        </el-popover>
      </div>
      <div class="sel-bar-right">
        <span class="light-legend" aria-label="现货状态说明">
          <i class="dot dot--ok" />现货充足
          <i class="dot dot--tight" />偏紧
          <i class="dot dot--shortage" />紧缺
        </span>
        <GlassButton variant="secondary" left-icon="List" @click="$emit('open-ranking', 'all')">完整排行（{{ groupCount }}）</GlassButton>
      </div>
    </div>

    <div class="quad-grid" :class="{ 'is-three': !showOpportunities }">
      <article v-for="card in cards" :key="card.key" class="quad-card" :class="`quad-card--${card.tone}`">
        <header class="quad-head">
          <div class="quad-title">
            <span class="quad-icon"><el-icon><component :is="card.icon" /></el-icon></span>
            <div>
              <h3>{{ card.title }}</h3>
              <p>{{ card.subtitle }}</p>
            </div>
          </div>
          <button v-if="card.moreFilter" type="button" class="more-link" @click="$emit('open-ranking', card.moreFilter)">
            全部 <el-icon><ArrowRight /></el-icon>
          </button>
        </header>

        <ol v-if="card.rows.length" class="quad-list">
          <li v-for="(row, idx) in card.rows" :key="row.key">
            <button type="button" class="quad-row" @click="$emit('open-item', row, card.rows)">
              <span class="row-idx">{{ idx + 1 }}</span>
              <span class="row-main">
                <span class="row-name">{{ row.key }}</span>
                <span class="row-sub">
                  <span>{{ kg(row.kg) }}</span>
                  <span v-if="card.key === 'opportunities'" class="opp-note">公司热卖 · 我暂未出单</span>
                  <span v-else :class="deltaClass(row.delta_kg)">{{ deltaText(row.delta_kg) }} · {{ growthText(row) }}</span>
                </span>
              </span>
              <span v-if="row.stock_light && row.stock_light !== 'unknown'" class="stock-pill" :class="`stock-pill--${row.stock_light}`">
                <i class="dot" :class="`dot--${row.stock_light}`" />{{ LIGHT_LABELS[row.stock_light] }}
              </span>
              <el-icon class="row-arrow"><ArrowRight /></el-icon>
            </button>
          </li>
        </ol>
        <p v-else class="quad-empty">{{ card.empty }}</p>
      </article>
    </div>
  </section>
</template>

<script setup>
import { ArrowRight, Opportunity, QuestionFilled, TopRight, Trophy, Warning } from '@element-plus/icons-vue'
import { computed } from 'vue'

import { formatMoney } from '@/utils/money'
import { isNewAppearance } from '../composables/useProductRadar'
import SegmentedControl from './SegmentedControl.vue'

const LIGHT_LABELS = { ok: '现货', tight: '偏紧', shortage: '紧缺' }

const props = defineProps({
  selection: { type: Object, required: true },
  view: { type: String, required: true },
  viewOptions: { type: Array, required: true },
  comparable: { type: Boolean, default: true },
  hasShare: { type: Boolean, default: false },
  onlyMine: { type: Boolean, default: false },
  excludedQty: { type: Number, default: 0 },
  groupCount: { type: Number, default: 0 },
  busy: { type: Boolean, default: false },
})
defineEmits(['change-view', 'open-item', 'open-ranking'])

const kg = v => `${formatMoney(v, 1)} kg`
const count = v => formatMoney(v, 0)
const deltaText = v => `${v > 0 ? '+' : ''}${formatMoney(v, 1)} kg`
const deltaClass = v => (!props.comparable ? 'is-ref' : v > 0 ? 'is-up' : v < 0 ? 'is-down' : '')
const growthText = row => {
  if (row.growth === null || row.growth === undefined) return isNewAppearance(row) ? '新上榜' : '—'
  return `${row.growth > 0 ? '+' : ''}${formatMoney(row.growth * 100, 0)}%`
}

const showOpportunities = computed(() => props.hasShare && !props.onlyMine)

const cards = computed(() => {
  const list = [
    {
      key: 'stars', tone: 'gold', icon: Trophy, title: '主力热销',
      subtitle: '当前最稳的走量王牌，优先作为主推底盘',
      rows: props.selection.stars || [], empty: '当前条件下暂无销量数据', moreFilter: 'all',
    },
    {
      key: 'rising', tone: 'success', icon: TopRight, title: '爆发新星',
      subtitle: '环比增长 ≥35% 或新起量，适合向老客试推',
      rows: props.selection.rising || [], empty: '本期暂无明显爆发项', moreFilter: 'up',
    },
  ]
  if (showOpportunities.value) {
    list.push({
      key: 'opportunities', tone: 'info', icon: Opportunity, title: '我的机会款',
      subtitle: '全公司卖得好但我几乎未出单的缺口款',
      rows: props.selection.opportunities || [], empty: '公司主力热销款你均已覆盖', moreFilter: 'opportunity',
    })
  }
  list.push({
    key: 'cooling', tone: 'danger', icon: Warning, title: '降温提醒',
    subtitle: '较上期下滑 ≥20%，留意客户转移或断货',
    rows: props.selection.cooling || [], empty: '本期无明显降温项', moreFilter: 'down',
  })
  return list
})
</script>

<style scoped>
.sel-wrap { display: flex; flex-direction: column; gap: 12px; transition: opacity var(--motion-fast) var(--ease-out-strong); }
.sel-wrap.is-busy { opacity: 0.55; transition-delay: 120ms; pointer-events: none; }
.radar-card, .quad-card { border: 1px solid var(--dash-glass-border); border-radius: var(--dash-card-radius); background: var(--dash-glass-bg); box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight); }

.sel-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 14px; padding: 10px 16px; }
.sel-bar-left, .sel-bar-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.bar-label { font-family: var(--font-display); font-size: 13px; font-weight: 700; color: var(--text-secondary); }
.chip-btn { display: inline-flex; align-items: center; gap: 4px; padding: 3px 8px; border: 1px solid var(--border-color); border-radius: 6px; background: var(--card-bg); color: var(--text-secondary); font-size: 12px; cursor: pointer; }
.pop-note { margin: 0; font-size: 12px; line-height: 1.6; color: var(--text-secondary); }
.light-legend { display: inline-flex; align-items: center; gap: 6px; color: var(--text-muted); font-size: 12px; }

.quad-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.quad-grid.is-three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.quad-card { display: flex; flex-direction: column; padding: 14px 16px; border-top-width: 3px; }
.quad-card--gold { border-top-color: var(--tag-gold-solid); }
.quad-card--success { border-top-color: var(--tag-success-solid); }
.quad-card--info { border-top-color: var(--tag-info-solid); }
.quad-card--danger { border-top-color: var(--tag-danger-solid); }

.quad-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.quad-title { display: flex; align-items: center; gap: 10px; }
.quad-icon { display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; border-radius: 9px; font-size: 16px; flex-shrink: 0; }
.quad-card--gold .quad-icon { background: var(--tag-gold-bg); color: var(--tag-gold-text); }
.quad-card--success .quad-icon { background: var(--tag-success-bg); color: var(--tag-success-text); }
.quad-card--info .quad-icon { background: var(--tag-info-bg); color: var(--tag-info-text); }
.quad-card--danger .quad-icon { background: var(--tag-danger-bg); color: var(--tag-danger-text); }
.quad-title h3 { margin: 0; font-family: var(--font-display); font-size: 15px; font-weight: 700; }
.quad-title p { margin: 2px 0 0; color: var(--text-secondary); font-size: 12px; }
.more-link { display: inline-flex; align-items: center; gap: 2px; padding: 3px 6px; border: 0; border-radius: 6px; background: transparent; color: var(--button-primary-text); font-size: 12px; font-weight: 600; cursor: pointer; transition: background-color var(--motion-fast) ease; }
@media (hover: hover) and (pointer: fine) { .more-link:hover { background: var(--button-primary-soft); } }

.quad-list { margin: 0; padding: 0; list-style: none; }
.quad-row { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto 14px; align-items: center; gap: 8px; width: 100%; padding: 8px 6px; border: 0; border-bottom: 1px solid var(--border-color); border-radius: 6px; background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; font-variant-numeric: tabular-nums; transition: background-color var(--motion-fast) ease; }
.quad-list li:last-child .quad-row { border-bottom-color: transparent; }
@media (hover: hover) and (pointer: fine) {
  .quad-row:hover { background: var(--color-gold-soft); }
  .quad-row:hover .row-arrow { color: var(--color-primary-text); transform: translateX(2px); }
}
.quad-row:active { background: var(--color-warning-bg); }
.quad-row:focus-visible { outline: 2px solid var(--color-primary); outline-offset: -2px; }
.row-idx { color: var(--text-muted); font-family: var(--font-display); font-size: 12px; font-weight: 700; }
.row-main { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.row-name { overflow: hidden; font-size: 13px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.row-sub { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 12px; color: var(--text-secondary); }
.opp-note { color: var(--tag-info-text); font-weight: 500; }
.is-up { color: var(--color-success-text); font-weight: 500; }
.is-down { color: var(--color-danger); font-weight: 500; }
.is-ref { color: var(--text-secondary); }

.stock-pill { display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; }
.stock-pill--ok { background: var(--tag-success-bg); color: var(--tag-success-text); }
.stock-pill--tight { background: var(--tag-warning-bg); color: var(--tag-warning-text); }
.stock-pill--shortage { background: var(--tag-danger-bg); color: var(--tag-danger-text); }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; }
.dot--ok { background: var(--tag-success-solid); }
.dot--tight { background: var(--tag-warning-solid); }
.dot--shortage { background: var(--tag-danger-solid); }
.row-arrow { color: var(--text-muted); font-size: 12px; transition: transform var(--motion-press) var(--ease-out-strong), color var(--motion-fast) ease; }
.quad-empty { margin: 10px 0 4px; color: var(--text-secondary); font-size: 13px; }

@media (max-width: 1080px) { .quad-grid, .quad-grid.is-three { grid-template-columns: 1fr; } }
@media (prefers-reduced-motion: reduce) { .sel-wrap.is-busy { transition-delay: 0ms; } }
</style>
