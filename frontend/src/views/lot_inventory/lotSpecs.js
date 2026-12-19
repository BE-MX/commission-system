export function specs(row) {
  const size = /^\d+(\.\d+)?$/.test(row.size) ? row.size + '″' : row.size
  const grams = row.weight_grams ?? (row.unit === 'gram' ? 1 : null)
  return [size, row.color, grams && Number(grams) + 'g'].filter(Boolean).join('  ·  ')
}
