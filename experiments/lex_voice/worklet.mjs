class MicrophoneTap extends AudioWorkletProcessor {
  process(inputs) {
    const source = inputs[0]?.[0];
    if (source) this.port.postMessage(source);
    return true;
  }
}
registerProcessor('microphone-tap', MicrophoneTap);
