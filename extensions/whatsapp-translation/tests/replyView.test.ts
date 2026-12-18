// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { createReplyView, REPLY_COPY } from '@/content/replyView'
import { REPLY_ERROR_CODES } from '@/shared/replyCodes'

it('localizes every stable reply activation and validation error code', () => {
  for (const code of REPLY_ERROR_CODES) expect(REPLY_COPY[code], code).toMatch(/[\u4e00-\u9fff]/u)
})
it('renders model text literally, localizes risk flags, and makes needs_confirmation unfillable', () => {
  const host = document.createElement('div'); document.body.append(host)
  const shadow = host.attachShadow({ mode: 'closed' })
  const handlers = { generate: vi.fn(), change: vi.fn(), close: vi.fn(), cancel: vi.fn(), fill: vi.fn(), restore: vi.fn() }
  const view = createReplyView(shadow, handlers)
  view.render({ open: true, busy: false, canRestore: false, result: {
    request_id: 'synthetic', conversation_epoch: 'synthetic', context_version: 0, draft_version: 0,
    status: 'needs_confirmation', reply_language: 'en', reply_text: '<img src=x onerror=alert(1)>', meaning_zh: '中文含义',
    rationale_zh: '需要确认', sources: [], claims: [], risk_flags: ['knowledge_unavailable'], missing_information: ['产品尺寸'],
  } })
  expect(shadow.querySelector('img')).toBeNull()
  expect(shadow.textContent).toContain('<img src=x onerror=alert(1)>')
  expect(shadow.textContent).toContain('未取得可用知识依据')
  expect(shadow.textContent).not.toContain('knowledge_unavailable')
  expect([...shadow.querySelectorAll('button')].some(b => b.textContent === '填入输入框')).toBe(false)
  const goal = shadow.querySelector('textarea')!
  goal.value = 'New goal'; goal.dispatchEvent(new Event('input'))
  expect(handlers.change).toHaveBeenCalledTimes(1)
  expect(handlers.generate).not.toHaveBeenCalled()
})

it('renders inquiry checklist progress and marks the next pending item as literal text', () => {
  const host = document.createElement('div'); document.body.append(host)
  const shadow = host.attachShadow({ mode: 'closed' })
  const handlers = { generate: vi.fn(), change: vi.fn(), close: vi.fn(), cancel: vi.fn(), fill: vi.fn(), restore: vi.fn() }
  const view = createReplyView(shadow, handlers)
  const innerHTML = vi.spyOn(Element.prototype, 'innerHTML', 'set')
  try {
    view.render({ open: true, busy: false, canRestore: false, result: {
      request_id: 'synthetic', conversation_epoch: 'synthetic', context_version: 0, draft_version: 0,
      status: 'ready', reply_language: 'en', reply_text: 'Synthetic reply', meaning_zh: '中文含义',
      rationale_zh: '理由', sources: [], claims: [], risk_flags: [], missing_information: [],
      must_ask: { next_key: 'gamma', items: [
        { key: 'alpha', label: '<img src=x onerror=alert(1)>', status: 'collected' },
        { key: 'beta', label: 'Beta', status: 'declined' },
        { key: 'gamma', label: 'Gamma', status: 'pending' },
      ] },
    } })
    expect(innerHTML).not.toHaveBeenCalled()
  } finally { innerHTML.mockRestore() }
  expect(shadow.querySelector('img')).toBeNull()
  expect(shadow.querySelector('.must-ask')?.textContent).toContain('已获取 1 · 已拒答 1 · 待问 1')
  expect(shadow.querySelector('.must-ask')?.textContent).toContain('<img src=x onerror=alert(1)>')
  const rows = [...shadow.querySelectorAll<HTMLElement>('.must-ask-item')]
  expect(rows.map(row => row.dataset.status)).toEqual(['collected', 'declined', 'pending'])
  expect(rows[2].classList.contains('next')).toBe(true)
  expect(rows[2].textContent).toContain('下一项')
})

it.each([undefined, null])('does not render checklist progress for an old or empty backend field (%s)', mustAsk => {
  const host = document.createElement('div'); document.body.append(host)
  const shadow = host.attachShadow({ mode: 'closed' })
  const handlers = { generate: vi.fn(), change: vi.fn(), close: vi.fn(), cancel: vi.fn(), fill: vi.fn(), restore: vi.fn() }
  const view = createReplyView(shadow, handlers)
  expect(() => view.render({ open: true, busy: false, canRestore: false, result: {
    request_id: 'synthetic', conversation_epoch: 'synthetic', context_version: 0, draft_version: 0,
    status: 'ready', reply_language: 'en', reply_text: 'Synthetic reply', meaning_zh: '中文含义',
    rationale_zh: '理由', sources: [], claims: [], risk_flags: [], missing_information: [], must_ask: mustAsk,
  } })).not.toThrow()
  expect(shadow.querySelector('.must-ask-list')).toBeNull()
  expect(shadow.querySelector('.must-ask')?.textContent).toBe('')
})

it('keeps settings and generation intact when switching accessible tabs', () => {
  const host = document.createElement('div'); document.body.append(host)
  const shadow = host.attachShadow({ mode: 'closed' })
  const handlers = { generate: vi.fn(), change: vi.fn(), close: vi.fn(), cancel: vi.fn(), fill: vi.fn(), restore: vi.fn() }
  const view = createReplyView(shadow, handlers)
  view.render({ open: true, busy: false, canRestore: false })
  const tabs = [...shadow.querySelectorAll<HTMLButtonElement>('[role="tab"]')]
  const panels = [...shadow.querySelectorAll<HTMLElement>('[role="tabpanel"]')]
  expect(panels.map(p => p.hidden)).toEqual([false, true, true, true])
  const goal = shadow.querySelector('textarea')!; goal.value = 'Keep this goal'
  tabs[1].click()
  expect(panels.map(p => p.hidden)).toEqual([true, false, true, true])
  view.render({ open: true, busy: true, canRestore: false })
  expect(tabs[1].getAttribute('aria-selected')).toBe('true')
  tabs[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }))
  expect(panels.map(p => p.hidden)).toEqual([true, true, true, false])
  expect(view.options().goal).toBe('Keep this goal')
  expect(handlers.generate).not.toHaveBeenCalled()
  expect(handlers.change).not.toHaveBeenCalled()
})
