import { computed, onMounted, onUnmounted, ref } from 'vue'
import { lotInventory as api } from '@/api/lotInventory'
import { newRequestKey } from '@/utils/requestKey'

const errorText = error => {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || '连接失败，请重试'
}

export function useOutboundPick(props, emit) {
  const order = ref(null), target = ref(null), quantity = ref(0), last = ref(null)
  const selectedLine = ref(null)
  const busy = ref(false), intent = ref(null), message = ref(''), error = ref(''), syncError = ref('')
  const rows = computed(() => order.value?.items.map((item, index) => {
    const { ordered, picked } = order.value.progress[item.invoice_item_id]
    return { ...item, number: index + 1, ordered, picked, remaining: ordered - picked }
  }) || [])
  const done = computed(() => rows.value.filter(row => row.remaining === 0).length)
  const complete = computed(() => !!rows.value.length && done.value === rows.value.length)
  let qr = '', recheck = false, revision = 0, refreshing = false, timer, disposed = false
  const context = () => ({ qr, warehouse_id: props.warehouseId })

  function lock(value) {
    revision++
    busy.value = value
    emit('locked', value || !!target.value || !!intent.value)
  }
  function clear() {
    if (busy.value || intent.value || target.value) return
    revision++
    recheck = false
    qr = message.value = error.value = syncError.value = ''
    selectedLine.value = null
    order.value = last.value = null
  }
  function accept(data) {
    order.value = data
    syncError.value = ''
    if (last.value && !data.my_picks?.some(pick => pick.pick_id === last.value.id)) {
      last.value = null
      message.value = ''
    }
    if (selectedLine.value && !data.progress[selectedLine.value]) selectedLine.value = null
  }
  async function refresh() {
    if (!qr || disposed || refreshing || document.hidden || busy.value || target.value || intent.value) return
    const version = revision
    refreshing = true
    try {
      const { data } = await api.outbound(context())
      if (version !== revision) return
      accept(data)
    } catch (cause) {
      if (version !== revision) return
      if ([403, 409].includes(cause.response?.status)) {
        clear()
        error.value = errorText(cause)
      } else syncError.value = '进度同步中断，正在重试'
    } finally { refreshing = false }
  }
  function dismiss() {
    if (busy.value || intent.value) return
    target.value = null
    error.value = ''
    lock(false)
    void refresh()
  }
  async function scan(raw) {
    if (!props.canWrite) return
    if (busy.value || target.value || intent.value) {
      emit('tone', 'dup')
      if (!intent.value) error.value = busy.value ? '正在处理，请稍后重扫' : '请先确认或取消当前拣货，再扫下一张'
      return
    }
    const code = raw.trim()
    error.value = message.value = ''
    lock(true)
    try {
      if (/^ARK-I:/i.test(code)) {
        if (qr && qr !== code) {
          recheck = true
          throw new Error('扫到了另一张出库单。请点「换单」，或重扫当前单继续')
        }
        const { data } = await api.outbound({ warehouse_id: props.warehouseId, qr: code })
        qr = code
        recheck = false
        accept(data)
      } else {
        if (recheck) throw new Error('请重扫当前出库单，或点「换单」后再扫码')
        if (!qr) throw new Error('请先扫出库单右上角的二维码')
        if (!/^ARK-LOT:/i.test(code)) throw new Error('请扫描产品批次标签')
        const { data } = await api.previewPick({ ...context(), code, invoice_item_id: selectedLine.value })
        target.value = { ...data, code }
        quantity.value = data.maximum
      }
      emit('tone', 'ok')
    } catch (cause) {
      error.value = cause.response || cause.isAxiosError ? errorText(cause) : cause.message
      emit('tone', 'err')
    } finally {
      lock(false)
      if (error.value) void refresh()
    }
  }
  async function submit(undo = false, pickId = last.value?.id) {
    if (busy.value || !props.canWrite) return
    if (!intent.value) {
      if (!order.value || (undo ? !pickId : !target.value)) return
      if (!undo && (!Number.isInteger(quantity.value) || quantity.value < 1 || quantity.value > target.value.maximum)) {
        error.value = '请输入 1 到 ' + target.value.maximum + ' 之间的整数'
        return
      }
      intent.value = undo ? { ...context(), pick_id: pickId } : { ...context(), pick: {
        request_id: newRequestKey(), code: target.value.code,
        invoice_item_id: target.value.invoice_item_id, quantity: quantity.value,
      } }
    }
    const body = intent.value
    lock(true)
    error.value = message.value = ''
    try {
      const { data } = body.pick ? await api.pick(body) : await api.undoPick(body)
      order.value.progress = data.progress
      if (body.pick) {
        selectedLine.value = null
        const record = { pick_id: data.pick_id, invoice_item_id: body.pick.invoice_item_id,
          batch_no: target.value.batch_no, quantity: body.pick.quantity }
        order.value.my_picks = [record, ...(order.value.my_picks || []).filter(row => row.pick_id !== data.pick_id)]
        const unit = target.value.unit === 'gram' ? '克' : '件'
        last.value = { id: data.pick_id, label: target.value.batch_no + ' · ' + body.pick.quantity + unit }
        message.value = '已登记 ' + last.value.label
      } else {
        order.value.my_picks = order.value.my_picks.filter(row => row.pick_id !== body.pick_id)
        last.value = null
        message.value = '已撤销本次拣货'
      }
      intent.value = target.value = null
      syncError.value = ''
      emit('tone', 'ok')
      emit('changed')
    } catch (cause) {
      const status = cause.response?.status
      if (status >= 400 && status < 500 && status !== 408) {
        intent.value = target.value = null
        error.value = errorText(cause)
      } else error.value = '提交结果未确认，请重试原请求，系统会避免重复登记'
      emit('tone', 'err')
    } finally {
      lock(false)
      if (error.value && !intent.value) void refresh()
    }
  }
  onMounted(() => {
    timer = setInterval(refresh, 5000)
    document.addEventListener('visibilitychange', refresh)
  })
  onUnmounted(() => {
    disposed = true
    revision++
    clearInterval(timer)
    document.removeEventListener('visibilitychange', refresh)
  })
  return { order, target, quantity, last, selectedLine, busy, intent, message, error, syncError, rows, done, complete,
    clear, refresh, dismiss, scan, submit }
}
