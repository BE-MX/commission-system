export const KNOWLEDGE_UPDATE_CHANGED_EVENT = 'ark-knowledge-updates-changed'

export function notifyKnowledgeUpdatesChanged() {
  window.dispatchEvent(new Event(KNOWLEDGE_UPDATE_CHANGED_EVENT))
}
