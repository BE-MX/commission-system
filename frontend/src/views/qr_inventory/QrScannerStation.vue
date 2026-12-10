<template>
  <div class="qr-app" :class="{ 'is-offline': s.offline.value }" :data-theme="s.theme.value">
    <!-- Top Header -->
    <header class="qr-topbar">
      <div class="qr-brand-wrap">
        <button
          type="button"
          class="qr-scan-pill"
          :class="{ active: s.manualOpen.value }"
          :aria-expanded="s.manualOpen.value"
          @click="toggleManual"
        >
          <span class="qr-scan-dot" aria-hidden="true" />
          <span>{{ s.manualOpen.value ? '收起手输' : '扫码就绪' }}</span>
        </button>
        <select
          v-if="s.warehouses.value.length"
          v-model="s.warehouseId.value"
          class="qr-wh-select"
          aria-label="选择仓库"
          @change="s.onWarehouseChange()"
        >
          <option v-for="w in s.warehouses.value" :key="w.id" :value="w.id">{{ w.name }}</option>
        </select>
        <button
          v-permission="'inventory:print'"
          type="button"
          class="qr-printer-pill"
          :class="s.prints.printerInfo.value.tone"
          :title="s.prints.printerInfo.value.detail"
          @click="explainPrinter"
        >
          <span class="qr-printer-dot" aria-hidden="true" />
          <span class="t">{{ s.prints.printerInfo.value.short }}</span>
        </button>
      </div>

      <nav ref="segRef" class="qr-segmented" role="tablist" aria-label="工作模式">
        <div class="qr-seg-indicator" :style="indicatorStyle" aria-hidden="true" />
        <button
          v-for="tab in TABS"
          :key="tab.key"
          type="button"
          role="tab"
          class="qr-seg-btn"
          :class="{ on: s.mode.value === tab.key }"
          :aria-selected="s.mode.value === tab.key"
          @click="s.setMode(tab.key)"
        >
          <span>{{ tab.label }}</span>
          <span class="qr-seg-badge" :class="{ zero: !s.draftCounts.value[tab.key] }">{{ s.draftCounts.value[tab.key] }}</span>
        </button>
      </nav>

      <div class="qr-tools">
        <button type="button" class="qr-tool-btn" title="查码" @click="s.openQuery()">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <span class="t-lbl">查码</span>
        </button>
        <button v-permission="'inventory:print'" type="button" class="qr-tool-btn" title="补打换码" @click="s.openReprint()">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9V3h12v6" /><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2" /><rect x="6" y="14" width="12" height="7" /></svg>
          <span class="t-lbl">补打</span>
        </button>
        <button v-permission="'inventory:write'" type="button" class="qr-tool-btn" title="门口门禁屏" @click="s.openGate()">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z" /></svg>
          <span class="t-lbl">门禁</span>
        </button>
        <button type="button" class="qr-tool-btn icon-only" :title="s.soundOn.value ? '关闭提示音' : '开启提示音'" @click="s.toggleSound()">
          <svg v-if="s.soundOn.value" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M11 5 6 9H2v6h4l5 4V5z" /><path d="M15.5 8.5a5 5 0 0 1 0 7" /></svg>
          <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M11 5 6 9H2v6h4l5 4V5z" /><path d="m22 9-6 6M16 9l6 6" /></svg>
        </button>
        <button type="button" class="qr-tool-btn icon-only" title="切换深浅色" @click="s.toggleTheme()">
          <svg v-if="s.theme.value === 'dark'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2" /></svg>
          <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></svg>
        </button>
        <button type="button" class="qr-tool-btn" title="返回后台" @click="router.push('/stock/inventory')">
          <span class="t-lbl">后台</span>
        </button>
      </div>
    </header>

    <!-- Cutover Phase Notice (Only shown before cutover to local_only) -->
    <div class="qr-collapse" :class="{ open: !s.qrEnabled.value }">
      <div class="qr-collapse-inner">
        <div class="qr-banner is-warn">{{ s.statusMessage.value }}</div>
      </div>
    </div>

    <!-- Offline / Recovery Banner -->
    <div class="qr-collapse" :class="{ open: s.offline.value || s.netRecovered.value }">
      <div class="qr-collapse-inner">
        <div class="qr-banner" :class="{ 'is-ok': !s.offline.value }">
          {{ s.offline.value ? '网络已断开：已扫清单安全保存在本机，恢复连接后即可提交' : '网络已恢复，可继续提交' }}
        </div>
      </div>
    </div>

    <!-- Labels that did not print: one tap re-queues them, nothing is lost -->
    <div class="qr-collapse" :class="{ open: Boolean(printNotice) }">
      <div class="qr-collapse-inner">
        <div class="qr-banner is-warn qr-print-banner" role="alert">
          <div class="qr-print-text">
            <b>{{ (printNotice || lastPrintNotice)?.text }}</b>
            <span>{{ s.prints.retryError.value || (printNotice || lastPrintNotice)?.hint }}</span>
          </div>
          <div class="qr-print-actions">
            <button type="button" class="qr-banner-btn" :disabled="printRetrying" @click="dismissPrintProblems">不用了</button>
            <button v-permission="'inventory:print'" type="button" class="qr-banner-btn solid" :disabled="printRetrying" @click="retryPrintProblems">
              {{ printRetrying ? '正在重打…' : (printNotice || lastPrintNotice)?.action }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Expandable Manual Code Input -->
    <div class="qr-collapse" :class="{ open: s.manualOpen.value }">
      <div class="qr-collapse-inner">
        <form class="qr-manual-bar" autocomplete="off" @submit.prevent="submitManual">
          <input ref="manualInputRef" v-model="s.manualCode.value" class="qr-manual-input" placeholder="输入标签码，例如 U-7K3M9QX2-4" aria-label="手动输入标签码">
          <button type="submit" class="qr-btn-sm">确认</button>
          <button type="button" class="qr-btn-sm ghost" @click="s.manualOpen.value = false">收起</button>
        </form>
      </div>
    </div>

    <!-- Hero Feedback Banner -->
    <div class="qr-hero-wrap">
      <div
        :key="s.hero.seq"
        class="qr-hero"
        :class="[s.hero.type, s.hero.type === 'bad' ? 'shake' : s.hero.type !== 'idle' ? 'pulse' : '']"
        role="status"
        aria-live="polite"
      >
        <div class="qr-hero-icon">
          <svg v-if="s.hero.type === 'ok'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path class="qr-svg-draw" d="M5 13l4.2 4.2L19 7.5" /></svg>
          <svg v-else-if="s.hero.type === 'warn'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M12 8v5" /><circle cx="12" cy="16.5" r="0.8" fill="currentColor" /></svg>
          <svg v-else-if="s.hero.type === 'bad'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round"><path class="qr-svg-draw" d="M7 7l10 10M17 7 7 17" /></svg>
          <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7V5a1 1 0 0 1 1-1h2M17 4h2a1 1 0 0 1 1 1v2M20 17v2a1 1 0 0 1-1 1h-2M7 20H5a1 1 0 0 1-1-1v-2" /><path d="M7 12h10" /></svg>
        </div>
        <div class="qr-hero-text">
          <div class="qr-hero-title">{{ s.hero.title }}</div>
          <div v-if="s.hero.sub" class="qr-hero-sub">{{ s.hero.sub }}</div>
        </div>
      </div>
    </div>

    <!-- Main Stage -->
    <main class="qr-stage">
      <!-- OUTBOUND -->
      <template v-if="s.mode.value === 'out'">
        <section class="qr-panel">
          <div class="qr-panel-head">
            <div class="qr-panel-title">已扫清单</div>
            <div class="qr-panel-meta">共 {{ s.outList.value.length }} 条</div>
          </div>
          <div class="qr-scroll">
            <div v-if="!s.outList.value.length" class="qr-empty">
              <b>等待扫码出库</b>单件直接扫即加入；批次码自动预填本单缺口
            </div>
            <div
              v-for="item in s.outList.value"
              :key="item.id"
              class="qr-row row-enter"
              :class="{ flagged: item.flag, 'row-dup': s.dupCode.value === item.code }"
            >
              <div class="qr-row-main">
                <div class="qr-row-name">
                  <span>{{ item.skuName }}</span>
                  <span v-if="item.flag" class="qr-pill-tag warn">不在订单</span>
                </div>
                <div class="qr-row-code">{{ item.code }}</div>
              </div>
              <button
                type="button"
                class="qr-qty-chip"
                :class="{ editable: item.isLot }"
                :disabled="!item.isLot"
                @click="item.isLot && s.openOutLotModal({ code: item.code, sku_id: item.skuId, unit_qty: item.maxQty, sku: { display_name: item.skuName } }, item)"
              >{{ item.qty }}{{ item.unitLabel }}</button>
              <button type="button" class="qr-row-del" aria-label="移除" @click="s.removeItem('out', item.id)">✕</button>
            </div>
          </div>
        </section>

        <aside class="qr-panel qr-side-panel">
          <div class="qr-panel-head">
            <div class="qr-panel-title">{{ s.activeOrder.value ? `订单 ${s.activeOrder.value.invoice_no}` : '自由出库' }}</div>
            <button v-if="s.outList.value.length" type="button" class="qr-tool-btn" style="height:28px;padding:0 10px;font-size:12px" @click="s.auxModal.type = 'clearOut'">清空</button>
          </div>
          <div class="qr-side-body">
            <template v-if="s.activeOrder.value?.lines?.length">
              <div
                v-for="line in s.activeOrder.value.lines"
                :key="line.sku_id"
                class="qr-prog-card"
                :class="{ done: s.scannedOutQty(line.sku_id) >= line.need }"
              >
                <div class="qr-prog-top">
                  <div class="qr-prog-name">{{ line.sku?.display_name || line.sku_id }}</div>
                  <div class="qr-prog-num">{{ s.scannedOutQty(line.sku_id) }}/{{ line.need }}{{ line.sku?.unit_label || '件' }}</div>
                </div>
                <div class="qr-bar-track">
                  <div class="qr-bar-fill" :style="{ transform: `scaleX(${Math.min(1, s.scannedOutQty(line.sku_id) / line.need)})` }" />
                </div>
              </div>
            </template>
            <div v-else class="qr-empty"><b>自由出库</b>扫订单码（O-开头）可自动载入订单进度</div>
          </div>
          <div class="qr-panel-foot">
            <button
              v-permission="'inventory:write'"
              type="button"
              class="qr-cta"
              :class="{ success: s.orderComplete.value }"
              :disabled="!s.outList.value.length || s.offline.value || s.busy.value || !s.qrEnabled.value"
              @click="s.requestOutboundCommit()"
            >
              <span v-if="s.busy.value" class="qr-spinner" />
              <span>{{ s.orderComplete.value ? '全部扫齐 · 完成出库' : `完成出库${s.outList.value.length ? ` (${s.outList.value.length})` : ''}` }}</span>
            </button>
          </div>
        </aside>
      </template>

      <!-- INBOUND -->
      <template v-else-if="s.mode.value === 'inb'">
        <section class="qr-panel">
          <div class="qr-panel-head">
            <div class="qr-panel-title">待贴标 / 待上架</div>
            <div class="qr-panel-meta">{{ s.inbPending.value.length }} 批</div>
          </div>
          <div class="qr-scroll">
            <div v-if="!s.inbPending.value.length" class="qr-empty"><b>暂无待上架货品</b>扫产品卡或点右侧产品打标</div>
            <div v-for="p in s.inbPending.value" :key="p.id" class="qr-row">
              <div class="qr-row-main">
                <div class="qr-row-name">{{ p.skuName }}</div>
                <div class="qr-row-code">{{ p.codes[0] }}{{ p.codes.length > 1 ? ` 等 ${p.codes.length} 张` : '' }}</div>
              </div>
              <span class="qr-qty-chip">{{ p.qty }}{{ p.unitLabel }}</span>
              <span class="qr-pill-tag gold">待上架</span>
            </div>
          </div>
        </section>

        <aside class="qr-panel qr-side-panel">
          <div class="qr-panel-head"><div class="qr-panel-title">打标与上架</div></div>
          <div class="qr-side-body">
            <div class="qr-place-pill" :class="{ set: Boolean(s.stickyPlace.value) }">
              <div>
                <div class="lbl">目标库位（扫新库位码即切换）</div>
                <div class="val">{{ s.stickyPlace.value ? s.stickyPlace.value.name : '未设置 · 请扫库位码' }}</div>
              </div>
              <span class="qr-pill-tag" :class="{ ok: Boolean(s.stickyPlace.value) }">{{ s.stickyPlace.value ? '已就绪' : '待扫' }}</span>
            </div>
            <button
              v-for="card in s.skuCards.value.slice(0, 8)"
              :key="card.code"
              v-permission="'inventory:print'"
              type="button"
              class="qr-sku-pick"
              @click="card.sku && s.openInboundPrintModal(card.sku)"
            >
              <span>
                <b style="font-size:14px">{{ card.sku?.display_name || card.code }}</b><br>
                <span class="qr-row-code">{{ card.sku?.is_lot ? '批次码 · 按克' : '单件码 · 按件' }}</span>
              </span>
              <span class="qr-pill-tag gold">打标</span>
            </button>
          </div>
          <div class="qr-panel-foot">
            <button
              v-permission="'inventory:write'"
              type="button"
              class="qr-cta"
              :class="{ success: Boolean(s.inbPending.value.length && s.stickyPlace.value) }"
              :disabled="!s.inbPending.value.length || !s.stickyPlace.value || s.offline.value || s.busy.value || !s.qrEnabled.value"
              @click="s.doInboundConfirm()"
            >
              <span v-if="s.busy.value" class="qr-spinner" />
              <span>{{ s.stickyPlace.value ? `已贴好 · 上架到 ${s.stickyPlace.value.name}` : '请先扫库位码上架' }}</span>
            </button>
          </div>
        </aside>
      </template>

      <!-- TRANSFER -->
      <template v-else-if="s.mode.value === 'tr'">
        <section class="qr-panel">
          <div class="qr-panel-head">
            <div class="qr-panel-title">待调库货品</div>
            <div class="qr-panel-meta">{{ s.trList.value.length }} 项</div>
          </div>
          <div class="qr-scroll">
            <div v-if="!s.trList.value.length" class="qr-empty"><b>直接扫要调库的货品</b>不用先扫原库位，系统自动读取当前位置</div>
            <div v-for="x in s.trList.value" :key="x.id" class="qr-row row-enter" :class="{ 'row-dup': s.dupCode.value === x.code }">
              <div class="qr-row-main">
                <div class="qr-row-name">{{ x.skuName }}</div>
                <div class="qr-row-code">{{ x.code }} · 原库位 {{ x.fromName }}</div>
              </div>
              <span class="qr-qty-chip">{{ x.qty }}{{ x.unitLabel }}</span>
              <button type="button" class="qr-row-del" aria-label="移除" @click="s.removeItem('tr', x.id)">✕</button>
            </div>
          </div>
        </section>

        <aside class="qr-panel qr-side-panel">
          <div class="qr-panel-head"><div class="qr-panel-title">调库路线</div></div>
          <div class="qr-side-body">
            <div class="qr-route-box">
              <div class="qr-route-node"><small>原库位（自动）</small><strong>{{ transferFromText }}</strong></div>
              <div class="qr-route-arrow">{{ s.trList.value.length ? `${s.trList.value.length} 项 →` : '→' }}</div>
              <div class="qr-route-node" :class="{ ready: Boolean(s.trTarget.value) }"><small>目标库位</small><strong>{{ s.trTarget.value?.name || '请扫库位码' }}</strong></div>
            </div>
          </div>
          <div class="qr-panel-foot">
            <button
              v-permission="'inventory:write'"
              type="button"
              class="qr-cta"
              :class="{ success: Boolean(s.trList.value.length && s.trTarget.value) }"
              :disabled="!s.trList.value.length || !s.trTarget.value || s.offline.value || s.busy.value"
              @click="s.auxModal.type = 'transfer'"
            >
              <span>{{ s.trTarget.value ? `确认调入 ${s.trTarget.value.name}` : '扫完货后，扫目标库位码' }}</span>
            </button>
          </div>
        </aside>
      </template>

      <!-- BLIND COUNT -->
      <template v-else>
        <section class="qr-panel">
          <div class="qr-panel-head">
            <div class="qr-panel-title">已盘清单（按产品汇总）</div>
            <div class="qr-panel-meta">{{ s.cntList.value.length }} 个标签</div>
          </div>
          <div class="qr-scroll">
            <div v-if="!countGroups.length" class="qr-empty"><b>盲盘模式</b>不显示账面数量，按实物逐码扫描</div>
            <div v-for="g in countGroups" :key="g.skuId" class="qr-row">
              <div class="qr-row-main">
                <div class="qr-row-name">{{ g.skuName }}</div>
                <div class="qr-row-code">{{ g.codes.slice(0, 3).join(' · ') }}{{ g.codes.length > 3 ? ` 等 ${g.codes.length} 码` : '' }}</div>
              </div>
              <span class="qr-qty-chip">{{ g.total }}{{ g.unitLabel }}</span>
              <button type="button" class="qr-row-del" aria-label="移除最近一条" @click="s.removeItem('cnt', g.latestId)">✕</button>
            </div>
          </div>
        </section>

        <aside class="qr-panel qr-side-panel">
          <div class="qr-panel-head">
            <div class="qr-panel-title">盘点范围</div>
            <span class="qr-pill-tag gold">盲盘中</span>
          </div>
          <div class="qr-side-body">
            <div class="qr-place-pill" :class="{ set: Boolean(s.cntPlace.value) }">
              <div>
                <div class="lbl">盘点库位</div>
                <div class="val">{{ s.cntPlace.value ? s.cntPlace.value.name : '请先扫库位码' }}</div>
              </div>
              <span class="qr-pill-tag" :class="{ ok: Boolean(s.cntPlace.value) }">{{ s.cntPlace.value ? '进行中' : '待扫' }}</span>
            </div>
          </div>
          <div class="qr-panel-foot">
            <button
              v-permission="'inventory:write'"
              type="button"
              class="qr-cta"
              :class="{ success: Boolean(s.cntPlace.value) }"
              :disabled="!s.cntPlace.value || s.offline.value || s.busy.value"
              @click="s.doSubmitCount()"
            >
              <span v-if="s.busy.value" class="qr-spinner" />
              <span>提交盲盘并核对差异</span>
            </button>
          </div>
        </aside>
      </template>
    </main>

    <!-- Undo Toast -->
    <div class="qr-toast-wrap" :class="{ show: s.toast.show }" role="status" aria-live="polite">
      <div class="qr-toast">
        <span>{{ s.toast.text }}</span>
        <button type="button" class="qr-toast-undo" @click="s.runUndo()">撤销</button>
        <div :key="s.toast.seq" class="qr-toast-timer" />
      </div>
    </div>

    <QrQtySheet :modal="s.qtyModal" :sound-on="s.soundOn.value" @close="s.closeQty()" />
    <QrAuxModals
      :aux-modal="s.auxModal"
      :in-stock-list="s.inStockForReprint.value"
      :tr-target="s.trTarget.value"
      :tr-count="s.trList.value.length"
      :out-count="s.outList.value.length"
      :busy="s.busy.value"
      @reprint="s.doReprint"
      @cancel-transfer="s.cancelTransferTarget()"
      @confirm-transfer="s.doTransferCommit()"
      @confirm-out="s.doOutboundCommit()"
      @confirm-clear-out="s.outList.value = []; s.auxModal.type = null"
    />
    <QrGateOverlay :gate="s.gate" />
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useQrScanner } from './composables/useQrScanner'
import QrQtySheet from './components/QrQtySheet.vue'
import QrAuxModals from './components/QrAuxModals.vue'
import QrGateOverlay from './components/QrGateOverlay.vue'

