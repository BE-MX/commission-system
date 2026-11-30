export function aliasRows(mapping = {}) {
  return Object.entries(mapping).map(([name, userId]) => ({ name, userId }))
}

export function validateAliases(rows, pilot) {
  const names = new Set()
  for (const row of rows) {
    if (row.name.length > 200) return 'AW 负责人显示名不能超过 200 字。'
    if (!row.name.trim()) return '请填写 AW 负责人完整显示名。'
    if (names.has(row.name)) return 'AW 负责人显示名重复，请保留一条映射。'
    names.add(row.name)
    if (!row.userId) return '请为每位 AW 负责人选择方舟业务员。'
    const unchanged = pilot.source?.owner_aliases?.[row.name] === row.userId
    if (!unchanged && !(pilot.staff || []).some(user => user.id === row.userId)) return '请选择有效的在职业务员。'
  }
  if (pilot.owner_alias && !rows.some(row => row.name === pilot.owner_alias && row.userId === pilot.user_id)) {
    return '独立试点业务员的负责人映射必须保留，请在店铺配置中调整。'
  }
  return ''
}
