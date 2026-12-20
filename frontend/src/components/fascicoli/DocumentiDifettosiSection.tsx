import { AlertTriangle } from 'lucide-react'
import { Badge } from '../dashboard'

export interface DocumentoDifettoso {
  nome: string
  percorso: string
  codice: string
  descrizione: string
  causa: string
  recuperabile: boolean
  dataFile: string
  rilevatoIl: string
  dettaglio?: string
}

export interface IntegritaDocumenti {
  ultimoControllo: string
  difetti: DocumentoDifettoso[]
}

// I documenti del fascicolo che il controllo notturno dell'integrità ha trovato
// difettosi (non leggibili dall'app, non decifrabili, vuoti o diversi
// dall'impronta registrata), con la data del file e la causa probabile.
// Il controllo non modifica i documenti: qui si legge solo il suo registro.
export function DocumentiDifettosiSection({ integrita }: { integrita?: IntegritaDocumenti | null }) {
  const difetti = integrita?.difetti ?? []
  if (!difetti.length) return null
  return (
    <div className="iu-fas-letture__anomalie" aria-label="Documenti difettosi del fascicolo">
      <h5><AlertTriangle size={14}/> Documenti difettosi ({difetti.length})</h5>
      <ul>
        {difetti.map((difetto) => (
          <li className="is-warning" key={difetto.percorso}>
            <div className="iu-fas-letture__anomalia-testo">
              <Badge tone={difetto.recuperabile ? 'warning' : 'danger'}>{difetto.recuperabile ? 'Recuperabile' : 'Da sistemare'}</Badge>
              <b>{difetto.nome}</b>
              <span>{difetto.descrizione}</span>
              <p>Causa probabile: {difetto.causa}</p>
              <small>File del {difetto.dataFile || 'data non nota'} · rilevato il {difetto.rilevatoIl || '—'}{difetto.dettaglio ? ` · ${difetto.dettaglio}` : ''}</small>
            </div>
          </li>
        ))}
      </ul>
      {integrita?.ultimoControllo ? <small>Ultimo controllo dell'integrità: {integrita.ultimoControllo}</small> : null}
    </div>
  )
}
