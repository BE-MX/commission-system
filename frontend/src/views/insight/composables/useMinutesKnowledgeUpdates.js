import { computed, ref } from 'vue'
import { generateMinutesKnowledgeUpdates } from '@/api/insight'
import { msgError, msgSuccessText } from '@/utils/feedback'
import { notifyKnowledgeUpdatesChanged } from '@/utils/knowledgeUpdateEvents'

export function useMinutesKnowledgeUpdates(current, authStore) {
  const generating = ref(false)
  const isUploader = computed(() => Boolean(
    current.value?.uploaded_by
    && Number(authStore.user?.id) === Number(current.value.uploaded_by),
  ))
  const hasManagePermission = computed(() => authStore.hasAnyPermission([
    'insight_minutes:write', 'insight:admin', 'knowledge:admin',
  ]))
  const canGenerate = computed(() => current.value?.status === 'published' && (isUploader.value || hasManagePermission.value))

  async function generate() {
    if (!current.value?.id || generating.value) return false
    generating.value = true
    try {
      const response = await generateMinutesKnowledgeUpdates(current.value.id)
      msgSuccessText(response.data?.created ? '知识待更新已生成' : '该纪要已生成过知识待更新')
      notifyKnowledgeUpdatesChanged()
      return true
    } catch (error) {
      msgError('生成知识待更新失败，请重试', error)
      return false
    } finally {
      generating.value = false
    }
  }

  return { generating, isUploader, canGenerate, generate }
}
