export const DISCLOSURE_COLUMN_DEFS = [
  { key: 'document_title', label: '文档与段落' },
  { key: 'library_name', label: '知识库' },
  { key: 'purpose', label: '用途' },
  { key: 'status', label: '状态' },
  { key: 'authorities', label: '对客授权' },
  { key: 'updated_at', label: '更新时间' },
]

export const DISCLOSURE_STATUS_OPTIONS = [
  { value: '', label: '全部状态' },
  { value: 'needs_review', label: '待重审' },
  { value: 'active', label: '已生效' },
  { value: 'returned', label: '已退回' },
  { value: 'blocked', label: '已熔断' },
  { value: 'retired', label: '已退役' },
]

export function disclosureStatusMeta(status) {
  switch (status) {
    case 'active':
      return { tone: 'success', text: '已生效' }
    case 'needs_review':
      return { tone: 'warning', text: '待重审' }
    case 'returned':
      return { tone: 'info', text: '已退回' }
    case 'blocked':
      return { tone: 'danger', text: '已熔断' }
    default:
      return { tone: 'info', text: '已退役' }
  }
}

export function parseAliasText(raw) {
  return String(raw || '')
    .split(/[,，\n]+/)
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, 20)
}

export function canApproveRow(row) {
  if (!row || row.is_current_published === false) return false
  return ['needs_review', 'returned', 'blocked'].includes(row.status)
}

export function canReturnRow(row) {
  if (!row || row.is_current_published === false) return false
  return ['needs_review', 'active', 'blocked'].includes(row.status)
}

export function canBlockRow(row) {
  if (!row || row.is_current_published === false) return false
  return !['blocked', 'retired'].includes(row.status)
}
