<script setup>
import { money, OPEN_REQUEST_LABELS, percentText, rateRange, relative } from './priceWorkbench.mjs'
const reason = defineModel('reason', { type: String })
const acknowledged = defineModel('acknowledged', { type: Boolean })
defineProps({
  impact: { type: Object, required: true }, count: { type: Number, required: true },
  defaultLabel: { type: String, required: true }, canViewPrice: Boolean, sending: Boolean, error: String,
})
const emit = defineEmits(['save', 'cancel'])
const suggestions = ['年度调价', '客户议价', '新授权商品定价', '修正录入错误']
const itemName = row => [row.model_name, row.color_name, row.length, row.weight, row.sale_unit].filter(Boolean).join(' ')
</script>

<template>
  <el-dialog :model-value="true" append-to-body class="price-confirm"
    :title="`确认保存 ${count} 个价格改动`" width="640px" :show-close="!sending"
    :close-on-click-modal="false" :close-on-press-escape="!sending"
    @update:model-value="value => { if (!value && !sending) emit('cancel') }">
    <div class="price-impact">
      <div><span>涨价</span><strong>{{ impact.up }}</strong></div>
      <div><span>降价</span><strong>{{ impact.down }}</strong></div>
      <div><span>清除专属价</span><strong>{{ impact.clear }}</strong></div>
      <div><span>保存后专属价（在售）</span><strong>{{ impact.specific }} / {{ impact.visible }}</strong></div>
    </div>
    <ul class="price-groups">
      <li v-for="group in impact.groups" :key="group.key">
        <span>{{ group.name }}</span><span>{{ group.count }} 个 · 相对标准价 {{ rateRange(group.before) }} → <strong>{{ rateRange(group.after) }}</strong></span>
      </li>
    </ul>
    <section v-if="impact.requests.length" class="price-risk">
      <strong>{{ impact.requests.length }} 个进行中的下单请求包含改价商品</strong>
      <ul>
        <li v-for="request in impact.requests" :key="request.confirmation">
          {{ request.number }} · {{ OPEN_REQUEST_LABELS[request.status] }} · 涉及 {{ request.matched }} 个改价商品。{{ request.status === 'submitted'
            ? '发提案时按新价格。' : '当前提案无法继续确认或审核生成 PI，需按新价格重新发提案。' }}
        </li>
      </ul>
    </section>
    <section v-if="impact.below.length" class="price-risk">
      <strong>{{ impact.below.length }} 个新单价低于标准价</strong>
      <ul class="risk-products">
        <li v-for="risk in impact.below" :key="risk.row.id">
          <span>{{ itemName(risk.row) }}</span>
          <span v-if="risk.after != null">旧价 {{ risk.before == null ? '无法报价' : money(risk.before) }} → 新价 {{ money(risk.after) }} USD</span>
          <span v-else>旧专属价 {{ money(risk.row.unit_price) }} → 新专属价 {{ money(risk.comparable) }} USD（无法报价）</span>
          <span>标准价 {{ money(risk.row.standard_price) }} USD</span>
        </li>
      </ul>
    </section>
    <section v-if="impact.large.length" class="price-risk">
      <strong>{{ impact.large.length }} 个价格与已保存的价格相比变动超过 20%</strong>
      <ul class="risk-products">
        <li v-for="risk in impact.large" :key="risk.row.id">
          <span>{{ itemName(risk.row) }}</span>
          <span>旧价 {{ money(risk.before) }} → 新价 {{ money(risk.after) }} USD（{{ percentText(relative(risk.after, risk.before, 4)) }}）</span>
        </li>
      </ul>
    </section>
    <p v-if="impact.clear">清除专属价后，按{{ defaultLabel }}计算报价。</p>
    <p v-if="!canViewPrice">客户尚未开启查价，暂时看不到这些价格。</p>
    <p v-if="impact.priced.size">保存后，该客户的有效报价会失效，下次报价使用新价格。客户可继续使用当前登录。已生成的 PI 保持原价。</p>
    <label v-if="impact.risky" class="price-ack"><input v-model="acknowledged" type="checkbox" :disabled="sending" />我已核对上面的提醒，确认保存</label>
    <label class="price-reason" for="price-save-reason">调价原因（选填）</label>
    <el-input id="price-save-reason" v-model="reason" aria-label="调价原因" type="textarea" :rows="2" :maxlength="500" :disabled="sending" />
    <div class="reason-options">
      <GlassButton v-for="entry in suggestions" :key="entry" :disabled="sending"
        @click="reason = (reason ? reason + '；' + entry : entry).slice(0, 500)">{{ entry }}</GlassButton>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" role="alert" />
    <template #footer>
      <GlassButton :disabled="sending" @click="emit('cancel')">返回修改</GlassButton>
      <GlassButton variant="primary" :disabled="sending || (impact.risky && !acknowledged)" :loading="sending" @click="emit('save')">确认保存 {{ count }} 个价格</GlassButton>
    </template>
  </el-dialog>
</template>

<style scoped>
.price-impact { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.price-impact > div { display: grid; gap: 4px; background: var(--color-primary-light); border-radius: var(--card-radius); padding: 8px; }
.price-impact strong { font-size: 19px; color: var(--text-primary); }
.price-groups { padding: 0; list-style: none; }
.price-groups li { display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin: 8px 0; }
.price-risk { background: var(--tag-warning-bg); color: var(--color-warning-text); padding: 8px 12px; border-radius: var(--card-radius); margin-bottom: 8px; }
.price-risk ul { margin: 6px 0; padding-left: 20px; }
.risk-products li + li { margin-top: 6px; }
.risk-products li span { display: block; overflow-wrap: anywhere; }
.price-ack, .price-reason { display: block; margin: 12px 0 6px; color: var(--text-primary); font-weight: 600; }
.price-ack input { accent-color: var(--color-primary); margin-right: 7px; }
.reason-options { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
@media (max-width: 500px) { .price-impact { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
<style>
.price-confirm.el-dialog { max-width: calc(100vw - 20px); max-height: calc(100dvh - 24px); margin: 12px auto; }
.price-confirm .el-dialog__body { overflow-y: auto; min-height: 0; }
.price-confirm .el-dialog__footer { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.price-confirm .el-dialog__footer button { margin: 0; }
</style>
