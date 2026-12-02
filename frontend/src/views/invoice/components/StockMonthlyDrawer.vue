<template>
  <DetailDrawer :model-value="modelValue" title="库存单月度统计" :width="drawerWidth" :loading="loading" flush
    @update:model-value="v => $emit('update:modelValue', v)">
    <div class="stock-monthly">
      <p class="stock-monthly__scope">按下单日期 · 只算库存单 · 已同步且不含取消 · USD</p>
      <div class="stock-monthly__controls">
        <div class="stock-monthly__month" role="group" aria-label="统计月份">
          <el-button text :icon="ArrowLeft" aria-label="上个月" @click="shiftMonth(-1)" />
          <el-date-picker v-model="month" type="month" value-format="YYYY-MM" format="YYYY 年 MM 月" :clearable="false"
            :disabled-date="isFutureMonth" aria-label="统计月份" class="stock-monthly__picker" />
          <el-button text :icon="ArrowRight" aria-label="下个月" :disabled="month >= thisMonth" @click="shiftMonth(1)" />
        </div>
        <el-select v-if="teams.length > 1" v-model="teamKey" class="stock-monthly__team" aria-label="团队">
          <el-option :value="ALL" :label="`全部团队（${teams.length}）`" />
          <el-option v-for="team in teams" :key="team.key" :value="team.key" :label="team.name" />
        </el-select>
        <span class="stock-monthly__spacer" />
        <GlassButton class="stock-monthly__export" variant="primary" left-icon="Download" :disabled="!hasOrders || exporting || loading" :loading="exporting" @click="exportExcel">
          导出 Excel
        </GlassButton>
      </div>

      <div class="stock-monthly__body">
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
        <template v-else-if="report">
          <section v-if="recon.total" class="stock-recon" aria-label="和小满核对">
            <div class="stock-recon__head">
              <el-icon aria-hidden="true"><WarningFilled /></el-icon>
              <p>和小满对不上：{{ recon.summary }}。</p>
              <button type="button" class="stock-recon__toggle" :aria-expanded="reconOpen" @click="reconOpen = !reconOpen">
                {{ reconOpen ? '收起' : '查看清单' }}
              </button>
            </div>
            <div v-if="reconOpen" class="stock-recon__detail">
              <template v-if="recon.missing.length">
                <h4>小满里有、月报没算的库存单<span>补录或改正方舟订单后自动计入</span></h4>
                <div class="stock-recon__table"><table>
                  <thead><tr><th>小满订单</th><th>下单日期</th><th>业务员</th><th>小满金额</th><th>说明</th></tr></thead>
                  <tbody><tr v-for="o in recon.missing" :key="o.okki_order_id">
                    <td>{{ o.order_name || o.order_no }}</td><td>{{ o.order_date }}</td><td>{{ o.sales_name }}</td><td>{{ money(o.okki_amount) }}</td>
                    <td class="stock-recon__reason">{{ o.reason }}<button v-if="o.invoice_id" type="button" class="stock-link" @click="$emit('open-invoice', o.invoice_id)">{{ o.invoice_no }}</button></td>
                  </tr></tbody>
                </table></div>
              </template>
              <template v-if="recon.amount.length">
                <h4>金额和小满不一致<span>月报按方舟的数算；差额 = 小满 − 方舟（不含手续费）</span></h4>
                <div class="stock-recon__table"><table>
                  <thead><tr><th>发票号</th><th>业务员</th><th>小满金额</th><th>方舟金额</th><th>差额</th></tr></thead>
                  <tbody><tr v-for="o in recon.amount" :key="o.invoice_id">
                    <td><button type="button" class="stock-link" @click="$emit('open-invoice', o.invoice_id)">{{ o.invoice_no }}</button></td>
                    <td>{{ o.sales_name }}</td><td>{{ money(o.okki_amount) }}</td><td>{{ money(o.ark_amount) }}</td>
                    <td :class="{ 'is-negative': Number(o.difference) < 0 }">{{ money(o.difference) }}</td>
                  </tr></tbody>
                </table></div>
              </template>
              <template v-if="recon.type.length">
                <h4>计入月报、但小满里类型或状态不符<span>按方舟算，请核对后改正其中一边</span></h4>
                <div class="stock-recon__table"><table>
                  <thead><tr><th>发票号</th><th>业务员</th><th>小满情况</th></tr></thead>
                  <tbody><tr v-for="o in recon.type" :key="o.invoice_id">
                    <td><button type="button" class="stock-link" @click="$emit('open-invoice', o.invoice_id)">{{ o.invoice_no }}</button></td>
                    <td>{{ o.sales_name }}</td><td>{{ o.reason }}</td>
                  </tr></tbody>
                </table></div>
              </template>
            </div>
          </section>
          <p v-if="report.reconciliation && report.reconciliation.available === false" class="stock-monthly__note">
            暂时读不到小满数据，这次没有核对清单；月报数字不受影响。
          </p>

          <div v-if="!hasOrders" class="stock-monthly__empty">
            <strong>{{ monthLabel }}暂无库存单</strong>
            <span>该月没有已同步到小满的库存单。还没推送的订单推送后会自动计入。</span>
          </div>
          <section v-for="team in shownTeams" v-else :key="team.key" class="stock-team">
            <div class="stock-team__head">
              <h3>{{ team.name }}</h3>
              <span>{{ team.members.length }} 人 · {{ team.totals.order_count }} 张库存单</span>
            </div>
            <div class="stock-team__table"><table>
              <thead><tr>
                <th>业务员</th><th>库存销售总额<small>纯头发</small></th><th>运费总额</th><th>配件总额</th><th>手续费总额</th>
              </tr></thead>
              <tbody>
                <template v-for="member in team.members" :key="member.user_id ?? 'none'">
                  <tr v-if="member.order_count" class="stock-row" tabindex="0" :aria-expanded="isOpen(team, member)"
                    @click="toggle(team, member)" @keydown.enter.prevent="toggle(team, member)" @keydown.space.prevent="toggle(team, member)">
                    <td><span class="stock-row__name"><el-icon class="stock-row__chevron" aria-hidden="true"><ArrowRight /></el-icon>{{ member.name }}<em>{{ member.username }}</em></span></td>
                    <td v-for="key in AMOUNT_KEYS" :key="key" :class="{ 'is-zero': Number(member[key]) === 0 }">{{ money(member[key]) }}</td>
                  </tr>
                  <tr v-else class="stock-row stock-row--empty">
                    <td><span class="stock-row__name"><span class="stock-row__gap" />{{ member.name }}<em>{{ member.username }}</em></span></td>
                    <td v-for="key in AMOUNT_KEYS" :key="key">—</td>
                  </tr>
                  <tr v-if="isOpen(team, member)" class="stock-orders">
                    <td colspan="5"><div class="stock-orders__inner"><table>
                      <thead><tr><th>发票号</th><th>下单日期</th><th>客户</th><th>头发</th><th>运费</th><th>配件</th><th>手续费</th></tr></thead>
                      <tbody><tr v-for="o in member.orders" :key="o.invoice_id">
                        <td><button type="button" class="stock-link" @click="$emit('open-invoice', o.invoice_id)">{{ o.invoice_no }}</button></td>
                        <td>{{ o.invoice_date }}</td><td class="stock-orders__customer">{{ o.customer_name }}</td>
                        <td>{{ money(o.hair) }}</td><td>{{ money(o.freight) }}</td><td>{{ money(o.accessory) }}</td><td>{{ money(o.fee) }}</td>
                      </tr></tbody>
                    </table></div></td>
                  </tr>
                </template>
                <tr v-if="!singleMember" class="stock-subtotal">
                  <td>汇总</td><td v-for="key in AMOUNT_KEYS" :key="key">{{ money(team.totals[key]) }}</td>
                </tr>
              </tbody>
            </table></div>
          </section>
          <p v-if="shownCounts.non_usd_count" class="stock-monthly__note">另有 {{ shownCounts.non_usd_count }} 张非 USD 库存单未计入金额。</p>
          <p v-if="shownCounts.screenshot_import_count" class="stock-monthly__note">
            {{ shownCounts.screenshot_import_count }} 张小满截图导入的订单会把配件记成头发，配件金额可能偏低。
          </p>
        </template>
      </div>
    </div>
    <template v-if="showGrand" #footer>
      <div class="stock-grand">
        <strong>全部团队合计 · {{ report.totals.order_count }} 张</strong>
        <dl>
          <div v-for="item in GRAND_ITEMS" :key="item.key"><dt>{{ item.label }}</dt><dd>{{ money(report.totals[item.key]) }}</dd></div>
        </dl>
      </div>
    </template>
  </DetailDrawer>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, WarningFilled } from '@element-plus/icons-vue'
