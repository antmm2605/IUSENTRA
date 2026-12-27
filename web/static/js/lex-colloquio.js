// Audio elaborato sul dispositivo o dal servizio privato IUSENTRA.
const root = document.getElementById('lex-colloquio')
const portal = document.getElementById('portale-token-react-root')
const account = JSON.parse(document.getElementById('iusentra-react-bootstrap')?.textContent || '{}')
const dialog = root.querySelector('dialog')
const voice = root.querySelector('[data-voce]')
const status = root.querySelector('[role=status]')
const reply = root.querySelector('[data-risposta]')
const input = root.querySelector('input')
const scope = root.querySelector('[data-ambito]')
let active, last, timer
let conversation = ''
const transcript = root.querySelector('[data-domanda]')
const citation = root.querySelector('[data-fonte]')

function topics(permissions = []) {
  const result = []
  if (permissions.includes('agenda.leggi')) result.push('udienze','appuntamenti')
  if (permissions.includes('scadenziario.leggi')) result.push('scadenze')
  if (permissions.includes('clienti.leggi')) result.push('clienti')
  if (permissions.includes('fascicoli.leggi')) result.push('fascicoli')
  if (permissions.includes('messaggi.leggi')) result.push('PEC')
  return result
}

async function summary(signal) {
  const url = '/api/v1/pubblico/portale/' + encodeURIComponent(portal.dataset.token)
  const response = await fetch(url,{signal, credentials:'same-origin', cache:'no-store', redirect:'error',
    headers:{Accept:'application/json'}})
  if (!response.ok) throw Error()
  const data = await response.json()
  if (data.ok !== true) throw Error()
  const result = {}
  if (data.sezione !== 'home') throw Error()
  const p = data.permessi
  if (p.vedi_fascicoli === true) result.fascicoli = data.fascicoli.map(i=>[i.titolo,i.stato].join(' '))
  if (p.vedi_scadenze === true) result.scadenze = data.scadenze.map(i=>[i.data,i.titolo].join(' '))
  if (p.vedi_appuntamenti === true) result.appuntamenti = data.appuntamenti.map(i=>
    [i.giorno,i.mese,i.ora,i.titolo].join(' '))
  if (!Object.keys(result).length) throw Error()
  return result
}

function describe(keys) {
  scope.textContent = (portal ? 'Nel tuo portale' : 'Consulta lo studio') + ': ' + keys.join(', ') + '.'
  root.hidden = !keys.length
}

function answer(raw, data) {
  const q = raw.trim().toLocaleLowerCase('it-IT').replace(/[.!?]+$/, '').trim().replace(/\s+/gu, ' ')
  const keys = Object.keys(data)
  const next = last?.more && q === 'continua'
  // Only accept an explicit request for one displayed category, not any
  // sentence that happens to contain its name. For example, PEC delivery
  // and a future hearing are not answered by today's rows.
  const aliases = {udienze:'udienz[ae]', appuntamenti:'appuntament[oi]',
    scadenze:'scadenz[ae]', fascicoli:'fascicol[oi]'}
  const topic = next ? last.topic : keys.find(key => aliases[key] && new RegExp(
    '^(?:(?:quali?|che|mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|dimmi) )?(?:(?:il|i|la|le|gli) )?' +
    aliases[key] + (portal ? '(?: (?:ho|ci sono))?$' : '(?: (?:ho|ci sono|di oggi|oggi|ho oggi|ci sono oggi))?$'),
    'u').test(q))
  const offset = next ? last.offset + 3 : 0
  last = null
  if (!topic || !keys.includes(topic)) return 'Posso solo leggere il riepilogo disponibile. Chiedimi di ' + keys.join(', ') + '.'
  const rows = data[topic]
  const more = rows.length > offset + 3
  last = {topic,offset,more}
  const text = rows.slice(offset,offset+3).join('. ') || 'Nessuna voce nel riepilogo disponibile'
  return topic + ' nel riepilogo: ' + text + (more ? '. Dica “continua” per le altre voci.' : '.')
}

const send = root.querySelector('[data-invia]')
const android = /Android/i.test(navigator.userAgent)
const serverAudio = root.dataset.serverAudio === 'enabled'
let context, moduleReady
function audioContext() {
  if (!context || context.state === 'closed') {
    context = new AudioContext({sampleRate:16000})
    moduleReady = null
  }
  if (context.state === 'suspended') context.resume().catch(()=>{})
  return context
}

async function audioRequest(body,type,signal) {
  const url = portal ? '/api/v1/pubblico/portale/' + encodeURIComponent(portal.dataset.token) + '/lex-audio'
    : '/api/dashboard/lex-audio'
  const response = await fetch(url,{
    method:'POST', credentials:'same-origin', cache:'no-store', redirect:'error', signal, body,
    headers:{'Content-Type':type, 'X-CSRF-Token':document.querySelector('meta[name="csrf-token"]')?.content || ''}
  })
  if (!response.ok) throw new Error([401,403,410].includes(response.status)
    ? 'Accesso scaduto o permessi modificati. Riapri la pagina.'
    : 'Servizio vocale temporaneamente non disponibile. Riprova.')
  return response
}

function wav(frames) {
  const length = frames.reduce((n,f)=>n+f.length,0) * 2
  const buffer = new ArrayBuffer(44 + length)
  const view = new DataView(buffer)
  const label = (offset,text)=>[...text].forEach((ch,i)=>view.setUint8(offset+i,ch.charCodeAt(0)))
  label(0,'RIFF')
  label(8,'WAVEfmt ')
  label(36,'data')
  for (const [pos,value] of [[4,length+36],[16,16],[24,16000],[28,32000],[40,length]]) view.setUint32(pos,value,true)
  for (const [pos,value] of [[20,1],[22,1],[32,2],[34,16]]) view.setUint16(pos,value,true)
  let pos = 44
  for (const frame of frames) for (const sample of frame) {
    view.setInt16(pos, Math.max(-1,Math.min(1,sample))*32767,true)
    pos += 2
  }
  return buffer
}

