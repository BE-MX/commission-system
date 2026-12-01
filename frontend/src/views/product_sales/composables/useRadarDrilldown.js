/**
 * 产品风向标 2.0 细分下钻状态：
 * - 大区 / 国家 / 渠道偏好排行抽屉（支持实时切换维度）
 * - 备货分层矩阵单格 SKU 清单抽屉（需 trend + stock:read 权限）
 */
import { reactive } from 'vue'

import { getRadarSegment, getRadarStockCell } from '@/api/productSales'
import { errorMessage as toErrorMessage } from '@/utils/errors'

export function useRadarDrilldown({ radar, loading, scopeParams }) {
  const segment = reactive({
    visible: false,
    loading: false,
    error: '',
    type: '',
    value: '',
    label: '',
    dim: 'color',
    data: null,
  })
  let segmentSeq = 0

  async function fetchSegment(type, value, label, dim, { preserveData = false } = {}) {
    if (!radar.value) return
    const seq = ++segmentSeq
    Object.assign(segment, {
      visible: true,
      loading: true,
      error: '',
      type,
      value,
      label: label || value,
      dim,
      ...(preserveData ? {} : { data: null }),
    })
    try {
      const data = await getRadarSegment({
        segment_type: type,
        segment_value: value,
        grade: radar.value.grade,
        dim,
        window: radar.value.window.days,
        only_mine: radar.value.only_mine,
        ...scopeParams(),
      }, { suppressToast: true })
      if (seq === segmentSeq) segment.data = data
    } catch (failure) {
      if (seq === segmentSeq) segment.error = toErrorMessage(failure)
    } finally {
      if (seq === segmentSeq) segment.loading = false
    }
  }

  function openSegment(type, value, label, dim = 'color') {
    if (loading.value || !radar.value) return
    fetchSegment(type, value, label, dim, { preserveData: false })
  }

  function changeSegmentDim(dim) {
    if (!segment.type || !segment.value) return
    fetchSegment(segment.type, segment.value, segment.label, dim, { preserveData: true })
  }

  const stockCell = reactive({
    visible: false,
    loading: false,
    error: '',
    cell: '',
    data: null,
  })
  let stockCellSeq = 0

  async function openStockCell(cell) {
    if (loading.value || !radar.value || !radar.value.inventory?.authorized) return
    const seq = ++stockCellSeq
    Object.assign(stockCell, { visible: true, loading: true, error: '', cell, data: null })
    try {
      const data = await getRadarStockCell({
        cell,
        grade: radar.value.grade,
        window: radar.value.window.days,
      }, { suppressToast: true })
      if (seq === stockCellSeq) stockCell.data = data
    } catch (failure) {
      if (seq === stockCellSeq) stockCell.error = toErrorMessage(failure)
    } finally {
      if (seq === stockCellSeq) stockCell.loading = false
    }
  }

  function resetDrilldowns({ clearData = false } = {}) {
    segmentSeq += 1
    stockCellSeq += 1
    segment.visible = false
    stockCell.visible = false
    if (clearData) {
      segment.data = null
      stockCell.data = null
    }
  }

  return { segment, stockCell, openSegment, changeSegmentDim, openStockCell, resetDrilldowns }
}
