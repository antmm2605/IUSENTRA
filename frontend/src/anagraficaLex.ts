import { bozzeLex } from './bozzeLex'

type CampiAnagrafica = {
  tipo: 'PERSONA_FISICA' | 'PERSONA_GIURIDICA'
  nome?: string
  cognome?: string
  ragione_sociale?: string
  qualifica?: 'CONTROPARTE' | 'TESTIMONE'
}

export type BozzaAnagraficaLex = { area: 'cliente' | 'soggetto'; campi: CampiAnagrafica }
export const bozzeAnagraficaLex = bozzeLex<BozzaAnagraficaLex>('anagrafiche', 'clienti.scrivi')

export function interpretaAnagraficaLex(domanda: string): BozzaAnagraficaLex | string | null {
  const testo = domanda.trim()
  const inizio = /^(?:prepara|crea|aggiungi|registra) (?:un |una )?(?:nuovo )?(cliente|soggetto)\b/i.exec(testo)
  if (!inizio) return null
  const area = inizio[1].toLowerCase() as BozzaAnagraficaLex['area']
  const dettagli = testo.slice(inizio[0].length).trim()
  if (area === 'soggetto' && /^(?:pdp|penale)\s+.+?\s+come\s+.+?\s+(?:del|nel) fascicolo\b/i.test(dettagli)) return null
  const ruolo = /\s+ruolo (controparte|testimone)[.!?]?$/i.exec(dettagli)
  if (area === 'soggetto' && !ruolo) return 'Indica il ruolo della scheda, controparte o testimone. Per esempio: prepara un soggetto nome “Mario” cognome “Rossi” ruolo testimone.'
  if (area === 'cliente' && ruolo) return 'Il ruolo processuale si imposta nella scheda Soggetti e Parti. Indica se vuoi preparare un cliente o un soggetto.'
  const anagrafica = ruolo ? dettagli.slice(0, ruolo.index) : dettagli
  const fisica = /^nome\s+[“"]([^“”"\r\n]+)[”"]\s+cognome\s+[“"]([^“”"\r\n]+)[”"][.!?]?$/i.exec(anagrafica)
  const giuridica = /^ragione sociale\s+[“"]([^“”"\r\n]+)[”"][.!?]?$/i.exec(anagrafica)
  const qualifica = ruolo?.[1].toLowerCase() === 'testimone' ? 'TESTIMONE' : ruolo ? 'CONTROPARTE' : undefined
  if (fisica) {
    const [, nome, cognome] = fisica.map(campo => campo.trim())
    if (nome && cognome && nome.length <= 120 && cognome.length <= 120) {
      return { area, campi: { tipo: 'PERSONA_FISICA', nome, cognome, ...(qualifica ? { qualifica } : {}) } }
    }
  }
  if (giuridica) {
    const ragione_sociale = giuridica[1].trim()
    if (ragione_sociale && ragione_sociale.length <= 200) {
      return { area, campi: { tipo: 'PERSONA_GIURIDICA', ragione_sociale, ...(qualifica ? { qualifica } : {}) } }
    }
  }
  const esito = area === 'soggetto' ? ' ruolo controparte' : ''
  return `Indica nome e cognome separati oppure la ragione sociale, tra virgolette. Per esempio: prepara un ${area} nome “Mario” cognome “Rossi”${esito}.`
}

export function preparaAnagraficaLex(domanda: string): string | null {
  const bozza = interpretaAnagraficaLex(domanda)
  if (bozza === null) return null
  try {
    if (!bozzeAnagraficaLex.autorizzato()) return 'Il profilo attivo non può creare schede anagrafiche.'
    if (typeof bozza === 'string') return bozza
    const id = bozzeAnagraficaLex.salva(bozza)
    const percorso = bozza.area === 'cliente' ? '/clienti/nuovo' : '/soggetti/nuovo'
    return `Ho preparato la scheda. Verifica gli identificativi e completa i dati necessari nel modulo prima di salvare.\n\n[Apri la scheda da verificare](${percorso}?bozza_lex=${id})`
  } catch {
    return 'La bozza non è disponibile in questa sessione. Puoi compilare la scheda dal menu delle anagrafiche.'
  }
}
