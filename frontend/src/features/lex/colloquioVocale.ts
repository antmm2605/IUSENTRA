import { csrfHeader } from '../../api/csrf'

/**
 * Colloquio vocale reale con Lex.
 *
 * Voce → testo con il riconoscimento del browser (Web Speech API, it-IT),
 * testo → Lex con il vero endpoint della chat (`/api/assistente/chat`, risposta
 * progressiva SSE) inviando tutta la cronologia del colloquio, testo → voce con
 * la sintesi del browser letta frase per frase mentre la risposta arriva.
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
  let caratteriLetti = 0
  let rimandoDetto = false
  let solaScrittura = false
  let attesaTimer: ReturnType<typeof setTimeout> | undefined

  function scegliVoce() {
    const voci = sintesi?.getVoices() || []
    const italiane = voci.filter(v => v.lang?.toLowerCase().replace('_', '-').startsWith('it'))
    // Le voci «naturali»/online suonano meno meccaniche delle voci di sistema compatte.
    voce = italiane.find(v => /natural|neural|enhanced|premium|online/i.test(v.name))
      || italiane.find(v => /google|alice|federica|elsa|isabella|paola/i.test(v.name))
      || italiane[0]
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
    const u = new SpeechSynthesisUtterance(testo)
    u.lang = 'it-IT'
    if (voce) u.voice = voce
    u.rate = 0.94 // un poco più lento del normale: scelta dell'avvocato all'ascolto (19/12/2026)
    u.pitch = 1
    codaVoce++
    eventi.fase('parla')
    eventi.stato('Lex sta parlando. Tocca «Interrompi» per parlare tu.')
    const fine = () => {
      codaVoce = Math.max(0, codaVoce - 1)
      if (codaVoce === 0 && rispostaFinita && attivo) ascolta()
    }
    u.onend = fine
    u.onerror = fine
    sintesi.speak(u)
  }

  async function chiedi(domanda: string) {
    if (eCongedo(domanda)) {
      aggiornaTurni([...turni, { role: 'user', content: domanda }, { role: 'assistant', content: 'Va bene, a dopo.' }])
      rispostaFinita = false
      parla('Va bene, a dopo.', true)
      const u = sintesi
      const chiudi = () => { if (!sintesi?.speaking) ferma(); else setTimeout(chiudi, 200) }
      if (u) setTimeout(chiudi, 400); else ferma()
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
    sintesi?.cancel()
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
    // Sblocca la sintesi vocale nel gesto dell'utente (necessario su iOS/Android).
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
    sintesi?.cancel()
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
