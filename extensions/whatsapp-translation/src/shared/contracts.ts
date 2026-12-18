export type ApiEnvelope<TData> = {
  code: number
  data: TData
  message: string
}

export type ApiError = {
  code: number
  data?: { error_code?: string }
  message: string
}

export type StartPairingRequest = {
  browser_name: string
  browser_version: string
  device_name: string
  extension_version: string
  proposed_token_hash: string
}

export type StartPairingResponse = {
  authorize_url: string
  device_code: string
  expires_at: string
}

export type PairingStatusResponse = {
  device_id?: number
  expires_at?: string
  status: 'pending' | 'ready'
}

export type SessionResponse = {
  device_id: number
  expires_at: string
  is_admin: boolean
  real_name: string
  user_id: number
}

export type CapabilitiesResponse = {
  reply?: ReplyCapabilities
  ai_config_version: number
  daily_input_chars: number
  directions: string[]
  max_text_chars: number
  min_extension_version: string
  rate_per_minute: number
  source_languages: string[]
  target_languages: string[]
}

export type TranslationRequest = {
  direction: 'incoming' | 'outgoing'
  request_id: string
  source_language: string
  target_language: string
  text: string
}

export type TranslationResponse = {
  back_translation?: string | null
  detected_source_language: string
  model_log_id: number
  request_id: string
  translated_text: string
}

export type PairingState = {
  deviceCode: string
  authorizeUrl: string
  status: 'pending' | 'ready'
}

export type Capabilities = {
  incomingTranslation: boolean
  outgoingTranslation: boolean
}

export type Session = {
  capabilities: Capabilities
  deviceId: number
  expiresAt: string
  minExtensionVersion: string
  realName: string
}

export type TranslationResult = {
  backTranslation?: string
  sourceLanguage: string
  translation: string
}

export const TARGET_LANGUAGES = ['zh-CN', 'en', 'es', 'fr', 'ar', 'ja', 'de', 'nl', 'sv'] as const
export type TargetLanguage = (typeof TARGET_LANGUAGES)[number]
export const DEFAULT_OUTGOING_LANGUAGE: TargetLanguage = 'en'

export const LANGUAGE_LABELS: Record<string, string> = {
  ar: '阿拉伯语（العربية）',
  de: '德语（Deutsch）',
  en: '英语（English）',
  es: '西班牙语（Español）',
  fr: '法语（Français）',
  ja: '日语（日本語）',
  nl: '荷兰语（Nederlands）',
  sv: '瑞典语（Svenska）',
  'zh-CN': '中文',
}

export function languageLabel(code: string): string {
  return LANGUAGE_LABELS[code] ?? code
}

export type AutoReplySchedule = { start: string; end: string; days: number[] }
export type AutoReplyPolicy = { blocked: boolean; allowlisted: boolean; allowlistEnabled: boolean; schedule: AutoReplySchedule | null }

export type RuntimeRequest =
  | { type: 'knowledge/search'; query: string; source: 'manual' | 'conversation' }
  | { type: 'knowledge/update-item'; payload: KnowledgeUpdateRequest }
  | { type: 'reply/memory'; payload: import('./replyMemory').MemoryCommand }
  | { type: 'reply/suggest'; payload: ReplyRequest }
  | { type: 'reply/capabilities' }
  | { type: 'reply/disclosure'; acknowledged?: true }
  | { type: 'reply/auto-policy/get'; chatTitle: string }
  | { type: 'reply/auto-policy/set-chat'; chatTitle: string; list: 'block' | 'allow'; value: boolean }
  | { type: 'reply/auto-policy/set-allowlist-enabled'; enabled: boolean }
  | { type: 'reply/auto-policy/set-schedule'; schedule: AutoReplySchedule | null }
  | { type: 'pairing/start' }
  | { type: 'pairing/resume' }
  | { type: 'session/refresh' }
  | { type: 'preferences/get' }
  | { type: 'preferences/set'; enabled: boolean; targetLanguage: string }
  | { type: 'capabilities/get' }
  | { type: 'chat-language/get'; chatTitle: string }
  | { type: 'chat-language/set'; chatTitle: string; targetLanguage: string }
  | { type: 'reply/memory-binding/get'; chatTitle: string }
  | { type: 'reply/memory-binding/set'; chatTitle: string; inquiryId: string | null }
  | { type: 'translation/incoming'; request_id: string; source_language: 'auto'; target_language: string; text: string }
  | { type: 'translation/outgoing'; request_id: string; sourceLanguage: string; targetLanguage: string; text: string }

