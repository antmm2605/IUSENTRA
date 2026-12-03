import { Suspense, lazy, useState } from 'react'
import { createPortal } from 'react-dom'
import { BadgeCheck } from 'lucide-react'

// La finestra (lettore, riquadri, caratteri) si carica solo quando l'avvocato preme «Attesta».
const AttestazioneConformitaFinestra = lazy(() => import('./AttestazioneConformita'))

/** Pulsante «Attesta» del documento: apre l'attestazione di conformità da scrivere sul PDF e firmare. */
export function AttestazioneConformitaAzione({ action, documento, documentoId, onDone, onError }: {
  action: string
  documento: string
  documentoId: string
  onDone?: (message?: string) => void
  onError?: (message: string) => void
}) {
  const [guida] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    const impronta = params.get('impronta_attestazione') || ''
    return params.get('attesta_documento') === documentoId && /^[a-f0-9]{64}$/.test(impronta) ? impronta : ''
  })
  const [aperta, setAperta] = useState(Boolean(guida))
  const actionGuidata = guida
    ? `${action}${action.includes('?') ? '&' : '?'}impronta=${encodeURIComponent(guida)}`
    : action
  return (
    <>
      <button className="iu-fas-post iu-fas-post--secondary" type="button" onClick={() => setAperta(true)} title="Scrivi l’attestazione di conformità sul PDF e firmalo">
        <BadgeCheck size={14}/><span>Attesta</span>
      </button>
      {/* Fuori dalla riga del documento: la finestra non eredita gli stili delle azioni e non sparisce se la riga si chiude. */}
      {aperta ? createPortal(
        <Suspense fallback={<span role="status">Apro il documento…</span>}>
          <AttestazioneConformitaFinestra action={actionGuidata} documento={documento} onChiudi={() => setAperta(false)} onDone={onDone} onError={onError}/>
        </Suspense>, document.body,
      ) : null}
    </>
  )
}
