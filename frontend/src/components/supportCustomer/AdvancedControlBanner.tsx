import { ShieldAlert } from 'lucide-react'
import { Button } from '../../ui/Button'
import type { SupportCustomerViewState } from './types'
import { advancedBannerVisible } from './uiState'

type AdvancedControlBannerProps = {
  state: SupportCustomerViewState
  onApprove: () => void
  onReject: () => void
}

/** Richiesta di controllo mouse/tastiera: consenso separato del cliente. */
export function AdvancedControlBanner({ state, onApprove, onReject }: AdvancedControlBannerProps) {
  if (!advancedBannerVisible(state)) return null
  return (
    <section className={`iu-support-customer__panel iu-support-customer__advanced${state.advancedActive ? ' iu-support-customer__advanced--active' : ''}`} id="advancedBanner" aria-labelledby="advancedBannerTitle" role="region">
      <h2 className="iu-support-customer__panel-title" id="advancedBannerTitle">
        <ShieldAlert size={17} aria-hidden="true" />
        <span>{state.advancedActive ? 'Controllo del PC attivo' : 'Richiesta di controllo del PC'}</span>
      </h2>
      <p className="iu-support-customer__text-muted">
        {state.advancedActive
          ? 'L’operatore può usare il mouse e la tastiera. Puoi revocare il controllo e tenere aperta la chat.'
          : 'L’operatore chiede di usare il mouse e la tastiera. Consenti il controllo solo se riconosci chi ti sta assistendo.'}
      </p>
      <div className="iu-support-customer__actions">
        {!state.advancedActive && <Button id="approveAdvancedBtn" type="button" tone="primary" disabled={state.advancedBusy} aria-busy={state.advancedBusy} onClick={onApprove}>
          Consenti il controllo
        </Button>}
        <Button id="rejectAdvancedBtn" type="button" tone={state.advancedActive ? 'danger' : 'neutral'} disabled={state.advancedBusy} onClick={onReject}>
          {state.advancedActive ? 'Revoca il controllo' : 'Rifiuta'}
        </Button>
      </div>
    </section>
  )
}
