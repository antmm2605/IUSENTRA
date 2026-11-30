import { useEffect, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { ButtonLink } from '../../ui/Button'
import { testoArticolo, type TestoArticolo as Testo } from './ricercaUnicaDati'

function dataIt(valore?: string) {
  return valore && /^\d{4}-\d{2}-\d{2}/.test(valore) ? valore.slice(0, 10).split('-').reverse().join('/') : ''
}

/** Testo vigente dell'articolo, come in «Codici e leggi» (lettura preparata, commi, note di aggiornamento). */
export function TestoArticolo({ articleId, link, linkUfficiale }: { articleId: number; link: string; linkUfficiale: string }) {
  const [testo, setTesto] = useState<Testo | null>(null)
  const [errore, setErrore] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setTesto(null); setErrore('')
    testoArticolo(articleId, controller.signal).then(setTesto).catch(() => { if (!controller.signal.aborted) setErrore('Il testo dell’articolo non è disponibile. Aprilo in «Codici e leggi».') })
    return () => controller.abort()
  }, [articleId])
  if (errore) return <p role="alert" className="iu-ru-avviso">{errore}</p>
  if (!testo) return <p role="status" className="iu-ru-attesa">Apertura del testo vigente…</p>
  const verificato = dataIt(testo.verified_as_of)
  return <div className="iu-ru-testo" aria-label={`Testo dell’articolo ${testo.number}`}>
    {testo.aggiornamento_note?.etichetta ? <p className="iu-ru-nota">{testo.aggiornamento_note.etichetta}</p> : null}
    {testo.refusi_fonte?.map(r => <p key={`${r.comma}-${r.stampato}`} role="note" className="iu-ru-avviso"><strong>Refuso nella fonte ufficiale.</strong> {r.nota}</p>)}
    {testo.commi && testo.commi.length > 1 ? <>
      {testo.intestazione_lettura ? <p>{testo.intestazione_lettura}</p> : null}
      <ol className="iu-ru-commi">{testo.commi.map((comma, i) => <li key={`${i}-${comma.numero}`}><span className="iu-ru-comma">{comma.numero}.</span> {comma.testo}</li>)}</ol>
    </> : <p className="iu-ru-testo-continuo">{testo.text_lettura || testo.text}</p>}
    {testo.note_aggiornamento ? <details className="iu-ru-note">
      <summary>{testo.aggiornamento_note?.etichetta ? 'Note di aggiornamento di Normattiva' : 'Attenzione: Normattiva riporta note di aggiornamento che possono modificare il testo. Leggile prima di citarlo'}</summary>
      <p>{testo.note_aggiornamento}</p>
    </details> : null}
    <div className="iu-ru-azioni">
      <ButtonLink href={link} tone="neutral">Apri in «Codici e leggi»: note e sentenze sull’articolo</ButtonLink>
      {linkUfficiale ? <ButtonLink href={linkUfficiale} tone="neutral" target="_blank" rel="noreferrer">Normattiva <ExternalLink size={14} aria-hidden="true" /></ButtonLink> : null}
      {verificato ? <span className="iu-ru-piccolo">Testo verificato al {verificato}</span> : null}
    </div>
  </div>
}
