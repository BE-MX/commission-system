import type { KnowledgeCard, KnowledgeCardsResponse } from '@/shared/contracts'
import type { KnowledgeState } from '@/content/knowledgeAssistant'

export type KnowledgeHandlers = {
  search: (query: string) => void
  recommend: () => void
  acknowledge: () => void
  fill: (card: KnowledgeCard, text: string, result: KnowledgeCardsResponse) => void
  restore: () => void
  copy: (text: string) => Promise<void> | void
  submitUpdate: (title: string, content: string) => Promise<boolean> | void
}

const ERRORS: Record<string, string> = {
  reply_disclosure_required: '请先阅读并同意数据说明，再使用当前对话推荐。',
  knowledge_query_too_long: '搜索词最多 200 个字符，请缩短后重试。',
  knowledge_permission_denied: '当前账号未开通知识阅读权限，请联系管理员。',
  knowledge_no_keywords: '最近消息中没有可用关键词，请手动搜索。',
  knowledge_invalid_request: '知识搜索请求无效，请重试。',
  knowledge_invalid_response: '知识返回格式异常，请重试或联系管理员。',
  knowledge_search_failed: '知识搜索失败，请重试。',
  knowledge_update_invalid_request: '请填写标题和内容后再提交。',
  knowledge_update_invalid_response: '提交结果异常，请重试或联系管理员。',
  knowledge_update_failed: '提交失败，请稍后重试。',
  chat_unsupported: '请打开一对一聊天后使用当前对话推荐。',
  device_revoked: '设备授权已失效，请重新配对。',
  user_inactive: '当前账号已停用，请联系管理员。',
}

