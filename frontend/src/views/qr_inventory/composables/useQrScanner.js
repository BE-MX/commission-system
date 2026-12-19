// Retired label workflow. The scanner now uses LOT operations.
// import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
// import {
//   gateVerify,
//   getLabels,
//   getQrStatus,
//   getSkuCards,
//   inboundConfirm,
//   inboundPrint,
//   outboundCommit,
//   reprintReplace,
//   resolveQrCode,
//   submitBlindCount,
//   transferCommit,
// } from '@/api/qrInventory'
// import { playScanTone } from './useQrAudio'
// import { usePrintJobs } from './usePrintJobs'
// import { printProblemCopy, queuedCopy } from './printJobCopy.js'

// const THEME_KEY = 'ark_qr_scanner_theme'
// const SOUND_KEY = 'ark_qr_scanner_sound'
// const DRAFT_PREFIX = 'ark_qr_scanner_draft_v1_'

// function makeKey(prefix) {
//   return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
// }

// export function useQrScanner() {
//   const mode = ref('out') // 'out' | 'inb' | 'tr' | 'cnt'
//   const theme = ref(localStorage.getItem(THEME_KEY) || (window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
//   const soundOn = ref(localStorage.getItem(SOUND_KEY) !== '0')
//   const offline = ref(typeof navigator !== 'undefined' ? !navigator.onLine : false)
//   const netRecovered = ref(false)
//   const manualOpen = ref(false)
//   const manualCode = ref('')
//   const busy = ref(false)

//   const qrEnabled = ref(true)
//   const statusMessage = ref('')
//   const warehouses = ref([])
//   const warehouseId = ref(null)
//   const skuCards = ref([])
//   const inStockForReprint = ref([])

//   const stickyPlace = ref(null) // { id, code, name, warehouseId }
//   const activeOrder = ref(null) // { invoice_no, commerce_status, lines: [{ sku_id, sku, need }] }

//   const outList = ref([])       // { id, code, skuId, skuName, unitLabel, isLot, qty, maxQty, flag }
//   const inbPending = ref([])    // { id, codes, skuId, skuName, unitLabel, qty, isLot }
//   const trList = ref([])        // { id, code, skuId, skuName, unitLabel, qty, fromName, fromPlaceId, isLot }
//   const trTarget = ref(null)    // { id, code, name, warehouseId }
//   const cntPlace = ref(null)    // { id, code, name, warehouseId }
//   const cntList = ref([])       // { id, code, skuId, skuName, unitLabel, qty }

//   // Stable per-draft idempotency keys: reused on retry until draft commits or mutates
//   const draftKeys = reactive({
//     out: makeKey('qr-out'),
//     inb: makeKey('qr-inb'),
//     tr: makeKey('qr-tr'),
//   })

//   const hero = reactive({ type: 'idle', title: '直接扫标签开始出库', sub: '无需点击输入框，扫码枪即扫即记', seq: 0 })
//   const dupCode = ref('')
//   const toast = reactive({ show: false, text: '', seq: 0 })
//   const qtyModal = reactive({ open: false, title: '', sub: '', unit: 'g', max: null, initial: '', presets: [], confirmText: '确认', onConfirm: null })
//   const auxModal = reactive({ type: null, payload: null })
//   const gate = reactive({ open: false, state: 'idle', title: '请扫出库单箱码', detail: '正常发货只扫箱码一次放行；异常抽检可扫单件标签' })

//   let uid = 1
//   let lastScanCode = ''
//   let lastScanAt = 0
//   let undoFn = null
//   let toastTimer = null
//   let netTimer = null
//   let scanBuf = ''
//   let scanTimer = null

//   function saveDraftToLocal() {
//     if (!warehouseId.value) return
//     try {
//       const payload = {
//         stickyPlace: stickyPlace.value,
//         activeOrder: activeOrder.value,
//         outList: outList.value,
//         trList: trList.value,
//         trTarget: trTarget.value,
//         cntPlace: cntPlace.value,
//         cntList: cntList.value,
//         draftKeys: { ...draftKeys },
//       }
//       localStorage.setItem(DRAFT_PREFIX + warehouseId.value, JSON.stringify(payload))
//     } catch {
//       // 存储受限时静默忽略
//     }
//   }

