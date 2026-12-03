import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  Bell,
  CalendarCheck,
  CalendarDays,
  CalendarPlus,
  CheckCircle2,
  ChevronRight,
  Clock3,
  FileText,
  Info,
  Landmark,
  MapPin,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  UserRound,
  X,
} from 'lucide-react'
import type { Tone } from '../data'
import { romeInstant, romeTimeRange } from '../agendaTime'
import { bozzeAgendaLex } from '../agendaLex'
import { useOperationalRefresh } from '../hooks/useOperationalRefresh'
import { mergeRegistryRefresh } from '../features/anagrafiche/mergeRegistryRefresh'
import { redirectAfterSuccess, submitFormJson } from '../formSubmit'
import { Badge } from './dashboard'
import { useBusyActivity } from '../ui/useBusyActivity'
import './NuovoAppuntamentoPage.css'
import { CampoData } from '../ui/CampoData'

type AppointmentType = 'UDIENZA' | 'CONSULTAZIONE' | 'DEPOSITO' | 'SCADENZA' | 'RIUNIONE' | 'ALTRO'

type AppointmentForm = {
  titolo: string
  tipo: AppointmentType
  data: string
  ora: string
  durata: string
  reminder: string
  luogo: string
  cliente: string
  cf_cliente: string
  id_cliente: string
  id_fascicolo: string
  from_cliente: string
  procedimento: string
  tribunale: string
  avvocato: string
  note: string
}

type ClientSuggestion = {
  id?: string
  nome?: string
  cognome?: string
  ragione_sociale?: string
  nome_completo?: string
  codice_fiscale?: string
  email?: string
  procedimento?: string
  numero_procedimento?: string
  tribunale?: string
  avvocato?: string
}

const textKeys = [
  'nome_completo',
  'nomeCompleto',
  'denominazione',
  'ragione_sociale',
  'ragioneSociale',
  'titolo',
  'title',
  'label',
  'name',
  'value',
] as const

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function asText(value: unknown, fallback = ''): string {
  try {
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value).trim()
    if (Array.isArray(value)) {
      return value
        .map((item) => asText(item))
        .filter(Boolean)
        .join(' ')
        .trim() || fallback
    }
    if (isRecord(value)) {
      for (const key of textKeys) {
        const text = asText(value[key])
        if (text) return text
      }
    }
  } catch {
    return fallback
  }
  return fallback
}

function firstText(record: Record<string, unknown>, keys: string[], fallback = ''): string {
  for (const key of keys) {
    const text = asText(record[key])
    if (text) return text
  }
  return fallback
}

function nestedRecord(record: Record<string, unknown>, key: string): Record<string, unknown> {
  const value = record[key]
  return isRecord(value) ? value : {}
}

async function safeJson(response: Response): Promise<unknown> {
  const contentType = response.headers.get('content-type') || ''
  if (!contentType.toLowerCase().includes('application/json')) return null
  try {
    return await response.json() as unknown
  } catch {
    return null
  }
}

type AgendaApiItem = {
  id: string
  titolo: string
  data_ora: string
  durata_minuti?: number
  stato?: string
  luogo?: string
}

type CompletionCheck = {
  id: string
  label: string
  help: string
  ok: boolean
  required?: boolean
}
type SubmitState = { saving: boolean; tone: 'success' | 'danger' | 'neutral'; message: string }

type AppointmentTypeMeta = {
  value: AppointmentType
  label: string
  description: string
  duration: string
  reminder: string
  tone: Tone
}

const appointmentTypes: AppointmentTypeMeta[] = [
  {
    value: 'UDIENZA',
    label: 'Udienza',
    description: 'Comparizione, camera di consiglio o trattazione con ufficio giudiziario.',
    duration: '60',
    reminder: '60',
    tone: 'primary',
  },
  {
    value: 'CONSULTAZIONE',
    label: 'Consultazione',
    description: 'Incontro con cliente, assistito o potenziale cliente.',
    duration: '45',
    reminder: '30',
    tone: 'success',
  },
  {
    value: 'RIUNIONE',
    label: 'Riunione',
    description: 'Meeting interno, controparte, CTU, mediatore o collaboratori.',
    duration: '60',
    reminder: '30',
    tone: 'purple',
  },
  {
    value: 'DEPOSITO',
    label: 'Deposito',
    description: 'Attività telematica, deposito atto o adempimento collegato.',
    duration: '30',
    reminder: '120',
    tone: 'warning',
  },
  {
    value: 'SCADENZA',
    label: 'Scadenza',
    description: 'Promemoria operativo con effetto su termini e agenda.',
    duration: '15',
    reminder: '1440',
    tone: 'danger',
  },
  {
    value: 'ALTRO',
    label: 'Altro',
    description: 'Impegno generico dello studio.',
    duration: '30',
    reminder: '60',
    tone: 'neutral',
  },
]

const statiAppuntamento: Record<string, string> = {
  PROGRAMMATO: 'Programmato',
  CONFERMATO: 'Confermato',
  COMPLETATO: 'Completato',
  ANNULLATO: 'Annullato',
  RINVIATO: 'Rinviato',
}

const officeKinds = [
  'Tribunale',
  'Procura',
  "Corte d'Appello",
  'Cassazione',
  'G.d.P.',
  'Minori',
  'Sorv.',
  'TAR',
  'CdS',
  'CGARS',
  'CGT',
  'CPT',
]

function initialForm(bozza: ReturnType<typeof bozzeAgendaLex.leggi> = null): AppointmentForm {
  const params = new URLSearchParams(window.location.search)
  const oraParam = bozza?.ora ?? params.get('ora') ?? '09:00'
  const requestedType = String(bozza?.tipo ?? params.get('tipo') ?? '').toUpperCase()
  const typeMeta = appointmentTypes.find((item) => item.value === requestedType) ?? appointmentTypes[0]
  return {
    titolo: bozza?.titolo ?? params.get('titolo') ?? '',
    tipo: typeMeta.value,
    data: bozza?.data ?? params.get('data') ?? '',
    ora: /^\d{2}:\d{2}$/.test(oraParam) ? oraParam : '09:00',
    durata: bozza?.durata ?? typeMeta.duration,
    reminder: typeMeta.reminder,
    luogo: '',
    cliente: '',
    cf_cliente: '',
    id_cliente: params.get('id_cliente') ?? '',
    id_fascicolo: params.get('id_fascicolo') ?? '',
    from_cliente: params.get('from_cliente') ?? '',
    procedimento: '',
    tribunale: '',
    avvocato: '',
    note: params.get('note')?.slice(0, 4000) ?? '',
  }
}