// Apprendimento limitato alle rettifiche confermate durante il colloquio.
const correct = root.querySelector('[data-correggi]')
const progress = root.querySelector('[data-turni]')
const learned = new Map()
const vocabulary = new Set(('udienze udienza scadenze scadenza fascicolo fascicoli decreto decreti ordinanza ordinanze sentenza sentenze verbale verbali ricorso memoria memorie dispositivo giudice giudiziario cancelleria notifica notifiche relata relate conformità attestazione termine termini perentorio perentori deposito depositi trattazione scritte conclusioni procura ricevuta ricevute consegna').split(' '))
let lastVoice, editing, completed = 0

function remember(original, fixed) {
  const tokens = s=>s.toLocaleLowerCase('it-IT').match(/[\p{L}\p{N}]+/gu) || []
  const a = tokens(original), b = tokens(fixed)
  if (a.length !== b.length || learned.size >= 24) return
  const changes = a.map((v,i)=>v===b[i] ? -1 : i).filter(i=>i>=0)
  if (changes.length !== 1) return
  const i = changes[0], from = a[i], to = b[i]
  if (!vocabulary.has(to) || vocabulary.has(from) || !/^[a-zàèéìòù]{5,22}$/u.test(from)) return
  // Una sola differenza ortografica. Mai apprendere numeri, nomi come destinazioni o frasi.
  const [shorter,longer] = from.length <= to.length ? [from,to] : [to,from]
  let j = 0
  while (j < shorter.length && shorter[j] === longer[j]) j++
  if (longer.length - shorter.length > 1 ||
      shorter.slice(j + Number(shorter.length === longer.length)) !== longer.slice(j+1)) return
  learned.set(from,to)
}

function proposed(raw) {
  const text = raw.replace(/[\p{L}\p{N}]+/gu,w=>learned.get(w.toLocaleLowerCase('it-IT')) || w)
  return text === raw ? '' : text
}

correct.onclick = ()=>{
  if (!lastVoice) return
  stop('Correggi la trascrizione e premi Chiedi. Riparto dal contesto precedente.')
  editing = lastVoice
  input.value = editing.raw
  correct.hidden = true
  input.focus()
}

// Parole che chiudono la chiamata: «termina», «chiudi la chiamata», «riaggancia», anche con «grazie» o «Lex».
const FINE_CHIAMATA = /^(?:ok[, ]+|va bene[, ]+|grazie[, ]+)?(?:stop|basta(?: cos[iì])?|termina|chiudi|riaggancia|fine)(?: pure)?(?: (?:la |il )?(?:chiamata|telefonata|colloquio))?(?:[, ]+(?:grazie|lex))*[.!?]?$/i

function played(microphoneTurn, pauseVoice, resume = listen) {
  if (microphoneTurn) completed++
  progress.textContent = 'Risposte vocali riprodotte dopo una domanda al microfono: '+completed+
    '. Correzioni apprese in questo colloquio: '+learned.size+'.'
  if (pauseVoice) return stop('Ascolto in pausa. Può scrivere o avviare di nuovo la voce.')
  return resume()
}

function recognized(q,signal) {
  if (signal.aborted) return
  if (!q) return stop('Non ho capito. Avvia la voce e ripeti la domanda.')
  if (FINE_CHIAMATA.test(q.trim())) return close()
  editing = null
  if (!portal) {
    lastVoice = {raw:q, context:conversation, interrupted:interruptedQuestion}
    correct.hidden = false
  }
  ask(q,true)
}

