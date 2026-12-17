<template>
  <span v-if="error || current" role="status" :title="error || invoiceSyncTaskMessage(current)">
    {{ error || (compact ? invoiceSyncTaskText(current) : invoiceSyncTaskMessage(current)) }}
    <el-button v-if="!error && current?.status === 'uncertain' && originalOrderReviewField(current.category)"
      v-permission="'invoice:admin'" link type="primary" :disabled="resolving" :loading="resolving" @click.stop="resolveReview">人工核对后结束</el-button>
  </span>
</template>

<script setup>
import { onScopeDispose, ref, watch } from 'vue'
import { useInvoiceSyncActivity } from '../composables/invoiceSyncActivity'
import { getInvoiceSyncTask, resolveInvoiceSyncUncertain } from '@/api/invoice'
import { useAuthStore } from '@/stores/auth'
import { promptAction } from '@/utils/feedback'
import { invoiceSyncTaskActive, invoiceSyncTaskMessage, invoiceSyncTaskText, originalOrderReviewField } from '../composables/invoiceSyncTaskState'

const props = defineProps({
  invoiceId: { type: [Number, String], required: true },
  task: { type: Object, default: null },
  compact: { type: Boolean, default: false },
  active: { type: Boolean, default: true },
})
const emit = defineEmits(['updated', 'finished'])
const current = ref(null)
const error = ref('')
const resolving = ref(false)
const auth = useAuthStore()
const pageActive = useInvoiceSyncActivity()
let timer, controller, generation = 0
let pollDelay = 3000
function stop() {
  generation++
  pollDelay = 3000
  clearTimeout(timer)
  controller?.abort()
}
function schedule() {
  if (pageActive.value && props.active && invoiceSyncTaskActive(current.value)) timer = setTimeout(refresh, pollDelay)
}
async function resolveReview() {
  const ticket = generation
  const task = current.value
  resolving.value = true
  try {
    let answer
    try {
      const field = originalOrderReviewField(task.category)
      answer = await promptAction(`请核对小满原单${field}并填写处理依据。结束后方舟不会重发本次任务。`, '人工核对后结束', {
        inputValidator: value => value?.trim().length >= 10 || '请至少填写10字核对依据',
        confirmButtonText: '确认已核对并结束',
      })
    } catch { return }
    if (ticket !== generation) return
    const result = await resolveInvoiceSyncUncertain(task.invoice_id, {
      resolution: 'close_before_send', sync_task_id: task.id, reason: answer.value.trim(),
    })
    if (ticket !== generation) return
    current.value = result
    emit('updated', result)
    emit('finished')
  } finally {
    resolving.value = false
  }
}
async function refresh() {
  const ticket = generation
  const identity = current.value?.id
  controller = new AbortController()
  try {
    const task = await getInvoiceSyncTask(props.invoiceId, { signal: controller.signal, suppressToast: true })
    if (ticket !== generation) return
    if (!task || task.id !== identity || String(task.invoice_id) !== String(props.invoiceId)) {
      error.value = '订单或同步任务已变化，请刷新订单'
      return
    }
    pollDelay = 3000
    error.value = ''
    current.value = task
    emit('updated', task)
    if (!invoiceSyncTaskActive(task)) emit('finished')
    else schedule()
  } catch (failure) {
    if (ticket !== generation) return
    if (failure.response?.status === 503) {
      error.value = '暂时无法读取同步进度，系统会自动刷新，无需重复提交'
      pollDelay = Math.min(pollDelay * 2, 30000)
      schedule()
      return
    }
    error.value = [401, 403, 404].includes(failure.response?.status)
      ? '权限或订单已变化，请刷新订单' : '暂时无法读取同步结果，请刷新订单；无需重复提交'
  }
}
watch(() => [props.invoiceId, props.task, props.active], () => {
  stop()
  current.value = props.task
  error.value = ''
  schedule()
}, { immediate: true })
watch(() => JSON.stringify([auth.user?.id, auth.roles, auth.permissions]), () => {
  stop()
  current.value = null
  error.value = '账号或权限已变化，请刷新订单'
})
onScopeDispose(stop)
watch(pageActive, () => { stop(); schedule() }, { flush: 'sync' })
</script>
