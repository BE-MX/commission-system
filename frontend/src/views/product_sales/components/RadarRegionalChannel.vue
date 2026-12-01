<!--
  国家地域趋势（Regional Lift 偏好倍数）+ 渠道风向（阿里/TM vs 自主开发）：
  点击大区名、国家名或渠道名均可下钻查看该细分市场的偏好排行明细；点击偏好徽标直看该属性走势。
-->
<template>
  <section class="rc-grid">
    <!-- 左：国家与大区趋势 -->
    <article class="rc-card">
      <header class="rc-head">
        <div class="rc-title">
          <span class="rc-icon rc-icon--info"><el-icon><Location /></el-icon></span>
          <div>
            <h3>国家与大区偏好</h3>
            <p>点击地区或国家查看该市场偏好排行；倍数越高代表当地越偏爱</p>
          </div>
        </div>
        <button v-if="regional.countries?.length" type="button" class="toggle-btn" @click="showCountries = !showCountries">
          {{ showCountries ? '看大区' : `看 Top ${regional.countries.length} 国家` }}
        </button>
      </header>

      <div v-if="!showCountries" class="region-list">
        <div v-for="reg in regional.regions" :key="reg.region" class="region-item">
          <button type="button" class="seg-head-btn" @click="$emit('open-segment', 'region', reg.region, reg.region)">
            <span class="region-name">{{ reg.region }}<el-icon class="seg-arrow"><ArrowRight /></el-icon></span>
            <span class="region-nums">
              <b>{{ kg(reg.kg) }}</b>
              <span class="share-badge">占 {{ pct(reg.share) }}</span>
              <span v-if="reg.growth !== null" :class="deltaClass(reg.growth)">{{ pctSigned(reg.growth) }}</span>
            </span>
          </button>
          <div class="meter-track"><i class="meter-fill meter-fill--info" :style="{ transform: `scaleX(${Math.max(0.03, reg.share)})` }" /></div>
          <div v-if="hasShare && !onlyMine" class="mine-line">
            <template v-if="reg.my_kg > 0">{{ shareLabel }}在该区占个人销量 <b>{{ pct(reg.my_share_of_mine) }}</b>（{{ kg(reg.my_kg) }}）</template>
            <template v-else><span class="mine-gap">{{ shareLabel }}在该区暂未出单</span></template>
          </div>
          <div class="lift-row">
            <button
              v-for="lf in reg.lifts"
              :key="`${reg.region}-${lf.dim}-${lf.name}`"
              type="button"
              class="lift-chip"
              @click.stop="$emit('open-attr', lf.dim, lf.name)"
            >
              <span>{{ lf.name }}</span>
              <em>{{ lf.lift }}×</em>
            </button>
            <template v-if="!reg.lifts.length">
              <button
                v-for="c in reg.top_colors.slice(0, 2)"
                :key="`${reg.region}-c-${c.name}`"
                type="button"
                class="lift-chip is-plain"
                @click.stop="$emit('open-attr', 'color', c.name)"
              >
                {{ c.name }} · {{ pct(c.share) }}
              </button>
            </template>
          </div>
        </div>
        <p v-if="!regional.regions?.length" class="empty-txt">本期暂无国家地域数据</p>
      </div>

      <ol v-else class="country-list">
        <li v-for="c in regional.countries" :key="c.country" class="country-row">
          <div class="country-main">
            <button type="button" class="country-name-btn" @click="$emit('open-segment', 'country', c.country, c.country)">
              <strong>{{ c.country }}</strong>
              <el-icon class="seg-arrow"><ArrowRight /></el-icon>
            </button>
            <small class="region-tag">{{ c.region }}</small>
            <button v-if="c.lift" type="button" class="mini-lift" @click.stop="$emit('open-attr', c.lift.dim, c.lift.name)">偏 {{ c.lift.name }} {{ c.lift.lift }}×</button>
            <span v-else-if="c.top_color" class="mini-sub">主色 {{ c.top_color }}</span>
          </div>
          <div class="country-nums">
            <b>{{ kg(c.kg) }}</b>
            <span class="share-badge">{{ pct(c.share) }}</span>
            <span v-if="c.growth !== null" :class="deltaClass(c.growth)">{{ pctSigned(c.growth) }}</span>
            <small v-if="hasShare && !onlyMine" class="country-mine">{{ c.my_kg > 0 ? `${shareLabel} ${kg(c.my_kg)}` : `${shareLabel} 0` }}</small>
          </div>
        </li>
      </ol>
    </article>

    <!-- 右：渠道风向（阿里/TM vs 自主开发） -->
    <article class="rc-card">
      <header class="rc-head">
        <div class="rc-title">
          <span class="rc-icon rc-icon--gold"><el-icon><Compass /></el-icon></span>
          <div>
            <h3>渠道风向 · 阿里/TM vs 自主开发</h3>
            <p>{{ channels.summary || '点击任一渠道查看该渠道的热销与偏好排行明细' }}</p>
          </div>
        </div>
      </header>

      <div v-if="channelTotalKg > 0" class="split-bar" aria-label="渠道销量占比条">
        <span
          v-for="g in channels.groups"
          :key="g.code"
          class="split-seg"
          :class="`split-seg--${g.code}`"
          :style="{ width: `${Math.max(g.share * 100, g.kg > 0 ? 4 : 0)}%` }"
          :title="`${g.label}：${kg(g.kg)}（${pct(g.share)}）`"
        />
      </div>

      <div class="channel-cards">
        <div v-for="g in channels.groups" :key="g.code" class="ch-box" :class="`ch-box--${g.code}`">
          <button type="button" class="seg-head-btn" @click="$emit('open-segment', 'channel', g.code, g.label)">
            <span class="ch-name"><i class="ch-dot" :class="`ch-dot--${g.code}`" />{{ g.label }}<el-icon class="seg-arrow"><ArrowRight /></el-icon></span>
            <span class="ch-stat">
              <b>{{ pct(g.share) }}</b>
              <small>{{ kg(g.kg) }} · {{ g.orders }} 单</small>
              <span v-if="g.growth !== null" :class="deltaClass(g.growth)">{{ pctSigned(g.growth) }}</span>
            </span>
          </button>

          <div v-if="hasShare && !onlyMine" class="mine-line">
            <template v-if="g.my_kg > 0">{{ shareLabel }}个人占比 <b>{{ pct(g.my_share_of_mine) }}</b>（{{ kg(g.my_kg) }}）</template>
            <template v-else><span class="mine-gap">{{ shareLabel }}在该渠道暂未出单</span></template>
          </div>

          <div class="ch-grades">
            <span v-for="gm in g.grade_mix" :key="gm.grade" class="grade-chip">{{ gm.label }} {{ pct(gm.share) }}</span>
          </div>

          <div class="lift-row">
            <button
              v-for="lf in g.lifts"
              :key="`${g.code}-${lf.dim}-${lf.name}`"
              type="button"
              class="lift-chip"
              @click.stop="$emit('open-attr', lf.dim, lf.name)"
            >
              <span>{{ lf.name }}</span>
              <em>{{ lf.lift }}×</em>
            </button>
            <template v-if="!g.lifts.length">
              <button
                v-for="c in g.top_colors.slice(0, 3)"
                :key="`${g.code}-c-${c.name}`"
                type="button"
                class="lift-chip is-plain"
                @click.stop="$emit('open-attr', 'color', c.name)"
              >
                {{ c.name }} · {{ pct(c.share) }}
              </button>
            </template>
          </div>
        </div>
      </div>
    </article>
  </section>
