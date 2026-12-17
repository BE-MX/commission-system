import { computed, onScopeDispose, ref, shallowRef, toRaw } from 'vue'
import { checkHs, useDeclarationHs } from './useDeclarationHs.js'
import { statusDictionary } from '../../../utils/status.js'

export const declarationStatus = statusDictionary([
  ['new', '待填写'], ['draft', '已保存草稿'], ['submitting', '提交中', 'warning'],
  ['pending', '等待申报结果', 'warning'], ['uncertain', '结果待核实', 'warning'],
  ['rejected', '已退回', 'danger'], ['completed', '申报完成', 'success'], ['recorded', '已登记完成', 'success'],
])

export function declarationKindLabel(kind) {
  return { C: 'C 类申报', D: 'D 类申报', '9610': '9610 申报', manual: '官网申报' }[kind] || '申报'
}

export function declarationRequired(field, selected, form) {
  if (selected.kind === 'D' && field.key === 'contrNo') return form.extra.tradeMode === '0110'
  return field.required
}

function checkForm(form, selected, action) {
  if (action !== 'save' && selected.kind === '9610' && !form.order_no.trim()) return '请填写平台订单号。'
  if (action === 'submit' && selected.carrier === 'DHL' && ['C', 'D'].includes(selected.kind) && form.items.length > 50) {
    return 'DHL ' + declarationKindLabel(selected.kind) + '最多可提交 50 行商品。'
  }
  if (action === 'submit' && (!form.items.length || !(Number(form.weight_kg) > 0))) return '请填写商品和包裹毛重。'
  for (const [index, group] of [form, ...form.items].entries()) {
    const prefix = index ? '商品第 ' + index + ' 行' : ''
    if (index && group.quantity !== null && group.quantity !== '') {
      if (!/^\d{1,6}$/.test(group.quantity)) return prefix + '数量须为不超过六位的整数。'
      group.quantity = Number(group.quantity)
    }
    if (action !== 'submit') continue
    if (index && (!group.name_cn.trim() || !group.description.trim() || !group.origin.trim() || !group.hs_code.trim()
        || !group.quantity || !(Number(group.unit_price) > 0) || !(Number(group.weight_kg) > 0))) {
      return '请补全' + prefix + '的中英文品名、HS 编码、原产国代码、数量、单价和净重。'
    }
    const missing = selected.fields.find(field => !!field.item === !!index && declarationRequired(field, selected, form) && !group.extra[field.key]?.trim())
    if (missing) return '请填写' + (prefix ? prefix + '的' : '') + missing.label + '。'
  }
  return ''
}

export function useInvoiceDeclaration(invoiceId, shipmentId, api) {
  const data = shallowRef(null)
  const selected = computed(() => data.value?.selected)
  const form = ref(null)
  const record = ref({})
  const error = ref('')
  const busy = ref('')
  const stale = ref(false)
  const editable = computed(() => !stale.value && !selected.value?.blocking_reason && !!selected.value?.revision
    && ['new', 'draft', 'rejected'].includes(selected.value.status))
  const hsRows = useDeclarationHs(form, selected, editable, (body, signal) => api.lookupHs(invoiceId, body, signal))
  const canSubmit = computed(() => editable.value && !selected.value.manual && !selected.value.submit_blocker)
  const canRecord = computed(() => !stale.value && !selected.value?.blocking_reason && !!selected.value?.can_record
    && !['completed', 'recorded', 'submitting'].includes(selected.value.status))
  const canRefresh = computed(() => !stale.value && !!selected.value?.can_refresh)
  const dirty = computed(() => !!form.value && (JSON.stringify(form.value) !== JSON.stringify(selected.value.form)
    || [...hsRows.values()].some(row => row.fieldError)
    || !!record.value.receipt || !!record.value.note || record.value.outcome === 'rejected'))
  let controller, timer, disposed = false
  let target = shipmentId
  onScopeDispose(() => {
    disposed = true
    clearTimeout(timer)
    controller?.abort()
  })

  function apply(result) {
    if (!Array.isArray(result?.shipments) || !Object.hasOwn(result, 'selected')
      || (target != null && result.selected?.shipment_id !== target)) throw new Error('Invalid shipment')
    data.value = result
    target = result.selected?.shipment_id
    form.value = result.selected ? structuredClone(result.selected.form) : null
    record.value = { outcome: 'recorded', receipt: '', note: '' }
    stale.value = false
    if (selected.value?.querying || selected.value?.status === 'submitting' || canRefresh.value) {
      timer = setTimeout(() => { if (!dirty.value && !busy.value) read() }, selected.value.status === 'submitting' ? 5000 : 30000)
    }
  }

  function fail(failure, fallback, invalid) {
    const detail = failure.response?.data?.detail
    error.value = (typeof detail === 'string' ? detail : detail?.message) || failure.response?.data?.message || fallback
    stale.value = !invalid
    if ([401, 403, 404].includes(failure.response?.status)) {
      data.value = null
      form.value = null
      record.value = {}
    }
  }

  async function read(id = target) {
    if (disposed || (busy.value && busy.value !== 'read')) return
    clearTimeout(timer)
    controller?.abort()
    controller = new AbortController()
    const { signal } = controller
    busy.value = 'read'
    error.value = ''
    if (id !== target) {
      target = id
      data.value = null
      form.value = null
    }
    try {
      const result = await api.read(invoiceId, target, signal)
      if (!signal.aborted) apply(result)
    } catch (failure) {
      if (!signal.aborted) fail(failure, '无法读取申报单，请重新查询。')
    } finally {
      if (!signal.aborted) busy.value = ''
    }
  }

  async function write(action, confirm) {
    if (disposed || busy.value || !({ save: editable.value, submit: canSubmit.value,
      manual: canRecord.value, refresh: canRefresh.value })[action]) return
    const { shipment_id, revision } = selected.value
    const body = { shipment_id, revision }
    error.value = ''
    if (action !== 'refresh') {
      body.form = structuredClone(toRaw(form.value))
      if (selected.value.hs_lookup) {
        if (action === 'submit' && form.value.items.length > 20) {
          error.value = 'FedEx C 类申报最多可提交 20 行商品。'
          return
        }
        for (const [index, item] of form.value.items.entries()) {
          const row = hsRows.get(item)
          const problem = row?.fieldError || (action === 'submit' && checkHs(item, row?.match))
          if (problem) {
            error.value = '商品第 ' + (index + 1) + ' 行，' + problem
            return
          }
        }
      }
      error.value = checkForm(body.form, selected.value, action)
      if (error.value) return
      if (action === 'manual') {
        if (!record.value.receipt.trim()) {
          error.value = '请填写官网回执编号。'
          return
        }
        if (record.value.outcome === 'rejected' && !record.value.note.trim()) {
          error.value = '请填写官网退回原因。'
          return
        }
        Object.assign(body, record.value)
      }
    }
    busy.value = action
    try {
      if (['submit', 'manual'].includes(action) && (!await confirm(action, body) || disposed)) return
      clearTimeout(timer)
      const result = await api.write(invoiceId, action, body)
      if (!disposed) {
        const unsavedRecord = record.value
        apply(result)
        if (action === 'save' && canRecord.value) record.value = unsavedRecord
      }
    } catch (failure) {
      const invalid = [400, 422].includes(failure.response?.status)
      if (!disposed) fail(failure, invalid ? '请核对申报资料后重试。' : '操作结果未确认，请先重新查询，避免重复提交。', invalid)
    } finally { busy.value = '' }
  }
  return { data, selected, form, hsRows, record, editable, canRecord, canSubmit, canRefresh, dirty, busy, error, stale, read, write }
}
