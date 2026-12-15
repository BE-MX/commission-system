import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { apiError, followupApi } from '@/api/domesticFollowup'
import { currentBeijingDate } from '@/utils/datetime'
import { msgError, msgSuccessText, msgWarning } from '@/utils/feedback'
import {
  clipboardHasText, draftToForm, emptyForm, followupOutcome, formToPayload, imageFilesFromClipboard, imageFilesFromDrop,
  mergeManualFields, newRequestId, pollDecision, POLL_LIMIT, POLL_MS,
} from '../followupDraft'
import { manualPrimaryStep, nextStepValidation, normalizeNextSteps } from '../followupNextSteps'

const MAX_ATTACHMENTS = 9

export function useFollowupComposer({ onSaved, onClosed, onChangePrep } = {}) {
  const visible = ref(false)
  const step = ref('input') // input | parsing | review
  const saving = ref(false)
  const dicts = reactive({ domestic_followup_state_change: [], domestic_followup_category: [], domestic_followup_channel: [] })
  const form = ref(emptyForm(currentBeijingDate()))
  const attachments = ref([]) // { id, file_name, ocr_status, ocr_text, previewUrl, uploading }
  const recordings = ref([]) // 已上传的录音：{ id, file_name, asr_status, ... }，转写在办公室异步进行
  const customerOptions = ref([])
  const searching = ref(false)
  const customerSearchHint = ref('')
  let searchSeq = 0
  const openTasks = ref([])
  const openActionTasks = ref([])
  const openItems = ref([])
  const aiFailed = ref(false)
  const taskOnly = ref(false)
  const loadingContext = ref(false)
  const planAssignees = ref([])
  let requestId = newRequestId()
  let pollTimer = null
  // 代际令牌：关闭/重开后旧轮询的回调可能还在路上，令牌不一致就作废，不能复活已关掉的抽屉
  let pollGen = 0
  // 输入步手填、但建草稿接口不收的字段：AI 结果回来后盖回去（用户亲手写的优先）
  let manualFields = null
  // 客户上下文请求序号：快速换客户时，先发后到的旧响应不能覆盖新客户的待办
  let contextSeq = 0
  // 进入核对步时的表单快照：关闭时只有真改过才弹确认
  let reviewSnapshot = null

  const uploading = computed(() => attachments.value.some(a => a.uploading))
  const canSubmit = computed(() => !saving.value && !uploading.value
    && (form.value.raw_text.trim() || attachments.value.length || recordings.value.length))
  const selectedCustomer = computed(() => customerOptions.value.find(o => o.id === form.value.customer_id) || null)
  // 选项里查不到时不拦（后端仍会校验）；明确不可写才禁用确认
  const customerWritable = computed(() => selectedCustomer.value?.writable !== false)
  const recordOnly = computed(() => !form.value.historical_only && !taskOnly.value && !!selectedCustomer.value?.record_only)
  const restricted = computed(() => taskOnly.value || recordOnly.value)
  // 有新版下一步候选时，核对页和提交都忽略旧的单条计划。
  const needsPlanPurpose = computed(() => !form.value.nextSteps.length && Boolean(
    form.value.responsibility_version && form.value.next_date && !restricted.value && !form.value.historical_only,
  ))
  const nextValidation = computed(() => nextStepValidation(form.value.nextSteps, Boolean(form.value.responsibility_version)))
  const saveBlocker = computed(() => {
    if (loadingContext.value) return '正在读取客户的跟进安排'
    if (!customerWritable.value) return '请选择有跟进权限的客户'
    const validation = nextValidation.value
    if (validation.missingDates) return '请为已勾选的下一步填写日期，或取消勾选'
    if (validation.missingPurpose) return '请在「下一步」为主下一步选择计划用途'
    if (!validation.valid) return '请在「下一步」指定一条主下一步'
    if (needsPlanPurpose.value && !form.value.plan_purpose) return '请选择下次跟进的计划用途'
    return ''
  })
  const canSave = computed(() => !saveBlocker.value)
  watch(() => form.value.next_date, date => { if (!date) form.value.plan_assignee_user_id = null }, { flush: 'sync' })

  async function loadDicts() {
    if (dicts.domestic_followup_channel.length) return
    try { Object.assign(dicts, await followupApi.dicts()) } catch (e) { msgError(apiError(e, '字典加载失败'), e) }
  }

  function revokePreviews() {
    attachments.value.forEach(a => a.previewUrl && URL.revokeObjectURL(a.previewUrl))
  }

  function reset(preset = {}) {
    stopPolling()
    revokePreviews()
    attachments.value = []
    recordings.value = []
    openTasks.value = []
    openActionTasks.value = []
    form.value = { ...emptyForm(currentBeijingDate()), ...preset }
    if (preset.prep) {
      form.value.template_code = preset.prep.template_code
      form.value.template_version = preset.prep.template_version
      form.value.template_answers = {
        fields: { ...(preset.prep.answers || {}) },
        questions: (preset.prep.strategy?.key_questions || []).map(row => ({ q: row.q, answer: '', state: 'not_asked' })),
      }
    }
    customerOptions.value = preset.customer ? [preset.customer] : []
    if (preset.customer) form.value.customer_id = preset.customer.id
    step.value = 'input'
    aiFailed.value = false
    taskOnly.value = false
    planAssignees.value = []
    resetCustomerSearch()
    loadingContext.value = false
    manualFields = null
    reviewSnapshot = null
    requestId = newRequestId()
  }

  async function open(preset = {}) {
    reset(preset)
    visible.value = true
    const gen = pollGen
    await loadDicts()
    if (gen !== pollGen) return  // 等字典时抽屉已关或已重开
    if (form.value.customer_id) await loadCustomerContext(form.value.customer_id, gen)
  }

  async function uploadAttachment(file) {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) throw new Error('请上传 PNG / JPG / WebP 图片')
    if (file.size > 10 * 1024 * 1024) throw new Error('文件超过 10MB 限制')
    if (attachments.value.length >= MAX_ATTACHMENTS) throw new Error(`最多上传 ${MAX_ATTACHMENTS} 张截图`)
    const gen = pollGen
    // 请求前同步占位，连续粘贴和选图共用同一个数量上限。
    const row = reactive({ id: null, file_name: file.name, previewUrl: URL.createObjectURL(file), uploading: true, ocr_status: 'pending' })
    attachments.value.push(row)
    try {
      const result = await followupApi.upload(file)
      if (gen === pollGen && attachments.value.includes(row)) Object.assign(row, result, { uploading: false })
      return result
    } catch (e) {
      attachments.value = attachments.value.filter(a => a !== row)
      URL.revokeObjectURL(row.previewUrl)
      // 本域请求 suppressToast，AppUpload 也不会替 Axios 错误提示；在这里统一反馈一次。
      msgError(apiError(e, `${file.name} 上传失败，请重试`), e)
      throw e
    }
  }

  async function addFiles(files) {
    await Promise.all(files.map(async file => {
      try { await uploadAttachment(file) }
      catch (e) { msgError(apiError(e, e.message || `${file.name} 上传失败`), e) }
    }))
  }

  function onPaste(event) {
    if (event.defaultPrevented) return
    // 剪贴板同时有文字（如从 Word / 网页复制）时只放行文字，不顺带塞一张截图
    if (clipboardHasText(event)) return
    const files = imageFilesFromClipboard(event)
    if (files.length) {
      event.preventDefault()
      return addFiles(files)
    }
  }

  function onDrop(event) {
    const files = imageFilesFromDrop(event)
    if (files.length) return addFiles(files)
  }

  function removeAttachment(row) {
    if (row.previewUrl) URL.revokeObjectURL(row.previewUrl)
    attachments.value = attachments.value.filter(a => a !== row)
  }

  function resetCustomerSearch() {
    searchSeq++
    searching.value = false
    customerSearchHint.value = '输入店名、编号或微信备注搜索'
    customerOptions.value = selectedCustomer.value ? [selectedCustomer.value] : []
  }

  async function searchCustomers(q) {
    const keyword = q?.trim()
    if (!keyword) return resetCustomerSearch()
    const seq = ++searchSeq
    searching.value = true
    const gen = pollGen
    const current = () => gen === pollGen && seq === searchSeq
    try {
      const options = await followupApi.searchCustomers(keyword)
      if (!current()) return
      customerSearchHint.value = '没有匹配的客户，请换个关键词'
      const selected = selectedCustomer.value
      customerOptions.value = selected && !options.some(option => option.id === selected.id) ? [selected, ...options] : options
    } catch (e) {
      if (!current()) return
      resetCustomerSearch()
      customerSearchHint.value = '搜索失败，请重新输入'
      msgError(apiError(e, '客户搜索失败'), e)
    } finally { if (current()) searching.value = false }
  }

  async function selectProspect(customer) {
    customerOptions.value = [customer, ...customerOptions.value.filter(option => option.id !== customer.id)]
    form.value.customer_id = customer.id
    await loadCustomerContext(customer.id)
  }

  async function loadCustomerContext(customerId, gen = pollGen) {
    const seq = ++contextSeq
    openTasks.value = []
    openActionTasks.value = []
    openItems.value = []
    form.value.closeTaskIds = []
    form.value.resolvedItems = []  // 换客户后旧客户的勾选会让后端报「不属于该客户」
    form.value.responsibility_version = null
    form.value.development_stage = null
    form.value.plan_assignee_user_id = null
    planAssignees.value = []
    taskOnly.value = false
    loadingContext.value = false
    if (!customerId || form.value.historical_only) return
    loadingContext.value = true
    try {
      const [tasks, timeline, actions] = await Promise.all([
        followupApi.tasks({ customer_id: customerId, scope: 'visible', due: 'all', page_size: 50 }),
        followupApi.timeline(customerId),
        followupApi.tasks({ customer_id: customerId, scope: 'mine', status: 'todo', task_type: 'action', due: 'all', page_size: 50 }),
      ])
      if (seq !== contextSeq || gen !== pollGen) return  // 过期响应：客户已换或抽屉已关
      openTasks.value = tasks.items.filter(t => ['plan', 'receipt'].includes(t.task_type))
      openActionTasks.value = actions.items
      openItems.value = timeline.open_items
      // AI 认出的客户不在搜索结果里时，用时间线头部补一个选项，下拉框才显示店名而不是 ID
      const head = timeline.customer
      taskOnly.value = Boolean(form.value.source_task_id && !head.writable)
      form.value.responsibility_version = head.responsibility_version
      const selected = { ...customerOptions.value.find(option => option.id === head.id), ...head, writable: head.writable || head.record_only || taskOnly.value }
      customerOptions.value = [selected, ...customerOptions.value.filter(option => option.id !== head.id)]
      if (restricted.value) {
        openTasks.value = taskOnly.value ? openTasks.value.filter(task => task.id === form.value.source_task_id) : []
        if (recordOnly.value) {
          openActionTasks.value = []
          form.value.responsibility_version = null
          if (form.value.prep_id) {
            Object.assign(form.value, { prep_id: null, prep: null, template_code: null, template_version: null, template_answers: null })
          }
        }
        openItems.value = []
        Object.assign(form.value, { next_date: null, next_plan: '', next_method: null, nextSteps: [], disposition: null, disposition_note: '', plan_purpose: null, shared_summary: null, effective_progress: false })
      }
      // 从待办发起或当天到期的回访/约定，默认勾「本次一并完成」
      form.value.closeTaskIds = openTasks.value
        .filter(t => t.id === form.value.source_task_id || t.overdue_days > 0 || t.due_date <= form.value.followup_date)
        .map(t => t.id)
      if (head.responsibility_version && head.writable) {
        const details = await followupApi.collaboration(customerId)
        if (seq !== contextSeq || gen !== pollGen) return
        const primary = details.owner_user_id ? [{ user_id: details.owner_user_id, name: details.owner_name, primary: true }] : []
        planAssignees.value = [...primary, ...(details.collaborators || []).filter(person => person.user_id !== details.owner_user_id)]
        form.value.nextSteps = form.value.nextSteps.map(step => {
          if (step.owner !== 'named') return step
          const match = planAssignees.value.find(person => person.name === step.owner_hint)
          return { ...step, assignee_user_id: match?.user_id || null }
        })
      }
    } catch (e) {
      if (seq !== contextSeq || gen !== pollGen) return
      msgError(apiError(e, '客户待办加载失败'), e)
    } finally {
      if (seq === contextSeq && gen === pollGen) loadingContext.value = false
    }
  }

  const basePayload = () => ({
    request_id: requestId,
    raw_text: form.value.raw_text,
    attachment_ids: attachments.value.map(a => a.id).filter(Boolean),
    recording_ids: recordings.value.map(r => r.id).filter(Boolean),
    source: window.matchMedia?.('(max-width: 768px)').matches ? 'mobile' : 'web',
    source_task_id: form.value.source_task_id || null,
    prep_id: form.value.prep_id || null,
  })

  async function saveDirect() {
    if (!form.value.customer_id) return msgWarning('直接保存需要先选客户；不确定客户可以点「AI 整理」')
    if (!form.value.result_code?.trim()) return msgWarning('请选择本次结果')
    if (!canSave.value) return
    if (form.value.historical_only && form.value.followup_date >= currentBeijingDate()) return msgWarning('请选择今天以前的实际沟通日期')
    saving.value = true
    try {
      const saved = await followupApi.directSave({
        ...basePayload(), ...formToPayload(form.value, { recordOnly: recordOnly.value }),
        // 输入步看不到待办列表：只关闭发起本次记录的那张，别悄悄关掉用户没看到的
        close_task_ids: form.value.source_task_id ? [form.value.source_task_id] : [],
        resolved_items: [],
      })
      if (saved.warnings?.length) msgWarning(saved.warnings.join('；'))
      finish('跟进已保存')
    } catch (e) { msgError(apiError(e, '保存失败'), e) } finally { saving.value = false }
  }

  async function startAi() {
    saving.value = true
    const gen = pollGen
    const { channel, next_date, next_plan, next_method, development_stage, plan_purpose, plan_assignee_user_id, customer_id, responsibility_version } = form.value
    try {
      const draft = await followupApi.createDraft({
        ...basePayload(), customer_id: form.value.customer_id || null,
        followup_date: form.value.followup_date, channel: form.value.channel,
        template_code: form.value.template_code || null, template_version: form.value.template_version || null,
        template_answers: form.value.template_answers || null,
        ...followupOutcome(form.value),
      })
      if (gen !== pollGen) return  // 等接口时抽屉已关
      manualFields = { channel, next_date, next_plan, next_method, development_stage, plan_purpose, plan_assignee_user_id, customer_id, responsibility_version }
      form.value.id = draft.id
      step.value = 'parsing'
      poll(draft.id, 0)
    } catch (e) { msgError(apiError(e, 'AI 整理启动失败'), e) } finally { saving.value = false }
  }

  function poll(id, count) {
    const gen = pollGen
    pollTimer = setTimeout(async () => {
      if (gen !== pollGen) return
      try {
        const draft = await followupApi.draft(id)
        if (gen !== pollGen) return
        const next = pollDecision(draft, count)
        if (next === 'continue') return poll(id, count + 1)
        if (next === 'timeout') {
          // 后端还在跑（排队或模型慢）：核对步此时是空表，不进；草稿整理完会出现在「我的草稿」
          msgWarning('AI 还在整理，可以稍后从『我的草稿』继续')
          close()
          return
        }
        await applyDraft(draft, gen)
      } catch (e) {
        if (gen !== pollGen) return
        if (count < POLL_LIMIT) return poll(id, count + 1)
        // 一直取不到结果：不进核对步（那里是空表），草稿在后端，回头从「我的草稿」接着核对
        msgWarning('暂时取不到 AI 结果，草稿已保存在『我的草稿』')
        close()
      }
    }, POLL_MS)
  }

  function stopPolling() {
    pollGen += 1
    if (pollTimer) clearTimeout(pollTimer)
    pollTimer = null
  }

  async function applyDraft(draft, gen = pollGen) {
    if (gen !== pollGen) return
    form.value = mergeManualFields(draftToForm(draft, currentBeijingDate()), manualFields)
    resetCustomerSearch()
    const manualPrimary = manualPrimaryStep(manualFields)
    if (manualPrimary) form.value.nextSteps = normalizeNextSteps([manualPrimary, ...form.value.nextSteps])
    attachments.value = attachments.value.map(a => ({ ...a, ...(draft.attachments.find(d => d.id === a.id) || {}) }))
    aiFailed.value = draft.ai_status !== 'done'
    step.value = 'review'
    if (form.value.prep_id && !form.value.prep) {
      try { form.value.prep = await followupApi.prep(form.value.prep_id) }
      catch (e) { msgWarning('准备卡暂时无法读取，提交时会重新核验关联') }
    }
    await loadCustomerContext(form.value.customer_id, gen)
    if (gen === pollGen) {
      if (manualFields?.customer_id === form.value.customer_id && !restricted.value) {
        form.value.development_stage = manualFields.development_stage
        form.value.plan_purpose = manualFields.plan_purpose
        if (form.value.next_date && planAssignees.value.some(person => person.user_id === manualFields.plan_assignee_user_id)) {
          form.value.plan_assignee_user_id = manualFields.plan_assignee_user_id
        }
        if (manualFields.responsibility_version) form.value.responsibility_version = manualFields.responsibility_version
      }
      reviewSnapshot = JSON.stringify(form.value)
    }
  }

  const reviewDirty = () => reviewSnapshot !== null && JSON.stringify(form.value) !== reviewSnapshot

  async function confirm() {
    if (!form.value.customer_id) return msgWarning('请选择客户')
    if (!form.value.result_code?.trim()) return msgWarning('请选择本次结果')
    if (!customerWritable.value) return msgWarning('该客户不归你负责，不能记录跟进，请换一个客户')
    if (!canSave.value) return
    saving.value = true
    try {
      const saved = await followupApi.confirmDraft(form.value.id, {
        version: form.value.version, ...formToPayload(form.value, { recordOnly: recordOnly.value }),
      })
      if (saved.warnings?.length) msgWarning(saved.warnings.join('；'))
      finish('跟进已确认')
    } catch (e) {
      if (e?.response?.status === 409) {
        // version 只在确认/作废时 +1，所以 409 只可能是草稿已确认或已作废；不覆盖用户手改的内容
        try {
          const latest = await followupApi.draft(form.value.id)
          if (latest.status !== 'draft') {
            msgWarning('这份草稿已经确认或作废了')
            finish(null)
            return
          }
          if (latest.version !== form.value.version) {
            form.value.version = latest.version
            msgWarning('版本已刷新，请再点一次确认')
          } else msgWarning(apiError(e, '跟进责任已变化，请重新打开客户确认当前安排'))
        } catch (err) { msgError(apiError(err, '刷新草稿失败'), err) }
      } else {
        msgError(apiError(e, '确认失败'), e)
      }
    } finally { saving.value = false }
  }

  async function discard() {
    if (form.value.id) {
      try { await followupApi.discardDraft(form.value.id) } catch (e) { msgError(apiError(e, '作废失败'), e) }
    }
    close()
  }

  function changePrep() {
    const customer = selectedCustomer.value || form.value.customer
    close()
    onChangePrep?.({ customer, source_task_id: form.value.source_task_id || null })
  }

  function finish(message) {
    if (message) msgSuccessText(message)
    close()
    onSaved?.()
  }

  /** 只负责收起抽屉；收尾（刷新待办、释放预览）统一在抽屉 @closed 里做一次，避免重复刷新。 */
  function close() {
    stopPolling()
    visible.value = false
  }

  function handleClosed() {
    stopPolling()
    revokePreviews()
    onClosed?.()  // 「稍后再看」后草稿条要出现
  }

  const addRow = (section, kind) => form.value[section].push(kind === 'content'
    ? { text: '', origin: 'user', nature: null, source: {} }
    : { text: '', category: null, severity: '一般', origin: 'user', record_only: false })

  function toggleResolved(item, checked) {
    form.value.resolvedItems = checked
      ? [...form.value.resolvedItems, { item_id: item.id, resolution: '' }]
      : form.value.resolvedItems.filter(r => r.item_id !== item.id)
  }

  async function resume(draftId) {
    reset()
    visible.value = true
    const gen = pollGen
    try {
      await loadDicts()
      const draft = await followupApi.draft(draftId)
      if (gen !== pollGen) return
      form.value.id = draft.id
      // 恢复的草稿只有附件 id，没有本地预览：缩略图区显示文件名
      attachments.value = draft.attachments.map(a => ({ ...a, previewUrl: '', uploading: false }))
      recordings.value = draft.recordings || []
      if (draft.ai_status === 'running') {
        step.value = 'parsing'
        poll(draft.id, 0)
      } else {
        await applyDraft(draft, gen)
      }
    } catch (e) {
      close()  // 空抽屉留着没意义；错误交给调用方提示
      throw e
    }
  }

  onBeforeUnmount(stopPolling)

  return {
    visible, step, saving, uploading, canSubmit, canSave, saveBlocker, customerWritable, restricted, recordOnly, needsPlanPurpose, planAssignees, dicts, loadDicts, form, attachments, recordings,
    customerOptions, searching, customerSearchHint, openTasks, openActionTasks, openItems, aiFailed, nextValidation,
    reviewDirty, open, resume, close, handleClosed, uploadAttachment, addFiles, onPaste, onDrop, removeAttachment, searchCustomers, selectProspect,
    loadCustomerContext, saveDirect, startAi, confirm, discard, addRow, toggleResolved, changePrep,
  }
}
