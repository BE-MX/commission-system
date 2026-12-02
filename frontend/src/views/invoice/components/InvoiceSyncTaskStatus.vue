<template>
  <span v-if="error || current" role="status" :title="error || invoiceSyncTaskMessage(current)">
    {{ error || (compact ? invoiceSyncTaskText(current) : invoiceSyncTaskMessage(current)) }}
  </span>
</template>

<script setup>
import { onActivated, onDeactivated, onScopeDispose, ref, watch } from 'vue'
import { getInvoiceSyncTask } from '@/api/invoice'
import { useAuthStore } from '@/stores/auth'
import { invoiceSyncTaskActive, invoiceSyncTaskMessage, invoiceSyncTaskText } from '../composables/invoiceSyncTaskState'

const props = defineProps({
  invoiceId: { type: [Number, String], required: true },
  task: { type: Object, default: null },
  compact: { type: Boolean, default: false },
  active: { type: Boolean, default: true },
})
const emit = defineEmits(['updated', 'finished'])
const current = ref(null)
const error = ref('')
const auth = useAuthStore()
let timer, controller, generation = 0
function stop() {
  generation++
  clearTimeout(timer)
  controller?.abort()
}
function schedule() {
  if (props.active && invoiceSyncTaskActive(current.value)) timer = setTimeout(refresh, 3000)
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
    current.value = task
    emit('updated', task)
    if (!invoiceSyncTaskActive(task)) emit('finished')
    else schedule()
  } catch (failure) {
    if (ticket !== generation) return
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
onDeactivated(stop)
onActivated(() => { stop(); schedule() })
</script>
