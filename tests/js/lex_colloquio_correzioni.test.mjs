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
  const capture = runInNewContext(code.slice(code.indexOf('let echoVerified'),code.indexOf('function voceGiuridica'))+'\ncapture',{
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

async function attesaVocale({eco=true,voce=true,verificato=true,ritardo=false,prima='Consulta la pratica'}={}) {
  const timers=new Map(), status={}, reply={}, port={close(){}}
  const spoken=[], sent=[], heard=[], played=[], bodies=[]
  const state={aborts:0, releases:0, captures:0, cancels:0}
  let finish, grant, announcement
  const turn=new AbortController()
  const stream={getTracks:()=>[{getSettings:()=>({echoCancellation:eco}),stop:()=>state.releases++}]}
  const env={
    window:{speechSynthesis:{getVoices:()=>[{localService:true,lang:'it-IT'}],
      speak:s=>{announcement=s},cancel:()=>{announcement=null;state.cancels++}}},
    SpeechSynthesisUtterance:class{constructor(text){this.text=text}},
    setTimeout:(f,n)=>{timers.set(n,f);return n},clearTimeout:n=>timers.delete(n),AbortController,
    android:true,serverAudio:true,portal:null,account:{user:{username:'test'}},conversation:'prima',
    document:{querySelector:()=>null,hidden:false},location:{pathname:'/fascicoli/A'},send:{},status,reply,
    input:{},citation:{},transcript:{},correct:{},moduleReady:true,timer:null,lastVoice:null,
    navigator:{mediaDevices:{getUserMedia:async()=>{
      state.captures++
      return ritardo?new Promise(resolve=>{grant=()=>resolve(stream)}):stream
    }}},
    audioContext:()=>({sampleRate:16000,audioWorklet:{},createMediaStreamSource:()=>({connect(){},disconnect(){}})}),
    AudioWorkletNode:class {constructor(){this.port=port}connect(){}disconnect(){}},
    begin:()=>turn.signal,proposed:()=>'',suggerimento:()=>'',stop:()=>turn.abort(),
    wav:frames=>frames.map(x=>x[0]),audioRequest:async data=>{
      sent.push(data)
      return {json:async()=>({text:'No, intendevo l’udienza'})}
    },
    recognized:q=>heard.push(q),voceGiuridica:x=>x,played(){},listen(){},
    readOnServer:async(signal,txt,done,onPlaying)=>{
      if(!signal.aborted){played.push(txt);onPlaying?.(true)}
    },
    fetch:(_url,{signal,body})=>new Promise(resolve=>{
      bodies.push(JSON.parse(body))
      signal.addEventListener('abort',()=>state.aborts++)
      // Il trasporto può consegnare comunque una risposta che era già in arrivo.
      finish=()=>resolve({ok:true,json:async()=>({ok:true,text:'risposta precedente',context:'superato'})})
    }),
  }
  const api=runInNewContext(code.slice(code.indexOf('let echoVerified'),code.indexOf('function voceGiuridica'))+
    code.slice(code.indexOf('function waitingForAnswer'),code.indexOf('async function listen()'))+
    '\nechoVerified='+verificato+';({ask,context:()=>conversation})',env)
  const pending=api.ask(prima,voce)
  const flush=()=>new Promise(resolve=>setImmediate(resolve))
  await flush()
  return {status,reply,spoken,sent,heard,played,state,turn,timers,pending,flush,context:api.context,bodies,
    follow:()=>api.ask(heard[0],false),
    wait:()=>timers.get(1300)?.(),finish:()=>finish(),grant:()=>grant?.(),
    startSound:()=>{if(announcement) spoken.push(announcement.text)},
    feed(n,level=0){for(let i=0;i<n;i++)port.onmessage?.({data:[level]})}}
}

test('Android simulato, rettifica mentre Lex annuncia la verifica',async()=>{
  const t=await attesaVocale()
  t.wait()
  t.startSound()
  assert.equal(t.spoken.length,1)
  t.feed(2,.05);t.feed(8,.06)
  t.finish()
  await t.pending
  t.feed(25)
  await t.flush()
  assert.equal(t.state.aborts,1)
  assert.equal(t.state.cancels,1)
  assert.equal(t.context(),'')
  assert.equal(t.reply.textContent,'')
  assert.deepEqual(t.played,[])
  assert.equal(t.sent.length,1)
  assert.equal(t.sent[0][0],.05)
  assert.deepEqual(t.heard,['No, intendevo l’udienza'])
  assert.equal(t.state.releases,1)
})

test('Rettifica a cavallo della risposta, senza perdere la prima sillaba',async()=>{
  const t=await attesaVocale()
  t.wait()
  t.feed(3,.045)
  t.finish()
  await t.flush()
  assert.deepEqual(t.played,[])
  t.feed(6,.055)
  t.timers.get(260)()
  await t.pending
  t.feed(25)
  await t.flush()
  assert.equal(t.sent[0][0],.045)
  assert.equal(t.state.captures,1)
  assert.equal(t.state.aborts,1)
  assert.equal(t.context(),'')
  assert.deepEqual(t.played,[])
})

test('Rumore breve durante l’attesa, poi interruzione della voce finale sullo stesso microfono',async()=>{
  const t=await attesaVocale()
  t.wait()
  t.feed(4,.05);t.feed(12,.005)
  t.finish()
  await t.pending
  assert.equal(t.state.aborts,0)
  assert.deepEqual(t.played,['risposta precedente'])
  t.feed(8,.06);t.feed(24)
  await t.flush()
  assert.equal(t.state.captures,1)
  assert.equal(t.state.releases,1)
  assert.equal(t.sent.length,1)
  assert.equal(t.sent[0].includes(.05),false)
  const follow=t.follow()
  t.finish()
  await follow
  assert.equal(t.bodies[1].context,'superato')
  assert.equal(t.bodies[1].interrupted,'')
})

for(const rg of ['73/2096','74/2096']) {
  test('Interruzione prima della risposta, pratica '+rg+' distinta dalla scheda A',async()=>{
    const prima='Consulta la pratica RG '+rg
    const t=await attesaVocale({prima})
    t.wait()
    assert.match(t.status.textContent,/consulto la pratica/)
    assert.equal(t.spoken.length,0)
    t.feed(8,.05);t.feed(25)
    await t.flush()
    t.startSound()
    assert.equal(t.spoken.length,0)
    t.finish()
    await t.pending
    assert.equal(t.bodies[0].context,'prima')
    assert.equal(t.bodies[0].opened,'A')
    const follow=t.follow()
    t.finish()
    await follow
    assert.equal(t.bodies[1].context,'')
    assert.equal(t.bodies[1].opened,'')
    assert.equal(t.bodies[1].interrupted,prima)
    assert.equal(t.bodies[1].question,'No, intendevo l’udienza')
  })
}

test('Modalità testo ed eco non verificata non attivano la cattura simultanea',async()=>{
  for(const config of [{voce:false},{verificato:false},{eco:false}]){
    const t=await attesaVocale(config)
    t.wait()
    t.feed(9,.05);t.feed(25)
    t.finish()
    await t.pending
    assert.equal(t.state.captures,config.eco===false?1:0)
    assert.equal(t.state.captures,t.state.releases)
    assert.equal(t.sent.length,0)
    assert.equal(t.played.length,config.voce===false?0:1)
  }
})

test('Chiusura durante l’attesa, anche con permesso microfono in ritardo',async()=>{
  for(const ritardo of [true,false]){
    const t=await attesaVocale({ritardo})
    t.wait()
    t.turn.abort()
    t.grant()
    t.feed(10,.07);t.feed(25)
    t.finish()
    await t.pending
    await t.flush()
    assert.equal(t.state.releases,1)
    assert.equal(t.state.cancels,1)
    assert.equal(t.sent.length+t.played.length,0)
    assert.equal(t.context(),'prima')
  }
})

for(const pause of [20,25,33]) {
  test('Rettifica vocale con pausa di '+pause*40+' ms prima del numero di ruolo',async()=>{
    let count=0
    const {feed,sent}=await microphone({playing:()=>true,interrupt:()=>count++})
    feed(16,.05)
    feed(pause)
    assert.equal(sent.length,0)
    feed(32,.06)
    feed(40)
    assert.equal(count,1)
    assert.equal(sent.length,1)
    assert.equal(sent[0].filter(v=>v===.06).length,32)
    assert.equal(sent[0].length,16+pause+32+5)
  })
}

test('Un sì senza interruzione e uno stop breve mantengono la risposta rapida',async()=>{
  for(const overlap of [undefined,{playing:()=>true,interrupt(){}}]){
    const {feed,sent}=await microphone(overlap)
    feed(8,.05)
    feed(17)
    assert.equal(sent.length,0)
    feed(1)
    assert.equal(sent.length,1)
  }
})

test('La prima porzione della risposta parte dopo un attacco di silenzio, le successive no',()=>{
  const {conAttacco} = runInNewContext(
    code.slice(code.indexOf('function conAttacco'),code.indexOf('async function readOnServer'))+'\n;({conAttacco})')
  const canale = new Float32Array([0.5,0.25,-0.5])
  const audio = {numberOfChannels:1,length:3,sampleRate:10,getChannelData:()=>canale}
  const creati = []
  const ctx = {createBuffer(n,len,rate){const dati=new Float32Array(len);const b={len,rate,getChannelData:()=>dati,dati};creati.push(b);return b}}
  const buffer = conAttacco(ctx,audio,0.4)
  assert.equal(buffer.len,7)
  assert.deepEqual([...buffer.dati],[0,0,0,0,0.5,0.25,-0.5])
  assert.equal(conAttacco({},audio),audio)
})

test('Il rumore costante della stanza non trattiene il turno: la pausa si riconosce sopra il fondo',async()=>{
  const {feed,sent}=await microphone()
  feed(60,.016)            // ventola o traffico: energia costante sopra la vecchia soglia fissa
  feed(30,.06)             // la domanda
  feed(19,.016)            // pausa naturale con lo stesso rumore di fondo
  assert.equal(sent.length,1)
})

test('Le porzioni di lettura si chiudono a fine frase, non a metà',()=>{
  const {speechChunk} = runInNewContext(
    code.slice(code.indexOf('function speechChunk'),code.indexOf('async function prepareSpeech'))+'\n;({speechChunk})')
  const frase = n=>'Il termine per proporre appello decorre dalla notificazione della sentenza numero '+n+'.'
  const testo = [1,2,3,4,5,6].map(frase).join(' ')
  const porzioni = []
  let resto = testo, prima = true
  while (resto) { const [detta,avanzo] = speechChunk(resto,prima); porzioni.push(detta); resto = avanzo; prima = false }
  assert.equal(porzioni.join(' '),testo)
  assert.ok(porzioni.length >= 2 && porzioni.every(p=>p.length<=300 && p.endsWith('.')))
  // Una frase più lunga di una porzione si spezza alla pausa più forte, mai dentro una parola.
  const lunga = 'Premesso che '+'il ricorrente ha depositato la memoria, '.repeat(9)+'si conclude per il rigetto.'
  const [inizio,seguito] = speechChunk(lunga,false)
  assert.ok(inizio.length<=300 && inizio.endsWith(',') && (inizio+' '+seguito)===lunga)
  const senzaPause = 'parola '.repeat(80).trim()
  const [a,b] = speechChunk(senzaPause,false)
  assert.ok(a.length<=300 && a.endsWith('parola') && b.startsWith('parola'))
  assert.deepEqual([...speechChunk('Breve risposta.',true)],['Breve risposta.',''])
})

test('La pronuncia nel browser usa il dizionario dichiarato sul server, senza elenchi propri',async()=>{
  const {readFileSync} = await import('node:fs')
  const tts = n=>readFileSync(new URL('../../web/static/js/lex-tts/'+n,import.meta.url),'utf8')
  const ambiente = {}
  ambiente.globalThis = ambiente
  const {voceGiuridica} = runInNewContext(tts('dizionario-giuridico.js')+'\n'+tts('legal-speech-normalizer.js')+'\n'+
    code.slice(code.indexOf('function voceGiuridica'),code.indexOf('function speechChunk'))+'\n;({voceGiuridica})',ambiente)
  assert.equal(voceGiuridica('art. 2051 c.c.'),'articolo 2051 del codice civile.')
  assert.equal(voceGiuridica('Il G.I.P. ha  sentito il P.M.'),'Il giudice per le indagini preliminari ha sentito il pubblico ministero')
  assert.match(voceGiuridica('fumus boni iuris'),/fùmus bòni iùris/)
  assert.doesNotMatch(code,/'cpc':'codice di procedura civile'/)
  const senza = runInNewContext(code.slice(code.indexOf('function voceGiuridica'),code.indexOf('function speechChunk'))+'\n;({voceGiuridica})',{})
  assert.equal(senza.voceGiuridica('  art. 1  c.c. '),'art. 1 c.c.')
})