//   function loadDraftFromLocal(whId) {
//     stickyPlace.value = null
//     activeOrder.value = null
//     outList.value = []
//     trList.value = []
//     trTarget.value = null
//     cntPlace.value = null
//     cntList.value = []
//     draftKeys.out = makeKey('qr-out')
//     draftKeys.inb = makeKey('qr-inb')
//     draftKeys.tr = makeKey('qr-tr')
//     if (!whId) return
//     try {
//       const raw = localStorage.getItem(DRAFT_PREFIX + whId)
//       if (!raw) return
//       const saved = JSON.parse(raw)
//       stickyPlace.value = saved.stickyPlace || null
//       activeOrder.value = saved.activeOrder || null
//       outList.value = Array.isArray(saved.outList) ? saved.outList : []
//       trList.value = Array.isArray(saved.trList) ? saved.trList : []
//       trTarget.value = saved.trTarget || null
//       cntPlace.value = saved.cntPlace || null
//       cntList.value = Array.isArray(saved.cntList) ? saved.cntList : []
//       if (saved.draftKeys?.out) draftKeys.out = saved.draftKeys.out
//       if (saved.draftKeys?.inb) draftKeys.inb = saved.draftKeys.inb
//       if (saved.draftKeys?.tr) draftKeys.tr = saved.draftKeys.tr
//       const maxId = Math.max(0, ...outList.value.map(x => x.id || 0), ...trList.value.map(x => x.id || 0), ...cntList.value.map(x => x.id || 0))
//       uid = maxId + 1
//     } catch {
//       // 忽略损坏的本地草稿
//     }
//   }

//   watch([stickyPlace, activeOrder, outList, trList, trTarget, cntPlace, cntList], saveDraftToLocal, { deep: true })
//   watch(outList, () => { draftKeys.out = makeKey('qr-out') }, { deep: true })
//   watch(inbPending, () => { draftKeys.inb = makeKey('qr-inb') }, { deep: true })
//   watch([trList, trTarget], () => { draftKeys.tr = makeKey('qr-tr') }, { deep: true })

//   const draftCounts = computed(() => ({
//     out: outList.value.length,
//     inb: inbPending.value.length,
//     tr: trList.value.length,
//     cnt: cntList.value.length,
//   }))

//   function scannedOutQty(skuId) {
//     return outList.value.filter(x => x.skuId === skuId).reduce((sum, x) => sum + x.qty, 0)
//   }

//   function orderNeed(skuId) {
//     const line = activeOrder.value?.lines?.find(l => l.sku_id === skuId)
//     return line ? line.need : 0
//   }

//   const orderComplete = computed(() =>
//     Boolean(activeOrder.value?.lines?.length) && activeOrder.value.lines.every(l => scannedOutQty(l.sku_id) >= l.need),
//   )

//   function setHero(type, title, sub = '', toneOverride) {
//     hero.type = type
//     hero.title = title
//     hero.sub = sub
//     hero.seq += 1
//     const tone = toneOverride !== undefined ? toneOverride : ({ ok: 'ok', warn: 'dup', bad: 'err', idle: null }[type])
//     if (tone) playScanTone(tone, soundOn.value)
//   }

//   // Label printing goes straight to the warehouse printer; only touch the hero banner if the
//   // person has not done anything since, otherwise the problem bar below the top bar carries it.
//   const prints = usePrintJobs({ warehouseId, onSettled: onPrintSettled })

//   function onPrintSettled(entry) {
//     const job = entry.job
//     if (entry.heroSeq == null || entry.heroSeq !== hero.seq) {
//       if (job.status !== 'printed') playScanTone('err', soundOn.value)
//       return
//     }
//     if (job.status === 'printed') {
//       setHero('ok', `${job.label_count} 张标签已交给打印机`, entry.followup || hero.sub, null)
//     } else if (job.status === 'uncertain') {
//       setHero('warn', `${job.label_count} 张标签不确定打出了没有`, '看一眼打印机，再在上方提示条里选择')
//     } else {
//       const copy = printProblemCopy([job])
//       setHero('bad', copy.text, copy.hint)
//     }
//     // Still this batch's banner: a later change (e.g. a late success) may update it again.
//     prints.rebindHero(job.id, hero.seq)
//   }

//   function announcePrint(job, what, followup) {
//     const copy = queuedCopy(what, prints.printer.value.state)
//     const sub = [copy.hint, followup].filter(Boolean).join(' · ')
//     setHero(copy.type, copy.title, sub)
//     prints.track(job, { heroSeq: hero.seq, followup })
//   }

//   function triggerDupHighlight(code) {
//     dupCode.value = ''
//     requestAnimationFrame(() => { dupCode.value = code })
//   }

//   function showUndo(text, onUndo) {
//     undoFn = onUndo
//     toast.text = text
//     toast.seq += 1
//     toast.show = true
//     clearTimeout(toastTimer)
//     toastTimer = setTimeout(() => { toast.show = false; undoFn = null }, 5000)
//   }

//   function runUndo() {
//     clearTimeout(toastTimer)
//     toast.show = false
//     const fn = undoFn
//     undoFn = null
//     if (fn) fn()
//   }