</template>

<script setup>
import { ArrowRight, Compass, Location } from '@element-plus/icons-vue'
import { computed, ref } from 'vue'

import { formatMoney } from '@/utils/money'

const props = defineProps({
  regional: { type: Object, required: true },
  channels: { type: Object, required: true },
  comparable: { type: Boolean, default: true },
  hasShare: { type: Boolean, default: false },
  onlyMine: { type: Boolean, default: false },
  shareLabel: { type: String, default: '我' },
})
defineEmits(['open-attr', 'open-segment'])

const showCountries = ref(false)
const kg = v => `${formatMoney(v, 1)} kg`
const pct = v => `${formatMoney((Number(v) || 0) * 100, 0)}%`
const pctSigned = v => `${v > 0 ? '+' : ''}${formatMoney(v * 100, 0)}%`
const deltaClass = v => (!props.comparable ? 'is-ref' : v > 0 ? 'is-up' : v < 0 ? 'is-down' : '')
const channelTotalKg = computed(() => (props.channels.groups || []).reduce((acc, g) => acc + Number(g.kg || 0), 0))
</script>

<style scoped>
.rc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.rc-card { padding: 14px 16px; border: 1px solid var(--dash-glass-border); border-radius: var(--dash-card-radius); background: var(--dash-glass-bg); box-shadow: var(--dash-glass-shadow), var(--dash-glass-highlight); }
.rc-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
.rc-title { display: flex; align-items: center; gap: 10px; }
.rc-icon { display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; border-radius: 9px; font-size: 16px; flex-shrink: 0; }
.rc-icon--info { background: var(--tag-info-bg); color: var(--tag-info-text); }
.rc-icon--gold { background: var(--tag-gold-bg); color: var(--tag-gold-text); }
.rc-title h3 { margin: 0; font-family: var(--font-display); font-size: 15px; font-weight: 700; }
.rc-title p { margin: 2px 0 0; color: var(--text-secondary); font-size: 12px; }
.toggle-btn { padding: 4px 10px; border: 1px solid var(--border-color); border-radius: 8px; background: var(--card-bg); color: var(--text-primary); font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; transition: border-color var(--motion-fast) ease, color var(--motion-fast) ease; }
@media (hover: hover) and (pointer: fine) { .toggle-btn:hover { border-color: var(--color-primary); color: var(--color-primary-text); } }

