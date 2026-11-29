import { useState } from 'react'
import { BookOpen, ExternalLink, FileText, Gavel, Landmark, Library, ScrollText } from 'lucide-react'
import { Badge } from '../../ui/Badge'
import { Button, ButtonLink } from '../../ui/Button'
import { ArticoliAtto } from './ArticoliAtto'
import { SentenzaVoce } from './SentenzaVoce'
import { TestoArticolo } from './TestoArticolo'
import { CORTI, type Risultato } from './ricercaUnicaDati'

const ICONE = { norme: BookOpen, sentenze: Gavel, prassi: ScrollText, gazzetta: Landmark, schede: Library, modelli: FileText }

function etichettaCorte(corte: string) {
  return CORTI.find(c => c.valore === corte && c.valore)?.etichetta.replace(/ \(.*\)$/, '') || ''
}

/** Una voce dei risultati: atto (con «Sfoglia gli articoli»), articolo (con il testo vigente), sentenza, prassi… */
export function RisultatoVoce({ risultato, apriTesto = false }: { risultato: Risultato; apriTesto?: boolean }) {
  if (risultato.tipo === 'sentenze') return <SentenzaVoce risultato={risultato} />
  return <VoceGenerica risultato={risultato} apriTesto={apriTesto} />
}

function VoceGenerica({ risultato, apriTesto }: { risultato: Risultato; apriTesto: boolean }) {
  const [sfoglia, setSfoglia] = useState(false)
  const [testo, setTesto] = useState(apriTesto)
  const Icona = ICONE[risultato.tipo] || FileText
  const d = risultato.dettagli || {}
  const atto = d.genere === 'atto'
  const articolo = d.genere === 'articolo'
  const interno = risultato.link && !/^https?:/.test(risultato.link)
  return <article className={`iu-ru-voce iu-ru-voce--${risultato.tipo}${articolo ? ' iu-ru-voce--articolo' : ''}`}>
    <header>
      <Icona size={18} aria-hidden="true" />
      <div>
        <h3>{risultato.titolo}</h3>
        <p className="iu-ru-estremi">{[risultato.estremi, risultato.tipo !== 'norme' ? risultato.data : ''].filter(Boolean).join(' · ')}</p>
      </div>
      {risultato.corte ? <Badge tone="info">{etichettaCorte(risultato.corte)}</Badge> : null}
    </header>
    {risultato.brano && !articolo ? <p className="iu-ru-brano">{risultato.brano}</p> : null}
    {d.altri_titoli?.length ? <p className="iu-ru-piccolo">Stesso atto, presente anche come: {d.altri_titoli.join(' · ')}</p> : null}
    <p className="iu-ru-fonti">Fonti: {risultato.fonti.map(f => f.nome).join(' · ')}</p>
    <div className="iu-ru-azioni">
      {atto && d.sfogliabile && d.act_id ? <Button type="button" aria-expanded={sfoglia} onClick={() => setSfoglia(v => !v)}>{sfoglia ? 'Chiudi l’elenco degli articoli' : `Sfoglia gli articoli (${Number(d.articoli || 0).toLocaleString('it-IT')})`}</Button> : null}
      {articolo && d.article_id ? <Button type="button" aria-expanded={testo} onClick={() => setTesto(v => !v)}>{testo ? 'Nascondi il testo' : 'Leggi il testo vigente'}</Button> : null}
      {!articolo && interno ? <ButtonLink href={risultato.link} tone="neutral">{atto ? 'Apri in «Codici e leggi»' : 'Apri'}</ButtonLink> : null}
      {!articolo && risultato.link_ufficiale ? <ButtonLink href={risultato.link_ufficiale} tone="neutral" target="_blank" rel="noreferrer">Fonte ufficiale <ExternalLink size={14} aria-hidden="true" /></ButtonLink> : null}
      {!articolo && !interno && risultato.link && risultato.link !== risultato.link_ufficiale ? <ButtonLink href={risultato.link} tone="neutral" target="_blank" rel="noreferrer">Testo integrale <ExternalLink size={14} aria-hidden="true" /></ButtonLink> : null}
    </div>
    {articolo && testo && d.article_id ? <TestoArticolo articleId={d.article_id} link={risultato.link} linkUfficiale={risultato.link_ufficiale} /> : null}
    {atto && sfoglia && d.act_id ? <ArticoliAtto actId={d.act_id} vista={String(d.vista || 'vigenti')} nomeAtto={risultato.titolo} /> : null}
  </article>
}
