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
  let starts = 0, ends = 0, pause;
  const gate = new SpeechGate({rate: 16000, onStart: () => starts++,
    onEnd: (_, stats) => { ends++; pause = stats.trailingMs; }});
  const feed = (frames, level, playing) => {
    for (let i=0;i<frames;i++) gate.push(new Float32Array(160).fill(level), playing);
  };
  feed(90,.004,true);
  assert.equal(starts,0);
  feed(20,.04,true); feed(40,0,false); feed(20,.04,false);
  assert.deepEqual([starts,ends],[1,0]);
  feed(73,0,false);
  assert.deepEqual([starts,ends],[1,1]);
  assert.equal(pause, 720);
});

test('audio is transmitted as bounded mono PCM WAV', () => {
  const wave = new DataView(asWav([new Float32Array([0, .5, -1])], 16000));
  assert.equal(wave.byteLength, 50);
  assert.equal(wave.getUint32(24,true), 16000);
  assert.equal(wave.getInt16(48,true), -32767);
});


test('changing page context invalidates old playback; returning is still a new turn', async () => {
  const submitted = [], played = [];
  const turns = new VoiceTurns({
    stopAudio: () => {},
    submit: (wav, signal) => new Promise(resolve => submitted.push({wav, signal, resolve})),
    play: result => played.push(result),
  });
  turns.setViewRevision('A');
  const first = turns.speechEnd('first');
  turns.setViewRevision('B');
  assert.equal(submitted[0].signal.aborted, true);
  turns.setViewRevision('A');
  const second = turns.speechEnd('second');
  submitted[0].resolve('old case A');
  submitted[1].resolve('new case A');
  await Promise.all([first, second]);
  assert.deepEqual(played, ['new case A']);
});

test('changing context interrupts audio already in playback', async () => {
  let stopped = 0, audioSignal;
  const turns = new VoiceTurns({
    stopAudio: () => { stopped++; },
    submit: async () => 'audio',
    play: (_, signal) => {
      audioSignal = signal;
      return new Promise(resolve => signal.addEventListener('abort', resolve, {once:true}));
    },
  });
  turns.setViewRevision('A');
  const turn = turns.speechEnd('wav');
  await Promise.resolve();
  turns.setViewRevision('A');
  assert.equal(audioSignal.aborted, false);
  turns.setViewRevision('B');
  assert.equal(audioSignal.aborted, true);
  assert.equal(stopped, 2);
  await turn;
});

test('prepared audio remains silent until the end of the question and is used once', async () => {
  const submitted = [], played = [];
  const turns = new VoiceTurns({stopAudio() {}, submit:async wav => submitted.push(wav),
                                play:async result => played.push(result)});
  turns.speechStart();
  turns.prepare('partial');
  await Promise.resolve();
  await Promise.resolve();
  assert.deepEqual(submitted, ['partial']);
  assert.deepEqual(played, []);
  await turns.speechEnd('full with more silence');
  assert.deepEqual(submitted, ['partial']);
  assert.deepEqual(played, [1]);
});

test('resumed voice and a later end invalidate obsolete prepared work', async () => {
  const requests = [], played = [];
  const turns = new VoiceTurns({stopAudio() {},
    submit:(wav, signal) => new Promise(resolve => requests.push({wav, signal, resolve})),
    play:async result => played.push(result)});
  turns.prepare('incomplete');
  await Promise.resolve();
  turns.speechStart();
  assert.equal(requests[0].signal.aborted, true);
  requests[0].resolve('stale');
  const end = turns.speechEnd('complete');
  requests[1].resolve('fresh');
  await end;
  assert.deepEqual(played,['fresh']);
});

test('only one early snapshot per utterance; voiced continuation retracts it', () => {
  const events = [];
  const gate = new SpeechGate({
    rate:16000, onStart:() => events.push('start'), onEarly:() => events.push('prepare'),
    onResume:() => events.push('resume'), onEnd:() => events.push('end'),
  });
  const feed = (n, v) => { for (let i=0;i<n;++i) gate.push(new Float32Array(160).fill(v)); };
  feed(50,.04); feed(55,0);
  assert.deepEqual(events,['start','prepare']);
  feed(20,.04); feed(73,0);
  assert.deepEqual(events,['start','prepare','resume','end']);
});
