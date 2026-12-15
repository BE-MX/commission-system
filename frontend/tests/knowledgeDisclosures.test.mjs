import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

import {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  disclosureStatusMeta,
  parseAliasText,
} from '../src/views/knowledge/disclosurePresentation.js'

const SRC_ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../src')

test('disclosure helpers normalize aliases and expose all five lifecycle states', () => {
  assert.deepEqual(parseAliasText('#1B, 自然黑，Natural Black\n #1B '), ['#1B', '自然黑', 'Natural Black', '#1B'])
  const states = DISCLOSURE_STATUS_OPTIONS.map(item => item.value).filter(Boolean)
  assert.deepEqual(states.sort(), ['active', 'blocked', 'needs_review', 'retired', 'returned'])
  for (const st of states) {
    const meta = disclosureStatusMeta(st)
    assert.ok(meta.tone && meta.text)
  }
  assert.ok(DISCLOSURE_COLUMN_DEFS.some(c => c.key === 'status'))
})

test('DisclosureReview view uses design tokens, list-table standards, and knowledge_disclosure:review permissions', () => {
  const vueSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/DisclosureReview.vue'), 'utf8')
  assert.doesNotMatch(vueSrc, /#[0-9a-fA-F]{3,8}\b/)
  assert.match(vueSrc, /class="table-card/)
  assert.match(vueSrc, /class="list-table"/)
  assert.match(vueSrc, /v-sticky-scrollbar/)
  assert.match(vueSrc, /v-permission="'knowledge_disclosure:review'"/)
  assert.ok(vueSrc.split('\n').length < 500)
})

test('KnowledgeApprovalDialog and Workbench support same-screen dual approval while keeping cross-library contract', () => {
  const dlgSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/components/KnowledgeApprovalDialog.vue'), 'utf8')
  const wbSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/KnowledgeWorkbench.vue'), 'utf8')
  assert.match(dlgSrc, /pending_disclosures/)
  assert.match(dlgSrc, /can_approve_disclosures/)
  assert.match(dlgSrc, /approveDisclosures/)
  assert.match(wbSrc, /confirm_cross_library_sources: crossLibraryConfirmed/)
  assert.match(wbSrc, /approve_disclosures: approveDisclosures/)
})
