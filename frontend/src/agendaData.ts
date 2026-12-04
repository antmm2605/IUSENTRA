import { romeDateKey, romeInstant, romeTime } from './agendaTime'
import { normalizeSourceCandidates, type SourceCandidate } from './sourceEvidenceData'
import type { Tone } from './data'

export type AgendaView = 'day' | 'week' | 'month' | 'timeline'
export type AgendaDateRange = { from: Date; to: Date }
export type AgendaKind = 'tutti' | 'udienza' | 'appuntamento' | 'scadenza' | 'deposito' | 'call' | 'studio'
export type AgendaPriority = 'critica' | 'alta' | 'media' | 'bassa'
export type AgendaSyncStatus = 'sincronizzato' | 'locale' | 'da_sincronizzare' | 'errore'

export type AgendaEvent = {
  id: string
  title: string
  displayTitle: string
  legalLabel: string
  originTitle: string
  detailTitle: string
  detailLines: string[]
  proceduralFinding?: string
  subtitle: string
  date: string
  start: string
  end: string
  timeLabel: string
  durationLabel: string
  kind: Exclude<AgendaKind, 'tutti'>
  priority: AgendaPriority
  tone: Tone
  location: string
  court: string
  matter: string
  matterId: string
  client: string
  clientId: string
  owner: string
  status: string
  source: string
  sourceHref: string
  sourceCandidates?: SourceCandidate[]
  sourceLabel: string
  sourceKind: string
  sourceVerified: boolean
  syncStatus: AgendaSyncStatus
  notes: string
  href: string
  remoteHearingDetected: boolean
  remoteHearingUrl: string
  remoteHearingVerified: boolean
  remoteHearingMode: string
  remoteHearingSource: string
  remoteHearingPlatform: string
  remoteHearingMeetingId: string
  remoteHearingPasscode: string
  remoteHearingAccessInfo: string
  remoteHearingPdfRequired: boolean
  completed: boolean
  /** Proposte del software ancora da confermare (bozze dalla stessa PEC o collegate all'appuntamento). */
  pendingCount: number
  /** «Cliente · Fascicolo · RG · Ufficio» dal fascicolo collegato. */
  contextLine: string
}

export type AgendaDay = {
  id: string
  iso: string
  label: string
  weekday: string
  month: string
  isToday: boolean
  isWeekend: boolean
  isOutsideMonth: boolean
  events: AgendaEvent[]
}

export type AgendaSummary = {
  today: number
  week: number
  hearings: number
  deadlines: number
  unsynced: number
  critical: number
  nextEvent?: AgendaEvent
}

export type AgendaPageData = {
  generatedAt: string
  source: string
  diagnostic: string
  days: AgendaDay[]
  events: AgendaEvent[]
  summary: AgendaSummary
}

const IT_DATE = new Intl.DateTimeFormat('it-IT', { timeZone: 'Europe/Rome', day: '2-digit', month: '2-digit', year: 'numeric' })
const IT_WEEKDAY = new Intl.DateTimeFormat('it-IT', { timeZone: 'Europe/Rome', weekday: 'short' })
const IT_MONTH = new Intl.DateTimeFormat('it-IT', { timeZone: 'Europe/Rome', month: 'short' })

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function asString(value: unknown, fallback = ''): string {
  const text = String(value ?? '').trim()
  return text || fallback
}

function asArray(value: unknown): unknown[] {
  if (Array.isArray(value)) return value
  if (isRecord(value) && Array.isArray(value.events)) return value.events
  if (isRecord(value) && Array.isArray(value.data)) return value.data
  if (isRecord(value) && Array.isArray(value.items)) return value.items
  return []
}

function asStringArray(value: unknown): string[] {
  return asArray(value).map((item) => asString(item)).filter(Boolean)
}

