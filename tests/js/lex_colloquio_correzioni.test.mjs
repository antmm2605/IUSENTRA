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

async function microphone(overlap, orologio=Date, listen=()=>{}) {
  const sent = [], stopped = [], port = {close(){}}
  const controller = new AbortController(), signal = controller.signal
  const capture = runInNewContext(code.slice(code.indexOf('let echoVerified'),code.indexOf('function voceGiuridica'))+'\ncapture',{
    send:{},status:{},moduleReady:true,
    audioContext:()=>({sampleRate:16000,audioWorklet:{},createMediaStreamSource:()=>({connect(){},disconnect(){}})}),
    navigator:{mediaDevices:{getUserMedia:async()=>({getTracks:()=>[{getSettings:()=>({echoCancellation:true}),stop(){}}]})}},
    AudioWorkletNode:class {constructor(){this.port=port}connect(){}disconnect(){}},
    wav:frames=>frames.map(x=>x[0]),audioRequest:async data=>{sent.push(data);return {json:async()=>({text:'sì'})}},
    recognized(){},stop:msg=>{stopped.push(msg);controller.abort()},Date:orologio,listen
  })
  const mic = await capture(signal,overlap)
  return {sent,stopped,ready:()=>mic.ready(),feed(n,level=0){for(let i=0;i<n;i++)port.onmessage?.({data:[level]})}}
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

test('Dopo trentacinque secondi di silenzio la chiamata ascolta ancora',async()=>{
  const {feed,sent,stopped}=await microphone()
  feed(875);feed(30,.05);feed(30)
  assert.deepEqual(stopped,[])
  assert.equal(sent.length,1)
})

test('Un sì breve viene inviato una volta, rumori isolati e silenzio scadono senza invio',async()=>{
  const a=await microphone()
  a.feed(3,.03);a.feed(50)
  assert.equal(a.sent.length,1)
  const b=await microphone()
  for(let i=0;i<4;i++){b.feed(1,.05);b.feed(20)}
  b.feed(1000)
  assert.equal(b.sent.length,0)
  assert.equal(b.stopped.length,1)
})

test('Chi comincia a parlare sulle ultime parole di Lex non perde l’inizio della frase',async()=>{
  // Telefonata del 27/12/2026: «Il mio socio ha aperto un’altra ditta uguale alla nostra» sentito «Buona è la nostra».
  let suona=true
  const {feed,sent,ready}=await microphone({playing:()=>suona,interrupt:()=>assert.fail('nessuna interruzione')})
  feed(30)
  for(let i=0;i<5;i++){feed(3,.05);feed(4)}  // sillabe brevi e rade: non bastano per fermare la lettura
  suona=false
  ready()
  feed(20,.06);feed(30)
  assert.equal(sent.length,1)
  assert.equal(sent[0].filter(x=>x===.05).length,15)
  assert.equal(sent[0].filter(x=>x===.06).length,20)
})

test('Una frase breve a sillabe staccate ferma la lettura: «Grazie Lex, a dopo»',async()=>{
  // Telefonata del 27/12/2026: cinque blocchi, una pausa di 40 ms, cinque blocchi. Lex continuava a leggere.
  let count=0
  const {feed,sent}=await microphone({playing:()=>true,interrupt:()=>count++})
  feed(30)
  feed(5,.05);feed(1);feed(5,.05);feed(3);feed(4,.05);feed(40)
  assert.equal(count,1)
  assert.equal(sent.length,1)
  assert.equal(sent[0].filter(x=>x===.05).length,14)
})

test('Audio del dispositivo a scatti: la frase spezzata non si manda, si chiede di ripetere e poi si avvisa',async()=>{
  // Telefonata del 27/12/2026: l'audio del computer andava quattro volte più lento e di ogni domanda restava «Grazie.».
  let ora=0, riascolti=0
  const orologio={now:()=>ora}
  const a=await microphone(undefined,orologio,()=>riascolti++)
  for(const [n,livello] of [[20,0],[8,.05],[30,0]]) for(let i=0;i<n;i++){ora+=160;a.feed(1,livello)}
  assert.equal(a.sent.length,0)
  assert.equal(riascolti,1)
  assert.deepEqual(a.stopped,[])
  const b=await microphone(undefined,orologio)
  for(const [n,livello] of [[20,0],[8,.05],[30,0]]) for(let i=0;i<n;i++){ora+=41;b.feed(1,livello)}
  assert.equal(b.sent.length,1)
})

test('Colpi isolati e resti dell’eco durante la lettura non fermano Lex',async()=>{
  const {feed,sent}=await microphone({playing:()=>true,interrupt:()=>assert.fail('nessuna interruzione')})
  for(let i=0;i<20;i++){feed(2,.05);feed(2)}
  feed(12);feed(5,.05);feed(12)
  assert.equal(sent.length,0)
})

test('La voce cominciata nella pausa fra due porzioni di lettura arriva intera all’interruzione',async()=>{
  let suona=true, count=0
  const {feed,sent}=await microphone({playing:()=>suona,interrupt:()=>count++})
  feed(30)
  suona=false
  feed(15,.05);feed(3)
  suona=true
  feed(10,.06);feed(40)
  assert.equal(count,1)
  assert.equal(sent.length,1)
  assert.equal(sent[0].filter(x=>x===.05).length,15)
})

test('Un rumore isolato durante la lettura non entra nella domanda che segue',async()=>{
  let suona=true
  const {feed,sent,ready}=await microphone({playing:()=>suona,interrupt(){}})
  feed(3,.05);feed(40)
  suona=false
  ready()
  feed(20);feed(20,.06);feed(30)
  assert.equal(sent.length,1)
  assert.equal(sent[0].filter(x=>x===.05).length,0)
})

test('Interruzione durante la risposta conserva l’inizio e rispetta il limite audio',async()=>{
  let count=0
  const {feed,sent}=await microphone({playing:()=>true,interrupt:()=>count++})
  feed(6,.05);feed(400,.06)
  assert.equal(count,1)
  assert.equal(sent[0].length,350)
  assert.equal(sent[0][0],.05)
})

// Voci locali come su Chrome per Windows: la prima italiana è maschile (Cosimo), poi Elsa e una voce remota.
const VOCI_WINDOWS=[
  {name:'Microsoft Cosimo - Italian (Italy)',localService:true,lang:'it-IT'},
  {name:'Microsoft Elsa - Italian (Italy)',localService:true,lang:'it-IT'},
  {name:'Google italiano',localService:false,lang:'it-IT'},
]
const flushAll=()=>new Promise(resolve=>setImmediate(resolve))

// Frase d'attesa: `spoken` sono le frasi partite (voce del server o del dispositivo), `cancelled` quelle fermate.
function waitingHarness({serverAudio=true,serverGuasto=false,voci=VOCI_WINDOWS}={}){
  const status={}, timers=new Map, spoken=[],cancelled=[],locali=[],richieste=[]
  const ctx={state:'running',decodeAudioData:async data=>data,createBufferSource:()=>({
    connect(){},start(){spoken.push(this.buffer)},stop(){cancelled.push(1)}})}
  const api=runInNewContext(code.slice(code.indexOf('function waitingForAnswer'),code.indexOf('function speakWithInterrupt'))+
  '\n;({waitingForAnswer})',{status,AbortController,setTimeout:(f,n)=>{timers.set(n,f);return n},
  clearTimeout:n=>timers.delete(n),serverAudio,audioContext:()=>ctx,
  audioRequest:async(body,type,signal)=>{
    richieste.push({body,type,signal})
    if(serverGuasto) throw Error('Servizio vocale temporaneamente non disponibile. Riprova.')
    return {arrayBuffer:async()=>body}
  },
  window:{speechSynthesis:{getVoices:()=>voci,
      speak:s=>{spoken.push(s.text);locali.push(s.voice)},cancel:()=>cancelled.push(1)}},SpeechSynthesisUtterance:class{constructor(m){this.text=m}}})
  return {status,timers,spoken,cancelled,locali,richieste,...api}
}
for(const [q,token] of [['Consulta la pratica','pratica'],['Leggi il verbale','atto'],['Il termine','date'],['La PEC','posta certificata'],['Leggi la norma','normativo'],['Agenda','agenda']]){
  test("Attesa per " + q,async()=>{
    const {status,timers,spoken,cancelled,locali,richieste,waitingForAnswer}=waitingHarness()
    const c=new AbortController()
    const done=waitingForAnswer(q,true,c.signal)
    assert.equal(spoken.length,0)
    timers.get(1300)()
    await flushAll()
    assert.ok(status.textContent.includes(token))
    assert.deepEqual(spoken,[status.textContent])
    // Detta dalla voce del server, non da quella del dispositivo.
    assert.deepEqual(richieste.map(r=>r.type),['text/plain'])
    assert.equal(locali.length,0)
    timers.get(8500)()
    assert.ok(status.textContent.includes('interromperla'))
    assert.equal(spoken.length,1)
    done()
    c.abort()
    assert.equal(timers.size,0)
    assert.equal(cancelled.length,1)
  })
}

test('Con la voce del server non si usa nessuna voce del dispositivo, né maschile né femminile',async()=>{
  const {timers,spoken,locali,richieste,waitingForAnswer}=waitingHarness()
  const c=new AbortController()
  waitingForAnswer('Agenda',true,c.signal)
  timers.get(1300)()
  await flushAll()
  assert.equal(spoken.length,1)
  assert.equal(richieste.length,1)
  assert.deepEqual(locali,[])
  c.abort()
})

for(const [caso,opzioni] of [['server non configurato',{serverAudio:false}],['server che non risponde',{serverGuasto:true}]]){
  test('Ripiego sul dispositivo ('+caso+'): si sceglie la voce femminile',async()=>{
    const {timers,spoken,locali,waitingForAnswer}=waitingHarness(opzioni)
    const c=new AbortController()
    waitingForAnswer('Agenda',true,c.signal)
    timers.get(1300)()
    await flushAll()
    assert.equal(spoken.length,1)
    assert.equal(locali.length,1)
    assert.match(locali[0].name,/Elsa/)
    c.abort()
  })
}

test('Ripiego senza voci femminili note: si evita la voce maschile riconoscibile',async()=>{
  const voci=[{name:'Microsoft Cosimo - Italian (Italy)',localService:true,lang:'it-IT'},
    {name:'Italiano Italia',localService:true,lang:'it-IT'}]
  const {timers,locali,waitingForAnswer}=waitingHarness({serverAudio:false,voci})
  const c=new AbortController()
  waitingForAnswer('Agenda',true,c.signal)
  timers.get(1300)()
  await flushAll()
  assert.equal(locali[0].name,'Italiano Italia')
  c.abort()
})

test('Annullamento anticipato senza messaggio tardivo',()=>{
  const {timers,spoken,cancelled,waitingForAnswer}=waitingHarness()
  const c=new AbortController()
  waitingForAnswer('agenda',true,c.signal)
  c.abort()
  assert.equal(timers.size+spoken.length+cancelled.length,0)
})

async function attesaVocale({eco=true,voce=true,verificato=true,ritardo=false,prima='Consulta la pratica'}={}) {
  const timers=new Map(), status={}, reply={}, port={close(){}}
  const spoken=[], sent=[], heard=[], played=[], bodies=[], tts=[], locali=[]
  const state={aborts:0, releases:0, captures:0, cancels:0}
  let finish, grant, announcement
  const turn=new AbortController()
  const stream={getTracks:()=>[{getSettings:()=>({echoCancellation:eco}),stop:()=>state.releases++}]}
  // La frase d'attesa arriva dalla voce del server (Piper paola): `announcement` è quella in riproduzione,
  // `cancels` conta le riproduzioni fermate. Le voci del dispositivo ci sono ma non vanno usate.
  const ctx={state:'running',sampleRate:16000,audioWorklet:{},createMediaStreamSource:()=>({connect(){},disconnect(){}}),
    decodeAudioData:async data=>data,
    createBufferSource:()=>({connect(){},start(){announcement=this.buffer},stop(){announcement=null;state.cancels++}})}
  const env={
    window:{speechSynthesis:{getVoices:()=>VOCI_WINDOWS,speak:s=>locali.push(s),cancel(){}}},
    SpeechSynthesisUtterance:class{constructor(text){this.text=text}},
    setTimeout:(f,n)=>{timers.set(n,f);return n},clearTimeout:n=>timers.delete(n),AbortController,
    android:true,serverAudio:true,portal:null,account:{user:{username:'test'}},conversation:'prima',
    document:{querySelector:()=>null,hidden:false},location:{pathname:'/fascicoli/A'},send:{},status,reply,
    input:{},citation:{},transcript:{},correct:{},moduleReady:true,timer:null,lastVoice:null,
    navigator:{mediaDevices:{getUserMedia:async()=>{
      state.captures++
      return ritardo?new Promise(resolve=>{grant=()=>resolve(stream)}):stream
    }}},
    audioContext:()=>ctx,
    AudioWorkletNode:class {constructor(){this.port=port}connect(){}disconnect(){}},
    begin:()=>turn.signal,proposed:()=>'',suggerimento:()=>'',stop:()=>turn.abort(),
    wav:frames=>frames.map(x=>x[0]),audioRequest:async(data,type,signal)=>{
      if(type==='text/plain'){
        tts.push({data,signal})
        return {arrayBuffer:async()=>data}
      }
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
  return {status,reply,spoken,sent,heard,played,state,turn,timers,pending,flush,context:api.context,bodies,tts,locali,
    announcement:()=>announcement,
    follow:()=>api.ask(heard[0],false),
    wait:()=>timers.get(1300)?.(),finish:()=>finish(),grant:()=>grant?.(),
    startSound:async()=>{await flush();if(announcement) spoken.push(announcement)},
    feed(n,level=0){for(let i=0;i<n;i++)port.onmessage?.({data:[level]})}}
}

test('Android simulato, rettifica mentre Lex annuncia la verifica',async()=>{
  const t=await attesaVocale()
  t.wait()
  await t.startSound()
  assert.equal(t.spoken.length,1)
  assert.deepEqual(t.tts.map(r=>r.data),t.spoken)
  assert.deepEqual(t.locali,[])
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
    await t.startSound()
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
    // La frase d'attesa del server, chiesta ma non ancora partita, resta muta e la richiesta è annullata.
    assert.ok(!t.announcement())
    assert.equal(t.tts.length,1)
    assert.ok(t.tts[0].signal.aborted)
    assert.deepEqual(t.locali,[])
    assert.equal(t.sent.length+t.played.length,0)
    assert.equal(t.context(),'prima')
  }
})

test('Chiusura mentre suona la frase d’attesa del server: la voce si ferma subito',async()=>{
  const t=await attesaVocale()
  t.wait()
  await t.startSound()
  assert.equal(t.spoken.length,1)
  t.turn.abort()
  t.finish()
  await t.pending
  await t.flush()
  assert.ok(!t.announcement())
  assert.equal(t.state.cancels,1)
  assert.equal(t.state.releases,1)
  assert.equal(t.played.length,0)
  assert.deepEqual(t.locali,[])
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

// Risposta e saluto: con la voce del server si usa sempre quella, anche con Cosimo ed Elsa sul dispositivo;
// se il server non risponde, la risposta prosegue con la voce femminile del dispositivo.
async function letturaRisposta({serverGuasto=false,serverAudio=true}={}){
  const richieste=[], suonate=[], locali=[], fermate=[], finite=[], status={}
  const ctx={state:'running',decodeAudioData:async data=>data,createBufferSource:()=>({
    connect(){},start(){suonate.push(this.buffer)},stop(){}})}
  const sorgente=code.slice(code.indexOf('function speechChunk'),code.indexOf('const checkVoice ='))+
    code.slice(code.indexOf('function voceDispositivo'),code.indexOf('async function waitingVoice'))+
    code.slice(code.indexOf('function leggiRisposta'),code.indexOf('async function saluta'))+
    '\n;({leggiRisposta})'
  const {leggiRisposta}=runInNewContext(sorgente,{serverAudio,audioContext:()=>ctx,status,timer:null,
    reply:{textContent:'Domani alle 9 c’è l’udienza.'},parlato:()=>'Domani alle 9 c’è l’udienza.',voceGiuridica:x=>x,
    setTimeout:(f,n)=>{if(n===250) f();return n},clearTimeout(){},stop:m=>fermate.push(m),
    audioRequest:async(body,type)=>{
      richieste.push(type)
      if(serverGuasto) throw Error('Servizio vocale temporaneamente non disponibile. Riprova.')
      return {arrayBuffer:async()=>body}
    },
    window:{speechSynthesis:{getVoices:()=>VOCI_WINDOWS,speak:s=>{locali.push(s);s.onend()},cancel(){}}},
    SpeechSynthesisUtterance:class{constructor(t){this.text=t}}})
  const signal=new AbortController().signal
  await leggiRisposta(signal,()=>finite.push(1))
  await flushAll()
  return {richieste,suonate,locali,fermate,finite}
}

test('Risposta con la voce del server anche se il dispositivo ha voci italiane maschili e femminili',async()=>{
  const r=await letturaRisposta()
  assert.deepEqual(r.richieste,['text/plain'])
  assert.deepEqual(r.suonate,['Domani alle 9 c’è l’udienza.'])
  assert.deepEqual(r.locali,[])
  assert.deepEqual(r.fermate,[])
})

for(const [caso,opzioni] of [['server che non risponde',{serverGuasto:true}],['server non configurato',{serverAudio:false}]]){
  test('Risposta di ripiego ('+caso+') con la voce femminile del dispositivo',async()=>{
    const r=await letturaRisposta(opzioni)
    assert.equal(r.suonate.length,0)
    assert.equal(r.locali.length,1)
    assert.match(r.locali[0].voice.name,/Elsa/)
    assert.equal(r.locali[0].text,'Domani alle 9 c’è l’udienza.')
    assert.deepEqual(r.finite,[1])
    assert.deepEqual(r.fermate,[])
  })
}
