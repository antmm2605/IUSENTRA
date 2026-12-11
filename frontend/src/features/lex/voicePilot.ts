import { csrfHeader } from '../../api/csrf'

export const voiceUatBase = '/api/assistente/voce'
export const voiceDemoBase = '/api/assistente/voce-demo'
export type VoiceBase = typeof voiceUatBase | typeof voiceDemoBase

export function voceDemoEnabled(): boolean {
  return typeof document !== 'undefined' &&
    document.querySelector('meta[name="iusentra-lex-voice-demo"]')?.getAttribute('content') === '1'
}

type Reply = { text: string; audio: string }
type Turns = {
  speechStart(): void; speechEnd(wav: ArrayBuffer): Promise<void>; interrupt(): void
}
type Gate = { push(frame: Float32Array, playing: boolean): void }
type AudioModules = {
  VoiceTurns: new (options: {
    status(value: string): void; stopAudio(): void
    submit(wav: ArrayBuffer, signal: AbortSignal): Promise<Reply>
    play(result: Reply, signal: AbortSignal): Promise<void>
  }) => Turns
  SpeechGate: new (options: {
    rate: number; onStart(): void; onEnd(frames: Float32Array[]): void
  }) => Gate
  asWav(frames: Float32Array[], rate: number): ArrayBuffer
}

export function vozUatEnabled(): boolean {
  return typeof document !== 'undefined' &&
    document.querySelector('meta[name="iusentra-lex-voice-uat"]')?.getAttribute('content') === '1'
}

export function preparaColloquio(
  caseId: string,
  report: { status(s: string): void; answer(s: string): void },
  base: VoiceBase = voiceUatBase,
) {
  const modulesUrl = base + '/assets/turns.mjs'
  const life = new AbortController()
  let stream: MediaStream | undefined
  let context: AudioContext | undefined
  let node: AudioWorkletNode | undefined
  let playing: AudioBufferSourceNode | undefined
  let turns: Turns | undefined
  let view = '', seq = 0

  const headers = () => ({ ...csrfHeader(), 'X-Lex-View': view, 'X-Voice-Seq': String(seq) })
  function endSound() {
    const active = playing
    playing = undefined
    if (!active) return
    active.onended = null
    try { active.stop() } catch { /* already stopped */ }
    active.disconnect()
  }
  function remoteCancel() {
    if (!view) return
    void fetch(base + '/annulla', { method:'POST', headers:headers(), keepalive:true }).catch(() => {})
  }
  function stop() {
    if (life.signal.aborted) return
    life.abort()
    turns?.interrupt()
    endSound()
    seq++
    remoteCancel()
    node?.disconnect()
    stream?.getTracks().forEach(track => track.stop())
    if (context && context.state !== 'closed') void context.close().catch(() => {})
  }

  async function start() {
    try {
      if (!navigator.mediaDevices?.getUserMedia || typeof AudioWorkletNode === 'undefined') throw new Error('unsupported')
      const audio = context = new AudioContext({ sampleRate:16000 })
      await audio.resume()
      const response = await fetch(base + '/vista', {
        method:'POST', headers:{ ...csrfHeader(), 'Content-Type':'application/json' },
        body:JSON.stringify({ case:caseId }), signal:life.signal,
      })
      if (!response.ok) throw new Error('unavailable')
      const payload: { view?: string } = await response.json()
      if (!payload.view) throw new Error('unavailable')
      view = payload.view
      if (life.signal.aborted) { seq++; remoteCancel(); return false }
      const resources: AudioModules = await import(/* @vite-ignore */ modulesUrl)
      await audio.audioWorklet.addModule(base + '/assets/worklet.mjs')
      if (life.signal.aborted) return false
      const media = await navigator.mediaDevices.getUserMedia({ audio:{ echoCancellation:true,
        noiseSuppression:true, autoGainControl:false, channelCount:1 }, video:false })
      if (life.signal.aborted) { media.getTracks().forEach(track => track.stop()); return false }
      stream = media
      const controller = turns = new resources.VoiceTurns({
        stopAudio:endSound,
        status:value => { if (!life.signal.aborted) report.status(value) },
        async submit(wav, signal) {
          const answer = await fetch(base + '/turno', {
            method:'POST', signal, headers:{ ...headers(), 'Content-Type':'audio/wav' }, body:wav,
          })
          if (!answer.ok) throw new Error('unavailable')
          return answer.json()
        },
        async play(result, signal) {
          const bytes = Uint8Array.from(atob(result.audio), char => char.charCodeAt(0))
          const buffer = await audio.decodeAudioData(bytes.buffer)
          if (signal.aborted || life.signal.aborted) return
          const sound = audio.createBufferSource()
          sound.buffer = buffer
          sound.connect(audio.destination)
          playing = sound
          report.answer(result.text)
          report.status('Lex sta parlando. Puoi interromperlo.')
          await new Promise<void>(resolve => {
            const done = () => {
              signal.removeEventListener('abort', done)
              if (playing === sound) { playing = undefined; sound.disconnect() }
              resolve()
            }
            sound.onended = done
            signal.addEventListener('abort', done, { once:true })
            sound.start()
          })
        },
      })
      const gate = new resources.SpeechGate({
        rate:audio.sampleRate,
        onStart() { seq++; controller.speechStart(); remoteCancel() },
        onEnd(frames) { void controller.speechEnd(resources.asWav(frames, audio.sampleRate)) },
      })
      node = new AudioWorkletNode(audio, 'microphone-tap')
      node.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        if (!life.signal.aborted) gate.push(data, Boolean(playing))
      }
      const silent = audio.createGain()
      silent.gain.value = 0
      audio.createMediaStreamSource(stream).connect(node).connect(silent).connect(audio.destination)
      report.status('Ti ascolto…')
      return true
    } catch (error) {
      if (!life.signal.aborted) {
        report.status(error instanceof DOMException && error.name === 'NotAllowedError'
          ? 'Microfono non autorizzato nel browser.' : 'Colloquio di prova non disponibile.')
      }
      stop()
      return false
    }
  }

  return { start, stop }
}
