import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useListPage } from '@/composables/useListPage'
import {
  ignoreKnowledgeUpdateItem,
  listKnowledgeUpdateItems,
  markKnowledgeUpdateItemDone,
} from '@/api/knowledge'
import { confirmAction, msgError, msgSuccess, promptAction } from '@/utils/feedback'
import { notifyKnowledgeUpdatesChanged } from '@/utils/knowledgeUpdateEvents'
import { knowledgeUpdateTargetDocument } from '../knowledgeUpdateState.js'

export function useKnowledgeUpdateItems() {
  const router = useRouter()
  const openCount = ref(0)
  const processingId = ref(null)
  const listPageState = useListPage(async ({ page, page_size, ...form }, { signal, isCurrent }) => {
    const params = { page, page_size }
    for (const key of ['q', 'status', 'sort_field', 'sort_order']) {
      if (form[key]) params[key] = form[key]
    }
    const response = await listKnowledgeUpdateItems(params, { signal, suppressToast: true })
    const result = response.data || {}
    if (isCurrent()) {
      openCount.value = Number(result.open_count) || 0
      notifyKnowledgeUpdatesChanged()
    }
    return result
  }, { searchForm: { q: '', status: 'open' } })

  const {
    loading, list, total, page, pageSize, searchForm: filters,
    fetchList, handleSearch, handleReset, handlePageChange, handleSizeChange, handleSortChange,
  } = listPageState

  async function handleDone(row) {
    try {
      await confirmAction(`确认将「${row.title}」标记为已处理？`, '标记已处理', {
        confirmButtonText: '确认已处理', cancelButtonText: '取消', type: 'warning',
      })
    } catch { return }
    processingId.value = row.id
    try {
      await markKnowledgeUpdateItemDone(row.id)
      msgSuccess('标记已处理')
      notifyKnowledgeUpdatesChanged()
      await listPageState.refreshUpdate()
    } catch { /* interceptor feedback */ }
    finally { processingId.value = null }
  }

  async function handleIgnore(row) {
    let note
    try {
      const result = await promptAction('请填写忽略原因', '忽略待更新', {
        inputType: 'textarea',
        inputPlaceholder: '例如：与现行政策不冲突，无需修改知识库',
        inputValidator: value => Boolean(value?.trim()) || '忽略原因不能为空',
        confirmButtonText: '确认忽略',
        cancelButtonText: '取消',
      })
      note = result.value
    } catch { return }
    processingId.value = row.id
    try {
      await ignoreKnowledgeUpdateItem(row.id, note)
      msgSuccess('已忽略')
      notifyKnowledgeUpdatesChanged()
      await listPageState.refreshUpdate()
    } catch { /* interceptor feedback */ }
    finally { processingId.value = null }
  }

  function openEditor(row) {
    const documentId = knowledgeUpdateTargetDocument(row)
    if (!documentId) return msgError('这条待更新没有关联文档，请先登记可能受影响的文档')
    router.push({ path: '/knowledge', query: { document_id: documentId, update_item_id: row.id } })
  }

  return {
    listPageState, loading, list, total, page, pageSize, filters, openCount, processingId,
    fetchList, handleSearch, handleReset, handlePageChange, handleSizeChange, handleSortChange,
    handleDone, handleIgnore, openEditor,
  }
}
