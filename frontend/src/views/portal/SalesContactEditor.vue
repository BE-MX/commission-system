<script setup>
import { computed, onBeforeUnmount, reactive, watch } from 'vue'
import QRCode from 'qrcode'
import { portalAdminApi } from '@/api/portal'
import { normalizeInstagramInput, normalizeWhatsappInput } from './sitePolicy.mjs'

const props = defineProps({
  index: { type: Number, required: true },
  employees: { type: Array, required: true },
  configured: Boolean,
  disabled: Boolean,
})
const contact = defineModel({ type: Object, required: true })
const emit = defineEmits(['remove', 'uploading'])
const channels = [
  { kind: 'whatsapp', label: 'WhatsApp', key: 'whatsapp_qr', missing: '已上传二维码，还需要填写 WhatsApp 号码或链接。' },
  { kind: 'instagram', label: 'Instagram', key: 'instagram_qr', missing: '已上传二维码，还需要填写 Instagram 账号。' },
]
const feedback = reactive({ whatsapp: '', instagram: '' })
const preview = reactive({ whatsapp: {}, instagram: {} })
const fileInputs = {}
const uploads = new Map()
const uploadUnavailable = computed(() => props.disabled || !props.configured)
const maxBytes = 5 * 1024 * 1024

const whatsapp = computed(() => {
  try {
    return normalizeWhatsappInput(contact.value.whatsapp, contact.value.whatsapp_link)
  } catch (error) {
    return { error: error.message }
  }
})
const instagram = computed(() => {
  try {
    const handle = normalizeInstagramInput(contact.value.instagram)
    return { handle, href: handle ? `https://www.instagram.com/${handle}/` : null }
  } catch (error) {
    return { error: error.message }
  }
})
const addresses = computed(() => ({ whatsapp: whatsapp.value, instagram: instagram.value }))

function editChannel(kind) {
  feedback[kind] = ''
  preview[kind].uploadError = ''
}

function commitWhatsapp() {
  if (props.disabled || whatsapp.value.error) return
  const { number, link, notice } = whatsapp.value
  const changed = (contact.value.whatsapp || null) !== number || (contact.value.whatsapp_link || null) !== link
  if (!changed) return
  if ((contact.value.whatsapp || null) !== number) contact.value.whatsapp = number
  if ((contact.value.whatsapp_link || null) !== link) contact.value.whatsapp_link = link
  feedback.whatsapp = notice
}

function commitInstagram() {
  if (props.disabled || instagram.value.error) return
  const value = contact.value.instagram
  if ((value || null) === instagram.value.handle) return
  contact.value.instagram = instagram.value.handle
  feedback.instagram = /[/?:]/.test(value || '') ? '已整理为账号，去掉了链接和追踪参数。' : ''
}

function channelError(channel) {
  const { kind, key, missing } = channel
  const state = preview[kind]
  return state.uploadError || addresses.value[kind].error ||
    (contact.value[key] && !addresses.value[kind].href ? missing : '') || state.previewError
}

for (const { kind, key } of channels) {
  watch([() => contact.value[key], () => contact.value[key] ? null : addresses.value[kind].href], async ([id, href], _, onCleanup) => {
    const controller = new AbortController()
    let objectUrl
    onCleanup(() => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    })
    const state = preview[kind]
    state.src = ''
    state.previewError = ''
    try {
      if (id) {
        const blob = await portalAdminApi.contactImageBlob(id, controller.signal)
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        state.src = objectUrl
      } else if (href) {
        const url = await QRCode.toDataURL(href, { errorCorrectionLevel: 'M', margin: 4 })
        if (!controller.signal.aborted) state.src = url
      }
    } catch {
      if (!controller.signal.aborted) state.previewError = '二维码预览暂不可用。'
    }
  }, { immediate: true })
}

async function upload(channel, file) {
  const { kind, key } = channel
  if (!file || uploadUnavailable.value || uploads.has(kind)) return
  const state = preview[kind]
  state.uploadError = ''
  if (file.size > maxBytes) {
    state.uploadError = '二维码截图不能超过 5 MB。'
    return
  }
  const controller = new AbortController()
  uploads.set(kind, controller)
  state.busy = true
  emit('uploading', 1)
  try {
    const result = await portalAdminApi.uploadContactImage(kind, file, controller.signal)
    if (!controller.signal.aborted && !uploadUnavailable.value) contact.value[key] = result.id
  } catch (error) {
    if (!controller.signal.aborted) state.uploadError = error.response?.data?.message || '上传失败，请重新选择二维码截图。'
  } finally {
    state.busy = false
    if (uploads.delete(kind)) emit('uploading', -1)
  }
}

function fileSelected(channel, event) {
  const file = event.target.files[0]
  event.target.value = ''
  void upload(channel, file)
}

function removeImage(channel) {
  if (uploadUnavailable.value || uploads.has(channel.kind)) return
  contact.value[channel.key] = null
  preview[channel.kind].uploadError = ''
}

onBeforeUnmount(() => {
  const pending = uploads.size
  for (const controller of uploads.values()) controller.abort()
  uploads.clear()
  if (pending) emit('uploading', -pending)
})
</script>

