import { ref } from 'vue'

import { useAsyncResource } from '@/composables/useAsyncResource'
import { useTableView } from '@/composables/useTableView'
import {
  approveDisclosure,
  blockDisclosure,
  importDisclosures,
  listDisclosures,
  returnDisclosure,
} from '@/api/knowledge'
import { confirmAction, msgError, msgSuccessText } from '@/utils/feedback'
import {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  disclosureStatusMeta,
  parseAliasText,
} from '../disclosurePresentation.js'

export {
  DISCLOSURE_COLUMN_DEFS,
  DISCLOSURE_STATUS_OPTIONS,
  disclosureStatusMeta,
  parseAliasText,
}

export function useDisclosureReview() {
  const tableView = useTableView('knowledge-disclosure-review', DISCLOSURE_COLUMN_DEFS)
  const statusFilter = ref('needs_review')
  const keyword = ref('')

  const listResource = useAsyncResource(
    async ({ status }, { signal }) => {
      const resp = await listDisclosures(status ? { status } : {}, { signal })
      return resp?.data || []
    },
    { initialData: [] },
  )

  const approveDialog = ref(false)
  const activeItem = ref(null)
  const submitting = ref(false)
  const approveForm = ref({
    is_shareable: false,
    has_price_authority: false,
    aliasesText: '',
    valid_until: '',
    applicability: '',
  })

  function reloadRows(clear = false) {
    return listResource.load({ status: statusFilter.value }, { clear })
  }

  function resetFilters() {
    statusFilter.value = 'needs_review'
    keyword.value = ''
    return reloadRows(true)
  }

  function filteredRows() {
    const q = keyword.value.trim().toLowerCase()
    const rows = listResource.data.value || []
    if (!q) return rows
    return rows.filter(row => {
      const text = `${row.document_title || ''} ${row.section_title || ''} ${row.section_text || ''} ${(row.aliases || []).join(' ')}`.toLowerCase()
      return text.includes(q)
    })
  }

  function openApprove(row) {
    activeItem.value = row
    approveForm.value = {
      is_shareable: Boolean(row.is_shareable),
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
      await approveDisclosure(activeItem.value.id, {
        is_shareable: Boolean(approveForm.value.is_shareable),
        has_price_authority: Boolean(approveForm.value.has_price_authority),
        aliases: parseAliasText(approveForm.value.aliasesText),
        valid_until: approveForm.value.valid_until || null,
        applicability: approveForm.value.applicability || '',
      })
      approveDialog.value = false
      msgSuccessText('已核准对客口径')
      await reloadRows(false)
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
      await reloadRows(false)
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
      await reloadRows(false)
    } finally {
      submitting.value = false
    }
  }

  async function handleImportProfile() {
    submitting.value = true
    try {
      const resp = await importDisclosures()
      const data = resp?.data || {}
      msgSuccessText(`已按哈希反查导入 ${data.total || 0} 条（生效 ${data.active || 0}，待审 ${data.needs_review || 0}）`)
      await reloadRows(true)
    } finally {
      submitting.value = false
    }
  }

  return {
    ...tableView,
    statusFilter,
    keyword,
    listResource,
    approveDialog,
    activeItem,
    submitting,
    approveForm,
    reloadRows,
    resetFilters,
    filteredRows,
    openApprove,
    submitApprove,
    handleReturn,
    handleBlock,
    handleImportProfile,
  }
}
