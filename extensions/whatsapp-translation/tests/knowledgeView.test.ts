// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { createKnowledgeView } from '@/content/knowledgeView'
import type { KnowledgeHandlers } from '@/content/knowledgeView'
import type { KnowledgeCardsResponse } from '@/shared/contracts'

const result: KnowledgeCardsResponse = {
  redlines: [{ title: 'Refund redline', text: '<img src=x onerror=alert(1)> never promise refunds', evidence_ref: 'knowledge:1:1:0', content_hash: 'a'.repeat(64) }],
  cards: [
    { title: 'Sample fee', text: '样品费可在首单抵扣。', applicability: '<img src=x onerror=alert(1)> 仅限首单', evidence_ref: 'knowledge:1:1:1', content_hash: 'b'.repeat(64) },
    { title: 'MOQ', text: '起订量为 500。', applicability: '500 件起订', en_text: 'The minimum order quantity is 500.', evidence_ref: 'knowledge:1:1:2', content_hash: 'c'.repeat(64) },
  ],
}

function setup() {
  const handlers: KnowledgeHandlers = { search: vi.fn(), recommend: vi.fn(), acknowledge: vi.fn(), fill: vi.fn(), restore: vi.fn(), copy: vi.fn(), submitUpdate: vi.fn() }
  const view = createKnowledgeView(document, handlers, 'Synthetic data notice')
  return { view, handlers }
}

it('keeps recommendation disabled until the existing disclosure is acknowledged', () => {
  const { view } = setup()
  view.render({ query: '', loading: false, recommending: false, acknowledged: false }, false)
  const recommend = [...view.root.querySelectorAll('button')].find(button => button.textContent === '按当前对话推荐')!
  expect(recommend.disabled).toBe(true)
  expect(view.root.textContent).toContain('Synthetic data notice')
  expect(view.root.textContent).toContain('输入关键词搜索已核准对客口径')
})

it('renders redlines first with no actions and approved cards with fill/copy only', () => {
  const { view, handlers } = setup()
  view.render({ query: 'sample', loading: false, recommending: false, acknowledged: true, result }, true)
  const articles = [...view.root.querySelectorAll('.knowledge-card')]
  expect(articles[0].classList.contains('knowledge-redline')).toBe(true)
  expect(articles[0].querySelectorAll('button')).toHaveLength(0)
  expect(view.root.querySelector('img')).toBeNull()
  expect(view.root.textContent).toContain('<img src=x onerror=alert(1)>')

  const sample = articles.find(article => article.querySelector('h3')?.textContent === 'Sample fee')!
  expect(sample.textContent).toContain('适用条件：<img src=x onerror=alert(1)> 仅限首单')
  expect(sample.querySelector('select')).toBeNull()
  expect([...sample.querySelectorAll('button')].map(button => button.textContent)).toEqual(['填入输入框', '复制中文'])
  const moq = articles.find(article => article.querySelector('h3')?.textContent === 'MOQ')!
  const select = moq.querySelector('select')!
  select.value = 'en'; select.dispatchEvent(new Event('change'))
  const updatedMoq = [...view.root.querySelectorAll('.knowledge-approved')].find(article => article.querySelector('h3')?.textContent === 'MOQ')!
  expect([...updatedMoq.querySelectorAll('button')].map(button => button.textContent)).toEqual(['填入输入框', '复制英文'])
  ;[...updatedMoq.querySelectorAll('button')].find(button => button.textContent === '填入输入框')!.click()
  expect(handlers.fill).toHaveBeenCalledWith(result.cards[1], 'The minimum order quantity is 500.', result)
  expect([...view.root.querySelectorAll('button')].some(button => button.textContent === '恢复原草稿')).toBe(true)
})

it('keeps result nodes and focus until the result data changes', () => {
  const { view } = setup()
  document.body.append(view.root)
  const state = { query: 'sample', loading: false, recommending: false, acknowledged: true, result }
  view.render(state, false)
  const initial = view.root.querySelector('.knowledge-results')!.firstElementChild
  const fill = [...view.root.querySelectorAll('button')].find(button => button.textContent === '填入输入框')!
  fill.focus()

  view.render({ ...state, query: 'sample fee', loading: true }, false)
  expect(view.root.querySelector('.knowledge-results')!.firstElementChild).toBe(initial)
  expect(document.activeElement).toBe(fill)

  view.render({ ...state, result: { ...result, cards: [...result.cards] } }, false)
  expect(view.root.querySelector('.knowledge-results')!.firstElementChild).not.toBe(initial)
  view.root.remove()
})

it('submits a manual search once and never recommends automatically', () => {
  const { view, handlers } = setup()
  view.render({ query: '', loading: false, recommending: false, acknowledged: true }, false)
  const input = view.root.querySelector('input')!
  input.value = 'sample'
  view.root.querySelector<HTMLButtonElement>('.knowledge-search button')!.click()
  expect(handlers.search).toHaveBeenCalledOnce()
  expect(handlers.search).toHaveBeenCalledWith('sample')
  expect(handlers.recommend).not.toHaveBeenCalled()
})

it('clears and collapses the submit form after a successful update submission', async () => {
  const submitUpdate = vi.fn().mockResolvedValue(true)
  const view = createKnowledgeView(document, {
    search: vi.fn(), recommend: vi.fn(), acknowledge: vi.fn(), fill: vi.fn(), restore: vi.fn(), copy: vi.fn(), submitUpdate,
  }, 'Synthetic data notice')
  view.render({ query: '', loading: false, recommending: false, acknowledged: true }, false)
  const toggle = [...view.root.querySelectorAll('button')].find(button => button.textContent === '提交给管理员')!
  toggle.click()
  const form = view.root.querySelector<HTMLFormElement>('.knowledge-submit-form')!
  const title = form.querySelector<HTMLInputElement>('input')!
  const content = form.querySelector<HTMLTextAreaElement>('textarea')!
  title.value = '新口径'
  content.value = '业务员手动填写的合成内容'

  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await Promise.resolve()

  expect(submitUpdate).toHaveBeenCalledWith('新口径', '业务员手动填写的合成内容')
  expect(title.value).toBe('')
  expect(content.value).toBe('')
  expect(form.hidden).toBe(true)
})

it('renders a manual submit entry and sends only the typed title and content as text', () => {
  const { view, handlers } = setup()
  view.render({ query: '', loading: false, recommending: false, acknowledged: true }, false)
  const toggle = [...view.root.querySelectorAll('button')].find(button => button.textContent === '提交给管理员')!
  toggle.click()
  const form = view.root.querySelector<HTMLFormElement>('.knowledge-submit-form')!
  expect(form.hidden).toBe(false)
  const title = form.querySelector<HTMLInputElement>('input')!
  const content = form.querySelector<HTMLTextAreaElement>('textarea')!
  title.value = '<img src=x onerror=alert(1)> 新口径'
  content.value = '业务员手动填写的合成内容'
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  expect(handlers.submitUpdate).toHaveBeenCalledWith('<img src=x onerror=alert(1)> 新口径', '业务员手动填写的合成内容')
  expect(handlers.search).not.toHaveBeenCalled()
  expect(handlers.recommend).not.toHaveBeenCalled()
  expect(view.root.querySelector('img')).toBeNull()
  expect(view.root.textContent).toContain('请勿粘贴客户联系方式')
})