let echoVerified = false
// Domande di fila arrivate con l'audio del dispositivo a scatti (telefonata del 27/12/2026: di ogni frase restava una parola).
let scatti = 0
let interruptedQuestion = ''
async function capture(signal, overlap) {
  let stream, source, tap, finished = false
  const frames = []
  let listening = !overlap, waiting = 0, recent = [], consecutive = 0, sawPlayback = false
  let interrupted = false
  let voiced = 0, quiet = 0, sopra = 0, muti = 0, ultimi = []
  let blocchi = 0, inizio = 0
  // Ogni blocco dura 40 ms: se ne arrivano molti meno del tempo trascorso, il computer sta perdendo l'audio.
  const aScatti = ()=>Date.now()-inizio > 2000 && blocchi*40 < (Date.now()-inizio)*0.7
  function ready() {
    if (!listening && !interrupted && sopra >= 3) {
      // Chi risponde sulle ultime parole di Lex sta già parlando: l'inizio della frase non si perde.
      frames.push(...recent)
      voiced = sopra
      quiet = muti
    }
    recent = []
    listening = true
    inizio = Date.now()
    if (!finished && !signal.aborted) {
      send.hidden = false
      send.onclick = submit
      status.textContent = scatti ? 'L’audio va a scatti: non ho sentito bene. Ripeta la domanda.'
        : 'In ascolto. Parla, poi fai una pausa o premi “Invia ora”.'
    }
  }
  function release() {
    if (finished) return
    finished = true
    if (tap) {
      tap.port.onmessage = null
      tap.disconnect()
      tap.port.close()
    }
    source?.disconnect()
    stream?.getTracks().forEach(t=>t.stop())
    send.hidden = true
    send.onclick = null
  }
  signal.addEventListener('abort',release,{once:true})
  async function submit() {
    if (finished || signal.aborted || !listening) return
    release()
    if (aScatti()) {
      if (++scatti >= 3) { scatti = 0; return stop('L’audio di questo dispositivo va a scatti. Chiuda i programmi pesanti e riprovi, oppure scriva la domanda.') }
      return listen()
    }
    scatti = 0
    if (frames.length < 5) return stop('Domanda troppo breve. Riprova.')
    status.textContent = 'Trascrivo la domanda…'
    try {
      const response = await audioRequest(wav(frames),'audio/wav',signal)
      recognized((await response.json()).text?.trim(),signal)
    } catch (e) {
      if (!signal.aborted) stop(e.message)
    }
  }
  try {
    if (!overlap) status.textContent = 'Attendo il microfono…'
    const ctx = audioContext()
    if (!navigator.mediaDevices?.getUserMedia || !ctx.audioWorklet || ctx.sampleRate !== 16000) throw Error()
    stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}})
    if (signal.aborted) return stream.getTracks().forEach(t=>t.stop())
    echoVerified = stream.getTracks()[0]?.getSettings?.().echoCancellation === true
    if (overlap && !echoVerified) {
      release()
      return null // Non ascoltare sopra l'altoparlante senza cancellazione eco verificabile.
    }
    if (!moduleReady) moduleReady = ctx.audioWorklet.addModule('/static/js/lex-microfono.js?v=1')
    await moduleReady
    if (signal.aborted) return
    source = ctx.createMediaStreamSource(stream)
    tap = new AudioWorkletNode(ctx,'lex-microfono')
    let fondo = 0, taratura = 0
    tap.port.onmessage = ({data})=>{
      if (finished || signal.aborted) return
      const energy = data.reduce((sum,v)=>sum+v*v,0)/data.length
      // Soglia della voce adattata al rumore della stanza (traffico, ventola, tribunale): con una soglia
      // fissa il rumore di fondo sembrava parlato e Lex aspettava molti secondi prima di rispondere.
      // Il fondo segue subito i minimi e sale piano: il parlato ha pause tra le sillabe, il rumore no.
      if (listening) {
        blocchi++
        if (taratura < 8) { fondo = taratura++ ? Math.min(fondo, energy) : energy }
        else fondo = energy < fondo ? energy : fondo*0.99 + energy*0.01
      }
      // Il tetto evita che una voce bassa e uniforme venga scambiata per fondo.
      const voce = Math.min(0.0008, Math.max(0.000144, fondo*3.5))
      if (!listening) {
        const playing = overlap.playing()
        if (playing) sawPlayback = true
        if (!sawPlayback) return
        // Disattiva l'interruzione tra due frammenti, ma conserva il breve
        // pre-roll: una correzione può cominciare proprio tra i frammenti.
        // Finché chi parla non tace per quattro decimi di secondo si conserva la frase intera, al più tre secondi.
        recent.push(data)
        consecutive = energy > 0.0009 ? consecutive + 1 : 0
        if (consecutive) { sopra++; muti = 0 }
        else if (++muti >= 10) sopra = 0
        while (recent.length > (sopra >= 3 ? 75 : 10)) recent.shift()
        // Le frasi brevi hanno sillabe staccate («Grazie Lex, a dopo»: cinque blocchi, una pausa, cinque blocchi):
        // vale come voce anche un tratto di quattro decimi di secondo quasi tutto pieno.
        ultimi = [...ultimi, consecutive > 0].slice(-10)
        const fitto = ultimi.filter(Boolean).length >= 7
        overlap.pending?.(consecutive)
        // La soglia è prudenziale, non una garanzia contro l'eco acustica.
        if (playing && (consecutive >= 6 || fitto)) {
          frames.push(...recent)
          recent = []
          voiced = Math.max(consecutive, sopra)
          interrupted = true
          overlap.interrupt()
          ready()
        }
        return
      }
      // Ogni blocco dura 40 ms. Il silenzio iniziale non consuma il
      // limite audio. Conserva l'attacco anche per risposte come “sì”.
      if (voiced < 3) {
        // Quaranta secondi: chi legge la risposta o pensa alla domanda non deve toccare lo schermo per riprendere
        // (prova a voce del 27/12/2026: dopo quattordici secondi la chiamata smetteva di ascoltare).
        if (++waiting > 1000 && (!voiced || waiting > 1010)) return stop('Non ho sentito la domanda. Riprova.')
        if (frames.length >= 10) frames.shift()
        if (energy > voce) { voiced++; quiet=0 }
        else if (++quiet >= 3) voiced = 0
        frames.push(data)
        return
      }
      frames.push(data)
      if (energy > voce) { voiced++; quiet=0 } else quiet++
      // Fine del turno come in una telefonata: dopo una risposta breve («sì», «domani») basta una pausa di
      // 0,7 secondi; una domanda articolata può contenere una pausa di un secondo prima di RG e anno, quindi
      // si attende poco più di un secondo; una rettifica che interrompe Lex per dettare il numero di ruolo può fermarsi fino a 1,4 secondi.
      const endPause = interrupted && voiced >= 12 ? 36 : voiced >= 35 ? 27 : 18
      if (quiet >= endPause || frames.length >= 350) {
        // Lascia 200 ms di coda senza mandare tutto il silenzio al server.
        frames.length -= Math.max(0, quiet - 5)
        void submit()
      }
    }
    source.connect(tap)
    tap.connect(ctx.destination)
    if (!overlap) ready()
    return {ready}
  } catch (e) {
    if (signal.aborted) return null
    moduleReady = null
    release()
    if (overlap) return null
    stop(e.name === 'NotAllowedError' ? 'Microfono negato. Consenti il microfono nelle impostazioni del sito e riprova.'
      : 'Microfono non disponibile. Verifica che sia libero e riprova.')
  }
}