function parseDate(value: unknown): Date | null {
  if (value instanceof Date && !Number.isNaN(value.getTime())) return value
  const raw = asString(value)
  if (!raw) return null
  const normalised = /^\d{4}-\d{2}-\d{2}$/.test(raw) ? `${raw}T00:00:00` : raw
  return romeInstant(normalised)
}

export function toDateKey(value: Date): string {
  return romeDateKey(value)
}

export function startOfWeek(value = new Date()): Date {
  const copy = new Date(value)
  copy.setHours(0, 0, 0, 0)
  const day = copy.getDay() || 7
  copy.setDate(copy.getDate() - day + 1)
  return copy
}

export function addDays(value: Date, days: number): Date {
  const copy = new Date(value)
  copy.setDate(copy.getDate() + days)
  return copy
}

export function addMonths(value: Date, months: number): Date {
  const copy = new Date(value)
  copy.setMonth(copy.getMonth() + months)
  return copy
}

export function agendaRange(anchor = new Date(), view: AgendaView = 'week'): { from: Date; to: Date } {
  const day = new Date(anchor)
  day.setHours(0, 0, 0, 0)
  if (view === 'day') return { from: day, to: day }
  if (view === 'timeline') {
    const firstOfMonth = new Date(day.getFullYear(), day.getMonth(), 1)
    const lastOfMonth = new Date(day.getFullYear(), day.getMonth() + 1, 0)
    return { from: firstOfMonth, to: lastOfMonth }
  }
  if (view === 'month') {
    const firstOfMonth = new Date(day.getFullYear(), day.getMonth(), 1)
    const gridStart = startOfWeek(firstOfMonth)
    return { from: gridStart, to: addDays(gridStart, 41) }
  }
  const weekStart = startOfWeek(day)
  return { from: weekStart, to: addDays(weekStart, 6) }
}

export function rangeLabel(start: Date, end: Date): string {
  return `${IT_DATE.format(start)} - ${IT_DATE.format(end)}`
}

function formatTime(value: Date): string {
  return romeTime(value)
}

function durationLabel(start: Date, end: Date): string {
  const minutes = Math.max(1, Math.round((end.getTime() - start.getTime()) / 60000))
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? `${hours} h ${rest} min` : `${hours} h`
}

function kindFrom(value: unknown): AgendaEvent['kind'] {
  const text = asString(value).toLowerCase()
  if (text.includes('udienza')) return 'udienza'
  if (text.includes('scaden') || text.includes('termine')) return 'scadenza'
  if (text.includes('deposit')) return 'deposito'
  if (text.includes('call') || text.includes('video') || text.includes('teams') || text.includes('meet')) return 'call'
  if (text.includes('studio') || text.includes('intern')) return 'studio'
  return 'appuntamento'
}

function legalLabelFromText(title: string, kind: AgendaEvent['kind'], notes = ''): string {
  const text = `${title} ${kind} ${notes}`.toLowerCase()
  if (text.includes('rinvio') || text.includes('rinviata') || text.includes('differimento') || text.includes('differita')) return 'Rinvio udienza'
  if (text.includes('fissazione udienza') || text.includes('fissata udienza') || text.includes("fissata l'udienza")) return 'Fissazione udienza'
  if (text.includes('udienza')) return 'Udienza'
  if (text.includes('deposito') && (text.includes('accett') || text.includes('consegn') || text.includes('esito positivo'))) return 'Deposito accettato'
  if (text.includes('deposito')) return 'Deposito'
  if (text.includes('notifica') || text.includes('notificazione')) return 'Notifica'
  if (text.includes('termine') || text.includes('scadenza') || text.includes('decorrenza')) return 'Termine giuridico'
  if (text.includes('pec') || text.includes('cancelleria')) return 'Comunicazione PEC'
  return 'Adempimento'
}

function priorityFrom(value: unknown): AgendaPriority {
  const text = asString(value).toLowerCase()
  if (text.includes('critic') || text.includes('urgent')) return 'critica'
  if (text.includes('alta')) return 'alta'
  if (text.includes('bassa')) return 'bassa'
  return 'media'
}

