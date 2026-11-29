import { useState } from 'react'
import { Check, Copy, ExternalLink, Gavel } from 'lucide-react'
import { Badge } from '../../ui/Badge'
import { Button, ButtonLink } from '../../ui/Button'
import { CORTI, citazioneSentenza, segmentiEvidenziati, type Risultato } from './ricercaUnicaDati'

const PASSO: Record<string, string> = { citazione: 'Passo che cita l’articolo', massima: 'Massima', testo: 'Dal testo della decisione' }

function etichettaCorte(corte: string) {
  return CORTI.find(c => c.valore === corte && c.valore)?.etichetta.replace(/ \(.*\)$/, '') || ''
}

/** Una sentenza come card: estremi e data di deposito, il passo che cita l'articolo (evidenziato), le azioni. */
export function SentenzaVoce({ risultato }: { risultato: Risultato }) {
  const [copiata, setCopiata] = useState<'' | 'ok' | 'errore'>('')
  const d = risultato.dettagli || {}
  const organo = String(d.organo || '').replace(/\s+—\s+/, ', sezione ')
  const materia = String(d.materia || '')
  const passo = PASSO[String(d.passo || '')] || ''
  const citazione = citazioneSentenza(risultato)
  const leggi = risultato.link || risultato.link_ufficiale
  const leggiInterno = Boolean(risultato.link) && !/^https?:/.test(risultato.link)
  function cita() {
    void navigator.clipboard?.writeText(citazione).then(() => setCopiata('ok'), () => setCopiata('errore'))
  }
  return <article className="iu-ru-voce iu-ru-sentenza" aria-label={risultato.titolo}>
    <header>
      <Gavel size={18} aria-hidden="true" />
      <div>
        <h3>{risultato.titolo}</h3>
        <p className="iu-ru-estremi">
          {[organo, risultato.data ? `depositata il ${risultato.data}` : ''].filter(Boolean).join(' · ')}
        </p>
      </div>
      {risultato.corte ? <Badge tone="info">{etichettaCorte(risultato.corte)}</Badge> : null}
    </header>
    {materia ? <p className="iu-ru-materia">Materia: {materia.toLowerCase()}</p> : null}
    {risultato.brano ? <blockquote className="iu-ru-passo">
      {passo ? <span className="iu-ru-passo-etichetta">{passo}</span> : null}
      <p>{segmentiEvidenziati(risultato.brano, d.evidenzia).map((s, i) => s.evidenziato ? <mark key={i}>{s.testo}</mark> : <span key={i}>{s.testo}</span>)}</p>
    </blockquote> : null}
    <div className="iu-ru-azioni">
      {leggi ? <ButtonLink href={leggi} {...(leggiInterno ? {} : { target: '_blank', rel: 'noreferrer' })}>Leggi la sentenza</ButtonLink> : null}
      {risultato.link_ufficiale ? <ButtonLink href={risultato.link_ufficiale} tone="neutral" target="_blank" rel="noreferrer">Fonte ufficiale <ExternalLink size={14} aria-hidden="true" /></ButtonLink> : null}
      <Button type="button" tone="neutral" onClick={cita} title={citazione}>{copiata === 'ok' ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}{copiata === 'ok' ? 'Citazione copiata' : 'Cita'}</Button>
      {copiata ? <span className="iu-ru-piccolo" role="status">{copiata === 'ok' ? citazione : `Copia non riuscita: ${citazione}`}</span> : null}
    </div>
    <p className="iu-ru-fonti">Fonti: {risultato.fonti.map(f => f.nome).join(' · ')}</p>
  </article>
}
