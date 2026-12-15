import { ref, watch } from 'vue'

export function useKnowledgeMembers({
  knowledgeClient,
  useAsyncResource,
  isDuplicateMember,
  msgError,
  msgSuccess,
  readOptions,
  unwrap,
  loadLibraries,
}) {
  const membersResource = useAsyncResource(
    async (id, { signal }) => unwrap(await knowledgeClient.get(`/libraries/${id}/members`, readOptions(signal))),
    { initialData: [] },
  )
  const candidatesResource = useAsyncResource(
    async ({ libraryId, query }, { signal }) => unwrap(
      await knowledgeClient.get(`/libraries/${libraryId}/member-candidates`, {
        ...readOptions(signal),
        params: { q: query, limit: 20 },
      }),
    ),
    { initialData: [] },
  )

  const memberDialog = ref(false)
  const memberLibrary = ref(null)
  const members = membersResource.data
  const memberCandidates = candidatesResource.data
  let candidateScope = null
  const candidateUserId = ref(null)
  const memberSearchLoading = candidatesResource.loading
  const memberSaving = ref(false)
  const invalidMemberIds = ref([])

  async function openMembers(library) {
    membersResource.clear(); candidatesResource.clear(); candidateScope = null
    memberLibrary.value = library
    invalidMemberIds.value = []; candidateUserId.value = null
    memberDialog.value = true
    return membersResource.load(library.id)
  }

  function retryMembers() {
    return memberLibrary.value ? membersResource.load(memberLibrary.value.id) : false
  }

  function searchMemberCandidates(query) {
    const trimmed = query.trim(), libraryId = memberLibrary.value?.id
    if (!trimmed || !libraryId) {
      candidatesResource.clear(); candidateScope = null
      return false
    }
    const nextScope = JSON.stringify([libraryId, trimmed])
    const clear = candidateScope !== nextScope
    candidateScope = nextScope
    return candidatesResource.load({ libraryId, query: trimmed }, { clear })
  }

  function addSelectedMember() {
    if (memberSaving.value) return
    if (membersResource.loading.value || membersResource.error.value || !membersResource.hasLoaded.value) return
    const candidate = memberCandidates.value.find(item => item.user_id === candidateUserId.value)
    if (!candidate) return
    if (isDuplicateMember(members.value, candidate.user_id)) {
      return msgError('该成员已在权限列表中')
    }
    members.value.push({
      user_id: candidate.user_id,
      username: candidate.username,
      real_name: candidate.real_name,
      role: 'viewer',
    })
    candidateUserId.value = null
  }

  function removeMember(index) {
    if (memberSaving.value) return
    if (membersResource.loading.value || membersResource.error.value) return
    const [removed] = members.value.splice(index, 1)
    invalidMemberIds.value = invalidMemberIds.value.filter(userId => userId !== removed.user_id)
  }

  async function saveMembers() {
    if (memberSaving.value) return
    if (membersResource.loading.value || membersResource.error.value || !membersResource.hasLoaded.value) return
    if (!memberLibrary.value) return msgError('请重新选择知识库')
    const payload = {
      members: members.value.map(member => ({ user_id: member.user_id, role: member.role })),
    }
    invalidMemberIds.value = []
    memberSaving.value = true
    try {
      await knowledgeClient.put(`/libraries/${memberLibrary.value.id}/members`, payload, { suppressToast: true })
      await loadLibraries()
      memberDialog.value = false
      msgSuccess('保存权限')
    } catch (error) {
      const invalidUserIds = error.response?.data?.detail?.invalid_user_ids
      if (Array.isArray(invalidUserIds) && invalidUserIds.length) {
        invalidMemberIds.value = invalidUserIds
        msgError('部分成员账号已失效，请移除后重试', error)
      } else {
        msgError('成员权限保存失败，请重试', error)
      }
    } finally {
      memberSaving.value = false
    }
  }

  function resetMemberDialog() {
    membersResource.clear(); candidatesResource.clear(); candidateScope = null
    memberLibrary.value = null
    members.value = []
    memberCandidates.value = []
    candidateUserId.value = null
    invalidMemberIds.value = []
  }

  watch(memberDialog, open => { if (!open) resetMemberDialog() })

  return {
    membersResource,
    candidatesResource,
    memberDialog,
    memberLibrary,
    members,
    memberCandidates,
    candidateUserId,
    memberSearchLoading,
    memberSaving,
    invalidMemberIds,
    openMembers,
    retryMembers,
    searchMemberCandidates,
    addSelectedMember,
    removeMember,
    saveMembers,
    resetMemberDialog,
  }
}
