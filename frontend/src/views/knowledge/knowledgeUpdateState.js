export const KNOWLEDGE_UPDATE_SOURCES = {
  announcement: { label: '公告', tagType: 'warning' },
  minutes: { label: '周会纪要', tagType: 'info' },
  staff: { label: '业务员提交', tagType: 'primary' },
}

export const KNOWLEDGE_UPDATE_STATUSES = {
  open: { label: '待处理', tagType: 'warning' },
  done: { label: '已处理', tagType: 'success' },
  ignored: { label: '已忽略', tagType: 'info' },
}

export function knowledgeUpdateSource(value) {
  return KNOWLEDGE_UPDATE_SOURCES[value] || { label: value || '未知', tagType: 'info' }
}

export function knowledgeUpdateStatus(value) {
  return KNOWLEDGE_UPDATE_STATUSES[value] || { label: value || '未知', tagType: 'info' }
}

export function knowledgeUpdateTargetDocument(item) {
  const explicit = Number(item?.document_id)
  if (Number.isSafeInteger(explicit) && explicit > 0) return explicit
  const suggested = item?.suggested_refs?.find(ref => Number(ref?.document_id) > 0)
  return suggested ? Number(suggested.document_id) : null
}

export function knowledgeUpdateAffectedDocuments(item) {
  const documents = new Map()
  for (const ref of item?.suggested_refs || []) {
    const id = Number(ref?.document_id)
    if (!Number.isSafeInteger(id) || id <= 0) continue
    if (!documents.has(id)) documents.set(id, { id, title: ref.title || `文档 #${id}` })
  }
  return [...documents.values()]
}
