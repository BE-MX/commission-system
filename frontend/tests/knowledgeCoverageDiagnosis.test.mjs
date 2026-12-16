import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildDiagnosisOverviewMetrics,
  categoryCoverageBadge,
  filterDiagnosisLibraries,
  libraryAccessBadge,
  libraryCategoryLabel,
  libraryVisibilityLabel,
} from '../src/views/knowledge/composables/coverageDiagnosisPresentation.js'

test('library badges distinguish searchable accessible, blocked, and excluded managed libraries', () => {
  assert.deepEqual(libraryAccessBadge({ searchable_by_agent: false, accessible: false }), { type: 'info', text: '不检索' })
  assert.deepEqual(libraryAccessBadge({ searchable_by_agent: true, accessible: true }), { type: 'success', text: '可读' })
  assert.deepEqual(libraryAccessBadge({ searchable_by_agent: true, accessible: false }), { type: 'danger', text: '不可读' })
  assert.equal(libraryCategoryLabel('company'), '公司库')
  assert.equal(libraryVisibilityLabel('all_readers'), '全员只读 (all_readers)')
})

test('categoryCoverageBadge maps covered, pending disclosures, acl blocked, and empty gaps', () => {
  assert.equal(categoryCoverageBadge({ coverage_status: 'covered' }).text, '已覆盖')
  assert.equal(categoryCoverageBadge({ coverage_status: 'needs_disclosure_review' }).type, 'warning')
  assert.equal(categoryCoverageBadge({ coverage_status: 'blocked_by_acl' }).type, 'danger')
  assert.equal(categoryCoverageBadge({ coverage_status: 'gap' }).text, '内容缺口')
})

test('filterDiagnosisLibraries and buildDiagnosisOverviewMetrics work together consistently', () => {
  const libs = [
    { id: 1, name: '公司产品知识', category: 'company', reason: '公司库全员只读', searchable_by_agent: true, accessible: true },
    { id: 2, name: '内部定价策略', category: 'company', reason: '未加入成员', searchable_by_agent: true, accessible: false },
    { id: 3, name: '系统公告', category: 'company', managed_by: 'announcement', reason: '托管库排除', searchable_by_agent: false, accessible: false },
  ]
  assert.deepEqual(filterDiagnosisLibraries(libs, { scope: 'accessible' }).map(x => x.id), [1])
  assert.deepEqual(filterDiagnosisLibraries(libs, { scope: 'blocked' }).map(x => x.id), [2])
  assert.deepEqual(filterDiagnosisLibraries(libs, { scope: 'managed' }).map(x => x.id), [3])
  assert.deepEqual(filterDiagnosisLibraries(libs, { scope: 'all', keyword: '定价' }).map(x => x.id), [2])

  const metrics = buildDiagnosisOverviewMetrics({
    as_of_date: '2026-12-16',
    target_user: { has_knowledge_read: true },
    summary: {
      accessible_library_count: 1,
      total_active_library_count: 2,
      managed_library_count: 1,
      visible_doc_count: 5,
      total_doc_count: 8,
      visible_section_count: 12,
      total_section_count: 19,
      unclassified_doc_count: 1,
      covered_category_count: 4,
      total_category_count: 12,
      active_mcp_token_count: 2,
      agent_profile_with_knowledge_count: 2,
      total_agent_profile_count: 3,
    },
  })
  assert.equal(metrics.length, 4)
  assert.equal(metrics[0].value, '1 / 2')
  assert.equal(metrics[2].value, '4 / 12')
})
