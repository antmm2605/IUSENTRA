import { csrfHeader } from '../../api/csrf'

/**
 * Colloquio vocale reale con Lex.
 *
 * Voce → testo con il riconoscimento del browser (Web Speech API, it-IT),
 * testo → Lex con il vero endpoint della chat (`/api/assistente/chat`, risposta
 * progressiva SSE) inviando tutta la cronologia del colloquio, testo → voce frase per
 * frase mentre la risposta arriva, con la voce del server (`/api/dashboard/lex-audio`, Piper paola scelta
 * dall'avvocato il 19/12/2026) come nella chiamata di lex-colloquio.js. La sintesi del browser resta solo di
 * riserva, quando il server non risponde, e fra le voci italiane preferisce una voce femminile.
 * Alla fine di ogni risposta il microfono si riapre da solo: è un dialogo a turni,
 * non una domanda singola. Toccando «Interrompi» Lex smette di parlare e ascolta.
 */

export type Turno = { role: 'user' | 'assistant'; content: string }
export type FaseColloquio = 'spento' | 'ascolto' | 'pensa' | 'parla'

type Eventi = {
  fase(f: FaseColloquio): void
  stato(testo: string): void
  parziale(testo: string): void
  turni(t: Turno[]): void
}

type Riconoscimento = {
  lang: string; continuous: boolean; interimResults: boolean; maxAlternatives: number
  onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void; stop(): void; abort(): void
}

const URL_CHAT = '/api/assistente/chat'
const URL_VOCE = '/api/dashboard/lex-audio'
const STORICO_MAX = 12
/** Oltre questa lunghezza Lex legge l'inizio e lascia il resto scritto, come farebbe una persona. */
const PAROLATO_MAX = 650
const CONGEDO = /^(?:ok(?:ay)? )?(?:grazie(?: mille)?[, ]*(?:è tutto|basta|a posto|ciao)?|basta così|basta|è tutto|ciao(?: lex)?|arrivederci|a dopo|fine|stop|chiudi|termina)[.!]*$/i

/** Sezioni tecniche delle risposte di Lex: restano scritte, al telefono non si leggono. */
const SEZIONE_TECNICA = /^(?:quadro verificato|fonti(?: interne| ufficiali| consultate)?|evidenze|contesto fonte|riferimenti|citazioni|avvertenze|dettaglio tecnico|metadati|livello di affidabilit)/i

/** Prepara una frase per la voce: null se da qui in poi la risposta è tecnica. */
export function fraseDaDire(frase: string): string | null {
  const pulita = testoParlato(frase).replace(/^(?:sintesi operativa|in sintesi|risposta)\s*:?\s*/i, '')
  if (SEZIONE_TECNICA.test(pulita)) return null
  return pulita
}

export function eCongedo(frase: string): boolean {
  return CONGEDO.test(frase.trim().replace(/\s+/g, ' '))
}

function costruttoreRiconoscimento(): (new () => Riconoscimento) | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as Record<string, unknown>
  return (w.SpeechRecognition || w.webkitSpeechRecognition || null) as (new () => Riconoscimento) | null
}

export function colloquioSupportato(): boolean {
  return Boolean(costruttoreRiconoscimento()) && typeof window !== 'undefined' && 'speechSynthesis' in window
}