function syncFrom(value: unknown): AgendaSyncStatus {
  const text = asString(value).toLowerCase()
  if (text.includes('erro')) return 'errore'
  if (text.includes('sync') || text.includes('sincron')) return 'sincronizzato'
  if (text.includes('locale')) return 'locale'
  return 'da_sincronizzare'
}

function toneFor(kind: AgendaEvent['kind'], priority: AgendaPriority, completed = false): Tone {
  if (completed) return 'success'
  if (priority === 'critica') return 'danger'
  if (priority === 'alta') return 'warning'
  if (kind === 'udienza') return 'orange'
  if (kind === 'deposito' || kind === 'scadenza') return 'danger'
  if (kind === 'call') return 'success'
  if (kind === 'studio') return 'purple'
  return 'primary'
}

function remoteHearingUrlFrom(value: unknown, detailLines: string[]): string {
  const candidates = [asString(value), ...detailLines]
  for (const candidate of candidates) {
    const match = candidate.match(/https?:\/\/[^\s<>"']+/i)
    if (!match) continue
    const url = match[0].replace(/[.,;:)\]}]+$/, '')
    try {
      const parsed = new URL(url)
      if (parsed.protocol === 'https:' || parsed.protocol === 'http:') return parsed.toString()
    } catch {
      // Il collegamento non viene reso interattivo se non è un URL valido.
    }
  }
  return ''
}

function pickFirst(record: Record<string, unknown>, keys: string[]): unknown {
  for (const key of keys) {
    const value = record[key]
    if (value !== undefined && value !== null && String(value).trim() !== '') return value
  }
  return ''
}

function fallbackEnd(start: Date, rawEnd: unknown, rawDuration: unknown): Date {
  const parsed = parseDate(rawEnd)
  if (parsed && parsed.getTime() > start.getTime()) return parsed
  const requestedMinutes = Number(rawDuration)
  const minutes = Number.isFinite(requestedMinutes) && requestedMinutes > 0 ? requestedMinutes : 60
  return new Date(start.getTime() + minutes * 60000)
}