//   function setMode(next, silent = false) {
//     mode.value = next
//     if (!silent) {
//       const copy = {
//         out: ['直接扫标签开始出库', activeOrder.value ? `订单 ${activeOrder.value.invoice_no}` : '单件即扫即记，批次自动预填缺口'],
//         inb: ['扫产品卡打标，贴好后一键上架', inbPending.value.length ? `当前有 ${inbPending.value.length} 批待上架` : '也可点右侧产品直接打标'],
//         tr: ['扫要调库的货品，再扫目标库位', '无需先扫原库位，系统自动识别'],
//         cnt: [cntPlace.value ? `盘点中：${cntPlace.value.name}` : '请先扫库位码开始盲盘', '盲盘不显示账面数量，逐码扫完提交'],
//       }[next]
//       setHero('idle', copy[0], copy[1], null)
//     }
//   }

//   function toggleTheme() {
//     theme.value = theme.value === 'dark' ? 'light' : 'dark'
//     localStorage.setItem(THEME_KEY, theme.value)
//   }

//   function toggleSound() {
//     soundOn.value = !soundOn.value
//     localStorage.setItem(SOUND_KEY, soundOn.value ? '1' : '0')
//     if (soundOn.value) playScanTone('ok', true)
//   }

//   async function bootstrap() {
//     try {
//       const res = await getQrStatus()
//       const data = res.data || {}
//       qrEnabled.value = Boolean(data.enabled)
//       statusMessage.value = data.message || ''
//       warehouses.value = data.warehouses || []
//       if (!warehouseId.value && warehouses.value.length) {
//         warehouseId.value = warehouses.value[0].id
//       }
//       loadDraftFromLocal(warehouseId.value)
//       await refreshWorkspaceRefs()
//     } catch (err) {
//       setHero('bad', '初始化扫码仓失败', err?.response?.data?.detail || err?.message || '请检查网络连接')
//     }
//   }

//   async function onWarehouseChange() {
//     loadDraftFromLocal(warehouseId.value)
//     await refreshWorkspaceRefs()
//     const wh = warehouses.value.find(w => w.id === warehouseId.value)
//     setHero('idle', `已切换至 ${wh?.name || '仓库'}`, '已加载该仓库草稿与待上架清单', null)
//   }

//   async function refreshWorkspaceRefs() {
//     const wh = warehouseId.value
//     if (!wh) return
//     try {
//       const [cardsRes, printedRes] = await Promise.all([
//         getSkuCards({ warehouse_id: wh }),
//         getLabels({ warehouse_id: wh, status: 'printed', limit: 200 }),
//       ])
//       // A slower response for a previously selected warehouse must not fill this one.
//       if (wh !== warehouseId.value) return
//       skuCards.value = cardsRes.data || []
//       const printed = printedRes.data || []
//       const grouped = new Map()
//       for (const lbl of printed) {
//         const key = `${lbl.print_job_id || lbl.id}:${lbl.sku_id}`
//         if (!grouped.has(key)) {
//           grouped.set(key, {
//             id: uid++,
//             codes: [],
//             skuId: lbl.sku_id,
//             skuName: lbl.sku?.display_name || `SKU #${lbl.sku_id}`,
//             unitLabel: lbl.sku?.unit_label || '件',
//             qty: 0,
//             isLot: lbl.kind === 'lot',
//           })
//         }
//         const entry = grouped.get(key)
//         entry.codes.push(lbl.code)
//         entry.qty += lbl.unit_qty
//       }
//       inbPending.value = [...grouped.values()]
//     } catch {
//       // 辅助引用刷新失败不阻断扫码主工作流
//     }
//   }

//   function openQty(opts) {
//     Object.assign(qtyModal, {
//       open: true,
//       title: opts.title,
//       sub: opts.sub || '',
//       unit: opts.unit || 'g',
//       max: opts.max ?? null,
//       initial: opts.initial ?? '',
//       presets: opts.presets || [],
//       confirmText: opts.confirmText || '确认',
//       onConfirm: opts.onConfirm,
//     })
//   }

//   function closeQty() {
//     qtyModal.open = false
//     qtyModal.onConfirm = null
//   }

//   async function handleScan(raw) {
//     const code = String(raw || '').trim().toUpperCase()
//     if (!code) return

//     if (auxModal.type === 'query') {
//       await queryResolve(code)
//       return
//     }
//     if (gate.open) {
//       await handleGateScan(code)
//       return
//     }

//     const now = Date.now()
//     if (code === lastScanCode && now - lastScanAt < 1500) {
//       setHero('warn', '刚刚已扫过，未重复计数', code)
//       triggerDupHighlight(code)
//       return
//     }
//     lastScanCode = code
//     lastScanAt = now

//     try {
//       const res = await resolveQrCode(code)
//       const data = res.data
//       if (data.kind === 'order') {
//         activeOrder.value = data.order
//         setMode('out', true)
//         setHero('ok', `已载入订单 ${data.order.invoice_no}`, '直接扫货品开始拣货')
//         return
//       }
//       if (data.kind === 'box') {
//         await verifyBoxInPlace(code)
//         return
//       }

