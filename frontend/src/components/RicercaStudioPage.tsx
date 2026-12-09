import { useBusyActivity } from '../ui/useBusyActivity'
import {
  BookOpen,
  BriefcaseBusiness,
  CalendarDays,
  CheckCircle2,
  ClipboardCheck,
  Clock3,
  Command,
  Copy,
  DatabaseZap,
  FileText,
  FolderOpen,
  Grid2X2,
  History,
  Inbox,
  Keyboard,
  Loader2,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Star,
  UsersRound,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import {
  emptyStudioSearchPayload,
  formatLastIndexed,
  loadStudioSearchStats,
  reindexStudioSearch,
  ricercheRecenti,
  ricordaRicerca,
  searchStudio,
  type SearchType,
  type StudioSearchFilter,
  type StudioSearchPayload,
  type StudioSearchResult,
  type StudioSearchStats,
} from '../searchData'

const filters: StudioSearchFilter[] = [
  { key: 'all', label: 'Tutto', icon: <Grid2X2 size={15} /> },
  { key: 'fascicoli', label: 'Fascicoli', icon: <FolderOpen size={15} /> },
  { key: 'clienti', label: 'Clienti', icon: <UsersRound size={15} /> },
  { key: 'scadenze', label: 'Scadenze', icon: <Clock3 size={15} /> },
  { key: 'agenda', label: 'Agenda', icon: <CalendarDays size={15} /> },
  { key: 'documenti', label: 'Documenti', icon: <FileText size={15} /> },
  { key: 'comunicazioni', label: 'Comunicazioni', icon: <Inbox size={15} /> },
  { key: 'economia', label: 'Economia', icon: <ClipboardCheck size={15} /> },
  { key: 'telematico', label: 'Telematico', icon: <Send size={15} /> },
]

const typeLabels: Record<Exclude<SearchType, 'all'>, string> = {
  fascicoli: 'Fascicolo',
  clienti: 'Cliente',
  scadenze: 'Scadenza',
  agenda: 'Agenda',
  documenti: 'Documento',
  comunicazioni: 'Comunicazione',
  economia: 'Economia',
  telematico: 'Telematico',
}

const typeIcons: Record<Exclude<SearchType, 'all'>, ReactNode> = {
  fascicoli: <FolderOpen size={16} />,
  clienti: <UsersRound size={16} />,
  scadenze: <Clock3 size={16} />,
  agenda: <CalendarDays size={16} />,
  documenti: <FileText size={16} />,
  comunicazioni: <Inbox size={16} />,
  economia: <ClipboardCheck size={16} />,
  telematico: <Send size={16} />,
}

const suggestions = ['N.RG 139/2023', 'fattura proforma', 'deposito memoria', 'PEC cancelleria']

type RicercaStudioPageProps = {
  initialQuery?: string
  canManageIndex?: boolean
}

export function RicercaStudioPage({ initialQuery = '', canManageIndex = false }: RicercaStudioPageProps) {
  const [query, setQuery] = useState(initialQuery)
  const [initialFilters] = useState(() => new URLSearchParams(window.location.search))
  const initialType = initialFilters.get('type') || 'all'
  const risultatoIniziale = initialFilters.get('risultato') || ''
  const limiteRichiesto = Number(initialFilters.get('limite'))
  const limite = Number.isInteger(limiteRichiesto) && limiteRichiesto >= 40 && limiteRichiesto <= 100
    ? limiteRichiesto : 40

  const [activeFilter, setActiveFilter] = useState(initialType)
  const [fascicoloId, setFascicoloId] = useState(initialFilters.get('fascicolo') || '')
  const [payload, setPayload] = useState<StudioSearchPayload>(emptyStudioSearchPayload)
  const [stats, setStats] = useState<StudioSearchStats | null>(emptyStudioSearchPayload.stats)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  useBusyActivity(loading, 'Ricerca nello studio…')
  const [isIndexing, setIsIndexing] = useState(false)
  useBusyActivity(isIndexing, 'Aggiornamento dell’indice dello studio…')
  const [copied, setCopied] = useState(false)
  const [reindexNotice, setReindexNotice] = useState('')
  const [recenti, setRecenti] = useState<string[]>(() => ricercheRecenti())
  const inputRef = useRef<HTMLInputElement>(null)

  const results = payload.results
  const activeResult = useMemo(() => {
    if (!results.length) return null
    return results.find((item) => item.id === selectedId) ?? results[0]
  }, [results, selectedId])

  useEffect(() => {
    if (!canManageIndex) { setStats(null); return }
    let alive = true
    loadStudioSearchStats().then((nextStats) => {
      if (alive) setStats(nextStats)
    }).catch(() => { if (alive) setStats(null) })
    return () => {
      alive = false
    }
  }, [canManageIndex])

  useEffect(() => {
    const value = query.trim()
    if (!value) {
      setPayload(emptyStudioSearchPayload)
      setSelectedId(null)
      return
    }

    let alive = true
    const timer = window.setTimeout(() => {
      setLoading(true)
      searchStudio(value, activeFilter, limite, fascicoloId)
        .then((nextPayload) => {
          if (!alive) return
          setPayload(nextPayload)
          setStats(nextPayload.stats)
          const selezionato = value === initialQuery.trim() && activeFilter === initialType
            && fascicoloId === (initialFilters.get('fascicolo') || '')
            ? nextPayload.results.find(item => item.id === risultatoIniziale) : undefined
          setSelectedId(selezionato?.id ?? nextPayload.results[0]?.id ?? null)
          if (nextPayload.results.length) setRecenti(ricordaRicerca(value))
        })
        .finally(() => {
          if (alive) setLoading(false)
        })
    }, 180)

    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [activeFilter, query, fascicoloId, initialFilters, initialQuery, initialType, limite, risultatoIniziale])

  useEffect(() => {
    const handleShortcut = (event: globalThis.KeyboardEvent) => {
      const isSearchShortcut = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k'
      if (isSearchShortcut) {
        event.preventDefault()
        inputRef.current?.focus()
      }
      if (event.key === 'Escape') setQuery('')
    }

    window.addEventListener('keydown', handleShortcut)
    return () => window.removeEventListener('keydown', handleShortcut)
  }, [])

  const handleKeyboard = (event: KeyboardEvent<HTMLElement>) => {
    if (!results.length) return
    const currentIndex = Math.max(0, results.findIndex((item) => item.id === activeResult?.id))
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setSelectedId(results[Math.min(results.length - 1, currentIndex + 1)].id)
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      setSelectedId(results[Math.max(0, currentIndex - 1)].id)
    }
    if (event.key === 'Enter' && activeResult?.href) {
      window.location.href = activeResult.href
    }
  }

  const handleReindex = async () => {
    setIsIndexing(true)
    setReindexNotice('')
    try {
      const nextStats = await reindexStudioSearch()
      setStats(nextStats)
      setReindexNotice('Ricerca aggiornata con gli ultimi dati dello studio.')
      if (query.trim()) setPayload(await searchStudio(query.trim(), activeFilter, 40, fascicoloId))
    } catch (error) {
      setReindexNotice(error instanceof Error ? error.message : 'Aggiornamento della ricerca non riuscito.')
    } finally {
      setIsIndexing(false)
    }
  }

  const handleCopyLink = async () => {
    const href = activeResult?.href
    if (!href) return
    const absolute = new URL(href, window.location.origin).toString()
    await navigator.clipboard?.writeText(absolute)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1400)
  }

  return (
    <main className="iu-search-page" aria-label="Ricerca Studio" onKeyDown={handleKeyboard}>
      <Hero stats={stats} />

      <div className="iu-search-layout">
        <section className="iu-search-card" aria-label="Motore di ricerca dello studio">
          <SearchBox
            refElement={inputRef}
            value={query}
            onChange={setQuery}
            placeholder="Cerca RG, cliente, codice fiscale, documento, scadenza, fattura..."
          />

          <FilterBar active={activeFilter} onChange={setActiveFilter} />
          {activeFilter !== 'all' && !Object.hasOwn(typeLabels, activeFilter) ? (
            <p className="iu-search-notice">Tipo di risultato: {activeFilter}</p>
          ) : null}
          {fascicoloId ? <p className="iu-search-notice">
            Ricerca nel fascicolo {fascicoloId}{' '}
            <button type="button" className="iu-search-ghost" onClick={() => setFascicoloId('')}>Rimuovi filtro fascicolo</button>
          </p> : null}

          <SearchMeta
            query={query}
            count={payload.total}
            tookMs={payload.tookMs}
            loading={loading}
            indexing={isIndexing}
            canReindex={stats !== null}
            onReindex={handleReindex}
            recenti={recenti}
            onRecente={setQuery}
          />
          {reindexNotice ? <p className="iu-search-notice" role="status">{reindexNotice}</p> : null}

          <ResultsArea
            query={query}
            results={results}
            activeId={activeResult?.id ?? null}
            loading={loading}
            error={payload.error}
            indexingRequired={payload.indexingRequired}
            canReindex={stats !== null}
            onSelect={setSelectedId}
            onSuggestionClick={setQuery}
          />
        </section>

        <PreviewPanel
          result={activeResult}
          hasQuery={Boolean(query.trim())}
          copied={copied}
          onCopyLink={handleCopyLink}
        />
      </div>
    </main>
  )
}

