/** Pure presentation helpers for Knowledge Coverage & Visibility Diagnosis (KH-4). */

export const DIAGNOSIS_LIBRARY_COLUMNS = [
  { key: 'name', label: '知识库', visible: true },
  { key: 'category', label: '库类型', visible: true },
  { key: 'visibility', label: '可见范围', visible: true },
  { key: 'access_status', label: '检索与可读性', visible: true },
  { key: 'published_doc_count', label: '发布文档', visible: true },
  { key: 'section_count', label: '有效段落', visible: true },
  { key: 'reason', label: '权限依据 / 排除原因', visible: true },
]

export const DIAGNOSIS_SCOPE_OPTIONS = [
  { value: 'all', label: '全部知识库' },
  { value: 'accessible', label: '当前账号可读' },
  { value: 'blocked', label: '当前账号不可读' },
  { value: 'managed', label: '系统托管（排除）' },
]

export function libraryCategoryLabel(category) {
  if (category === 'company') return '公司库'
  if (category === 'department') return '部门库'
  if (category === 'personal') return '个人库'
  return category || '—'
}

export function libraryVisibilityLabel(visibility) {
  return visibility === 'all_readers' ? '全员只读 (all_readers)' : '仅成员 (members)'
}

export function libraryAccessBadge(row) {
  if (!row) return { type: 'info', text: '未知' }
  if (!row.searchable_by_agent) return { type: 'info', text: '不检索' }
  if (row.accessible) return { type: 'success', text: '可读' }
  return { type: 'danger', text: '不可读' }
}

export function categoryCoverageBadge(row) {
  const status = row?.coverage_status
  if (status === 'covered') return { type: 'success', text: '已覆盖' }
  if (status === 'needs_disclosure_review') return { type: 'warning', text: '待核准口径' }
  if (status === 'blocked_by_acl') return { type: 'danger', text: '权限受限' }
  return { type: 'info', text: '内容缺口' }
}

export function filterDiagnosisLibraries(libraries = [], { scope = 'all', keyword = '' } = {}) {
  const normalizedKeyword = String(keyword || '').trim().toLowerCase()
  return (libraries || []).filter(lib => {
    if (scope === 'accessible' && !lib.accessible) return false
    if (scope === 'blocked' && (lib.accessible || !lib.searchable_by_agent)) return false
    if (scope === 'managed' && lib.searchable_by_agent) return false
    if (!normalizedKeyword) return true
    const haystack = [lib.name, lib.reason, lib.managed_by, libraryCategoryLabel(lib.category)]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
    return haystack.includes(normalizedKeyword)
  })
}

export function buildDiagnosisOverviewMetrics(diagnosis) {
  const summary = diagnosis?.summary || {}
  const target = diagnosis?.target_user || {}
  const totalCategories = summary.total_category_count ?? diagnosis?.categories?.length ?? 0
  return [
    {
      key: 'libraries',
      label: '可读非托管库',
      value: `${summary.accessible_library_count ?? 0} / ${summary.total_active_library_count ?? 0}`,
      hint: `托管库已自动排除 ${summary.managed_library_count ?? 0} 个`,
      tone: (summary.accessible_library_count ?? 0) > 0 ? 'success' : 'warning',
    },
    {
      key: 'sections',
      label: '可见已发布文档 / 段落',
      value: `${summary.visible_doc_count ?? 0} / ${summary.visible_section_count ?? 0}`,
      hint: `全库共 ${summary.total_doc_count ?? 0} 篇 / ${summary.total_section_count ?? 0} 段（未分类 ${summary.unclassified_doc_count ?? 0} 篇）`,
      tone: (summary.visible_section_count ?? 0) > 0 ? 'info' : 'danger',
    },
    {
      key: 'categories',
      label: totalCategories > 0 ? `${totalCategories} 类知识骨架覆盖` : '知识骨架覆盖',
      value: `${summary.covered_category_count ?? 0} / ${summary.total_category_count ?? 0}`,
      hint: target.has_knowledge_read ? '按目标账号实时 ACL 统计已发布覆盖类目' : '目标账号缺少 knowledge:read 权限',
      tone: target.has_knowledge_read ? 'gold' : 'danger',
    },
    {
      key: 'agents',
      label: '活跃 MCP Token / 内置 Agent',
      value: `${summary.active_mcp_token_count ?? 0} Token · ${summary.agent_profile_with_knowledge_count ?? 0}/${summary.total_agent_profile_count ?? 0}`,
      hint: `口径基准日 ${diagnosis?.as_of_date || '—'}`,
      tone: 'violet',
    },
  ]
}
