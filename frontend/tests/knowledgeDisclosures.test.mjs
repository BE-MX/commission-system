import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

import {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  canApproveRow,
  canBlockRow,
  canReturnRow,
  disclosureStatusMeta,
  parseAliasText,
} from '../src/views/knowledge/disclosurePresentation.js'

const SRC_ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../src')

test('disclosure helpers normalize aliases, lifecycle states, and retired/non-current row gating', () => {
  assert.deepEqual(parseAliasText('#1B, 自然黑，Natural Black\n #1B '), ['#1B', '自然黑', 'Natural Black', '#1B'])
  const states = DISCLOSURE_STATUS_OPTIONS.map(item => item.value).filter(Boolean)
  assert.deepEqual(states.sort(), ['active', 'blocked', 'needs_review', 'retired', 'returned'])
  for (const st of states) {
    const meta = disclosureStatusMeta(st)
    assert.ok(meta.tone && meta.text)
  }
  assert.ok(DISCLOSURE_COLUMN_DEFS.some(c => c.key === 'status'))

  assert.equal(canApproveRow({ status: 'needs_review', is_current_published: true }), true)
  assert.equal(canApproveRow({ status: 'returned', is_current_published: true }), true)
  assert.equal(canApproveRow({ status: 'blocked', is_current_published: true }), true)
  assert.equal(canApproveRow({ status: 'active', is_current_published: true }), false)
  assert.equal(canApproveRow({ status: 'retired', is_current_published: true }), false)
  assert.equal(canApproveRow({ status: 'needs_review', is_current_published: false }), false)
  assert.equal(canReturnRow({ status: 'retired', is_current_published: true }), false)
  assert.equal(canBlockRow({ status: 'retired', is_current_published: true }), false)
})

test('DisclosureReview view uses design tokens, list-page standard, date picker, datetime utils, and hides retired actions', () => {
  const vueSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/DisclosureReview.vue'), 'utf8')
  const compSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/composables/useDisclosureReview.js'), 'utf8')

  assert.doesNotMatch(vueSrc, /#[0-9a-fA-F]{3,8}\b/)
  assert.doesNotMatch(vueSrc, /--(?:surface-subtle|surface-card|text-regular)\b/)
  assert.match(vueSrc, /<FilterBar/)
  assert.match(vueSrc, /<el-pagination/)
  assert.match(vueSrc, /sortable="custom"/)
  assert.match(vueSrc, /<el-date-picker[\s\S]*?value-format="YYYY-MM-DD"/)
  assert.match(vueSrc, /formatBeijingDateTime\(/)
  assert.match(vueSrc, /canApproveRow\(row\)/)
  assert.match(vueSrc, /class="table-card/)
  assert.match(vueSrc, /class="list-table"/)
  assert.match(vueSrc, /v-sticky-scrollbar/)
  assert.match(vueSrc, /v-permission="'knowledge_disclosure:review'"/)
  assert.match(compSrc, /useListPage/)
  assert.ok(vueSrc.split('\n').length < 500)
})

test('KnowledgeApprovalDialog shows snippet and flags; Workbench stays concise with valid tokens', () => {
  const dlgSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/components/KnowledgeApprovalDialog.vue'), 'utf8')
  const wbSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/KnowledgeWorkbench.vue'), 'utf8')
  const drawerSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/components/KnowledgeLifecycleDrawer.vue'), 'utf8')

  assert.match(dlgSrc, /pending_disclosures/)
  assert.match(dlgSrc, /disc\.snippet/)
  assert.match(dlgSrc, /disc\.is_mandatory/)
  assert.match(dlgSrc, /disc\.is_shareable/)
  assert.match(dlgSrc, /disc\.has_price_authority/)
  assert.match(dlgSrc, /can_approve_disclosures/)
  assert.match(dlgSrc, /approveDisclosures/)
  assert.match(wbSrc, /confirm_cross_library_sources: crossLibraryConfirmed/)
  assert.match(wbSrc, /approve_disclosures: approveDisclosures/)
  assert.ok(wbSrc.split('\n').length < 450, `KnowledgeWorkbench.vue lines ${wbSrc.split('\n').length} >= 450`)
  assert.match(drawerSrc, /formatBeijingDateTime\(/)

  for (const file of [
    'views/knowledge/KnowledgeWorkbench.vue',
    'views/knowledge/components/KnowledgeEditor.vue',
    'views/knowledge/components/KnowledgeLifecycleDrawer.vue',
    'views/knowledge/components/KnowledgeSidebar.vue',
    'views/knowledge/components/TextColorPicker.vue',
  ]) {
    const content = fs.readFileSync(path.join(SRC_ROOT, file), 'utf8')
    assert.doesNotMatch(content, /--(?:surface-subtle|surface-card|text-regular)\b/, `${file} uses nonexistent token`)
  }
})

test('importDisclosures sends no client bindings and only write-guarded meta composable calls revision meta', () => {
  const apiSrc = fs.readFileSync(path.join(SRC_ROOT, 'api/knowledge.js'), 'utf8')
  const compSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/composables/useDisclosureReview.js'), 'utf8')
  assert.match(apiSrc, /export function importDisclosures\(\)\s*\{\s*return knowledgeClient\.post\('\/disclosures\/import',\s*\{\}\)/)
  assert.doesNotMatch(apiSrc, /bindings/)
  assert.match(compSrc, /mandatory_skipped/)
  assert.match(compSrc, /switched_to_db/)
  assert.match(compSrc, /保持数据库授权模式/)

  const allowedMetaFile = path.join(SRC_ROOT, 'views/knowledge/composables/useKnowledgeMetaPanel.js')
  const knowledgeDir = path.join(SRC_ROOT, 'views/knowledge')
  const stack = [knowledgeDir]
  while (stack.length) {
    const cur = stack.pop()
    for (const entry of fs.readdirSync(cur, { withFileTypes: true })) {
      const full = path.join(cur, entry.name)
      if (entry.isDirectory()) {
        stack.push(full)
      } else if (/\.(vue|js)$/.test(entry.name)) {
        const text = fs.readFileSync(full, 'utf8')
        if (full === allowedMetaFile) {
          assert.match(text, /canAccessRevisionMeta/)
        } else {
          assert.doesNotMatch(text, /getRevisionMeta|updateRevisionMeta|\/revisions\/[^'"]*\/meta/, `${full} must not call /revisions/{id}/meta without write guard`)
        }
      }
    }
  }
})
