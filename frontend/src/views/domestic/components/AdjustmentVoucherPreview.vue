<template>
  <GlassButton v-if="count" variant="link" @click="open = true">{{ buttonText || `查看凭证（${count} 张）` }}</GlassButton>
  <el-dialog v-model="open" title="调整凭证" width="640px" append-to-body align-center :close-on-press-escape="!zoomOpen">
    <div v-if="count > 1" class="voucher-pages" aria-label="选择凭证图片">
      <GlassButton v-for="page in count" :key="page" :variant="index === page - 1 ? 'primary' : 'secondary'"
        :aria-pressed="index === page - 1" :aria-label="`第 ${page} 张凭证`" @click="index = page - 1">{{ page }}</GlassButton>
    </div>
    <el-skeleton v-if="loading" :rows="3" animated />
    <el-alert v-else-if="failed" title="未能加载这张凭证图片" type="error" :closable="false" />
    <button v-else-if="image" type="button" class="voucher-image-button" :aria-label="`放大第 ${index + 1} 张调整凭证`" @click="zoomOpen = true">
      <el-image :src="image" :alt="`第 ${index + 1} 张调整凭证`" class="voucher-image" fit="contain" />
    </button>
    <el-image-viewer v-if="zoomOpen" :url-list="viewerUrls" :initial-index="index" teleported
      @switch="index = $event" @close="zoomOpen = false">
      <el-alert v-if="loading || failed" class="voucher-viewer-status" :title="failed ? '未能加载这张凭证图片' : '正在加载凭证图片'"
        :type="failed ? 'error' : 'info'" :closable="false" />
    </el-image-viewer>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import GlassButton from '@/components/GlassButton.vue'

const props = defineProps({ count: Number, buttonText: String, load: { type: Function, required: true } })
const open = ref(false)
const zoomOpen = ref(false)
const index = ref(0)
const loading = ref(false)
const failed = ref(false)
const urls = reactive(new Map())
const image = computed(() => urls.get(index.value))
const viewerUrls = computed(() => Array.from({ length: props.count }, (_, page) => urls.get(page)))

function releaseUrls() {
  urls.forEach(url => URL.revokeObjectURL(url))
  urls.clear()
}

onBeforeUnmount(releaseUrls)

watch([open, index], async ([visible, selection], _, onCleanup) => {
  if (!visible) {
    zoomOpen.value = false
    releaseUrls()
    index.value = 0
    return
  }
  failed.value = false
  loading.value = !urls.has(selection)
  if (!loading.value) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const blob = await props.load(selection, controller.signal)
    if (controller.signal.aborted) return
    urls.set(selection, URL.createObjectURL(blob))
  } catch {
    if (!controller.signal.aborted) failed.value = true
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
})
</script>

<style scoped>
.voucher-pages { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.voucher-image-button { display: block; width: 100%; padding: 0; border: 0; background: transparent; cursor: zoom-in; }
.voucher-image { display: block; width: 100%; height: min(58dvh, 480px); }
.voucher-viewer-status { position: absolute; top: 48%; width: auto; max-width: 90vw; }
</style>
