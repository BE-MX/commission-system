import type { KnowledgeCardsResponse, KnowledgeSearchSource } from '@/shared/contracts'
import { MAX_KNOWLEDGE_QUERY_CHARS, validKnowledgeCardsResponse, validKnowledgeQuery, validKnowledgeUpdateRequest } from '@/shared/knowledgeValidation'
import type { ReplyContext, ReplyContextLimits } from '@/whatsapp/replyContext'

export type KnowledgeState = {
  query: string
  result?: KnowledgeCardsResponse
  loading: boolean
  recommending: boolean
  acknowledged: boolean
  error?: string
  submittingUpdate?: boolean
  updateMessage?: string
  updateError?: string
}

type KnowledgeBridge = {
  disclosure: () => Promise<boolean>
  acknowledge: () => Promise<boolean>
  search: (query: string, source: KnowledgeSearchSource) => Promise<KnowledgeCardsResponse>
  submitUpdate: (title: string, content: string) => Promise<{ id: number }>
}

const STOPWORDS = new Set('a an the and or of to for from in on at by with is are was were be been being do does did have has had i we you your our it its this that these those what which how any all as so can could would should thank thanks please'.split(' '))
const ASCII_TERM = /[\w#-]{2,80}/gu
const CJK_RUN = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+/gu

/** Recent-message terms only; raw message text never leaves the page. */
export function extractKnowledgeKeywords(messages: readonly { text: string }[]): string {
  const terms: string[] = []
  const seen = new Set<string>()
  for (const message of [...messages].reverse()) {
    const folded = message.text.toLowerCase()
    const candidates = [
      ...(folded.match(ASCII_TERM) ?? []).filter(term => !STOPWORDS.has(term)),
      ...(folded.match(CJK_RUN) ?? []).flatMap(run => Array.from({ length: Math.max(0, run.length - 1) }, (_, index) => run.slice(index, index + 2))),
    ]
    for (const term of candidates) {
      if (seen.has(term)) continue
      seen.add(term)
      terms.push(term)
      if (terms.length >= 24) return terms.join(' ').slice(0, MAX_KNOWLEDGE_QUERY_CHARS).trim()
    }
  }
  return terms.join(' ').slice(0, MAX_KNOWLEDGE_QUERY_CHARS).trim()
}

export function createKnowledgeAssistant(adapter: {
  inspectChat: () => { kind: string }
  collectReplyContext: (limit: number, limits: ReplyContextLimits) => ReplyContext
}, bridge: KnowledgeBridge, changed: (state: KnowledgeState) => void) {
  let operation = 0
  let submitSequence = 0
  let state: KnowledgeState = { query: '', loading: false, recommending: false, acknowledged: false, submittingUpdate: false }
  const paint = () => changed({ ...state })
  const errorCode = (error: unknown) => error instanceof Error ? error.message : 'knowledge_search_failed'

  async function execute(query: string, source: KnowledgeSearchSource, current: number) {
    const clean = query.trim()
    state = { ...state, query: clean, loading: true, recommending: source === 'conversation', error: undefined }
    paint()
    try {
      if (!validKnowledgeQuery(clean)) throw new Error('knowledge_query_too_long')
      if (!clean) {
        if (current === operation) state.result = { cards: [], redlines: [] }
        return
      }
      const result = await bridge.search(clean, source)
      if (current !== operation) return
      if (!validKnowledgeCardsResponse(result)) throw new Error('knowledge_invalid_response')
      state.result = result
    } catch (error) {
      if (current === operation) state.error = errorCode(error)
    } finally {
      if (current === operation) {
        state.loading = false
        state.recommending = false
        paint()
      }
    }
  }

  return {
    getState: () => state,
    refresh: () => paint(),
    isCurrentResult: (result: KnowledgeCardsResponse) => state.result === result,
    async open() {
      try {
        const acknowledged = await bridge.disclosure()
        state.acknowledged = acknowledged
        paint()
      } catch (error) {
        state.error = errorCode(error)
        paint()
      }
    },
    close() {
      operation += 1
      submitSequence += 1
      state = { ...state, loading: false, recommending: false, result: undefined, error: undefined, submittingUpdate: false, updateMessage: undefined, updateError: undefined }
      paint()
    },
    chatChanged() {
      operation += 1
      submitSequence += 1
      state = { query: '', loading: false, recommending: false, acknowledged: state.acknowledged, result: undefined, error: undefined, submittingUpdate: false, updateMessage: undefined, updateError: undefined }
      paint()
    },
    async acknowledge() {
      try {
        const acknowledged = await bridge.acknowledge()
        state.acknowledged = acknowledged
        state.error = acknowledged ? undefined : 'reply_disclosure_required'
        paint()
        return acknowledged
      } catch (error) {
        state.error = errorCode(error)
        paint()
        return false
      }
    },
    async submitUpdate(title: string, content: string) {
      const currentSubmit = ++submitSequence
      const payload = { title: title.trim(), content: content.trim() }
      state = { ...state, submittingUpdate: true, updateMessage: undefined, updateError: undefined }
      paint()
      try {
        if (!validKnowledgeUpdateRequest(payload)) throw new Error('knowledge_update_invalid_request')
        await bridge.submitUpdate(payload.title, payload.content)
        if (currentSubmit !== submitSequence) return false
        state = { ...state, submittingUpdate: false, updateMessage: '已提交给管理员，请勿粘贴客户联系方式。' }
        paint()
        return true
      } catch (error) {
        if (currentSubmit === submitSequence) {
          state = { ...state, submittingUpdate: false, updateError: errorCode(error) }
          paint()
        }
        return false
      }
    },
    search(query: string) {
      const current = ++operation
      return execute(query, 'manual', current)
    },
    async recommend() {
      const current = ++operation
      state = { ...state, loading: true, recommending: true, error: undefined }
      paint()
      try {
        const acknowledged = await bridge.disclosure()
        if (current !== operation) return
        state.acknowledged = acknowledged
        if (!acknowledged) throw new Error('reply_disclosure_required')
        if (adapter.inspectChat().kind !== 'direct') throw new Error('chat_unsupported')
        const context = adapter.collectReplyContext(20, { maxMessages: 20, maxChars: 12_000 })
        if (current !== operation) return
        const query = extractKnowledgeKeywords(context.messages.slice(-20))
        if (!query) throw new Error('knowledge_no_keywords')
        await execute(query, 'conversation', current)
      } catch (error) {
        if (current === operation) {
          state.loading = false
          state.recommending = false
          state.error = errorCode(error)
          paint()
        }
      }
    },
  }
}
