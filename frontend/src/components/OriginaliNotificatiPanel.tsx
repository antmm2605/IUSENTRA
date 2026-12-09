import { useCallback, useEffect, useRef, useState } from 'react'
import { Download, FileCheck2, FileText, RefreshCw } from 'lucide-react'
import { caricaOriginaliPagina, oraInvioIt, type OriginaleNotificato } from '../originaliNotificatiData'

const actionClasses = 'inline-flex min-h-9 max-w-full items-center justify-center gap-2 whitespace-normal rounded-md border border-[var(--border-color,#dbe2eb)] px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-wait disabled:opacity-60'
const detailClasses = 'grid gap-1 sm:grid-cols-[minmax(6rem,1fr)_minmax(0,4fr)] sm:gap-2'

export function OriginaliNotificatiPanel({fascicoloId, active, revision}: {
  fascicoloId: string, active: boolean, revision?: unknown,
}) {
  const [items, setItems] = useState<OriginaleNotificato[]>([])
  const [nextOffset, setNextOffset] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  const generation = useRef(0)
  const attemptedOffset = useRef(0)
  const load = useCallback(async (offset: number) => {
    attemptedOffset.current = offset
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const current = ++generation.current
    setLoading(true)
    setError('')
    try {
      const page = await caricaOriginaliPagina(fascicoloId, offset, controller.signal)
      if (controller.signal.aborted || generation.current !== current) return
      setItems(previous => offset === 0 ? page.items : [...new Map(
        [...previous, ...page.items].map(item => [item.id, item] as const),
      ).values()])
      setNextOffset(page.nextOffset)
      setHasMore(page.hasMore)
      setLoaded(true)
    } catch (caught) {
      if (!controller.signal.aborted && generation.current === current) {
        setError(caught instanceof Error ? caught.message : 'Consultazione degli originali notificati non riuscita.')
      }
    } finally {
      if (generation.current === current) setLoading(false)
    }
  }, [fascicoloId])
  useEffect(() => {
    request.current?.abort()
    generation.current += 1
    setItems([])
    setLoaded(false)
    setError('')
    setHasMore(false)
    setNextOffset(0)
    if (active) void load(0)
    return () => { request.current?.abort(); generation.current += 1 }
  }, [fascicoloId, active, revision, load])
  if (!active) return null
  return <section className="iu-originali-notificati mt-4 min-w-0 border-t border-[var(--border-color,#dbe2eb)] pt-4" aria-label="Originali notificati">
    <header className="flex flex-wrap items-center justify-between gap-3"><h3 className="m-0 inline-flex items-center gap-2 text-base"><FileCheck2 size={17}/> Originali notificati</h3>
      <button className={actionClasses} type="button" onClick={() => void load(0)} disabled={loading} aria-label="Aggiorna originali notificati"><RefreshCw size={15}/> Aggiorna</button></header>
    <p className="iu-originali-notificati__intro my-3 text-sm leading-relaxed text-[var(--text-muted,#526077)]">Documenti conservati nella versione inviata, con i riferimenti della PEC e dei destinatari. Le ricevute e il deposito della prova si consultano nel presidio della notifica.</p>
    {error ? <div role="alert" className="iu-originali-notificati__error my-3 rounded-md border border-[var(--color-danger,#b42318)] p-3"><p>{error}</p><button className={actionClasses} type="button" disabled={loading} onClick={() => void load(attemptedOffset.current)}>Riprova consultazione</button></div> : null}
    {loading ? <p role="status">Caricamento degli originali notificati…</p> : null}
    {loaded && !items.length && !hasMore && !loading && !error ? <p>Non sono presenti originali notificati registrati con i riferimenti di invio.</p> : null}
    <div className="iu-originali-notificati__list my-3 grid gap-3">{items.map(item => <article className="min-w-0 rounded-lg border border-[var(--border-color,#dbe2eb)] p-3 [overflow-wrap:anywhere]" key={item.id}>
      <div className="iu-originali-notificati__title flex flex-wrap items-start justify-between gap-3"><strong className="min-w-0 basis-full sm:basis-auto">{item.displayName}</strong>
        <div className="flex min-w-0 flex-wrap gap-2"><a className={actionClasses} href={item.downloadPath} download={item.filename}><Download size={15}/> Scarica originale</a>
          <a className={actionClasses} href={item.accompanyingPdfPath} download><FileText size={15}/> Scheda dell’invio</a></div></div>
      <dl className="my-3 grid gap-2 text-sm"><div className={detailClasses}><dt className="font-semibold">Notifica</dt><dd className="m-0 min-w-0">{item.notificationId || 'Riferimento non disponibile'}</dd></div>
        {item.sent.map((sent, index) => <div className={detailClasses} key={sent.messageId + ':' + sent.recipientPec + ':' + index}>
          <dt className="font-semibold">{sent.recipientName || 'Destinatario'}</dt>
          <dd className="m-0 min-w-0"><span className="block">{sent.recipientPec}{sent.fiscalId ? ' · C.F. ' + sent.fiscalId : ''}</span>
            <span className="block">Invio del {oraInvioIt(sent.sentAt)} · ora italiana</span>
            <span className="block">PEC mittente: {sent.senderPec}</span>
            <span className="block">Message-ID: {sent.messageId}</span></dd></div>)}
      </dl>
      {item.publicationPending ? <p role="status">Invio registrato; allineamento del presidio da completare.</p> : null}
      <a className="inline-flex min-h-9 items-center text-sm underline underline-offset-2" href={'/fascicoli/' + encodeURIComponent(fascicoloId) + '#comunicazioni-notifica'}>Consulta ricevute e presidio</a>
    </article>)}</div>
    {hasMore ? <button className={actionClasses} type="button" disabled={loading} onClick={() => void load(nextOffset)}>Carica altri originali notificati</button> : null}
  </section>
}
