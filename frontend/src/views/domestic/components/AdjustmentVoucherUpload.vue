<template>
  <div class="voucher-upload">
    <AppUpload v-if="!disabled && retainedCount < limit" ref="upload" class="voucher-transfer" :model-value="files" :upload-fn="selectFile"
      :show-list="false" :limit="limit - retainedCount" :max-size-mb="20" accept="image/jpeg,image/png,image/webp"
      button-text="选择图片" multiple transfer />
    <div v-if="files.length" class="voucher-files">
      <div v-for="(file, index) in files" :key="file.url" class="voucher-file">
        <el-image :src="file.url" :preview-src-list="files.map(item => item.url)" :initial-index="index"
          :alt="file.name" class="voucher-thumb" fit="cover" preview-teleported />
        <GlassButton variant="link" :disabled="disabled" :aria-label="`移除第 ${index + 1} 张图片`" @click="removeFile(index)">移除</GlassButton>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, ref } from 'vue'
import AppUpload from '@/components/AppUpload.vue'
import GlassButton from '@/components/GlassButton.vue'
import { uploadAdjustmentVoucher } from '@/api/domestic'

const files = defineModel({ type: Array, required: true })
const uploading = defineModel('uploading', { type: Boolean, default: false })
const props = defineProps({ customerId: { type: Number, required: true }, disabled: Boolean, retainedCount: { type: Number, default: 0 } })
const limit = 9
const upload = ref(null)
const urls = new Set()
const controller = new AbortController()
let queue = Promise.resolve()
let pending = 0

function selectFile(raw, onProgress) {
  pending += 1
  uploading.value = true
  const uploadTask = queue.then(async () => {
    if (controller.signal.aborted) return {}
    const { data } = await uploadAdjustmentVoucher(props.customerId, raw, onProgress, controller.signal)
    if (controller.signal.aborted) return {}
    const url = URL.createObjectURL(raw)
    urls.add(url)
    files.value.push({ id: data.id, name: raw.name || '凭证图片', url })
    return { url }
  }).finally(() => {
    pending -= 1
    if (!controller.signal.aborted) uploading.value = pending > 0
  })
  // A failed image must not prevent subsequent selections from uploading.
  queue = uploadTask.catch(() => {})
  return uploadTask
}

function removeFile(index) {
  const [{ url }] = files.value.splice(index, 1)
  URL.revokeObjectURL(url)
  urls.delete(url)
}

function paste(event) {
  if (!upload.value || event.defaultPrevented) return
  const images = Array.from(event.clipboardData?.items || [])
    .filter(item => item.kind === 'file' && item.type.startsWith('image/'))
    .map(item => item.getAsFile()).filter(Boolean)
  if (!images.length) return
  event.preventDefault()
  upload.value.uploadFiles(images)
}

defineExpose({ paste })
onBeforeUnmount(() => {
  controller.abort()
  urls.forEach(url => URL.revokeObjectURL(url))
})
</script>

<style scoped>
.voucher-upload { width: 100%; min-width: 0; }
.voucher-transfer { box-sizing: border-box; }
.voucher-files { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.voucher-file { display: grid; justify-items: center; }
.voucher-thumb { display: block; width: 56px; height: 56px; border-radius: var(--radius-md); }
.voucher-transfer :deep(.progress-item) { flex-wrap: wrap; }
.voucher-transfer :deep(.progress-name) { max-width: 100%; }
</style>
