import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import {
  knowledgeUpdateAffectedDocuments,
  knowledgeUpdateSource,
  knowledgeUpdateStatus,
  knowledgeUpdateTargetDocument,
} from '../src/views/knowledge/knowledgeUpdateState.js'

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8')

test('knowledge update navigation is admin-only and exposes the unprocessed badge', () => {
  const navigation = read('../src/config/navigation.js')
  assert.match(navigation, /path: '\/knowledge\/manage\/updates'/)
  assert.match(navigation, /name: 'KnowledgeUpdateItems'/)
  assert.match(navigation, /badge: 'knowledgeUpdates'/)
  assert.match(read('../src/views/layout/NavigationMenuBranch.vue'), /item\.badge === 'knowledgeUpdates'/)
  assert.match(read('../src/views/layout/useKnowledgeUpdateBadge.js'), /status: 'open'/)
})

test('update list uses the standard list-page infrastructure and token-only colors', () => {
  const page = read('../src/views/knowledge/KnowledgeUpdateItems.vue')
  const composable = read('../src/views/knowledge/composables/useKnowledgeUpdateItems.js')
  assert.match(page, /<FilterBar/)
  assert.match(page, /<TableTools/)
  assert.match(page, /<ListPageStatus/)
  assert.match(page, /class="list-table"/)
  assert.match(page, /v-sticky-scrollbar/)
  assert.match(page, /layout="total, sizes, prev, pager, next"/)
  assert.match(page, /v-permission="'knowledge:admin'"/)
  assert.match(composable, /useListPage/)
  assert.match(composable, /listKnowledgeUpdateItems/)
  const listFetch = composable.slice(composable.indexOf('const listPageState'), composable.indexOf('}, { searchForm'))
  assert.match(listFetch, /openCount\.value = Number\(result\.open_count\)/)
  assert.doesNotMatch(listFetch, /notifyKnowledgeUpdatesChanged/)
  assert.doesNotMatch(page, /#[0-9a-f]{3,8}\b/i)
  assert.doesNotMatch(page, /align="center"|<el-button[^>]*size="small"/)
})

test('update actions preserve ignore reasons and open the documented editor reference', () => {
  const composable = read('../src/views/knowledge/composables/useKnowledgeUpdateItems.js')
  assert.match(composable, /inputValidator: value => Boolean\(value\?\.trim\(\)\) \|\| '忽略原因不能为空'/)
  assert.match(composable, /ignoreKnowledgeUpdateItem\(row\.id, note\)/)
  assert.match(composable, /query: \{ document_id: documentId, update_item_id: row\.id \}/)
  assert.match(read('../src/views/knowledge/KnowledgeWorkbench.vue'), /updateReference/)
  const reference = read('../src/views/knowledge/components/KnowledgeUpdateReference.vue')
  assert.match(reference, /仅供核对，不会自动改写正文/)
  assert.doesNotMatch(reference, /ref\.snippet/)
})

test('staff submission dialog warns against contact details and external model use', () => {
  const dialog = read('../src/views/knowledge/components/KnowledgeUpdateSubmitDialog.vue')
  assert.match(dialog, /请勿粘贴客户联系方式/)
  assert.match(dialog, /不会发送给外部模型/)
  assert.match(dialog, /submitKnowledgeUpdateItem/)
  assert.match(dialog, /v-any-permission="\['knowledge:read', 'knowledge:write', 'knowledge:review', 'knowledge:admin'\]"/)
  const editor = read('../src/views/knowledge/components/KnowledgeEditor.vue')
  assert.equal((editor.match(/提交给管理员/g) || []).length, 2)
  assert.equal((editor.match(/v-any-permission="\['knowledge:read', 'knowledge:write', 'knowledge:review', 'knowledge:admin'\]"/g) || []).length, 2)
})

test('minutes generation button follows uploader or existing permission semantics', () => {
  const page = read('../src/views/insight/MeetingMinutesView.vue')
  const composable = read('../src/views/insight/composables/useMinutesKnowledgeUpdates.js')
  assert.match(page, /canGenerate && isUploader/)
  assert.match(page, /v-any-permission="\['insight_minutes:write', 'insight:admin', 'knowledge:admin'\]"/)
  assert.match(composable, /generateMinutesKnowledgeUpdates/)
  assert.match(read('../src/api/insight.js'), /knowledge-update-items/)
})

test('update reference selection prefers an explicit document and deduplicates affected documents', () => {
  const item = {
    document_id: 9,
    suggested_refs: [
      { document_id: 2, section_index: 0, title: 'Same' },
      { document_id: 2, section_index: 1, title: 'Same' },
      { document_id: 3, section_index: 0, title: 'Other' },
    ],
  }
  assert.equal(knowledgeUpdateTargetDocument(item), 9)
  assert.equal(knowledgeUpdateTargetDocument({ suggested_refs: item.suggested_refs }), 2)
  assert.equal(knowledgeUpdateTargetDocument({ suggested_refs: [] }), null)
  assert.deepEqual(knowledgeUpdateAffectedDocuments(item), [
    { id: 2, title: 'Same' },
    { id: 3, title: 'Other' },
  ])
  assert.equal(knowledgeUpdateSource('announcement').label, '公告')
  assert.equal(knowledgeUpdateStatus('ignored').label, '已忽略')
})