// Sigle, fonti, organi e latino vengono dal dizionario dichiarato sul server (lex/voce_giuridica/dizionario.json),
// esportato per il browser in lex-tts/dizionario-giuridico.js: qui non c'è nessun elenco scritto a parte.
// Con la voce del server i numeri li dice per intero il server (lex.voce_giuridica.pronuncia), che è idempotente.
function voceGiuridica(text) {
  const pulito = String(text ?? '').replace(/\s+/g,' ').trim()
  const lettore = globalThis.IusentraLegalSpeechNormalizer
  return lettore?.expandLegalAbbreviations ? lettore.expandLegalAbbreviations(pulito) : pulito
}

// Porzioni di lettura: si taglia a fine frase; se la frase è più lunga di una porzione, alla pausa più forte
// che c'è (punto e virgola o due punti, poi virgola) e solo in mancanza allo spazio. Mai dentro una parola.
function speechChunk(remaining, first) {
  const characters = [...remaining]
  const massimo = 300
  const pausa = (segni,da,a)=>{
    for (let i=Math.min(a,characters.length-2); i>=da; i--)
      if (segni.includes(characters[i]) && characters[i+1]===' ') return i+1
    return -1
  }
  let end = characters.length
  if (first && characters.length > 155) {
    // Avvia la voce alla prima pausa naturale, senza spezzare numeri o sigle.
    const prima = characters.findIndex((c,i)=>i>=60 && i<180 && '.?!;'.includes(c) && characters[i+1]===' ')
    if (prima >= 0) end = prima+1
  }
  if (end > massimo) {
    end = pausa('.?!',100,massimo-1)
    if (end < 0) end = pausa(';:',120,massimo-1)
    if (end < 0) end = pausa(',',150,massimo-1)
    if (end < 0) {
      const spazio = characters.slice(0,massimo).lastIndexOf(' ')
      end = spazio > 150 ? spazio : massimo
    }
  }
  return [characters.slice(0,end).join('').trim(),characters.slice(end).join('').trim()]
}

async function prepareSpeech(ctx,remaining,signal,first) {
  const [text,rest] = speechChunk(remaining,first)
  const response = await audioRequest(text,'text/plain',signal)
  const audio = await ctx.decodeAudioData(await response.arrayBuffer())
  return {audio,rest}
}

// Il telefono (altoparlante, auricolare Bluetooth, passaggio al microfono) impiega qualche decimo di secondo
// per aprire l'uscita audio: senza un attacco di silenzio la prima frase della risposta andava persa.
function conAttacco(ctx, audio, secondi = 0.45) {
  if (!ctx.createBuffer || !audio?.getChannelData) return audio
  const vuoti = Math.round(secondi * audio.sampleRate)
  const buffer = ctx.createBuffer(audio.numberOfChannels, audio.length + vuoti, audio.sampleRate)
  for (let canale = 0; canale < audio.numberOfChannels; canale++)
    buffer.getChannelData(canale).set(audio.getChannelData(canale), vuoti)
  return buffer
}

// `riserva(testo)` è la voce del dispositivo, usata solo se il server non risponde: legge il testo non ancora
// detto e restituisce false quando sul dispositivo non c'è una voce italiana.
async function readOnServer(signal, remaining = voceGiuridica(reply.textContent), done, onPlaying = ()=>{}, prepared=null, avvio=true, riserva=null) {
  if (!serverAudio) return stop('Voce italiana locale non disponibile. Leggi la risposta.')
  try {
    const ctx = audioContext()
    clearTimeout(timer)
    timer = setTimeout(()=>stop('Lettura interrotta. Tocca Ascolta risposta per riprovare.'),90000)
    status.textContent = 'Preparo la voce…'
    const {audio,rest} = await (prepared || prepareSpeech(ctx,remaining,signal,true))
    if (signal.aborted) return
    if (ctx.state === 'suspended') await ctx.resume().catch(()=>{})
    if (ctx.state !== 'running') return stop('Tocca Avvia voce per riattivare l’audio.')
    const player = ctx.createBufferSource()
    player.buffer = avvio ? conAttacco(ctx,audio) : audio
    player.connect(ctx.destination)
    let next = null
    const cancel = ()=>player.stop()
    signal.addEventListener('abort',cancel,{once:true})
    player.onended = ()=>{
      signal.removeEventListener('abort',cancel)
      onPlaying(false)
      if (signal.aborted) return
      if (rest) void readOnServer(signal,rest,done,onPlaying,next,false,riserva)
      else void done()
    }
    status.textContent = 'Lex sta parlando…'
    player.start()
    onPlaying(true)
    if (rest && !signal.aborted) {
      // Una sola porzione in anticipo, annullata con la risposta in corso.
      next = prepareSpeech(ctx,rest,signal,false).catch(()=>null)
    }
  } catch {
    if (!signal.aborted && !riserva?.(remaining)) stop('Lettura vocale non disponibile. Puoi leggere la risposta.')
  }
}

const checkVoice = root.querySelector('[data-prova-voce]')
const replay = root.querySelector('[data-rileggi]')
const report = root.querySelector('[data-verifica]')
checkVoice.hidden = portal || !serverAudio
replay.hidden = !serverAudio
replay.onclick = ()=>{
  if (active || !reply.textContent) return
  const signal = begin('Preparo la lettura…')
  const fine = ()=>stop('Lettura completata.')
  void readOnServer(signal,voceGiuridica(parlato()),fine,undefined,null,true,testo=>leggiInLocale(signal,testo,fine))
}

