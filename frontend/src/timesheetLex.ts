import { romeInstant } from './agendaTime'
import { bozzeLex } from './bozzeLex'

export type BozzaTimesheetLex = {
  descrizione: string
  minuti: number
  data: string
  fatturabile: boolean
}

export const bozzeTimesheetLex = bozzeLex<BozzaTimesheetLex>('timesheet', 'agenda.leggi')

export function interpretaTimesheetLex(domanda: string): BozzaTimesheetLex | string | null {
  const testo = domanda.trim()
  const avvio = /^(?:registra|aggiungi|prepara)\s+(?:(?:un[ao]\s+)?(?:tempo|attività|voce timesheet)\b|\d+\s+minuti\b)/i
  if (!avvio.test(testo)) return null
  const campi = /^(?:registra|aggiungi|prepara)\s+(?:(?:un[ao]\s+)?(?:tempo|attività|voce timesheet)\s+)?(\d{1,4})\s+minuti\s+(?:per\s+)?[“"]([^“”"\r\n]+)[”"]\s+(?:del|il|per il)\s+(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(non fatturabile|fatturabile))?[.!?]?$/i.exec(testo)
  if (!campi) {
    const registrazioneAvanzata = /^(?:registra|aggiungi)\s+\d{1,6}\s+minuti\s+(?:di lavoro\s+)?per\s+(?:"[^"\n]+"|«[^»\n]+»|“[^”\n]+”)(?<coda>.*)$/i.exec(testo)
    const coda = registrazioneAvanzata?.groups?.coda || ''
    if (registrazioneAvanzata && /;|\b(?:oggi|ieri|fascicolo)\b|\d{4}-\d{2}-\d{2}/i.test(coda)) {
      return null
    }
  }
  if (!campi) return 'Indica minuti, descrizione tra virgolette e data. Per esempio «Registra 75 minuti per “Esame contratto” il 20/11/2026».'
  const [, durata, attivita, giorno, mese, anno, fatturabilita] = campi
  const descrizione = attivita.trim()
  const minuti = Number(durata)
  const data = `${anno}-${mese.padStart(2, '0')}-${giorno.padStart(2, '0')}`
  if (!descrizione || descrizione.length > 300 || minuti < 1) return 'Indica una descrizione da 1 a 300 caratteri e una durata di almeno un minuto.'
  if (!romeInstant(data)) return 'La data indicata non è valida.'
  return { descrizione, minuti, data, fatturabile: fatturabilita?.toLowerCase() !== 'non fatturabile' }
}

export function preparaTimesheetLex(domanda: string): string | null {
  const bozza = interpretaTimesheetLex(domanda)
  if (bozza === null) return null
  try {
    if (!bozzeTimesheetLex.autorizzato()) return 'Il profilo attivo non può aprire Ore lavorate.'
    if (typeof bozza === 'string') return bozza
    const id = bozzeTimesheetLex.salva(bozza)
    return `Ho compilato la descrizione, la durata e la data. Puoi collegare cliente e fascicolo nel modulo e poi salvare.\n\n[Apri l’attività da verificare](/timesheet?bozza_lex=${id})`
  } catch {
    return 'La bozza non è disponibile in questa sessione. Puoi registrare l’attività da Ore lavorate.'
  }
}