.region-list, .channel-cards { display: flex; flex-direction: column; gap: 10px; }
.region-item, .ch-box { padding: 10px 12px; border: 1px solid var(--border-color); border-radius: 10px; background: rgba(255, 255, 255, 0.55); font-variant-numeric: tabular-nums; transition: border-color var(--motion-fast) ease; }
@media (hover: hover) and (pointer: fine) {
  .region-item:hover, .ch-box:hover { border-color: var(--color-primary-glow); }
}

.seg-head-btn { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px; width: 100%; padding: 2px 4px; margin: -2px -4px 2px; border: 0; border-radius: 6px; background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; transition: background-color var(--motion-fast) ease; }
.country-name-btn { display: inline-flex; align-items: center; gap: 3px; padding: 2px 6px 2px 2px; border: 0; border-radius: 6px; background: transparent; color: var(--text-primary); font: inherit; cursor: pointer; transition: background-color var(--motion-fast) ease, color var(--motion-fast) ease; }
@media (hover: hover) and (pointer: fine) {
  .seg-head-btn:hover, .country-name-btn:hover { background: var(--color-gold-soft); color: var(--color-primary-text); }
  .seg-head-btn:hover .seg-arrow, .country-name-btn:hover .seg-arrow { color: var(--color-primary-text); transform: translateX(2px); }
}
.seg-head-btn:active, .country-name-btn:active { background: var(--color-warning-bg); }
.seg-head-btn:focus-visible, .country-name-btn:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.seg-arrow { font-size: 12px; color: var(--text-muted); transition: transform var(--motion-press) var(--ease-out-strong), color var(--motion-fast) ease; }

.region-name, .ch-name { display: inline-flex; align-items: center; gap: 6px; font-family: var(--font-display); font-size: 14px; font-weight: 700; }
.region-nums, .ch-stat { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 8px; font-size: 12px; }
.region-nums b, .ch-stat b { font-size: 13px; color: var(--text-primary); }
.share-badge { padding: 1px 6px; border-radius: 4px; background: var(--tag-neutral-bg); color: var(--tag-neutral-text); font-size: 11px; }
.meter-track { height: 5px; margin: 6px 0; border-radius: 99px; background: var(--stats-track); overflow: hidden; }
.meter-fill { display: block; height: 100%; border-radius: 99px; transform-origin: 0 50%; transition: transform var(--motion-base) var(--ease-out-strong); }
.meter-fill--info { background: var(--tag-info-solid); }
.mine-line { margin: 4px 0 6px; font-size: 12px; color: var(--text-secondary); }
.mine-line b { color: var(--color-primary-text); }
.mine-gap { color: var(--text-muted); }

.lift-row { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.lift-chip { display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border: 1px solid var(--tag-gold-border); border-radius: 999px; background: var(--tag-gold-bg); color: var(--tag-gold-text); font-size: 12px; cursor: pointer; transition: transform var(--motion-press) var(--ease-out-strong), background-color var(--motion-fast) ease; }
.lift-chip em { font-style: normal; font-weight: 700; }
.lift-chip.is-plain { border-color: var(--border-color); background: var(--card-bg); color: var(--text-secondary); }
.lift-chip:active { transform: scale(0.97); }
.lift-chip:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }

.country-list { margin: 0; padding: 0; list-style: none; }
.country-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 10px; padding: 8px 4px; border-bottom: 1px solid var(--border-color); font-size: 13px; font-variant-numeric: tabular-nums; }
.country-row:last-child { border-bottom-color: transparent; }
.country-main, .country-nums { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.region-tag { padding: 1px 6px; border-radius: 4px; background: var(--tag-neutral-bg); color: var(--text-muted); font-size: 11px; }
.mini-lift { padding: 2px 7px; border: 0; border-radius: 999px; background: var(--tag-gold-bg); color: var(--tag-gold-text); font-size: 11px; font-weight: 600; cursor: pointer; }
.mini-sub, .country-mine { color: var(--text-muted); font-size: 11px; }

.split-bar { display: flex; gap: 3px; height: 10px; margin-bottom: 12px; border-radius: 99px; overflow: hidden; }
.split-seg { display: block; height: 100%; border-radius: 99px; transition: width var(--motion-base) var(--ease-out-strong); }
.split-seg--alibaba_tm, .ch-dot--alibaba_tm { background: var(--tag-gold-solid); }
.split-seg--self_dev, .ch-dot--self_dev { background: var(--tag-success-solid); }
.split-seg--other, .ch-dot--other { background: var(--tag-neutral-solid); }
.ch-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; }
.ch-grades { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
.grade-chip { padding: 1px 6px; border-radius: 4px; background: var(--tag-neutral-bg); color: var(--text-secondary); font-size: 11px; }
.is-up { color: var(--color-success-text); font-weight: 600; }
.is-down { color: var(--color-danger); font-weight: 600; }
.is-ref { color: var(--text-secondary); }
.empty-txt { margin: 8px 0; color: var(--text-secondary); font-size: 13px; }

@media (max-width: 1080px) { .rc-grid { grid-template-columns: 1fr; } }
</style>
