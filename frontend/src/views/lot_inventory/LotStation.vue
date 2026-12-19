<template>
  <main class="lot-station" :data-lot-theme="theme">
    <header class="lot-header">
      <router-link class="lot-brand" to="/stock/inventory"><img src="/shipping-app/icon-180.png" width="34" height="34" alt="" /><strong>扫码仓</strong></router-link>
      <div class="lot-settings">
        <button v-if="warehouse?.tracked" type="button" class="lot-history-button" :aria-expanded="historyOpen" @click="historyOpen = !historyOpen; loadHistory()"><Clock />今日记录</button>
        <select v-model="warehouseId" aria-label="仓库" :disabled="busy || !!sheet || pickLocked"><option v-for="row in warehouses" :key="row.id" :value="row.id">{{ row.name }}</option></select>
        <select v-model="theme" aria-label="页面主题"><option value="light">浅色</option><option value="contrast">高对比</option><option value="dark">深色</option></select>
        <button class="lot-icon" type="button" :aria-pressed="sound" :aria-label="sound ? '关闭声音和震动' : '开启声音和震动'" @click="sound = !sound"><Bell v-if="sound" /><MuteNotification v-else /></button>
      </div>
    </header>
    <div v-if="loading" class="lot-notice" role="status">正在加载仓库…</div>
    <div v-else-if="!warehouse" class="lot-notice" role="status">暂无可用仓库。<button type="button" @click="loadStation">重新加载</button></div>
    <section v-else-if="!warehouse.tracked" class="lot-notice">
      <h1>{{ warehouse.name }}尚未启用批次管理</h1>
      <!-- <router-link v-if="warehouse.legacy_tracked && !warehouse.count_frozen" :to="{ path: '/inventory/scanner', query: { legacy: '1', warehouse: warehouse.id } }">继续使用旧试点扫码仓</router-link> -->
      <p v-if="phase !== 'local_only'">小满订单和库存全部切换到方舟后，可建立期初库存。</p>
      <LotOpening v-else-if="canAdmin" :warehouse="warehouse" :places="places" @ready="loadStation" />
    </section>
    <template v-else>
      <nav class="lot-modes" aria-label="库存操作">
        <button v-for="entry in modes" :key="entry.key" :aria-pressed="mode === entry.key" type="button" @click="switchMode(entry.key)"><img :src="'/lot-icons/' + entry.key + '.svg'" alt="" />{{ entry.label }}</button>
      </nav>
      <div v-if="feedback" class="lot-feedback lot-global-feedback" :class="{ 'lot-feedback-error': feedback.error }" :role="feedback.error ? 'alert' : 'status'">
        <WarningFilled v-if="feedback.error" /><CircleCheckFilled v-else /><span>{{ feedback.text }}</span>
        <button type="button" class="lot-link" aria-label="关闭提示" @click="feedback = null">×</button>
        <button v-if="feedback.undo" type="button" class="lot-link" :disabled="busy" @click="undo">撤销</button>
      </div>
      <div class="lot-grid" :class="{ 'lot-expanded': !historyOpen && mode !== 'print' }">
        <section class="lot-operation">
          <div v-if="mode === 'inbound_adjust'" class="lot-segment">
            <button type="button" :aria-pressed="arrivalMode" @click="arrivalMode = true"><Document />到货单入库</button>
            <button type="button" :aria-pressed="!arrivalMode" @click="arrivalMode = false"><EditPen />调整入库</button>
          </div>
          <div v-if="mode === 'outbound_adjust'" class="lot-segment">
            <button type="button" :aria-pressed="byOrder" :disabled="pickLocked || busy" @click="changeOutbound(true)"><Document />出库单出库</button>
            <button type="button" :aria-pressed="!byOrder" :disabled="pickLocked || busy" @click="changeOutbound(false)"><EditPen />调整出库</button>
          </div>
          <LotOutbound v-if="picking" :key="warehouseId" :warehouse-id="warehouseId" :can-write="canWrite"
            @locked="pickLocked = $event" @tone="signal" @changed="loadHistory()" />
          <template v-else>
          <StationScanner v-if="camera" @decoded="scan" @cancel="camera = false" />
          <div v-else class="lot-scan" :aria-busy="busy">
            <img class="lot-parcel" src="/lot-icons/scan.svg" alt="" />
            <div><h1>扫批次标签</h1><p>使用扫码枪，或打开摄像头</p></div>
            <button class="lot-primary" type="button" :disabled="busy" @click="camera = true"><Camera />摄像头扫码</button>
          </div>
          <div v-if="arriving" class="lot-search">
            <form @submit.prevent="openNote(noteNo)"><label for="lot-note">到货单号</label><div><input id="lot-note" v-model.trim="noteNo" @input="interrupt" autocomplete="off" placeholder="输入方舟到货单号" /><button type="submit">查询</button></div></form>
            <p v-if="arrivalMessage" role="status">{{ arrivalMessage }}</p>
            <div v-if="activeNote" class="lot-section-head">
              <h2>{{ activeNote }} <small>{{ noteProgress }}</small></h2>
              <button type="button" class="lot-link" @click="activeNote = ''; arrivals = []; noteNo = ''">换一张单</button>
            </div>
          </div>
          <div v-if="!arriving || activeNote || spokenResult || searching || searched" ref="searchArea" class="lot-search lot-lookup">
            <form @submit.prevent="search()">
              <label for="lot-product">{{ arriving ? activeNote ? '筛选单内产品' : '查找产品 · 仅预览' : '查找产品' }}</label>
              <div class="lot-input">
                <Search />
                <input id="lot-product" ref="productInput" :value="query" autocomplete="off" maxlength="100"
                  placeholder="型号、尺寸、色号、克重或 SKU" aria-describedby="lot-search-tip"
                  @input="!$event.isComposing && typeQuery($event.target.value)"
                  @compositionstart="interrupt" @compositionend="typeQuery($event.target.value)" />
                <button v-if="query || spokenResult" class="lot-link" type="button" @click="clearSearch">清空</button>
              </div>
              <small id="lot-search-tip">空格组合，色号请输全。试试「B3 天才 #1 或 #1B 有库存」或「批次号 A-01」。</small>
            </form>
            <div v-if="spokenResult" class="lot-conditions" aria-live="polite">
              <span v-for="(part, i) in spokenResult.terms" :key="i" class="lot-condition">
                <button type="button" :aria-label="'修改 ' + part" @click="editTerm(i)">{{ part }}</button>
                <button type="button" :aria-label="'移除 ' + part" @click="refine(null, null, i)">×</button>
              </span>
              <template v-for="(item, i) in spokenResult.pending" :key="'pending'+i">
                <div>「{{ item.heard }}」未参与筛选，{{ item.choices.length ? '请选择' : '请重说或手动修改' }}</div>
                <button v-for="choice in item.choices" :key="choice" type="button" @click="refine(choice, i)">{{ choice }}</button>
              </template>
              <span v-if="retained">{{ spokenResult.pending.length ? '尚未确定条件' : '没听清产品条件，请重说' }}{{ searched ? '，以下为上次结果' : '' }}</span>
            </div>
            <div role="status" v-if="searching || searched">
              {{ searching ? '查找中…' : arriving && activeNote ? '本单匹配 ' + visibleArrivals.length + ' 行' :
                products.length ? '找到 ' + products.length + ' 个规格' : '没有匹配的产品，请核对或移除条件' }}
            </div>
            <div v-if="products.length && !(arriving && activeNote)" ref="results" class="lot-results" @scroll.passive="moreRows">
              <div v-for="product in products.slice(0, limit)" :key="product.sku_id" class="lot-product">
                <button type="button" class="lot-result" :disabled="arriving || busy || searching" :aria-expanded="chosenSku === product.sku_id" @click="chooseProduct(product)">
                  <span><b>{{ product.model || product.product_name }}</b>
                    <small>{{ specs(product) }}</small>
                    <small v-if="product.matched_batch">批次 {{ product.matched_batch }}</small>
                    <small v-if="product.model && product.product_name !== product.model" class="lot-description">{{ product.product_name }}</small>
                  </span>
                  <span class="lot-available">
                    <span>在库 {{ product.on_hand }}{{ product.unit === 'gram' ? '克' : '件' }}</span>
                    <span>可用 {{ product.available }}{{ product.unit === 'gram' ? '克' : '件' }}</span>
                  </span>
                  <ArrowRight v-if="!arriving" />
                </button>
                <div v-if="chosenSku === product.sku_id" class="lot-batches">
                  <form v-if="['inbound_adjust', 'print'].includes(mode)" class="lot-new-batch" @submit.prevent="resolve({ sku_id: product.sku_id, batch_no: newBatch })">
                    <label for="new-lot-batch">新建批次</label><div><input id="new-lot-batch" v-model.trim="newBatch" maxlength="24" required placeholder="生产批次号" /><button type="submit">继续</button></div>
                  </form>
                  <small v-else-if="!product.batches.length">本仓暂无可选批次</small>
                  <button v-for="batch in product.batches" :key="batch.batch_no" type="button" class="lot-batch" @click="resolve({ sku_id: product.sku_id, batch_no: batch.batch_no })">{{ batch.batch_no }} · 在库 {{ batch.on_hand }}</button>
                </div>
              </div>
              <button v-if="limit < products.length" class="lot-link" type="button" @click="limit += 20">显示更多规格</button>
            </div>
          </div>
          <div v-if="arriving" class="lot-search">
            <button v-for="row in visibleArrivals" :key="row.line_id" class="lot-result" type="button" :disabled="row.received === row.quantity || busy || searching" @click="openArrival(row)">
              <span><b>{{ row.note_no }} · 第 {{ row.line_no }} 行</b><small>{{ row.model || row.product_name }} · {{ specs(row) }} · {{ row.batch_no }}</small></span>
              <span>{{ row.received }}/{{ row.quantity }}</span>
            </button>
          </div>
          </template>
        </section>
        <aside v-if="historyOpen || mode === 'print'" class="lot-records">
          <h2 v-if="mode === 'print'">打印任务</h2>
          <div v-if="historyOpen" class="lot-section-head"><h2>{{ allRecords ? '批次流水' : '今日记录' }}</h2><button class="lot-link" type="button" @click="allRecords = !allRecords; loadHistory()">{{ allRecords ? '只看今天' : '查看全部' }}</button></div>
          <div v-if="mode === 'print'" class="lot-jobs">
            <small>{{ printerLabel }}</small>
            <div v-for="job in printJobs" :key="job.id" class="lot-record">
              <span>
                {{ job.reason === 'place' ? '仓位码' : '批次标签' }} #{{ job.id }} · {{ job.label_count }} 张
                <small>{{ printNames[job.status] || job.status }}<template v-if="job.delivered_count && job.delivered_count < job.label_count"> · 已交 {{ job.delivered_count }} 张</template></small>
                <small v-if="job.last_error">{{ job.last_error }}</small>
              </span>
              <button v-if="job.retryable && canPrint" class="lot-link" type="button" :disabled="retrying === job.id" @click="retry(job)">{{ job.delivered_count && job.delivered_count < job.label_count ? '补打剩余' : '重打' }}</button>
            </div>
          </div>
          <template v-if="historyOpen">
          <p v-if="!records.length" class="lot-empty">{{ historyError || (allRecords ? '暂无批次流水' : '今天还没有记录') }} <button v-if="!picking" class="lot-link" type="button" @click="camera = true">摄像头扫码</button></p>
          <div v-for="row in records" :key="row.id" class="lot-record">
            <span><b>{{ recordNames[row.kind] || row.kind }}</b><small>{{ row.product_name }} · {{ row.batch_no }}</small></span>
            <span class="lot-record-amount">{{ signed(row.quantity || row.frozen_delta || row.picked_delta) }}<small>{{ row.created_at.slice(11, 16) }}</small></span>
          </div>
          <button v-if="records.length >= 50 && allRecords && !historyEnd" class="lot-link" type="button" @click="loadHistory(records.at(-1)?.id)">加载更多</button>
          <button v-if="canAdmin" class="lot-link" type="button" @click="reconcile">库存对账</button>
          </template>
        </aside>
      </div>
      <div v-if="activeNote && !arriving && noteOpen" class="lot-arrival-tray">
        <span>{{ activeNote }} · {{ noteProgress }}</span><button class="lot-link" type="button" @click="switchMode('inbound_adjust'); arrivalMode = true">继续收货</button>
      </div>
      <LotVoiceButton v-if="!picking && !sheet && !busy && !camera && !more && !chosenSku" ref="voice"
        :enabled="voiceEnabled" :warehouse-id="warehouseId" @start="interrupt" @transcript="search" />
      <nav class="lot-mobile-nav" aria-label="库存操作">
        <button v-for="entry in mobileModes" :key="entry.key" type="button" :aria-pressed="mode === entry.key" @click="switchMode(entry.key)">{{ entry.label }}</button>
        <button type="button" :aria-expanded="more" :aria-pressed="['freeze', 'print'].includes(mode)" @click="more = !more">{{ ['freeze','print'].includes(mode) ? currentLabel : '更多' }}</button>
      </nav>
      <div v-if="more" class="lot-more"><button type="button" @click="switchMode('freeze')">冻结 / 解冻</button><button type="button" @click="switchMode('print')">打印标签</button></div>
    </template>
    <LotQuantitySheet v-if="sheet" :key="sheet.key" :info="sheet.info" :state="form" :arrival="sheet.arrival" :places="places"
      :instant="sheet.instant" :error="sheetError" :busy="busy" :retrying="!!writeIntent" :can-write="form.action === 'print' ? canPrint : canWrite" :can-print="canPrint"
      @submit="submit" @close="closeSheet" @relocate="resolve(sheet.identity, false, null, 'relocate')" />
    <p v-if="!warehouse?.tracked && feedback" class="lot-feedback lot-feedback-error" role="alert">{{ feedback.text }}</p>
  </main>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowRight, Bell, Camera, Clock, Document, EditPen, Search, MuteNotification, CircleCheckFilled, WarningFilled } from '@element-plus/icons-vue'