//       const lbl = data.label
//       if (lbl.status === 'replaced') {
//         setHero('bad', '旧标签已作废', `已由 ${lbl.replaced_by_code || '新码'} 替换，请撕下旧标改扫新标`)
//         return
//       }
//       if (lbl.kind === 'sku') {
//         if (mode.value !== 'inb') setMode('inb', true)
//         openInboundPrintModal(lbl.sku)
//         return
//       }
//       if (lbl.kind === 'place') {
//         await handlePlaceScan(lbl)
//         return
//       }
//       if (lbl.kind === 'unit' || lbl.kind === 'lot') {
//         handleGoodsScan(lbl)
//       }
//     } catch (err) {
//       setHero('bad', err?.response?.data?.detail || err?.message || '扫码识别失败', code)
//     }
//   }

//   async function verifyBoxInPlace(code) {
//     try {
//       const res = await gateVerify(code)
//       const result = res.data
//       if (result.passed) {
//         setHero('ok', result.title, `${result.detail}（当前清单不受打断）`, 'done')
//       } else {
//         setHero('bad', result.title, result.detail, 'alarm')
//       }
//     } catch (err) {
//       setHero('bad', '门禁核验失败', err?.response?.data?.detail || err?.message || '', 'alarm')
//     }
//   }

//   async function handlePlaceScan(lbl) {
//     const placeObj = { id: lbl.id, code: lbl.code, name: lbl.place_name || lbl.code, warehouseId: lbl.warehouse_id }
//     if (mode.value === 'inb') {
//       if (warehouseId.value && lbl.warehouse_id !== warehouseId.value) {
//         setHero('bad', '该库位不属于当前所选仓库', `请切换仓库后再扫 ${placeObj.name}`)
//         return
//       }
//       stickyPlace.value = placeObj
//       if (inbPending.value.length) {
//         await doInboundConfirm(placeObj)
//       } else {
//         setHero('ok', `上架库位已设为 ${placeObj.name}`, '扫产品卡打标后可直接一键上架')
//       }
//       return
//     }
//     if (mode.value === 'tr') {
//       if (!trList.value.length) {
//         setHero('warn', '先扫要调库的货品', `系统会自动识别原库位，再扫 ${placeObj.name} 完成调库`)
//         return
//       }
//       if (trList.value.some(x => x.fromPlaceId === placeObj.id)) {
//         setHero('warn', `清单中有货品已在 ${placeObj.name}`, '请移除该货品或扫其他目标库位')
//         return
//       }
//       trTarget.value = placeObj
//       auxModal.type = 'transfer'
//       return
//     }
//     if (mode.value === 'cnt') {
//       cntPlace.value = placeObj
//       cntList.value = []
//       setHero('ok', `开始盲盘：${placeObj.name}`, '不显示账面数量，逐码扫描货品')
//       return
//     }
//     if (!warehouseId.value || lbl.warehouse_id === warehouseId.value) {
//       stickyPlace.value = placeObj
//     }
//     setHero('idle', `已记住库位 ${placeObj.name}`, '出库无需库位，可继续扫货品标签', 'ok')
//   }

//   function handleGoodsScan(lbl) {
//     if (mode.value === 'out') return addOutboundLabel(lbl)
//     if (mode.value === 'tr') return addTransferLabel(lbl)
//     if (mode.value === 'cnt') return addCountLabel(lbl)
//     setHero('warn', '入库请扫产品卡打标', '当前在「入库」；如需出库请切换到「出库」')
//   }

//   function addOutboundLabel(lbl) {
//     if (warehouseId.value && lbl.warehouse_id !== warehouseId.value) {
//       return setHero('bad', '标签不属于当前出库仓库', `${lbl.code} 所在仓库与顶部选择不一致`)
//     }
//     if (lbl.status === 'shipped') return setHero('bad', '此标签已出库', '不可重复出库，请核对实物')
//     if (lbl.status !== 'in_stock') return setHero('bad', '标签当前不可出库', `状态：${lbl.status}`)

//     const existing = outList.value.find(x => x.code === lbl.code)
//     if (lbl.kind === 'unit') {
//       if (existing) {
//         setHero('warn', '已在本次清单中，未重复计数', lbl.code)
//         triggerDupHighlight(lbl.code)
//         return
//       }
//       const flag = Boolean(activeOrder.value) && orderNeed(lbl.sku_id) === 0
//       outList.value.unshift({
//         id: uid++,
//         code: lbl.code,
//         skuId: lbl.sku_id,
//         skuName: lbl.sku?.display_name || `SKU #${lbl.sku_id}`,
//         unitLabel: lbl.sku?.unit_label || '件',
//         isLot: false,
//         qty: 1,
//         maxQty: 1,
//         flag,
//       })
//       const need = orderNeed(lbl.sku_id)
//       const have = scannedOutQty(lbl.sku_id)
//       if (flag) setHero('warn', `不在当前订单 · ${lbl.sku?.display_name}`, '已标橙加入；误扫可点行尾移除')
//       else if (orderComplete.value) setHero('ok', `全部扫齐 · ${lbl.sku?.display_name}`, `订单 ${activeOrder.value.invoice_no} 已备齐`, 'done')
//       else setHero('ok', lbl.sku?.display_name || lbl.code, need > 0 ? `已扫 ${have}/${need} 件 · 继续扫` : `已加入清单（共 ${outList.value.length} 条）`)
//       return
//     }

