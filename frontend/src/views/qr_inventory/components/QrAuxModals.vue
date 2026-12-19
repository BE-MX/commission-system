<!--
<template>
  <div v-if="auxModal.type" class="qr-modal-backdrop" role="dialog" aria-modal="true" @click.self="close">
    <div class="qr-modal-sheet">

-->
<!-- 查码 --><!--
      <template v-if="auxModal.type === 'query'">
        <h2 class="qr-modal-title">查码</h2>
        <p class="qr-modal-sub">直接用扫码枪扫任意标签查看详情，不会打断当前清单。</p>
        <div v-if="!auxModal.payload" class="qr-empty">等待扫码…</div>
        <div v-else-if="!auxModal.payload.ok" class="qr-inline-err">{{ auxModal.payload.error }}</div>
        <div v-else class="qr-prog-card">
          <div class="qr-prog-top">
            <span class="qr-prog-name">
              {{ auxModal.payload.data.label?.sku?.display_name || auxModal.payload.data.label?.place_name || auxModal.payload.data.code }}
            </span>
            <span class="qr-pill-tag ok">{{ statusLabel(auxModal.payload.data.label?.status || auxModal.payload.data.box?.status) }}</span>
          </div>
          <div class="qr-row-code">{{ auxModal.payload.data.code }}</div>
          <div v-if="auxModal.payload.data.label" class="qr-modal-sub" style="margin:8px 0 0">
            库位：<b>{{ auxModal.payload.data.label.place_name || '—' }}</b>
            · 数量：<b>{{ auxModal.payload.data.label.unit_qty }}{{ auxModal.payload.data.label.sku?.unit_label || '件' }}</b>
          </div>
          <div v-if="auxModal.payload.data.label?.replaced_by_code" class="qr-inline-err" style="margin:8px 0 0">
            已由新码 {{ auxModal.payload.data.label.replaced_by_code }} 替换
          </div>
        </div>
        <div class="qr-modal-actions" style="grid-template-columns:1fr">
          <button type="button" class="btn-cancel" @click="close">完成并回到工作台</button>
        </div>
      </template>


-->
<!-- 补打换码 --><!--
      <template v-else-if="auxModal.type === 'reprint'">
        <h2 class="qr-modal-title">补打标签（换新废旧）</h2>
        <p class="qr-modal-sub">旧标破损扫不出时，可直接点选在库标签换新码：</p>
        <div class="qr-scroll" style="max-height:150px;border:1px solid var(--qr-border);border-radius:12px;margin-bottom:12px">
          <div v-if="!inStockList.length" class="qr-empty" style="padding:16px">暂无可补打的在库标签</div>
          <button
            v-for="item in inStockList"
            :key="item.code"
            type="button"
            class="qr-sku-pick"
            style="border:none;border-bottom:1px solid var(--qr-border);border-radius:0"
            @click="auxModal.payload.selectedCode = item.code"
          >
            <span>
              <b style="font-size:13px">{{ item.sku?.display_name || item.code }}</b><br>
              <span class="qr-row-code">{{ item.code }} · {{ item.place_name || '未分配' }}</span>
            </span>
            <span v-if="auxModal.payload?.selectedCode === item.code" class="qr-pill-tag gold">已选</span>
          </button>
        </div>
        <div class="qr-chips">
          <button
            v-for="r in ['破损', '脱落', '字迹不清', '其他']"
            :key="r"
            type="button"
            class="qr-chip-btn"
            :class="{ on: auxModal.payload?.reason === r }"
            @click="auxModal.payload.reason = r"
          >{{ r }}</button>
        </div>
        <div class="qr-modal-actions">
          <button type="button" class="btn-cancel" @click="close">取消</button>
          <button
            type="button"
            class="btn-danger"
            :disabled="!auxModal.payload?.selectedCode || busy"
            @click="$emit('reprint', auxModal.payload.selectedCode, auxModal.payload.reason)"
          >
            <span v-if="busy" class="qr-spinner" />
            <span>作废旧码并打印新码</span>
          </button>
        </div>
      </template>


