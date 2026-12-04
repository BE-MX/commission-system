<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { formatBeijingDate } from '@/utils/datetime'
import { CATALOG_GRADES, ruleText, signed } from './catalogAccessDraft.mjs'

const props = defineProps({
  impact: { type: Object, required: true },
  data: { type: Object, required: true },
  sending: Boolean,
  error: { type: String, default: '' },
})
const reason = defineModel('reason', { type: String, required: true })
const emit = defineEmits(['cancel', 'save'])
const errorBanner = ref(null)
watch(() => props.error, async error => {
  if (error) {
    await nextTick()
    errorBanner.value?.focus()
  }
})
const examples = ['调整客户可售范围', '按客户要求新增商品', '下架不再供应的商品']
const buttonText = computed(() => {
  const { added, removed } = props.impact
  return `确认${removed ? `取消 ${removed} 个` : ''}${removed && added ? '并' : ''}${added ? `授权 ${added} 个` : ''}`
})
const retainedGroups = computed(() => {
  const groups = new Map()
  for (const item of props.impact.retainedPrices) {
    const markup = item.retained_price_markup == null ? '' : `标准价 ${signed(item.retained_price_markup)}%`
    const date = item.retained_price_set_at ? formatBeijingDate(item.retained_price_set_at) : '设置时间未记录'
    const label = [markup, date].filter(Boolean).join(' · ')
    groups.set(label, (groups.get(label) || 0) + 1)
  }
  return [...groups].map(([label, count]) => ({ label, count }))
})
</script>

<template>
  <el-dialog :model-value="true" title="确认商品授权改动" width="640px" append-to-body
    class="portal-catalog-confirm" :close-on-click-modal="false" :close-on-press-escape="!sending"
    :show-close="!sending" @update:model-value="value => { if (!value && !sending) emit('cancel') }">
    <div v-if="error" ref="errorBanner" tabindex="-1">
      <el-alert :title="error" type="error" :closable="false" show-icon />
    </div>
    <section class="confirm-section">
      <p><strong>新增 {{ impact.added }} 个 · 取消 {{ impact.removed }} 个</strong></p>
      <ul class="confirm-groups">
        <li v-for="group in impact.groups" :key="group.key">
          <span>{{ group.name }}<template v-if="group.grade"> · {{ CATALOG_GRADES[group.grade] }}</template></span>
          <span><b v-if="group.added" class="confirm-add">+{{ group.added }}</b> <b v-if="group.removed" class="confirm-remove">−{{ group.removed }}</b></span>
        </li>
      </ul>
      <p :class="{ 'confirm-remove': !impact.visible }"><strong>{{ impact.visible ? `保存后客户可见 ${impact.visible} 个在售商品` : '保存后这个客户将看不到任何商品' }}</strong><template v-if="impact.retained"> · 另保留 {{ impact.retained }} 个已下架授权</template></p>
      <p v-if="impact.withdrawnRemoved" class="confirm-remove">有 {{ impact.withdrawnRemoved }} 个商品已下架，取消后须重新发布才能授权。</p>
    </section>
    <section v-if="data.can_view_price && impact.added" class="confirm-section">
      <h3>新增商品的价格</h3>
      <p v-if="data.price_rule_unavailable" class="confirm-warning">当前启用的客户调价规则需要核对。保存授权后，客户暂时无法获取这些商品的报价。</p>
      <template v-else>
      <template v-if="retainedGroups.length">
        <p class="confirm-warning">{{ impact.retainedPrices.length }} 个会恢复以前设过的专属价。保存后可到「商品价格」核对。</p>
        <ul><li v-for="group in retainedGroups" :key="group.label">{{ group.count }} 个 · {{ group.label }}</li></ul>
      </template>
      <p v-if="impact.byDefaultPrice" :class="{ 'confirm-warning': !data.price_rule && (data.uses_specific_prices || retainedGroups.length) }">
        {{ impact.byDefaultPrice }} 个{{ data.price_rule ? `保存后按客户调价规则（${ruleText(data.price_rule)}）报给客户。` : '未设专属价，保存后会直接按标准价报给客户。' }}
        <template v-if="!data.price_rule && (data.uses_specific_prices || retainedGroups.length)">如果标准价低于该客户其他商品的专属价，客户看到的报价会更低。</template>
      </p>
      <p v-if="impact.withoutStandardPrice" class="confirm-warning">{{ impact.withoutStandardPrice }} 个需要核对标准价，当前无法确认报价。</p>
      </template>
    </section>
    <p class="confirm-warning">保存后客户需要重新登录，已有报价全部失效，历史订单保留。</p>
    <el-form label-position="top" :disabled="sending" @submit.prevent>
      <el-form-item label="操作原因" required>
        <el-input v-model="reason" aria-label="商品授权操作原因" maxlength="500" type="textarea" :rows="2" />
      </el-form-item>
      <div class="reason-shortcuts">
        <GlassButton v-for="example in examples" :key="example" variant="link" :disabled="sending" @click="reason = example">{{ example }}</GlassButton>
      </div>
    </el-form>
    <template #footer>
      <GlassButton :disabled="sending" @click="emit('cancel')">返回修改</GlassButton>
      <GlassButton :variant="impact.removed ? 'danger' : 'primary'" :disabled="sending || !reason.trim()"
        :loading="sending" @click="emit('save')">{{ sending ? '正在保存…' : buttonText }}</GlassButton>
    </template>
  </el-dialog>
</template>

<style scoped>
.confirm-section { margin: 12px 0; padding: 10px 12px; border-radius: var(--card-radius); background: var(--color-primary-light); }
h3 { margin: 0; color: var(--text-primary); font-size: 15px; }
p { margin: 5px 0; line-height: 1.6; }
.confirm-groups { padding: 0; list-style: none; }
.confirm-groups li { display: flex; justify-content: space-between; gap: 12px; margin: 3px 0; }
.confirm-add { color: var(--color-success-text); }
.confirm-remove { color: var(--color-danger-text); }
.confirm-warning { color: var(--color-warning-text); }
.reason-shortcuts { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
<style>
.portal-catalog-confirm .el-dialog__footer { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.portal-catalog-confirm .el-dialog__footer button { margin-left: 0; }
</style>
