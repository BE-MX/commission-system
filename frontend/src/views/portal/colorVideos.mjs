export function videoPreviewBody(productCode) {
  const code = productCode.trim()
  if (!code) return {}
  if (!/^[a-z0-9_]{1,32}$/.test(code)) throw new Error('产品代码限 1–32 个小写字母、数字或下划线。')
  return { product_code: code }
}

export function groupVideoPreview({ items, conflicts }) {
  const groups = { create: [], update: [], unchanged: [], conflicts }
  for (const item of items) {
    if (item.action === 'unchanged') groups.unchanged.push(item)
    else if (item.action === 'create' || item.action === 'update') {
      groups[item.action].push({ ...item, selected: true })
    } else {
      throw new Error('无法识别视频绑定操作，请重新预览。')
    }
  }
  return groups
}

export function selectedChanges(groups) {
  return groups ? [...groups.create, ...groups.update].filter(item => item.selected) : []
}

export function canBindVideos(groups, reason) {
  if (!groups || groups.conflicts.length || !reason.trim() || reason.trim().length > 500) return false
  const count = selectedChanges(groups).length
  return count > 0 && count <= 500
}

export function videoBindBody(groups, reason) {
  if (!canBindVideos(groups, reason)) throw new Error('请核对预览、所选条目和操作原因。')
  const items = selectedChanges(groups).map(row => ({
    public_id: row.public_id,
    family_public_id: row.family_public_id,
    grade: row.grade,
    color_key: row.color_key,
    video_asset_id: row.video_asset_id,
    video_reference: row.video_reference,
    cover_asset_id: row.cover_asset_id,
    cover_reference: row.cover_reference,
    shot_grade: row.shot_grade,
    expected_version: row.expected_version,
  }))
  return { items, reason: reason.trim() }
}

export function videoBindSummary({ items }) {
  const created = items.filter(row => row.action === 'create').length
  const updated = items.filter(row => row.action === 'update').length
  const unchanged = items.filter(row => row.action === 'unchanged').length
  return `已新建 ${created} 条，更新 ${updated} 条` + (unchanged ? `，不变 ${unchanged} 条` : '')
}
