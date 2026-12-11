import { quoteSemifinished } from '@/api/semifinished'
import { msgWarning } from '@/utils/feedback'

// Shared by desktop table and mobile cards; preserve production quantity/quote behavior.
export function useInvoiceProductionMaterials(updateLineTotal) {
  async function loadSemifinished(row) {
    if (!row.product_id) {
      row.semifinished_enabled = false
      row.semifinished_plan = []
      msgWarning('该产品尚未绑定 OKKI 产品，不能自动使用半成品')
      return
    }
    row.semifinished_loading = true
    try {
      const quote = await quoteSemifinished({
        product_id: row.product_id,
        finished_qty: Number(row.quantity || 1),
      })
      row.semifinished_plan = (quote.items || []).map((item) => ({
        material_id: item.material_id,
        material_code: item.material_code,
        size: item.size,
        color_code: item.color_code,
        available_grams: Number(item.available_grams),
        quantity_grams: Number(item.suggested_qty_grams),
      }))
    } catch (error) {
      row.semifinished_enabled = false
      row.semifinished_plan = []
      msgWarning(
        error?.response?.data?.detail || error.message || '半成品计划计算失败',
      )
    } finally {
      row.semifinished_loading = false
    }
  }

  function onSemifinishedToggle(row, enabled) {
    if (enabled) loadSemifinished(row)
    else row.semifinished_plan = []
  }

  function onQuantityChange(row) {
    updateLineTotal(row)
    if (row.semifinished_enabled) loadSemifinished(row)
  }

  return { loadSemifinished, onSemifinishedToggle, onQuantityChange }
}
