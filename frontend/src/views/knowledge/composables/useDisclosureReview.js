import { computed, ref } from 'vue'

import { useListPage } from '@/composables/useListPage'
import { useTableView } from '@/composables/useTableView'
import {
  approveDisclosure,
  blockDisclosure,
  importDisclosures,
  listDisclosures,
  returnDisclosure,
} from '@/api/knowledge'
import { confirmAction, msgError, msgSuccessText, msgWarning } from '@/utils/feedback'
import {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  canApproveRow,
  canBlockRow,
  canReturnRow,
  disclosureStatusMeta,
  parseAliasText,
} from '../disclosurePresentation.js'

export {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  canApproveRow,
  canBlockRow,
  canReturnRow,
  disclosureStatusMeta,
  parseAliasText,
}

export function useDisclosureReview() {
  const tableView = useTableView('knowledge-disclosure-review', DISCLOSURE_COLUMN_DEFS)

  const listPageState = useListPage(
    async (params, { signal }) => {
      const clean = { page: params.page, page_size: params.page_size }
      if (params.status) clean.status = params.status
      if (params.keyword?.trim()) clean.keyword = params.keyword.trim()
      if (params.include_retired) clean.include_retired = true
      if (params.sort_field) {
        clean.sort_field = params.sort_field
        clean.sort_order = params.sort_order
      }
      const resp = await listDisclosures(clean, { signal })
      return resp?.data || { items: [], total: 0 }
    },
    {
      pageSize: 20,
      immediate: true,
      searchForm: { status: '', keyword: '', include_retired: false },
    },
  )

  const approveDialog = ref(false)
  const activeItem = ref(null)
  const submitting = ref(false)
  const approveForm = ref({
    section_index: null,
    is_shareable: false,
    has_price_authority: false,
    aliasesText: '',
    valid_until: '',
    applicability: '',
  })

  const hasActiveFilters = computed(() => (
    Boolean(
      listPageState.searchForm.status
      || listPageState.searchForm.keyword?.trim()
      || listPageState.searchForm.include_retired,
    )
  ))

  function canShareActiveItem() {
    return Boolean(activeItem.value && activeItem.value.purpose === 'public_fact' && !activeItem.value.is_mandatory)
  }

  function openApprove(row) {
    activeItem.value = row
    const allowShare = row.purpose === 'public_fact' && !row.is_mandatory
    const defaultSection = row.available_sections?.length
      ? (row.available_sections[0]?.section_index ?? null)
      : row.section_index
    approveForm.value = {
      section_index: defaultSection,
      is_shareable: allowShare ? Boolean(row.is_shareable) : false,
      has_price_authority: Boolean(row.has_price_authority),
      aliasesText: (row.aliases || []).join(', '),
      valid_until: row.valid_until || '',
      applicability: row.applicability || '',
    }
    approveDialog.value = true
  }

  async function submitApprove() {
    if (!activeItem.value || submitting.value) return
    submitting.value = true
    try {
      const payload = {
        is_shareable: canShareActiveItem() ? Boolean(approveForm.value.is_shareable) : false,
        has_price_authority: Boolean(approveForm.value.has_price_authority),
        aliases: parseAliasText(approveForm.value.aliasesText),
        valid_until: approveForm.value.valid_until || null,
        applicability: approveForm.value.applicability || '',
      }
      if (approveForm.value.section_index !== null && approveForm.value.section_index !== undefined) {
        payload.section_index = Number(approveForm.value.section_index)
      }
      await approveDisclosure(activeItem.value.id, payload)
      approveDialog.value = false
      msgSuccessText('已核准对客口径')
      await listPageState.refreshUpdate()
    } finally {
      submitting.value = false
    }
  }

  async function handleReturn(row, noteInput) {
    const note = String(noteInput || '').trim()
    if (!note) {
      msgError('请输入退回修改意见')
      return false
    }
    submitting.value = true
    try {
      await returnDisclosure(row.id, note)
      msgSuccessText('已退回作者修改')
      await listPageState.refreshUpdate()
      return true
    } finally {
      submitting.value = false
    }
  }

  async function handleBlock(row) {
    try {
      await confirmAction(
        `确认熔断「${row.document_title || ''}」第 ${row.section_index} 段的对客使用权限？若该段为必带红线，自动接管将转人工。`,
        '确认熔断对客口径',
        { type: 'warning', confirmButtonText: '确认熔断' },
      )
    } catch {
      return
    }
    submitting.value = true
    try {
      await blockDisclosure(row.id, '管理员人工熔断')
      msgSuccessText('已熔断对客使用')
      await listPageState.refreshUpdate()
    } finally {
      submitting.value = false
    }
  }

  async function handleImportProfile() {
    submitting.value = true
    try {
      const resp = await importDisclosures()
      const data = resp?.data || {}
      const skippedText = data.skipped ? `，跳过 ${data.skipped}` : ''
      if (data.mandatory_skipped > 0) {
        if (data.switched_to_db) {
          msgWarning(`已导入 ${data.total || 0} 条，但有 ${data.mandatory_skipped} 条必带红线被跳过；系统已保持数据库授权模式，必带红线按失败关闭处理`)
        } else {
          msgWarning(`已导入 ${data.total || 0} 条，但有 ${data.mandatory_skipped} 条必带红线被跳过，已阻止切换至数据库授权模式以保持失败关闭`)
        }
      } else {
        msgSuccessText(`已按哈希反查导入 ${data.total || 0} 条（生效 ${data.active || 0}，待审 ${data.needs_review || 0}${skippedText}）`)
      }
      await listPageState.handleReset()
    } finally {
      submitting.value = false
    }
  }

  return {
    ...tableView,
    listPageState,
    filters: listPageState.searchForm,
    rows: listPageState.list,
    total: listPageState.total,
    page: listPageState.page,
    pageSize: listPageState.pageSize,
    loading: listPageState.loading,
    hasActiveFilters,
    approveDialog,
    activeItem,
    submitting,
    approveForm,
    canShareActiveItem,
    openApprove,
    submitApprove,
    handleReturn,
    handleBlock,
    handleImportProfile,
  }
}
