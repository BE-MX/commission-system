import type { KnowledgeCard, KnowledgeCardsResponse, KnowledgeRedline } from '@/shared/contracts'

export const MAX_KNOWLEDGE_QUERY_CHARS = 200
const MAX_TEXT_CHARS = 120_000
const HASH = /^[a-f0-9]{64}$/u
const text = (value: unknown, max: number) => typeof value === 'string' && value.length <= max

export function validKnowledgeQuery(value: unknown): value is string {
  return typeof value === 'string' && value.length <= MAX_KNOWLEDGE_QUERY_CHARS
}

function validCard(value: unknown): value is KnowledgeCard {
  if (!value || typeof value !== 'object') return false
  const card = value as KnowledgeCard
  return text(card.title, 500) && text(card.text, MAX_TEXT_CHARS) && !!card.text.trim()
    && text(card.applicability, 240)
    && (card.en_text === undefined || (text(card.en_text, MAX_TEXT_CHARS) && !!card.en_text.trim()))
    && text(card.evidence_ref, 200) && text(card.content_hash, 64) && HASH.test(card.content_hash)
}

function validRedline(value: unknown): value is KnowledgeRedline {
  if (!value || typeof value !== 'object') return false
  const redline = value as KnowledgeRedline
  return text(redline.title, 500) && text(redline.text, MAX_TEXT_CHARS) && !!redline.text.trim()
    && text(redline.evidence_ref, 200) && text(redline.content_hash, 64) && HASH.test(redline.content_hash)
}

export function validKnowledgeCardsResponse(value: unknown): value is KnowledgeCardsResponse {
  if (!value || typeof value !== 'object') return false
  const result = value as KnowledgeCardsResponse
  return Array.isArray(result.cards) && result.cards.length <= 10 && result.cards.every(validCard)
    && Array.isArray(result.redlines) && result.redlines.length <= 3 && result.redlines.every(validRedline)
}