function Hero({ stats }: { stats: StudioSearchStats | null }) {
  return (
    <section className="iu-search-hero">
      <div className="iu-search-hero__content">
        <span className="iu-search-hero__eyebrow">
          <Search size={14} />
          Ricerca Studio
        </span>
        <h1>Trova tutto ciò che serve allo studio</h1>
        <p>Fascicoli, clienti, scadenze, documenti, comunicazioni, economia e dati telematici in un unico punto.</p>
      </div>
      <div className="iu-search-hero__badges" aria-label="Stato ricerca studio">
        {stats ? <>
          <StatusBadge icon={<DatabaseZap size={14} />} label={`${stats.total} voci nell’indice`} />
          <StatusBadge icon={<ShieldCheck size={14} />} label={stats.ftsEnabled ? 'Indice avanzato attivo' : 'Ricerca dello studio'} />
          <StatusBadge icon={<CheckCircle2 size={14} />} label={formatLastIndexed(stats.lastIndexedAt)} muted />
        </> : <StatusBadge icon={<ShieldCheck size={14} />} label="Risultati consultabili con il tuo profilo" />}
      </div>
    </section>
  )
}

function StatusBadge({ icon, label, muted }: { icon: ReactNode; label: string; muted?: boolean }) {
  return (
    <span className={`iu-search-status ${muted ? 'is-muted' : ''}`}>
      {icon}
      {label}
    </span>
  )
}

