import {test} from 'node:test';
import assert from 'node:assert/strict';
import {VoiceTurns, SpeechGate, asWav} from './turns.mjs';

test('interrupt stops playback, aborts request, and only plays the newer result', async () => {
  const seen = [], pending = new Map();
  const turns = new VoiceTurns({
    stopAudio: () => seen.push('stop'),
    submit: (key, signal) => new Promise(resolve => pending.set(key, {resolve, signal})),
    play: result => seen.push(result),
  });
  const a = turns.speechEnd('a');
  turns.speechStart();
  assert.ok(pending.get('a').signal.aborted);
  assert.equal(seen.at(-1), 'stop');
  const b = turns.speechEnd('b');
  pending.get('a').resolve('stale'); pending.get('b').resolve('new');
  await Promise.all([a, b]);
  assert.deepEqual(seen, ['stop', 'new']);
});

test('open microphone interrupts audio already playing', async () => {
  let audioSignal, stopped = false;
  const turns = new VoiceTurns({
    stopAudio: () => { stopped = true; },
    submit: async () => 'audio',
    play: (_, signal) => {
      audioSignal = signal;
      return new Promise(resolve => signal.addEventListener('abort', resolve, {once:true}));
    },
  });
  const previous = turns.speechEnd('previous');
  await Promise.resolve();
  turns.speechStart();
  assert.ok(stopped && audioSignal.aborted);
  await previous;
});

test('short pause keeps one turn, low echo-level frames do not open a turn', () => {
  let starts = 0, ends = 0;
  const gate = new SpeechGate({rate: 16000, onStart: () => starts++, onEnd: () => ends++});
  const feed = (frames, level, playing) => {
    for (let i=0;i<frames;i++) gate.push(new Float32Array(160).fill(level), playing);
  };
  feed(90,.004,true);
  assert.equal(starts,0);
  feed(20,.04,true); feed(40,0,false); feed(20,.04,false);
  assert.deepEqual([starts,ends],[1,0]);
  feed(73,0,false);
  assert.deepEqual([starts,ends],[1,1]);
});

test('audio is transmitted as bounded mono PCM WAV', () => {
  const wave = new DataView(asWav([new Float32Array([0, .5, -1])], 16000));
  assert.equal(wave.byteLength, 50);
  assert.equal(wave.getUint32(24,true), 16000);
  assert.equal(wave.getInt16(48,true), -32767);
});