import DetailDrawer from '@/components/DetailDrawer.vue'
import GlassButton from '@/components/GlassButton.vue'
import { downloadStockMonthlyExcel, getStockMonthlyReport } from '@/api/invoice'
import { currentBeijingDate, formatCalendarDate } from '@/utils/datetime'
import { downloadBlob } from '@/utils/download'
import { formatMoney } from '@/utils/money'
import { notifyFeedback } from '@/utils/feedback'

const props = defineProps({ modelValue: { type: Boolean, default: false } })
defineEmits(['update:modelValue', 'open-invoice'])

const AMOUNT_KEYS = ['hair', 'freight', 'accessory', 'fee']
const GRAND_ITEMS = [
  { key: 'hair', label: '库存销售总额' }, { key: 'freight', label: '运费总额' },
  { key: 'accessory', label: '配件总额' }, { key: 'fee', label: '手续费总额' },
]
const thisMonth = ref(currentBeijingDate().slice(0, 7))
const month = ref(shift(thisMonth.value, -1)) // 月初拉的是上个月的表
const ALL = 'all'
const teamKey = ref(ALL)
const report = ref(null)
const loading = ref(false)
const exporting = ref(false)
const error = ref('')
const opened = ref(new Set())
const reconOpen = ref(false)
const drawerWidth = 760 // DESIGN.md：宽详情抽屉 760px
let requestSeq = 0

