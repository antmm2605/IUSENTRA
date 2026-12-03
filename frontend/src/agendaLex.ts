import { romeInstant } from './agendaTime'
import { bozzeLex } from './bozzeLex'

const tipi = { appuntamento: 'CONSULTAZIONE', udienza: 'UDIENZA', promemoria: 'ALTRO' } as const
type BozzaAgenda = {
  titolo: string
  tipo: typeof tipi[keyof typeof tipi]
  data: string
  ora: string
  durata?: string
}

const istruzione = 'Indica titolo tra virgolette, data e ora. Per esempio: prepara un appuntamento “Riunione” il 15/01/2027 alle 10:30 per 45 minuti.'

export function interpretaAppuntamentoLex(domanda: string): BozzaAgenda | string | null {
  const richiesta = /^(?:prepara|crea|fissa|prenota) (?:un |una )?(appuntamento|udienza|promemoria)\b/i
  const testo = domanda.trim()
  if (!richiesta.test(testo)) return null
  const campi = new RegExp(
    richiesta.source + '\\s+[“"]([^“”"\\r\\n]+)[”"]\\s+il (\\d{1,2})/(\\d{1,2})/(\\d{4}) alle (\\d{1,2}):(\\d{2})(?: per (\\d{1,4}) minuti)?[.!?]?$', 'i',
  ).exec(testo)
  if (!campi) return istruzione
  const [, voce, valoreTitolo, giorno, mese, anno, ore, minuti, durata] = campi
  const titolo = valoreTitolo.trim()
  const data = `${anno}-${mese.padStart(2, '0')}-${giorno.padStart(2, '0')}`
  const ora = `${ore.padStart(2, '0')}:${minuti}`
  if (titolo.length < 4 || titolo.length > 200) return 'Indica un titolo da 4 a 200 caratteri.'
  if (!romeInstant(`${data}T${ora}`)) return 'La data o l’orario non sono validi nel fuso italiano. Correggili e riprova.'
  if (durata && (Number(durata) < 5 || Number(durata) % 5 !== 0)) return 'Indica una durata in incrementi di 5 minuti.'
  return { titolo, tipo: tipi[voce.toLowerCase() as keyof typeof tipi], data, ora, durata: durata && String(Number(durata)) }
}

export const bozzeAgendaLex = bozzeLex<BozzaAgenda>('agenda', 'agenda.scrivi')

export function preparaAppuntamentoLex(domanda: string): string | null {
  const bozza = interpretaAppuntamentoLex(domanda)
  if (bozza === null) return null
  try {
    if (!bozzeAgendaLex.autorizzato()) return 'Il profilo attivo non può creare appuntamenti in Agenda.'
    if (typeof bozza === 'string') return bozza
    const id = bozzeAgendaLex.salva(bozza)
    return `Ho preparato il modulo per il ${bozza.data.split('-').reverse().join('/')} alle ${bozza.ora}. Verifica i dati e salva dall’Agenda.\n\n[Apri l’appuntamento da verificare](/agenda/nuovo?bozza_lex=${id})`
  } catch {
    return 'La bozza non è disponibile in questa sessione. [Apri Nuovo Appuntamento](/agenda/nuovo) per compilare il modulo.'
  }
}
