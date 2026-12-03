import { useBusyActivity } from '../ui/useBusyActivity'
import { useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { TelematicoCardsPanel, type TelematicoCardScope } from './TelematicoCardsPanel'
import { useOperationalRefresh } from '../hooks/useOperationalRefresh'
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  ClipboardCheck,
  Clock3,
  Database,
  Download,
  ExternalLink,
  FileCheck2,
  FileText,
  FolderOpen,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from 'lucide-react'
import { Badge, Button, Panel } from './dashboard'
import { FloatingLex } from './FloatingLex'
import {
  emptyTelematicoPage,
  getTelematicoPage,
  getTelematicoCases,
  type TelematicoCase,
  type TelematicoChannel,
  type TelematicoChannelId,
  type TelematicoControlItem,
  type TelematicoEvent,
  type TelematicoPageData,
} from '../telematicoData'
import type { Tone } from '../data'
import { formatDateTimeIt } from '../formatting'
import './TelematicoPage.css'

const portalIcon: Record<TelematicoChannelId, ReactNode> = {
  pst: <Building2 size={21}/>,
  pdp: <ShieldCheck size={21}/>,
  pat: <FileCheck2 size={21}/>,
  ptt: <FileText size={21}/>,
}

const portalToneLabel: Record<TelematicoChannelId | 'altro', string> = {
  pst: 'PST',
  pdp: 'PDP',
  pat: 'PAT',
  ptt: 'PTT',
  altro: 'TEL',
}

function StatCard({ icon, label, value, note, tone = 'primary', onClick, active, disabled }:{ icon:ReactNode; label:string; value:number|string; note:string; tone?:Tone; onClick:()=>void; active?:boolean; disabled?:boolean }) {
  return (
    <button type="button" className={`iu-tel-stat iu-tel-stat--${tone}`} onClick={onClick} aria-pressed={active} disabled={disabled}>
      <div>{icon}</div>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{note}</small>
    </button>
  )
}

function portalBadge(portal: TelematicoChannelId | 'altro') {
  if (portal === 'altro') return <Badge tone="neutral">TEL</Badge>
  return <Badge tone={portal === 'pdp' ? 'danger' : portal === 'pat' ? 'success' : portal === 'ptt' ? 'warning' : 'primary'}>{portalToneLabel[portal]}</Badge>
}

function sourceLabel(source: string): string {
  return source === 'repository_reali' ? 'dati dello studio' : 'servizio operativo'
}

function sameTelematicoPage(href: string): boolean {
  try {
    const url = new URL(href, window.location.origin)
    if (url.origin !== window.location.origin) return false
    const path = url.pathname.replace(/\/+$/, '').toLowerCase() || '/'
    return path === '/telematico' || path === '/app-v2/telematico'
  } catch {
    return false
  }
}

function focusedChannelFromLocation(): { id: TelematicoChannelId; actionIndex: number } {
  const params = new URLSearchParams(window.location.search)
  const raw = (params.get('focus') || window.location.hash.replace(/^#/, '') || '').toLowerCase()
  if (raw === 'pdp' || raw === 'pat' || raw === 'ptt') return { id: raw, actionIndex: 0 }
  return { id: 'pst', actionIndex: 0 }
}

function scrollToActiveChannel() {
  const target = document.getElementById('canale-attivo')
  if (!target) return
  const topbar = document.querySelector<HTMLElement>('.iu-topbar')
  const offset = (topbar?.getBoundingClientRect().height || 76) + 18
  const top = Math.max(0, target.getBoundingClientRect().top + window.scrollY - offset)
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({ top, behavior: reducedMotion ? 'auto' : 'smooth' })
}

function ChannelCard({
  channel,
  selected,
  onSelect,
  onAction,
}:{
  channel:TelematicoChannel
  selected:boolean
  onSelect:(channel:TelematicoChannel)=>void
  onAction:(event:MouseEvent<HTMLAnchorElement>, channel:TelematicoChannel, actionIndex:number)=>void
}) {
  const attention = channel.attentionNeeded > 0
  const actionIcon = (action: { label: string; href: string }, index: number) => {
    const text = `${action.label} ${action.href}`.toLowerCase()
    if (text.includes('importa') || text.includes('/acquisizione')) return <UploadCloud size={15}/>
    if (text.includes('checklist') || text.includes('controll')) return <FolderOpen size={15}/>
    return index === 0 ? <ArrowRight size={15}/> : <ExternalLink size={15}/>
  }
  return (
    <article
      className={`iu-tel-channel iu-tel-channel--${channel.tone} ${selected ? 'is-selected' : ''}`}
      tabIndex={0}
      onClick={(event) => {
        if ((event.target as HTMLElement).closest('a,button')) return
        onSelect(channel)
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onSelect(channel)
        }
      }}
    >
      <header>
        <div className="iu-tel-channel__icon">{portalIcon[channel.id]}</div>
        <div>
          <span>{channel.label}</span>
          <h2>{channel.title}</h2>
        </div>
        <Badge tone={attention ? 'warning' : channel.cases ? 'success' : 'neutral'}>{channel.statusText}</Badge>
      </header>
      <p>{channel.description}</p>
      <div className="iu-tel-channel__badges">
        {channel.badges.map((badge) => <Badge tone={channel.demoMode ? 'warning' : channel.pkcs11Mode ? 'success' : 'primary'} key={badge}>{badge}</Badge>)}
      </div>
      <dl>
        {channel.metrics?.length ? channel.metrics.map((m) => <div key={m.label}><dt>{m.label}</dt><dd>{m.value}</dd></div>) : (
          <>
            <div><dt>Casi</dt><dd>{channel.cases}</dd></div>
            <div><dt>Import completi</dt><dd>{channel.importCompleted}</dd></div>
            <div><dt>Da presidiare</dt><dd>{channel.attentionNeeded}</dd></div>
          </>
        )}
      </dl>
      <small className="iu-tel-channel__sync">{channel.lastSyncAt ? `Ultimo allineamento: ${formatDateTimeIt(channel.lastSyncAt, 'Data da verificare')}` : channel.environmentLabel || 'Nessun allineamento ancora registrato.'}</small>
      <footer>
        {channel.quickActions.slice(0, 3).map((action, index) => (
          <a className={index === 0 ? 'is-primary' : ''} href={action.href} onClick={(event) => onAction(event, channel, index)} key={`${channel.id}-${action.label}`}
            {...(action.href.startsWith('http') ? { target: '_blank', rel: 'noreferrer' } : {})}>
            {actionIcon(action, index)} {action.label}
          </a>
        ))}
      </footer>
    </article>
  )
}

function ActiveChannelPanel({
  channel,
  actionIndex,
}:{
  channel:TelematicoChannel
  actionIndex:number
}) {
  const action = channel.quickActions[actionIndex] || channel.quickActions[0]
  const importAction = channel.quickActions.find((item) => item.href.includes('/acquisizione') || item.label.toLowerCase().includes('importa')) || action
  const surfaceAction = channel.quickActions.find((item) => item.label.toLowerCase().includes('pagina')) || channel.quickActions[1] || action
  const checkAction = channel.quickActions.find((item) => item.label.toLowerCase().includes('checklist') || item.href.includes('checklist')) || action
  return (
    <section id="canale-attivo" className={`iu-tel-active-channel iu-tel-active-channel--${channel.tone}`}>
      <div className="iu-tel-active-channel__icon">{portalIcon[channel.id]}</div>
      <div className="iu-tel-active-channel__copy">
        <span>Canale pronto</span>
        <h2>{action?.label || channel.title}</h2>
        <p>{channel.description}</p>
        <dl>
          <div><dt>Canale</dt><dd>{channel.title}</dd></div>
          <div><dt>Stato</dt><dd>{channel.statusText}</dd></div>
          <div><dt>Pratiche</dt><dd>{channel.cases}</dd></div>
        </dl>
      </div>
      <div className="iu-tel-active-channel__actions">
        {channel.metrics?.length ? channel.quickActions.slice(0, 3).map((item) => (
          <a key={item.label} href={item.href} {...(item.href.startsWith('http') ? { target: '_blank', rel: 'noreferrer' } : {})}>{item.label}</a>
        )) : (
          <>
            <a href={importAction.href}>Importa pratica</a>
            <a href={surfaceAction.href || channel.homeHref}>Apri pagina</a>
            <a href={checkAction.href}>Controlli</a>
          </>
        )}
      </div>
    </section>
  )
}

function ControlList({ title, items, empty, icon }:{title:string; items:TelematicoControlItem[]; empty:string; icon:ReactNode}) {
  return (
    <Panel title={title} icon={icon} count={items.length}>
      {items.length ? (
        <div className="iu-tel-control-list">
          {items.slice(0, 5).map((item) => (
            <a href={item.href} key={item.id}>
              {portalBadge(item.portal)}
              <div>
                <strong>{item.title}</strong>
                <span>{item.subtitle}</span>
              </div>
              <Badge tone={item.tone}>{item.badge}</Badge>
            </a>
          ))}
        </div>
      ) : <p className="iu-empty">{empty}</p>}
    </Panel>
  )
}

function CaseRow({ item }:{item:TelematicoCase}) {
  return (
    <a className={`iu-tel-case iu-tel-case--${item.tone}`} href={item.href}>
      <span className="iu-tel-case__portal">{portalBadge(item.portal)}</span>
      <span className="iu-tel-case__main">
        <strong>{item.title}</strong>
        <small>{item.subtitle}</small>
        <em>{item.subject || 'Oggetto non indicato'}</em>
      </span>
      <span className="iu-tel-case__meta">
        <b>{item.documentsCount}</b>
        <small>{item.documentsCount === 1 ? 'documento' : 'documenti'}</small>
      </span>
      <span className="iu-tel-case__meta">
        <b>{item.openTasks}</b>
        <small>attività</small>
      </span>
      <Badge tone={item.tone}>{item.statusText}</Badge>
    </a>
  )
}

function EventCard({ item }:{item:TelematicoEvent}) {
  return (
    <a className="iu-tel-event" href={item.href}>
      <span>{portalBadge(item.portal)}</span>
      <div>
        <strong>{item.title}</strong>
        <small>{item.subtitle}</small>
        <time>{formatDateTimeIt(item.timestamp, 'Data da verificare')}</time>
      </div>
      {item.badge ? <Badge tone={item.tone}>{item.badge}</Badge> : <ArrowRight size={15}/>}
    </a>
  )
}

function QualityGrid({ data, presidiCount, onCases, onPresidi, onChannels }:{data:TelematicoPageData; presidiCount:number; onCases:()=>void; onPresidi:()=>void; onChannels:()=>void}) {
  const checks = [
    { icon: <ShieldCheck size={17}/>, label: 'Canali disponibili', text: 'Consulta il canale attivo e le azioni consentite.', onClick: onChannels },
    { icon: <Database size={17}/>, label: 'Fascicoli collegati', text: 'Cerca, filtra e apri le pratiche dello studio.', onClick: onCases },
    { icon: <ClipboardCheck size={17}/>, label: 'Controlli prima del deposito', text: `${presidiCount} ${presidiCount === 1 ? 'controllo' : 'controlli'}: blocchi, avvisi e import.`, onClick: onPresidi },
  ]
  return <div className="iu-tel-quality-grid">
    {checks.map(item => <button type="button" key={item.label} onClick={item.onClick}>
      <div>{item.icon}</div><strong>{item.label}</strong><span>{item.text}</span><ArrowRight className="iu-tel-quality-arrow" size={15} aria-hidden="true"/>
    </button>)}
    <a href={data.actions.lexHref} data-lex-open data-lex-context="telematico">
      <div><Sparkles size={17}/></div><strong>Lex telematico</strong><span>Chiedi supporto su pratiche, esiti e prossime attività.</span><ArrowRight className="iu-tel-quality-arrow" size={15} aria-hidden="true"/>
    </a>
  </div>
}
function TruthRegistryPanel({ data }:{data:TelematicoPageData}) {
  const { truthRegistry } = data
  return (
    <Panel title="Registro operatività verificata" subtitle="Cosa IUSENTRA può fare, con prova, requisiti e limiti espliciti" icon={<ShieldCheck size={17}/>} count={truthRegistry.summary.total}>
      {truthRegistry.entries.length ? (
        <div className="iu-tel-truth-list">
          {truthRegistry.entries.map((entry) => (
            <article className="iu-tel-truth-row" key={entry.id}>
              <header>
                <div>
                  {entry.area ? <span>{entry.area}</span> : null}
                  <strong>{entry.label}</strong>
                </div>
                <Badge tone={entry.platformTone}>{entry.platformLabel}</Badge>
              </header>
              <p>{entry.proof}</p>
              <dl>
                <div><dt>Ambito</dt><dd>{entry.scope}</dd></div>
                <div><dt>Per lo studio</dt><dd>{entry.studioRequirement}</dd></div>
                <div><dt>Limite</dt><dd>{entry.limit}</dd></div>
              </dl>
              <footer>
                <Badge tone={entry.sourceTone}>{entry.sourceLabel}</Badge>
                <small>Ultimo controllo: {formatDateTimeIt(entry.lastCheck, 'Non disponibile')}</small>
              </footer>
              {entry.references.length ? (
                <div className="iu-tel-truth-references">
                  <span>Riferimenti ufficiali</span>
                  {entry.references.map((reference) => (
                    reference.href ? (
                      <a href={reference.href} key={reference.id} target="_blank" rel="noreferrer"><span>{reference.label}</span><Badge tone={reference.statusTone}>{reference.statusLabel}</Badge></a>
                    ) : <span className="iu-tel-truth-reference--missing" key={reference.id}>{reference.label}: {reference.statusLabel}</span>
                  ))}
                </div>
              ) : <small className="iu-tel-truth-reference--missing">Riferimento ufficiale non ancora censito: il flusso non viene promosso oltre il suo perimetro.</small>}
            </article>
          ))}
        </div>
      ) : <p className="iu-empty">Il registro viene popolato dal catalogo telematico dello studio.</p>}
    </Panel>
  )
}

function SentinelPanel({ data }:{data:TelematicoPageData}) {
  const { sentinel } = data
  const summaryTone: Tone = sentinel.summary.blocked ? 'danger' : sentinel.summary.attention ? 'warning' : 'success'
  return (
    <Panel title="Sentinella Telematica" subtitle="Variazioni e anomalie delle fonti ufficiali, tradotte nel loro impatto operativo" icon={<AlertTriangle size={17}/>} count={sentinel.alerts.length}>
      <div className="iu-tel-sentinel-status">
        <Badge tone={summaryTone}>{sentinel.statusLabel}</Badge>
        <span>{sentinel.summary.healthy} fonti presidiate su {sentinel.summary.monitored} controllate</span>
      </div>
      <p className="iu-tel-sentinel-flow">Ciclo automatico: rilevazione, recupero dalla fonte ufficiale, confronto con l’evidenza precedente, valutazione dell’impatto e apertura del presidio.</p>
      {sentinel.alerts.length ? (
        <div className="iu-tel-sentinel-list">
          {sentinel.alerts.map((alert) => (
            <a className={`iu-tel-sentinel-alert iu-tel-sentinel-alert--${alert.tone}`} href={alert.href} key={alert.id} target={alert.href.startsWith('http') ? '_blank' : undefined} rel={alert.href.startsWith('http') ? 'noreferrer' : undefined}>
              <AlertTriangle size={16}/>
              <div>
                <strong>{alert.title} · {alert.sourceLabel}</strong>
                <span>{alert.detail}</span>
                {alert.affected.length ? <small>Flussi interessati: {alert.affected.join(' · ')}</small> : null}
              </div>
              <ArrowRight size={15}/>
            </a>
          ))}
        </div>
      ) : <p className="iu-empty">Nessuna variazione aperta: i controlli attivi non segnalano impatti da valutare.</p>}
    </Panel>
  )
}

function normaliseSearch(value: string) {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

export function TelematicoPage() {
  const [data, setData] = useState<TelematicoPageData>(emptyTelematicoPage)
  const [loading, setLoading] = useState(true)
  const [query, setQuery] = useState('')
  const [activeChannel, setActiveChannel] = useState<{ id:TelematicoChannelId; actionIndex:number }>(() => focusedChannelFromLocation())
  const initialFocusApplied = useRef(false)
  const [loaded, setLoaded] = useState(false)
  const [foregroundLoading, setForegroundLoading] = useState(true)
  useBusyActivity(foregroundLoading, 'Caricamento dei servizi telematici…')
  const [error, setError] = useState('')
  const [catalogParams, setCatalogParams] = useState(() => new URLSearchParams(window.location.search))
  const [cardScope, updateCardScope] = useState<TelematicoCardScope | null>(() => {
    const catalog = catalogParams.get('catalogo')
    return catalog === 'presidi' ? 'presidi' : catalog === 'pratiche' ? '' : null
  })
  const setCardScope = (scope: TelematicoCardScope | null) => {
    setCatalogParams(new URLSearchParams())
    updateCardScope(scope)
  }
  const [revision, setRevision] = useState(0)
  const [presidiCount, setPresidiCount] = useState(0)
  const mounted = useRef(false)
  const flight = useRef<Promise<void> | null>(null)

  const load = (silent = false) => {
    if (flight.current) return flight.current
    setForegroundLoading(!silent)
    setLoading(true)
    const operation = Promise.all([getTelematicoPage({ activity: silent ? false : 'Caricamento dei servizi telematici…' }), getTelematicoCases('', '', 1, undefined, 1, true, { activity: silent ? false : 'Caricamento dei presìdi…' })])
      .then(([payload, presidi]) => { if (mounted.current) { setData(payload); setPresidiCount(presidi.total); setLoaded(true); setError(''); setRevision(value => value + 1) } })
      .catch(() => { if (mounted.current) setError('I servizi telematici non sono stati aggiornati. Riprova senza perdere il contesto.') })
      .finally(() => { if (mounted.current) { setLoading(false); setForegroundLoading(false) }; flight.current = null })
    flight.current = operation
    return operation
  }

  useEffect(() => {
    mounted.current = true
    void load()
    return () => { mounted.current = false }
  }, [])
  useOperationalRefresh(['fascicoli', 'agenda', 'scadenze', 'comunicazioni'], () => load(true))

  useEffect(() => {
    const hasFocusTarget = window.location.search.includes('focus=') || Boolean(window.location.hash)
    if (initialFocusApplied.current || loading || !hasFocusTarget) return
    initialFocusApplied.current = true
    window.requestAnimationFrame(scrollToActiveChannel)
  }, [loading, data.channels.length])

  const filteredCases = useMemo(() => {
    const needle = normaliseSearch(query.trim())
    if (!needle) return data.recentCases
    return data.recentCases.filter((item) => normaliseSearch([
      item.title,
      item.subtitle,
      item.subject,
      item.portalLabel,
      item.statusText,
    ].join(' ')).includes(needle))
  }, [data.recentCases, query])

  const priorityItems = [
    ...data.controlTower.blockedCases,
    ...data.controlTower.pendingOutcomes,
    ...data.controlTower.incompleteImports,
    ...data.controlTower.warnings,
  ].slice(0, 6)
  const selectedChannel = data.channels.find((channel) => channel.id === activeChannel.id) || data.channels[0]

  const selectChannel = (channel: TelematicoChannel, actionIndex = 0) => {
    setActiveChannel({ id: channel.id, actionIndex })
    window.requestAnimationFrame(scrollToActiveChannel)
  }

  const handleChannelAction = (event: MouseEvent<HTMLAnchorElement>, channel: TelematicoChannel, actionIndex: number) => {
    const action = channel.quickActions[actionIndex]
    if (!action || !sameTelematicoPage(action.href)) return
    event.preventDefault()
    selectChannel(channel, actionIndex)
    const url = new URL(action.href, window.location.origin)
    const nextUrl = `${url.pathname}${url.search}${url.hash}`
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`
    if (nextUrl !== currentUrl) {
      window.history.pushState({ telematicoChannel: channel.id, action: actionIndex }, '', nextUrl)
    }
  }

  if (!loaded) return <main className="iu-content iu-telematico-page" aria-busy={loading}>
    <h1>Tutti i depositi telematici</h1>
    <p role={error ? 'alert' : 'status'}>{error || 'Caricamento dei servizi telematici…'}</p>
    {error ? <div className="iu-tel-load-error"><button type="button" disabled={loading} onClick={() => void load()}>Riprova</button></div> : null}
  </main>

  return (
    <main className="iu-content iu-telematico-page" aria-busy={loading}>
      <section className="iu-tel-hero">
        <div>
          <span className="iu-tel-eyebrow"><ShieldCheck size={16}/> Un presidio unico per i portali telematici</span>
          <h1>Tutti i depositi telematici</h1>
          <p>PST/PolisWeb, PDP Penale, PAT/SIGA e PTT/SIGIT in una regia operativa: accessi, acquisizioni, fascicoli importati, controlli e prossime attività.</p>
          <div className="iu-tel-hero__chips">
            <Badge tone="success">Local Signer</Badge>
            <Badge tone="warning">import autorizzati</Badge>
            <Badge tone="purple">Lex AI</Badge>
          </div>
        </div>
        <div className="iu-tel-hero__actions">
          <Button href={data.actions.checklistHref}><ClipboardCheck size={16}/> Checklist deposito</Button>
          <Button href={data.actions.firmaDigitaleHref}><FileCheck2 size={16}/> Firma digitale</Button>
          <button type="button" onClick={() => { void load() }}><RefreshCw size={16}/> Aggiorna</button>
        </div>
      </section>

      {loaded && error ? <div className="iu-tel-load-error" role="alert"><span>{error}</span><button type="button" disabled={loading} onClick={() => void load()}>Riprova</button></div> : null}
      {data.notices.length ? (
        <section className="iu-tel-notices" aria-label="Avvisi telematici">
          {data.notices.map((notice) => (
            <article className={`iu-tel-notice iu-tel-notice--${notice.tone}`} key={`${notice.title}-${notice.body}`}>
              <AlertTriangle size={18}/>
              <div><strong>{notice.title}</strong><span>{notice.body}</span></div>
            </article>
          ))}
        </section>
      ) : null}

      <section className="iu-tel-stats" aria-label="Indicatori telematici">
        <StatCard icon={<FolderOpen size={19}/>} label="Pratiche telematiche" value={loaded ? data.summary.total : '…'} note="fascicoli sincronizzati o importati" tone="primary" onClick={() => setCardScope('')} active={cardScope === ''} disabled={!loaded || loading}/>
        <StatCard icon={<Building2 size={19}/>} label="PST / PDP" value={loaded ? data.summary.pst + data.summary.pdp : '…'} note="importati dai portali del Ministero" tone="info" onClick={() => setCardScope('pst-pdp')} active={cardScope === 'pst-pdp'} disabled={!loaded || loading}/>
        <StatCard icon={<FileCheck2 size={19}/>} label="PAT / SIGA" value={loaded ? data.summary.pat : '…'} note="importati dal portale amministrativo" tone="success" onClick={() => setCardScope('pat')} active={cardScope === 'pat'} disabled={!loaded || loading}/>
        <StatCard icon={<FileText size={19}/>} label="PTT / SIGIT" value={loaded ? data.summary.ptt : '…'} note="importati dal portale tributario" tone="warning" onClick={() => setCardScope('ptt')} active={cardScope === 'ptt'} disabled={!loaded || loading}/>
        <StatCard icon={<AlertTriangle size={19}/>} label="Da presidiare" value={presidiCount} note="avvisi, blocchi e import" tone={data.summary.attentionNeeded || data.summary.blocked ? 'danger' : 'success'} onClick={() => setCardScope('presidi')} active={cardScope === 'presidi'} disabled={loading}/>
      </section>
      <section className="iu-tel-trust-grid" aria-label="Operatività verificata e fonti ufficiali">
        <TruthRegistryPanel data={data}/>
        <SentinelPanel data={data}/>
      </section>

      <section className="iu-tel-section-head">
        <div>
          <span>Canali ufficiali</span>
          <h2>Accesso ai portali</h2>
        </div>
        <small>{loading ? 'Sincronizzazione dati telematici...' : `Dati aggiornati · ${sourceLabel(data.source)}`}</small>
      </section>

      <section className="iu-tel-channel-grid">
        {data.channels.map((channel) => (
          <ChannelCard
            channel={channel}
            selected={selectedChannel?.id === channel.id}
            onSelect={selectChannel}
            onAction={handleChannelAction}
            key={channel.id}
          />
        )) }
      </section>

      {selectedChannel ? <ActiveChannelPanel channel={selectedChannel} actionIndex={activeChannel.actionIndex}/> : null}

      <section className="iu-tel-command-grid">
        <div className="iu-tel-command-main">
          <Panel title="Regia telematica operativa" subtitle="Esiti, import incompleti, avvisi e predeposito" icon={<ShieldCheck size={17}/>} count={priorityItems.length}>
            {priorityItems.length ? (
              <div className="iu-tel-priority-list">
                {priorityItems.map((item) => (
                  <a href={item.href} key={item.id}>
                    {portalBadge(item.portal)}
                    <div><strong>{item.title}</strong><span>{item.subtitle}</span></div>
                    <Badge tone={item.tone}>{item.badge}</Badge>
                  </a>
                ))}
              </div>
            ) : <p className="iu-empty">Nessuna criticità telematica aperta: i canali risultano presidiati.</p>}
          </Panel>
        </div>
        <ControlList title="Esiti in attesa" icon={<Clock3 size={17}/>} items={data.controlTower.pendingOutcomes} empty="Nessun esito in attesa."/>
        <ControlList title="Import incompleti" icon={<Download size={17}/>} items={data.controlTower.incompleteImports} empty="Nessun import incompleto."/>
        <ControlList title="Controlli predeposito" icon={<ClipboardCheck size={17}/>} items={[...data.controlTower.predeposito, ...data.controlTower.blockedCases]} empty="Nessun blocco predeposito."/>
      </section>

      <section className="iu-tel-workspace">
        <div className="iu-tel-cases-card">
          <header>
            <div>
              <span>Pratiche recenti</span>
              <h2>Fascicoli telematici</h2>
            </div>
            <label className="iu-tel-search"><Search size={16}/><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Cerca RG, soggetto, portale, stato..."/></label>
          </header>
          <div className="iu-tel-case-list">
            {filteredCases.map((item) => <CaseRow item={item} key={item.id}/>) }
            {!filteredCases.length ? (
              <div className="iu-tel-empty">
                <FolderOpen size={34}/>
                <strong>Nessuna pratica nella vista corrente</strong>
                <span>Apri un portale o importa dati autorizzati per alimentare la regia telematica.</span>
              </div>
            ) : null}
          </div>
        </div>
        <aside className="iu-tel-timeline">
          <Panel title="Cronologia recente" subtitle="Import, sincronizzazioni ed esiti" icon={<Clock3 size={17}/>} count={data.recentEvents.length}>
            {data.recentEvents.length ? <div className="iu-tel-event-list">{data.recentEvents.slice(0, 8).map((item) => <EventCard item={item} key={item.id}/>)}</div> : <p className="iu-empty">Nessun evento telematico recente.</p>}
          </Panel>
          <Panel title="Azioni rapide" icon={<Sparkles size={17}/>}>
            <div className="iu-tel-quick-links">
              <a href={data.actions.connectionStatusHref}><RefreshCw size={15}/> Stato connessioni</a>
              <a href={data.actions.localSignerHref}><ShieldCheck size={15}/> Local Signer</a>
              <a href={data.actions.emailHref}><FileText size={15}/> PEC ed esiti</a>
              <a href={data.actions.lexHref} data-lex-open data-lex-context="telematico"><Sparkles size={15}/> Lex telematico</a>
            </div>
          </Panel>
        </aside>
      </section>

      <section className="iu-tel-lower-grid">
        <Panel title="Qualità telematica" subtitle="Cosa viene controllato prima di deposito e import" icon={<CheckCircle2 size={17}/>}>
          <QualityGrid data={data} presidiCount={presidiCount} onCases={() => setCardScope('')} onPresidi={() => setCardScope('presidi')} onChannels={scrollToActiveChannel}/>
        </Panel>
        <Panel title="Suggerimenti Lex AI" subtitle="Prossime mosse operative" icon={<Sparkles size={17}/>} count={data.lexSuggestions.length}>
          {data.lexSuggestions.length ? (
            <div className="iu-tel-lex-suggestions">
              {data.lexSuggestions.map((item) => <span key={item}><Sparkles size={15}/>{item}</span>)}
            </div>
          ) : <p className="iu-empty">Lex non segnala priorità telematiche ulteriori.</p>}
        </Panel>
      </section>

      {cardScope !== null ? <TelematicoCardsPanel key={cardScope} scope={cardScope} initialParams={catalogParams} refreshToken={revision} onClose={() => setCardScope(null)}/> : null}
      <FloatingLex
        context="telematico"
        title="Lex AI Telematico"
        body="Posso aiutarti a leggere esiti, RG, documenti importati, avvisi predeposito e prossima azione sui canali PST, PDP, PAT e PTT."
        primaryHref={data.actions.lexHref}
        primaryLabel="Apri Lex telematico"
        secondaryHref={data.actions.checklistHref}
        secondaryLabel="Checklist deposito"
      />
    </main>
  )
}
