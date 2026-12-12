// Nessuna registrazione o trascrizione viene inviata a un servizio esterno.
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

function topics(permissions = []) {
  const result = []
  if (permissions.includes('agenda.leggi')) result.push('udienze','appuntamenti')
  if (permissions.includes('scadenziario.leggi')) result.push('scadenze')
  return result
}

async function summary(signal) {
  const url = portal ? '/api/v1/pubblico/portale/' + encodeURIComponent(portal.dataset.token)
    : '/api/dashboard/today?voice=1'
  const response = await fetch(url,{signal, credentials:'same-origin', cache:'no-store', redirect:'error',
    headers:{Accept:'application/json'}})
  if (!response.ok) throw Error()
  const data = await response.json()
  if (data.ok !== true) throw Error()
  const result = {}
  if (portal) {
    if (data.sezione !== 'home') throw Error()
    const p = data.permessi
    if (p.vedi_fascicoli === true) result.fascicoli = data.fascicoli.map(i=>[i.titolo,i.stato].join(' '))
    if (p.vedi_scadenze === true) result.scadenze = data.scadenze.map(i=>[i.data,i.titolo].join(' '))
    if (p.vedi_appuntamenti === true) result.appuntamenti = data.appuntamenti.map(i=>
      [i.giorno,i.mese,i.ora,i.titolo].join(' '))
  } else {
    if (!account.user?.username || data.username !== account.user.username ||
        data.tenant !== (account.tenant?.slug || '')) throw Error()
    const types = {udienze:'hearing',scadenze:'deadline',appuntamenti:'appointment'}
    for (const topic of topics(data.permissions)) {
      if (!topics(account.permissions).includes(topic)) continue
      result[topic] = data.items.filter(i=>i.type===types[topic] && i.date.slice(0,10)===data.date)
        .map(i=>[i.time,i.title].filter(Boolean).join(' '))
    }
  }
  if (!Object.keys(result).length) throw Error()
  return result
}

function describe(keys) {
  scope.textContent = (portal ? 'Nel tuo portale' : 'Oggi nel riepilogo dello studio') + ': ' + keys.join(', ') + '.'
  root.hidden = !keys.length
}

function answer(raw,data) {
  const q = raw.trim().toLowerCase()
  const keys = Object.keys(data)
  const next = last?.more && /^continua[.!?]?$/.test(q)
  const topic = next ? last.topic : keys.find(t=>new RegExp('\\b'+t.slice(0,-1)+'[aeio]\\b').test(q))
  const offset = next ? last.offset + 3 : 0
  last = null
  if (!topic || !keys.includes(topic) || /\b(domani|ieri|settimana|mese|cancella|crea|sposta|invia|modifica)\b/.test(q))
    return 'Posso solo leggere il riepilogo disponibile. Chiedimi di ' + keys.join(', ') + '.'
  const rows = data[topic]
  const more = rows.length > offset + 3
  last = {topic,offset,more}
  const text = rows.slice(offset,offset+3).join('. ') || 'Nessuna voce nel riepilogo disponibile'
  return topic + ' nel riepilogo: ' + text + (more ? '. Di’ “continua” per le altre voci.' : '.')
}

function stop(message='') {
  clearTimeout(timer)
  active?.abort()
  active = null
  voice.textContent = 'Avvia voce'
  status.textContent = message
}

function close() {
  stop()
  last = null
  reply.textContent = input.value = ''
  dialog.close()
}

function begin(message) {
  stop(message)
  active = new AbortController()
  voice.textContent = 'Interrompi'
  timer = setTimeout(()=>stop('Tempo scaduto. Puoi riprovare.'),60000)
  return active.signal
}

async function ask(raw,spoken) {
  const signal = begin('Verifico i permessi…')
  reply.textContent = input.value = ''
  try {
    const data = await summary(signal)
    if (signal.aborted) return
    describe(Object.keys(data))
    reply.textContent = answer(raw,data)
  } catch {
    if (!signal.aborted) {
      last = null
      scope.textContent = ''
      stop('Riepilogo non disponibile. Verifica accesso e permessi.')
      root.querySelector(".lex-apri").hidden = true
    }
    return
  }
  if (!spoken) return stop()
  const synth = window.speechSynthesis
  const local = synth?.getVoices().find(v=>v.localService && /^it(-|$)/i.test(v.lang))
  if (!local) return stop('Voce italiana locale non disponibile. Leggi la risposta.')
  const speech = new SpeechSynthesisUtterance(reply.textContent)
  speech.voice = local
  speech.lang = local.lang
  const cancel = ()=>synth.cancel()
  signal.addEventListener('abort',cancel,{once:true})
  speech.onend = ()=>{
    signal.removeEventListener('abort',cancel)
    if (!signal.aborted) listen()
  }
  speech.onerror = ()=>{ if (!signal.aborted) stop('Lettura interrotta. Puoi riprovare.') }
  status.textContent = 'Lex sta parlando…'
  synth.speak(speech)
}

async function listen() {
  const signal = begin('Verifico il riconoscimento locale…')
  const Engine = window.SpeechRecognition || window.webkitSpeechRecognition
  try {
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
      if (/^(stop|basta|termina|chiudi)[.!?]?$/i.test(q)) return close()
      ask(q,true)
    }
    engine.onerror = e=>{
      if (!signal.aborted) stop(e.error === 'not-allowed' ? 'Microfono negato. Abilitalo nel browser e riprova.' : 'Ascolto interrotto. Riprova o scrivi.')
    }
    engine.onend = ()=>{if (!signal.aborted) stop()}
    engine.start()
    status.textContent = 'In ascolto.'
  } catch {
    if (!signal.aborted) stop('Riconoscimento italiano locale non disponibile. Puoi scrivere la domanda.')
  }
}

root.querySelector('.lex-apri').onclick = ()=>dialog.showModal()
root.querySelector('[data-fine]').onclick = close
dialog.oncancel = close
voice.onclick = ()=>active ? stop() : listen()
root.querySelector('form').onsubmit = e=>{
  e.preventDefault()
  if (input.value.trim()) ask(input.value,false)
}
window.addEventListener('pagehide',close)
document.addEventListener('visibilitychange',()=>{if (document.hidden) close()})
if (portal) {
  summary().then(data=>describe(Object.keys(data))).catch(()=>{root.hidden=true})
} else if (account.user?.username) describe(topics(account.permissions))
