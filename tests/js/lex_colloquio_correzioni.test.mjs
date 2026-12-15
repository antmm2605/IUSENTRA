import {readFileSync} from 'node:fs'
import {runInNewContext} from 'node:vm'
import assert from 'node:assert/strict'
import test from 'node:test'

const code = readFileSync(new URL('../../web/static/js/lex-colloquio.js', import.meta.url),'utf8')
test('Correzioni vocali limitate alla sessione e al lessico consentito',()=>{
  const {remember,proposed,learned} = runInNewContext(
    code.slice(code.indexOf('const learned ='),code.indexOf('correct.onclick')) +
    '\n;({remember,proposed,learned})')
  remember('le udienxe','le udienze')
  assert.equal(proposed('UDIENXE?'),'udienze?')
  assert.equal(proposed('udienxe1'),'')
  remember('termine','termini')
  remember('100','101')
  remember('udienxa','udienze')
  remember('udienze','udienxe')
  assert.equal(learned.size,1)
  learned.clear()
  assert.equal(proposed('udienxe'),'')
})

test('La voce prepara il seguito durante la lettura e si ferma dopo una interruzione',async()=>{
  const text = 'Parola '.repeat(12)+'fine. '+'Testo '.repeat(95)
  const chunks = [], players = []
  const ctx = {state:'running',decodeAudioData:data=>data,createBufferSource(){
    const player = {connect(){},start(){players.push(this)},stop(){this.stopped=true}}
    return player
  }}
  const {readOnServer} = runInNewContext(
    code.slice(code.indexOf('function speechChunk'),code.indexOf('const checkVoice ='))+
    '\n;({readOnServer})',{serverAudio:true,audioContext:()=>ctx,status:{},timer:null,
    setTimeout:()=>0,clearTimeout(){},stop:assert.fail,
    audioRequest:async s=>{chunks.push(s);return {arrayBuffer:()=>s}}})
  const signal = new AbortController()
  await readOnServer(signal.signal,text,assert.fail)
  assert.equal(players.length,1)
  assert.equal(chunks.length,2)
  assert.ok(chunks[0].endsWith('fine.'))
  assert.ok(chunks.every(s=>s.length<=300))
  signal.abort()
  players[0].onended()
  assert.equal(players.length,1)
  assert.ok(players[0].stopped)
})

async function microphone(overlap) {
  const sent = [], stopped = [], port = {close(){}}
  const controller = new AbortController(), signal = controller.signal
  const capture = runInNewContext(code.slice(code.indexOf('let echoVerified'),code.indexOf('function numeroInLettere'))+'\ncapture',{
    send:{},status:{},moduleReady:true,
    audioContext:()=>({sampleRate:16000,audioWorklet:{},createMediaStreamSource:()=>({connect(){},disconnect(){}})}),
    navigator:{mediaDevices:{getUserMedia:async()=>({getTracks:()=>[{getSettings:()=>({echoCancellation:true}),stop(){}}]})}},
    AudioWorkletNode:class {constructor(){this.port=port}connect(){}disconnect(){}},
    wav:frames=>frames.map(x=>x[0]),audioRequest:async data=>{sent.push(data);return {json:async()=>({text:'sì'})}},
    recognized(){},stop:msg=>{stopped.push(msg);controller.abort()}
  })
  await capture(signal,overlap)
  return {sent,stopped,feed(n,level=0){for(let i=0;i<n;i++)port.onmessage?.({data:[level]})}}
}

test('Dopo 13 secondi di riflessione accetta una domanda completa con pausa di un secondo',async()=>{
  const {feed,sent,stopped}=await microphone()
  feed(325);feed(50,.05);feed(25);feed(40,.06)
  assert.equal(sent.length,0)
  feed(32)
  assert.deepEqual(stopped,[])
  assert.equal(sent.length,1)
  assert.equal(sent[0].length,7+50+25+40+5)
  assert.equal(sent[0].filter(x=>x===.06).length,40)
})

test('Un sì breve viene inviato una volta, rumori isolati e silenzio scadono senza invio',async()=>{
  const a=await microphone()
  a.feed(3,.03);a.feed(50)
  assert.equal(a.sent.length,1)
  const b=await microphone()
  for(let i=0;i<4;i++){b.feed(1,.05);b.feed(20)}
  b.feed(350)
  assert.equal(b.sent.length,0)
  assert.equal(b.stopped.length,1)
})

test('Interruzione durante la risposta conserva l’inizio e rispetta il limite audio',async()=>{
  let count=0
  const {feed,sent}=await microphone({playing:()=>true,interrupt:()=>count++})
  feed(6,.05);feed(400,.06)
  assert.equal(count,1)
  assert.equal(sent[0].length,350)
  assert.equal(sent[0][0],.05)
})

function waitingHarness(){
  const status={}, timers=new Map, spoken=[],cancelled=[]
  const api=runInNewContext(code.slice(code.indexOf('function waitingForAnswer'),code.indexOf('function speakWithInterrupt'))+
  '\n;({waitingForAnswer})',{status,AbortController,setTimeout:(f,n)=>{timers.set(n,f);return n},
  clearTimeout:n=>timers.delete(n),window:{speechSynthesis:{getVoices:()=>[{localService:true,lang:'it-IT'}],
      speak:s=>spoken.push(s.text),cancel:()=>cancelled.push(1)}},SpeechSynthesisUtterance:class{constructor(m){this.text=m}}})
  return {status,timers,spoken,cancelled,...api}
}
for(const [q,token] of [['Consulta la pratica','pratica'],['Leggi il verbale','atto'],['Il termine','date'],['La PEC','posta certificata'],['Leggi la norma','normativo'],['Agenda','agenda']]){
  test("Attesa per " + q,()=>{
    const {status,timers,spoken,cancelled,waitingForAnswer}=waitingHarness()
    const c=new AbortController()
    const done=waitingForAnswer(q,true,c.signal)
    assert.equal(spoken.length,0)
    timers.get(1300)()
    assert.ok(status.textContent.includes(token))
    assert.deepEqual(spoken,[status.textContent])
    timers.get(8500)()
    assert.ok(status.textContent.includes('interromperla'))
    assert.equal(spoken.length,1)
    done()
    c.abort()
    assert.equal(timers.size,0)
    assert.equal(cancelled.length,1)
  })
}
test('Annullamento anticipato senza messaggio tardivo',()=>{
  const {timers,spoken,cancelled,waitingForAnswer}=waitingHarness()
  const c=new AbortController()
  waitingForAnswer('agenda',true,c.signal)
  c.abort()
  assert.equal(timers.size+spoken.length+cancelled.length,0)
})