function SearchBox({
  refElement,
  value,
  onChange,
  placeholder,
}: {
  refElement: RefObject<HTMLInputElement | null>
  value: string
  onChange: (value: string) => void
  placeholder: string
}) {
  return (
    <label className="iu-search-box">
      <Search className="iu-search-box__icon" size={23} />
      <input
        ref={refElement}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        aria-label="Cerca nello studio"
      />
      {value ? (
        <button type="button" className="iu-search-box__clear" onClick={() => onChange('')} aria-label="Cancella ricerca">
          <X size={16} />
        </button>
      ) : (
        <span className="iu-search-box__hint">Cerca</span>
      )}
    </label>
  )
}

function FilterBar({ active, onChange }: { active: string; onChange: (filter: SearchType) => void }) {
  return (
    <div className="iu-search-filterbar" role="tablist" aria-label="Filtra risultati">
      {filters.map((filter) => (
        <button
          key={filter.key}
          type="button"
          className={`iu-search-chip ${active === filter.key ? 'is-active' : ''}`}
          onClick={() => onChange(filter.key)}
          role="tab"
          aria-selected={active === filter.key}
        >
          {filter.icon}
          {filter.label}
        </button>
      ))}
    </div>
  )
}

function SearchMeta({
  query,
  count,
  tookMs,
  loading,
  indexing,
  canReindex,
  onReindex,
  recenti,
  onRecente,
}: {
  query: string
  count: number
  tookMs: number
  loading: boolean
  indexing: boolean
  canReindex: boolean
  onReindex: () => void
  recenti: string[]
  onRecente: (value: string) => void
}) {
  const hasQuery = Boolean(query.trim())
  const [recentiAperte, setRecentiAperte] = useState(false)
  return (
    <div className="iu-search-meta">
      <div>
        <strong>{hasQuery ? count : 0} risultati</strong>
        <span>{hasQuery ? ` per "${query.trim()}"${tookMs > 0 ? ' con risposta aggiornata' : ''}` : ' pronto per la prossima ricerca'}</span>
        {loading ? <Loader2 className="iu-search-spin" size={15} aria-label="Ricerca in corso" /> : null}
      </div>
      <div className="iu-search-meta__actions">
        <div className="iu-search-recenti">
          <button
            className="iu-search-ghost"
            type="button"
            aria-expanded={recentiAperte}
            onClick={() => setRecentiAperte((value) => !value)}
          >
            <History size={15} />
            Ricerche recenti
          </button>
          {recentiAperte ? (
            <ul className="iu-search-recenti__lista" aria-label="Ricerche recenti">
              {recenti.length ? recenti.map((item) => (
                <li key={item}>
                  <button type="button" onClick={() => { onRecente(item); setRecentiAperte(false) }}>{item}</button>
                </li>
              )) : <li className="iu-search-recenti__vuoto">Nessuna ricerca recente su questo dispositivo.</li>}
            </ul>
          ) : null}
        </div>
        {canReindex ? <button className="iu-search-ghost" type="button" onClick={onReindex} disabled={indexing}>
          <RefreshCw size={15} className={indexing ? 'iu-search-spin' : ''} />
          {indexing ? 'Aggiornamento ricerca...' : 'Aggiorna ricerca'}
        </button> : null}
      </div>
    </div>
  )
}

