// Buffer da 40 ms a 16 kHz. Nessun segnale dal microfono agli altoparlanti.
class LexMicrofono extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Float32Array(640)
    this.index = 0
  }
  process(inputs) {
    const samples = inputs[0]?.[0]
    if (samples) for (const sample of samples) {
      this.frame[this.index++] = sample
      if (this.index === this.frame.length) {
        this.port.postMessage(this.frame)
        this.index = 0
      }
    }
    return true
  }
}
registerProcessor('lex-microfono', LexMicrofono)
