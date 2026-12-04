export function invoiceSyncTaskActive(task) {
  return ['pending', 'running'].includes(task?.status)
}

export function invoiceSyncTaskBlocked(task) {
  return invoiceSyncTaskActive(task) || task?.status === 'uncertain'
}

export function originalOrderReviewField(category) {
  if (category === 'invalid_original_exchange_rate') return '汇率'
  return ['negative_original_addition', 'invalid_original_addition'].includes(category) ? '附加费' : ''
}

export function invoiceSyncTaskText(task) {
  if (invoiceSyncTaskActive(task) && task.result?.ok) return '订单已同步，出库等待中'
  const field = originalOrderReviewField(task?.category)
  if (field) {
    if (task.status !== 'uncertain') return '已人工核对'
    return task.category === 'negative_original_addition' ? '负附加费待人工核对' : `${field}待人工核对`
  }
  return ({ pending: '已排队', running: '同步中', done: '已同步', failed: '未发送或同步被拒绝', uncertain: '结果待核对' })[task?.status] || ''
}

export function invoiceSyncTaskMessage(task) {
  if (invoiceSyncTaskActive(task) && task.result?.ok) {
    const receipt = task.result.receipt_generation_status === 'ready' ? '；已加入自动回款任务' : ''
    return `订单已同步，出库等待继续办理，可关闭页面；${task.result.outbound_sync?.message || '系统将自动继续核对'}${receipt}`
  }
  if (task?.status === 'pending') return '已排队，可关闭页面，系统将自动继续同步'
  if (task?.status === 'running') return '正在同步，可关闭页面，无需重复提交'
  if (task?.status === 'uncertain') return task.message || '原同步结果待核对，请联系管理员核对后处理，请勿重复提交'
  if (task?.status === 'done') {
    if (task.result?.outbound_sync?.message) return `订单已同步，出库：${task.result.outbound_sync.message}${task.result.receipt_generation_status === 'ready' ? '；已加入自动回款任务' : ''}`
    return task.result?.receipt_generation_status === 'ready' ? '订单已同步，已加入自动回款任务' : '订单已同步完成'
  }
  if (task?.status === 'failed') return task.message || task.result?.message || '订单未发送或同步被拒绝，请刷新订单核对原因后重试'
  return task?.message || invoiceSyncTaskText(task)
}