//     openOutLotModal(lbl, existing)
//   }

//   function openOutLotModal(lbl, existing = null) {
//     const skuId = lbl.sku_id ?? existing?.skuId
//     const maxQty = lbl.unit_qty ?? existing?.maxQty ?? 5000
//     const skuName = lbl.sku?.display_name ?? existing?.skuName ?? `SKU #${skuId}`
//     const need = orderNeed(skuId)
//     const already = scannedOutQty(skuId) - (existing ? existing.qty : 0)
//     const gap = need > 0 ? Math.max(0, need - already) : 0
//     const initial = existing ? existing.qty : (gap > 0 ? Math.min(gap, maxQty) : Math.min(20, maxQty))

//     const presets = []
//     if (gap > 0 && gap <= maxQty) presets.push({ label: `缺口 ${gap}g`, val: gap })
//     for (const v of [10, 20, 40, 50]) {
//       if (v <= maxQty && v !== gap) presets.push({ label: `${v}g`, val: v })
//     }

//     openQty({
//       title: existing ? '修改出库克数' : '批次出库克数',
//       sub: `${skuName} · 批次剩余 ${maxQty}g${gap > 0 ? ` · 本单还差 ${gap}g` : ''}`,
//       unit: 'g',
//       max: maxQty,
//       initial,
//       presets: presets.slice(0, 4),
//       confirmText: existing ? '更新克数' : '确认加入',
//       onConfirm: v => {
//         if (existing) {
//           existing.qty = v
//           setHero('ok', `已更新为 ${v}g · ${skuName}`, need > 0 ? `本品已扫 ${scannedOutQty(skuId)}/${need}g` : '')
//         } else {
//           outList.value.unshift({
//             id: uid++,
//             code: lbl.code,
//             skuId,
//             skuName,
//             unitLabel: 'g',
//             isLot: true,
//             qty: v,
//             maxQty,
//             flag: Boolean(activeOrder.value) && need === 0,
//           })
//           setHero('ok', `${skuName} · ${v}g`, orderComplete.value ? '订单已全部扫齐' : '已加入出库清单', orderComplete.value ? 'done' : 'ok')
//         }
//       },
//     })
//   }

//   function removeItem(listType, id) {
//     const targetRef = listType === 'out' ? outList : listType === 'tr' ? trList : cntList
//     const idx = targetRef.value.findIndex(x => x.id === id)
//     if (idx < 0) return
//     const [removed] = targetRef.value.splice(idx, 1)
//     showUndo(`已移除 ${removed.skuName} (${removed.qty}${removed.unitLabel})`, () => {
//       targetRef.value.splice(Math.min(idx, targetRef.value.length), 0, removed)
//       triggerDupHighlight(removed.code)
//       setHero('idle', `已撤销移除 · ${removed.skuName}`, '已恢复到原位置', 'ok')
//     })
//   }

//   function requestOutboundCommit() {
//     if (offline.value) return setHero('bad', '网络已断开，暂不可提交', '清单已保存在本机，恢复后提交')
//     if (!outList.value.length) return
//     const shorts = (activeOrder.value?.lines || [])
//       .map(l => ({ ...l, have: scannedOutQty(l.sku_id) }))
//       .filter(l => l.have < l.need)
//     if (shorts.length) {
//       auxModal.type = 'shortOut'
//       auxModal.payload = shorts
//       return
//     }
//     doOutboundCommit()
//   }

//   async function doOutboundCommit() {
//     if (busy.value || !warehouseId.value) return
//     busy.value = true
//     const currentOrderNo = activeOrder.value?.invoice_no || null
//     try {
//       const res = await outboundCommit({
//         warehouse_id: warehouseId.value,
//         order_ref: currentOrderNo,
//         items: outList.value.map(x => ({ code: x.code, quantity: x.qty })),
//         idempotency_key: draftKeys.out,
//       })
//       const data = res.data
//       outList.value = []
//       draftKeys.out = makeKey('qr-out')
//       auxModal.type = null
//       // 刷新当前订单剩余待拣行，避免界面残留旧数量
//       if (currentOrderNo) {
//         try {
//           const orderRes = await resolveQrCode(`O-${currentOrderNo}`)
//           activeOrder.value = orderRes.data?.order?.lines?.length ? orderRes.data.order : null
//         } catch {
//           activeOrder.value = null
//         }
//       }
//       setHero('ok', `出库完成 · 箱码 ${data.box.code}`, `出库单 #${data.document_id} 已过账，门口扫箱码即可放行`, 'done')
//     } catch (err) {
//       setHero('bad', '出库提交失败', err?.response?.data?.detail || err?.message || '')
//     } finally {
//       busy.value = false
//     }
//   }