function ResultsArea({
  query,
  results,
  activeId,
  loading,
  error,
  indexingRequired,
  canReindex,
  onSelect,
  onSuggestionClick,
}: {
  query: string
  results: StudioSearchResult[]
  activeId: string | null
  loading: boolean
  error?: string
  indexingRequired: boolean
  canReindex: boolean
  onSelect: (id: string) => void
  onSuggestionClick: (value: string) => void
}) {
  const hasQuery = Boolean(query.trim())

  if (!hasQuery) {
    return (
      <div className="iu-search-empty">
        <div className="iu-search-empty__icon">
          <Search size={34} />
          <Star size={15} />
        </div>
        <h2>Inizia da una parola chiave</h2>
        <p>Cerca in fascicoli, clienti, documenti, scadenze, agenda, economia, comunicazioni e dati telematici disponibili.</p>
        <div className="iu-search-suggestions" aria-label="Suggerimenti ricerca">
          {suggestions.map((term) => (
            <button key={term} type="button" onClick={() => onSuggestionClick(term)}>
              {term}
            </button>
          ))}
        </div>
      </div>
    )
  }

  if (loading && !results.length) {
    return (
      <div className="iu-search-empty is-compact">
        <div className="iu-search-empty__icon">
          <Loader2 className="iu-search-spin" size={34} />
        </div>
        <h2>Ricerca in corso</h2>
        <p>Sto consultando l'archivio reale dello studio.</p>
      </div>
    )
  }

  if (error) {
    return (
      <div className="iu-search-empty is-compact">
        <div className="iu-search-empty__icon warning">
          <Search size={31} />
        </div>
        <h2>Ricerca non disponibile</h2>
        <p>{error}</p>
      </div>
    )
  }

  if (indexingRequired) {
    return <div className="iu-search-empty is-compact" role="status">
      <h2>Indice di ricerca da preparare</h2>
      <p>{canReindex ? 'Usa «Aggiorna ricerca» per preparare l’indice dello studio.'
        : 'Chiedi all’amministratore dello studio di preparare l’indice di ricerca.'}</p>
    </div>
  }

  if (!results.length) {
    return (
      <div className="iu-search-empty is-compact">
        <div className="iu-search-empty__icon warning">
          <Search size={31} />
        </div>
        <h2>Nessun risultato trovato</h2>
        <p>Prova con RG, codice fiscale, nome cliente, numero fattura, oggetto PEC o parola presente nel documento.</p>
      </div>
    )
  }

  return (
    <div className="iu-search-results" aria-label="Risultati ricerca">
      {results.map((result) => (
        <ResultCard
          key={result.id}
          result={result}
          active={activeId === result.id}
          onClick={() => onSelect(result.id)}
        />
      ))}
    </div>
  )
}

