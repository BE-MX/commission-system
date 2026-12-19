<!--
<template>
  <div v-if="modal.open" class="qr-modal-backdrop" role="dialog" aria-modal="true" @click.self="$emit('close')">
    <div class="qr-modal-sheet">
      <h2 class="qr-modal-title">{{ modal.title }}</h2>
      <p class="qr-modal-sub">{{ modal.sub }}</p>
      <div v-if="errorMsg" class="qr-inline-err">{{ errorMsg }}</div>
      <div class="qr-qty-box" :class="{ err: Boolean(errorMsg) }">
        <span>{{ val || '0' }}</span>
        <span class="unit">{{ modal.unit }}</span>
      </div>
      <div v-if="modal.presets?.length" class="qr-chips">
        <button
          v-for="p in modal.presets"
          :key="p.label"
          type="button"
          class="qr-chip-btn"
          :class="{ on: String(p.val) === val }"
          @click="pressPreset(p.val)"
        >{{ p.label }}</button>
      </div>
      <div class="qr-numpad">
        <button v-for="n in [1,2,3,4,5,6,7,8,9]" :key="n" type="button" @click="pressDigit(String(n))">{{ n }}</button>
        <button type="button" class="fn" @click="pressClear">清空</button>
        <button type="button" @click="pressDigit('0')">0</button>
        <button type="button" class="fn" @click="pressBackspace">退格</button>
      </div>
      <div class="qr-modal-actions">
        <button type="button" class="btn-cancel" @click="$emit('close')">取消</button>
        <button type="button" class="btn-ok" @click="submit">{{ modal.confirmText || '确认' }}</button>
      </div>
    </div>
  </div>
</template>
-->

<script setup>

// import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
// import { playScanTone } from '../composables/useQrAudio'

// const props = defineProps({
//   modal: { type: Object, required: true },
//   soundOn: { type: Boolean, default: true },
// })
// const emit = defineEmits(['close'])

// const val = ref('')
// const untouched = ref(false)
// const errorMsg = ref('')

// watch(
//   () => [props.modal.open, props.modal.initial],
//   ([open, initial]) => {
//     if (!open) return
//     val.value = initial !== '' && initial !== null && initial !== undefined ? String(initial) : ''
//     untouched.value = val.value !== ''
//     errorMsg.value = ''
//   },
//   { immediate: true },
// )

// function pressPreset(v) {
//   val.value = String(v)
//   untouched.value = false
//   errorMsg.value = ''
// }
// function pressClear() {
//   val.value = ''
//   untouched.value = false
//   errorMsg.value = ''
// }
// function pressBackspace() {
//   val.value = val.value.slice(0, -1)
//   untouched.value = false
//   errorMsg.value = ''
// }
// function pressDigit(d) {
//   const base = untouched.value ? '' : val.value
//   val.value = (base + d).replace(/^0+(?=\d)/, '').slice(0, 5)
//   untouched.value = false
//   errorMsg.value = ''
// }
// function submit() {
//   const n = parseInt(val.value || '0', 10)
//   if (!n || n <= 0) {
//     errorMsg.value = '请输入大于 0 的数量'
//     playScanTone('err', props.soundOn)
//     return
//   }
//   if (props.modal.max && n > props.modal.max) {
//     errorMsg.value = `不能超过可用上限 ${props.modal.max}${props.modal.unit}`
//     playScanTone('err', props.soundOn)
//     return
//   }
//   const cb = props.modal.onConfirm
//   emit('close')
//   if (cb) cb(n)
// }

// function onKey(e) {
//   if (!props.modal.open) return
//   if (/^[0-9]$/.test(e.key)) { e.preventDefault(); pressDigit(e.key) }
//   else if (e.key === 'Backspace') { e.preventDefault(); pressBackspace() }
//   else if (e.key === 'Enter') { e.preventDefault(); submit() }
// }
// onMounted(() => window.addEventListener('keydown', onKey))
// onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>