const TABS = [
  { key: 'out', label: '出库' },
  { key: 'inb', label: '入库' },
  { key: 'tr', label: '调库' },
  { key: 'cnt', label: '盘点' },
]

const router = useRouter()
const s = useQrScanner()
const segRef = ref(null)
const manualInputRef = ref(null)
const indicatorStyle = ref({})

function syncIndicator() {
  const seg = segRef.value
  if (!seg) return
  const active = seg.querySelector('.qr-seg-btn.on')
  if (!active) return
  indicatorStyle.value = {
    transform: `translate3d(${active.offsetLeft}px, 0, 0) scaleX(${active.offsetWidth / 100})`,
  }
}

watch(() => s.mode.value, () => nextTick(syncIndicator))
onMounted(() => {
  nextTick(syncIndicator)
  window.addEventListener('resize', syncIndicator)
})
onBeforeUnmount(() => window.removeEventListener('resize', syncIndicator))

function toggleManual() {
  s.manualOpen.value = !s.manualOpen.value
  if (s.manualOpen.value) nextTick(() => manualInputRef.value?.focus())
}

function submitManual() {
  const val = s.manualCode.value
  s.manualCode.value = ''
  s.handleScan(val)
}

// Keep the last notice text while the bar collapses so it does not go blank mid-animation.
const lastPrintNotice = ref(null)
const printNotice = computed(() => s.prints.problemNotice.value)
watch(printNotice, notice => { if (notice) lastPrintNotice.value = notice })
const printRetrying = computed(() => s.prints.retrying.value.size > 0)

function explainPrinter() {
  const info = s.prints.printerInfo.value
  s.prints.refreshPrinter()
  s.setHero(info.tone === 'ok' ? 'ok' : 'warn', info.short, info.detail, null)
}

// Feedback stays in the print bar: re-queued batches leave it, refusals show their reason there,
// and the scan banner the person is working with is never overwritten.
async function retryPrintProblems() {
  await s.prints.retryAll()
}

function dismissPrintProblems() {
  s.prints.dismissAll()
}

const transferFromText = computed(() => {
  if (!s.trList.value.length) return '自动识别'
  return [...new Set(s.trList.value.map(x => x.fromName))].join(' / ')
})

const countGroups = computed(() => {
  const map = new Map()
  for (const item of s.cntList.value) {
    if (!map.has(item.skuId)) {
      map.set(item.skuId, { skuId: item.skuId, skuName: item.skuName, unitLabel: item.unitLabel, total: 0, codes: [], latestId: item.id })
    }
    const g = map.get(item.skuId)
    g.total += item.qty
    g.codes.push(item.code)
  }
  return [...map.values()]
})
</script>

<style src="./styles/qr-scanner.css"></style>