//   function openInboundPrintModal(skuMeta) {
//     const isLot = Boolean(skuMeta.is_lot)
//     openQty({
//       title: isLot ? '入库 · 新批次克数' : '入库 · 打印标签件数',
//       sub: `${skuMeta.display_name} · ${isLot ? '打印 1 张批次码' : '每件打印 1 张单件码'}`,
//       unit: skuMeta.unit_label || (isLot ? 'g' : '件'),
//       max: isLot ? 50000 : 500,
//       initial: isLot ? 100 : 3,
//       presets: (isLot ? [50, 100, 200, 500] : [1, 3, 5, 10]).map(v => ({ label: `${v}${skuMeta.unit_label || (isLot ? 'g' : '件')}`, val: v })),
//       confirmText: '打印标签',
//       onConfirm: async v => {
//         if (busy.value || !warehouseId.value) return
//         busy.value = true
//         try {
//           const wh = warehouseId.value
//           const res = await inboundPrint({ warehouse_id: wh, sku_id: skuMeta.sku_id, quantity: v })
//           // Switched warehouse meanwhile: the labels stay pending in their own warehouse and reload there.
//           if (wh !== warehouseId.value) return
//           const labels = res.data.labels || []
//           inbPending.value.unshift({
//             id: uid++,
//             codes: labels.map(l => l.code),
//             skuId: skuMeta.sku_id,
//             skuName: skuMeta.display_name,
//             unitLabel: skuMeta.unit_label || (isLot ? 'g' : '件'),
//             qty: v,
//             isLot,
//           })
//           announcePrint(res.data.print_job, `${labels.length} 张标签`, stickyPlace.value ? `贴好后点「上架到 ${stickyPlace.value.name}」或扫新库位码` : '贴好后扫库位码确认上架')
//         } catch (err) {
//           setHero('bad', '打标失败', err?.response?.data?.detail || err?.message || '')
//         } finally {
//           busy.value = false
//         }
//       },
//     })
//   }

//   async function doInboundConfirm(placeOverride = null) {
//     if (offline.value) return setHero('bad', '网络已断开，暂不可上架', '')
//     const place = placeOverride || stickyPlace.value
//     if (!place || !inbPending.value.length || busy.value) return
//     busy.value = true
//     try {
//       const codes = inbPending.value.flatMap(p => p.codes)
//       const res = await inboundConfirm({
//         warehouse_id: warehouseId.value,
//         place_code: place.code,
//         label_codes: codes,
//         idempotency_key: draftKeys.inb,
//       })
//       inbPending.value = []
//       draftKeys.inb = makeKey('qr-inb')
//       setHero('ok', `已上架到 ${place.name}`, `${res.data.confirmed_count} 张标签已入账（单据 #${res.data.document_id}）`, 'done')
//     } catch (err) {
//       setHero('bad', '上架入库失败', err?.response?.data?.detail || err?.message || '')
//     } finally {
//       busy.value = false
//     }
//   }

//   function addTransferLabel(lbl) {
//     if (lbl.status !== 'in_stock') return setHero('bad', '标签不在库，不可调库', lbl.status)
//     if (trList.value.some(x => x.code === lbl.code)) {
//       setHero('warn', '已在调库清单中', lbl.code)
//       triggerDupHighlight(lbl.code)
//       return
//     }
//     if (lbl.kind === 'lot') {
//       openQty({
//         title: '调库 · 移出克数',
//         sub: `${lbl.sku?.display_name}（原库位 ${lbl.place_name || '未分配'} · 剩 ${lbl.unit_qty}g）· 部分移出自动拆新码`,
//         unit: 'g',
//         max: lbl.unit_qty,
//         initial: lbl.unit_qty,
//         presets: [{ label: `整批 ${lbl.unit_qty}g`, val: lbl.unit_qty }, { label: '50g', val: 50 }, { label: '100g', val: 100 }].filter(x => x.val <= lbl.unit_qty),
//         confirmText: '加入调库',
//         onConfirm: v => {
//           trList.value.unshift({ id: uid++, code: lbl.code, skuId: lbl.sku_id, skuName: lbl.sku?.display_name || lbl.code, unitLabel: 'g', qty: v, fromName: lbl.place_name || '未分配', fromPlaceId: lbl.place_id, isLot: true })
//           setHero('ok', `已加入调库 · ${lbl.sku?.display_name}`, `原库位 ${lbl.place_name || '未分配'} · 扫目标库位完成`)
//         },
//       })
//       return
//     }
//     trList.value.unshift({ id: uid++, code: lbl.code, skuId: lbl.sku_id, skuName: lbl.sku?.display_name || lbl.code, unitLabel: '件', qty: 1, fromName: lbl.place_name || '未分配', fromPlaceId: lbl.place_id, isLot: false })
//     setHero('ok', `已加入调库 · ${lbl.sku?.display_name}`, `自动识别原库位：${lbl.place_name || '未分配'} · 扫目标库位完成`)
//   }