export type RuntimeResponse =
  | { type: 'knowledge/search'; result: KnowledgeCardsResponse }
  | { type: 'knowledge/update-item'; result: { id: number } }
  | { type: 'reply/memory'; result: import('./replyMemory').MemoryResult }
  | { type: 'reply/suggest'; result: ReplyResponse }
  | { type: 'reply/capabilities'; reply?: ReplyCapabilities }
  | { type: 'reply/disclosure'; acknowledged: boolean }
  | { type: 'reply/auto-policy/get'; blocked: boolean; allowlisted: boolean; allowlistEnabled: boolean; schedule: AutoReplySchedule | null }
  | { type: 'reply/auto-policy/set-chat' }
  | { type: 'reply/auto-policy/set-allowlist-enabled' }
  | { type: 'reply/auto-policy/set-schedule' }
  | { type: 'pairing/start'; state: PairingState }
  | { type: 'pairing/resume'; state: PairingState | null }
  | { type: 'session/refresh'; session: Session }
  | { type: 'preferences/get'; enabled: boolean; targetLanguage: string }
  | { type: 'preferences/set' }
  | { type: 'capabilities/get'; capabilities: Capabilities }
  | { type: 'chat-language/get'; targetLanguage: string }
  | { type: 'chat-language/set'; targetLanguage: string }
  | { type: 'reply/memory-binding/get'; inquiryId: string | null }
  | { type: 'reply/memory-binding/set' }
  | { type: 'translation/incoming'; translation: string; sourceLanguage: string }
  | { type: 'translation/outgoing'; translation: string; sourceLanguage: string; backTranslation?: string }
  | { type: 'error'; message: string }

export function mapStartPairing(response: StartPairingResponse): PairingState {
  return {
    deviceCode: response.device_code,
    authorizeUrl: response.authorize_url,
    status: 'pending',
  }
}

export type KnowledgeCard = {
  title: string
  text: string
  applicability: string
  en_text?: string
  evidence_ref: string
  content_hash: string
}
export type KnowledgeRedline = {
  title: string
  text: string
  evidence_ref: string
  content_hash: string
}
export type KnowledgeCardsResponse = {
  cards: KnowledgeCard[]
  redlines: KnowledgeRedline[]
}
export type KnowledgeSearchSource = 'manual' | 'conversation'

export type KnowledgeUpdateRequest = {
  title: string
  content: string
  document_id?: number | null
}

export type KnowledgeUpdateResult = { id: number }

export type ReplyCapabilities = {
  auto_reply_enabled?: boolean
  history_enabled?: boolean
  available: boolean
  max_messages: number
  default_messages: number
  max_context_chars: number
  max_draft_chars: number
  max_goal_chars: number
  timeout_seconds: number
  memory_enabled?: boolean
  memory_retention_days?: number
}
export type ReplyStyle = 'default' | 'shorter' | 'softer' | 'alternative'
export type MustAskProgress = {
  items: { key: string; label: string; status: 'collected' | 'declined' | 'pending' }[]
  next_key: string | null
}
export type ReplyRequest = {
  mode?: 'draft' | 'auto'
  request_id: string
  conversation_epoch: string
  context_version: number
  draft_version: number
  messages: { role: 'customer' | 'salesperson'; text: string; timestamp?: string; quoted_text?: string; kind?: 'text' | 'media' | 'unknown' }[]
  context_scope: { requested_limit: number; history_status?: string; truncated: boolean; omitted_media: boolean; latest_visible: boolean }
  draft_intent: string
  target_language: 'auto' | TargetLanguage
  fallback_language: TargetLanguage
  style: ReplyStyle
  goal: string
  detected_language?: string
  memory_conversation_id?: string | null
  memory_revision?: number
}
export type ReplyResponse = Pick<ReplyRequest, 'request_id' | 'conversation_epoch' | 'context_version' | 'draft_version'> & {
  auto_action?: 'reply' | 'wait' | 'handoff' | null
  reply_segments?: string[]
  memory_error?: string | null
  context_processing?: string
  status: 'ready' | 'needs_confirmation' | 'insufficient_context'
  reply_language: TargetLanguage
  reply_text: string
  meaning_zh: string
  rationale_zh: string
  sources: { document_id: number; revision_id: number; version_no: number; section: string; title: string }[]
  claims: { text: string; source_index: number; quote: string }[]
  risk_flags: string[]
  missing_information: string[]
  must_ask?: MustAskProgress | null
  action?: import('./replyMemory').ReplyAction | null
  memory_conversation_id?: string | null
  memory_revision?: number
  memory_update?: import('./replyMemory').InquiryEntry[]
  handoff?: import('./replyMemory').HandoffSummary
  materials?: { document_id: number; revision_id: number; title: string; text: string; applicability: string }[]
}
