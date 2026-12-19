import { onMounted, onUnmounted } from 'vue'

const label = /(?:ARK-LOT:[\w.:-]+|[ULSPD]-[\w-]{10})$/i

export function useLotScan(onScan, enabled = () => true) {
  let buffer = ''
  let lastKeyAt = 0
  let capturing = false

  function keydown(event) {
    if (!enabled() || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return
    const target = event.target
    const numeric = target instanceof HTMLInputElement && ['numeric', 'decimal'].includes(target.inputMode)
    const field = target instanceof HTMLElement && (target.matches('input,textarea,select') || target.isContentEditable)
    const character = event.key.length === 1
    const now = performance.now()
    if (now - lastKeyAt > 230) {
      buffer = ''
      capturing = false
    }
    if (numeric && character && /^[A-Za-z]$/.test(event.key) && !capturing) {
      buffer = ''
      capturing = true
    }
    if (event.key === 'Enter') {
      const text = field && !capturing && !numeric ? String(target.value ?? '') : buffer
      const match = text.trimEnd().match(label)
      if (capturing || match) {
        event.preventDefault()
        event.stopImmediatePropagation()
      }
      if (match) {
        if (field && !capturing && !numeric) {
          target.value = text.slice(0, match.index)
          target.dispatchEvent(new Event('input', { bubbles: true }))
        }
        onScan(match[0])
      }
      capturing = false
      buffer = ''
      return
    }
    if (capturing && character) {
      event.preventDefault()
      event.stopImmediatePropagation()
    }
    if (character && (capturing || !field)) {
      buffer = (buffer + event.key).slice(-102)
      lastKeyAt = now
    }
  }

  onMounted(() => window.addEventListener('keydown', keydown, true))
  onUnmounted(() => window.removeEventListener('keydown', keydown, true))
}
