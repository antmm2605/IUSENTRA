import { formatDateIt, formatEuroIt } from './formatting'
import type { RiconciliazioneProposta } from './primaNotaData'

const richieste = /^(?:(?:mostra(?:mi)?|consulta|apri) (?:la |le proposte (?:di |della )?)?riconciliazione bancaria(?: in prima nota)?(?: pagina ([1-9]\d{0,4}))?|(?:mostra(?:mi)?|esamina) (?:la )?riga bancaria ([a-z0-9_-]+)(?: in prima nota)?)$/i
const etichette = {
  abbinamento: 'Abbinamento proposto',
  ambiguo: 'Più movimenti possibili',
  nuovo_movimento: 'Nuovo movimento',
  gia_riconciliato: 'Già riconciliata',
}

export function rispostaRiconciliazioneLex(domanda: string, proposte: RiconciliazioneProposta[]) {
  const match = richieste.exec(domanda.trim().replace(/[.!?]+$/, '').trim())
  if (!match) return null
  const numero = Number(match[1] || 1)
  const id = match[2]?.toLowerCase()
  const righe = id ? proposte.filter(p => p.riga.id.toLowerCase() === id) : proposte
  if (!righe.length) return { answer: id ? 'La riga richiesta non è presente nelle proposte dell’estratto attivo.'
    : 'Non rimangono proposte nell’estratto conto attivo.' }
  const perPagina = 8
  const pagine = Math.ceil(righe.length / perPagina)
  if (numero > pagine) return { answer: 'Le proposte sono disponibili in ' + pagine + ' pagine.' }
  const visibili = righe.slice((numero - 1) * perPagina, numero * perPagina)
  const carte = visibili.map(p => ({
    type: 'client_card',
    title: etichette[p.tipo],
    fields: [
      { label: 'Riga', value: p.riga.id },
      { label: 'Data', value: formatDateIt(p.riga.data) },
      { label: 'Importo', value: formatEuroIt(p.riga.importo) },
      { label: 'Verso', value: p.riga.verso },
      { label: 'Descrizione', value: p.riga.descrizione },
      ...[...(p.movimento ? [p.movimento] : []), ...p.candidati].map(movimento => ({
        label: 'Movimento ' + movimento.id,
        value: [formatDateIt(movimento.data), movimento.causale].filter(Boolean).join(' · '),
      })),
    ],
  }))
  const azioni = {
    type: 'actions',
    title: 'Righe dell’estratto conto',
    items: visibili.map(p => ({
      label: 'Esamina riga ' + p.riga.id,
      kind: 'riga_estratto_attivo',
      href: '#riga-bancaria-' + encodeURIComponent(p.riga.id),
    })),
  }
  const answer = id ? 'Riga dell’estratto conto attivo. Controlla la proposta nella Prima nota.'
    : 'Proposte dell’estratto conto attivo ' + righe.length + '. Pagina ' + numero + ' di ' + pagine + '.'
      + (numero < pagine ? ' Per continuare, ripeti la richiesta con «pagina ' + (numero + 1) + '».' : '')
  return { answer, lex_unified_chat: { engine: 'Prima nota IUSENTRA', renderer_blocks: [...carte, azioni] } }
}

declare global {
  interface Window {
    iusentraLexRiconciliazione?: (domanda: string) => ReturnType<typeof rispostaRiconciliazioneLex>
  }
}