function ResultCard({ result, active, onClick }: { result: StudioSearchResult; active: boolean; onClick: () => void }) {
  return (
    <button className={`iu-search-result ${active ? 'is-active' : ''}`} type="button" onClick={onClick}>
      <span className="iu-search-result__icon">{typeIcons[result.type]}</span>
      <span className="iu-search-result__body">
        <span className="iu-search-result__topline">
          <strong>{result.title}</strong>
          <ResultStatus status={result.status} />
        </span>
        <span className="iu-search-result__subtitle">{result.subtitle}</span>
        <span className="iu-search-result__meta">{result.meta}</span>
        <span className="iu-search-result__tags">
          {result.tags.map((tag) => (
            <span key={tag}>{tag}</span>
          ))}
        </span>
      </span>
      <span className="iu-search-result__updated">{result.updatedAt}</span>
    </button>
  )
}

function ResultStatus({ status }: { status?: string }) {
  if (!status) return null
  const normalized = status.toLowerCase()
  const tone =
    normalized.includes('urgent') || normalized.includes('alta') ? 'urgente' :
    normalized.includes('complet') || normalized.includes('pagat') ? 'completato' :
    normalized.includes('archiv') ? 'archiviato' :
    'aperto'
  return <span className={`iu-search-result-status ${tone}`}>{status}</span>
}

const richiesteLexDaRicerca: Readonly<Record<string, string>> = {
  soggetto: 'Mostra la scheda del soggetto ID',
  scadenza: 'Mostra la scadenza ID',
  appuntamento: 'Mostra i dettagli dell’appuntamento ID',
  udienza: 'Mostra i dettagli dell’appuntamento ID',
  preventivo: 'Mostra il preventivo ID',
  conferimento: 'Mostra il dettaglio del conferimento ID',
  fattura: 'Mostra il dettaglio della fattura ID',
  pagamento: 'Mostra il link di pagamento ID',
  comunicazione: 'Leggi il messaggio dello storico ID',
  template_atto: 'Mostra la scheda di compilazione del modello',
}

function riferimentoLexRicerca(result: StudioSearchResult) {
  const id = /^[a-z0-9_-]+$/i.test(result.entityId) ? result.entityId : ''
  const composto = /^([a-z0-9_-]+):([a-z0-9_-]+)$/i.exec(result.entityId)
  const fascicolo = result.entityType === 'fascicolo' ? id : result.fascicoloId
  if (composto && composto[1] === fascicolo) {
    if (result.entityType === 'documento') return {
      fascicolo,
      documento: composto[2],
      prompt: `Mostra i metadati del documento ID ${composto[2]} nel fascicolo ID ${fascicolo}`,
    }
    if (result.entityType === 'deposito') return {
      fascicolo,
      prompt: `Mostra il deposito ID ${composto[2]} del fascicolo ID ${fascicolo}`,
    }
  }
  if (!id) return { fascicolo }
  if (result.entityType === 'fascicolo') return { fascicolo, prompt: `Mostra il profilo del fascicolo ID ${id}` }
  if (result.entityType === 'cliente') return { cliente: id, prompt: `Mostra la scheda anagrafica del cliente ID ${id}` }
  if (result.entityType === 'pec' && result.href.startsWith('/email/messaggio/')) {
    return { fascicolo, pec: id, prompt: `Leggi la PEC ID ${id}` }
  }
  if (result.entityType === 'email' && result.href.startsWith('/email-ordinaria/messaggio/')) {
    return { fascicolo, prompt: `Leggi l’email ordinaria ID ${id}` }
  }
  if (['pec', 'email'].includes(result.entityType) && result.href.startsWith('/messaggi?')) {
    return { fascicolo, prompt: `Leggi il messaggio dello storico ID ${id}` }
  }
  const comando = Object.hasOwn(richiesteLexDaRicerca, result.entityType) ? richiesteLexDaRicerca[result.entityType] : ''
  return { fascicolo, prompt: comando ? `${comando} ${id}` : undefined }
}