export function normalizeAgendaEvent(item: unknown, index = 0): AgendaEvent | null {
  if (!isRecord(item)) return null
  const rawStart = pickFirst(item, ['start', 'data_ora', 'dataOra', 'datetime', 'inizio', 'date'])
  const start = parseDate(rawStart)
  if (!start) return null
  const end = fallbackEnd(start, pickFirst(item, ['end', 'fine', 'data_fine']), pickFirst(item, ['duration', 'durata_minuti']))
  const kind = kindFrom(pickFirst(item, ['kind', 'tipo', 'type', 'categoria', 'badge']))
  const priority = priorityFrom(pickFirst(item, ['priority', 'priorita', 'tone', 'badge']))
  const title = asString(pickFirst(item, ['title', 'titolo', 'oggetto', 'name']), 'Appuntamento')
  const court = asString(pickFirst(item, ['court', 'tribunale', 'ufficio']))
  const matter = asString(pickFirst(item, ['matter', 'procedimento', 'fascicolo', 'rg']))
  const matterId = asString(pickFirst(item, ['matterId', 'id_fascicolo', 'fascicolo_id']))
  const client = asString(pickFirst(item, ['client', 'cliente', 'nome_cliente', 'parte']))
  const clientId = asString(pickFirst(item, ['clientId', 'id_cliente', 'cliente_id']))
  const location = asString(pickFirst(item, ['location', 'luogo', 'aula', 'indirizzo']))
  const notes = asString(pickFirst(item, ['notes', 'note', 'descrizione']))
  const legalLabel = asString(pickFirst(item, ['legalLabel', 'legal_label', 'etichettaGiuridica', 'etichetta_giuridica'])) || legalLabelFromText(title, kind, notes)
  const originTitle = asString(pickFirst(item, ['originTitle', 'origin_title', 'originalTitle', 'original_title']), title)
  const displayTitle = asString(pickFirst(item, ['displayTitle', 'display_title', 'titoloOperativo', 'titolo_operativo'])) || [client, matter].filter(Boolean).join(' · ') || title
  const backendSubtitle = asString(pickFirst(item, ['subtitle', 'sottotitolo']))
  const subtitle = backendSubtitle || [matter, court, location].filter(Boolean).join(' - ') || asString(pickFirst(item, ['descrizione', 'note']))
  const detailLines = asStringArray(pickFirst(item, ['detailLines', 'detail_lines', 'dettagli']))
  const status = asString(pickFirst(item, ['status', 'stato']), 'programmato')
  const completed = item.completed === true || ['completato', 'completata', 'eseguito', 'eseguita', 'fatto', 'chiuso', 'chiusa'].includes(status.toLowerCase())
  const remoteHearingUrl = remoteHearingUrlFrom(
    pickFirst(item, ['remoteHearingUrl', 'remote_hearing_url', 'videoUrl', 'meetingUrl', 'joinUrl']),
    detailLines,
  )
  return {
    id: asString(pickFirst(item, ['id', 'uuid', 'pk']), `agenda-${index}`),
    title,
    displayTitle,
    legalLabel,
    originTitle,
    detailTitle: asString(pickFirst(item, ['detailTitle', 'detail_title', 'titoloDettaglio']), legalLabel),
    detailLines,
    proceduralFinding: asString(item.proceduralFinding),
    subtitle,
    date: toDateKey(start),
    start: start.toISOString(),
    end: end.toISOString(),
    timeLabel: asString(pickFirst(item, ['timeLabel', 'time_label', 'orarioLabel', 'orario_label']), formatTime(start)),
    durationLabel: asString(pickFirst(item, ['durationLabel', 'duration_label', 'durataLabel', 'durata_label']), durationLabel(start, end)),
    kind,
    priority,
    tone: toneFor(kind, priority, completed),
    location,
    court,
    matter,
    matterId,
    client,
    clientId,
    owner: asString(pickFirst(item, ['owner', 'responsabile', 'avvocato']), 'Studio'),
    status,
    source: asString(pickFirst(item, ['source', 'fonte']), 'agenda studio'),
    sourceHref: asString(pickFirst(item, ['sourceHref', 'source_href'])),
    sourceLabel: asString(pickFirst(item, ['sourceLabel', 'source_label'])),
    sourceKind: asString(pickFirst(item, ['sourceKind', 'source_kind'])),
    sourceVerified: item.sourceVerified === true || item.source_verified === true,
    sourceCandidates: normalizeSourceCandidates(item.sourceCandidates),
    syncStatus: syncFrom(pickFirst(item, ['syncStatus', 'sync_status', 'sync', 'stato_sync'])),
    notes,
    href: asString(pickFirst(item, ['href', 'url']), '/agenda'),
    remoteHearingDetected: item.remoteHearingDetected === true || item.remote_hearing_detected === true,
    remoteHearingUrl,
    remoteHearingVerified: item.remoteHearingVerified === true || item.remote_hearing_verified === true,
    remoteHearingMode: asString(pickFirst(item, ['remoteHearingMode', 'remote_hearing_mode', 'hearingMode', 'modalita_udienza']), remoteHearingUrl ? 'Da remoto' : ''),
    remoteHearingSource: asString(pickFirst(item, ['remoteHearingSource', 'remote_hearing_source'])),
    remoteHearingPlatform: asString(pickFirst(item, ['remoteHearingPlatform', 'remote_hearing_platform'])),
    remoteHearingMeetingId: asString(pickFirst(item, ['remoteHearingMeetingId', 'remote_hearing_meeting_id'])),
    remoteHearingPasscode: asString(pickFirst(item, ['remoteHearingPasscode', 'remote_hearing_passcode'])),
    remoteHearingAccessInfo: asString(pickFirst(item, ['remoteHearingAccessInfo', 'remote_hearing_access_info'])),
    remoteHearingPdfRequired: item.remoteHearingPdfRequired === true || item.remote_hearing_pdf_required === true,
    completed,
    pendingCount: Math.max(0, Number(pickFirst(item, ['pendingCount', 'pending_count']) || 0) || 0),
    contextLine: asString(pickFirst(item, ['contextLine', 'context_line'])) || [client, matter, court].filter(Boolean).join(' · '),
  }
}

