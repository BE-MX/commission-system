/** WebAudio 扫码提示音（ok / done / dup / err / alarm），零外部音频依赖。 */
let sharedCtx = null

const SEQUENCES = {
  ok: [[880, 0.09]],
  done: [[784, 0.09], [1046, 0.14]],
  dup: [[640, 0.07], [640, 0.07]],
  err: [[210, 0.34]],
  alarm: [[980, 0.14], [980, 0.14], [980, 0.16]],
}

export function playScanTone(kind, enabled = true) {
  if (!enabled || !kind || typeof window === 'undefined') return
  const Ctx = window.AudioContext || window.webkitAudioContext
  if (!Ctx) return
  try {
    sharedCtx = sharedCtx || new Ctx()
    if (sharedCtx.state === 'suspended') sharedCtx.resume()
    const seq = SEQUENCES[kind] || []
    let t = sharedCtx.currentTime
    for (const [freq, dur] of seq) {
      const osc = sharedCtx.createOscillator()
      const gain = sharedCtx.createGain()
      osc.type = kind === 'err' ? 'triangle' : 'sine'
      osc.frequency.value = freq
      gain.gain.setValueAtTime(0.001, t)
      gain.gain.exponentialRampToValueAtTime(0.14, t + 0.01)
      gain.gain.exponentialRampToValueAtTime(0.001, t + dur)
      osc.connect(gain)
      gain.connect(sharedCtx.destination)
      osc.start(t)
      osc.stop(t + dur + 0.01)
      t += dur + 0.065
    }
  } catch {
    // 浏览器未授权音频上下文时静默降级，不中断扫码流程
  }
}