function PreviewPanel({
  result,
  hasQuery,
  copied,
  onCopyLink,
}: {
  result: StudioSearchResult | null
  hasQuery: boolean
  copied: boolean
  onCopyLink: () => void
}) {
  if (!result) {
    return (
      <aside className="iu-search-preview" aria-label="Anteprima risultato">
        <span className="iu-search-preview__label">Anteprima</span>
        <h2>Seleziona un risultato</h2>
        <p>Da qui puoi aprire subito fascicolo, cliente, documento, scadenza o comunicazione trovata nell'indice.</p>
        <div className="iu-search-preview__actions">
          <a className="iu-search-primary is-disabled" aria-disabled={!hasQuery}>
            Apri
          </a>
          <a className="iu-search-outline" href="#lex" data-lex-open data-lex-context="ricerca-studio">
            <Sparkles size={15} />
            Chiedi a Lex
          </a>
        </div>
        <PreviewEnhancements />
      </aside>
    )
  }

  const riferimento = riferimentoLexRicerca(result)
  return (
    <aside className="iu-search-preview has-selection" aria-label="Anteprima risultato selezionato">
      <span className="iu-search-preview__label">Anteprima</span>
      <div className="iu-search-preview__title-row">
        <span className="iu-search-preview__type">{typeIcons[result.type]}</span>
        <div>
          <p>{result.entityType === 'pec' ? 'PEC' : result.entityType === 'email' ? 'Email ordinaria' : typeLabels[result.type]}</p>
          <h2>{result.title}</h2>
        </div>
      </div>
      <p>{result.description}</p>

      <dl className="iu-search-facts">
        <div>
          <dt>Stato</dt>
          <dd>{result.status || 'Non indicato'}</dd>
        </div>
        <div>
          <dt>Riferimento</dt>
          <dd>{result.entityId || result.id}</dd>
        </div>
        <div>
          <dt>Ultimo aggiornamento</dt>
          <dd>{result.updatedAt}</dd>
        </div>
      </dl>

      <div className="iu-search-preview__actions">
        <a className="iu-search-primary" href={result.href}>Apri</a>
        <a className="iu-search-outline" href="#lex" data-lex-open data-lex-context="ricerca-studio" data-lex-label={`Contesto ricerca: ${result.title}`}
          data-lex-case-id={riferimento.fascicolo} data-lex-client-id={riferimento.cliente}
          data-lex-document-id={riferimento.documento} data-lex-pec-id={riferimento.pec} data-lex-prefill={riferimento.prompt}>
          <Sparkles size={15} />
          Chiedi a Lex
        </a>
      </div>

      <div className="iu-search-preview__secondary-actions">
        <a href={result.fascicoloHref || result.href}>
          <FolderOpen size={14} />
          Vai al fascicolo
        </a>
        <button type="button" onClick={onCopyLink}>
          {copied ? <CheckCircle2 size={14} /> : <Copy size={14} />}
          {copied ? 'Link copiato' : 'Copia link'}
        </button>
      </div>

      <PreviewEnhancements />
    </aside>
  )
}

function PreviewEnhancements() {
  return (
    <div className="iu-search-enhancements" aria-label="Elementi integrati">
      <h3>Integrato in questa vista</h3>
      <ul>
        <li>
          <Command size={14} />
          Ricerca rapida e focus governato
        </li>
        <li>
          <ShieldCheck size={14} />
          Stato ricerca, fonti e ultimo aggiornamento
        </li>
        <li>
          <BookOpen size={14} />
          Fonti interne dello studio
        </li>
        <li>
          <BriefcaseBusiness size={14} />
          Azioni contestuali sui risultati
        </li>
        <li>
          <Keyboard size={14} />
          Frecce, Invio ed Esc
        </li>
      </ul>
    </div>
  )
}