function editAppointmentId(): string {
  const match = window.location.pathname.match(/^\/agenda\/([^/]+)\/modifica$/)
  return match ? decodeURIComponent(match[1]) : ''
}

function clientName(client: Partial<ClientSuggestion> | null | undefined): string {
  if (!client) return ''
  return (
    asText(client.nome_completo) ||
    [asText(client.nome), asText(client.cognome)].filter(Boolean).join(' ').trim() ||
    asText(client.ragione_sociale) ||
    ''
  )
}

function normaliseClientSuggestion(value: unknown): ClientSuggestion | null {
  if (!isRecord(value)) return null
  const cliente = isRecord(value.cliente) ? value.cliente : value
  const recapiti = nestedRecord(cliente, 'recapiti')
  const contatti = nestedRecord(cliente, 'contatti')
  const procedimenti = Array.isArray(cliente.procedimenti) ? cliente.procedimenti.filter(isRecord) : []
  const primoProcedimento = procedimenti.find((item) => firstText(item, ['numero_rg', 'numeroRg', 'numero_procedimento', 'procedimento', 'rg'])) || {}
  const numeroProcedimento = firstText(cliente, ['numero_procedimento', 'numeroProcedimento', 'procedimento', 'rg']) ||
    firstText(primoProcedimento, ['numero_procedimento', 'numeroProcedimento', 'procedimento', 'numero_rg', 'numeroRg', 'rg'])
  const annoProcedimento = firstText(primoProcedimento, ['anno', 'anno_rg', 'annoRg'])
  const procedimento = numeroProcedimento && annoProcedimento && !numeroProcedimento.includes('/')
    ? `RG ${numeroProcedimento}/${annoProcedimento}`
    : numeroProcedimento
  const suggestion: ClientSuggestion = {
    id: firstText(cliente, ['id', 'uuid', 'pk', 'id_cliente', 'idCliente']),
    nome: firstText(cliente, ['nome', 'first_name', 'firstName']),
    cognome: firstText(cliente, ['cognome', 'last_name', 'lastName']),
    ragione_sociale: firstText(cliente, ['ragione_sociale', 'ragioneSociale', 'denominazione']),
    nome_completo: firstText(cliente, ['nome_completo', 'nomeCompleto', 'display_name', 'displayName', 'label', 'name']),
    codice_fiscale: firstText(cliente, ['codice_fiscale', 'codiceFiscale', 'cf_cliente', 'partita_iva', 'partitaIva', 'identificativo_fiscale']),
    email: firstText(cliente, ['email', 'mail']) || firstText(recapiti, ['email', 'mail']) || firstText(contatti, ['email', 'mail']),
    procedimento,
    numero_procedimento: firstText(cliente, ['numero_procedimento', 'numeroProcedimento']) || procedimento,
    tribunale: firstText(cliente, ['tribunale', 'ufficio', 'court']) || firstText(primoProcedimento, ['tribunale', 'ufficio', 'court']),
    avvocato: firstText(cliente, ['avvocato', 'avvocato_referente', 'responsabile']) || firstText(primoProcedimento, ['avvocato', 'avvocato_referente', 'responsabile']),
  }
  return clientName(suggestion) || suggestion.id ? suggestion : null
}

function clientSuggestionsFromPayload(payload: unknown): ClientSuggestion[] {
  const source = Array.isArray(payload)
    ? payload
    : isRecord(payload) && Array.isArray(payload.data)
      ? payload.data
      : isRecord(payload) && Array.isArray(payload.items)
        ? payload.items
        : isRecord(payload) && Array.isArray(payload.clienti)
          ? payload.clienti
          : isRecord(payload) && Array.isArray(payload.results)
            ? payload.results
            : isRecord(payload) && Array.isArray(payload.rows)
              ? payload.rows
              : isRecord(payload)
                ? [payload]
                : []
  return source
    .map((item) => normaliseClientSuggestion(item))
    .filter((item): item is ClientSuggestion => Boolean(item))
    .slice(0, 8)
}

function normaliseAgendaApiItem(value: unknown, index: number): AgendaApiItem | null {
  if (!isRecord(value)) return null
  const dataOra = firstText(value, ['data_ora', 'dataOra', 'datetime', 'inizio', 'start', 'data'])
  if (!dataOra) return null
  return {
    id: firstText(value, ['id', 'uuid', 'pk'], `agenda-${index}`),
    titolo: firstText(value, ['titolo', 'title', 'oggetto', 'name'], 'Appuntamento'),
    data_ora: dataOra.includes('T') ? dataOra : `${dataOra}T00:00:00`,
    durata_minuti: Number(value.durata_minuti ?? value.durataMinuti ?? value.duration ?? 60),
    stato: firstText(value, ['stato', 'status']),
    luogo: firstText(value, ['luogo', 'location', 'aula']),
  }
}

function agendaItemsFromPayload(payload: unknown): AgendaApiItem[] {
  const source = Array.isArray(payload)
    ? payload
    : isRecord(payload) && Array.isArray(payload.data)
      ? payload.data
      : isRecord(payload) && Array.isArray(payload.items)
        ? payload.items
        : isRecord(payload) && Array.isArray(payload.events)
          ? payload.events
          : []
  return source
    .map((item, index) => normaliseAgendaApiItem(item, index))
    .filter((item): item is AgendaApiItem => Boolean(item))
}