//   function cancelTransferTarget() {
//     trTarget.value = null
//     auxModal.type = null
//     setHero('idle', '已取消目标库位', `已扫 ${trList.value.length} 项均保留，可重扫目标库位`)
//   }

//   async function doTransferCommit() {
//     if (offline.value || !trTarget.value || !trList.value.length || busy.value) return
//     busy.value = true
//     try {
//       const res = await transferCommit({
//         target_place_code: trTarget.value.code,
//         items: trList.value.map(x => ({ code: x.code, quantity: x.isLot ? x.qty : null })),
//         idempotency_key: draftKeys.tr,
//       })
//       const name = trTarget.value.name
//       const splitTip = res.data.split_codes?.length ? ` · 已拆出新批次码 ${res.data.split_codes.join(', ')}，标签正在打印` : ''
//       if (res.data.print_job) prints.track(res.data.print_job)
//       trList.value = []
//       trTarget.value = null
//       draftKeys.tr = makeKey('qr-tr')
//       auxModal.type = null
//       setHero('ok', `调库完成 · 已移至 ${name}`, `共 ${res.data.moved_count} 项${splitTip}`, 'done')
//     } catch (err) {
//       setHero('bad', '调库提交失败', err?.response?.data?.detail || err?.message || '')
//     } finally {
//       busy.value = false
//     }
//   }

//   function addCountLabel(lbl) {
//     if (!cntPlace.value) return setHero('warn', '请先扫库位码', '确定盘点库位后再逐码扫描')
//     if (cntList.value.some(x => x.code === lbl.code)) {
//       setHero('warn', '此码已盘过，未重复计数', lbl.code)
//       triggerDupHighlight(lbl.code)
//       return
//     }
//     if (lbl.kind === 'lot') {
//       openQty({
//         title: '盲盘 · 实盘克数',
//         sub: `${lbl.sku?.display_name} · 不显示账面，按实物输入`,
//         unit: 'g',
//         max: 50000,
//         initial: '',
//         presets: [50, 100, 200, 300].map(v => ({ label: `${v}g`, val: v })),
//         confirmText: '记录实盘',
//         onConfirm: v => {
//           cntList.value.unshift({ id: uid++, code: lbl.code, skuId: lbl.sku_id, skuName: lbl.sku?.display_name || lbl.code, unitLabel: 'g', qty: v })
//           setHero('ok', `盲盘已记 · ${v}g`, `${cntPlace.value.name} 已扫 ${cntList.value.length} 个标签`)
//         },
//       })
//       return
//     }
//     cntList.value.unshift({ id: uid++, code: lbl.code, skuId: lbl.sku_id, skuName: lbl.sku?.display_name || lbl.code, unitLabel: '件', qty: 1 })
//     setHero('ok', `盲盘已记 · ${lbl.sku?.display_name}`, `${cntPlace.value.name} 已扫 ${cntList.value.length} 个标签`)
//   }

//   async function doSubmitCount() {
//     if (offline.value || !cntPlace.value || busy.value) return
//     busy.value = true
//     try {
//       const res = await submitBlindCount({
//         place_code: cntPlace.value.code,
//         items: cntList.value.map(x => ({ code: x.code, quantity: x.qty })),
//       })
//       auxModal.type = 'countResult'
//       auxModal.payload = res.data
//       cntList.value = []
//       setHero('ok', `${cntPlace.value.name} 盲盘已提交`, res.data.variance_count ? `发现 ${res.data.variance_count} 处差异，已送主管审批` : '账实一致，已归档', 'done')
//     } catch (err) {
//       setHero('bad', '盲盘提交失败', err?.response?.data?.detail || err?.message || '')
//     } finally {
//       busy.value = false
//     }
//   }

//   async function openQuery() {
//     auxModal.type = 'query'
//     auxModal.payload = null
//   }

//   async function queryResolve(code) {
//     try {
//       const res = await resolveQrCode(code)
//       auxModal.payload = { ok: true, data: res.data }
//       playScanTone('ok', soundOn.value)
//     } catch (err) {
//       auxModal.payload = { ok: false, error: err?.response?.data?.detail || err?.message || '未找到该标签' }
//       playScanTone('err', soundOn.value)
//     }
//   }

