import { useEffect, useMemo, useState } from 'react'
import { Button } from '../../ui/Button'
import { filtraArticoli, indiceAtto, type VoceArticolo } from './ricercaUnicaDati'
import { TestoArticolo } from './TestoArticolo'

const PAGINA = 80

/** «Sfoglia gli articoli»: elenco completo dell'atto, filtrato subito per numero o parola della rubrica. */
export function ArticoliAtto({ actId, vista, nomeAtto, filtroIniziale = '' }: { actId: number; vista: string; nomeAtto: string; filtroIniziale?: string }) {
  const [articoli, setArticoli] = useState<VoceArticolo[] | null>(null)
  const [errore, setErrore] = useState('')
  const [filtro, setFiltro] = useState(filtroIniziale)
  const [aperto, setAperto] = useState(0)
  const [mostrati, setMostrati] = useState(PAGINA)
  useEffect(() => {
    const controller = new AbortController()
    indiceAtto(actId, controller.signal).then(d => setArticoli(d.articoli)).catch(() => { if (!controller.signal.aborted) setErrore('L’elenco degli articoli non è disponibile in questo momento.') })
    return () => controller.abort()
  }, [actId])
  const trovati = useMemo(() => (articoli ? filtraArticoli(articoli, filtro) : []), [articoli, filtro])
  useEffect(() => { setMostrati(PAGINA) }, [filtro])
  const idFiltro = `iu-ru-filtro-${actId}`
  return <section className="iu-ru-articoli" aria-label={`Articoli di ${nomeAtto}`}>
    <label htmlFor={idFiltro}>Trova l’articolo: numero (186, 126 bis) o parola della rubrica (patente, alcool, velocità)</label>
    <input id={idFiltro} type="search" value={filtro} onChange={e => setFiltro(e.target.value)} autoComplete="off" placeholder="Es. 186 oppure patente" />
    {errore ? <p role="alert" className="iu-ru-avviso">{errore}</p> : !articoli ? <p role="status" className="iu-ru-attesa">Caricamento degli articoli…</p> : <>
      <p role="status" className="iu-ru-piccolo">{filtro ? `${trovati.length.toLocaleString('it-IT')} ${trovati.length === 1 ? 'articolo' : 'articoli'} su ${articoli.length.toLocaleString('it-IT')}` : `${articoli.length.toLocaleString('it-IT')} articoli`}</p>
      {!trovati.length ? <p>Nessun articolo con questo numero o con questa parola nella rubrica.</p> : null}
      <ul className="iu-ru-elenco-articoli">
        {trovati.slice(0, mostrati).map(a => <li key={a.id}>
          <button type="button" aria-expanded={aperto === a.id} onClick={() => setAperto(aperto === a.id ? 0 : a.id)}>
            <span className="iu-ru-numero">Art. {a.numero}</span><span>{a.rubrica || 'Senza rubrica'}</span>
          </button>
          {aperto === a.id ? <TestoArticolo articleId={a.id} link={`/ricerca-legale/codici?vista=${vista}&act=${actId}&article=${encodeURIComponent(a.numero)}`} linkUfficiale="" /> : null}
        </li>)}
      </ul>
      {trovati.length > mostrati ? <Button tone="neutral" type="button" onClick={() => setMostrati(n => n + PAGINA)}>Mostra altri articoli ({(trovati.length - mostrati).toLocaleString('it-IT')})</Button> : null}
    </>}
  </section>
}