<template>
  <article class="contact-editor">
    <div class="contact-fields">
      <el-form-item label="方舟员工">
        <el-select v-model="contact.user_id" filterable :aria-label="`名片员工 ${index}`" :disabled="disabled">
          <el-option v-for="employee in employees" :key="employee.id" :value="employee.id" :label="employee.name" />
        </el-select>
      </el-form-item>
      <el-form-item label="对外称呼（英文）">
        <el-input v-model="contact.display_name" :aria-label="`对外称呼 ${index}`" maxlength="100" :disabled="disabled" />
      </el-form-item>
      <el-form-item label="对外邮箱">
        <el-input v-model="contact.email" :aria-label="`对外邮箱 ${index}`" maxlength="254" :disabled="disabled" />
      </el-form-item>
    </div>
    <div v-for="channel in channels" :key="channel.kind" class="channel-editor">
      <div class="channel-fields" :class="{ 'whatsapp-fields': channel.kind === 'whatsapp' }">
        <template v-if="channel.kind === 'whatsapp'">
          <el-form-item label="WhatsApp 号码（含国家码）">
            <el-input v-model="contact.whatsapp" :aria-label="`WhatsApp 号码 ${index}`" :disabled="disabled"
              placeholder="+8613800000000" @input="editChannel('whatsapp')" @blur="commitWhatsapp" />
          </el-form-item>
          <el-form-item label="WhatsApp 链接（两个都填时客户点链接）">
            <el-input v-model="contact.whatsapp_link" :aria-label="`WhatsApp 链接 ${index}`" :disabled="disabled"
              placeholder="wa.me/…" @input="editChannel('whatsapp')" @blur="commitWhatsapp" />
          </el-form-item>
        </template>
        <el-form-item v-else label="Instagram 账号或主页链接">
          <el-input v-model="contact.instagram" :aria-label="`Instagram ${index}`" :disabled="disabled"
            placeholder="@账号 或 instagram.com/账号" @input="editChannel('instagram')" @blur="commitInstagram" />
        </el-form-item>
      </div>
      <div class="qr-upload" @dragover.prevent @drop.prevent="upload(channel, $event.dataTransfer.files[0])">
        <input :ref="el => fileInputs[channel.kind] = el" type="file" hidden
          accept="image/png,image/jpeg,image/webp" :disabled="uploadUnavailable || preview[channel.kind].busy"
          @change="fileSelected(channel, $event)" />
        <GlassButton class="qr-box" variant="outline" :shadow="false"
          :class="{ 'qr-empty': !contact[channel.key] && !preview[channel.kind].src, 'qr-auto': !contact[channel.key] }"
          :aria-label="`${contact[channel.key] ? '更换' : '上传'} ${channel.label} 二维码`"
          :title="!configured ? '请先保存站点，再上传二维码' : undefined"
          :disabled="uploadUnavailable" :loading="preview[channel.kind].busy"
          @click="fileInputs[channel.kind]?.click()">
          <template v-if="!preview[channel.kind].busy">
            <img v-if="preview[channel.kind].src" :src="preview[channel.kind].src" alt="" />
            <span v-else-if="contact[channel.key]">已上传</span>
            <span v-else>＋<br />二维码</span>
          </template>
        </GlassButton>
        <span v-if="preview[channel.kind].busy">上传中…</span>
        <span v-else-if="!configured">先保存站点</span>
        <GlassButton v-else-if="contact[channel.key]" variant="link" :disabled="disabled"
          :aria-label="`移除 ${channel.label} 上传`" @click="removeImage(channel)">移除上传</GlassButton>
        <span v-else-if="preview[channel.kind].src">自动 · 点击换图</span>
      </div>
      <p v-if="channelError(channel)" class="channel-feedback channel-error" role="status">{{ channelError(channel) }}</p>
      <p v-else-if="addresses[channel.kind].href" class="channel-feedback" role="status">
        <span v-if="feedback[channel.kind]" class="channel-notice">{{ feedback[channel.kind] }} </span>
        客户点击打开 <code>{{ addresses[channel.kind].href }}</code>
      </p>
    </div>
    <div class="contact-actions">
      <el-checkbox v-model="contact.approved" :disabled="disabled">批准此名片对所属客户展示</el-checkbox>
      <GlassButton variant="ghost" left-icon="Delete" :disabled="disabled" @click="emit('remove')">移除此名片</GlassButton>
    </div>
  </article>
</template>

<style scoped>
.contact-editor { border-bottom: 1px solid var(--border-color); padding: 14px 0; margin-bottom: 14px; }
.contact-fields { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0 16px; }
.contact-fields .el-select { width: 100%; }
.channel-editor { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 12px; margin-bottom: 12px; align-items: start; }
.channel-fields { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0 16px; }
.whatsapp-fields { grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr); }
.channel-fields .el-form-item { margin-bottom: 8px; }
.qr-upload { display: grid; justify-items: center; gap: 4px; min-width: 76px; font-size: 11px; color: var(--text-muted); }
.qr-upload .qr-box { width: 64px; height: 64px; padding: 5px; border: 1px solid var(--border-color); border-radius: 8px; background: var(--card-bg); color: var(--color-primary-text); font-size: 12px; line-height: 1.3; }
.qr-upload .qr-empty { border-style: dashed; }
.qr-upload .qr-box img { display: block; width: 52px; height: 52px; object-fit: contain; }
.qr-upload .qr-auto img { opacity: .55; }
@media (hover: hover) and (pointer: fine) {
  .qr-upload .qr-box:hover:not(:disabled) { border-color: var(--color-primary); background: var(--color-primary-light); }
}
.channel-feedback { grid-column: 1 / -1; margin: 2px 0 0; overflow-wrap: anywhere; font-size: 12px; color: var(--text-secondary); }
.channel-error { color: var(--color-danger-text); }
.channel-notice { color: var(--color-success-text); }
.contact-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.contact-actions .el-checkbox { height: auto; margin: 0; }
@media (max-width: 760px) {
  .contact-fields, .whatsapp-fields { grid-template-columns: minmax(0, 1fr); }
}
</style>