// Diagnostica esplicita, senza aprire il microfono o modificare la conversazione.
checkVoice.onclick = async ()=>{
  if (active || portal || !serverAudio) return
  const signal = begin('Verifico la voce di IUSENTRA…')
  report.textContent = ''
  try {
    const ctx = audioContext()
    const question = 'Come puoi aiutarmi?'
    const response = await audioRequest(question,'text/plain',signal)
    const decoded = await ctx.decodeAudioData(await response.arrayBuffer())
    if (signal.aborted) return
    const samples = decoded.getChannelData(0)
    if (decoded.sampleRate !== 16000 || decoded.duration > 13 || !samples.some(v=>Math.abs(v)>0.01)) throw Error()
    const frames = [new Float32Array(6400),samples,new Float32Array(9600)]
    const result = await audioRequest(wav(frames),'audio/wav',signal)
    const heard = (await result.json()).text || ''
    if (signal.aborted) return
    report.textContent = 'Voce sintetica riconosciuta come «'+heard+'». '
    if (heard.toLowerCase().replace(/[^a-z]/g,'') !== 'comepuoiaiutarmi') return stop('Trascrizione diversa dalla domanda. Riprova.')
    const answer = await fetch('/api/dashboard/lex-colloquio',{
      method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',signal,
      headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf-token"]')?.content || ''},
      body: JSON.stringify({question:heard,context:'',opened:'',username:account.user.username,tenant:account.tenant?.slug || ''})
    })
    if (!answer.ok) throw Error()
    const data = await answer.json()
    if (signal.aborted) return
    if (!data.ok || !data.text?.includes('PEC') || !data.text.includes('agenda')) throw Error()
    report.textContent += 'Risposta ricevuta. '
    await readOnServer(signal,data.text,()=>{
      report.textContent += 'Riproduzione completata. Per provare il microfono usa Avvia voce.'
      stop()
    })
  } catch {
    if (!signal.aborted) stop('Verifica vocale incompleta. Controlla la connessione e riprova.')
  }
}

function stop(message='') {
  clearTimeout(timer)
  active?.abort()
  active = null
  if (context) { context.close().catch(()=>{}); context = moduleReady = null }
  replay.disabled = !reply.textContent
  voice.textContent = 'Avvia voce'
  status.textContent = message
}

function close() {
  stop()
  last = null
  report.textContent = ''
  replay.disabled = true
  reply.textContent = input.value = ''
  fraseParlata = ''
  conversation = transcript.textContent = citation.textContent = ''
  learned.clear()
  echoVerified = false
  interruptedQuestion = ''
  lastVoice = editing = null
  completed = 0
  progress.textContent = ''
  correct.hidden = true
  dialog.close()
}

function begin(message) {
  clearTimeout(timer)
  active?.abort()
  status.textContent = message
  replay.disabled = true
  active = new AbortController()
  voice.textContent = 'Interrompi'
  timer = setTimeout(()=>stop('Tempo scaduto. Puoi riprovare.'),60000)
  return active.signal
}

function waitingForAnswer(raw, spoken, signal, onWait) {
  const wait = new AbortController()
  const cancel = ()=>wait.abort()
  signal.addEventListener('abort',cancel,{once:true})
  const message = /\b(?:contribut\w*|calcol\w*|compens\w*|onorar\w*|preventiv\w*|interessi|quanto costa|quanto si paga)\b/i.test(raw) ? 'Un attimo, faccio il calcolo.'
    : /\b(?:articolo|art|norma|codice)\b/i.test(raw) ? 'Un attimo, controllo il riferimento normativo.'
    : /\b(?:giudice|dispositivo|ordinanza|verbale|provvedimento|documento|sentenza|decreto)\b/i.test(raw) ? 'Un momento, controllo il passaggio nell’atto.'
    : /\b(?:termine|termini|scadenze|scadenza|deposito)\b/i.test(raw) ? 'Mi dia un momento per controllare le date.'
    : /\b(?:fascicolo|pratica|causa|rg)\b/i.test(raw) ? 'Un attimo, avvocato, consulto la pratica.'
    : /\b(?:udienze?|udienza|agenda|appuntamenti|riunioni)\b/i.test(raw) ? 'Un momento, controllo l’agenda.'
    : /\bpec\b/i.test(raw) ? 'Un attimo, verifico la posta certificata.'
    : 'Un momento, avvocato, sto controllando.'
  const show = setTimeout(()=>{
    if (wait.signal.aborted) return
    onWait?.()
    status.textContent = message
    if (spoken) void waitingVoice(message,wait.signal).catch(()=>{})
  },1300)
  const longer = setTimeout(()=>{
    status.textContent = 'La verifica richiede ancora qualche secondo. Può interromperla in qualsiasi momento.'
  },8500)
  wait.signal.addEventListener('abort',()=>{
    clearTimeout(show)
    clearTimeout(longer)
    signal.removeEventListener('abort',cancel)
  },{once:true})
  return cancel
}

// Voce italiana del dispositivo, solo di riserva: prima le voci femminili note (Windows: Elsa, Isabella;
// Apple: Alice, Federica, Paola), poi una voce non riconosciuta come maschile (Cosimo, Diego, Luca…), infine
// qualunque voce italiana locale.
function voceDispositivo(synth) {
  const italiane = (synth?.getVoices() || []).filter(v=>v.localService && /^it(-|$)/i.test(v.lang))
  return italiane.find(v=>/\b(?:elsa|isabella|paola|alice|federica|emma|female|donna)\b/i.test(v.name))
    || italiane.find(v=>!/\b(?:cosimo|diego|luca|giuseppe|benigno|gianni|calimero|lorenzo|male|uomo)\b/i.test(v.name))
    || italiane[0]
}