/** Testo leggibile ad alta voce: niente markdown, link, citazioni tecniche. */
export function testoParlato(testo: string): string {
  return testo
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/^#{1,6}\s*/gm, '')
    .replace(/^\s*[-*•]\s+/gm, '')
    .replace(/[*_`>|]/g, '')
    .replace(/\bart\.\s/gi, 'articolo ')
    .replace(/\bc\.p\.c\./gi, 'codice di procedura civile')
    .replace(/\bc\.c\./gi, 'codice civile')
    .replace(/\s+/g, ' ')
    .trim()
}

/** Divide il testo accumulato in frasi complete e resto ancora in arrivo. */
export function frasiComplete(buffer: string): [string[], string] {
  const frasi: string[] = []
  const re = /[^.!?;\n]+[.!?;\n]+(?=\s|$)/g
  let ultimo = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(buffer))) {
    // Non spezzare abbreviazioni tipo "art. 2" o "n. 5".
    if (/(?:\b(?:art|artt|co|lett|pag|sez|cass|civ|pen|proc|sig|avv|dott)|\b[a-z])\.$/i.test(m[0].trim())) continue
    frasi.push(buffer.slice(ultimo, m.index + m[0].length).trim())
    ultimo = m.index + m[0].length
  }
  return [frasi.filter(Boolean), buffer.slice(ultimo)]
}

/**
 * Voce italiana del dispositivo, solo di riserva: prima le voci femminili note (Windows: Elsa, Isabella;
 * Apple: Alice, Federica, Paola; Chrome: Google italiano), poi una voce non riconosciuta come maschile
 * (su Windows la prima voce italiana è Cosimo), infine qualunque voce italiana.
 */
export function voceDiRiserva(voci: readonly SpeechSynthesisVoice[]): SpeechSynthesisVoice | undefined {
  const italiane = voci.filter(v => v.lang?.toLowerCase().replace('_', '-').startsWith('it'))
  return italiane.find(v => /\b(?:elsa|isabella|paola|alice|federica|emma|google|female|donna)\b/i.test(v.name))
    || italiane.find(v => !/\b(?:cosimo|diego|luca|giuseppe|benigno|gianni|calimero|lorenzo|male|uomo)\b/i.test(v.name))
    || italiane[0]
}

let contestoAudio: AudioContext | null = null

/** Apre l'uscita audio dentro il tocco dell'utente (richiesto da iOS e Android) per la voce del server. */
export function sbloccaAudio(): AudioContext | null {
  if (typeof window === 'undefined' || typeof window.AudioContext !== 'function') return null
  try {
    if (!contestoAudio || contestoAudio.state === 'closed') contestoAudio = new window.AudioContext()
    if (contestoAudio.state === 'suspended') void contestoAudio.resume().catch(() => undefined)
  } catch { contestoAudio = null }
  return contestoAudio
}

/** Audio di una frase con la voce del server; null se il server non risponde (si userà la riserva). */
async function audioDelServer(testo: string, ctx: AudioContext): Promise<AudioBuffer | null> {
  try {
    const res = await fetch(URL_VOCE, {
      method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
      headers: { 'Content-Type': 'text/plain', ...csrfHeader() }, body: testo,
    })
    if (!res.ok) return null
    return await ctx.decodeAudioData(await res.arrayBuffer())
  } catch { return null }
}

/** Saluto della segretaria secondo l'ora di Roma, con le stesse fasce del server (05:00, 13:00, 18:00). */
export function salutoDellOra(adesso: Date = new Date()): string {
  const ora = Number(new Intl.DateTimeFormat('it-IT', { timeZone: 'Europe/Rome', hour: 'numeric', hourCycle: 'h23' }).format(adesso))
  const saluto = ora >= 5 && ora < 13 ? 'Buongiorno' : ora >= 13 && ora < 18 ? 'Buon pomeriggio' : 'Buonasera'
  return `${saluto}. Come posso esserle utile?`
}

export function creaColloquio(eventi: Eventi, contesto: { pagina: string; fascicoloId?: string } = { pagina: 'lex-operativo' }) {
  const Ctor = costruttoreRiconoscimento()
  const sintesi = typeof window !== 'undefined' ? window.speechSynthesis : undefined
  const sessionId = 'voce-' + Math.random().toString(36).slice(2) + Date.now().toString(36)
  let turni: Turno[] = []
  let attivo = false
  let muto = false
  let ric: Riconoscimento | null = null
  let richiesta: AbortController | null = null
  let codaVoce = 0
  let rispostaFinita = true
  let voce: SpeechSynthesisVoice | undefined
  // Voce del server finché risponde; al primo rifiuto (servizio spento, permessi) si passa alla riserva.
  let voceServer = true
  let catena: Promise<void> = Promise.resolve()
  let generazione = 0
  let sorgente: AudioBufferSourceNode | null = null
  let caratteriLetti = 0
  let rimandoDetto = false
  let solaScrittura = false
  let attesaTimer: ReturnType<typeof setTimeout> | undefined

  function scegliVoce() {
    voce = voceDiRiserva(sintesi?.getVoices() || [])
  }
  scegliVoce()
  sintesi?.addEventListener?.('voiceschanged', scegliVoce)

  function aggiornaTurni(t: Turno[]) { turni = t; eventi.turni(t) }

  function ascolta() {
    if (!attivo || !Ctor) return
    if (muto) { ric?.abort(); ric = null; eventi.fase('ascolto'); eventi.stato('Microfono disattivato'); return }
    ric?.abort()
    const r = new Ctor()
    ric = r
    r.lang = 'it-IT'
    r.continuous = false
    r.interimResults = true
    r.maxAlternatives = 1
    let finale = ''
    r.onresult = (e) => {
      let interim = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i]
        if (res.isFinal) finale += res[0].transcript
        else interim += res[0].transcript
      }
      eventi.parziale((finale + ' ' + interim).trim())
    }
    r.onerror = (e) => {
      if (ric !== r) return
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        eventi.stato('Microfono non autorizzato nel browser.')
        ferma()
      }
    }
    r.onend = () => {
      if (ric !== r || !attivo) return
      ric = null
      const domanda = finale.trim()
      eventi.parziale('')
      if (domanda) void chiedi(domanda)
      else ascolta() // silenzio: si continua ad ascoltare
    }
    eventi.fase('ascolto')
    eventi.stato('Ti ascolto…')
    try { r.start() } catch { /* già avviato */ }
  }

  function parla(frase: string, sempre = false) {
    let testo = testoParlato(frase)
    if (!testo || !sintesi || !attivo) return
    if (!sempre) {
      if (solaScrittura) return
      const daDire = fraseDaDire(frase)
      if (daDire === null) {
        solaScrittura = true
        if (!rimandoDetto) { rimandoDetto = true; parla('I dettagli e le fonti te li ho scritti qui sotto.', true) }
        return
      }
      if (!daDire) return
      testo = daDire
      if (caratteriLetti >= PAROLATO_MAX) {
        if (!rimandoDetto) { rimandoDetto = true; parla('Il resto te l\'ho scritto qui sotto.', true) }
        return
      }
      caratteriLetti += testo.length
    }
    if (attesaTimer) { clearTimeout(attesaTimer); attesaTimer = undefined }
    codaVoce++
    eventi.fase('parla')
    eventi.stato('Lex sta parlando. Tocca «Interrompi» per parlare tu.')
    const fine = () => {
      codaVoce = Math.max(0, codaVoce - 1)
      if (codaVoce === 0 && rispostaFinita && attivo) ascolta()
    }
    const ctx = voceServer ? contestoAudio : null
    if (!ctx) { diInLocale(testo, fine); return }
    // La richiesta parte subito, la riproduzione segue l'ordine delle frasi.
    const gen = generazione
    const audio = audioDelServer(testo, ctx)
    catena = catena.then(async () => {
      const buffer = await audio
      if (gen !== generazione) return
      if (!buffer) { voceServer = false; await new Promise<void>(fatto => diInLocale(testo, () => { fatto(); fine() })); return }
      if (ctx.state === 'suspended') await ctx.resume().catch(() => undefined)
      await new Promise<void>(fatto => {
        const s = ctx.createBufferSource()
        s.buffer = buffer
        s.connect(ctx.destination)
        sorgente = s
        s.onended = () => { if (sorgente === s) sorgente = null; fatto(); if (gen === generazione) fine() }
        s.start()
      })
    })
  }

  function diInLocale(testo: string, fine: () => void) {
    if (!sintesi) { fine(); return }
    const u = new SpeechSynthesisUtterance(testo)
    u.lang = 'it-IT'
    if (voce) u.voice = voce
    u.rate = 0.94 // un poco più lento del normale: scelta dell'avvocato all'ascolto (19/12/2026)
    u.pitch = 1
    u.onend = fine
    u.onerror = fine
    sintesi.speak(u)
  }

  /** Ferma la voce in corso e quelle in coda, del server e del dispositivo. */
  function taci() {
    generazione++
    catena = Promise.resolve()
    const s = sorgente
    sorgente = null
    try { s?.stop() } catch { /* già ferma */ }
    sintesi?.cancel()
  }

  async function chiedi(domanda: string) {
    if (eCongedo(domanda)) {
      aggiornaTurni([...turni, { role: 'user', content: domanda }, { role: 'assistant', content: 'Va bene, a dopo.' }])
      rispostaFinita = false
      parla('Va bene, a dopo.', true)
      const chiudi = () => { if (codaVoce === 0 && !sintesi?.speaking) ferma(); else setTimeout(chiudi, 200) }
      setTimeout(chiudi, 400)
      return
    }
    caratteriLetti = 0
    rimandoDetto = false
    solaScrittura = false
    if (attesaTimer) clearTimeout(attesaTimer)
    // Se la risposta tarda, Lex lo dice a voce invece di restare muto.
    attesaTimer = setTimeout(() => { attesaTimer = undefined; if (attivo && codaVoce === 0) parla(['Un attimo, controllo.', 'Vediamo.', 'Ci guardo subito.'][Math.floor(Math.random() * 3)], true) }, 1400)
    const storia = [...turni, { role: 'user' as const, content: domanda }].slice(-STORICO_MAX)
    aggiornaTurni([...storia, { role: 'assistant', content: '' }])
    eventi.fase('pensa')
    eventi.stato('Lex sta ragionando…')
    rispostaFinita = false
    richiesta?.abort()
    const ctrl = new AbortController()
    richiesta = ctrl
    let completa = ''
    let buffer = ''
    const scrivi = (t: string) => aggiornaTurni([...storia, { role: 'assistant', content: t }])
    const aggiungi = (pezzo: string) => {
      completa += pezzo
      buffer += pezzo
      scrivi(completa)
      const [frasi, resto] = frasiComplete(buffer)
      buffer = resto
      frasi.forEach(f => parla(f))
    }
    try {
      const res = await fetch(URL_CHAT, {
        method: 'POST', credentials: 'same-origin', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json', ...csrfHeader() },
        body: JSON.stringify({
          session_id: sessionId,
          question: domanda,
          messages: storia,
          fascicolo_id: contesto.fascicoloId || '',
          context_label: 'Colloquio vocale',
          page_context: contesto.pagina,
          page_path: typeof window !== 'undefined' ? window.location.pathname : '',
          mode: 'general',
          page_section: contesto.pagina,
          voice: true,
          response_style: 'conversazione_vocale',
        }),
      })
      if (!res.ok) throw new Error(String(res.status))
      const tipo = res.headers.get('Content-Type') || ''
      if (!tipo.includes('event-stream') || !res.body) {
        const dati = await res.json().catch(() => ({}))
        aggiungi(String(dati.answer || dati.risposta || 'Non ho ricevuto una risposta leggibile.'))
      } else {
        const lettore = res.body.getReader()
        const dec = new TextDecoder()
        let resto = ''
        for (;;) {
          const { value, done } = await lettore.read()
          if (done) break
          resto += dec.decode(value, { stream: true })
          const righe = resto.split('\n')
          resto = righe.pop() || ''
          for (const riga of righe) {
            if (!riga.startsWith('data: ')) continue
            const raw = riga.slice(6).trim()
            if (raw === '[DONE]') continue
            try {
              const d = JSON.parse(raw)
              if (d.token) aggiungi(String(d.token))
              else if (d.payload?.answer && !completa) aggiungi(String(d.payload.answer))
              else if (d.errore) aggiungi('Attenzione: ' + String(d.errore))
            } catch { /* riga non JSON */ }
          }
        }
      }
    } catch (err) {
      if (ctrl.signal.aborted) return
      if (!completa) aggiungi('Non riesco a raggiungere Lex in questo momento. Riprova tra poco.')
    } finally {
      if (richiesta === ctrl) richiesta = null
    }
    if (attesaTimer) { clearTimeout(attesaTimer); attesaTimer = undefined }
    if (!attivo || ctrl.signal.aborted) return
    rispostaFinita = true
    if (buffer.trim()) { parla(buffer); buffer = '' }
    if (codaVoce === 0) ascolta()
  }

  function interrompi() {
    richiesta?.abort()
    richiesta = null
    taci()
    codaVoce = 0
    rispostaFinita = true
    if (attivo) ascolta()
  }

  function avvia(): boolean {
    if (!Ctor || !sintesi) {
      eventi.stato('Il colloquio vocale richiede Chrome, Edge o Safari aggiornati.')
      return false
    }
    attivo = true
    // Sblocca l'uscita audio e la sintesi vocale nel gesto dell'utente (necessario su iOS/Android).
    sbloccaAudio()
    try { sintesi.cancel(); sintesi.speak(new SpeechSynthesisUtterance('')) } catch { /* nessuna sintesi */ }
    rispostaFinita = true
    const saluto = turni.length ? 'Eccomi, continuiamo.' : salutoDellOra()
    if (!turni.length) aggiornaTurni([{ role: 'assistant', content: saluto }])
    parla(saluto, true)
    return true
  }

  function ferma() {
    attivo = false
    if (attesaTimer) { clearTimeout(attesaTimer); attesaTimer = undefined }
    richiesta?.abort()
    richiesta = null
    const r = ric
    ric = null
    r?.abort()
    taci()
    codaVoce = 0
    eventi.parziale('')
    eventi.fase('spento')
    eventi.stato('Microfono spento')
  }

  function nuovo() { aggiornaTurni([]) }

  /** Come il tasto «muto» del telefono: Lex non ascolta finché non lo riattivi. */
  function impostaMuto(valore: boolean) {
    muto = valore
    if (!attivo) return
    if (muto) { const r = ric; ric = null; r?.abort(); eventi.parziale(''); eventi.stato('Microfono disattivato') }
    else if (codaVoce === 0 && rispostaFinita && !richiesta) ascolta()
  }

  return { avvia, ferma, interrompi, nuovo, impostaMuto }
}