function formFromAgendaRecord(record: Record<string, unknown>, current: AppointmentForm): AppointmentForm {
  const dataOra = firstText(record, ['data_ora', 'dataOra', 'datetime', 'inizio', 'start', 'data'])
  const safeDataOra = dataOra.includes('T') ? dataOra : dataOra ? `${dataOra}T${current.ora}:00` : ''
  const tipo = firstText(record, ['tipo', 'kind', 'type'], current.tipo).toUpperCase()
  const allowedType = appointmentTypes.some((item) => item.value === tipo) ? tipo as AppointmentType : current.tipo
  return {
    ...current,
    titolo: firstText(record, ['titolo', 'title', 'oggetto', 'name'], current.titolo),
    tipo: allowedType,
    data: safeDataOra.slice(0, 10) || current.data,
    ora: safeDataOra.slice(11, 16) || current.ora,
    durata: String(record.durata_minuti ?? record.durataMinuti ?? record.duration ?? current.durata),
    reminder: String(record.reminder_minuti ?? record.reminderMinuti ?? current.reminder),
    luogo: firstText(record, ['luogo', 'location', 'aula'], current.luogo),
    cliente: firstText(record, ['cliente', 'client', 'nome_cliente'], current.cliente),
    cf_cliente: firstText(record, ['cf_cliente', 'codice_fiscale'], current.cf_cliente).toUpperCase(),
    id_cliente: firstText(record, ['id_cliente', 'client_id'], current.id_cliente),
    id_fascicolo: firstText(record, ['id_fascicolo'], current.id_fascicolo),
    procedimento: firstText(record, ['procedimento', 'matter', 'rg'], current.procedimento),
    tribunale: firstText(record, ['tribunale', 'court', 'ufficio'], current.tribunale),
    avvocato: firstText(record, ['avvocato', 'owner', 'responsabile'], current.avvocato),
    note: firstText(record, ['note', 'notes', 'descrizione'], current.note),
  }
}

function formatDateLabel(date: string): string {
  if (!date) return 'Data da impostare'
  try {
    return new Date(`${date}T12:00:00`).toLocaleDateString('it-IT', {
      timeZone: 'Europe/Rome',
      weekday: 'long',
      day: 'numeric',
      month: 'long',
      year: 'numeric',
    })
  } catch {
    return date
  }
}

function formatRange(form: AppointmentForm): string {
  if (!form.ora) return 'Ora da impostare'
  if (!form.data) return 'Data da impostare'
  return romeTimeRange(form.data, form.ora, Math.max(Number(form.durata || 60), 1))
}

function buildSuggestedTitle(form: AppointmentForm): string {
  const cliente = form.cliente.trim()
  const procedimento = form.procedimento.trim()
  const tribunale = form.tribunale.trim()

  if (form.tipo === 'UDIENZA') {
    return [
      'Udienza',
      procedimento || '',
      cliente ? `- ${cliente}` : '',
      tribunale ? `(${tribunale})` : '',
    ].filter(Boolean).join(' ')
  }

  if (form.tipo === 'CONSULTAZIONE') return `Consultazione${cliente ? ` - ${cliente}` : ''}`
  if (form.tipo === 'RIUNIONE') return `Riunione${cliente ? ` - ${cliente}` : ''}`
  if (form.tipo === 'DEPOSITO') return `Deposito${procedimento ? ` ${procedimento}` : ''}${cliente ? ` - ${cliente}` : ''}`
  if (form.tipo === 'SCADENZA') return `Scadenza${procedimento ? ` ${procedimento}` : ''}${cliente ? ` - ${cliente}` : ''}`
  return cliente ? `Appuntamento - ${cliente}` : 'Appuntamento studio'
}

function formatAgendaItemRange(item: AgendaApiItem): string {
  try {
    const start = romeInstant(asText(item.data_ora))
    if (!start) return 'Orario non valido nel fuso italiano'
    const end = new Date(start.getTime() + Math.max(Number(item.durata_minuti ?? 60), 1) * 60000)
    return `${start.toLocaleTimeString('it-IT', { timeZone: 'Europe/Rome', hour: '2-digit', minute: '2-digit' })} - ${end.toLocaleTimeString('it-IT', { timeZone: 'Europe/Rome', hour: '2-digit', minute: '2-digit' })}`
  } catch {
    return asText(item.data_ora, 'Orario non disponibile')
  }
}

function Field({
  label,
  required,
  icon,
  children,
  wide = false,
}: {
  label: string
  required?: boolean
  icon?: ReactNode
  children: ReactNode
  wide?: boolean
}) {
  return (
    <div className={`iu-appt-field ${wide ? 'is-wide' : ''}`}>
      <span className="iu-appt-label">
        {icon}
        {label}
        {required ? <b>*</b> : null}
      </span>
      {children}
    </div>
  )
}

