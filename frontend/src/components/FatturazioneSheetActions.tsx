import { useBusyActivity } from '../ui/useBusyActivity'
import { useEffect, useRef, useState } from 'react'
import { Copy, Link2, Trash2 } from 'lucide-react'
import { createFatturazionePaymentLink, deleteFatturazioneDraft } from '../fatturazioneData'
import type { FatturazioneDetail } from '../fatturazioneData'
import { Button, ButtonLink } from '../ui/Button'
import { formatEuroIt } from '../formatting'
import './FatturazioneSheetActions.css'

// Azioni della scheda parcella che vivevano nella vista storica /fatturazione/<id>:
// link di pagamento per il cliente ed eliminazione della sola bozza.
export function FatturazioneSheetActions({
  detail,
  onReloadDetail,
  onDeleted,
}: {
  detail: FatturazioneDetail
  onReloadDetail: () => Promise<void>
  onDeleted: () => Promise<void>
}) {
  const [days, setDays] = useState(30)
  const [busy, setBusy] = useState('')
  useBusyActivity(Boolean(busy), 'Aggiornamento del documento economico…')
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const [freshHref, setFreshHref] = useState('')
  const actions = detail.sheetActions
  const href = freshHref || actions.paymentLink.href
  const subject = `Link pagamento parcella ${detail.number || ''}`.trim()
  const body = href ? `Gentile ${detail.customerName || 'cliente'},\n\npuò pagare la parcella ${detail.number || ''} di ${detail.amountDisplay || ''} da questo link:\n${href}` : ''

  const sezione = useRef<HTMLElement>(null)
  const [proposta, setProposta] = useState<{ revisione: string; centesimi: number }>()
  const propostaScaduta = Boolean(proposta && proposta.revisione !== detail.revision)
  useEffect(() => {
    const applica = () => {
      const prefix = '#link-pagamento?'
      if (!window.location.hash.startsWith(prefix)) return
      const params = new URLSearchParams(window.location.hash.slice(prefix.length))
      const revisione = params.get('revisione') || ''
      const centesimi = Number(params.get('centesimi'))
      const giorni = Number(params.get('giorni'))
      if (params.get('id') !== detail.id || !/^[a-f0-9]{64}$/.test(revisione)
        || !Number.isSafeInteger(centesimi) || centesimi <= 0 || !Number.isInteger(giorni) || giorni < 1 || giorni > 90) return
      setProposta({ revisione, centesimi })
      if (revisione === detail.revision) setDays(giorni)
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
      sezione.current?.scrollIntoView()
    }
    applica()
    window.addEventListener('hashchange', applica)
    return () => window.removeEventListener('hashchange', applica)
  }, [detail.id, detail.revision])

  async function createLink() {
    if (busy || propostaScaduta) return
    setBusy('link')
    setMessage(null)
    const result = await createFatturazionePaymentLink(detail.id, days, proposta)
    setBusy('')
    setMessage({ ok: result.ok, text: result.message })
    if (result.ok) {
      setProposta(undefined)
      setFreshHref(result.paymentHref)
      await onReloadDetail()
    }
  }

  async function copyLink() {
    if (!href) return
    try {
      await navigator.clipboard.writeText(href)
      setMessage({ ok: true, text: 'Link copiato negli appunti.' })
    } catch {
      setMessage({ ok: false, text: 'Copia non riuscita: seleziona il link e copialo a mano.' })
    }
  }

  async function removeDraft() {
    if (!window.confirm(`Eliminare la bozza ${detail.number || ''}? L'operazione non è reversibile.`)) return
    setBusy('delete')
    const result = await deleteFatturazioneDraft(detail.id, detail.revision)
    setBusy('')
    setMessage({ ok: result.ok, text: result.message })
    if (result.ok) await onDeleted()
  }

  if (!actions.paymentLink.canCreate && !href && !actions.canDelete && !proposta) return null

  return (
    <section ref={sezione} className="iu-fatt-sheet-actions" aria-label="Pagamento online e bozza">
      {proposta ? <p role="status">{propostaScaduta
        ? 'La proposta di link di Lex è scaduta. Verifica una nuova richiesta.'
        : 'Importo residuo proposto da Lex ' + formatEuroIt(proposta.centesimi / 100) + '.'}</p> : null}
      {propostaScaduta ? <Button type="button" tone="neutral" onClick={() => setProposta(undefined)}>Chiudi proposta Lex</Button> : null}
      {actions.paymentLink.canCreate || href ? (
        <div className="iu-fatt-sheet-actions__block">
          <h3><Link2 size={16} aria-hidden="true" /> Pagamento online</h3>
          {href ? (
            <>
              <p className="iu-fatt-sheet-actions__link">
                <a href={href} target="_blank" rel="noopener noreferrer">{href}</a>
                {actions.paymentLink.expiresAt ? <small>Valido fino al {actions.paymentLink.expiresAt.split('-').reverse().join('/')}</small> : null}
              </p>
              <div className="iu-fatt-sheet-actions__row">
                <Button type="button" tone="neutral" onClick={() => void copyLink()}><Copy size={15} aria-hidden="true" /> Copia link</Button>
                <ButtonLink href={`mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`} tone="neutral">Invia per email</ButtonLink>
                <ButtonLink href={`https://wa.me/?text=${encodeURIComponent(body)}`} tone="neutral" target="_blank" rel="noopener noreferrer">WhatsApp</ButtonLink>
              </div>
            </>
          ) : <p>Nessun link attivo: crealo per far pagare il cliente con carta dalla pagina pubblica dello studio.</p>}
          {actions.paymentLink.canCreate ? (
            <div className="iu-fatt-sheet-actions__row">
              <label>
                Validità (giorni)
                <input type="number" min={1} max={90} value={days} onChange={(event) => { const value = Number(event.currentTarget.value) || 30; setDays(value) }} />
              </label>
              <Button type="button" tone="primary" disabled={busy === 'link' || propostaScaduta} onClick={() => void createLink()}>
                {busy === 'link' ? 'Creazione…' : href ? 'Rinnova link' : 'Crea link di pagamento'}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
      {actions.canDelete ? (
        <div className="iu-fatt-sheet-actions__block">
          <h3><Trash2 size={16} aria-hidden="true" /> Bozza</h3>
          <p>La bozza non è ancora un documento fiscale e si può eliminare.</p>
          <Button type="button" tone="danger" disabled={busy === 'delete'} onClick={() => void removeDraft()}>
            {busy === 'delete' ? 'Eliminazione…' : 'Elimina bozza'}
          </Button>
        </div>
      ) : null}
      {message ? <p className={message.ok ? 'iu-fatt-sheet-actions__msg' : 'iu-fatt-sheet-actions__msg is-error'} role="status">{message.text}</p> : null}
    </section>
  )
}
