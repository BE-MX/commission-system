import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

import {
  buildMetaUpdatePayload,
  canAccessRevisionMeta,
  disclosureHintMeta,
  formatAliasList,
  parseAliasList,
} from '../src/views/knowledge/composables/knowledgeMetaPresentation.js'

const SRC_ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../src')

test('meta panel helpers guard write access, normalize aliases, build payload, and format disclosure hints', () => {
  assert.equal(
    canAccessRevisionMeta({ document: { id: 1, node_type: 'document', revision_id: 2 }, canSave: true, hasWritePermission: true }),
    true,
  )
  assert.equal(
    canAccessRevisionMeta({ document: { id: 1, node_type: 'document', revision_id: 2 }, canSave: false, hasWritePermission: true }),
    false,
  )
  assert.equal(
    canAccessRevisionMeta({ document: { id: 1, node_type: 'document', revision_id: 2 }, canSave: true, hasWritePermission: false }),
    false,
  )
  assert.equal(
    canAccessRevisionMeta({ document: { id: 1, node_type: 'folder', revision_id: null }, canSave: true, hasWritePermission: true }),
    false,
  )

  assert.deepEqual(parseAliasList('#1B, 自然黑，Natural Black\n #1B '), ['#1B', '自然黑', 'Natural Black'])
  assert.equal(formatAliasList(['#1B', '自然黑']), '#1B, 自然黑')

  assert.equal(disclosureHintMeta({ audience: 'redline' }).tone, 'danger')
  assert.equal(disclosureHintMeta({ audience: 'internal' }).tone, 'neutral')
  assert.equal(disclosureHintMeta({ audience: 'customer_request', disclosure_status: 'active', disclosure_is_shareable: true }).tone, 'success')
  assert.equal(disclosureHintMeta({ audience: 'customer_request', disclosure_status: 'returned', disclosure_return_note: '补英文' }).text, '补英文')
  assert.equal(disclosureHintMeta({ audience: 'customer_request', disclosure_status: 'needs_review' }).tone, 'warning')

  const payload = buildMetaUpdatePayload(
    {
      knowledge_type: 'craft',
      unit_kind: 'rule',
      authority_level: 'policy',
      markets: ['eu_us'],
      customer_types: ['salon'],
      product_lines: ['genius_weft'],
      review_due_at: '2027-06-30',
      valid_from: '2026-12-01',
      valid_until: '',
      owner_user_id: 7,
    },
    [{
      section_index: 0,
      audience: 'customer_request',
      aliasesText: '#1B, 自然黑',
      en_text: '1B Natural Black',
      is_en_verified: true,
      valid_from: '',
      valid_until: '2027-12-31',
    }],
  )
  assert.equal(payload.knowledge_type, 'craft')
  assert.deepEqual(payload.applicability, {
    markets: ['eu_us'],
    customer_types: ['salon'],
    product_lines: ['genius_weft'],
  })
  assert.equal(payload.valid_until, null)
  assert.deepEqual(payload.sections[0].aliases, ['#1B', '自然黑'])
  assert.equal(payload.sections[0].is_en_verified, true)
})

test('KnowledgeMetaPanel obeys frontend tokens, form, motion, and size rules', () => {
  const vueSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/components/KnowledgeMetaPanel.vue'), 'utf8')
  const edSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/components/KnowledgeEditor.vue'), 'utf8')
  const wbSrc = fs.readFileSync(path.join(SRC_ROOT, 'views/knowledge/KnowledgeWorkbench.vue'), 'utf8')

  assert.doesNotMatch(vueSrc, /#[0-9a-fA-F]{3,8}\b/)
  assert.doesNotMatch(vueSrc, /--(?:surface-subtle|surface-card|text-regular)\b/)
  assert.match(vueSrc, /label-position="top"/)
  assert.match(vueSrc, /value-format="YYYY-MM-DD"/)
  assert.doesNotMatch(vueSrc, /size="small"/)
  assert.doesNotMatch(vueSrc, /12\s*类/)
  assert.match(vueSrc, /:remote-method="searchOwners"/)
  assert.match(edSrc, /meta-drawer-trigger/)
  assert.match(edSrc, /<DetailDrawer[^>]*v-model="metaDrawer"/)
  assert.doesNotMatch(vueSrc, /transition:\s*all/)
  assert.match(vueSrc, /prefers-reduced-motion:\s*reduce/)
  assert.match(vueSrc, /hover:\s*hover/)
  assert.ok(vueSrc.split('\n').length < 350)
  assert.ok(edSrc.split('\n').length < 480)
  assert.ok(wbSrc.split('\n').length < 450)
})
