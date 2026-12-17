<template>
  <div class="invoice-mobile">
    <InvoiceMobileList
      :page="page"
      :editor="editor"
      :shipment-capabilities="shipmentCapabilities"
      @detail="$emit('detail', $event)"
      @copy="$emit('copy', $event)"
      @stock-monthly="$emit('stock-monthly')"
      @shipment="$emit('shipment', $event)"
      @waybill="$emit('waybill', $event)"
      @declaration="$emit('declaration', $event)"
      @reconcile="$emit('reconcile', $event)"
      @lifecycle="$emit('lifecycle', $event)"
    />
    <InvoiceMobileEditor
      :editor="editor"
      :money="page.money"
      :can-paste-import="canPasteImport"
      :paste-import-disabled-reason="pasteImportDisabledReason"
      :linked-task-active="linkedTaskActive"
      @paste="$emit('paste')"
      @whole-paste="$emit('whole-paste')"
    />
  </div>
</template>
<script setup>
import {
  onActivated,
  onDeactivated,
  onMounted,
  onUnmounted,
  reactive,
} from 'vue'
import InvoiceMobileList from './InvoiceMobileList.vue'
import InvoiceMobileEditor from './InvoiceMobileEditor.vue'
const props = defineProps({
  page: Object,
  editor: Object,
  shipmentCapabilities: Object,
  canPasteImport: Boolean,
  pasteImportDisabledReason: String,
  linkedTaskActive: Boolean,
})
defineEmits([
  'detail',
  'copy',
  'stock-monthly',
  'paste',
  'whole-paste',
  'shipment',
  'waybill',
  'declaration',
  'reconcile',
  'lifecycle',
])
const e = reactive(props.editor)
const activate = () => document.body.classList.add('invoice-mobile-overlays')
const deactivate = () =>
  document.body.classList.remove('invoice-mobile-overlays')
onMounted(activate)
onActivated(activate)
onDeactivated(deactivate)
onUnmounted(deactivate)
</script>
<style src="./invoice-mobile.css"></style>