import { lotInventory as api } from '@/api/lotInventory'
import { getPrinterStatus, getPrintJobs, retryPrintJob } from '@/api/qrInventory'
import { printerCopy, retryConfirmCopy, retryRequestBody } from '@/views/qr_inventory/composables/printJobCopy'
import { confirmAction } from '@/utils/feedback'
import { useRoute } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { newRequestKey } from '@/utils/requestKey'
import StationScanner from '@/views/shipping/components/StationScanner.vue'
import { playScanTone } from '@/views/qr_inventory/composables/useQrAudio'
import LotOutbound from './LotOutbound.vue'
import LotOpening from './LotOpening.vue'
import LotQuantitySheet from './LotQuantitySheet.vue'
import { useLotScan } from './useLotScan'
import { useLotLookup } from './useLotLookup'
import LotVoiceButton from './LotVoiceButton.vue'
import { specs } from './lotSpecs'
import './lot-station.css'
import './lot-lookup.css'

const modes = [{ key: 'inbound_adjust', label: '入库' }, { key: 'outbound_adjust', label: '出库' },
  { key: 'freeze', label: '冻结' }, { key: 'count', label: '盘点' }, { key: 'print', label: '打印' }]
const mobileModes = modes.filter(item => ['inbound_adjust', 'outbound_adjust', 'count'].includes(item.key))
const recordNames = { inbound_adjust: '调整入库', inbound_arrival: '到货入库', inbound_production: '生产收货',
  outbound_adjust: '调整出库', outbound_order: '订单出库', count_gain: '盘盈', count_loss: '盘亏',
  freeze: '冻结', unfreeze: '解冻', opening: '期初', pick: '拣货', unpick: '撤销拣货', relocate: '改仓位', reversal: '冲销' }