//   async function openReprint() {
//     auxModal.type = 'reprint'
//     auxModal.payload = { reason: '破损', selectedCode: '' }
//     if (warehouseId.value) {
//       try {
//         // Includes freshly printed labels not yet shelved: a batch that only partly came out is fixed here.
//         const wh = warehouseId.value
//         const [printedRes, stockRes] = await Promise.all([
//           getLabels({ warehouse_id: wh, status: 'printed', limit: 60 }),
//           getLabels({ warehouse_id: wh, status: 'in_stock', limit: 60 }),
//         ])
//         if (wh !== warehouseId.value) return
//         inStockForReprint.value = [...(printedRes.data || []), ...(stockRes.data || [])].filter(l => l.kind === 'unit' || l.kind === 'lot')
//         if (inStockForReprint.value.length) auxModal.payload.selectedCode = inStockForReprint.value[0].code
//       } catch {
//         inStockForReprint.value = []
//       }
//     }
//   }

//   async function doReprint(oldCode, reason) {
//     if (!oldCode || busy.value) return
//     busy.value = true
//     try {
//       const res = await reprintReplace({ old_code: oldCode, reason })
//       auxModal.type = null
//       announcePrint(res.data.print_job, `新标签 ${res.data.new_label.code}`, `旧码 ${res.data.old_code}（${reason}）已作废，请撕下交还库管`)
//     } catch (err) {
//       setHero('bad', '补打换码失败', err?.response?.data?.detail || err?.message || '')
//     } finally {
//       busy.value = false
//     }
//   }

//   function openGate() {
//     gate.open = true
//     gate.state = 'idle'
//     gate.title = '请扫出库单箱码'
//     gate.detail = '正常发货只扫箱码一次放行；异常抽检可扫单件标签'
//   }

//   async function handleGateScan(code) {
//     try {
//       const res = await gateVerify(code)
//       const r = res.data
//       gate.state = r.passed ? 'ok' : 'bad'
//       gate.title = r.title
//       gate.detail = r.detail
//       playScanTone(r.passed ? 'done' : 'alarm', soundOn.value)
//     } catch (err) {
//       gate.state = 'bad'
//       gate.title = '拦截 · 核验异常'
//       gate.detail = err?.response?.data?.detail || err?.message || '请联系拣货员'
//       playScanTone('alarm', soundOn.value)
//     }
//   }

//   function onOnline() {
//     offline.value = false
//     netRecovered.value = true
//     clearTimeout(netTimer)
//     netTimer = setTimeout(() => { netRecovered.value = false }, 1800)
//   }
//   function onOffline() {
//     offline.value = true
//     netRecovered.value = false
//   }

//   function onGlobalKeydown(e) {
//     if (e.key === 'Escape') {
//       if (qtyModal.open) return closeQty()
//       if (auxModal.type) { auxModal.type = null; return }
//       if (gate.open) { gate.open = false; return }
//       if (manualOpen.value) { manualOpen.value = false; return }
//       return
//     }
//     if (qtyModal.open) return
//     const tag = document.activeElement?.tagName
//     if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return

//     if (e.key === 'Enter' && scanBuf.length >= 4) {
//       e.preventDefault()
//       const code = scanBuf
//       scanBuf = ''
//       clearTimeout(scanTimer)
//       handleScan(code)
//       return
//     }
//     if (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) {
//       scanBuf += e.key
//       clearTimeout(scanTimer)
//       scanTimer = setTimeout(() => { scanBuf = '' }, 180)
//     }
//   }

//   onMounted(() => {
//     bootstrap()
//     window.addEventListener('online', onOnline)
//     window.addEventListener('offline', onOffline)
//     window.addEventListener('keydown', onGlobalKeydown)
//   })
//   onBeforeUnmount(() => {
//     window.removeEventListener('online', onOnline)
//     window.removeEventListener('offline', onOffline)
//     window.removeEventListener('keydown', onGlobalKeydown)
//     clearTimeout(toastTimer)
//     clearTimeout(netTimer)
//     clearTimeout(scanTimer)
//   })

//   return {
//     mode, theme, soundOn, offline, netRecovered, manualOpen, manualCode, busy,
//     qrEnabled, statusMessage, warehouses, warehouseId, skuCards, inStockForReprint,
//     stickyPlace, activeOrder, outList, inbPending, trList, trTarget, cntPlace, cntList,
//     hero, dupCode, toast, qtyModal, auxModal, gate, draftCounts, orderComplete,
//     scannedOutQty, setMode, toggleTheme, toggleSound, onWarehouseChange, refreshWorkspaceRefs,
//     handleScan, removeItem, runUndo, closeQty, openOutLotModal,
//     requestOutboundCommit, doOutboundCommit, openInboundPrintModal, doInboundConfirm,
//     cancelTransferTarget, doTransferCommit, doSubmitCount,
//     openQuery, openReprint, doReprint, openGate, prints, setHero,
//   }
// }