// Frase d'attesa con la stessa voce della risposta: quella del server; il dispositivo solo se il server non risponde.
async function waitingVoice(message,signal) {
  if (serverAudio) {
    try {
      const ctx = audioContext()
      const response = await audioRequest(message,'text/plain',signal)
      const audio = await ctx.decodeAudioData(await response.arrayBuffer())
      if (signal.aborted || ctx.state !== 'running') return
      const player = ctx.createBufferSource()
      player.buffer = audio
      player.connect(ctx.destination)
      signal.addEventListener('abort',()=>player.stop(),{once:true})
      player.start()
      return
    } catch {
      if (signal.aborted) return
    }
  }
  const synth = window.speechSynthesis
  const local = voceDispositivo(synth)
  if (!local) return
  const speech = new SpeechSynthesisUtterance(message)
  speech.rate = 0.94 // un poco più lento del normale, come la voce del server (scelta dell'avvocato, 19/12/2026)
  speech.voice = local
  speech.lang = local.lang
  const cancel = ()=>synth.cancel()
  speech.onend = speech.onerror = ()=>signal.removeEventListener('abort',cancel)
  signal.addEventListener('abort',cancel,{once:true})
  synth.speak(speech)
}

// Testo da dire a voce: la versione parlata del server (date «oggi», frasi da telefonata), altrimenti quello scritto.
let fraseParlata = ''
function parlato() { return fraseParlata || reply.textContent }

function speakWithInterrupt(signal, onInterrupt) {
  const playback = new AbortController()
  const microphone = new AbortController()
  let mic = null, playing = false, pending = 0
  const stopPlayback = ()=>playback.abort()
  const listenTimeout = ()=>{
    clearTimeout(timer)
    timer = setTimeout(()=>stop('Tempo scaduto. Puoi riprovare.'),60000)
  }
  signal.addEventListener('abort',()=>{
    stopPlayback()
    microphone.abort()
  },{once:true})
  // Microphone permissions must never stall playback; late streams are released by capture().
  const microfono = capture(microphone.signal,{
    playing:()=>playing && !playback.signal.aborted,
    pending:n=>{pending=n},
    interrupt:()=>{
      onInterrupt()
      stopPlayback()
      listenTimeout()
    },
  })
  const micAperto = microfono.then(value=>{mic=value})
  const resume = ()=>{
    if (!mic) return listen()
    listenTimeout()
    mic.ready()
  }
  const done = ()=>played(true,false,resume)
  return {
    signal:playback.signal,
    onWait:()=>{playing=true},
    release:()=>microphone.abort(),
    async settle() {
      // Se è già iniziata una parola, lascia arrivare i sei blocchi da 40 ms
      // prima di sostituire il contesto. Una risposta rapida non attende.
      if (playing && pending && !playback.signal.aborted)
        await new Promise(resolve=>setTimeout(resolve,260))
    },
    // Il microfono per le interruzioni cambia l'instradamento audio del telefono: la voce parte
    // dopo che si è aperto (al più 800 ms), così il cambio non copre l'inizio della risposta.
    speak:async ()=>{
      await Promise.race([micAperto.catch(()=>{}), new Promise(resolve=>setTimeout(resolve,800))])
      return readOnServer(playback.signal,voceGiuridica(parlato()),done,value=>{playing=value},null,true,
        testo=>leggiInLocale(playback.signal,testo,done))
    },
  }
}