export function buildAgendaPageData(
  events: AgendaEvent[], anchor = new Date(), source = 'api', view: AgendaView = 'week', periodo?: AgendaDateRange,
): AgendaPageData {
  const todayKey = toDateKey(new Date())
  const range = periodo ?? agendaRange(anchor, view)
  const ordered = [...events].sort((a, b) => new Date(a.start).getTime() - new Date(b.start).getTime())
  const from = toDateKey(range.from)
  const to = toDateKey(range.to)
  const periodEvents = ordered.filter((event) => event.date >= from && event.date <= to)
  const totalDays = Math.max(1, Math.round((range.to.getTime() - range.from.getTime()) / 86400000) + 1)
  const eventsByDate = new Map<string, AgendaEvent[]>()
  for (const event of periodEvents) {
    const dailyEvents = eventsByDate.get(event.date)
    if (dailyEvents) dailyEvents.push(event)
    else eventsByDate.set(event.date, [event])
  }
  const dateKeys = periodo && view === 'timeline'
    ? [...eventsByDate.keys()]
    : Array.from({ length: totalDays }, (_, index) => toDateKey(addDays(range.from, index)))
  const days: AgendaDay[] = dateKeys.map(iso => {
    const day = new Date(iso + 'T12:00:00')
    return {
      id: iso,
      iso,
      label: String(day.getDate()),
      weekday: IT_WEEKDAY.format(day).replace('.', ''),
      month: IT_MONTH.format(day).replace('.', ''),
      isToday: iso === todayKey,
      isWeekend: day.getDay() === 0 || day.getDay() === 6,
      isOutsideMonth: view === 'month' && day.getMonth() !== anchor.getMonth(),
      events: eventsByDate.get(iso) ?? [],
    }
  })
  return {
    generatedAt: new Date().toISOString(),
    source,
    diagnostic: '',
    days,
    events: ordered,
    summary: {
      today: ordered.filter((event) => event.date === todayKey).length,
      week: periodEvents.length,
      hearings: periodEvents.filter((event) => event.kind === 'udienza').length,
      deadlines: periodEvents.filter((event) => event.kind === 'scadenza' || event.kind === 'deposito').length,
      unsynced: periodEvents.filter((event) => event.syncStatus !== 'sincronizzato').length,
      critical: periodEvents.filter((event) => !event.completed && (event.priority === 'critica' || event.priority === 'alta')).length,
      nextEvent: ordered.find((event) => !event.completed && new Date(event.start).getTime() >= Date.now()),
    },
  }
}

export function eventTopPercent(event: AgendaEvent): number {
  const start = parseDate(event.start) ?? new Date()
  const minutes = start.getHours() * 60 + start.getMinutes()
  return Math.max(0, Math.min(100, ((minutes - 8 * 60) / (12 * 60)) * 100))
}

export function eventHeightPixels(event: AgendaEvent): number {
  const start = parseDate(event.start) ?? new Date()
  const end = parseDate(event.end) ?? new Date(start.getTime() + 60 * 60000)
  const minutes = Math.max(30, Math.round((end.getTime() - start.getTime()) / 60000))
  return Math.max(54, Math.min(132, Math.round((minutes / 60) * 70)))
}

