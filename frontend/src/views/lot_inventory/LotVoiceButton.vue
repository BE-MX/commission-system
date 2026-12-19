<template>
  <div class="lot-voice">
    <div v-if="trial" class="lot-speech">
      <form @submit.prevent="tryText">
        <label for="spoken-trial">语音服务未开启，可输入口语试查</label>
        <input id="spoken-trial" ref="trialInput" v-model="spoken" maxlength="200" placeholder="Genius 十八寸 一号 二十克" />
        <button type="button" @click="cancel">关闭</button>
        <button type="submit" class="lot-primary" :disabled="!spoken.trim()">查货</button>
      </form>
    </div>
    <div v-else-if="hint" class="lot-speech" role="status">
      <strong>{{ hint }}</strong><p v-if="partial && !discard">{{ partial }}</p>
    </div>
    <button type="button" class="lot-talk" aria-label="按住查货" :class="{ listening: holding, discard }"
      @pointerdown="press" @pointerup="release" @pointermove="move" @pointercancel="interrupt"
      @lostpointercapture="interrupt" @contextmenu.prevent @keydown.space.prevent="press" @keyup.space.prevent="release"
      @keydown.enter.prevent="press" @keyup.enter.prevent="release" @keydown.esc="cancel">
      <Microphone /><span>{{ discard ? '松手取消' : holding ? '正在听' : '按住查货' }}</span>
    </button>
  </div>
</template>

<script setup>
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { Microphone } from '@element-plus/icons-vue'
import { getAccessToken } from '@/stores/auth'

const props = defineProps({ enabled: Boolean, warehouseId: { type: Number, required: true } })
const emit = defineEmits(['transcript', 'start'])
const hint = ref(''), partial = ref(''), holding = ref(false), discard = ref(false)
const trial = ref(false), spoken = ref(''), trialInput = ref(null)
let turn, hintTimer

function stopMic(t) {
  t.stream?.getTracks().forEach(track => track.stop())
  t.node?.disconnect()
  if (t.ctx && t.ctx.state !== 'closed') void t.ctx.close()
}
function cancel() {
  clearTimeout(hintTimer)
  hint.value = partial.value = ''
  holding.value = discard.value = trial.value = false
  const t = turn
  turn = null
  if (!t) return
  t.timers.forEach(clearTimeout)
  stopMic(t)
  t.ws?.close()
}
defineExpose({ cancel })
function message(text) {
  cancel()
  hint.value = text
  hintTimer = setTimeout(cancel, 3100)
}
function tryText() {
  const text = spoken.value.trim()
  if (!text) return
  cancel()
  spoken.value = ''
  emit('transcript', text)
}
function later(t, ms, fn) {
  t.timers.push(setTimeout(() => { if (turn === t) fn() }, ms))
}
function connect(t) {
  if (!t.node || !t.long || t.ws) return
  const url = new URL('/api/lot-inventory/voice/stream', location.href)
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const ws = t.ws = new WebSocket(url)
  ws.onopen = () => {
    if (turn !== t) return
    ws.send(JSON.stringify({ token: getAccessToken(), warehouse_id: props.warehouseId }))
    for (const part of t.buffer) ws.send(part)
    t.buffer = []
  }
  ws.onmessage = event => {
    if (turn !== t) return
    const result = JSON.parse(event.data)
    if (!result.final) { partial.value = result.text; return }
    if (!t.released || !result.text?.trim()) return message('没听清，请按住重说或直接输入')
    cancel()
    emit('transcript', result.text.trim())
  }
  ws.onclose = event => {
    if (turn !== t) return
    const reason = { 4401: '登录已过期，请刷新页面后重试', 4403: '请核对仓库和查货权限',
      1013: '语音服务繁忙，请直接输入', 4001: '已切换到新一次查货' }
    message(reason[event?.code] || '语音连接中断，请重试或直接输入')
  }
}
async function press(e) {
  if (e.repeat || e.isPrimary === false || e.button > 0 || holding.value) return
  if (!props.enabled) {
    const open = !trial.value
    cancel()
    trial.value = open
    if (open) { await nextTick(); trialInput.value?.focus() }
    return
  }
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) return message('请通过 HTTPS 打开扫码仓以使用麦克风')
  cancel()
  emit('start')
  if (e.pointerId != null) e.currentTarget.setPointerCapture(e.pointerId)
  const t = turn = { id: e.pointerId, y: e.clientY, timers: [], buffer: [], bytes: 0 }
  holding.value = true
  hint.value = '准备麦克风…'
  later(t, 180, () => { t.long = true; connect(t) })
  later(t, 4500, () => { if (!t.node) message('请允许浏览器使用麦克风，授权后再按住说话') })
  later(t, 12000, () => { if (holding.value && !discard.value) hint.value = '还可说 3 秒' })
  later(t, 15000, () => release({ pointerId: t.id }))
  try {
    t.ctx = new AudioContext({ sampleRate: 16000 })
    const ready = Promise.all([t.ctx.resume(), t.ctx.audioWorklet.addModule('/lot-voice-pcm.js')])
    const capture = navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true } })
      .then(stream => {
        t.stream = stream
        if (turn !== t) stopMic(t)
      })
    await Promise.all([capture, ready])
    if (turn !== t) return
    t.node = new AudioWorkletNode(t.ctx, 'lot-pcm')
    t.node.port.onmessage = ({ data }) => {
      if (turn !== t) return
      if (data === 'end') {
        stopMic(t)
        if (!t.bytes) return message('没听清，请按住重说')
      } else {
        if (t.bytes >= 480000) return
        t.bytes += data.byteLength
      }
      if (t.ws?.readyState === WebSocket.OPEN) t.ws.send(data)
      else t.buffer.push(data)
    }
    t.ctx.createMediaStreamSource(t.stream).connect(t.node).connect(t.ctx.destination)
    if (!discard.value) hint.value = '松手查找 · 上滑取消'
    connect(t)
  } catch (error) {
    if (turn === t) message(error.name === 'NotAllowedError' ? '请允许麦克风权限，或直接输入' : '无法使用麦克风，请检查设备或直接输入')
  }
}
function move(e) {
  if (!holding.value || turn?.id !== e.pointerId) return
  const next = turn.y - e.clientY >= 60
  if (next === discard.value) return
  discard.value = next
  hint.value = next ? '松手取消' : '松手查找 · 上滑取消'
}
function interrupt(e) {
  if (holding.value && turn?.id === e.pointerId) cancel()
}
function release(e) {
  const t = turn
  if (!t || !holding.value || t.id !== e.pointerId) return
  if (discard.value) return cancel()
  if (!t.long || !t.node) return message('按住说话，松手查找')
  holding.value = false
  t.released = true
  hint.value = '正在识别…'
  t.node.port.postMessage('flush')
  t.stream.getTracks().forEach(track => track.stop())
  later(t, 2000, () => message('识别超时，请按住重说或直接输入'))
}
function hidden() { if (document.hidden) cancel() }
onMounted(() => {
  window.addEventListener('blur', cancel)
  document.addEventListener('visibilitychange', hidden)
})
onUnmounted(() => {
  cancel()
  window.removeEventListener('blur', cancel)
  document.removeEventListener('visibilitychange', hidden)
})
</script>
