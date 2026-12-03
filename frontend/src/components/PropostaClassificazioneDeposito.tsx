import { useState } from 'react'

type Documento = { id: string; nome: string; ruolo: string; descrizione: string; tipologia?: string }
type Scelta = { ruolo: string; descrizione: string; tipologia: string; revision: string }

export function PropostaClassificazioneDeposito({ documenti, salva }: {
  documenti: Documento[]
  salva: (id: string, scelta: Scelta) => Promise<void>
}) {
  const [proposta] = useState(() => new URLSearchParams(window.location.search))
  const [inCorso, setInCorso] = useState(false)
  const [salvato, setSalvato] = useState(false)
  const [messaggio, setMessaggio] = useState('')
  const id = proposta.get('lex_documento')
  const ruolo = proposta.get('lex_ruolo') || ''
  const revision = proposta.get('lex_revisione') || ''
  const doc = documenti.find(documento => documento.id === id)
  if (!id || !ruolo || !/^[a-f0-9]{64}$/.test(revision)) return null
  if (!doc) return <p role="status">Il documento della proposta non è più presente nel fascicolo.</p>

  async function conferma(documento: Documento) {
    setInCorso(true)
    setMessaggio('')
    try {
      await salva(documento.id, {
        ruolo, revision, descrizione: documento.descrizione,
        tipologia: ruolo === 'allegato' ? documento.tipologia || 'ALTRI DOCUMENTI' : '',
      })
      setSalvato(true)
      setMessaggio('Classificazione registrata.')
    } catch (errore) {
      setMessaggio(errore instanceof Error ? errore.message : 'Classificazione non registrata.')
    } finally {
      setInCorso(false)
    }
  }

  return (
    <section className="iu-pat-esito" aria-label="Classificazione proposta">
      <p><strong>{doc.nome}</strong> · Ruolo registrato {doc.ruolo} · Ruolo proposto {ruolo}</p>
      {!salvato ? <button className="iu-pat-primario" type="button" disabled={inCorso} onClick={() => void conferma(doc)}>
        Conferma classificazione
      </button> : null}
      {messaggio ? <p role="status">{messaggio}</p> : null}
    </section>
  )
}