export function NuovoAppuntamentoPage() {
  const editId = editAppointmentId()
  const idBozzaLex = editId ? '' : new URLSearchParams(window.location.search).get('bozza_lex') || ''
  const [propostaSpostamento] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    const data = params.get('lex_data') || ''
    const ora = params.get('lex_ora') || ''
    const versione = params.get('lex_versione') || ''
    return editId && /^\d{4}-\d{2}-\d{2}$/.test(data) && /^\d{2}:\d{2}$/.test(ora) && /^[a-f0-9]{64}$/.test(versione)
      ? { data, ora, versione } : null
  })
  const [propostaStato] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    const stato = params.get('lex_stato') || ''
    const versione = params.get('lex_versione') || ''
    return editId && Object.hasOwn(statiAppuntamento, stato) && /^[a-f0-9]{64}$/.test(versione)
      ? { stato, versione } : null
  })
  const [statoRegistrato, setStatoRegistrato] = useState('')
  const [statoProposta, setStatoProposta] = useState<'applicata' | 'superata' | ''>('')
  const [bozzaLex] = useState(() => bozzeAgendaLex.leggi(idBozzaLex))
  const [form, setForm] = useState<AppointmentForm>(() => initialForm(bozzaLex))
  const [clientMatches, setClientMatches] = useState<ClientSuggestion[]>([])
  const [clientDropdownOpen, setClientDropdownOpen] = useState(false)
  const [clientLoading, setClientLoading] = useState(false)
  const [dayEvents, setDayEvents] = useState<AgendaApiItem[]>([])
  const [agendaLoading, setAgendaLoading] = useState(false)
  const [agendaError, setAgendaError] = useState('')
  const [agendaRetry, setAgendaRetry] = useState(0)
  const [showValidation, setShowValidation] = useState(false)
  const [submitState, setSubmitState] = useState<SubmitState>({ saving: false, tone: 'neutral', message: '' })
  const courtInputRef = useRef<HTMLInputElement>(null)
  const currentForm = useRef(form)
  currentForm.current = form
  const persistedForm = useRef<AppointmentForm | undefined>(undefined)
  const [expectedVersion, setExpectedVersion] = useState('')
  const [concurrentFields, setConcurrentFields] = useState<string[]>([])
  const [recordError, setRecordError] = useState('')
  const [recordLoading, setRecordLoading] = useState(Boolean(editId))
  useBusyActivity(clientLoading, 'Ricerca del cliente…')
  useBusyActivity(agendaLoading, 'Caricamento degli appuntamenti…')
  useBusyActivity(recordLoading, 'Caricamento dell’appuntamento…')
  useBusyActivity(submitState.saving, 'Salvataggio dell’appuntamento…')
  const requestSequence = useRef(0)
  const savingRef = useRef(false)

  const typeMeta = appointmentTypes.find((item) => item.value === form.tipo) ?? appointmentTypes[0]
  const suggestedTitle = useMemo(() => buildSuggestedTitle(form), [form])
  const isEditMode = Boolean(editId)
  const formAction = isEditMode ? `/agenda/${encodeURIComponent(editId)}/modifica` : '/agenda/nuovo'

  const qualityChecks = useMemo<CompletionCheck[]>(() => [
    {
      id: 'titolo',
      label: 'Titolo operativo',
      help: 'Deve permettere di riconoscere subito fascicolo, cliente o attività.',
      ok: form.titolo.trim().length >= 4,
      required: true,
    },
    {
      id: 'quando',
      label: 'Data e ora',
      help: 'Necessarie per agenda, reminder e feed iCal/WebCal.',
      ok: Boolean(form.data && form.ora && romeInstant(`${form.data}T${form.ora}`)),
      required: true,
    },
    {
      id: 'durata',
      label: 'Durata credibile',
      help: 'Valore minimo 5 minuti, utile per evitare sovrapposizioni.',
      ok: Number(form.durata) >= 5,
      required: true,
    },
    {
      id: 'cliente',
      label: 'Cliente collegato',
      help: 'Consigliato per recuperare la pratica dalla Ricerca Studio e da Lex.',
      ok: Boolean(form.cliente.trim()),
    },
    {
      id: 'cf',
      label: 'Codice fiscale pulito',
      help: 'Se presente, resta in maiuscolo e agganciabile alle anagrafiche.',
      ok: !form.cf_cliente || /^[A-Z0-9]{11,16}$/.test(form.cf_cliente),
    },
    {
      id: 'ufficio',
      label: 'Ufficio giudiziario',
      help: 'Per le udienze conviene indicare tribunale, procura, TAR o altro ufficio.',
      ok: form.tipo !== 'UDIENZA' || Boolean(form.tribunale.trim()),
    },
    {
      id: 'reminder',
      label: 'Promemoria presidiato',
      help: 'Un avviso prima dell’impegno riduce il rischio di dimenticanze.',
      ok: Number(form.reminder) > 0,
    },
  ], [form])

  const completion = qualityChecks.filter((check) => check.ok).length
  const requiredOk = qualityChecks.filter((check) => check.required).every((check) => check.ok)

  const conflicts = useMemo(() => {
    const start = romeInstant(`${form.data}T${form.ora}`)?.getTime() ?? null
    const duration = Math.max(Number(form.durata || 60), 1)
    if (!form.data || start === null || !Number.isFinite(duration)) return []
    const end = start + duration * 60000

    return dayEvents.filter((item) => {
      if (item.id === editId) return false
      if (item.stato === 'ANNULLATO' || item.stato === 'COMPLETATO') return false
      const itemStart = romeInstant(asText(item.data_ora))?.getTime() ?? null
      if (itemStart === null) return false
      const itemEnd = itemStart + Math.max(Number(item.durata_minuti ?? 60), 1) * 60000
      return itemStart < end && itemEnd > start
    })
  }, [dayEvents, editId, form.data, form.durata, form.ora])

  const canSubmit = requiredOk && !recordLoading && !agendaLoading && !agendaError && conflicts.length === 0 && !concurrentFields.length && !recordError && (!isEditMode || Boolean(expectedVersion))
  const cancelHref = form.from_cliente ? `/clienti/${encodeURIComponent(form.from_cliente)}`
    : form.id_fascicolo ? `/fascicoli/${encodeURIComponent(form.id_fascicolo)}#udienze`
    : form.id_cliente ? `/clienti/${encodeURIComponent(form.id_cliente)}` : '/agenda'
  const safeClientMatches = useMemo(() => clientMatches, [clientMatches])

  const update = (field: keyof AppointmentForm, value: string) => {
    setForm((current) => ({ ...current, [field]: value }))
    if (!savingRef.current) setSubmitState({ saving: false, tone: 'neutral', message: 'Modifiche non ancora salvate.' })
  }

  const refreshAppointment = useCallback(async () => {
    if (!editId || savingRef.current) return
    const sequence = ++requestSequence.current
    try {
      const response = await fetch(`/api/agenda/${encodeURIComponent(editId)}`, {
        credentials: 'same-origin', headers: { Accept: 'application/json' },
      })
      const record = await safeJson(response)
      if (sequence !== requestSequence.current) return
      if (!response.ok || !isRecord(record) || record.id !== editId || !record.expected_version) {
        throw new Error('Non è stato possibile caricare l’appuntamento. La bozza è conservata.')
      }
      const incoming = formFromAgendaRecord(record, initialForm())
      const merged = mergeRegistryRefresh(currentForm.current, persistedForm.current ?? initialForm(), incoming)
      let valori = merged.values
      if (!persistedForm.current && propostaSpostamento) {
        if (record.expected_version === propostaSpostamento.versione) {
          valori = { ...valori, data: propostaSpostamento.data, ora: propostaSpostamento.ora }
          setStatoProposta('applicata')
        } else {
          setStatoProposta('superata')
        }
      }
      persistedForm.current = incoming
      currentForm.current = valori
      setForm(valori)
      setExpectedVersion(String(record.expected_version))
      setStatoRegistrato(asText(record.stato))
      setConcurrentFields((previous) => [...new Set([...previous, ...merged.conflicts])]
        .filter((key) => merged.values[key as keyof AppointmentForm] !== incoming[key as keyof AppointmentForm]))
      setRecordError('')
    } catch (error) {
      if (sequence !== requestSequence.current) return
      setRecordError(error instanceof Error ? error.message : 'Caricamento non riuscito. La bozza è conservata.')
      throw error
    } finally { if (sequence === requestSequence.current) setRecordLoading(false) }
  }, [editId, propostaSpostamento])
  useEffect(() => {
    if (!editId) return
    void refreshAppointment().catch(() => undefined)
    return () => { requestSequence.current += 1 }
  }, [editId, refreshAppointment])
  useOperationalRefresh(['agenda'], refreshAppointment)
  const refreshDayAvailability = useCallback(async () => {
    setAgendaRetry((value) => value + 1)
  }, [])
  useOperationalRefresh(['agenda'], refreshDayAvailability)

  const refreshDefaults = useCallback(async () => {
    if (editId) return
    const identifier = form.id_fascicolo
    setRecordLoading(true)
    setRecordError('')
    try {
      const response = await fetch(`/api/v1/ui/agenda/nuovo/defaults${identifier ? `?id_fascicolo=${encodeURIComponent(identifier)}` : ''}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      const payload = await safeJson(response)
      if (currentForm.current.id_fascicolo !== identifier) return
      if (!response.ok || !isRecord(payload) || payload.ok !== true) {
        throw new Error(isRecord(payload) ? firstText(payload, ['message'], 'Dati del fascicolo non caricati.') : 'Dati del fascicolo non caricati.')
      }
      if (identifier && payload.id_fascicolo !== identifier) throw new Error('Collegamento al fascicolo non confermato.')
      setForm(current => ({ ...current,
        avvocato: current.avvocato || firstText(payload, ['avvocato', 'responsabile']),
        id_cliente: current.id_cliente || firstText(payload, ['id_cliente']),
        cliente: current.cliente || firstText(payload, ['cliente']),
        procedimento: current.procedimento || firstText(payload, ['procedimento']),
        tribunale: current.tribunale || firstText(payload, ['tribunale']),
      }))
    } catch (error) {
      if (currentForm.current.id_fascicolo === identifier) setRecordError(error instanceof Error ? error.message : 'Dati del fascicolo non caricati.')
    } finally {
      if (currentForm.current.id_fascicolo === identifier) setRecordLoading(false)
    }
  }, [editId, form.id_fascicolo])
  useEffect(() => { void refreshDefaults() }, [refreshDefaults])

  useEffect(() => {
    if (!form.id_cliente) return
    let alive = true
    fetch(`/api/clienti/${encodeURIComponent(form.id_cliente)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then((response) => response.ok ? safeJson(response) : null)
      .then((payload) => normaliseClientSuggestion(payload))
      .then((client) => {
        if (!alive || !client) return
        setForm((current) => ({
          ...current,
          cliente: current.cliente || clientName(client),
          cf_cliente: (current.cf_cliente || client.codice_fiscale || '').toUpperCase(),
          procedimento: current.id_fascicolo ? current.procedimento : current.procedimento || client.procedimento || client.numero_procedimento || '',
          tribunale: current.id_fascicolo ? current.tribunale : current.tribunale || client.tribunale || '',
          avvocato: current.avvocato || client.avvocato || '',
        }))
      })
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [form.id_cliente])

  useEffect(() => {
    const query = form.cliente.trim()
    if (query.length < 2) {
      setClientMatches([])
      setClientDropdownOpen(false)
      return
    }

    let alive = true
    const timer = window.setTimeout(() => {
      setClientLoading(true)
      const params = new URLSearchParams({ q: query, autocomplete: '1', limit: '8' })
      fetch(`/api/clienti?${params.toString()}`, {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
      })
        .then((response) => response.ok ? safeJson(response) : [])
        .then((data) => {
          if (!alive) return
          setClientMatches(clientSuggestionsFromPayload(data))
          setClientDropdownOpen(true)
        })
        .catch(() => {
          if (!alive) return
          setClientMatches([])
          setClientDropdownOpen(true)
        })
        .finally(() => {
          if (alive) setClientLoading(false)
        })
    }, 180)

    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [form.cliente])

  useEffect(() => {
    if (!form.data) {
      setDayEvents([])
      return
    }

    let alive = true
    setAgendaLoading(true)
    setAgendaError('')
    fetch(`/api/agenda?da=${encodeURIComponent(form.data)}&a=${encodeURIComponent(form.data)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error('Controllo disponibilità non riuscito. Riprova prima di salvare.')
        return safeJson(response)
      })
      .then((data) => {
        if (!Array.isArray(data)) throw new Error('Risposta Agenda non valida.')
        if (alive) setDayEvents(agendaItemsFromPayload(data))
      })
      .catch(() => {
        if (alive) setAgendaError('Controllo disponibilità non riuscito. Riprova prima di salvare.')
      })
      .finally(() => {
        if (alive) setAgendaLoading(false)
      })

    return () => {
      alive = false
    }
  }, [form.data, agendaRetry])

  const selectClient = (client: ClientSuggestion) => {
    const safeClient = normaliseClientSuggestion(client)
    if (!safeClient) return
    const name = clientName(safeClient)
    if (!name && !safeClient.id) return
    setForm((current) => ({
      ...current,
      cliente: name || current.cliente,
      id_cliente: safeClient.id || current.id_cliente,
      cf_cliente: (safeClient.codice_fiscale || current.cf_cliente || '').toUpperCase(),
      // La scheda cliente può descrivere un altro procedimento della stessa
      // persona: la scelta del cliente già collegato conserva il fascicolo.
      procedimento: current.id_fascicolo && safeClient.id === current.id_cliente ? current.procedimento
        : safeClient.procedimento || safeClient.numero_procedimento || current.procedimento,
      tribunale: current.id_fascicolo && safeClient.id === current.id_cliente ? current.tribunale
        : safeClient.tribunale || current.tribunale,
      avvocato: safeClient.avvocato || current.avvocato,
    }))
    setClientDropdownOpen(false)
  }

  const applyTypePreset = (nextType: AppointmentType) => {
    const preset = appointmentTypes.find((item) => item.value === nextType) ?? appointmentTypes[0]
    setForm((current) => {
      const next = {
        ...current,
        tipo: nextType,
        durata: preset.duration,
        reminder: preset.reminder,
      }
      return {
        ...next,
        titolo: current.titolo.trim() ? current.titolo : buildSuggestedTitle(next),
      }
    })
  }

  const applyOfficeKind = (kind: string) => {
    const value = kind === 'Cassazione' ? 'Corte di Cassazione' : `${kind} di `
    update('tribunale', value)
    window.setTimeout(() => courtInputRef.current?.focus(), 0)
  }

  const applySuggestedTitle = () => {
    update('titolo', suggestedTitle)
  }

  const salvaStatoProposto = async () => {
    if (!propostaStato || expectedVersion !== propostaStato.versione || savingRef.current || recordError) return
    savingRef.current = true
    requestSequence.current += 1
    setSubmitState({ saving: true, tone: 'neutral', message: 'Salvataggio in corso...' })
    const body = new FormData()
    body.set('stato', propostaStato.stato)
    body.set('expected_version', propostaStato.versione)
    try {
      const result = await submitFormJson(`/agenda/${encodeURIComponent(editId)}/stato`, body)
      setSubmitState({ saving: false, tone: 'success', message: result.message || 'Stato aggiornato.' })
      redirectAfterSuccess(result, cancelHref)
    } catch (error) {
      setSubmitState({ saving: false, tone: 'danger', message: error instanceof Error ? error.message : 'Stato non aggiornato.' })
      savingRef.current = false
      await refreshAppointment().catch(() => undefined)
    } finally { savingRef.current = false }
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (savingRef.current) return
    if (!canSubmit) {
      setShowValidation(true)
      setSubmitState({ saving: false, tone: 'danger', message: 'Completa i campi obbligatori e risolvi le sovrapposizioni.' })
      return
    }
    savingRef.current = true
    requestSequence.current += 1
    setSubmitState({ saving: true, tone: 'neutral', message: 'Salvataggio in corso...' })
    const submittedForm = { ...currentForm.current }
    try {
      const result = await submitFormJson(formAction, new FormData(event.currentTarget))
      if (idBozzaLex) bozzeAgendaLex.rimuovi(idBozzaLex)
      setSubmitState({ saving: false, tone: 'success', message: result.message || 'Appuntamento salvato.' })
      const embedded = new URLSearchParams(window.location.search).get('embed') === 'source' && window.parent !== window
      if (embedded && isEditMode) {
        // Il commit è confermato: conserva eventuali modifiche digitate durante
        // l'invio e ricarica la nuova versione senza navigare fuori dal pannello.
        persistedForm.current = submittedForm
        savingRef.current = false
        await refreshAppointment().catch(() => undefined)
      } else if (embedded && result.id) {
        window.location.assign(`/agenda/${encodeURIComponent(result.id)}/modifica?embed=source`)
      } else {
        redirectAfterSuccess(result, cancelHref)
      }
    } catch (error) {
      setSubmitState({ saving: false, tone: 'danger', message: error instanceof Error ? error.message : 'Salvataggio non riuscito.' })
      savingRef.current = false
      await refreshAppointment().catch(() => undefined)
    } finally { savingRef.current = false }
  }

  return (
    <main className="iu-appointment-page" aria-label={isEditMode ? 'Modifica appuntamento' : 'Nuovo appuntamento'}>
      <section className="iu-appt-hero">
        <div className="iu-appt-hero__main">
          <span className="iu-appt-eyebrow">
            <CalendarPlus size={16} />
            Agenda studio
          </span>
          <h1>{isEditMode ? 'Modifica appuntamento' : 'Nuovo appuntamento'}</h1>
          <p>{isEditMode ? "Aggiorna l'impegno mantenendo controlli, sovrapposizioni e collegamenti allo studio." : 'Inserimento rapido, leggibile e controllato per udienze, consultazioni, riunioni, depositi e scadenze.'}</p>
        </div>
        <div className="iu-appt-hero__actions">
          <a className="iu-appt-ghost" href="/agenda">
            <ArrowLeft size={16} />
            Agenda
          </a>
          <a className="iu-appt-ghost" href="/impostazioni/calendario">
            <CalendarCheck size={16} />
            Sincronizza calendari
          </a>
        </div>
      </section>

      {idBozzaLex && !bozzaLex ? (
        <p className="iu-appt-validation" role="status">La bozza di Lex è scaduta o non è disponibile in questa sessione. Puoi compilare il modulo qui.</p>
      ) : null}
      {statoProposta ? (
        <p className="iu-appt-validation" role="status">{statoProposta === 'applicata'
          ? 'Data e orario proposti da Lex. Verifica la disponibilità e salva l’appuntamento.'
          : 'L’appuntamento è cambiato dopo la proposta. Riapri la richiesta da Lex per aggiornarla.'}</p>
      ) : null}
      {propostaStato && !recordLoading && !recordError ? (
        <section className="iu-appt-card" aria-label="Stato proposto da Lex">
          {expectedVersion === propostaStato.versione ? (
            <>
              <p>Stato registrato {statiAppuntamento[statoRegistrato] || statoRegistrato}. Stato proposto {statiAppuntamento[propostaStato.stato]}.</p>
              <button type="button" className="iu-appt-outline" disabled={submitState.saving} onClick={() => void salvaStatoProposto()}>Conferma nuovo stato</button>
            </>
          ) : <p role="status">L’appuntamento è cambiato dopo la proposta. Riapri la richiesta da Lex per aggiornarla.</p>}
        </section>
      ) : null}
      <div className="iu-appt-layout">
        <form className="iu-appt-form" onSubmit={handleSubmit}>
          {isEditMode ? <input type="hidden" name="expected_version" value={expectedVersion} /> : null}
          {recordLoading ? <p className="iu-appt-validation" role="status">Caricamento dell’appuntamento…</p> : null}
          {recordError ? <div className="iu-appt-validation" role="alert"><span>{recordError}</span><button className="iu-appt-outline" type="button" onClick={() => { void (isEditMode ? refreshAppointment() : refreshDefaults()).catch(() => undefined) }}>Riprova caricamento</button></div> : null}
          <input type="hidden" name="id_cliente" value={form.id_cliente} />
          <input type="hidden" name="id_fascicolo" value={form.id_fascicolo} />
          <input type="hidden" name="from_cliente" value={form.from_cliente} />

          <section className="iu-appt-card">
            <header className="iu-appt-card__head">
              <div>
                <CalendarDays size={18} />
                <span>
                  <strong>Dati appuntamento</strong>
                  <small>Campi principali e collegamenti operativi</small>
                </span>
              </div>
              <Badge tone={typeMeta.tone}>{typeMeta.label}</Badge>
            </header>

            <div className="iu-appt-typegrid" aria-label="Tipi di appuntamento">
              {appointmentTypes.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className={`iu-appt-type ${form.tipo === item.value ? 'is-active' : ''}`}
                  onClick={() => applyTypePreset(item.value)}
                >
                  <span>{item.label}</span>
                  <small>{item.description}</small>
                </button>
              ))}
            </div>

            <div className="iu-appt-form-grid">
              <Field label="Titolo" required icon={<FileText size={16} />} wide>
                <div className="iu-appt-titleline">
                  <input
                    name="titolo"
                    value={form.titolo}
                    onChange={(event) => update('titolo', event.currentTarget.value)}
                    placeholder="es. Udienza RG 1234/2024 - Rossi c/ Bianchi"
                    required
                  />
                  <button type="button" onClick={applySuggestedTitle}>
                    <Sparkles size={15} />
                    Completa
                  </button>
                </div>
              </Field>

              <Field label="Tipo" required icon={<Info size={16} />}>
                <select
                  name="tipo" aria-label="Tipo appuntamento"
                  value={form.tipo}
                  onChange={(event) => applyTypePreset(event.currentTarget.value as AppointmentType)}
                  required
                >
                  {appointmentTypes.map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                  ))}
                </select>
              </Field>

              <Field label="Data" required icon={<CalendarDays size={16} />}>
                <CampoData
                  name="data" aria-label="Data appuntamento"
                  value={form.data}
                  onChange={(valore) => update('data', valore)}
                  required
                />
              </Field>

              <Field label="Ora" required icon={<Clock3 size={16} />}>
                <input
                  name="ora" aria-label="Ora appuntamento"
                  type="time"
                  value={form.ora}
                  onChange={(event) => update('ora', event.currentTarget.value)}
                  required
                />
              </Field>

              <Field label="Durata (minuti)" icon={<Clock3 size={16} />}>
                <input
                  name="durata" aria-label="Durata in minuti"
                  type="number"
                  min="5"
                  step="5"
                  value={form.durata}
                  onChange={(event) => update('durata', event.currentTarget.value)}
                />
              </Field>

              <Field label="Promemoria (min prima)" icon={<Bell size={16} />}>
                <input
                  name="reminder" aria-label="Promemoria in minuti"
                  type="number"
                  min="0"
                  value={form.reminder}
                  onChange={(event) => update('reminder', event.currentTarget.value)}
                />
              </Field>

              <Field label="Luogo / Aula" icon={<MapPin size={16} />}>
                <input
                  name="luogo"
                  value={form.luogo}
                  onChange={(event) => update('luogo', event.currentTarget.value)}
                  placeholder="es. Aula 3 - Piano 2, Studio, Teams"
                />
              </Field>

              <Field label="Cliente" icon={<UserRound size={16} />}>
                <div className="iu-appt-client-combo">
                  <Search size={16} />
                  <input
                    name="cliente"
                    value={form.cliente}
                    onFocus={() => {
                      if (form.cliente.trim().length > 1) setClientDropdownOpen(true)
                    }}
                    onBlur={() => window.setTimeout(() => setClientDropdownOpen(false), 160)}
                    onChange={(event) => {
                      const value = event.currentTarget.value
                      setForm((current) => ({
                        ...current,
                        cliente: value,
                        id_cliente: '',
                        cf_cliente: '',
                        procedimento: '',
                        tribunale: '',
                      }))
                    }}
                    placeholder="Digita per cercare..."
                    autoComplete="off"
                  />
                  {form.cliente ? (
                    <button
                      type="button"
                      aria-label="Svuota cliente"
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => setForm((current) => ({
                        ...current,
                        cliente: '',
                        cf_cliente: '',
                        id_cliente: '',
                        procedimento: '',
                        tribunale: '',
                      }))}
                    >
                      <X size={14} />
                    </button>
                  ) : null}
                  {clientDropdownOpen ? (
                    <div className="iu-appt-client-menu">
                      {clientLoading ? <span>Ricerca clienti...</span> : null}
                      {!clientLoading && !safeClientMatches.length ? <span>Nessun cliente trovato</span> : null}
                      {safeClientMatches.map((client, index) => {
                        const name = clientName(client)
                        const detail = asText(client.codice_fiscale) || asText(client.email) || 'Anagrafica studio'
                        return (
                          <button
                            key={client.id || name || `cliente-${index}`}
                            type="button"
                            onMouseDown={(event) => event.preventDefault()}
                            onClick={() => selectClient(client)}
                          >
                            <strong>{name || 'Cliente senza nome'}</strong>
                            <small>{detail}</small>
                          </button>
                        )
                      })}
                    </div>
                  ) : null}
                </div>
              </Field>

              <Field label="Codice fiscale cliente" icon={<ShieldCheck size={16} />}>
                <input
                  className="iu-appt-uppercase"
                  name="cf_cliente"
                  value={form.cf_cliente}
                  onChange={(event) => update('cf_cliente', event.currentTarget.value.toUpperCase().replace(/\s/g, '').slice(0, 16))}
                  placeholder="RSSMRA80A01H501Z"
                  maxLength={16}
                />
              </Field>

              <Field label="Numero procedimento" icon={<FileText size={16} />}>
                <input
                  name="procedimento"
                  value={form.procedimento}
                  onChange={(event) => update('procedimento', event.currentTarget.value)}
                  placeholder="RG 1234/2024"
                />
              </Field>

              <Field label="Tribunale / Ufficio" icon={<Landmark size={16} />}>
                <div className="iu-appt-office">
                  <div className="iu-appt-office__chips" aria-label="Scorciatoie ufficio giudiziario">
                    {officeKinds.map((kind) => (
                      <button key={kind} type="button" onClick={() => applyOfficeKind(kind)}>
                        {kind}
                      </button>
                    ))}
                  </div>
                  <input
                    ref={courtInputRef}
                    name="tribunale"
                    value={form.tribunale}
                    onChange={(event) => update('tribunale', event.currentTarget.value)}
                    placeholder="Cerca per città o nome..."
                  />
                </div>
              </Field>

              <Field label="Avvocato responsabile" icon={<UserRound size={16} />}>
                <input
                  name="avvocato"
                  value={form.avvocato}
                  onChange={(event) => update('avvocato', event.currentTarget.value)}
                  placeholder="Avv. Mario Rossi"
                />
              </Field>

              <Field label="Note" icon={<FileText size={16} />} wide>
                <textarea
                  name="note"
                  value={form.note}
                  onChange={(event) => update('note', event.currentTarget.value)}
                  placeholder="Note libere, collegamenti al fascicolo, indicazioni per collaboratori..."
                  rows={4}
                />
              </Field>
            </div>

            {showValidation && !canSubmit ? (
              <div className="iu-appt-validation" role="alert">
                <AlertTriangle size={16} />
                Completa i campi obbligatori e risolvi eventuali sovrapposizioni prima di salvare.
              </div>
            ) : null}

            <div className="iu-appt-submitbar">
              {agendaError ? <div className="iu-appt-validation iu-appt-submitbar__conflict" role="alert"><span>{agendaError}</span><button className="iu-appt-outline" type="button" onClick={() => setAgendaRetry((value) => value + 1)}>Riprova disponibilità</button></div> : null}
          {concurrentFields.length ? <div className="iu-appt-validation iu-appt-submitbar__conflict" role="alert"><span>Un altro utente ha aggiornato dati che stai modificando. La tua bozza è conservata; confronta i dati aggiornati prima di salvare.</span><button className="iu-appt-outline" type="button" onClick={() => { if (persistedForm.current) { currentForm.current = persistedForm.current; setForm(persistedForm.current) } setConcurrentFields([]); setSubmitState({ saving: false, tone: 'neutral', message: 'Dati aggiornati caricati nel modulo.' }) }}>Usa dati aggiornati</button></div> : null}
              <a className="iu-appt-cancel" href={cancelHref}>Annulla</a>
              <button className="iu-appt-outline" type="button" onClick={applySuggestedTitle}>
                <Sparkles size={16} />
                Completa titolo
              </button>
              <button className="iu-appt-submit" type="submit" disabled={!canSubmit || submitState.saving}>
                <Send size={16} />
                {submitState.saving ? 'Salvataggio...' : isEditMode ? 'Salva modifiche' : 'Aggiungi appuntamento'}
              </button>
            </div>
            {submitState.message ? (
              <p className={`iu-appt-validation iu-appt-validation--${submitState.tone}`} role={submitState.tone === 'danger' ? 'alert' : 'status'}>
                {submitState.tone === 'danger' ? <AlertTriangle size={16} /> : <CheckCircle2 size={16} />}
                {submitState.message}
              </p>
            ) : null}
          </section>
        </form>

        <aside className="iu-appt-side" aria-label="Controlli appuntamento">
          <section className="iu-appt-side-card iu-appt-preview">
            <header>
              <span>
                <CalendarCheck size={17} />
                Anteprima
              </span>
              <Badge tone={canSubmit ? 'success' : 'warning'}>{completion}/{qualityChecks.length}</Badge>
            </header>
            <h2>{form.titolo || suggestedTitle}</h2>
            <dl>
              <div>
                <dt>Quando</dt>
                <dd>{formatDateLabel(form.data)}</dd>
              </div>
              <div>
                <dt>Orario</dt>
                <dd>{formatRange(form)}</dd>
              </div>
              <div>
                <dt>Cliente</dt>
                <dd>{form.cliente || 'Non collegato'}</dd>
              </div>
              <div>
                <dt>Ufficio</dt>
                <dd>{form.tribunale || 'Non indicato'}</dd>
              </div>
            </dl>

            <div className={`iu-appt-conflict-box ${conflicts.length ? 'has-conflicts' : ''}`}>
              {agendaLoading ? (
                <p>Controllo disponibilità…</p>
              ) : agendaError ? (
                <p role="alert">{agendaError}</p>
              ) : conflicts.length ? (
                <>
                  <strong><AlertTriangle size={15} /> Sovrapposizione rilevata</strong>
                  {conflicts.map((item) => (
                    <span key={asText(item.id)}>{formatAgendaItemRange(item)} - {asText(item.titolo, 'Appuntamento')}</span>
                  ))}
                </>
              ) : (
                <strong><CheckCircle2 size={15} /> Nessuna sovrapposizione nota</strong>
              )}
            </div>
          </section>

          <section className="iu-appt-side-card">
            <header>
              <span>
                <ShieldCheck size={17} />
                Checklist qualità
              </span>
            </header>
            <div className="iu-appt-checks">
              {qualityChecks.map((check) => (
                <div className={check.ok ? 'is-ok' : ''} key={check.id}>
                  {check.ok ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
                  <span>
                    <strong>{check.label}{check.required ? ' *' : ''}</strong>
                    <small>{check.help}</small>
                  </span>
                </div>
              ))}
            </div>
          </section>

          <section className="iu-appt-side-card">
            <header>
              <span>
                <Info size={17} />
                Cosa è integrato
              </span>
            </header>
            <ul className="iu-appt-integrations">
              <li><ChevronRight size={14} /> Salvataggio immediato senza uscire dalla pagina</li>
              <li><ChevronRight size={14} /> Ricerca cliente collegata alle anagrafiche reali</li>
              <li><ChevronRight size={14} /> Controllo sovrapposizioni sul giorno selezionato</li>
              <li><ChevronRight size={14} /> Feed WebCal/iCal già compatibili con l’agenda</li>
              <li><ChevronRight size={14} /> Contesto appuntamento pronto per Lex e regia operativa</li>
            </ul>
          </section>
        </aside>
      </div>

    </main>
  )
}
