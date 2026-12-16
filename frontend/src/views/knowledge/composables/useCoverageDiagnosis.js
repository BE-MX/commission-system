import { computed, onMounted, reactive, ref } from 'vue'

import {
  addKnowledgeLibraryMember,
  getKnowledgeVisibilityDiagnosis,
  updateKnowledgeLibrary,
} from '@/api/knowledge'
import { useTableView } from '@/composables/useTableView'
import { confirmAction, msgError, msgSuccessText } from '@/utils/feedback'
import {
  DIAGNOSIS_LIBRARY_COLUMNS,
  DIAGNOSIS_SCOPE_OPTIONS,
  buildDiagnosisOverviewMetrics,
  categoryCoverageBadge,
  filterDiagnosisLibraries,
  libraryAccessBadge,
  libraryCategoryLabel,
  libraryVisibilityLabel,
} from './coverageDiagnosisPresentation.js'

export {
  DIAGNOSIS_LIBRARY_COLUMNS,
  DIAGNOSIS_SCOPE_OPTIONS,
  categoryCoverageBadge,
  libraryAccessBadge,
  libraryCategoryLabel,
  libraryVisibilityLabel,
}

export function useCoverageDiagnosis() {
  const tableView = useTableView('knowledge-coverage-diagnosis', DIAGNOSIS_LIBRARY_COLUMNS)

  const selectedUserId = ref(null)
  const draftFilters = reactive({ scope: 'all', keyword: '' })
  const appliedFilters = reactive({ scope: 'all', keyword: '' })

  const loading = ref(false)
  const userSearchLoading = ref(false)
  const userSearchActive = ref(false)
  const searchedUsers = ref([])
  const errorMessage = ref('')
  const hasLoaded = ref(false)
  const submittingId = ref(null)
  const diagnosis = ref(null)

  const hasPendingSearch = computed(() => (
    draftFilters.scope !== appliedFilters.scope
    || draftFilters.keyword.trim() !== appliedFilters.keyword.trim()
  ))

  const hasActiveFilters = computed(() => (
    appliedFilters.scope !== 'all' || Boolean(appliedFilters.keyword.trim())
  ))

  const targetUser = computed(() => diagnosis.value?.target_user || null)
  const users = computed(() => {
    const base = searchedUsers.value
    if (userSearchActive.value) return base
    if (targetUser.value && !base.some(u => u.id === targetUser.value.id)) {
      return [
        {
          id: targetUser.value.id,
          username: targetUser.value.username,
          real_name: targetUser.value.real_name,
          is_active: targetUser.value.is_active,
        },
        ...base,
      ]
    }
    return base
  })
  const overviewCards = computed(() => buildDiagnosisOverviewMetrics(diagnosis.value))
  const libraries = computed(() => (
    filterDiagnosisLibraries(diagnosis.value?.libraries || [], appliedFilters)
  ))
  const categories = computed(() => diagnosis.value?.categories || [])
  const tools = computed(() => diagnosis.value?.tools || [])
  const channels = computed(() => diagnosis.value?.channels || [])
  const mcpTokens = computed(() => diagnosis.value?.mcp_tokens || { active_count: 0, revoked_count: 0, tokens: [] })
  const agentProfiles = computed(() => diagnosis.value?.agent_profiles || [])

  async function fetchDiagnosis(userId = selectedUserId.value) {
    loading.value = true
    errorMessage.value = ''
    try {
      const params = userId ? { user_id: userId } : {}
      const resp = await getKnowledgeVisibilityDiagnosis(params)
      const data = resp?.data || null
      diagnosis.value = data
      searchedUsers.value = data?.users || []
      userSearchActive.value = false
      if (data?.target_user?.id && !selectedUserId.value) {
        selectedUserId.value = data.target_user.id
      }
      hasLoaded.value = true
    } catch (error) {
      errorMessage.value = error?.response?.data?.detail || error?.message || '加载可见性与覆盖诊断失败'
    } finally {
      loading.value = false
    }
  }

  let userSearchSeq = 0
  async function searchUsers(query = '') {
    const clean = String(query || '').trim()
    if (!clean) {
      userSearchActive.value = false
      searchedUsers.value = diagnosis.value?.users || []
      return
    }
    const seq = ++userSearchSeq
    userSearchLoading.value = true
    userSearchActive.value = true
    try {
      const params = {
        ...(selectedUserId.value ? { user_id: selectedUserId.value } : {}),
        user_q: clean,
      }
      const resp = await getKnowledgeVisibilityDiagnosis(params)
      if (seq !== userSearchSeq) return
      searchedUsers.value = resp?.data?.users || []
    } catch {
      if (seq === userSearchSeq) searchedUsers.value = []
    } finally {
      if (seq === userSearchSeq) userSearchLoading.value = false
    }
  }

  function resetUserSearch() {
    userSearchActive.value = false
    searchedUsers.value = diagnosis.value?.users || []
  }

  function handleUserChange() {
    fetchDiagnosis(selectedUserId.value)
  }

  function handleSearch() {
    appliedFilters.scope = draftFilters.scope
    appliedFilters.keyword = draftFilters.keyword.trim()
  }

  function handleReset() {
    draftFilters.scope = 'all'
    draftFilters.keyword = ''
    appliedFilters.scope = 'all'
    appliedFilters.keyword = ''
  }

  async function handleToggleVisibility(row) {
    if (!row || submittingId.value) return
    const nextVisibility = row.visibility === 'all_readers' ? 'members' : 'all_readers'
    const actionLabel = nextVisibility === 'all_readers' ? '设为全员只读 (all_readers)' : '收紧为仅成员 (members)'
    try {
      await confirmAction(
        `确定将公司库「${row.name}」${actionLabel}？生效后将自动刷新检索索引代次。`,
        '调整知识库可见范围',
        { type: 'warning', confirmButtonText: '确认调整' },
      )
    } catch {
      return
    }
    submittingId.value = row.id
    try {
      await updateKnowledgeLibrary(row.id, { visibility: nextVisibility })
      msgSuccessText(`已更新「${row.name}」可见范围`)
      await fetchDiagnosis(selectedUserId.value)
    } catch (error) {
      msgError(error?.response?.data?.detail || error?.message || '调整知识库可见范围失败', error)
    } finally {
      submittingId.value = null
    }
  }

  async function handleQuickAddViewer(row) {
    if (!row || !selectedUserId.value || submittingId.value) return
    submittingId.value = row.id
    try {
      const resp = await addKnowledgeLibraryMember(row.id, {
        user_id: selectedUserId.value,
        role: 'viewer',
      })
      const already = Boolean(resp?.data?.already_member)
      msgSuccessText(already ? `该账号已是「${row.name}」成员` : `已将账号加入「${row.name}」只读成员`)
      await fetchDiagnosis(selectedUserId.value)
    } catch (error) {
      msgError(error?.response?.data?.detail || error?.message || '添加库成员失败', error)
    } finally {
      submittingId.value = null
    }
  }

  onMounted(() => {
    fetchDiagnosis()
  })

  return {
    ...tableView,
    selectedUserId,
    draftFilters,
    hasPendingSearch,
    hasActiveFilters,
    loading,
    userSearchLoading,
    errorMessage,
    hasLoaded,
    submittingId,
    diagnosis,
    users,
    targetUser,
    overviewCards,
    libraries,
    categories,
    tools,
    channels,
    mcpTokens,
    agentProfiles,
    fetchDiagnosis,
    searchUsers,
    resetUserSearch,
    handleUserChange,
    handleSearch,
    handleReset,
    handleToggleVisibility,
    handleQuickAddViewer,
  }
}