function openedCase() {
  const path = location.pathname.match(/^\/fascicoli\/([^/?#]+)/)
  if (path) return path[1]
  if (!/^\/agenda(?:\/|$)/.test(location.pathname)) return ''
  const link = document.querySelector(
    '.iu-ag-focus__actions a[href^="/fascicoli/"], .iu-ruolo-scheda__piede a[href^="/fascicoli/"]'
  )
  return link?.getAttribute('href')?.match(/^\/fascicoli\/([^/?#]+)/)?.[1] || ''
}

async function ask(raw,spoken,confirmed=false) {
  const suggestion = confirmed ? '' : (spoken && proposed(raw)) || suggerimento(raw)
  if (suggestion) {
    stop('Verifica la domanda proposta e premi Chiedi per confermare.')
    transcript.textContent = 'Tu: ' + raw
    reply.textContent = citation.textContent = ''
    if (spoken && lastVoice) editing = lastVoice
    input.value = suggestion
    input.focus()
    return
  }
  if (!spoken || confirmed) {
    lastVoice = null
    correct.hidden = true
  }
  const signal = begin('Verifico i permessi…')
  let awaitingAnswer = true
  const interrupt = ()=>{
    // Prima della risposta non abbiamo ancora il nuovo contesto firmato.
    if (!awaitingAnswer) return
    conversation = ''
    interruptedQuestion = raw
    lastVoice = null
    correct.hidden = true
  }
  // Interruzione mentre Lex parla, sul telefono e sul computer: basta che il browser confermi la cancellazione
  // dell'eco (prova con audio vero del 24/12/2026; prima valeva solo su Android).
  const turn = spoken && !portal && serverAudio && echoVerified && !confirmed
    && navigator.mediaDevices?.getUserMedia && !document.hidden ? speakWithInterrupt(signal,interrupt) : null
  // L'interruzione annulla richiesta e voce, ma il microfono resta attivo
  // per completare la correzione. Chiudere il dialogo annulla tutto.
  const request = turn?.signal || signal
  const finishWaiting = portal ? ()=>{} : waitingForAnswer(raw,spoken,request,turn?.onWait)
  reply.textContent = input.value = ''
  fraseParlata = ''
  transcript.textContent = 'Tu: ' + raw
  citation.textContent = ''
  let pauseVoice = false
  try {
    if (portal) {
      const data = await summary(signal)
      if (signal.aborted) return
      describe(Object.keys(data))
      reply.textContent = answer(raw,data)
      citation.textContent = 'Fonte: portale cliente'
    } else {
      const opened = interruptedQuestion ? '' : openedCase()
      const response = await fetch('/api/dashboard/lex-colloquio',{
        method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',signal:request,
        headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf-token"]')?.content || ''},
        body: JSON.stringify({question:raw,context:conversation,opened,interrupted:interruptedQuestion,
          username:account.user.username,tenant:account.tenant?.slug || ''})
      })
      if (!response.ok) throw Error()
      const result = await response.json()
      await turn?.settle()
      if (request.aborted) return
      if (!result.ok || !result.text) throw Error()
      awaitingAnswer = false
      interruptedQuestion = ''
      conversation = result.context || ''
      pauseVoice = result.pause_voice === true
      reply.textContent = result.text
      fraseParlata = typeof result.voice === 'string' ? result.voice : ''
      if (reply.dataset) reply.dataset.voce = fraseParlata
      citation.textContent = result.source ? 'Fonte: ' + result.source : ''
    }
  } catch {
    if (!request.aborted) {
      last = null
      conversation = transcript.textContent = citation.textContent = ''
      scope.textContent = ''
      stop('Riepilogo non disponibile. Verifica accesso e permessi.')
      root.querySelector('.lex-apri').hidden = true
    }
    return
  } finally {
    finishWaiting()
  }
  if (!spoken) return stop()
  const finish = ()=>played(!confirmed, pauseVoice)
  if (turn && !pauseVoice) return turn.speak()
  turn?.release()
  return leggiRisposta(signal,finish)
}

// Dice la risposta corrente con la voce del server (Piper paola, scelta dall'avvocato il 19/12/2026) quando c'è,
// anche se il dispositivo ha voci italiane proprie: su Windows la prima è maschile. La voce del dispositivo
// resta solo di riserva, quando il server non è configurato o non risponde.
function leggiRisposta(signal, finish) {
  const testo = voceGiuridica(parlato())
  const riserva = resto=>leggiInLocale(signal,resto,finish)
  if (serverAudio) return readOnServer(signal,testo,finish,undefined,null,true,riserva)
  if (!riserva(testo)) return readOnServer(signal,testo,finish)
}

// Lettura con la voce italiana del dispositivo (femminile se c'è). Restituisce false se non ce n'è nessuna.
function leggiInLocale(signal, testo, finish) {
  const synth = window.speechSynthesis
  const local = voceDispositivo(synth)
  if (!local) return false
  clearTimeout(timer)
  timer = setTimeout(()=>stop('Lettura interrotta. Riprova.'),Math.max(90000,testo.length*200))
  const speech = new SpeechSynthesisUtterance(testo)
  speech.rate = 0.94 // un poco più lento del normale, come la voce del server (scelta dell'avvocato, 19/12/2026)
  speech.voice = local
  speech.lang = local.lang
  const cancel = ()=>synth.cancel()
  signal.addEventListener('abort',cancel,{once:true})
  speech.onend = ()=>{
    signal.removeEventListener('abort',cancel)
    if (!signal.aborted) finish()
  }
  speech.onerror = ()=>{ if (!signal.aborted) stop('Lettura vocale non disponibile. Puoi leggere la risposta.') }
  status.textContent = 'Lex sta parlando…'
  // Dopo l'annullamento della frase d'attesa la sintesi del telefono scarta l'inizio di una nuova lettura
  // avviata subito: si lascia una breve pausa, come chi prende fiato prima di rispondere.
  synth.cancel()
  setTimeout(()=>{ if (!signal.aborted) synth.speak(speech) },250)
  return true
}

// Apertura della chiamata: la segretaria saluta secondo l'ora («Buongiorno, Avvocato. Come posso esserle
// utile?») e poi ascolta. Il testo arriva dal server (ora di Roma, nome del profilo, impegni del giorno).
async function saluta() {
  if (portal || !account.user?.username || active || reply.textContent) return
  if (window.AudioContext) { try { audioContext() } catch { /* Sintesi nativa disponibile separatamente. */ } }
  window.speechSynthesis?.getVoices()
  const signal = begin('Chiamata in corso…')
  try {
    const response = await fetch('/api/dashboard/lex-colloquio',{
      method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',signal,
      headers:{'Content-Type':'application/json','X-CSRF-Token':document.querySelector('meta[name="csrf-token"]')?.content || ''},
      body: JSON.stringify({question:'Apertura della chiamata',apertura:true,context:'',opened:'',
        username:account.user.username,tenant:account.tenant?.slug || ''})
    })
    if (!response.ok) throw Error()
    const result = await response.json()
    if (signal.aborted) return
    if (!result.ok || !result.text) throw Error()
    conversation = result.context || ''
    reply.textContent = result.text
    fraseParlata = typeof result.voice === 'string' ? result.voice : ''
    if (reply.dataset) reply.dataset.voce = fraseParlata
    leggiRisposta(signal,()=>played(false,false))
  } catch {
    // Senza saluto la chiamata resta utilizzabile: si passa subito all'ascolto, l'avvocato può parlare o scrivere.
    if (!signal.aborted) listen()
  }
}

async function listen() {
  const signal = begin('Verifico il riconoscimento locale…')
  const Engine = window.SpeechRecognition || window.webkitSpeechRecognition
  try {
    if (android && serverAudio && navigator.mediaDevices?.getUserMedia) return capture(signal)
    window.speechSynthesis?.getVoices()
    if (!Engine?.available || await Engine.available({langs:['it-IT'],processLocally:true}) !== 'available') throw Error()
    if (signal.aborted) return
    const engine = new Engine()
    if (!('processLocally' in engine)) throw Error()
    engine.lang = 'it-IT'
    engine.processLocally = true
    signal.addEventListener('abort',()=>engine.abort(),{once:true})
    engine.onresult = e=>{
      if (signal.aborted) return
      const q = e.results[0]?.[0]?.transcript.trim()
      if (!q) return
      if (FINE_CHIAMATA.test(q.trim())) return close()
      recognized(q,signal)
    }
    engine.onerror = e=>{
      if (!signal.aborted) stop(e.error === 'not-allowed' ? 'Microfono negato. Abilitalo nel browser e riprova.' : 'Ascolto interrotto. Riprova o scrivi.')
    }
    engine.onend = ()=>{if (!signal.aborted) stop()}
    engine.start()
    status.textContent = 'In ascolto.'
  } catch {
    if (signal.aborted) return
    if (serverAudio) return capture(signal)
    stop('Riconoscimento italiano locale non disponibile. Puoi scrivere la domanda.')
  }
}

// Apertura unica della chiamata, da qualunque punto: pulsante del riepilogo, telefono della barra in alto
// (frontend/src/features/lex/LexColloquioSheet.tsx) e schermata da telefono (lex-chiamata.js, che osserva il dialogo).
// La segretaria saluta e poi ascolta; a saluto già detto riparte l'ascolto; a chiamata in corso non si fa nulla.
function apriChiamata() {
  if (!dialog.open) dialog.showModal()
  if (active) return
  if (portal || !account.user?.username) return
  if (reply.textContent) {
    if (window.AudioContext) { try { audioContext() } catch { /* Sintesi nativa disponibile separatamente. */ } }
    return void listen()
  }
  void saluta()
}
window.iusentraApriChiamataLex = apriChiamata
root.querySelector('.lex-apri').onclick = apriChiamata
root.querySelector('[data-fine]').onclick = close
dialog.oncancel = close
voice.onclick = ()=>{
  if (active) return stop()
  if (window.AudioContext) { try { audioContext() } catch { /* Sintesi nativa disponibile separatamente. */ } }
  listen()
}
root.querySelector('form').onsubmit = e=>{
  e.preventDefault()
  const raw = input.value.trim()
  if (!raw) return
  if (editing) {
    remember(editing.raw,raw)
    conversation = editing.context
    interruptedQuestion = editing.interrupted
    editing = null
    if (window.AudioContext) { try { audioContext() } catch { /* Sintesi locale */ } }
    return ask(raw,true,true)
  }
  ask(raw,false)
}
window.addEventListener('pagehide',close)
document.addEventListener('visibilitychange',()=>{if (document.hidden) close()})
if (portal) {
  summary().then(data=>describe(Object.keys(data))).catch(()=>{root.hidden=true})
} else if (account.user?.username) describe(topics(account.permissions))

// Solo lessico in memoria. Nessun accesso a Google durante il colloquio.
const base = new Map([['indienze','udienze']])
let lessico = base
function suggerimento(raw) {
  if (portal || !account.user?.username) return ''
  const match = /^quali sono le ([a-z]{5,14}) di (oggi|domani|dopodomani)[?.!]?$/i.exec(raw.trim())
  const term = match && lessico.get(match[1].toLowerCase())
  return term ? 'Quali sono le ' + term + ' di ' + match[2].toLowerCase() + '?' : ''
}

const panel = root.querySelector('[data-calibrazione]')
if (panel && !portal && account.user?.username) {
  window.lexSuggerimentoLocale = suggerimento
  panel.hidden = false
  const result = panel.querySelector('[data-esito]')
  let revision = 0
  panel.querySelector('[data-reset]').onclick = ()=>{
    revision++
    lessico = base
    learned.clear()
    progress.textContent = ''
    result.textContent = 'Lessico locale attivo.'
  }
  panel.querySelector('[data-importa]').onclick = ()=>{
    const file = document.createElement('input')
    file.type = 'file'
    file.accept = '.json'
    const current = ++revision
    file.onchange = async ()=>{
      try {
        const source = file.files[0]
        if (!source || source.size > 2048) throw Error()
        const data = JSON.parse(await source.text())
        if (current !== revision) return
        if (data.version !== 1 || !Array.isArray(data.pairs) || data.pairs.length > 12) throw Error()
        const updated = new Map(base)
        const terms = ['udienze','scadenze','riunioni']
        for (const pair of data.pairs) {
          if (!Array.isArray(pair) || pair.length !== 2) throw Error()
          const [word,term] = pair
          if (typeof word !== 'string' || !/^[a-z]{5,14}$/.test(word) ||
              terms.includes(word) || !terms.includes(term) ||
              (updated.has(word) && updated.get(word) !== term)) throw Error()
          updated.set(word,term)
        }
        lessico = updated
        result.textContent = 'Varianti aggiunte in questa scheda: ' + (updated.size - base.size)
      } catch {
        if (current !== revision) return
        lessico = base
        result.textContent = 'File non valido. Lessico locale attivo.'
      }
    }
    file.click()
  }
}
