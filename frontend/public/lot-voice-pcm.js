// Mono 16 kHz. Transfer one 100 ms frame at a time, including a final partial frame.
class LotPcm extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Int16Array(1600)
    this.used = 0
    this.port.onmessage = () => {
      this.finished = true
      this.flush()
      this.port.postMessage('end')
    }
  }
  flush() {
    if (!this.used) return
    const chunk = this.frame.slice(0, this.used).buffer
    this.port.postMessage(chunk, [chunk])
    this.used = 0
  }
  process(inputs) {
    if (this.finished) return false
    const mono = inputs[0]?.[0]
    if (mono) for (const sample of mono) {
      this.frame[this.used++] = Math.round(Math.max(-1, Math.min(1, sample)) * 32767)
      if (this.used === this.frame.length) this.flush()
    }
    return true
  }
}
registerProcessor('lot-pcm', LotPcm)
