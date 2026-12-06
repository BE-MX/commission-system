<script setup>
import { computed } from 'vue'
import { formatBeijingDateTime } from '@/utils/datetime'
import CatalogAccessMatrix from './CatalogAccessMatrix.vue'
import { priceLabels, ruleText, signed } from './catalogAccessDraft.mjs'

const props = defineProps({ detail: { type: Object, required: true } })
const catalog = computed(() => props.detail.catalog_summary)
const price = computed(() => props.detail.price_summary)
const date = value => formatBeijingDateTime(value, { seconds: false, fallback: '暂无记录' })
</script>

<template>
  <div class="configuration-cards">
    <div><span>商品授权</span><strong>{{ catalog.visible_count }} 个在售</strong><small>{{ catalog.families.length }} 类<template v-if="catalog.retained_count"> · 保留 {{ catalog.retained_count }} 个已下架</template></small></div>
    <div><span>定价</span><strong>{{ priceLabels[price.method] }}</strong><small v-if="price.missing_specific_count" class="configuration-warning">{{ price.missing_specific_count }} 个未设专属价</small><small v-else-if="price.method === 'specific'">{{ price.specific_count }} 个专属价</small></div>
    <div><span>采购账号</span><strong>{{ detail.accounts.total }} 个</strong><small>{{ detail.accounts.active_count }} 个已激活</small></div>
  </div>
  <section class="configuration-section">
    <div class="configuration-heading"><div><h3>商品授权</h3><small>授权最近调整 {{ date(detail.grants_updated_at) }}</small></div><slot name="catalog" /></div>
    <CatalogAccessMatrix :families="catalog.families" />
    <slot name="price-setup" />
  </section>
  <section class="configuration-section">
    <div class="configuration-heading"><div><h3>定价</h3><small>价格最近修改 {{ date(detail.prices_updated_at) }}</small></div><slot name="prices" /></div>
    <p v-if="price.method === 'unavailable'" class="configuration-warning">当前启用的客户调价规则需要核对，暂时无法报价。</p>
    <p v-else-if="price.method === 'hidden'">该客户尚未开启查价。</p>
    <template v-else>
    <p>{{ price.specific_count }} / {{ catalog.visible_count }} 个在售商品设有专属价</p>
    <p v-if="price.markup">
      <template v-if="price.markup.typical != null">多为标准价 {{ signed(price.markup.typical) }}% · </template>
      <template v-else>加价比例分布较分散 · </template>
      {{ signed(price.markup.min) }}% 至 {{ signed(price.markup.max) }}%，按当前标准价实时计算
    </p>
    <p>客户调价规则 {{ ruleText(price.rule) }}<template v-if="price.rule">，对没有专属价的商品生效</template></p>
    <p v-if="price.missing_specific_count" class="configuration-warning">{{ price.missing_specific_count }} 个未设专属价，按标准价报价</p>
    <p v-if="price.without_standard_count && detail.capabilities.can_view_price" class="configuration-warning">{{ price.without_standard_count }} 个商品需要核对标准价</p>
    </template>
  </section>
</template>

<style scoped>
.configuration-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 134px), 1fr)); gap: 8px; margin: 12px 0; }
.configuration-cards > div { display: grid; align-content: start; gap: 3px; padding: 10px 12px; min-width: 0; border-radius: var(--card-radius); background: var(--color-primary-light); }
.configuration-cards strong { color: var(--text-primary); font-size: 16px; }
.configuration-section { margin: 16px 0; }
.configuration-heading { display: flex; justify-content: space-between; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 8px; }
h3 { margin: 0 0 4px; font-family: var(--font-display); font-size: 15px; }
p { margin: 5px 0; line-height: 1.6; }
p, small, .configuration-cards span { color: var(--text-secondary); }
.configuration-warning { color: var(--color-warning-text); }
</style>
