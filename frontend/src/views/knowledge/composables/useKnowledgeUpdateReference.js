import { ref, watch } from 'vue'
import { getKnowledgeUpdateItem } from '@/api/knowledge'

export function useKnowledgeUpdateReference({
  route,
  router,
  knowledgeClient,
  readOptions,
  ready,
  selectedLibraryId,
  loadTree,
  selectDocument,
  msgError,
}) {
  const updateReference = ref(null)
  let requestSequence = 0
  let controller

  async function openRouteSelection() {
    const current = ++requestSequence
    controller?.abort()
    const currentController = new AbortController()
    controller = currentController
    try {
      const documentId = Number(route.query.document_id)
      if (!Number.isSafeInteger(documentId) || documentId <= 0) return
      const response = await knowledgeClient.get(`/documents/${documentId}`, readOptions(currentController.signal))
      if (current !== requestSequence) return
      if (selectedLibraryId.value !== response.data.library_id) {
        selectedLibraryId.value = response.data.library_id
        await loadTree()
      }
      if (current !== requestSequence) return
      await selectDocument(documentId)
      if (current !== requestSequence) return
      const itemId = Number(route.query.update_item_id)
      if (Number.isSafeInteger(itemId) && itemId > 0) {
        const itemResponse = await getKnowledgeUpdateItem(itemId, readOptions(currentController.signal))
        if (current === requestSequence) updateReference.value = itemResponse.data
      }
    } catch (error) {
      if (current === requestSequence) msgError('打开待更新引用失败', error)
    }
  }

  function closeUpdateReference() {
    requestSequence += 1
    controller?.abort()
    updateReference.value = null
    const query = { ...route.query }
    delete query.update_item_id
    router.replace({ query })
  }

  watch(() => [route.query.document_id, route.query.update_item_id], () => {
    if (ready.value) void openRouteSelection()
  })

  return { updateReference, openRouteSelection, closeUpdateReference }
}
