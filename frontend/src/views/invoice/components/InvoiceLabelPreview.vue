<template>
  <section aria-label="面单预览">
    <div class="preview-tools">
      <div v-if="shipment.page_count > 1" class="pages">
        <GlassButton :disabled="page === 1" @click="page--">上一页</GlassButton>
        <span>{{ page }} / {{ shipment.page_count }}</span>
        <GlassButton :disabled="page >= shipment.page_count" @click="page++">下一页</GlassButton>
      </div>
      <GlassButton :loading="downloading" @click="download">下载 PDF</GlassButton>
    </div>
    <p v-if="failed" role="alert">
      {{ failed }}，可下载 PDF 查看。
      <el-button link type="primary" @click="load">重新预览</el-button>
    </p>
    <img v-else-if="url" :key="url" :src="url" :alt="shipment.tracking_no + ' 面单第 ' + page + ' 页'" @error="failed = '无法显示面单图片'" />
    <p v-else role="status">正在加载面单…</p>
  </section>
</template>

<script setup>
import { onScopeDispose, ref, watch } from 'vue'
import { invoiceShipping } from '@/api/invoiceShipping'
import { downloadBlob } from '@/utils/download'
import { msgError } from '@/utils/feedback'

const props = defineProps({ invoiceId: Number, shipment: Object })
const page = ref(1)
const failed = ref('')
const downloading = ref(false)
const url = ref('')
const file = new AbortController()
let preview
function clear() {
  preview?.abort()
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
}
async function load() {
  clear()
  failed.value = ''
  preview = new AbortController()
  const { signal } = preview
  try {
    const result = await invoiceShipping.preview(props.invoiceId, props.shipment.id, page.value, signal)
    if (signal.aborted) return
    if (!(result.data instanceof Blob) || !result.data.size) failed.value = '未收到有效面单图片'
    else url.value = URL.createObjectURL(result.data)
  } catch (failure) {
    if (!signal.aborted) failed.value = failure.response?.status === 403 ? '无权访问面单' : '面单预览请求失败'
  }
}
async function download() {
  if (downloading.value) return
  downloading.value = true
  try {
    const response = await invoiceShipping.label(props.invoiceId, props.shipment.id, file.signal)
    if (!file.signal.aborted) downloadBlob(response, props.shipment.tracking_no + '.pdf')
  } catch (failure) {
    if (!file.signal.aborted) msgError('面单下载失败，请稍后重新下载。', failure)
  } finally { downloading.value = false }
}
watch(page, load, { immediate: true })
onScopeDispose(() => { clear(); file.abort() })
</script>

<style scoped>
.preview-tools, .pages { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.preview-tools { justify-content: flex-end; margin-bottom: 12px; }
.pages { margin-right: auto; font-variant-numeric: tabular-nums; }
img { display: block; width: 100%; max-width: 520px; margin: 0 auto; border: 1px solid var(--border-color); }
@media (max-width: 640px) {
  .preview-tools :deep(button) { min-height: 44px; }
}
</style>
