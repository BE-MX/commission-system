import { computed, reactive, ref, watch } from 'vue'

import { getKnowledgeMetaOptions, getRevisionMeta, updateRevisionMeta } from '@/api/knowledge'
import { useAuthStore } from '@/stores/auth'
import { formatBeijingDate } from '@/utils/datetime'
import { msgError, msgSuccess } from '@/utils/feedback'
import {
  buildMetaUpdatePayload,
  canAccessRevisionMeta,
  disclosureHintMeta,
  formatAliasList,
} from './knowledgeMetaPresentation.js'

function toDateStr(raw) {
  return raw ? formatBeijingDate(raw, { fallback: '' }) : ''
}

export function useKnowledgeMetaPanel(props, emit) {
  const auth = useAuthStore()
  const activeTab = ref('meta')
  const loading = ref(false)
  const ownerSearchLoading = ref(false)
  const saving = ref(false)
  const loadError = ref('')
  const meta = ref(null)
  const options = reactive({
    knowledge_type: [],
    knowledge_unit_kind: [],
    knowledge_market: [],
    knowledge_customer_type: [],
    knowledge_product_line: [],
    authority_levels: [],
    audiences: [],
    owners: [],
  })
  const form = reactive({
    knowledge_type: 'general',
    unit_kind: 'rule',
    authority_level: 'standard',
    markets: [],
    customer_types: [],
    product_lines: [],
    review_due_at: '',
    valid_from: '',
    valid_until: '',
    owner_user_id: null,
  })
  const sections = ref([])
  const selectedSectionIndex = ref(0)

  const hasWritePermission = computed(
    () => auth.hasPermission('knowledge:write') || auth.hasPermission('knowledge:admin'),
  )
  const canEditMeta = computed(() => canAccessRevisionMeta({
    document: props.document,
    canSave: props.canSave,
    hasWritePermission: hasWritePermission.value,
  }))
  const isPendingRevision = computed(() => Boolean(meta.value?.is_pending_revision))
  const isPublishedRevision = computed(() => Boolean(meta.value?.is_published))
  const activeSection = computed(
    () => sections.value.find(item => item.section_index === selectedSectionIndex.value) || sections.value[0] || null,
  )
  const disclosureHint = computed(() => disclosureHintMeta(activeSection.value))

  let optionsLoaded = false
  let defaultOwners = []
  let selectedOwnerCache = null
  let requestSeq = 0
  let ownerSearchSeq = 0

  function mergeSelectedOwner(list, ownerId) {
    if (!ownerId || !selectedOwnerCache || selectedOwnerCache.id !== ownerId) return list
    if (list.some(item => item.id === ownerId)) return list
    return [selectedOwnerCache, ...list]
  }

  function hydrateFromMeta(data) {
    meta.value = data
    const app = data?.applicability && typeof data.applicability === 'object' ? data.applicability : {}
    form.knowledge_type = data?.knowledge_type || 'general'
    form.unit_kind = data?.unit_kind || 'rule'
    form.authority_level = data?.authority_level || 'standard'
    form.markets = Array.isArray(app.markets) ? [...app.markets] : []
    form.customer_types = Array.isArray(app.customer_types) ? [...app.customer_types] : []
    form.product_lines = Array.isArray(app.product_lines) ? [...app.product_lines] : []
    form.review_due_at = toDateStr(data?.review_due_at)
    form.valid_from = toDateStr(data?.valid_from)
    form.valid_until = toDateStr(data?.valid_until)
    form.owner_user_id = data?.owner_user_id ?? null
    const matched = options.owners.find(item => item.id === form.owner_user_id)
    if (matched) selectedOwnerCache = matched

    sections.value = (data?.sections || []).map(sec => ({
      ...sec,
      aliasesText: formatAliasList(sec.aliases),
      en_text: sec.en_text || '',
      is_en_verified: Boolean(sec.is_en_verified),
      valid_from: toDateStr(sec.valid_from),
      valid_until: toDateStr(sec.valid_until),
    }))
    if (!sections.value.some(sec => sec.section_index === selectedSectionIndex.value)) {
      selectedSectionIndex.value = sections.value[0]?.section_index ?? 0
    }
  }

  async function ensureOptions(includeOwnerId = null) {
    if (optionsLoaded && (!includeOwnerId || options.owners.some(u => u.id === includeOwnerId))) return
    try {
      const params = includeOwnerId ? { owner_id: includeOwnerId } : {}
      const res = await getKnowledgeMetaOptions(params)
      const data = res?.data || {}
      Object.assign(options, data)
      if (!optionsLoaded) defaultOwners = data.owners || []
      const hit = includeOwnerId ? options.owners.find(u => u.id === includeOwnerId) : null
      if (hit) selectedOwnerCache = hit
      optionsLoaded = true
    } catch {
      // Leave empty until explicit retry
    }
  }

  async function searchOwners(query = '') {
    const clean = String(query || '').trim()
    if (!clean) {
      options.owners = mergeSelectedOwner(defaultOwners, form.owner_user_id)
      return
    }
    const seq = ++ownerSearchSeq
    ownerSearchLoading.value = true
    try {
      const res = await getKnowledgeMetaOptions({ owner_q: clean })
      if (seq !== ownerSearchSeq) return
      options.owners = res?.data?.owners || []
    } catch {
      if (seq === ownerSearchSeq) options.owners = []
    } finally {
      if (seq === ownerSearchSeq) ownerSearchLoading.value = false
    }
  }

  function resetOwnerSearch() {
    if (defaultOwners.length) {
      options.owners = mergeSelectedOwner(defaultOwners, form.owner_user_id)
    }
  }

  async function loadMeta() {
    loadError.value = ''
    if (!canAccessRevisionMeta({
      document: props.document,
      canSave: props.canSave,
      hasWritePermission: hasWritePermission.value,
    })) {
      meta.value = null
      sections.value = []
      return
    }
    const seq = ++requestSeq
    const revisionId = props.document.revision_id
    loading.value = true
    try {
      const res = await getRevisionMeta(revisionId)
      if (seq !== requestSeq) return
      await ensureOptions(res?.data?.owner_user_id ?? null)
      if (seq !== requestSeq) return
      hydrateFromMeta(res?.data || null)
    } catch (error) {
      if (seq !== requestSeq) return
      loadError.value = error?.response?.data?.detail || error?.message || '加载知识属性失败'
    } finally {
      if (seq === requestSeq) loading.value = false
    }
  }

  async function saveMeta() {
    if (!canAccessRevisionMeta({
      document: props.document,
      canSave: props.canSave,
      hasWritePermission: hasWritePermission.value,
    })) return
    if (props.editorDirty) {
      msgError('正文存在未保存改动，请先保存草稿')
      return
    }
    if (isPendingRevision.value) {
      msgError('当前修订处于待审批状态，无法直接修改属性')
      return
    }
    if (form.valid_from && form.valid_until && form.valid_until < form.valid_from) {
      msgError('有效期截止日期不能早于开始日期')
      return
    }
    for (const sec of sections.value) {
      if (sec.valid_from && sec.valid_until && sec.valid_until < sec.valid_from) {
        msgError(`第 ${sec.section_index} 段的有效期截止日期不能早于开始日期`)
        return
      }
    }
    saving.value = true
    try {
      const payload = buildMetaUpdatePayload(form, sections.value)
      const res = await updateRevisionMeta(props.document.revision_id, payload)
      const updated = res?.data
      if (updated) {
        hydrateFromMeta(updated)
        emit('meta-saved', updated)
        msgSuccess(updated.forked ? '已基于已发布版本派生新草稿并保存属性' : '知识属性已保存')
      }
    } finally {
      saving.value = false
    }
  }

  watch(
    () => [props.document?.id, props.document?.revision_id, props.canSave, hasWritePermission.value],
    () => { void loadMeta() },
    { immediate: true },
  )

  watch(
    () => form.owner_user_id,
    ownerId => {
      const hit = ownerId ? options.owners.find(item => item.id === ownerId) : null
      if (hit) selectedOwnerCache = hit
    },
  )

  return {
    activeTab,
    loading,
    ownerSearchLoading,
    saving,
    loadError,
    meta,
    options,
    form,
    sections,
    selectedSectionIndex,
    activeSection,
    canEditMeta,
    isPendingRevision,
    isPublishedRevision,
    disclosureHint,
    loadMeta,
    saveMeta,
    searchOwners,
    resetOwnerSearch,
  }
}
