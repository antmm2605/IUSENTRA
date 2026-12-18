export class VoiceTurns {
  constructor({stopAudio, submit, play, status = () => {}}) {
    Object.assign(this, {stopAudio, submit, play, status});
    this.generation = 0;
    this.viewRevision = null;
  }
  interrupt() {
    this.generation++;
    this.stopAudio();
    this.pending?.abort();
    this.pending = null;
    this.prepared = null;
  }
  setViewRevision(revision) {
    if (revision === this.viewRevision) return;
    this.viewRevision = revision;
    // Invalidate decoding and pending playback on SPA-style navigation too.
    this.interrupt();
  }
  speechStart() {
    this.interrupt();
    this.status('Ti ascolto…');
  }
  prepare(wav) {
    if (this.pending || this.prepared) return;
    const pending = new AbortController();
    const id = this.generation, revision = this.viewRevision;
    // Attach rejection handlers immediately. A prepared result stays private
    // and silent until speechEnd confirms the end of the utterance.
    const result = Promise.resolve().then(() => {
      if (pending.signal.aborted) return {ok:false};
      return this.submit(wav, pending.signal);
    }).then(value => ({ok:true, value}), () => ({ok:false}));
    this.prepared = {pending, id, revision, result};
    this.pending = pending;
  }
  async speechEnd(wav) {
    const id = this.generation, revision = this.viewRevision;
    const reused = this.prepared?.id === id && this.prepared?.revision === revision ? this.prepared : null;
    this.prepared = null;
    if (!reused) this.pending?.abort();
    const pending = reused?.pending || new AbortController();
    this.pending = pending;
    const current = () => id === this.generation && revision === this.viewRevision && !pending.signal.aborted;
    this.status('Sto controllando…');
    try {
      let result;
      if (reused) {
        const preparedResult = await reused.result;
        if (!current()) return;
        result = preparedResult.ok ? preparedResult.value : await this.submit(wav, pending.signal);
      } else {
        result = await this.submit(wav, pending.signal);
      }
      if (current()) await this.play(result, pending.signal);
      if (current()) this.status('Ti ascolto…');
    } catch (e) {
      if (current()) this.status('Voce non disponibile. Riprova tra poco.');
    } finally {
      if (this.pending === pending) this.pending = null;
    }
  }
}

export class SpeechGate {
  constructor({rate, onStart, onEnd, onEarly, onResume}) {
    Object.assign(this, {rate, onStart, onEnd, onEarly, onResume});
    this.reset();
  }
  reset() {
    this.pre = []; this.voice = []; this.loud = 0; this.quiet = 0;
    this.total = 0; this.preSamples = 0; this.noise = 0.003;
    this.early = 'idle';
  }
  push(frame, playing = false) {
    const n = frame.length;
    const rms = Math.sqrt(frame.reduce((sum, p) => sum + p * p, 0) / n);
    const loud = rms > Math.max(playing ? .019 : .013, 3.8 * this.noise);
    if (!this.total && !loud) this.noise = .99 * this.noise + .01 * rms;
    if (!this.total) {
      this.pre.push(frame); this.preSamples += n;
      while (this.preSamples > this.rate * .28 && this.pre.length > 1)
        this.preSamples -= this.pre.shift().length;
      this.loud = loud ? this.loud + n : 0;
      if (this.loud < this.rate * (playing ? .105 : .075)) return;
      this.voice = this.pre; this.total = this.preSamples;
      this.pre = []; this.preSamples = 0;
      this.onStart();
      return;
    }
    this.voice.push(frame); this.total += n;
    this.quiet = loud ? 0 : this.quiet + n;
    if (loud && this.early === 'prepared') {
      this.early = 'discarded';
      this.onResume?.();
    }
    if (this.onEarly && this.early === 'idle' && this.quiet >= this.rate * .48 && this.total >= this.rate * .75) {
      this.early = 'prepared';
      this.onEarly(this.voice.slice());
    }
    if (this.quiet >= this.rate * .72 || this.total >= this.rate * 18) {
      const frames = this.voice;
      const trailingMs = 1000 * this.quiet / this.rate;
      this.voice = []; this.total = 0; this.quiet = 0; this.loud = 0; this.early = 'idle';
      this.onEnd(frames, {trailingMs});
    }
  }
}

export function asWav(frames, rate) {
  const count = frames.reduce((sum, f) => sum + f.length, 0);
  const bytes = new ArrayBuffer(44 + 2 * count), v = new DataView(bytes);
  const letters = (at, s) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  const u32 = (at, n) => v.setUint32(at, n, true);
  const u16 = (at, n) => v.setUint16(at, n, true);
  letters(0, 'RIFF'); u32(4, bytes.byteLength - 8); letters(8, 'WAVE');
  letters(12, 'fmt '); u32(16, 16); u16(20, 1); u16(22, 1);
  u32(24, rate); u32(28, rate * 2); u16(32, 2); u16(34, 16);
  letters(36, 'data'); u32(40, count * 2);
  let p = 44;
  for (const f of frames) for (const sample of f) {
    v.setInt16(p, Math.max(-1, Math.min(1, sample)) * 32767, true); p += 2;
  }
  return bytes;
}
