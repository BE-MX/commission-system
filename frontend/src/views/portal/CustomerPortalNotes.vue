<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { portalAdminApi } from '@/api/portal'
import { useAuthStore } from '@/stores/auth'
import { formatBeijingDateTime } from '@/utils/datetime'
import { confirmDanger, isFeedbackCancelled, msgError, msgSuccess } from '@/utils/feedback'
import { newRequestKey } from '@/utils/requestKey'
import { readSessionItem, removeSessionItem, writeSessionItem } from '@/utils/safeSessionStorage'

const props = defineProps({ accessId: { type: String, required: true }, notes: { type: Array, required: true } })
const emit = defineEmits(['changed', 'denied'])
const newContent = ref(''), editContent = ref(''), editing = ref(null), saving = ref(false)
const showRevoked = ref(false), history = ref({})
const active = computed(() => props.notes.filter(note => note.status === 'active'))
const revoked = computed(() => props.notes.filter(note => note.status === 'revoked'))
const displayed = computed(() => showRevoked.value ? [...active.value, ...revoked.value] : active.value)
const controller = new AbortController()
const auth = useAuthStore()
const draftKeys = new Map()
const date = value => formatBeijingDateTime(value, { seconds: false })
const message = error => error?.response?.data?.message
function lostAccess(error) {
  if (![401, 403, 404].includes(error?.response?.status)) return false
  newContent.value = ''; editing.value = null; editContent.value = ''; history.value = {}
  emit('denied')
  return true
}
function startEdit(note) {
  editing.value = note
  editContent.value = note.content
}
function cancelEdit() {
  editing.value = null
  editContent.value = ''
}
async function createReceipt(content) {
  // The tab keeps only a draft fingerprint and a random request key.
  const actorId = auth.user?.id
  let slot
  if (globalThis.crypto?.subtle) {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', new TextEncoder().encode(content))
    const fingerprint = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
    slot = `portal-note:${actorId}:${props.accessId}:${fingerprint}`
  }
  const key = (slot && readSessionItem(slot)) || draftKeys.get(content) || newRequestKey()
  draftKeys.set(content, key)
  if (slot) writeSessionItem(slot, key)
  return { key, slot }
}
async function save(note, options = {}) {
  if (saving.value) return
  const content = (note ? editContent.value : newContent.value).trim()
  if (!options.revoke && !content) return
  saving.value = true
  try {
    const receipt = note ? null : await createReceipt(content)
    if (controller.signal.aborted) return
    await portalAdminApi.saveCustomerNote(props.accessId, { note, content, key: receipt?.key, ...options })
    if (receipt?.slot) removeSessionItem(receipt.slot)
    if (receipt) draftKeys.delete(content)
    if (controller.signal.aborted) return
    if (note) {
      delete history.value[note.id]
      if (editing.value?.id === note.id) cancelEdit()
    } else if (newContent.value.trim() === content) {
      newContent.value = ''
    }
    msgSuccess(options.revoke ? '撤销注意事项' : note ? '修改注意事项' : '添加注意事项')
    emit('changed')
  } catch (error) {
    if (controller.signal.aborted || lostAccess(error)) return
    const status = error?.response?.status
    if (status === 409 || !status || status >= 500) {
      emit('changed')
      msgError(status === 409 ? '注意事项已经变化，详情已请求刷新，请核对后再操作。'
        : note ? '保存结果需要核对，详情已请求刷新。' : '添加结果需要核对。可用相同内容重试，已保存的记录会直接返回。', error)
    } else msgError(message(error) || '注意事项保存失败。', error)
  } finally {
    saving.value = false
  }
}
async function revoke(note) {
  try {
    await confirmDanger('撤销注意事项', '', '撤销后仍可在客户详情查看。')
    if (!controller.signal.aborted) await save(note, { revoke: true })
  } catch (error) {
    if (!isFeedbackCancelled(error)) msgError('无法撤销注意事项。', error)
  }
}
async function toggleHistory(note) {
  const saved = history.value[note.id]
  if (saved?.open) { saved.open = false; return }
  const request = { open: true, loading: true, items: [], error: '' }
  history.value[note.id] = request
  try {
    const result = await portalAdminApi.customerNoteHistory(props.accessId, note.id, controller.signal)
    if (controller.signal.aborted) return
    history.value[note.id] = { ...request, open: history.value[note.id]?.open ?? false, loading: false, items: result.items }
  } catch (error) {
    if (controller.signal.aborted || lostAccess(error)) return
    history.value[note.id] = { ...request, loading: false, error: '读取历史失败，请重新查看。' }
    msgError('读取历史失败，请重新查看。', error)
  }
}
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <section class="portal-notes" aria-label="注意事项">
    <h3>注意事项 <small v-if="active.length">{{ active.length }} 条</small></h3>
    <div v-permission="'portal_access:admin'" class="notes-form">
      <p>记录特殊约定或沟通要求。授权和价格由系统显示。</p>
      <el-input v-model="newContent" type="textarea" :rows="2" maxlength="2000" show-word-limit aria-label="新增注意事项" />
      <GlassButton variant="primary" :disabled="saving || !newContent.trim()" @click="save()">添加注意事项</GlassButton>
    </div>
    <p v-if="!active.length">暂无有效注意事项</p>
    <GlassButton v-if="revoked.length" variant="link" :aria-expanded="showRevoked" @click="showRevoked = !showRevoked">
      已撤销 {{ revoked.length }} 条 · {{ showRevoked ? '收起' : '查看' }}
    </GlassButton>
    <article v-for="note in displayed" :key="note.id" class="portal-note">
      <div v-if="editing?.id === note.id" class="notes-form">
        <el-input v-model="editContent" type="textarea" :rows="2" maxlength="2000" show-word-limit aria-label="修改注意事项" />
        <div class="note-actions">
          <GlassButton variant="primary" :disabled="saving || !editContent.trim()" @click="save(editing)">保存修改</GlassButton>
          <GlassButton :disabled="saving" @click="cancelEdit">取消编辑</GlassButton>
        </div>
      </div>
      <p v-else class="note-content">{{ note.content }}</p>
      <small>{{ note.author }} · {{ date(note.created_at) }}<template v-if="note.updated_at"> · {{ note.editor }} 编辑于 {{ date(note.updated_at) }}</template></small>
      <p v-if="note.revoked_at"><small>{{ note.revoker }} · {{ date(note.revoked_at) }} 已撤销</small></p>
      <div class="note-actions">
        <template v-if="note.status === 'active' && editing?.id !== note.id">
          <GlassButton v-permission="'portal_access:admin'" variant="link" :disabled="saving" @click="startEdit(note)">编辑</GlassButton>
          <GlassButton v-permission="'portal_access:admin'" variant="link" link-tone="danger" :disabled="saving" @click="revoke(note)">撤销</GlassButton>
        </template>
        <GlassButton v-if="note.updated_at" variant="link" :aria-expanded="Boolean(history[note.id]?.open)" @click="toggleHistory(note)">{{ history[note.id]?.open ? '收起历史' : '查看历史' }}</GlassButton>
      </div>
      <div v-if="history[note.id]?.open" :aria-busy="history[note.id].loading">
        <p v-if="history[note.id].loading" role="status">正在读取历史…</p>
        <p v-else-if="history[note.id].error" role="alert">{{ history[note.id].error }}</p>
        <ul v-else class="note-history">
          <li v-for="version in history[note.id].items" :key="version.version">
            <small>{{ version.editor }} 修改于 {{ date(version.changed_at) }}</small>
            <p class="note-content">{{ version.content }}</p>
          </li>
        </ul>
      </div>
    </article>
  </section>
</template>

<style scoped>
h3 { margin: 0 0 8px; font-family: var(--font-display); font-size: 15px; }
p { margin: 4px 0; line-height: 1.6; }
small, .notes-form p { color: var(--text-secondary); }
.notes-form { display: grid; gap: 8px; justify-items: start; }
.portal-note { padding: 12px 14px; margin: 8px 0; border: 1px solid var(--border-color); border-radius: var(--card-radius); }
.note-content { white-space: pre-wrap; overflow-wrap: anywhere; }
.note-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.note-history { margin: 4px 0 0; padding-left: 18px; }
</style>
