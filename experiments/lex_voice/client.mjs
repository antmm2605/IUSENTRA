import {VoiceTurns, SpeechGate, asWav} from '/turns.mjs';

const toggle = document.querySelector('#toggle');
const status = s => document.querySelector('#status').textContent = s;
const metrics = document.querySelector('#metrics');
const view = document.querySelector('#voice-view');
const overlap = view && view.dataset.early === 'yes';
let gate, changingView = false;
const answer = document.querySelector('#answer');
let stream, context, tap, source, opening = false, playing = false, activeCase = '';
let client, seq = 0, speechEnded, lastPlayback, vadWaitMs = 0;
const headers = () => ({'X-Voice-Client':client, 'X-Voice-Seq':String(seq)});
function cancelTurn() {
  seq++;
  turns.speechStart();
  fetch('/api/cancel', {method:'POST', headers:headers()}).catch(() => {});
}
function stopAudio() {
  playing = false;
  if (source) {
    source.onended = null;
    source.stop();
    source.disconnect();
    source = null;
  }
}
const turns = new VoiceTurns({
  status, stopAudio,
  async submit(wav, signal) {
    const response = await fetch('/api/turn', {
      method:'POST', headers:{...headers(), 'Content-Type':'audio/wav', ...(view ? {} : {'X-Voice-Case':activeCase})},
      body:wav, signal,
    });
    if (!response.ok) throw new Error('Voice turn unavailable');
    return response.json();
  },
  async play(result, signal) {
    const currentContext = context;
    const bytes = Uint8Array.from(atob(result.audio), x => x.charCodeAt(0));
    const buffer = await currentContext.decodeAudioData(bytes.buffer);
    if (signal.aborted || currentContext !== context) return;
    activeCase = result.case || '';
    answer.textContent = result.text;
    source = currentContext.createBufferSource();
    source.buffer = buffer;
    source.connect(currentContext.destination);
    playing = true;
    source.start();
    lastPlayback = performance.now();
    metrics.textContent = 'Da ultima voce rilevata a inizio audio (stima): ' +
      Math.round(lastPlayback - speechEnded + vadWaitMs) + ' ms. Attesa fine frase: ' +
      Math.round(vadWaitMs) + ' ms. Elaborazione server: ' + result.server_ms + ' ms.';
    const phases = result.phases_ms;
    if (phases) metrics.textContent += ' Coda STT: ' + phases.stt_queue + ' ms; trascrizione: ' +
      phases.stt + ' ms; consultazione: ' + phases.lex + ' ms; coda voce: ' + phases.tts_queue +
      ' ms; sintesi: ' + phases.tts + ' ms.';
    status('Lex sta parlando. Puoi interromperlo.');
    const node = source;
    await new Promise(resolve => {
      const done = () => {
        signal.removeEventListener('abort', done);
        if (source === node) { source = null; playing = false; node.disconnect(); }
        resolve();
      };
      signal.addEventListener('abort', done, {once:true});
      node.onended = done;
    });
  },
});
async function end() {
  const current = context;
  context = null;
  if (client && current) {
    seq++;
    fetch('/api/cancel', {method:'POST', headers:headers(), keepalive:true}).catch(() => {});
  }
  turns.interrupt();
  tap?.disconnect();
  tap = null;
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  activeCase = '';
  if (current?.state !== 'closed') await current?.close();
  toggle.textContent = 'Inizia colloquio';
  if (view) view.disabled = true;
  status('Microfono spento');
}
toggle.addEventListener('click', async () => {
  if (opening) return;
  if (context) return end();
  opening = true; toggle.disabled = true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({video:false,audio:{
      channelCount:1, echoCancellation:true, noiseSuppression:true, autoGainControl:false,
    }});
    context = new AudioContext({sampleRate:16000});
    await context.resume();
    await context.audioWorklet.addModule('/worklet.mjs');
    client ||= crypto.randomUUID();
    const localGate = gate = new SpeechGate({
      rate:context.sampleRate,
      onStart:cancelTurn,
      onEarly:overlap ? frames => turns.prepare(asWav(frames, context.sampleRate)) : undefined,
      onResume:overlap ? cancelTurn : undefined,
      onEnd(frames, {trailingMs}) {
        vadWaitMs = trailingMs;
        speechEnded = performance.now();
        turns.speechEnd(asWav(frames, context.sampleRate));
      },
    });
    tap = new AudioWorkletNode(context, 'microphone-tap');
    const localTap = tap;
    tap.port.onmessage = ({data}) => { if (tap === localTap && !changingView) localGate.push(data, playing); };
    const silence = context.createGain();
    silence.gain.value = 0;
    context.createMediaStreamSource(stream).connect(tap).connect(silence).connect(context.destination);
    toggle.textContent = 'Termina colloquio';
    if (view) view.disabled = false;
    status('Ti ascolto…');
  } catch {
    await end();
    status('Microfono non disponibile. Controlla i permessi del browser.');
  } finally {
    opening = false; toggle.disabled = false;
  }
});
window.addEventListener('pagehide', () => { if (context) void end(); });

view?.addEventListener('change', async () => {
  if (!context || changingView) return;
  changingView = true;
  view.disabled = true;
  seq++;
  turns.setViewRevision(seq);
  gate?.reset();
  answer.textContent = '';
  metrics.textContent = '';
  status('Cambio fascicolo…');
  try {
    const response = await fetch('/api/view', {
      method:'POST',
      headers:{...headers(), 'Content-Type':'application/json'},
      body:JSON.stringify({view:view.value}),
    });
    if (!response.ok) throw new Error('View unavailable');
    status('Ti ascolto…');
  } catch {
    await end();
    status('Fascicolo non disponibile.');
  } finally {
    view.disabled = !context;
    changingView = false;
  }
});