export function createKnowledgeView(doc: Document, handlers: KnowledgeHandlers, disclosureText: string) {
  const root = doc.createElement('section')
  root.className = 'knowledge'
  const el = <K extends keyof HTMLElementTagNameMap>(tag: K, text = '', className = '') => {
    const node = doc.createElement(tag); node.textContent = text; node.className = className; return node
  }
  const button = (label: string, action: () => void, primary = false, disabled = false) => {
    const node = el('button', label, primary ? 'btn' : 'link'); node.type = 'button'; node.disabled = disabled
    node.addEventListener('click', action); return node
  }

  const form = el('form', '', 'knowledge-search')
  const input = el('input'); input.type = 'text'; input.maxLength = 200
  input.placeholder = '搜索已核准口径：样品费、交期、MOQ、#613…'; input.setAttribute('aria-label', '搜索已核准知识')
  const search = el('button', '搜索', 'btn')
  search.type = 'submit'
  search.addEventListener('click', event => { event.preventDefault(); if (!search.disabled) handlers.search(input.value) })
  form.append(input, search)
  form.addEventListener('submit', event => { event.preventDefault(); if (!search.disabled) handlers.search(input.value) })

  const shortcuts = el('div', '', 'knowledge-shortcuts')
  for (const term of ['样品费', '交期', 'MOQ', '#613']) {
    shortcuts.append(button(term, () => { input.value = term; handlers.search(term) }))
  }

  const recommend = button('按当前对话推荐', handlers.recommend)
  const consent = el('details', '', 'knowledge-consent')
  consent.append(el('summary', '数据使用说明'), el('p', disclosureText, 'disclosure'))
  const acknowledge = button('同意数据说明', handlers.acknowledge)
  consent.append(acknowledge)
  const consentNote = el('p', '推荐只读取最近消息的关键词；需先同意数据说明。', 'reply-caption')

  const submitToggle = button('提交给管理员', () => {
    submitForm.hidden = !submitForm.hidden
    if (!submitForm.hidden) submitTitle.focus()
  })
  const submitForm = el('form', '', 'knowledge-submit-form')
  submitForm.hidden = true
  const submitTitleLabel = el('label', '标题')
  const submitTitle = el('input')
  submitTitle.type = 'text'; submitTitle.maxLength = 256; submitTitle.placeholder = '一句话说明需要更新什么'; submitTitle.setAttribute('aria-label', '知识待更新标题')
  const submitContentLabel = el('label', '内容')
  const submitContent = el('textarea')
  submitContent.maxLength = 20000; submitContent.rows = 5; submitContent.placeholder = '填写问题、新口径或建议答复'; submitContent.setAttribute('aria-label', '知识待更新内容')
  const submitHint = el('p', '请勿粘贴客户联系方式。内容只供管理员查看，不会发送给外部模型。', 'reply-caption')
  const submitActions = el('div', '', 'actions')
  const submitButton = el('button', '提交', 'btn')
  submitButton.type = 'submit'
  const cancelSubmit = button('取消', () => { submitForm.hidden = true })
  submitActions.append(submitButton, cancelSubmit)
  submitForm.append(submitTitleLabel, submitTitle, submitContentLabel, submitContent, submitHint, submitActions)
  submitForm.addEventListener('submit', event => {
    event.preventDefault()
    if (submitButton.disabled) return
    void Promise.resolve(handlers.submitUpdate(submitTitle.value, submitContent.value)).then(submitted => {
      if (!submitted) return
      submitTitle.value = ''
      submitContent.value = ''
      submitForm.hidden = true
    })
  })
  const updateStatus = el('p', '', 'status knowledge-update-status')
  updateStatus.setAttribute('role', 'status')

  const restore = el('div', '', 'actions knowledge-restore')
  const feedback = el('p', '', 'reply-caption'); feedback.setAttribute('role', 'status')
  const status = el('p', '', 'status'); status.setAttribute('role', 'status')
  const results = el('div', '', 'knowledge-results')
  const languages = new Map<string, 'zh' | 'en'>()
  let lastQuery = ''
  let renderedResult: KnowledgeCardsResponse | undefined
  let resultRendered = false

  function renderRedline(item: KnowledgeCardsResponse['redlines'][number]) {
    const card = el('article', '', 'knowledge-card knowledge-redline')
    card.append(el('strong', '红线提醒'), el('h3', item.title), el('p', item.text, 'text'), el('small', item.evidence_ref, 'text back'))
    return card
  }

  function renderCard(card: KnowledgeCard, result: KnowledgeCardsResponse) {
    const node = el('article', '', 'knowledge-card knowledge-approved')
    const language = card.en_text && languages.get(card.evidence_ref) === 'en' ? 'en' : 'zh'
    const body = language === 'en' ? card.en_text! : card.text
    node.append(el('strong', '已核准对客'), el('h3', card.title))
    node.append(el('p', `适用条件：${card.applicability || '未标注，请核对后使用'}`, 'text back'))
    if (card.en_text) {
      const select = el('select'); select.setAttribute('aria-label', `${card.title}语言`)
      for (const [value, label] of [['zh', '中文'], ['en', '英文（已核验）']] as const) {
        const option = el('option', label); option.value = value; select.append(option)
      }
      select.value = language
      select.addEventListener('change', () => { languages.set(card.evidence_ref, select.value as 'zh' | 'en'); render(result) })
      node.append(select)
    }
    node.append(el('p', body, 'text'), el('small', card.evidence_ref, 'text back'))
    const actions = el('div', '', 'actions')
    actions.append(
      button('填入输入框', () => handlers.fill(card, body, result), true),
      button(language === 'en' ? '复制英文' : '复制中文', () => {
        void Promise.resolve(handlers.copy(body)).then(
          () => { feedback.textContent = '已复制，请核对适用条件后使用。' },
          () => { feedback.textContent = '复制失败，请手动选择文本复制。' },
        )
      }),
    )
    node.append(actions)
    return node
  }

  function render(result: KnowledgeCardsResponse) {
    renderedResult = result
    results.replaceChildren()
    for (const redline of result.redlines) results.append(renderRedline(redline))
    for (const card of result.cards) results.append(renderCard(card, result))
    if (!result.cards.length && !result.redlines.length) results.append(el('p', '没有找到已核准口径或红线提醒，可更换关键词。', 'reply-empty'))
  }

  root.append(form, shortcuts, recommend, consentNote, consent, submitToggle, submitForm, updateStatus, restore, feedback, status, results)
  return {
    root,
    render(state: KnowledgeState, canRestore: boolean) {
      if (state.query !== lastQuery) { input.value = state.query; lastQuery = state.query }
      search.disabled = state.loading
      recommend.disabled = state.loading || !state.acknowledged
      recommend.textContent = state.recommending ? '正在读取最近消息关键词…' : '按当前对话推荐'
      consent.hidden = state.acknowledged
      consentNote.hidden = state.acknowledged
      status.textContent = state.error ? (ERRORS[state.error] ?? '知识搜索失败，请重试。') : state.loading ? '正在查询已核准知识…' : ''
      status.hidden = !status.textContent
      submitToggle.disabled = Boolean(state.submittingUpdate)
      submitButton.disabled = Boolean(state.submittingUpdate)
      submitButton.textContent = state.submittingUpdate ? '正在提交…' : '提交'
      submitTitle.disabled = Boolean(state.submittingUpdate)
      submitContent.disabled = Boolean(state.submittingUpdate)
      updateStatus.textContent = state.updateError
        ? (ERRORS[state.updateError] ?? '提交失败，请稍后重试。')
        : state.updateMessage || ''
      updateStatus.hidden = !updateStatus.textContent
      restore.replaceChildren()
      if (canRestore) restore.append(button('恢复原草稿', handlers.restore))
      if (!resultRendered || state.result !== renderedResult) {
        resultRendered = true
        if (state.result) render(state.result)
        else {
          renderedResult = undefined
          results.replaceChildren(el('p', '输入关键词搜索已核准对客口径。', 'reply-empty'))
        }
      }
    },
  }
}
