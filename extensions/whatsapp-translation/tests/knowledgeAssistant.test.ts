import { expect, it, vi } from 'vitest'
import { createKnowledgeAssistant, extractKnowledgeKeywords } from '@/content/knowledgeAssistant'
import type { KnowledgeCardsResponse } from '@/shared/contracts'

const empty: KnowledgeCardsResponse = { cards: [], redlines: [] }

function setup(acknowledged = false) {
  const context = {
    messages: [{ role: 'customer' as const, text: 'Can I get a free sample for #613?' }],
    context_scope: { requested_limit: 20 as const, truncated: false, omitted_media: false, latest_visible: false },
    loadedCount: 1, skippedUnknown: false, range: '1–1',
  }
  const adapter = {
    inspectChat: vi.fn(() => ({ kind: 'direct' })),
    collectReplyContext: vi.fn(() => context),
  }
  const bridge = {
    disclosure: vi.fn(async () => acknowledged),
    acknowledge: vi.fn(async () => true),
    search: vi.fn(async (_query: string, _source: 'manual' | 'conversation') => empty),
    submitUpdate: vi.fn(async (_title: string, _content: string) => ({ id: 1 })),
  }
  const changed = vi.fn()
  const assistant = createKnowledgeAssistant(adapter, bridge, changed)
  return { assistant, adapter, bridge, changed }
}

it('does not read chat content on open or manual search', async () => {
  const s = setup(true)
  await s.assistant.open()
  expect(s.adapter.collectReplyContext).not.toHaveBeenCalled()
  expect(s.bridge.search).not.toHaveBeenCalled()
  await s.assistant.search('sample')
  expect(s.adapter.collectReplyContext).not.toHaveBeenCalled()
  expect(s.bridge.search).toHaveBeenCalledWith('sample', 'manual')
})

it('submits only manual input without reading chat context or invoking search', async () => {
  const s = setup(true)
  await expect(s.assistant.submitUpdate('  合成标题  ', '  合成建议  ')).resolves.toBe(true)
  expect(s.bridge.submitUpdate).toHaveBeenCalledWith('合成标题', '合成建议')
  expect(s.adapter.collectReplyContext).not.toHaveBeenCalled()
  expect(s.bridge.search).not.toHaveBeenCalled()
  expect(s.assistant.getState()).toMatchObject({ submittingUpdate: false, updateMessage: '已提交给管理员，请勿粘贴客户联系方式。' })
})

it('rejects an empty manual submission before calling the backend', async () => {
  const s = setup(true)
  await expect(s.assistant.submitUpdate(' ', '内容')).resolves.toBe(false)
  expect(s.bridge.submitUpdate).not.toHaveBeenCalled()
  expect(s.assistant.getState().updateError).toBe('knowledge_update_invalid_request')
})

it('keeps a successful manual submission when a search starts before it returns', async () => {
  const s = setup(true)
  let resolve!: (value: { id: number }) => void
  s.bridge.submitUpdate.mockImplementationOnce(() => new Promise(done => { resolve = done }))
  const pending = s.assistant.submitUpdate('标题', '内容')
  await vi.waitFor(() => expect(s.bridge.submitUpdate).toHaveBeenCalledOnce())
  await s.assistant.search('sample')
  resolve({ id: 1 })
  await expect(pending).resolves.toBe(true)
  expect(s.assistant.getState().updateMessage).toContain('已提交给管理员')
})

it('refuses recommendation before consent without reading chat content', async () => {
  const s = setup(false)
  await s.assistant.recommend()
  expect(s.adapter.collectReplyContext).not.toHaveBeenCalled()
  expect(s.bridge.search).not.toHaveBeenCalled()
  expect(s.assistant.getState()).toMatchObject({ acknowledged: false, loading: false, error: 'reply_disclosure_required' })
})

it('reads recent messages only after explicit recommendation and sends keywords, not the transcript', async () => {
  const s = setup(false)
  await s.assistant.acknowledge()
  s.bridge.disclosure.mockResolvedValue(true)
  await s.assistant.recommend()
  expect(s.adapter.collectReplyContext).toHaveBeenCalledOnce()
  expect(s.bridge.search).toHaveBeenCalledOnce()
  const [query, source] = s.bridge.search.mock.calls[0]
  expect(source).toBe('conversation')
  expect(query).toContain('sample')
  expect(query).toContain('#613')
  expect(query).not.toContain('Can I get')
  expect(query.length).toBeLessThanOrEqual(200)
})

it('drops a late recommendation after the chat changes', async () => {
  const s = setup(true)
  let resolve!: (value: KnowledgeCardsResponse) => void
  s.bridge.search.mockImplementationOnce(() => new Promise(done => { resolve = done }))
  const pending = s.assistant.recommend()
  await vi.waitFor(() => expect(s.bridge.search).toHaveBeenCalledOnce())
  s.assistant.chatChanged()
  resolve({ cards: [{ title: 'Late', text: 'Late', applicability: '', evidence_ref: 'knowledge:1:1:0', content_hash: 'a'.repeat(64) }], redlines: [] })
  await pending
  expect(s.assistant.getState().result).toBeUndefined()
  expect(s.assistant.getState().query).toBe('')
})

it('extracts bounded recent ASCII and CJK terms', () => {
  const query = extractKnowledgeKeywords([{ text: '请确认交期和样品费' }, { text: 'MOQ for #613 please' }])
  expect(query).toContain('moq')
  expect(query).toContain('#613')
  expect(query).toContain('交期')
  expect(query).not.toContain('please')
  expect(query.length).toBeLessThanOrEqual(200)
})
