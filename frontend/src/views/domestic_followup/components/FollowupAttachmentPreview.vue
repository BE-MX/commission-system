<template>
  <div v-if="attachments.length" :class="showRecognition ? 'attachment-recognition' : 'attachment-links'">
    <div v-for="(attachment, index) in attachments" :key="attachment.id">
      <GlassButton variant="link" @click="preview(attachment.id)">
        查看截图 {{ attachment.seq || index + 1 }}
      </GlassButton>
      <template v-if="showRecognition">
        <details v-if="attachment.ocr_text" class="recognition-text" open>
          <summary>识别文字</summary>
          <pre>{{ attachment.ocr_text }}</pre>
        </details>
        <p v-if="attachment.unreadable_note" class="recognition-note">{{ attachment.unreadable_note }}</p>
        <p v-else-if="attachment.ocr_status === 'failed'" class="recognition-note">文字识别失败，请查看原图并手动补充。</p>
        <p v-else-if="attachment.ocr_status === 'pending'" class="recognition-note" role="status">文字仍在识别中，可稍后从「我的草稿」继续核对。</p>
        <p v-else-if="!attachment.ocr_text" class="recognition-note">未识别到文字，请查看原图并手动补充。</p>
      </template>
    </div>
  </div>
  <el-image-viewer v-if="previewUrl" :url-list="[previewUrl]" teleported @close="closePreview" />
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import GlassButton from '@/components/GlassButton.vue'
import { apiError, followupApi } from '@/api/domesticFollowup'
import { msgError } from '@/utils/feedback'

const props = defineProps({ attachments: { type: Array, required: true }, showRecognition: Boolean })
const previewUrl = ref('')
let previewRequest = 0

function closePreview() {
  previewRequest += 1
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
}

async function preview(id) {
  closePreview()
  const request = previewRequest
  try {
    const url = await followupApi.attachmentUrl(id)
    if (request === previewRequest) previewUrl.value = url
    else URL.revokeObjectURL(url)
  } catch (error) {
    if (request === previewRequest) msgError(apiError(error, '截图加载失败'), error)
  }
}

watch(() => props.attachments, closePreview)
onBeforeUnmount(closePreview)
</script>

<style scoped>
.attachment-links { display: flex; flex-wrap: wrap; gap: 8px; }
.attachment-recognition { display: grid; gap: 12px; margin: 12px 0; }
.recognition-text { margin-top: 4px; }
.recognition-text summary { cursor: pointer; font-size: 13px; }
.recognition-text pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; font-size: 13px; margin: 8px 0; max-height: 240px; overflow-y: auto; }
.recognition-note { margin: 6px 0; font-size: 13px; overflow-wrap: anywhere; }
</style>