const printNames = { queued: '等待打印', generated: '等待打印', printing: '打印中', printed: '已交打印机',
  failed: '打印失败', uncertain: '请核对出纸', expired: '已超时', cancelled: '已取消', blocked: '已失效' }
const auth = useAuthStore()
const route = useRoute()
const canAdmin = computed(() => auth.hasPermission('inventory:admin'))
const canWrite = computed(() => canAdmin.value || auth.hasPermission('inventory:write'))
const canPrint = computed(() => canAdmin.value || auth.hasPermission('inventory:print'))
const savedMode = localStorage.getItem('ark-lot-mode')
const mode = ref(modes.some(row => row.key === savedMode) ? savedMode : 'inbound_adjust')
const theme = ref(localStorage.getItem('ark-lot-theme') || 'light'), sound = ref(localStorage.getItem('ark-lot-sound') !== 'off')
const warehouseId = ref(Number(localStorage.getItem('ark-lot-warehouse')) || null)
const phase = ref(''), warehouses = ref([]), places = ref([]), feedback = ref(null), loading = ref(true), busy = ref(false)
const camera = ref(false), more = ref(false), sheet = ref(null), sheetError = ref(''), form = ref({})
const byOrder = ref(true), pickLocked = ref(false)
const picking = computed(() => mode.value === 'outbound_adjust' && byOrder.value)
const arrivalMode = ref(true), noteNo = ref(''), activeNote = ref(''), arrivals = ref([]), arrivalMessage = ref('')
const historyOpen = ref(false), productInput = ref(null)
const { query, products, chosenSku, newBatch, searched, searching, spokenResult, retained, results,
  voice, voiceEnabled, searchArea, limit, visibleArrivals, interrupt, clearSearch, typeQuery, search,
  refine, refreshResults, moreRows } = useLotLookup({
  warehouseId, mode, arrivalMode, activeNote, arrivals, onError: error => notify(errorMessage(error), true),
})
const records = ref([]), allRecords = ref(false), historyError = ref(''), historyEnd = ref(false)
const printJobs = ref([]), printerLabel = ref(''), retrying = ref(null)
const writeIntent = ref(null)
let undoTimer, printTimer, pendingPrintId, historyFetch = 0, previousScan = {}
const warehouse = computed(() => warehouses.value.find(row => row.id === warehouseId.value))
const currentLabel = computed(() => modes.find(row => row.key === mode.value)?.label)
const arriving = computed(() => mode.value === 'inbound_adjust' && arrivalMode.value)
const noteOpen = computed(() => arrivals.value.some(row => row.received < row.quantity))
const noteProgress = computed(() => {
  const total = arrivals.value.reduce((sum, row) => sum + row.quantity, 0)
  const received = arrivals.value.reduce((sum, row) => sum + row.received, 0)
  return `收齐 ${arrivals.value.filter(row => row.received === row.quantity).length}/${arrivals.value.length} 行 · 已收 ${received}/${total}`
})
const errorMessage = error => error?.response?.data?.detail?.message || (typeof error?.response?.data?.detail === 'string' && error.response.data.detail) || error.message || '操作失败，请重试'
function notify(text, error = false, undo = null) {
  clearTimeout(undoTimer)
  feedback.value = { text, error, undo }
  if (!error) undoTimer = setTimeout(() => { if (!feedback.value?.error) feedback.value = null }, undo ? 6000 : 3500)
}
function signal(event) {
  playScanTone(event, sound.value)
  if (sound.value && navigator.vibrate) navigator.vibrate({ ok: 55, dup: [45, 55, 45], err: [130, 75, 130] }[event] || 55)
}
async function loadStation() {
  loading.value = true
  try {
    const { data } = await api.station()
    phase.value = data.phase
    voiceEnabled.value = !!data.voice_enabled
    warehouses.value = data.warehouses
    if (!data.warehouses.some(row => row.id === warehouseId.value)) {
      warehouseId.value = data.warehouses.find(row => row.tracked)?.id ?? data.warehouses[0]?.id ?? null
    } else await loadWarehouse(warehouseId.value)
  } catch (error) { notify(errorMessage(error), true) }
  finally { loading.value = false }
}
async function loadWarehouse(id) {
  if (!id) return
  try {
    const { data } = await api.places(id)
    if (id === warehouseId.value) places.value = data
  } catch (error) { notify(errorMessage(error), true) }
  if (historyOpen.value) void loadHistory()
  void refreshPrint()
}
async function loadHistory(before) {
  if (!warehouse.value?.tracked || !historyOpen.value) return
  const request = ++historyFetch
  try {
    const { data } = await api.history(warehouseId.value, { today: !allRecords.value, before })
    if (request !== historyFetch) return
    records.value = before ? [...records.value, ...data] : data
    historyEnd.value = data.length < 50
    historyError.value = ''
  } catch (error) { if (request === historyFetch) historyError.value = errorMessage(error) }
}
async function refreshPrint() {
  const id = warehouseId.value
  if (!warehouse.value?.tracked) return
  try {
    const [jobs, printer] = await Promise.all([getPrintJobs({ warehouse_id: id, limit: 15 }), getPrinterStatus(id)])
    if (id !== warehouseId.value) return
    printJobs.value = jobs.data.filter(job => ['lot_label', 'place'].includes(job.reason) && job.protocol === 'PDF')
    const { channel, printer_name: name, state } = printer.data
    printerLabel.value = ['方舟打印助手', channel, name, printerCopy(state).short].filter(Boolean).join(' · ')
    const failed = printJobs.value.find(job => job.id === pendingPrintId)
    if (failed && ['printed', 'cancelled'].includes(failed.status)) pendingPrintId = null
    if (failed && ['failed', 'uncertain', 'expired'].includes(failed.status)) {
      pendingPrintId = null
      const text = failed.status === 'uncertain' ? '打印结果未知，请核对出纸后再补打' : `标签${printNames[failed.status]}，请在「打印」里重打`
      feedback.value = { ...feedback.value, text: failed.retryable ? text : (failed.last_error || '标签已失效，请重新核对'), error: true }
    }
  } catch (error) { printerLabel.value = errorMessage(error) }
}
async function retry(job) {
  const prompt = retryConfirmCopy(job)
  if (prompt) {
    try { await confirmAction(prompt.message, prompt.title, { confirmButtonText: '确认补打', cancelButtonText: '取消', type: 'warning' }) }
    catch { return }
  }
  retrying.value = job.id
  try { await retryPrintJob(job.id, retryRequestBody(job)); await refreshPrint() }
  catch (error) { notify(errorMessage(error), true) }
  finally { retrying.value = null }
}
function changeOutbound(value) {
  if (busy.value || pickLocked.value) return
  clearSearch()
  camera.value = false
  feedback.value = null
  byOrder.value = value
}
function switchMode(next) {
  if (busy.value || pickLocked.value) return
  if (next === 'outbound_adjust' && mode.value !== next) changeOutbound(true)
  interrupt()
  mode.value = next
  more.value = false
  camera.value = false
  feedback.value = null
}
function editTerm(index) {
  const parts = spokenResult.value.replay_terms || spokenResult.value.terms
  query.value = parts.join(' ')
  const start = parts.slice(0, index).reduce((length, part) => length + part.length + 1, 0)
  nextTick(() => {
    productInput.value?.focus()
    productInput.value?.setSelectionRange(start, start + parts[index].length)
  })
}
function chooseProduct(product) { interrupt(); chosenSku.value = chosenSku.value === product.sku_id ? null : product.sku_id; newBatch.value = '' }
async function openNote(raw) {
  interrupt()
  if (!raw) return
  try {
    const { data } = await api.arrivals(warehouseId.value, { note_no: raw })
    activeNote.value = data[0]?.note_no || ''
    arrivals.value = data
    arrivalMessage.value = data.length ? '' : '找不到本仓的到货单，请核对单号'
  } catch (error) { notify(errorMessage(error), true) }
}
async function openArrival(row, instant = false) {
  await openNote(row.note_no)
  const current = arrivals.value.find(line => line.line_id === row.line_id)
  if (current && current.received < current.quantity) return resolve({ code: current.code }, instant, current)
}
async function scan(code) {
  interrupt()
  camera.value = false
  if (busy.value || writeIntent.value || picking.value) return
  if (/^ARK-I:/i.test(code)) {
    notify('请先切换到「出库 → 出库单出库」再扫单', true)
    signal('err')
    return
  }
  if (code === previousScan.code && Date.now() - previousScan.time < 850) { signal('dup'); return }
  previousScan = { code, time: Date.now() }
  if (/^P-/i.test(code) && sheet.value && (form.value.action.startsWith('inbound_') || form.value.action === 'relocate')) {
    const place = places.value.find(row => row.code === code.toUpperCase())
    if (place && (!sheet.value.info.on_hand || form.value.action === 'relocate')) form.value.place_id = place.id
    else sheetError.value = '请核对本仓仓位；已有库存的批次需用「改仓位」搬动'
    return
  }
  if (arriving.value && /^ARK-LOT:/i.test(code)) {
    try {
      const { data } = await api.arrivals(warehouseId.value, { code, note_no: activeNote.value || undefined })
      if (data.length === 1) return openArrival(data[0], true)
      if (data.length > 1) { arrivals.value = data; arrivalMessage.value = '查到多条待收明细，请选择对应的一行'; return }
      notify('该批次在待收到货单中未找到。散货请切到「调整入库」', true)
      signal('err')
      return
    } catch (error) { notify(errorMessage(error), true); signal('err'); return }
  }
  return resolve({ code }, true)
}
async function resolve(identity, instant = false, arrival = null, action = null) {
  if (busy.value) return
  interrupt()
  busy.value = true
  try {
    const { data } = await api.resolve(warehouseId.value, identity)
    const selectedMode = action || (arrival ? 'inbound_arrival' : mode.value)
    form.value = { action: selectedMode, quantity: arrival ? arrival.quantity - arrival.received : selectedMode === 'count' ? data.on_hand : 1,
      copies: selectedMode === 'print' ? 1 : null, place_id: data.place_id || (places.value.length === 1 ? places.value[0].id : null), reason: '' }
    sheet.value = { key: newRequestKey(), identity, info: data, instant, arrival }
    sheetError.value = ''
    if (instant) signal('ok')
  } catch (error) { if (sheet.value) sheetError.value = errorMessage(error); else notify(errorMessage(error), true); signal('err') }
  finally { busy.value = false }
}
function closeSheet() {
  if (busy.value) return
  if (writeIntent.value) {
    sheetError.value = '上次提交结果未确认。请重试原请求，系统会避免重复入账'
    return
  }
  sheet.value = null
}
async function submit() {
  if (busy.value) return
  const original = sheet.value
  const inputs = form.value
  writeIntent.value ||= { ...original.identity, ...inputs, warehouse_id: warehouseId.value, request_key: original.key,
    expected_version: original.info.version, arrival_line_id: original.arrival?.line_id ?? null }
  busy.value = true
  sheetError.value = ''
  try {
    const { data } = await api.operation(writeIntent.value)
    writeIntent.value = null
    sheet.value = null
    notify(data.print_job ? (data.document_id ? '入库成功，标签已加入打印队列' : '标签已加入打印队列') : (recordNames[inputs.action] || currentLabel.value) + '成功 · ' + original.info.batch_no + (inputs.action === 'relocate' ? '' : ' · ' + inputs.quantity + (original.info.unit === 'gram' ? ' 克' : ' 件')),
      false, data.reversible ? { document_id: data.document_id, warehouse_id: warehouseId.value, request_key: newRequestKey() } : null)
    if (data.print_job) pendingPrintId = data.print_job.id
    signal('ok')
    if (original.arrival) await openNote(original.arrival.note_no)
    refreshResults()
    void loadHistory()
    void refreshPrint()
  } catch (error) {
    sheetError.value = errorMessage(error)
    const status = error?.response?.status
    if (status >= 400 && status < 500) writeIntent.value = null
    if (!writeIntent.value && form.value.action === 'count' && /刚有人改过/.test(sheetError.value)) {
      const message = sheetError.value
      busy.value = false
      await resolve(original.identity, true, original.arrival)
      sheetError.value = message
    } else if (writeIntent.value) sheetError.value = '提交结果未确认。再次确认将重试原请求，系统会避免重复入账'
    signal('err')
  } finally { busy.value = false }
}
async function undo() {
  const body = feedback.value?.undo
  if (!body || busy.value) return
  busy.value = true
  try {
    await api.undo(body)
    notify('已撤销本次库存操作')
    if (activeNote.value) await openNote(activeNote.value)
    refreshResults()
    void loadHistory()
  } catch (error) { notify(errorMessage(error), true, body) }
  finally { busy.value = false }
}
async function reconcile() {
  try {
    const { data } = await api.reconcile(warehouseId.value)
    notify(data.ok ? '库存、批次、占用与拣货对账一致' : `发现 ${data.issues.length} 处差异：${data.issues.slice(0, 3).map(row => `#${row.sku_id ?? row.lot_balance_id} ${row.actual}/${row.expected}`).join('；')}`, !data.ok)
  } catch (error) { notify(errorMessage(error), true) }
}
const signed = number => number > 0 ? `+${number}` : String(number || 0)
watch(warehouseId, id => {
  if (id) localStorage.setItem('ark-lot-warehouse', String(id))
  activeNote.value = ''; arrivals.value = []
  clearSearch()
  records.value = []; places.value = []; feedback.value = null; camera.value = false
  pendingPrintId = null; printJobs.value = []; printerLabel.value = ''
  void loadWarehouse(id)
})
watch(camera, open => { if (open) interrupt() })
watch(mode, next => localStorage.setItem('ark-lot-mode', next))
watch(theme, next => localStorage.setItem('ark-lot-theme', next))
watch(sound, next => localStorage.setItem('ark-lot-sound', next ? 'on' : 'off'))
useLotScan(scan, () => !picking.value && Boolean(warehouse.value?.tracked))
onMounted(async () => {
  const arrivingNote = typeof route.query.arrival === 'string' && route.query.arrival
  if (Number(route.query.warehouse)) warehouseId.value = Number(route.query.warehouse)
  await loadStation()
  if (arrivingNote && warehouse.value?.tracked) {
    switchMode('inbound_adjust')
    arrivalMode.value = true
    noteNo.value = arrivingNote
    await openNote(arrivingNote)
  }
  printTimer = setInterval(refreshPrint, 5000)
})
onUnmounted(() => { clearTimeout(undoTimer); clearInterval(printTimer) })
</script>
