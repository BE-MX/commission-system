<template>
  <el-dialog v-model="visible" title="提交知识待更新" width="640px" destroy-on-close>
    <el-form ref="formRef" label-position="top" :model="form" :rules="rules">
      <el-form-item label="标题" prop="title">
        <el-input v-model="form.title" maxlength="256" placeholder="一句话说明需要更新什么" />
      </el-form-item>
      <el-form-item label="内容" prop="content">
        <el-input v-model="form.content" type="textarea" :rows="7" maxlength="20000" placeholder="填写问题、新口径或建议答复" />
      </el-form-item>
      <el-alert title="请勿粘贴客户联系方式。提交内容只供管理员查看，不会发送给外部模型。" type="warning" :closable="false" show-icon />
      <p v-if="documentId" class="document-note">关联当前文档：#{{ documentId }}</p>
    </el-form>
    <template #footer>
      <GlassButton variant="ghost" @click="visible = false">取消</GlassButton>
      <GlassButton v-any-permission="['knowledge:read', 'knowledge:write', 'knowledge:review', 'knowledge:admin']" variant="primary" :loading="saving" @click="submit">提交给管理员</GlassButton>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { submitKnowledgeUpdateItem } from '@/api/knowledge'
import { msgSuccess } from '@/utils/feedback'
import { notifyKnowledgeUpdatesChanged } from '@/utils/knowledgeUpdateEvents'

const props = defineProps({ modelValue: Boolean, documentId: { type: [Number, String], default: null } })
const emit = defineEmits(['update:modelValue', 'submitted'])
const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})
const formRef = ref()
const saving = ref(false)
const form = ref({ title: '', content: '' })
const rules = {
  title: [{ required: true, message: '请填写标题', trigger: 'blur' }],
  content: [{ required: true, message: '请填写内容', trigger: 'blur' }],
}

watch(() => props.modelValue, open => {
  if (open) form.value = { title: '', content: '' }
})

async function submit() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid || saving.value) return
  saving.value = true
  try {
    await submitKnowledgeUpdateItem({
      title: form.value.title,
      content: form.value.content,
      document_id: props.documentId ? Number(props.documentId) : null,
    })
    msgSuccess('已提交给管理员')
    notifyKnowledgeUpdatesChanged()
    emit('submitted')
    emit('update:modelValue', false)
  } catch { /* interceptor feedback */ }
  finally { saving.value = false }
}
</script>

<style scoped>
.document-note { margin: 12px 0 0; color: var(--text-secondary); font-size: 13px; }
</style>