-->
<!-- 确认调库 --><!--
      <template v-else-if="auxModal.type === 'transfer'">
        <h2 class="qr-modal-title">确认调库到 {{ trTarget?.name }}？</h2>
        <p class="qr-modal-sub">共 {{ trCount }} 项。点击取消会保留全部已扫货品，可重新扫目标库位。</p>
        <div class="qr-modal-actions">
          <button type="button" class="btn-cancel" @click="$emit('cancel-transfer')">取消（保留清单）</button>
          <button type="button" class="btn-ok" :disabled="busy" @click="$emit('confirm-transfer')">
            <span v-if="busy" class="qr-spinner" />
            <span>确认调库</span>
          </button>
        </div>
      </template>


-->
<!-- 少货提前出库 --><!--
      <template v-else-if="auxModal.type === 'shortOut'">
        <h2 class="qr-modal-title">还有 {{ auxModal.payload?.length || 0 }} 项未扫齐</h2>
        <p class="qr-modal-sub">未扫够部分会保留在订单中，等待下次继续发货：</p>
        <div style="margin-bottom:8px">
          <div v-for="l in auxModal.payload" :key="l.sku_id" class="qr-row" style="padding:10px 0">
            <div class="qr-row-main"><div class="qr-row-name">{{ l.sku?.display_name || l.sku_id }}</div></div>
            <span class="qr-pill-tag warn">差 {{ l.need - l.have }}{{ l.sku?.unit_label || '件' }}</span>
          </div>
        </div>
        <div class="qr-modal-actions">
          <button type="button" class="btn-cancel" :disabled="busy" @click="$emit('confirm-out')">仍按部分出库</button>
          <button type="button" class="btn-primary" @click="close">返回继续扫</button>
        </div>
      </template>


-->
<!-- 清空出库确认 --><!--
      <template v-else-if="auxModal.type === 'clearOut'">
        <h2 class="qr-modal-title">清空本次已扫的 {{ outCount }} 项？</h2>
        <p class="qr-modal-sub">清空后需重新扫码；不会影响已过账库存。</p>
        <div class="qr-modal-actions">
          <button type="button" class="btn-cancel" @click="close">取消</button>
          <button type="button" class="btn-danger" @click="$emit('confirm-clear-out')">确认清空</button>
        </div>
      </template>


-->
<!-- 盲盘结果 --><!--
      <template v-else-if="auxModal.type === 'countResult'">
        <h2 class="qr-modal-title">盲盘结果 · {{ auxModal.payload?.place_name }}</h2>
        <p class="qr-modal-sub">
          {{ auxModal.payload?.variance_count ? '发现差异，已生成调整申请，待主管审批过账。' : '实盘与账面完全一致，已归档。' }}
        </p>
        <div v-if="auxModal.payload?.diffs?.length" class="qr-scroll" style="max-height:220px">
          <div v-for="d in auxModal.payload.diffs" :key="d.code" class="qr-row" style="padding:8px 0">
            <div class="qr-row-main">
              <div class="qr-row-name">{{ d.sku_name }}</div>
              <div class="qr-row-code">{{ d.code }} · 实盘 {{ d.actual }} / 账面 {{ d.expected }}</div>
            </div>
            <span class="qr-pill-tag bad">{{ d.type === 'missing' ? '盘亏' : d.type === 'unexpected' ? '盘盈/串位' : '克差' }}</span>
          </div>
        </div>
        <div class="qr-modal-actions" style="grid-template-columns:1fr">
          <button type="button" class="btn-ok" @click="close">完成</button>
        </div>
      </template>
    </div>
  </div>
</template>
-->

<script setup>

// const props = defineProps({
//   auxModal: { type: Object, required: true },
//   inStockList: { type: Array, default: () => [] },
//   trTarget: { type: Object, default: null },
//   trCount: { type: Number, default: 0 },
//   outCount: { type: Number, default: 0 },
//   busy: { type: Boolean, default: false },
// })
// defineEmits(['reprint', 'cancel-transfer', 'confirm-transfer', 'confirm-out', 'confirm-clear-out'])

// function close() {
//   props.auxModal.type = null
// }

// function statusLabel(st) {
//   return {
//     in_stock: '在库',
//     printed: '待上架',
//     shipped: '已出库',
//     consumed: '已用尽',
//     replaced: '已作废',
//     voided: '已核销',
//     active: '启用中',
//     pending_exit: '待出门',
//     exited: '已放行',
//   }[st] || st || '—'
// }
</script>
