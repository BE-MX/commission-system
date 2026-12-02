const CHANNELS = {
  worknotice: '钉钉个人工作通知',
  work_notice: '钉钉个人工作通知',
  webhook_at: '战报群@提醒（历史）',
  webhook_group: '战报群（历史）',
  group: '战报群（历史）',
  webhook: '群机器人（历史）',
}
const STATUSES = { failed: '发送失败', pending: '待发送', sending: '发送中', degraded: '已群内提醒', uncertain: '状态待核对' }

export const isPersonalDelivery = delivery => ['worknotice', 'work_notice'].includes(delivery.channel)

export function deliveryStatusText(delivery) {
  if (delivery.status === 'sent') {
    return isPersonalDelivery(delivery) ? '钉钉已受理' : '已发送'
  }
  return STATUSES[delivery.status] || '状态待核对'
}

export function deliverySummary(delivery) {
  const channel = CHANNELS[delivery.channel] || delivery.channel || '投递通道'
  const error = delivery.last_error && delivery.status !== 'sent' ? `：${delivery.last_error}` : ''
  return `${channel} · ${deliveryStatusText(delivery)}${error}`
}

export function reportResendFeedback(report) {
  const deliveries = report?.deliveries || []
  if (!deliveries.length) return { type: 'warning', text: '暂无投递记录，补发结果待核对，请刷新查看' }
  const personal = deliveries.filter(isPersonalDelivery)
  const type = personal.some(d => d.status === 'failed') ? 'error'
    : personal.length && personal.every(d => d.status === 'sent') ? 'success' : 'warning'
  return { type, text: `补发结果：${deliveries.map(deliverySummary).join('；')}` }
}

// Both entry points own the same request feedback; the HTTP layer stays silent.
export async function resendReportWithFeedback(id, api, notify) {
  try {
    const report = await api.resendReport(id, { suppressToast: true })
    const feedback = reportResendFeedback(report)
    notify(feedback.type, feedback.text)
    return report
  } catch (error) {
    const detail = error?.response?.data?.detail
    const message = typeof detail === 'string' ? detail : error?.response?.data?.message
    notify('warning', message || '补发请求未能确认结果，请刷新查看投递状态后再操作')
    return null
  }
}
