import { computed, onScopeDispose, ref, shallowRef, toRaw } from 'vue'
import { waybillPayload, waybillServices } from './invoiceWaybill.js'

// Closing and reopening the dialog must not turn a missing response into a second paid request.
const pendingCreates = new Map()
const printing = shipment => ['pending', 'printing'].includes(shipment?.print_status)

function errorText(error, fallback) {
  const detail = error?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || error?.response?.data?.message || fallback
}

export function useInvoiceWaybill(invoiceId, api, canDeclare) {
  const data = shallowRef(null)
  const draft = ref(null)
  const errors = ref({})
  const error = ref('')
  const selectedId = ref(null)
  const loading = ref(false)
  const writing = ref(false)
  const needsRead = ref(false)
  const uncertain = ref(pendingCreates.has(invoiceId))
  const latest = computed(() => data.value?.shipment)
  const shipments = computed(() => data.value?.shipments || [])
  const selected = computed(() => shipments.value.find(s => s.id === selectedId.value) || latest.value)
  const receipt = shallowRef(null)
  const autoDeclaration = computed(() => receipt.value?.shipment_id === selected.value?.id && data.value?.auto_declare
    ? receipt.value : null)
  function clearDeclaration(id) {
    if (receipt.value?.shipment_id === id) receipt.value = null
  }
  const busy = computed(() => loading.value || writing.value)
  const canDraft = computed(() => !uncertain.value && !needsRead.value && !data.value?.blocking_reason
    && !!data.value?.draft && !!data.value?.revision && typeof data.value.sandbox === 'boolean'
    && Object.hasOwn(waybillServices, data.value.carrier))
  const canAdd = computed(() => canDraft.value && !draft.value && selected.value?.id === latest.value?.id
    && latest.value?.status === 'created' && ['sent', 'sandbox', 'failed', 'cancelled'].includes(latest.value.print_status))
  const canReprint = computed(() => !needsRead.value && !uncertain.value && !data.value?.sandbox
    && selected.value?.status === 'created' && !!selected.value.print_job_id
    && ['failed', 'cancelled', 'sent'].includes(selected.value.print_status))
  const controller = new AbortController()
  const { signal } = controller
  let pollTimer, polls = 0
  onScopeDispose(() => { clearTimeout(pollTimer); controller.abort() })

  function edit() {
    draft.value = structuredClone(toRaw(data.value.draft))
    errors.value = {}
  }

  function select(id) {
    if (writing.value) return
    selectedId.value = id
    draft.value = null
    if (canDraft.value && selected.value?.status === 'failed' && selected.value.id === latest.value.id) edit()
  }

  function apply(result, keepSelection) {
    if (!result || !Array.isArray(result.shipments) || !Object.hasOwn(result, 'shipment')) throw new Error('无有效回执')
    const followLatest = !keepSelection || latest.value?.id === selectedId.value
    data.value = result
    needsRead.value = false
    const pending = pendingCreates.get(invoiceId)
    if (pending && result.shipment && pending.previous_id !== result.shipment.id) pendingCreates.delete(invoiceId)
    uncertain.value = pendingCreates.has(invoiceId)
    if (followLatest || !shipments.value.some(s => s.id === selectedId.value)) selectedId.value = latest.value?.id ?? null
    draft.value = null
    if (canDraft.value && (!latest.value || (selectedId.value === latest.value.id && latest.value.status === 'failed'))) edit()
    if ((latest.value?.status === 'creating' || shipments.value.some(printing)) && polls < 15) {
      pollTimer = setTimeout(() => { polls++; read(true) }, 2500)
    }
  }

  async function read(poll = false) {
    if (signal.aborted || busy.value || draft.value) return
    clearTimeout(pollTimer)
    if (!poll) polls = 0
    loading.value = true
    error.value = ''
    try {
      const result = await api.read(invoiceId, signal)
      if (!signal.aborted) apply(result, true)
    } catch (failure) {
      if (signal.aborted) return
      if ([401, 403, 404].includes(failure.response?.status)) data.value = null
      needsRead.value = true
      error.value = errorText(failure, '无法查询最新结果，请稍后重新查询。')
    } finally { loading.value = false }
  }

  function add() {
    if (!canAdd.value || busy.value) return
    clearTimeout(pollTimer)
    edit()
  }

  async function submit(action, confirm) {
    if (signal.aborted || busy.value) return
    const create = action === 'create'
    let body
    if (create) {
      if (!draft.value || !canDraft.value || pendingCreates.has(invoiceId)) return
      const checked = waybillPayload(draft.value, data.value.carrier, data.value.revision, latest.value?.id ?? null)
      errors.value = checked.errors
      if (Object.keys(errors.value).length) return
      body = checked.body
      if (data.value.auto_declare === true && canDeclare.value) body.auto_declare = true
    } else if (action !== 'reprint' || !canReprint.value || draft.value) return

    writing.value = true
    error.value = ''
    let submitted = false
    try {
      if (!await confirm(body) || signal.aborted) return
      if (body?.auto_declare && !canDeclare.value) return
      if (create && pendingCreates.has(invoiceId)) {
        uncertain.value = true
        draft.value = null
        return
      }
      clearTimeout(pollTimer)
      submitted = true
      if (create) pendingCreates.set(invoiceId, { previous_id: body.previous_id })
      const result = create ? await api.create(invoiceId, body)
        : await api.reprint(invoiceId, selected.value.id, selected.value.print_job_id)
      if (signal.aborted) return
      polls = 0
      apply(result, !create)
      if (create && body.auto_declare && latest.value?.status === 'created'
        && latest.value.id !== body.previous_id && latest.value.id === result.auto_declaration?.shipment_id) {
        receipt.value = result.auto_declaration
        if (['needs_input', 'blocked', 'rejected'].includes(autoDeclaration.value?.status)) return autoDeclaration.value
      }
    } catch (failure) {
      const status = failure.response?.status
      const rejected = [400, 401, 403, 404, 409, 422].includes(status)
      if (submitted && create && rejected) pendingCreates.delete(invoiceId)
      if (signal.aborted) return
      if (!submitted) {
        error.value = '无法打开确认窗口，请重新操作。'
        return
      }
      if (create && [400, 422].includes(status)) {
        error.value = errorText(failure, '请核对运输信息后重新提交。')
        return
      }
      if ([401, 403, 404].includes(status)) data.value = null
      uncertain.value = pendingCreates.has(invoiceId)
      needsRead.value = true
      draft.value = null
      error.value = errorText(failure, create ? '建单结果未确认，请查询结果。' : '重印结果未确认，请先查询打印状态。')
    } finally { writing.value = false }
  }

  return { data, draft, errors, error, latest, selected, shipments, loading, writing, busy,
    autoDeclaration, clearDeclaration, uncertain, needsRead, canAdd, canReprint, add, read, select, submit }
}