function shift(value, delta) {
  const [y, m] = value.split('-').map(Number)
  const index = y * 12 + (m - 1) + delta
  return `${Math.floor(index / 12)}-${String(index % 12 + 1).padStart(2, '0')}`
}
function shiftMonth(delta) {
  const next = shift(month.value, delta)
  if (next <= thisMonth.value) month.value = next
}
function isFutureMonth(date) {
  return formatCalendarDate(date).slice(0, 7) > thisMonth.value
}
const money = value => formatMoney(value)
const monthLabel = computed(() => month.value.replace('-', ' 年 ') + ' 月')
const teams = computed(() => report.value?.teams || [])
const shownTeams = computed(() => teamKey.value !== ALL ? teams.value.filter(t => t.key === teamKey.value) : teams.value)
const hasOrders = computed(() => Number(report.value?.totals?.order_count || 0) > 0)
const shownCounts = computed(() => shownTeams.value.reduce((sum, t) => ({
  non_usd_count: sum.non_usd_count + Number(t.totals.non_usd_count || 0),
  screenshot_import_count: sum.screenshot_import_count + Number(t.totals.screenshot_import_count || 0),
}), { non_usd_count: 0, screenshot_import_count: 0 }))
const singleMember = computed(() => teams.value.length === 1 && teams.value[0].members.length === 1)
const showGrand = computed(() => hasOrders.value && teamKey.value === ALL && teams.value.length > 1)
const recon = computed(() => {
  const source = report.value?.reconciliation
  if (!source?.available) return { total: 0, missing: [], amount: [], type: [] }
  const users = new Set(shownTeams.value.flatMap(t => t.members.map(m => m.user_id)))
  const own = items => (teamKey.value !== ALL ? items.filter(o => users.has(o.sales_user_id)) : items)
  const missing = own(source.missing || [])
  const amount = own(source.amount_mismatch || [])
  const type = own(source.type_mismatch || [])
  const gap = amount.reduce((sum, o) => sum + Number(o.difference || 0), 0)
  const parts = []
  if (missing.length) parts.push(`${missing.length} 张小满里有、月报没算`)
  if (amount.length) parts.push(`${amount.length} 张金额和小满不一致，金额差 ${money(gap)}`)
  if (type.length) parts.push(`${type.length} 张小满里类型或状态不符`)
  return { total: missing.length + amount.length + type.length, missing, amount, type, summary: parts.join('，') }
})

const rowKey = (team, member) => `${team.key}:${member.user_id ?? 'none'}`
const isOpen = (team, member) => opened.value.has(rowKey(team, member))
function toggle(team, member) {
  const next = new Set(opened.value)
  const key = rowKey(team, member)
  next.has(key) ? next.delete(key) : next.add(key)
  opened.value = next
}

async function load() {
  const seq = ++requestSeq
  loading.value = true
  error.value = ''
  opened.value = new Set()
  try {
    const data = await getStockMonthlyReport(month.value, { suppressToast: true })
    if (seq !== requestSeq) return
    report.value = data
    if (teamKey.value !== ALL && !data.teams.some(t => t.key === teamKey.value)) teamKey.value = ALL
  } catch (err) {
    if (seq !== requestSeq) return
    report.value = null
    error.value = err?.response?.data?.message || err?.response?.data?.detail || '库存月报加载失败，请稍后重试'
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

async function exportExcel() {
  exporting.value = true
  try {
    const response = await downloadStockMonthlyExcel(month.value, teamKey.value === ALL || teams.value.length <= 1 ? '' : teamKey.value)
    downloadBlob(response, `库存单月度统计_${month.value}.xlsx`)
  } catch {
    notifyFeedback('error', '导出失败，请稍后重试')
  } finally {
    exporting.value = false
  }
}

watch(() => props.modelValue, visible => {
  if (!visible) return
  // 页面可能跨月一直开着：每次打开重算「本月」，并把超出的月份拉回
  const current = currentBeijingDate().slice(0, 7)
  if (current !== thisMonth.value) {
    thisMonth.value = current
    if (month.value >= current) { month.value = shift(current, -1); return }
  }
  load()
})
watch(month, () => { if (props.modelValue) load() })
</script>

<style scoped src="./stock-monthly-drawer.css"></style>
