import { romeInstant } from './agendaTime'
import { bozzeLex } from './bozzeLex'

type BozzaScadenza = { titolo: string; data: string }

export const bozzeScadenzaLex = bozzeLex<BozzaScadenza>('scadenziario', 'scadenziario.scrivi')

export function interpretaScadenzaLex(domanda: string): BozzaScadenza | string | null {
  const testo = domanda.trim()
  const richiesta = /^(?:prepara|crea|aggiungi|registra) (?:una )?scadenza\b/i
  if (!richiesta.test(testo)) return null
  const campi = /^(?:prepara|crea|aggiungi|registra) (?:una )?scadenza\s+[“"]([^“”"\r\n]+)[”"]\s+(?:il|per il) (\d{1,2})\/(\d{1,2})\/(\d{4})[.!?]?$/i.exec(testo)
  if (!campi) return 'Indica titolo tra virgolette e data esplicita. Per esempio: prepara una scadenza “Verifica documenti” per il 20/01/2027.'
  const [, valoreTitolo, giorno, mese, anno] = campi
  const titolo = valoreTitolo.trim()
  const data = `${anno}-${mese.padStart(2, '0')}-${giorno.padStart(2, '0')}`
  if (titolo.length < 4 || titolo.length > 200) return 'Indica un titolo da 4 a 200 caratteri.'
  if (!romeInstant(data)) return 'La data indicata non è valida. Correggila e riprova.'
  return { titolo, data }
}

export function preparaScadenzaLex(domanda: string): string | null {
  const bozza = interpretaScadenzaLex(domanda)
  if (bozza === null) return null
  try {
    if (!bozzeScadenzaLex.autorizzato()) return 'Il profilo attivo non può creare scadenze nello Scadenziario.'
    if (typeof bozza === 'string') return bozza
    const id = bozzeScadenzaLex.salva(bozza)
    const data = bozza.data.split('-').reverse().join('/')
    return `Ho inserito nel modulo la data che hai indicato, ${data}. Verifica tipo, fascicolo e responsabile prima di salvare.\n\n[Apri la scadenza da verificare](/scadenziario/nuova?bozza_lex=${id})`
  } catch {
    return 'La bozza non è disponibile in questa sessione. [Apri Nuova Scadenza](/scadenziario/nuova) per compilare il modulo.'
  }
}