function timeParts(value: string): { hours: number; minutes: number } | null {
  const [hourRaw, minuteRaw] = value.split(':')
  const hours = Number(hourRaw)
  const minutes = Number(minuteRaw)
  if (!Number.isFinite(hours) || !Number.isFinite(minutes)) return null
  return { hours, minutes }
}

function endpointUrl(path: string, from: string, to: string, statoStorico = ''): string {
  const params = new URLSearchParams()
  if (path.includes('/api/v1/ui/agenda')) {
    params.set('from', from)
    params.set('to', to)
    const selectedId = currentAgendaRouteId()
    if (selectedId) params.set('selected_id', selectedId)
    if (statoStorico) params.set('stato_storico', statoStorico)
  } else {
    params.set('data_inizio', from)
    params.set('data_fine', to)
    params.set('per_page', '200')
  }
  return `${path}?${params.toString()}`
}

function currentAgendaRouteId(): string {
  const match = window.location.pathname.match(/^\/agenda\/([^/]+)/)
  if (!match || ['nuovo', 'importa'].includes(match[1])) return ''
  return decodeURIComponent(match[1])
}

async function fetchAgendaEndpoint(path: string, from: string, to: string, statoStorico: string): Promise<{ items: unknown[]; source: string }> {
  const response = await fetch(endpointUrl(path, from, to, statoStorico), {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error('Agenda non disponibile. Riprova tra poco.')
  const payload = await response.json() as unknown
  if ((!Array.isArray(payload) && (!isRecord(payload) || !['events', 'data', 'items'].some(key => Array.isArray(payload[key]))))
    || (isRecord(payload) && payload.ok === false)) throw new Error('I dati dell’agenda non sono disponibili. Riprova tra poco.')
  const source = isRecord(payload) ? asString(payload.source, path) : path
  return { items: asArray(payload), source }
}

export async function getAgendaPage(anchor = new Date(), view: AgendaView = 'week', periodo?: AgendaDateRange, statoStorico = ''): Promise<AgendaPageData> {
  const range = periodo ?? agendaRange(anchor, view)
  const from = toDateKey(range.from)
  const to = toDateKey(range.to)
  try {
    const result = await fetchAgendaEndpoint('/api/v1/ui/agenda', from, to, statoStorico)
    const failures: string[] = []
    const events = result.items.flatMap((item, index) => {
      try {
        const event = normalizeAgendaEvent(item, index)
        return event ? [event] : []
      } catch (error) {
        failures.push(error instanceof Error ? error.message : 'Evento non leggibile')
        return []
      }
    })
    const payload = buildAgendaPageData(events, anchor, result.source, view, periodo)
    payload.diagnostic = failures.join(' | ')
    if (failures.length) payload.source = 'parziale'
    return payload
  } catch (error) {
    const payload = buildAgendaPageData([], anchor, 'errore_controllato', view, periodo)
    payload.diagnostic = error instanceof Error ? error.message : 'Caricamento non disponibile'
    return payload
  }
}

export function moveEventToDay(event: AgendaEvent, dayIso: string): AgendaEvent {
  return moveEventToDateTime(event, dayIso)
}

export function moveEventToDateTime(event: AgendaEvent, dayIso: string, time?: string): AgendaEvent {
  const start = parseDate(event.start) ?? new Date()
  const end = parseDate(event.end) ?? new Date(start.getTime() + 60 * 60000)
  const targetTime = time || romeTime(start)
  if (dayIso === romeDateKey(start) && targetTime === romeTime(start)) return event
  const movedStart = romeInstant(`${dayIso}T${targetTime}`)
  if (!movedStart) return event
  const durationMs = Math.max(60000, end.getTime() - start.getTime())
  const movedEnd = new Date(movedStart.getTime() + durationMs)
  return {
    ...event,
    date: dayIso,
    start: movedStart.toISOString(),
    end: movedEnd.toISOString(),
    timeLabel: formatTime(movedStart),
    durationLabel: durationLabel(movedStart, movedEnd),
    syncStatus: 'da_sincronizzare',
  }
}
