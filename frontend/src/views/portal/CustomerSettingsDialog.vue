<script setup>
import { ref, onBeforeUnmount, watch } from 'vue'
import { portalAdminApi } from '@/api/portal'
import { useAuthStore } from '@/stores/auth'

const props = defineProps({ access: { type: Object, required: true } })
const emit = defineEmits(['close', 'changed'])
const auth = useAuthStore(), data = ref(null), delivery = ref({}), busy = ref(false), uncertain = ref(false), error = ref('')
const fields = [['contact_name', '联系人'], ['phone', '联系电话'], ['address_line1', '地址'], ['address_line2', '补充地址'], ['city', '城市'], ['region', '州 / 省'], ['postal_code', '邮编'], ['country_code', '国家代码（US / GB）']]
let live = true, generation = 0, controller
watch(() => auth.accessToken, () => { live = false; controller?.abort(); emit('close') })
onBeforeUnmount(() => { live = false; controller?.abort() })
async function load() {
  const current = ++generation
  controller?.abort(); controller = new AbortController()
  busy.value = true; error.value = ''; data.value = null; delivery.value = {}
  try {
    const result = await portalAdminApi.customerDelivery(props.access.id, controller.signal)
    if (!live || current !== generation) return
    data.value = result
    delivery.value = { ...Object.fromEntries(fields.map(([key]) => [key, ''])), ...result.delivery }
    uncertain.value = false
  } catch (fault) {
    if (live && current === generation) error.value = fault?.response?.data?.message || '读取失败，请重试。'
  } finally {
    if (live && current === generation) busy.value = false
  }
}
async function save() {
  if (busy.value || uncertain.value || !data.value) return
  error.value = ''
  const current = generation
  busy.value = true
  try {
    await portalAdminApi.saveCustomerDelivery(props.access.id,
      { delivery: { ...delivery.value, country_code: delivery.value.country_code.toUpperCase() } }, data.value.row_version)
    if (live && current === generation) { emit('changed', '客户地址已保存'); emit('close') }
  } catch (fault) {
    if (live && current === generation) {
      uncertain.value = !fault.response || fault.response.status >= 500
      error.value = uncertain.value ? '保存结果未确认，请读取当前资料核对后再编辑。' : fault.response?.data?.message || '保存失败。'
    }
  } finally {
    if (live && current === generation) busy.value = false
  }
}
watch(() => props.access.id, () => { uncertain.value = false; load() }, { immediate: true })
</script>
<template>
  <el-dialog :model-value="true" class="portal-customer-settings" :title="`客户地址 · ${access.company_display_name}`"
    width="760px" :close-on-click-modal="false" :close-on-press-escape="!busy" :show-close="!busy" @close="emit('close')">
    <el-alert v-if="error" :title="error" type="error" :closable="false" role="alert" />
    <div v-loading="busy">
      <el-form v-if="data" label-position="top" :disabled="busy || uncertain">
        <el-form-item v-for="[key, label] in fields" :key="key" :label="label"><el-input v-model="delivery[key]" :maxlength="key === 'country_code' ? 2 : key === 'phone' ? 40 : key.startsWith('address') ? 200 : 100" :aria-label="label" /></el-form-item>
      </el-form>
    </div>
    <template #footer>
      <GlassButton :disabled="busy" @click="emit('close')">关闭</GlassButton>
      <GlassButton :disabled="busy" @click="load">读取当前资料</GlassButton>
      <GlassButton v-permission="'portal_access:admin'" variant="primary" :disabled="busy || uncertain || !data" @click="save">保存</GlassButton>
    </template>
  </el-dialog>
</template>
<style>
.portal-customer-settings { max-width: calc(100vw - 24px); }
.portal-customer-settings .el-dialog__footer { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.portal-customer-settings .el-dialog__footer button { margin-left: 0; }
</style>
