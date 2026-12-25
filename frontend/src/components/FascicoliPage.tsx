import { ErrorState } from '../ui/ErrorState'
import { CampoData } from '../ui/CampoData'
import { Button as ActionButton, ButtonLink as ActionButtonLink } from '../ui/Button'
import { useBusyActivity } from '../ui/useBusyActivity'
import { LoadingState } from '../ui/LoadingState'
import { documentWorkPreview } from './documentWorkWindow'
import { AttestazioneConformitaAzione } from './fascicoli/AttestaPulsante'
import { useReaderDrag } from './useReaderDrag'
import { OPERATIONAL_REFRESH_RETRY, useOperationalRefresh } from '../hooks/useOperationalRefresh'
import { coversRevisionProof, type OperationalRevisions } from '../operationalRevisionProof'
import { EconomicVerificationPanel } from './EconomicVerificationPanel'
import { SourceDocumentModal } from './SourceDocumentModal'
import { OriginaliNotificatiPanel } from './OriginaliNotificatiPanel'
import { EconomicSourceWindow } from './EconomicSourceWindow'
import { OperationalModal } from './OperationalModal'
import { AvanzamentoCaricamento, caricaDocumentiConAvanzamento, type StatoCaricamento } from './fascicoli/caricaDocumenti'
import { Fragment, Suspense, lazy, useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent, type MouseEvent, type ReactNode } from 'react'
const ViewerDocumentEditor = lazy(() => import('./ViewerDocumentEditor').then((module) => ({ default: module.ViewerDocumentEditor })))
const InvoiceReceiptsPanel = lazy(() => import('./InvoiceReceiptsPanel'))
const FascicoloRedazioneWizard = lazy(() => import('../features/documenti/RedazioneGuidataWizard').then(module => ({ default: module.RedazioneGuidataWizard })))
import {
  Archive,
  AlertTriangle,
  ArrowLeft,
  BadgeCheck,
  Bell,
  BookOpen,
  BrainCircuit,
  BriefcaseBusiness,
  Building2,
  Calculator,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  ClipboardCheck,
  Clock3,
  Copy,
  Download,
  Edit3,
  Euro,
  Eye,
  EyeOff,
  FileArchive,
  FileCheck2,
  FileDown,
  FileSignature,
  FileSearch2,
  FileText,
  Fingerprint,
  Filter,
  FolderSearch2,
  FolderOpen,
  FolderPlus,
  Gauge,
  Gavel,
  Handshake,
  Landmark,
  ListChecks,
  List,
  LayoutGrid,
  Mail,
  MapPin,
  Maximize2,
  Microscope,
  Minimize2,
  PackageCheck,
  PencilLine,
  Phone,
  Plus,
  RefreshCw,
  RotateCcw,
  RotateCw,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Save,
  Tags,
  TableProperties,
  Trash2,
  UploadCloud,
  UserRound,
  UsersRound,
  Video,
  WalletCards,
  X,
  type LucideIcon,
} from 'lucide-react'
import { Badge, Button, Panel } from './dashboard'
import { ContropartiRegistriField, type ControparteCandidata } from '../features/fascicoli/ContropartiRegistriField'
import { DocumentoOriginePec } from '../features/fascicoli/DocumentoOriginePec'
import { TestoMessaggioPec } from '../features/comunicazioni/PecCancelleriaDettaglio'
import { fraseDelRegistro } from '../features/comunicazioni/testoPec'
import { FloatingLex } from './FloatingLex'
import { SyncedTopScrollbar } from './SyncedTopScrollbar'
import { PagoPaAvvisiPanel } from './PagoPaAvvisiPanel'
import {
  IusentraContextFilters,
  IusentraDataSurface,
  IusentraFiltersBar,
  IusentraMainArea,
  IusentraMainSurface,
  IusentraPageShell,
  IusentraPanelCard,
  IusentraSupportRail,
} from './iusentra'
import {
  emptyFascicoliPage,
  emptyFascicoloDetail,
  emptyFascicoloForm,
  emptyFascicoliExport,
  formatFascicoloStatus,
  formatFascicoloType,
  getFascicoliArchive,
  getFascicoliExport,
  getFascicoliPage,
  hrefExportFascicoli,
  getFascicoliFilterPreferences,
  normalizeJudicialOffices,
  getFascicoloDetail,
  getFascicoloDetailSection,
  getFascicoloForm,
  generateFascicoloProforma,
  runFascicoliEconomicPresidio,
  saveFascicoliFilterPreferences,
  updateFascicoloPayment,
  updateFascicoloStatus,
  defaultFascicoliFilterPreferences,
  sortLabels,
  practiceFieldFilters,
  fascicoliTableColumns,
  defaultFascicoliTableColumns,
  fascicoliTableColumnGroups,
  fascicoliTableColumnPresets,
  type SortKey,
  type PracticeFilterSection,
  type FascicoliTableColumnGroup,
  type FascicoliTableColumnDefinition,
  fascicoloPaymentKinds,
  type FascicoliFilterPreferences,
  type FascicoliFieldFilterKey,
  type FascicoliFieldFilters,
  type FascicoliDisplayMode,
  type FascicoliGroupMode,
  type FascicoliRowDensity,
  type FascicoliTableColumnKey,
  type FascicoliPageData,
  type FascicoliPageParams,
  type FascicoloPaymentFilter,
  type FascicoliExportData,
  type FascicoloActivity,
  type FascicoloAuditTrail,
  type FascicoloDeadline,
  type FascicoloDocumentPresidioAction,
  type FascicoloDetailData,
  type FascicoloDeposit,
  type FascicoloDepositCatalog,
  type FascicoloDepositCatalogEntry,
  type FascicoloDocument,
  type FascicoloDetailSection,
  type FascicoloFull,
  type LexIndexingSummary,
  type FascicoloFormData,
  type JudicialOfficeOption,
  type FascicoloRow,
  type FascicoloSentenzeEconomiche,
  type FascicoloPaymentKind,
  type FascicoloPaymentItem,
  type FascicoloProformaBasis,
  type FascicoloPaymentUpdatePayload,
  type FascicoloPaymentSummary,
  type FascicoloPaymentStatus,
  type FascicoloStato,
  type FascicoloTipo,
  type KeyValue,
  type SelectOption,
  type FascicoliPagination,
} from '../fascicoliData'
import {
  NUOVO_FASCICOLO_LABELS,
  STATI_PRATICA,
  codiceOggettoPstSource,
  findPraticaCollegata,
} from '../data/praticheCollegateCatalog'
import { FormSubmitError, csrfToken, redirectAfterSuccess, submitFormJson } from '../formSubmit'
import { formatDateInputIt, formatDateIt, formatDateTimeIt, formatEuroIt } from '../formatting'
import { normaliseStudioRuntimeResult, type StudioRuntimeOffice, type StudioRuntimeResult } from '../studioModuleRuntime'
import { CodiceOggettoPstSearch } from './CodiceOggettoPstSearch'
import { ContoEconomicoPanel } from './fascicoli/ContoEconomicoPanel'
import { ContoEconomicoPulsante } from './fascicoli/ContoEconomicoPulsante'
import { FascicoloNormativaButton } from '../features/fascicoli/normativa/FascicoloNormativaButton'
import { LetturaFascicoloPanel } from './fascicoli/LetturaFascicoloPanel'
import { ControlloCatena } from './fascicoli/ControlloCatena'
import type { LetturaFascicolo } from './fascicoli/letturaFascicolo'
import { DocumentListToolbar, type DocumentSectionOption } from './fascicoloDocumenti/DocumentListToolbar'
import { useDocumentListControls, type DocumentListEntry } from './fascicoloDocumenti/useDocumentListControls'
import { useFileDropTarget } from './fascicoloDocumenti/useFileDropTarget'
import { etichetteVisibili } from './fascicoloDocumenti/etichetteDocumento'
import { ID_SEZIONI_DOCUMENTO, SEZIONI_DOCUMENTO } from './fascicoloDocumenti/sezioniDocumento'
import type { OfficeDocumentsOpenRequest } from './OfficeDocumentsPanel'
import { beginLocalSignerForegroundGrant } from '../features/telematico/localSignerForeground'
import { ProcedimentoPdpApertura } from './penalePdp/ProcedimentoPdpApertura'
import { PatApertura } from './patFormweb/PatApertura'
import { PttApertura } from './pttSigit/PttApertura'
import {
  cleanDisplayText,
  contributoAmountNumber,
  copyTextForUser,
  fascicoloOggettoRicorso,
  readContributionMemory,
  type ContributoUnificatoMemory,
} from './fascicoli/contributoUnificato'
import { AgendaFascicolo } from './fascicoli/AgendaFascicolo'
import { prossimaScadenza } from './fascicoli/agendaFascicoloVoci'
import { AgendaFascicoloCompatta } from './fascicoli/AgendaFascicoloCompatta'
import { QuadroFascicolo, useQuadroFascicolo } from './fascicoli/QuadroFascicolo'
import { SezioneFascicolo, SEZIONI_FASCICOLO, apriContenitoriDi } from './fascicoli/SezioneFascicolo'
import { TestataFascicolo } from './fascicoli/TestataFascicolo'
import { usePresenzaCtuMediazione } from './fascicoli/usePresenzaCtuMediazione'
import './FascicoliPage.css'

const FascicoloDepositoPage = lazy(() => import('./FascicoloDepositoPage').then((module) => ({ default: module.FascicoloDepositoPage })))
const CollaboratoriFascicoloPanel = lazy(() => import('./fascicoli/CollaboratoriFascicoloPanel').then((module) => ({ default: module.CollaboratoriFascicoloPanel })))
const OfficeDocumentsPanel = lazy(() => import('./OfficeDocumentsPanel').then((module) => ({ default: module.OfficeDocumentsPanel })))
const MediazioneFascicolo = lazy(() => import('./mediazione/MediazioneFascicolo'))
const PenalePdpSezione = lazy(() => import('./penalePdp/PenalePdpSezione'))
const PatFormwebSezione = lazy(() => import('./patFormweb/PatFormwebSezione'))
const CtuSection = lazy(() => import('./fascicoli/CtuSection'))
const DocumentCapture = lazy(() => import('./documentCapture/DocumentCapture'))
const FascicoloOcr = lazy(() => import('./documentCapture/FascicoloOcr'))
const GuidaPraticaSidebar = lazy(() => import('./GuidaPraticaSidebar'))
const ConservazionePanel = lazy(() => import('./fascicoli/ConservazionePanel'))
const PttSezione = lazy(() => import('./pttSigit/PttSezione'))
const FirmaRemotaPannello = lazy(() => import('./fascicoli/FirmaRemotaPannello'))
const ContributoUnificatoModal = lazy(() => import('./fascicoli/ContributoUnificatoModal'))

const PAGOPA_PST_URL = 'https://servizipst.giustizia.it/PST/it/pagopa_altripag.wp'
const PAGOPA_PST_NEW_PAYMENT_URL = 'https://servizipst.giustizia.it/PST/it/pagopa_nuovarich.wp'
const PAGOPA_PROXY_URL = '/api/v1/ui/pst/pagopa-proxy/it/pagopa_altripag.wp'
const PAGOPA_PROXY_NEW_PAYMENT_URL = '/api/v1/ui/pst/pagopa-proxy/it/pagopa_nuovarich.wp'
const PAGOPA_LOGO_URL = '/static/react/pagopa-removebg-preview.png'

type Route =
  | { kind: 'list' }
  | { kind: 'archive' }
  | { kind: 'new' }
  | { kind: 'export' }
  | { kind: 'detail'; id: string }
  | { kind: 'quadro'; id: string }
  | { kind: 'depositPrepare'; id: string }
  | { kind: 'signature'; id: string; documentId: string }
  | { kind: 'edit'; id: string }

type ComuneOption = {
  codiceIstat: string
  nome: string
  label: string
  cap: string[]
  siglaProvincia: string
  provincia: string
}

const FASCICOLO_OFFICE_KIND_FILTERS = [
  { value: '', label: 'Tutti' },
  { value: 'giudice_pace', label: 'GDP' },
  { value: 'tribunale', label: 'Tribunale' },
  { value: 'unep', label: 'UNEP' },
  { value: 'procura', label: 'Procura' },
  { value: 'corte_appello', label: 'Corte appello' },
  { value: 'tribunale_minorenni', label: 'Minorenni' },
]


/** «RG 901/2026 - Deposito note - 06/10/2026 - RG 901/2026» diventa «RG 901/2026 - Deposito note»: ruolo e data sono già mostrati (V27). */
function titoloScadenzaSenzaRipetizioni(ruolo: string, titolo: string, data: string): string {
  let testo = ` ${titolo} `
  for (const ripetuto of [ruolo, data].map((valore) => valore.trim()).filter(Boolean)) {
    testo = testo.split(` - ${ripetuto} `).join(' ').split(` ${ripetuto} - `).join(' ')
  }
  testo = testo.trim().replace(/\s+-\s*$/, '')
  // «Rinvio udienza - Rinvio di udienza»: il tipo ripetuto dopo il titolo non aggiunge nulla.
  const nucleo = (parte: string) => parte.toLowerCase().replace(/\b(di|del|della|dello|dei|delle|d)\b/g, ' ').replace(/[^a-zà-ù0-9]+/g, '')
  testo = testo.split(' - ').filter((parte, indice, parti) => indice === 0 || nucleo(parte) !== nucleo(parti[indice - 1])).join(' - ')
  return ruolo ? `${ruolo} - ${testo}` : testo
}

function comuneOptionFromPayload(value: unknown): ComuneOption | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const row = value as Record<string, unknown>
  const cap = Array.isArray(row.cap) ? row.cap.map((item) => String(item || '').trim()).filter(Boolean) : []
  const option = {
    codiceIstat: recordText(row, 'codiceIstat'),
    nome: recordText(row, 'nome'),
    label: recordText(row, 'label'),
    cap,
    siglaProvincia: recordText(row, 'siglaProvincia'),
    provincia: recordText(row, 'provincia'),
  }
  return option.codiceIstat && option.nome ? option : null
}

function comuneOptionMatches(option: ComuneOption | null, value: string): boolean {
  if (!option) return false
  const query = normaliseText(value.trim())
  return Boolean(query) && [option.nome, option.label].some((item) => normaliseText(item) === query)
}

function officeDepositoCode(office: StudioRuntimeOffice): string {
  return office.codice
}

function officeCodeMeta(office: StudioRuntimeOffice): string {
  return compactMeta([
    office.codice || office.codiceMinistero ? 'deposito telematico verificato' : '',
    office.codiceGiustiziaLocale ? 'collegamento ufficiale verificato' : '',
    office.istatCode ? 'sede verificata' : '',
  ])
}

const emptyPracticeFieldFilters: FascicoliFieldFilters = {}

const paymentFullLabels: Record<FascicoloPaymentKind, string> = {
  contributo_unificato: 'Contributo unificato',
  spese_esborsi: 'Spese/esborsi',
  fondo_spese: 'Fondo spese',
  liquidazione_giudice: 'Liquidazione giudice',
  parcella: 'Parcella',
}

const paymentColumnLabels: Record<FascicoloPaymentKind, string> = {
  contributo_unificato: 'Contributo',
  spese_esborsi: 'Spese/esborsi',
  fondo_spese: 'Fondo spese',
  liquidazione_giudice: 'Liquidazione',
  parcella: 'Parcella',
}

const economicPaymentKinds: FascicoloPaymentKind[] = fascicoloPaymentKinds

const paymentStatusOptions: Array<{ value: FascicoloPaymentStatus; label: string }> = [
  { value: 'da_registrare', label: 'Da registrare' },
  { value: 'pagato', label: 'Pagato' },
  { value: 'parziale', label: 'Parziale' },
  { value: 'non_previsto', label: 'Non previsto' },
  { value: 'da_emettere', label: 'Da emettere' },
]

// Elenco unico con due viste: operativa (default) ed economica.
// La vista è persistita nell'URL (?vista=economica) per bookmark e deep link.
type ListView = 'operativa' | 'economica'

const paymentFilterOptions: Array<{ value: FascicoloPaymentFilter; label: string }> = [
  { value: 'tutti', label: 'Tutti' },
  ...paymentStatusOptions,
]

// Stati impostabili inline dall'elenco. "da_archiviare" è derivato
// (DEFINITO + archivio pronto) e non è un target selezionabile.
const fascicoloStatusEditOptions: Array<{ value: Exclude<FascicoloStato, 'tutti'>; label: string }> = [
  { value: 'aperto', label: 'Aperto' },
  { value: 'in_corso', label: 'In corso' },
  { value: 'sospeso', label: 'Sospeso' },
  { value: 'definito', label: 'Definito' },
  { value: 'archiviato', label: 'Archiviato' },
]

// «da_archiviare» è lo stato DEFINITO con l'archivio pronto: nella select di gestione resta «Definito»,
// altrimenti il browser mostrerebbe la prima opzione («Aperto») per un fascicolo già concluso.
function statoSelezionabile(status: string): string {
  const valore = String(status || '').toUpperCase()
  return valore === 'DA_ARCHIVIARE' ? 'DEFINITO' : valore
}

function initialListView(): ListView {
  const params = new URLSearchParams(window.location.search)
  return (params.get('vista') || params.get('view')) === 'economica' ? 'economica' : 'operativa'
}

function initialDisplayMode(): FascicoliDisplayMode {
  const value = initialUrlParam('visualizzazione', 'tabella')
  return ['tabella', 'compatta', 'schede'].includes(value) ? value as FascicoliDisplayMode : 'tabella'
}

function initialGroupMode(): FascicoliGroupMode {
  const value = initialUrlParam('raggruppa', 'nessuno')
  return ['nessuno', 'gruppo', 'stato', 'tipo', 'ufficio', 'anno', 'responsabile'].includes(value) ? value as FascicoliGroupMode : 'nessuno'
}

function initialListNumber(value: string, fallback: number, maximum: number): number {
  const number = Number(value)
  return /^[1-9][0-9]*$/.test(value) && number <= maximum ? number : fallback
}

function initialFieldFilters(): FascicoliFieldFilters {
  const params = new URLSearchParams(window.location.search)
  return Object.fromEntries(
    practiceFieldFilters
      .map(({ key }) => [key, params.get(`f_${key}`)?.trim() || ''] as const)
      .filter(([, value]) => value),
  ) as FascicoliFieldFilters
}

function syncListViewInUrl(view: ListView) {
  const url = new URL(window.location.href)
  if (view === 'economica') url.searchParams.set('vista', 'economica')
  else url.searchParams.delete('vista')
  window.history.replaceState({}, '', url.toString())
}

type ListContextTarget = {
  page?: number
  pageSize?: number
  view?: ListView
  status?: FascicoloStato
  sort?: SortKey
  alertsOnly?: boolean
  communicationsOnly?: boolean
  paymentsOnly?: boolean
  missingRgOnly?: boolean
  duplicatesOnly?: boolean
  cu?: FascicoloPaymentFilter
  liquidazione?: FascicoloPaymentFilter
  parcella?: FascicoloPaymentFilter
  hash?: string
}

function listContextHref(target: ListContextTarget, common: Pick<FascicoliPageParams, 'q' | 'type' | 'court' | 'fieldFilters'>) {
  const url = new URL(window.location.href)
  for (const name of ['vista', 'status', 'sort', 'communications_only', 'alerts_only', 'alertsOnly', 'payments_only', 'paymentsOnly', 'missing_rg_only', 'missingRgOnly', 'duplicates_only', 'duplicatesOnly', 'cu', 'liquidazione', 'parcella', 'page']) url.searchParams.delete(name)
  if (target.page && target.page > 1) url.searchParams.set('page', String(target.page))
  if (target.pageSize) {
    url.searchParams.delete('pageSize')
    if (target.pageSize === 25) url.searchParams.delete('page_size')
    else url.searchParams.set('page_size', String(target.pageSize))
  }
  if (target.view === 'economica') url.searchParams.set('vista', 'economica')
  if (target.status && target.status !== 'tutti') url.searchParams.set('status', target.status)
  if (target.sort && target.sort !== 'rg') url.searchParams.set('sort', target.sort)
  if (common.q?.trim()) url.searchParams.set('q', common.q.trim()); else url.searchParams.delete('q')
  if (common.type && common.type !== 'tutti') url.searchParams.set('type', common.type); else url.searchParams.delete('type')
  if (common.court?.trim()) url.searchParams.set('court', common.court.trim()); else url.searchParams.delete('court')
  for (const [key, value] of Object.entries(common.fieldFilters || {})) { if (value.trim()) url.searchParams.set(`f_${key}`, value.trim()); else url.searchParams.delete(`f_${key}`) }
  if (target.communicationsOnly) url.searchParams.set('communications_only', '1')
  if (target.alertsOnly) url.searchParams.set('alerts_only', '1')
  if (target.paymentsOnly) url.searchParams.set('payments_only', '1')
  if (target.missingRgOnly) url.searchParams.set('missing_rg_only', '1')
  if (target.duplicatesOnly) url.searchParams.set('duplicates_only', '1')
  if (target.cu && target.cu !== 'tutti') url.searchParams.set('cu', target.cu)
  if (target.liquidazione && target.liquidazione !== 'tutti') url.searchParams.set('liquidazione', target.liquidazione)
  if (target.parcella && target.parcella !== 'tutti') url.searchParams.set('parcella', target.parcella)
  return `${url.pathname}${url.search}${target.hash || ''}`
}

function syncListContextInUrl(target: ListContextTarget, common: Pick<FascicoliPageParams, 'q' | 'type' | 'court' | 'fieldFilters'>) {
  window.history.replaceState({}, '', listContextHref(target, common))
}

function initialUrlParam(name: string, fallback = ''): string {
  return new URLSearchParams(window.location.search).get(name) || fallback
}

function initialUrlBool(...names: string[]): boolean {
  const params = new URLSearchParams(window.location.search)
  return names.some((name) => ['1', 'true', 'si', 'sì'].includes((params.get(name) || '').toLowerCase()))
}

function hasExplicitListPreferenceParams(): boolean {
  const params = new URLSearchParams(window.location.search)
  return [
    'q',
    'client',
    'rg',
    'type',
    'status',
    'court',
    'sort',
    'secondary_sort',
    'view',
    'vista',
    'visualizzazione',
    'raggruppa',
    'alerts_only',
    'alertsOnly',
    'communications_only',
    'payments_only',
    'paymentsOnly',
    'missing_rg_only',
    'missingRgOnly',
    'duplicates_only',
    'duplicatesOnly',
    'cu',
    'contributo_unificato',
    'fondo_spese',
    'fondoSpese',
    'liquidazione',
    'liquidazione_giudice',
    'parcella',
    'page',
    'page_size',
    'pageSize',
  ].some((name) => params.has(name)) || Array.from(params.keys()).some((name) => name.startsWith('f_'))
}

function initialStatusFilter(): FascicoloStato {
  const raw = initialUrlParam('status').toLowerCase()
  return ['aperto', 'in_corso', 'definito', 'da_archiviare', 'archiviato', 'sospeso'].includes(raw) ? raw as FascicoloStato : 'tutti'
}

function initialTypeFilter(): FascicoloTipo {
  const raw = initialUrlParam('type').toLowerCase()
  return ['civile', 'penale', 'amministrativo', 'tributario', 'lavoro', 'stragiudiziale', 'altro'].includes(raw)
    ? raw as FascicoloTipo
    : 'tutti'
}

function initialSortFilter(): SortKey {
  const raw = initialUrlParam('sort', 'rg').toLowerCase()
  return raw in sortLabels ? raw as SortKey : 'rg'
}

function initialPaymentFilter(name: string): FascicoloPaymentFilter {
  const raw = initialUrlParam(name).toLowerCase()
  return ['non_previsto', 'da_registrare', 'pagato', 'parziale', 'da_emettere'].includes(raw) ? raw as FascicoloPaymentFilter : 'tutti'
}

function toSavedSortKey(value: string): SortKey {
  return value in sortLabels ? value as SortKey : defaultFascicoliFilterPreferences.sort as SortKey
}

function toSavedListView(value: string): ListView {
  return value === 'economica' ? 'economica' : 'operativa'
}

function toSavedPaymentFilter(value: string): FascicoloPaymentFilter {
  return ['non_previsto', 'da_registrare', 'pagato', 'parziale', 'da_emettere'].includes(value) ? value as FascicoloPaymentFilter : 'tutti'
}

function filterPreferencesSignature(preferences: FascicoliFilterPreferences): string {
  return JSON.stringify({
    type: preferences.type,
    status: preferences.status,
    sort: preferences.sort,
    secondarySort: preferences.secondarySort,
    view: preferences.view,
    displayMode: preferences.displayMode,
    groupBy: preferences.groupBy,
    visibleColumns: preferences.visibleColumns,
    rowDensity: preferences.rowDensity,
    court: preferences.court.trim(),
    fieldFilters: Object.fromEntries(Object.entries(preferences.fieldFilters).sort(([a], [b]) => a.localeCompare(b))),
    alertsOnly: preferences.alertsOnly,
    communicationsOnly: preferences.communicationsOnly,
    paymentsOnly: preferences.paymentsOnly,
    missingRgOnly: preferences.missingRgOnly,
    duplicatesOnly: preferences.duplicatesOnly,
    cu: preferences.cu,
    liquidazione: preferences.liquidazione,
    parcella: preferences.parcella,
    pageSize: preferences.pageSize,
  })
}

function fascicoliListCacheKey(params: FascicoliPageParams): string {
  const normalized = [
    params.page || 1,
    params.pageSize || 25,
    (params.q || '').trim(),
    params.type || 'tutti',
    params.status || 'tutti',
    (params.court || '').trim(),
    params.sort || 'rg',
    params.secondarySort || '',
    params.view || 'operativa',
    JSON.stringify(Object.fromEntries(Object.entries(params.fieldFilters || {}).sort(([a], [b]) => a.localeCompare(b)))),
    params.alertsOnly ? '1' : '0',
    params.communicationsOnly ? '1' : '0',
    params.paymentsOnly ? '1' : '0',
    params.missingRgOnly ? '1' : '0',
    params.duplicatesOnly ? '1' : '0',
    params.cu || 'tutti',
    params.fondoSpese || 'tutti',
    params.liquidazione || 'tutti',
    params.parcella || 'tutti',
  ]
  return normalized.map((value) => encodeURIComponent(String(value))).join('|')
}

function formatCurrency(value: number): string {
  return formatEuroIt(value)
}

function parseRoute(): Route {
  const rawPath = window.location.pathname.replace(/\/+$/, '') || '/'
  const path = rawPath.startsWith('/app-v2/fascicoli') ? rawPath.slice('/app-v2'.length) || '/fascicoli' : rawPath
  const prefix = '/fascicoli'
  const rest = path.startsWith(prefix) ? path.slice(prefix.length).replace(/^\//, '') : ''
  if (!rest) return { kind: 'list' }
  if (rest === 'archivio') return { kind: 'archive' }
  if (rest === 'nuovo') return { kind: 'new' }
  if (rest === 'esporta' || rest === 'export') return { kind: 'export' }
  const parts = rest.split('/').filter(Boolean)
  if (parts.length >= 4 && parts[1] === 'documenti' && parts[3] === 'firma') {
    return { kind: 'signature', id: decodeURIComponent(parts[0]), documentId: decodeURIComponent(parts[2]) }
  }
  if (parts.length >= 3 && parts[1] === 'deposito' && parts[2] === 'prepara') return { kind: 'depositPrepare', id: decodeURIComponent(parts[0]) }
  if (parts.length >= 2 && parts[1] === 'quadro') return { kind: 'quadro', id: decodeURIComponent(parts[0]) }
  if (parts.length >= 2 && parts[1] === 'modifica') return { kind: 'edit', id: decodeURIComponent(parts[0]) }
  return { kind: 'detail', id: decodeURIComponent(parts[0] || '') }
}

function normaliseText(value: string): string {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

function isInsideQuery(item: FascicoloRow, query: string): boolean {
  const needle = normaliseText(query.trim())
  if (!needle) return true
  const haystack = normaliseText([
    item.ref,
    item.internalRef,
    item.title,
    item.subtitle,
    item.client,
    item.court,
    item.rg,
    formatFascicoloType(item.type),
    formatFascicoloStatus(item.status),
  ].join(' '))
  return haystack.includes(needle)
}

/** Tono del badge dello stato unico dichiarato dal quadro del fascicolo. */
function statoPraticaTono(codice: string, fallback: FascicoloRow['tone']): FascicoloRow['tone'] {
  const toni: Record<string, FascicoloRow['tone']> = { in_corso: 'primary', definita: 'success', da_archiviare: 'warning', archiviata: 'neutral', sospesa: 'warning' }
  return toni[codice] || fallback
}

function openDetailSectionById(id: string) {
  const element = document.getElementById(id)
  const section = element instanceof HTMLDetailsElement ? element : element?.closest('details')
  // Il pannello sta dentro una delle otto sezioni numerate: si aprono sezione e pannello insieme.
  apriContenitoriDi(element)
  // Un'ancora-alias dentro un pannello (es. #conformita) porta al suo riquadro, non all'inizio della sezione.
  const aliasTarget = element?.classList.contains('iu-fas-anchor-alias') && element.parentElement?.tagName === 'SECTION' ? element.parentElement : null
  if (element) window.requestAnimationFrame(() => (aliasTarget || section || element).scrollIntoView({ behavior: 'smooth', block: 'start' }))
  if (window.location.hash !== `#${id}`) window.history.replaceState(null, '', `#${id}`)
}

function relataListHref(item: FascicoloRow): string {
  return item.relataHref || `${item.href}#relata-notifica`
}

const statCardContextHref: Record<string, string> = {
  Attivi: '/fascicoli',
  'In corso': '?status=in_corso',
  'Da archiviare': '?status=da_archiviare',
  Economico: '?vista=economica&payments_only=1',
  Registrato: '?vista=economica',
  Parcelle: '?vista=economica&parcella=da_emettere',
  Doppioni: '?duplicates_only=1',
  'RG da acquisire': '?missing_rg_only=1',
  Documenti: '?sort=documenti',
  Comunicazioni: '?alerts_only=1',
}

/** Colonna «Prossima scadenza»: un termine aperto ma già decorso si dichiara «scaduta», mai come prossimo. */
function nextDeadlineCellLabel(item: FascicoloRow): string {
  const label = item.nextDeadline || 'n.d.'
  const iso = String(item.nextDeadlineIso || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso) || ['definito', 'da_archiviare', 'archiviato'].includes(item.status)) return label
  const today = formatDateInputIt(new Date())
  return iso < today ? `scaduta il ${label}` : label
}

function countIt(value: number, singular: string, plural: string): string {
  return `${value} ${value === 1 ? singular : plural}`
}


function deadlineUrgencyCopy(summary: FascicoliPageData['summary']) {
  const overdue = Number(summary.overdueDeadlines || 0)
  const upcoming7 = Number(summary.deadlines7 || 0)
  const urgent = Number(summary.urgentDeadlines || 0) || overdue + upcoming7
  const note = `${countIt(overdue, 'scaduta', 'scadute')}, ${countIt(upcoming7, 'entro 7 giorni', 'entro 7 giorni')}`
  const title = overdue && upcoming7
    ? 'Scadenze scadute e prossimi 7 giorni'
    : overdue
      ? 'Scadenze scadute'
      : 'Scadenze entro 7 giorni'
  const tone: FascicoloRow['tone'] = overdue ? 'danger' : urgent ? 'warning' : 'success'
  return { overdue, upcoming7, urgent, note, title, tone }
}

function StatCard({ icon, label, value, note, tone = 'primary', href, onClick, selected = false }:{icon:ReactNode; label:string; value:number|string; note:string; tone?:FascicoloRow['tone']; href?:string; onClick?:(event:MouseEvent<HTMLAnchorElement>)=>void; selected?:boolean}) {
  const isFascicoliListRoute = window.location.pathname.replace(/\/+$/, '') === '/fascicoli'
  const contextHref = href || (isFascicoliListRoute ? statCardContextHref[label] : '') || ''
  const body = (
    <>
      <div>{icon}</div>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{note}</small>
    </>
  )
  return contextHref ? <a className={`iu-fas-stat iu-fas-stat--${tone}`} href={contextHref} onClick={onClick} title={`Visualizza contesto: ${label}`} aria-label={`Visualizza contesto: ${label}`} aria-current={selected ? 'true' : undefined}>{body}</a> : <article className={`iu-fas-stat iu-fas-stat--${tone}`}>{body}</article>
}

function EmptyState({ icon, title, children, action }:{icon:ReactNode; title:string; children:ReactNode; action?:ReactNode}) {
  return (
    <section className="iu-fas-empty">
      <div>{icon}</div>
      <h2>{title}</h2>
      <p>{children}</p>
      {action}
    </section>
  )
}

type ActionPayload = {
  ok?: boolean
  messaggio?: string
  message?: string
  errore?: string
  error?: string
  redirect_url?: string
  requires_guided_completion?: boolean
  requires_local_signature?: boolean
  requires_local_pec?: boolean
  package_ready?: boolean
  id_deposito?: string
  pec_dest?: string
  oggetto_pec?: string
  corpo_pec?: string
  documenti_busta?: string[]
  next_actions?: string[]
  busta_audit?: Record<string, unknown>
  pec_sender_ready?: boolean
  local_pec?: Record<string, unknown>
  local_signature?: Record<string, unknown>
  compatibility_report?: Record<string, unknown>
}

function PostAction({ action, children, tone = 'secondary', confirm, confirmTitle = 'Conferma operazione', onDone, onError, redirectTo, title, ariaLabel }:{action:string; children:ReactNode; tone?:'primary'|'secondary'|'danger'|'ghost'; confirm?:string; confirmTitle?:string; onDone?:(message?:string)=>void; onError?:(message:string)=>void; redirectTo?:string; title?:string; ariaLabel?:string}) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [error, setError] = useState('')
  if (!action) return null
  const run = async () => {
    setBusy(true)
    setError('')
    try {
      const response = await fetch(action, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      })
      const contentType = response.headers.get('content-type') || ''
      const payload = contentType.includes('application/json') ? await response.json().catch(() => ({} as ActionPayload)) : {} as ActionPayload
      if (!response.ok || payload.ok === false) throw new Error(String(payload.messaggio || payload.errore || payload.error || `Operazione non riuscita: HTTP ${response.status}`))
      const message = String(payload.messaggio || payload.message || '')
      setConfirming(false)
      if (onDone) {
        onDone(message)
        return
      }
      const target = String(payload.redirect_url || redirectTo || response.url || '')
      if (target) window.location.href = target
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Operazione non riuscita.'
      setError(message)
      onError?.(message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <button className={`iu-fas-post iu-fas-post--${tone}`} type="button" onClick={() => confirm ? setConfirming(true) : void run()} disabled={busy} title={title} aria-label={ariaLabel}>
        {busy ? <span className="iu-fas-post__busy"><RefreshCw size={15}/> Operazione...</span> : children}
      </button>
      {!confirming && error ? <span className="iu-fas-inline-error" role="alert">{error}</span> : null}
      {confirming ? (
        <div className="iu-fas-confirm-modal" role="dialog" aria-modal="true" aria-label={confirmTitle}>
          <div className="iu-fas-confirm-modal__box">
            <strong>{confirmTitle}</strong>
            <p>{confirm}</p>
            {error ? <span className="iu-fas-inline-error">{error}</span> : null}
            <footer>
              <button type="button" onClick={() => setConfirming(false)} disabled={busy}>Annulla</button>
              <button className="is-danger" type="button" onClick={run} disabled={busy}>{busy ? 'Operazione...' : 'Conferma'}</button>
            </footer>
          </div>
        </div>
      ) : null}
    </>
  )
}

type DepositActionPayload = Record<string, string | string[]>
type BatchSignatureResult = { pinSessionId?: string; pinSessionTtlSeconds?: number }
type BatchSignatureAction = () => Promise<BatchSignatureResult | void>
type LocalSignatureCompletion = { payload: ActionPayload; submittedPayload: DepositActionPayload }
type DepositDocumentRole = 'atto_principale' | 'procura' | 'allegato_prova' | 'allegato' | 'prova_notifica' | 'fuori_busta'

type DepositPackagePreview = {
  idDeposito: string
  pecDest: string
  oggettoPec: string
  corpoPec: string
  documenti: string[]
  nextActions: string[]
  packageReady: boolean
  requiresGuidedCompletion: boolean
  requiresLocalPec: boolean
  localPec: Record<string, unknown>
  bustaAudit: Record<string, unknown>
  compatibilityReport: Record<string, unknown>
  pecSenderReady: boolean
  message: string
}

type LocalPecPasswordRequest = {
  from: string
  username: string
  to: string
  subject: string
  attachments: string[]
  resolve: (password: string) => void
  reject: (error: Error) => void
}

const SIGNATURE_INPUT_REQUIRED_PREFIX = 'SIGNATURE_INPUT_REQUIRED:'

function signatureInputRequired(message: string): Error {
  return new Error(`${SIGNATURE_INPUT_REQUIRED_PREFIX}${message}`)
}

function signatureInputRequiredMessage(message: string): string {
  return message.startsWith(SIGNATURE_INPUT_REQUIRED_PREFIX)
    ? message.slice(SIGNATURE_INPUT_REQUIRED_PREFIX.length).trim()
    : ''
}

type DepositDocumentClassification = {
  selected: boolean
  role: DepositDocumentRole
  alreadySigned: boolean
  requiresSignature?: boolean
}

type DepositCatalogPreviewOption = FascicoloDepositCatalogEntry

type DepositCatalogPreviewCategory = {
  id: string
  label: string
  total: number
  options: DepositCatalogPreviewOption[]
}

type DepositCatalogPreviewMacro = {
  id: string
  label: string
  total: number
  service: string
  categories: DepositCatalogPreviewCategory[]
}

const DEPOSIT_DOCUMENT_ROLE_OPTIONS: Array<{ value: DepositDocumentRole; label: string }> = [
  { value: 'atto_principale', label: 'Atto principale' },
  { value: 'procura', label: 'Procura alle liti' },
  { value: 'allegato', label: 'Allegato' },
  { value: 'prova_notifica', label: 'Prova notifica' },
  { value: 'fuori_busta', label: 'Fuori busta' },
]

type DepositCatalogPreviewState = {
  total: number
  macroareas: DepositCatalogPreviewMacro[]
}

const EMPTY_DEPOSIT_CATALOG_PREVIEW: DepositCatalogPreviewState = { total: 0, macroareas: [] }

function buildDepositCatalogPreviewState(catalog: FascicoloDepositCatalog | undefined): DepositCatalogPreviewState {
  const entries = (catalog?.entries || []).filter((entry) => Boolean(entry.key))
  const entryByKey = new Map(entries.map((entry) => [entry.key, entry]))
  const macroareas = (catalog?.macroareas || [])
    .map((macro) => ({
      id: macro.id,
      label: macro.label,
      total: macro.total,
      service: macro.service,
      categories: macro.categories.map((category) => ({
        id: category.id,
        label: category.label,
        total: category.total,
        options: category.optionKeys.map((key) => entryByKey.get(key)).filter(Boolean) as DepositCatalogPreviewOption[],
      })).filter((category) => category.options.length > 0),
    }))
    .filter((macro) => macro.categories.length > 0)
  return {
    total: catalog?.counts.totalDepositTypes || entries.length,
    macroareas: macroareas.length ? macroareas : buildDepositCatalogPreviewMacroareasFromEntries(entries),
  }
}

function buildDepositCatalogPreviewMacroareasFromEntries(entries: FascicoloDepositCatalogEntry[]): DepositCatalogPreviewMacro[] {
  const orderedMacroNames = entries.map((entry) => entry.macro).filter(Boolean).filter((macro, index, all) => all.indexOf(macro) === index)
  return orderedMacroNames.map((macroName) => {
    const macroEntries = entries.filter((entry) => entry.macro === macroName)
    const categoryNames = macroEntries.map((entry) => entry.category).filter(Boolean).filter((category, index, all) => all.indexOf(category) === index)
    return {
      id: depositCatalogSlug(macroName),
      label: macroName,
      total: macroEntries.length,
      service: macroEntries[0]?.ui.service || macroEntries[0]?.registry.label || '',
      categories: categoryNames.map((categoryName) => {
        const categoryEntries = macroEntries.filter((entry) => entry.category === categoryName)
        return {
          id: `${depositCatalogSlug(macroName)}-${depositCatalogSlug(categoryName)}`,
          label: categoryName,
          total: categoryEntries.length,
          options: categoryEntries,
        }
      }).filter((category) => category.options.length > 0),
    }
  }).filter((macro) => macro.categories.length > 0)
}

function depositCatalogSlug(value: string) {
  const normalized = value.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
  return normalized.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'catalogo'
}

const DEPOSIT_PROGRESS_USER_STEPS = [
  'Controllo dati deposito',
  'Firma controlli',
  'Indice documenti',
  'Preparazione pacchetto',
  'Verifica finale',
]

function depositUserControlLabel(value: string): string {
  const text = normaliseText(value)
  if (/datiatto|metadat/.test(text)) return 'Dati deposito'
  if (/indicebusta/.test(text)) return 'Indice del pacchetto'
  if (/indicedocumenti|indice document/.test(text)) return 'Indice documenti'
  if (/atto\.enc|aes|certificato|\.cer|pst/.test(text)) return 'Pacchetto protetto'
  if (/pec locale/.test(text)) return 'Invio PEC dal PC in uso'
  if (/codice deposito|codice oggetto/.test(text)) return 'Codice deposito'
  if (/ufficio/.test(text)) return 'Ufficio giudiziario'
  if (/registro/.test(text)) return 'Registro e ruolo'
  return value
}

function uniqueDepositUserList(values: string[]): string[] {
  const result: string[] = []
  for (const item of values.map(depositUserControlLabel).filter(Boolean)) {
    if (!result.includes(item)) result.push(item)
  }
  return result
}

function depositUserTransportLabel(entry: FascicoloDepositCatalogEntry): string {
  const transport = normaliseText(`${entry.ui.transport} ${entry.channel}`)
  if (/unep|notific/.test(transport)) return 'Flusso notifiche separato'
  if (/portale|upload/.test(transport)) return 'Caricamento sul portale ufficiale'
  if (/pec|atto|busta|datiatto|indice/.test(transport)) return 'Preparazione busta e invio PEC dal PC in uso'
  return entry.ui.transport || 'Preparazione deposito'
}

function depositAttachmentDisplayName(value: string): string {
  const text = value.trim()
  if (!text) return ''
  const lowered = text.toLowerCase()
  if (lowered === 'atto.enc' || /datiatto|indicebusta|cms|pkcs|\.cer|aes256/.test(lowered)) return 'Pacchetto deposito'
  if (lowered === 'indicedocumentidepositati.pdf') return 'Indice documenti'
  return text
}

function depositUserFacingMessage(value: string): string {
  const raw = value.trim()
  if (!raw) return ''
  let result = raw
  result = result.replace(/Studio Telematico|QuickOrganizer/gi, 'regole del deposito')
  result = result.replace(/DatiAtto\.xml(?:\.p7m)?/gi, 'dati del deposito')
  result = result.replace(/IndiceBusta\.xml/gi, 'indice del pacchetto')
  result = result.replace(/IndiceDocumentiDepositati\.PDF/gi, 'indice documenti')
  result = result.replace(/Atto\.msg/gi, 'messaggio di deposito')
  result = result.replace(/Atto\.enc/gi, 'pacchetto deposito')
  result = result.replace(/AES256|CMS EnvelopedData|PKCS#?7/gi, 'formato protetto')
  result = result.replace(/\.cer/gi, "certificato dell'ufficio")
  result = result.replace(/\.cer\s*PST|PST\s*\.cer|certificato PST/gi, "certificato dell'ufficio")
  result = result.replace(/Catalogo ministeriale|CatalogoServizi\.getCertificato/gi, 'servizio ufficiale')
  result = result.replace(/\bPCT\b/gi, 'deposito telematico')
  result = result.replace(/\bPST\b/gi, 'servizio ufficiale')
  result = result.replace(/token\s+PKCS#?11|PKCS#?11|token/gi, 'dispositivo di firma')
  result = result.replace(/\bhash\b/gi, 'impronta')
  result = result.replace(/\bslot documentali\b|\bslot\b/gi, 'documenti richiesti')
  result = result.replace(/ministeriale|ministeriali/gi, 'ufficiale')
  result = result.replace(/blocco tecnico/gi, 'requisito mancante')
  result = result.replace(/metadato ministeriale/gi, 'dati del deposito')
  result = result.replace(/artefatti ministeriali/gi, 'documenti prodotti')
  result = result.replace(/schema ministeriale|schema/gi, 'controllo')
  result = result.replace(/Deposito\s+deposito telematico/gi, 'Deposito telematico')
  return result
}

function depositUserFacingLabel(value: string): string {
  const registerCodes = '(SICID|SIECIC|SIGP|SIL|SIVG|SIMIN|MIN|RGN|LAV|VG|CASSCI|CASSPE)'
  let result = depositUserFacingMessage(value)
  result = result.replace(new RegExp(`\\s*\\(${registerCodes}\\)`, 'gi'), '')
  result = result.replace(new RegExp(`\\s*/\\s*${registerCodes}\\b`, 'gi'), '')
  result = result.replace(new RegExp(`\\b${registerCodes}\\b`, 'gi'), '')
  result = result.replace(/\s{2,}/g, ' ').replace(/\s+[-/]\s*$/g, '').trim()
  return result || value
}

function DepositRolePicker({
  documentName,
  value,
  onChange,
}: {
  documentName: string
  value: DepositDocumentRole
  onChange: (role: DepositDocumentRole) => void
}) {
  const [open, setOpen] = useState(false)
  const labelId = useId()
  const buttonRef = useRef<HTMLButtonElement | null>(null)
  const currentValue = normaliseDepositRoleForUi(value)
  const current = DEPOSIT_DOCUMENT_ROLE_OPTIONS.find((option) => option.value === currentValue) || DEPOSIT_DOCUMENT_ROLE_OPTIONS[2]

  return (
    <div className="iu-fas-deposit-role-picker" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false)
    }} onKeyDown={(event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        setOpen(false)
        buttonRef.current?.focus()
      }
    }}>
      <span id={labelId}>Ruolo</span>
      <div className="iu-fas-deposit-role-picker__box">
        <button
          ref={buttonRef}
          type="button"
          className="iu-fas-deposit-role-picker__button"
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-labelledby={labelId}
          aria-label={`Ruolo deposito per ${documentName}`}
          onClick={() => setOpen((currentOpen) => !currentOpen)}
        >
          <strong>{current.label}</strong>
          <ChevronDown size={14} aria-hidden="true" />
        </button>
        {open ? (
          <div className="iu-fas-deposit-role-picker__menu" role="listbox" aria-label={`Seleziona ruolo deposito per ${documentName}`}>
            {DEPOSIT_DOCUMENT_ROLE_OPTIONS.map((option) => {
              const selected = option.value === currentValue
              return (
                <button
                  type="button"
                  role="option"
                  aria-selected={selected}
                  className={selected ? 'is-selected' : ''}
                  key={`${documentName}-${option.value}`}
                  onClick={() => {
                    onChange(option.value)
                    setOpen(false)
                  }}
                >
                  {option.label}
                </button>
              )
            })}
          </div>
        ) : null}
      </div>
    </div>
  )
}

function normaliseDepositRoleForUi(role: DepositDocumentRole | undefined): DepositDocumentRole {
  if (role === 'allegato_prova') return 'allegato'
  return role || 'allegato'
}

function DepositTypePreviewPanel({
  catalog,
  selectedKey,
  onSelect,
  currentProfile,
}: {
  catalog: FascicoloDepositCatalog
  selectedKey: string
  onSelect: (key: string) => void
  currentProfile: string
}) {
  const catalogPreview = useMemo(() => buildDepositCatalogPreviewState(catalog), [catalog])
  const [macroId, setMacroId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [schemaOpen, setSchemaOpen] = useState(true)
  const [treeOpen, setTreeOpen] = useState(false)
  const macroareas = catalogPreview.macroareas

  const selectedByKey = useMemo(() => {
    for (const macro of macroareas) {
      for (const category of macro.categories) {
        const type = category.options.find((option) => option.key === selectedKey)
        if (type) return { macro, category, type }
      }
    }
    return null
  }, [macroareas, selectedKey])

  const selectedMacro = selectedByKey?.macro || macroareas.find((macro) => macro.id === macroId) || macroareas[0]
  const selectedCategory = selectedByKey?.category || selectedMacro?.categories.find((category) => category.id === categoryId) || selectedMacro?.categories[0]
  const selectedType = selectedByKey?.type || selectedCategory?.options[0]

  useEffect(() => {
    if (!selectedMacro || !selectedCategory || !selectedType) return
    if (macroId !== selectedMacro.id) setMacroId(selectedMacro.id)
    if (categoryId !== selectedCategory.id) setCategoryId(selectedCategory.id)
    if (selectedKey !== selectedType.key) onSelect(selectedType.key)
  }, [categoryId, macroId, onSelect, selectedCategory, selectedKey, selectedMacro, selectedType])

  const selectMacro = (nextMacroId: string) => {
    const nextMacro = macroareas.find((macro) => macro.id === nextMacroId) || macroareas[0]
    const nextCategory = nextMacro?.categories[0]
    const nextType = nextCategory?.options[0]
    if (!nextMacro || !nextCategory || !nextType) return
    setMacroId(nextMacro.id)
    setCategoryId(nextCategory.id)
    onSelect(nextType.key)
  }

  const selectCategory = (nextCategoryId: string) => {
    if (!selectedMacro) return
    const nextCategory = selectedMacro.categories.find((category) => category.id === nextCategoryId) || selectedMacro.categories[0]
    const nextType = nextCategory?.options[0]
    if (!nextCategory || !nextType) return
    setCategoryId(nextCategory.id)
    onSelect(nextType.key)
  }

  if (!selectedMacro || !selectedCategory || !selectedType) {
    return (
      <section className="iu-fas-deposit-type-panel" aria-label="Tipo deposito telematico">
        <header>
          <div>
            <strong>Tipo deposito</strong>
            <span>Elenco depositi non disponibile.</span>
          </div>
          <Badge tone="warning">Da caricare</Badge>
        </header>
      </section>
    )
  }

  const sendReady = selectedType.rules.real_send_allowed_from_pct_panel
  const userControls = uniqueDepositUserList(selectedType.ui.controls)
  const transportLabel = depositUserTransportLabel(selectedType)

  return (
    <section className="iu-fas-deposit-type-panel" aria-label="Tipo deposito telematico">
      <header>
        <div>
          <strong>Tipo deposito</strong>
          <span>{catalogPreview.total} tipi disponibili in {macroareas.length} aree. La scelta governa controlli, documenti richiesti e preparazione della busta.</span>
        </div>
        <Badge tone={sendReady ? 'success' : 'warning'}>{sendReady ? 'Operativo' : 'Da completare'}</Badge>
      </header>
      <div className="iu-fas-deposit-type-panel__controls">
        <label>
          <span>Macroarea</span>
          <select value={selectedMacro.id} onChange={(event) => selectMacro(event.currentTarget.value)}>
            {macroareas.map((macro) => (
              <option value={macro.id} key={macro.id}>{depositUserFacingLabel(macro.label)} ({macro.total})</option>
            ))}
          </select>
        </label>
        <label>
          <span>Categoria</span>
          <select value={selectedCategory.id} onChange={(event) => selectCategory(event.currentTarget.value)}>
            {selectedMacro.categories.map((category) => (
              <option value={category.id} key={category.id}>{depositUserFacingLabel(category.label)} ({category.total})</option>
            ))}
          </select>
        </label>
        <label>
          <span>Deposito</span>
          <select value={selectedType.key} onChange={(event) => onSelect(event.currentTarget.value)}>
            {selectedCategory.options.map((option) => (
              <option value={option.key} key={option.key}>{option.label}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="iu-fas-deposit-type-panel__summary">
        <article>
          <span>Area</span>
          <strong>{depositUserFacingLabel(selectedMacro.label)}</strong>
          <small>{depositUserFacingLabel(selectedCategory.label)}</small>
        </article>
        <article>
          <span>Preparazione</span>
          <strong>{sendReady ? 'Pronta per i controlli' : 'Da completare'}</strong>
          <small>{selectedType.label}</small>
        </article>
        <article>
          <span>Invio</span>
          <strong>{transportLabel}</strong>
          <small>{sendReady ? 'Controllabile nel flusso deposito' : 'Richiede flusso dedicato'}</small>
        </article>
      </div>
      <div className="iu-fas-deposit-type-panel__behavior">
        <ShieldCheck size={16} aria-hidden="true" />
        <div>
          <strong>Comportamento previsto</strong>
          <span>{depositUserFacingMessage(selectedType.ui.behavior)}</span>
        </div>
      </div>
      {!sendReady && selectedType.rules.real_send_blocker ? (
        <div className="iu-fas-deposit-type-panel__blocker" role="status">
          <ShieldAlert size={16} aria-hidden="true" />
          <span>{depositUserFacingMessage(selectedType.rules.real_send_blocker)}</span>
        </div>
      ) : null}
      <div className="iu-fas-deposit-type-panel__actions">
        <button type="button" onClick={() => setSchemaOpen((open) => !open)} aria-expanded={schemaOpen}>
          {schemaOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />} Dettagli
        </button>
        <button type="button" onClick={() => setTreeOpen((open) => !open)} aria-expanded={treeOpen}>
          {treeOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />} {treeOpen ? 'Compatta' : 'Esplodi tutto'}
        </button>
      </div>
      {schemaOpen ? (
        <div className="iu-fas-deposit-type-panel__schema">
          <section>
            <strong>Scelta attuale</strong>
            <ul>
              <li>Area: {depositUserFacingLabel(selectedMacro.label)}</li>
              <li>Categoria: {depositUserFacingLabel(selectedCategory.label)}</li>
              <li>Tipo: {selectedType.label}</li>
              <li>{sendReady ? 'Controlli disponibili in questo flusso' : 'Serve un percorso dedicato prima dell’invio'}</li>
            </ul>
          </section>
          <section>
            <strong>Controlli automatici</strong>
            <ul>
              {userControls.map((item) => <li key={`${selectedType.key}-control-${item}`}>{item}</li>)}
            </ul>
          </section>
          <section>
            <strong>Documenti attesi</strong>
            <ul>
              {selectedType.ui.documents.map((item, index) => <li key={`${selectedType.key}-document-${item}-${index}`}>{depositUserFacingMessage(depositAttachmentDisplayName(item) || item)}</li>)}
            </ul>
          </section>
        </div>
      ) : null}
      {treeOpen ? (
        <div className="iu-fas-deposit-type-panel__tree" aria-label="Elenco tipi deposito">
          {macroareas.map((macro) => (
            <section key={`macro-${macro.id}`}>
              <h4>{depositUserFacingLabel(macro.label)} <span>{macro.total}</span></h4>
              {macro.categories.map((category) => (
                <div key={`category-${category.id}`}>
                  <strong>{depositUserFacingLabel(category.label)} <span>{category.total}</span></strong>
                  <ul>
                    {category.options.map((option) => (
                      <li key={`tree-${option.key}`} className={option.key === selectedType.key ? 'is-selected' : ''}>
                        <button
                          type="button"
                          onClick={() => {
                            setMacroId(macro.id)
                            setCategoryId(category.id)
                            onSelect(option.key)
                          }}
                        >
                          {option.label}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </section>
          ))}
        </div>
      ) : null}
      <p className="iu-fas-deposit-type-panel__current">
        <Gavel size={14} aria-hidden="true" />
        <span>{depositUserFacingLabel(currentProfile) || 'Profilo pratica da confermare'}</span>
      </p>
    </section>
  )
}

const DEPOSIT_PHASE_IDS = [
  'verifica-deposito',
  'proposta-busta',
  'firma-busta',
  'generazione-busta',
  'inventario-fascicolo',
] as const

type DepositPhaseId = typeof DEPOSIT_PHASE_IDS[number]
const DEPOSIT_DETAIL_INCLUDE = ['documenti', 'depositi', 'regia', 'relata', 'audit'] as const

function isDepositPhaseId(value: string): value is DepositPhaseId {
  return DEPOSIT_PHASE_IDS.includes(value as DepositPhaseId)
}

function initialDepositPhaseFromHash(): DepositPhaseId {
  if (typeof window === 'undefined') return 'verifica-deposito'
  const value = decodeURIComponent(window.location.hash.replace(/^#/, ''))
  return isDepositPhaseId(value) ? value : 'verifica-deposito'
}

async function submitJsonPayload(endpoint: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  const token = csrfToken()
  const response = await fetch(endpoint, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/json',
      'X-Requested-With': 'XMLHttpRequest',
      ...(token ? { 'X-CSRFToken': token } : {}),
    },
    body: JSON.stringify(payload),
  })
  const data = await response.json().catch(() => ({})) as Record<string, unknown>
  if (!response.ok || data.ok === false) {
    throw new Error(String(data.message || data.errore || data.error || 'Non ho potuto salvare la classificazione deposito.'))
  }
  return data
}

function DepositActionButton({
  action,
  payload,
  children,
  tone = 'primary',
  disabled,
  confirm,
  confirmTitle = 'Conferma deposito',
  disabledReason,
  beforeSubmit,
  onDone,
  onError,
  onPackageReady,
  completeLocalSignature,
  completeLocalPec,
  progressItems = [],
  progressLabel = 'Preparazione deposito in corso',
}: {
  action: string
  payload: DepositActionPayload
  children: ReactNode
  tone?: 'primary' | 'secondary'
  disabled?: boolean
  confirm?: string
  confirmTitle?: string
  disabledReason?: string
  beforeSubmit?: () => Promise<void>
  onDone?: (message?: string) => void
  onError?: (message: string) => void
  onPackageReady?: (payload: ActionPayload) => void
  completeLocalSignature?: (payload: ActionPayload, submittedPayload: DepositActionPayload) => Promise<LocalSignatureCompletion>
  completeLocalPec?: (payload: ActionPayload, submittedPayload: DepositActionPayload) => Promise<string | void>
  progressItems?: string[]
  progressLabel?: string
}) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [error, setError] = useState('')
  const [progressIndex, setProgressIndex] = useState(0)
  const progressQueue = progressItems.length ? progressItems : DEPOSIT_PROGRESS_USER_STEPS
  const currentProgressItem = depositUserFacingMessage(progressQueue[progressIndex % progressQueue.length] || 'Pacchetto deposito')
  useEffect(() => {
    if (!busy) {
      setProgressIndex(0)
      return undefined
    }
    const timer = window.setInterval(() => {
      setProgressIndex((current) => (current + 1) % progressQueue.length)
    }, 1100)
    return () => window.clearInterval(timer)
  }, [busy, progressQueue.length])
  if (!action) return null
  const handleJsonResult = async (result: ActionPayload, submittedPayload: DepositActionPayload, responseOk = true) => {
    if (result.requires_local_signature && completeLocalSignature) {
      setConfirming(false)
      const completion = await completeLocalSignature(result, submittedPayload)
      return handleJsonResult(completion.payload, completion.submittedPayload, true)
    }
    if (result.requires_local_pec && completeLocalPec) {
      setConfirming(false)
      const message = await completeLocalPec(result, submittedPayload)
      onDone?.(message || String(result.messaggio || result.message || 'Invio PEC locale confermato.'))
      return undefined
    }
    if (result.package_ready || result.requires_guided_completion || result.requires_local_pec) {
      setConfirming(false)
      onPackageReady?.(result)
      if (!onPackageReady) onDone?.(String(result.messaggio || result.message || 'Pacchetto deposito preparato.'))
      return undefined
    }
    if (!responseOk || result.ok === false) {
      const nextActions = Array.isArray(result.next_actions)
        ? result.next_actions.map((item) => String(item || '').trim()).filter(Boolean)
        : []
      const baseMessage = String(result.message || result.messaggio || result.errore || result.error || 'Deposito non completato.')
      throw new Error(nextActions.length ? `${baseMessage} Prossimi passi: ${nextActions.join(' ')}` : baseMessage)
    }
    setConfirming(false)
    onDone?.(String(result.messaggio || result.message || 'Operazione deposito completata.'))
    return undefined
  }
  const run = async () => {
    setBusy(true)
    setError('')
    try {
      if (beforeSubmit) await beforeSubmit()
      const form = new FormData()
      Object.entries(payload).forEach(([key, value]) => {
        if (Array.isArray(value)) value.forEach((item: string) => form.append(key, item))
        else form.append(key, value)
      })
      const response = await fetch(action, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json, application/octet-stream', 'X-Requested-With': 'XMLHttpRequest' },
        body: form,
      })
      const contentType = response.headers.get('content-type') || ''
      if (contentType.includes('application/json')) {
        const result = (await response.json().catch(() => ({}))) as ActionPayload
        await handleJsonResult(result, payload, response.ok)
        return
      }
      if (!response.ok) throw new Error(`Operazione non riuscita: HTTP ${response.status}`)
      const blob = await response.blob()
      const header = response.headers.get('content-disposition') || ''
      const match = /filename\*?=(?:UTF-8''|")?([^";]+)/i.exec(header)
      const filename = decodeURIComponent((match?.[1] || 'busta-deposito.enc').replace(/"/g, ''))
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
      setConfirming(false)
      onDone?.('Busta generata e scaricata.')
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Deposito non completato.'
      const signatureMessage = signatureInputRequiredMessage(message)
      const visibleMessage = depositUserFacingMessage(signatureMessage || message)
      if (signatureMessage) {
        setConfirming(false)
        setError(visibleMessage)
      } else {
        setError(visibleMessage)
        onError?.(visibleMessage)
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <button
        className={`iu-fas-post iu-fas-post--${tone}`}
        type="button"
        onClick={() => confirm ? setConfirming(true) : void run()}
        disabled={busy || disabled}
        title={disabled && disabledReason ? depositUserFacingMessage(disabledReason) : undefined}
        aria-disabled={disabled ? true : undefined}
      >
        {children}
      </button>
      {busy ? (
        <div className="iu-fas-package-progress" role="status" aria-live="polite">
          <div className="iu-fas-package-progress__head">
            <span>{progressLabel}</span>
            <strong title={currentProgressItem}>{currentProgressItem}</strong>
          </div>
          <div className="iu-fas-package-progress__bar" aria-hidden="true"><span/></div>
          <div className="iu-fas-package-progress__ticker" aria-hidden="true">
            <span>{progressQueue.map(depositUserFacingMessage).join(' - ')}</span>
          </div>
        </div>
      ) : null}
      {confirming ? (
        <div className="iu-fas-confirm-modal" role="dialog" aria-modal="true" aria-label={confirmTitle}>
          <div className="iu-fas-confirm-modal__box">
            <strong>{confirmTitle}</strong>
            <p>{confirm}</p>
            {error ? <span className="iu-fas-inline-error">{depositUserFacingMessage(error)}</span> : null}
            <footer>
              <button type="button" onClick={() => setConfirming(false)} disabled={busy}>Annulla</button>
              <button className="is-danger" type="button" onClick={run} disabled={busy || disabled}>{busy ? 'Operazione...' : 'Conferma'}</button>
            </footer>
          </div>
        </div>
      ) : null}
    </>
  )
}

function DepositPdfPreviewButton({
  action,
  payload,
  onPreview,
  onError,
  disabled = false,
  disabledReason = '',
}: {
  action: string
  payload: DepositActionPayload
  onPreview: (preview: PreviewDocument) => void
  onError?: (message: string) => void
  disabled?: boolean
  disabledReason?: string
}) {
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [error, setError] = useState('')
  const openPreview = async () => {
    if (!action || busy || disabled) return
    setBusy(true)
    setError('')
    try {
      const params = new URLSearchParams()
      Object.entries(payload).forEach(([key, value]) => {
        if (Array.isArray(value)) value.forEach((item) => params.append(key, item))
        else params.append(key, value)
      })
      const previewUrl = `${action}?${params.toString()}`
      const response = await fetch(previewUrl, {
        method: 'GET',
        credentials: 'same-origin',
        headers: { Accept: 'application/pdf', 'X-Requested-With': 'XMLHttpRequest' },
      })
      if (!response.ok) {
        const contentType = response.headers.get('content-type') || ''
        const jsonBody = contentType.includes('application/json') ? await response.json().catch(() => null) : null
        const textBody = jsonBody ? '' : await response.text().catch(() => '')
        const message = String(jsonBody?.errore || jsonBody?.message || textBody || '').trim()
        throw new Error(message || `Indice non disponibile: HTTP ${response.status}`)
      }
      onPreview({
        name: 'IndiceDocumentiDepositati.PDF',
        url: previewUrl,
        downloadUrl: previewUrl,
      })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Indice documenti non disponibile.'
      setError(message)
      onError?.(message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className="iu-fas-package-preview-button">
      <button
        type="button"
        onClick={openPreview}
        disabled={busy || disabled}
        title={disabled ? disabledReason || 'Indice non ancora disponibile' : 'Visualizza indice documenti'}
        aria-label="Visualizza IndiceDocumentiDepositati.PDF"
      >
        {busy ? <RefreshCw size={16} aria-hidden="true"/> : <Eye size={16} aria-hidden="true"/>}
      </button>
      {error ? <small role="alert">{error}</small> : disabled && disabledReason ? <small>{disabledReason}</small> : null}
    </span>
  )
}

function JsonPostForm({
  action,
  className,
  children,
  redirectTo,
  encType,
  onDone,
  onError,
  conflictHref,
}: {
  action: string
  className?: string
  children: ReactNode
  redirectTo?: string
  encType?: string
  onDone?: (message?: string) => void
  onError?: (message: string) => void
  conflictHref?: string
}) {
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [conflict, setConflict] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  if (!action) return null
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    setMessage('Salvataggio in corso...')
    setConflict(false)
    try {
      const result = await submitFormJson(action, new FormData(event.currentTarget), { requireConfirmation: Boolean(conflictHref) })
      const nextMessage = result.message || 'Operazione completata.'
      setMessage(nextMessage)
      if (onDone) {
        onDone(nextMessage)
      } else {
        redirectAfterSuccess(result, redirectTo || window.location.href)
      }
    } catch (error) {
      setConflict(error instanceof FormSubmitError && error.status === 409)
      const nextMessage = error instanceof Error ? error.message : 'Operazione non riuscita.'
      setMessage(nextMessage)
      onError?.(nextMessage)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className={className} onSubmit={submit} encType={encType} data-busy={busy ? 'true' : undefined}>
      {children}
      {message ? <span className="iu-fas-inline-error" role="status">{message}</span> : null}
      {conflict && conflictHref ? <div>
        <p>La bozza resta qui. Apri i dati aggiornati in una nuova scheda per confrontarli.</p>
        <ActionButtonLink href={conflictHref} target="_blank" rel="noopener noreferrer" tone="neutral">Apri scheda aggiornata</ActionButtonLink>
      </div> : null}
    </form>
  )
}

function CollapsibleFormPanel({
  title,
  subtitle,
  icon,
  children,
  defaultOpen = true,
  className = '',
}: {
  title: string
  subtitle?: string
  icon?: ReactNode
  children: ReactNode
  defaultOpen?: boolean
  className?: string
}) {
  return (
    <details className={`iu-fas-form-panel ${className}`.trim()} {...(defaultOpen ? { open: true } : {})}>
      <summary className="iu-fas-form-panel__summary">
        <span className="iu-fas-form-panel__icon">{icon}</span>
        <span className="iu-fas-form-panel__copy">
          <strong>{title}</strong>
          {subtitle ? <small>{subtitle}</small> : null}
        </span>
        <ChevronDown className="iu-fas-form-panel__chevron" size={17}/>
      </summary>
      <div className="iu-fas-form-panel__body">{children}</div>
    </details>
  )
}

function LexIndexingPanel({ summary, refreshAction, retryAction, onDone, onError }:{summary:LexIndexingSummary; refreshAction:string; retryAction:string; onDone:(message?:string)=>void; onError:(message:string)=>void}) {
  const working = summary.queued + summary.indexing
  const warnings = summary.warnings
  const sourceErrors = summary.source_errors || []
  const sourceNotes = summary.source_notes || []
  const notApplicable = summary.not_applicable || 0
  const rawStatus = String(summary.status || '').toLowerCase()
  const effectiveStatus: LexIndexingSummary['status'] = rawStatus === 'ready'
    ? 'ready'
    : rawStatus === 'error'
      ? 'error'
      : rawStatus === 'stale' || rawStatus === 'not_indexed'
        ? (summary.ready > 0 ? 'partial' : 'stale')
        : rawStatus === 'working'
          ? 'working'
          : 'partial'
  const tone = effectiveStatus === 'ready' ? 'success' : effectiveStatus === 'error' ? 'danger' : effectiveStatus === 'stale' ? 'warning' : 'info'
  const statusLabel: Record<LexIndexingSummary['status'], string> = { ready: 'Pronto', partial: 'Parziale', working: 'In corso', error: 'Errore', stale: 'Da aggiornare' }
  const message = summary.errors > 0
    ? 'Alcuni documenti non sono stati indicizzati. Qui sotto trovi quali file richiedono attenzione.'
    : working > 0
      ? 'Alcuni documenti sono in indicizzazione. Lex li userà appena pronti.'
      : summary.stale > 0
        ? 'Alcuni documenti sono cambiati: aggiorna l’indice prima di usarli con Lex.'
        : 'Lex può leggere i documenti del fascicolo.'
  return (
    <section className="iu-fas-lex-indexing" aria-label="Indicizzazione Lex">
      <header>
        <div>
          <span><BrainCircuit size={16}/> Indicizzazione Lex</span>
          <strong>{message}</strong>
        </div>
        <Badge tone={tone}>{statusLabel[effectiveStatus]}</Badge>
      </header>
      <dl>
        <div><dt>Totali</dt><dd>{summary.total_documents}</dd></div>
        <div><dt>Pronti</dt><dd>{summary.ready}</dd></div>
        <div><dt>In coda</dt><dd>{summary.queued}</dd></div>
        <div><dt>In corso</dt><dd>{summary.indexing}</dd></div>
        <div><dt>Errori</dt><dd>{summary.errors}</dd></div>
        <div><dt>Da aggiornare</dt><dd>{summary.stale}</dd></div>
        {notApplicable > 0 ? <div><dt>Non applicabili</dt><dd>{notApplicable}</dd></div> : null}
      </dl>
      {sourceErrors.length || warnings.length ? (
        <details className="iu-fas-lex-indexing__warnings">
          <summary>Documenti da verificare ({sourceErrors.length || warnings.length})</summary>
          <ul>
            {sourceErrors.length ? sourceErrors.map((item) => (
              <li key={`${item.document_id}:${item.sha256}`}><strong>{item.filename}</strong><span>{item.message}</span></li>
            )) : warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        </details>
      ) : null}
      {sourceNotes.length ? (
        <details className="iu-fas-lex-indexing__warnings">
          <summary>Buste cifrate per l’ufficio ({sourceNotes.length})</summary>
          <ul>
            {sourceNotes.map((item) => (
              <li key={`${item.document_id}:${item.sha256}`}><strong>{item.filename}</strong><span>{item.message}</span></li>
            ))}
          </ul>
        </details>
      ) : null}
      <footer>
        <span>Ultimo indice: {summary.last_indexed_at ? formatDateTimeIt(summary.last_indexed_at, 'mai') : 'mai'}</span>
        <div>
          {refreshAction ? <PostAction action={refreshAction} tone="secondary" onDone={onDone} onError={onError}><RefreshCw size={15}/> Aggiorna indice</PostAction> : null}
          {retryAction && summary.errors > 0 ? <PostAction action={retryAction} tone="secondary" onDone={onDone} onError={onError}><RotateCcw size={15}/> Riprova errori</PostAction> : null}
        </div>
      </footer>
    </section>
  )
}

type CatalogAssignmentView = {
  id: string
  document_id: string
  profile_id: string
  document_nature: string
  document_label: string
  document_section: string
  deposit_role: string
  deposit_candidate: boolean
  status: 'proposed' | 'confirmed' | 'review_required' | 'superseded' | 'rejected' | string
  confidence: number
  source_state: 'verified_snapshot' | 'manual_browser_evidence' | 'review_required' | string
  reason: string
  // Perché la proposta chiede ancora la conferma (sotto la soglia di certezza o senza prova); vuoto se certa.
  certainty_note?: string
  legal_area?: string
  legal_branch?: string
  legal_subfamily?: string
  updated_at: string
  confirmed_at: string | null
  candidates: Array<{ profile_id: string; document_label: string; document_section: string; document_nature: string; deposit_role: string; confidence: number; reason: string }>
  evidence: Array<{ type: string; locator: string; excerpt: string; weight: number; official_url?: string }>
}

function catalogProfileLabel(assignment: CatalogAssignmentView): string {
  return assignment.legal_subfamily || assignment.legal_branch || assignment.legal_area || (assignment.profile_id ? '' : 'Profilo da definire')
}

function catalogEvidenceTitle(type: string): string {
  if (type === 'document_identity') return 'Identità letta dal contenuto'
  if (type === 'extracted_text') return 'Testo indicizzato'
  if (type === 'procedural_signal') return 'Segnalazione procedurale'
  if (type === 'legal_source') return 'Fonte ufficiale del profilo'
  if (type === 'fascicolo_context') return 'Contesto del fascicolo'
  if (type === 'official_catalog') return 'Corrispondenza nel catalogo ministeriale'
  return 'Origine e metadati'
}

function CatalogEvidenceDisclosure({
  assignment,
  document,
  onPreview,
}: {
  assignment: CatalogAssignmentView
  document?: FascicoloDocument
  onPreview: (preview: PreviewDocument) => void
}) {
  const identityEvidence = assignment.evidence.filter((entry) => entry.type === 'document_identity' || entry.type === 'extracted_text')
  const proceduralEvidence = assignment.evidence.filter((entry) => entry.type === 'procedural_signal')
  const sources = assignment.evidence.filter((entry) => entry.type === 'legal_source')
  const contextEvidence = assignment.evidence.filter((entry) => entry.type === 'official_catalog' || entry.type === 'fascicolo_context')
  const fieldEvidence = assignment.evidence.filter((entry) => entry.type === 'document_metadata' && entry.locator.startsWith('campo:'))
  return (
    <section className="iu-fas-catalog__evidence" aria-label={`Prova della catalogazione ${assignment.document_label}`}>
      <div>
        <strong>Prova e fonti della catalogazione</strong>
        <span>La proposta identifica il documento. La confidenza è un punteggio di riconoscimento, non una verifica della firma, della validità giuridica o dell'avvenuto deposito.</span>
      </div>
      {identityEvidence.length ? <ul>{identityEvidence.map((entry, index) => <li key={`${entry.locator}-${index}`}><b>{catalogEvidenceTitle(entry.type)}</b><span>{entry.excerpt}</span></li>)}</ul> : null}
      {contextEvidence.length ? <ul>{contextEvidence.map((entry, index) => <li key={`${entry.locator}-${index}`}><b>{catalogEvidenceTitle(entry.type)}</b><span>{entry.excerpt}</span></li>)}</ul> : null}
      {fieldEvidence.length ? <div><strong>Dettagli letti nel documento</strong><span>I riferimenti citati non modificano i dati della pratica. Controllali nella prova originale.</span><ul>{fieldEvidence.map((entry, index) => <li key={`${entry.locator}-${index}`}><b>{entry.locator.slice(6).replace(/ · XML \/ FatturaElettronicaBody\[(\d+)\] \/.*$/, ' · documento $1 del lotto XML')}</b><span>{entry.excerpt}</span></li>)}</ul></div> : null}
      {proceduralEvidence.length ? <div className="iu-fas-catalog__signals"><strong>Richiami rilevati nel testo</strong><span>Possono riguardare atti citati: non definiscono da soli il rito, una scadenza o lo stato della pratica.</span><ul>{proceduralEvidence.map((entry, index) => <li key={`${entry.locator}-${index}`}><b>{entry.excerpt}</b></li>)}</ul></div> : null}
      {sources.length ? <div className="iu-fas-catalog__sources"><strong>Fonti ufficiali del profilo e del documento</strong><ul>{sources.map((entry, index) => <li key={`${entry.locator}-${index}`}><span>{entry.excerpt || 'Fonte ufficiale versionata nel catalogo.'}</span>{entry.official_url?.startsWith('https://') ? <a href={entry.official_url} target="_blank" rel="noopener noreferrer">Sito istituzionale (nuova scheda)</a> : null}</li>)}</ul></div> : null}
      {document?.actions.preview ? <button type="button" title="Apri il documento sorgente nel lettore interno" onClick={() => onPreview({ name: document.name, url: document.actions.preview, downloadUrl: document.actions.download })}><Eye size={14}/> Apri la prova nel lettore</button> : null}
    </section>
  )
}

type CatalogDocumentView = {
  document_id: string
  filename: string
  supported: boolean
  indexed: boolean
  assignment: CatalogAssignmentView | null
}

type CatalogPayload = {
  summary: { total: number; catalogued?: number; proposed: number; confirmed: number; review_required: number; errors: number; waiting_for_index: number; source_documents: number; certainty_threshold?: number; studio_drafts?: number }
  run: { processed: number; proposed: number; review_required: number; waiting_for_index: number; errors: string[] }
  documents: CatalogDocumentView[]
  studio_drafts?: Array<{ document_id: string; filename: string }>
}

function catalogTone(status: string): FascicoloRow['tone'] {
  if (status === 'catalogued') return 'success'
  if (status === 'confirmed') return 'success'
  if (status === 'review_required') return 'warning'
  if (status === 'proposed') return 'info'
  return 'neutral'
}

function catalogStatusLabel(status: string): string {
  if (status === 'catalogued') return 'Catalogato automaticamente'
  if (status === 'confirmed') return 'Confermato'
  if (status === 'review_required') return 'Da verificare'
  if (status === 'proposed') return 'Proposto'
  if (status === 'rejected') return 'Respinto'
  return 'In attesa'
}

function catalogSourceLabel(state: string): string {
  if (state === 'verified_snapshot') return 'Riferimenti ufficiali collegati'
  if (state === 'manual_browser_evidence') return 'Fonte istituzionale verificata nel browser'
  if (state === 'manual_override') return 'Classificazione confermata manualmente dall’avvocato'
  return 'Fonti da riesaminare'
}

type CatalogOverrideDraft = {
  document_label: string
  document_section: string
  document_nature: string
  deposit_role: string
  deposit_candidate: boolean
  note: string
}

const NATURA_AUTOCERTIFICAZIONE_CU = 'autocertificazione_esenzione_reddito_cu'
const DENOMINAZIONE_AUTOCERTIFICAZIONE_CU = 'Contributo unificato / esenzione per reddito'

const MANUAL_CATALOG_NATURES = [
  ['atto_principale', 'Atto principale'],
  ['atto_processuale', 'Atto processuale'],
  ['provvedimento', 'Provvedimento'],
  ['procura', 'Procura'],
  ['notifica', 'Notifica'],
  ['comunicazione', 'Comunicazione'],
  ['contratto', 'Contratto o incarico'],
  ['economico', 'Documento economico'],
  [NATURA_AUTOCERTIFICAZIONE_CU, 'Autocertificazione per esenzione dal contributo unificato per reddito'],
  ['dichiarazione_reddito_spese', 'Dichiarazione di reddito ex art. 152 disp. att. c.p.c.'],
  ['documento_identita', 'Documento d’identità'],
  ['allegato', 'Allegato'],
  ['da_verificare', 'Da verificare'],
] as const

function catalogNatureForManualCorrection(value: string): CatalogOverrideDraft['document_nature'] {
  const normalized = String(value || '').trim()
  if (MANUAL_CATALOG_NATURES.some(([natura]) => natura === normalized)) return normalized
  if (['relata', 'prova_notifica', 'attestazione_conformita'].includes(normalized)) return 'notifica'
  if (['contributo_unificato', 'gratuito_patrocinio', 'liquidazione_spese_giustizia', 'economia_fascicolo'].includes(normalized)) return 'economico'
  if (['relazione_peritale_ctu', 'nomina_ctp'].includes(normalized)) return 'allegato'
  if (['provvedimento', 'decreto_liquidazione_ctu', 'ordinanza_ufficio'].includes(normalized)) return 'provvedimento'
  return 'atto_processuale'
}

function CatalogCorrectionForm({
  assignment,
  busy,
  onSubmit,
  onCancel,
}: {
  assignment: CatalogAssignmentView
  busy: boolean
  onSubmit: (draft: CatalogOverrideDraft) => void
  onCancel: () => void
}) {
  const [draft, setDraft] = useState<CatalogOverrideDraft>({
    document_label: assignment.document_label,
    document_section: assignment.document_section || 'da-verificare',
    document_nature: catalogNatureForManualCorrection(assignment.document_nature),
    deposit_role: assignment.deposit_role || 'allegato',
    deposit_candidate: Boolean(assignment.deposit_candidate),
    note: '',
  })
  const update = <K extends keyof CatalogOverrideDraft>(key: K, value: CatalogOverrideDraft[K]) => setDraft((current) => ({ ...current, [key]: value }))
  const cambiaNatura = (natura: string) => {
    if (natura === NATURA_AUTOCERTIFICAZIONE_CU) {
      setDraft((current) => ({
        ...current, document_nature: natura, document_section: 'pagamenti',
        document_label: DENOMINAZIONE_AUTOCERTIFICAZIONE_CU, deposit_role: 'contributo_unificato',
      }))
    } else {
      setDraft((current) => ({
        ...current,
        ...(current.document_nature === NATURA_AUTOCERTIFICAZIONE_CU &&
            current.document_label === DENOMINAZIONE_AUTOCERTIFICAZIONE_CU ? {
            document_label: '', document_section: 'da-verificare', deposit_role: 'allegato',
          } : {}),
        document_nature: natura,
      }))
    }
  }
  return (
    <form className="iu-fas-catalog__correction" onSubmit={(event) => { event.preventDefault(); onSubmit(draft) }}>
      <strong>Correggi la catalogazione nel fascicolo</strong>
      <label>Denominazione<input value={draft.document_label} maxLength={160} required onChange={(event) => update('document_label', event.currentTarget.value)} /></label>
      <label>Sezione<select value={draft.document_section} onChange={(event) => update('document_section', event.currentTarget.value)}>{SEZIONI_DOCUMENTO.map((sezione) => <option key={sezione.id} value={sezione.id}>{sezione.label}</option>)}</select></label>
      <label>Natura
        <select value={draft.document_nature} onChange={(event) => cambiaNatura(event.currentTarget.value)}>
          {MANUAL_CATALOG_NATURES.map(([natura, label]) => <option key={natura} value={natura}>{label}</option>)}
        </select>
      </label>
      <label>Ruolo deposito<select value={draft.deposit_role} onChange={(event) => update('deposit_role', event.currentTarget.value)}><option value="atto_principale">Atto principale</option><option value="procura">Procura</option><option value="allegato">Allegato</option><option value="prova_notifica">Prova di notifica</option><option value="contributo_unificato">Contributo unificato</option><option value="fuori_busta">Fuori busta</option></select></label>
      <label className="iu-fas-catalog__check"><input type="checkbox" checked={draft.deposit_candidate} onChange={(event) => update('deposit_candidate', event.currentTarget.checked)} /> Valuta per il deposito</label>
      <label>Motivazione della correzione<textarea value={draft.note} maxLength={2000} onChange={(event) => update('note', event.currentTarget.value)} placeholder="Facoltativa: resta nella revisione del fascicolo." /></label>
      <div><button type="submit" disabled={busy}><CheckCircle2 size={14}/> {busy ? 'Salvataggio…' : 'Conferma catalogazione'}</button><button type="button" disabled={busy} onClick={onCancel}>Annulla</button></div>
    </form>
  )
}

function CatalogazioneDocumentalePanel({
  fascicoloId,
  enabled,
  documents,
  onPreview,
  onDone,
  onError,
  depositoHref = '',
  notificaHref = '',
}: {
  fascicoloId: string
  enabled: boolean
  documents: FascicoloDocument[]
  depositoHref?: string
  notificaHref?: string
  onPreview: (preview: PreviewDocument) => void
  onDone: (message?: string) => void
  onError: (message: string) => void
}) {
  const [payload, setPayload] = useState<CatalogPayload | null>(null)
  const [loading, setLoading] = useState(false)
  useBusyActivity(loading, 'Caricamento del fascicolo…')
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [editingDocumentId, setEditingDocumentId] = useState('')
  const [evidenceDocumentId, setEvidenceDocumentId] = useState('')
  const [reviewedEvidenceDocumentIds, setReviewedEvidenceDocumentIds] = useState<Set<string>>(() => new Set())
  // Il dettaglio della catalogazione nasce chiuso. Su un fascicolo da
  // sessanta documenti, aperto su tutti, l'elenco diventa un muro: si scorre
  // per minuti e non si trova piu' il documento che si cercava.
  const [catalogoAperto, setCatalogoAperto] = useState<Set<string>>(() => new Set())
  const apriChiudiCatalogo = (documentId: string) => {
    setCatalogoAperto((current) => {
      const prossimo = new Set(current)
      if (prossimo.has(documentId)) prossimo.delete(documentId)
      else prossimo.add(documentId)
      return prossimo
    })
  }
  const [error, setError] = useState('')
  const [catalogOpen, setCatalogOpen] = useState(true)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [bulkAttested, setBulkAttested] = useState(false)
  const endpoint = `/api/v1/ui/fascicoli/${encodeURIComponent(fascicoloId)}/catalogazione-documentale`
  const documentsById = useMemo(() => new Map(documents.map((document) => [document.id, document])), [documents])
  const documentRevision = documents.map((document) => `${document.id}:${document.hash || ''}`).join('|')
  const draftIds = useMemo(() => new Set([
    ...documents.filter((document) => document.studioDraft).map((document) => document.id),
    ...(payload?.studio_drafts || []).map((item) => item.document_id),
  ]), [documents, payload])
  const studioDrafts = useMemo(() => documents.filter((document) => draftIds.has(document.id)), [documents, draftIds])
  const proposalsToConfirm = useMemo(() => (payload?.documents || [])
    .filter((item) => item.assignment?.status === 'proposed')
    .map((item) => ({ id: item.document_id, label: item.assignment?.document_label || documentsById.get(item.document_id)?.name || item.filename, note: item.assignment?.certainty_note || '' })), [payload, documentsById])
  const documentEntries = useMemo<DocumentListEntry<CatalogDocumentView>[]>(() => {
    const catalogById = new Map((payload?.documents || []).map((item) => [item.document_id, item]))
    // Le bozze preparate dal software non sono documenti del fascicolo: restano fuori da elenco e conteggi.
    return documents.filter((document) => !draftIds.has(document.id)).map((document) => {
      const item = catalogById.get(document.id) || { document_id: document.id, filename: document.name, supported: true, indexed: false, assignment: null }
      const assignment = item.assignment
      const sectionId = assignment && documentListSectionIds.has(assignment.document_section) ? assignment.document_section : documentAutoSectionId(document)
      const sectionLabel = documentListSectionOptions.find((option) => option.id === sectionId)?.label || ''
      return {
        id: document.id,
        document,
        sectionId,
        pendingReview: assignment?.status === 'review_required' || assignment?.status === 'proposed',
        searchExtra: [sectionLabel, ...(assignment ? [assignment.document_label, catalogProfileLabel(assignment), catalogStatusLabel(assignment.status)] : [])],
        value: item,
      }
    })
  }, [documents, payload, draftIds])
  const listControls = useDocumentListControls(documentEntries)

  const loadRequestRef = useRef(0)
  const [retryNotice, setRetryNotice] = useState('')

  const load = useCallback(async () => {
    if (!fascicoloId) return
    const requestId = loadRequestRef.current + 1
    loadRequestRef.current = requestId
    const current = () => loadRequestRef.current === requestId
    setLoading(true)
    setError('')
    setRetryNotice('')
    // Una risposta 502/503/504 o un errore di rete durante un picco del server
    // non deve lasciare il pannello in errore fino al ricaricamento manuale.
    const delays = [1200, 2500, 5000]
    try {
      for (let attempt = 0; ; attempt += 1) {
        let transient = false
        let failure = 'Catalogazione documentale non disponibile.'
        try {
          const response = await fetch(endpoint, { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
          const next = await response.json().catch(() => ({})) as CatalogPayload & { detail?: string; error?: string }
          if (response.ok && Array.isArray(next.documents)) {
            if (current()) setPayload(next)
            return
          }
          transient = catalogTransientStatuses.has(response.status) || (response.ok && !Array.isArray(next.documents))
          failure = next.detail || next.error || (transient ? 'Il server è momentaneamente occupato: catalogazione non letta.' : failure)
        } catch {
          transient = true
          failure = 'Connessione interrotta durante la lettura della catalogazione.'
        }
        if (!current()) return
        if (!transient || attempt >= delays.length) {
          setError(`${failure} Premi “Riprova” per rileggerla.`)
          return
        }
        setRetryNotice(`Server occupato: nuovo tentativo ${attempt + 2} di ${delays.length + 1}…`)
        await new Promise((resolve) => globalThis.setTimeout(resolve, delays[attempt]))
        if (!current()) return
      }
    } finally {
      if (current()) {
        setLoading(false)
        setRetryNotice('')
      }
    }
  }, [endpoint, fascicoloId])

  useEffect(() => {
    setPayload(null)
    setReviewedEvidenceDocumentIds(new Set())
    setEvidenceDocumentId('')
    setEditingDocumentId('')
  }, [fascicoloId])
  useEffect(() => {
    // Un documento appena caricato compare subito: il catalogo precedente resta visibile
    // mentre quello aggiornato si rilegge, invece di svuotare l'elenco.
    if (enabled) void load()
  }, [enabled, load, documentRevision])

  const update = async (documentId?: string) => {
    setBusy(true)
    setError('')
    try {
      const response = await fetch(`${endpoint}/aggiorna`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
        body: JSON.stringify(documentId ? { documento_id: documentId } : {}),
      })
      const next = await response.json().catch(() => ({})) as CatalogPayload & { detail?: string; error?: string }
      if (!response.ok) throw new Error(next.detail || next.error || 'Aggiornamento della catalogazione non completato.')
      setPayload(next)
      setReviewedEvidenceDocumentIds(new Set())
      setEvidenceDocumentId('')
      if (next.run?.errors?.length || next.summary?.errors) {
        throw new Error('Catalogazione parziale: alcuni documenti non sono stati aggiornati. Consulta gli errori nel pannello prima di riprovare.')
      }
      const processed = Number(next.run?.processed || 0)
      onDone(processed ? `Catalogazione aggiornata: ${processed} document${processed === 1 ? "o elaborato" : "i elaborati"}.` : 'Indice e catalogazione aggiornati.')
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : 'Aggiornamento della catalogazione non completato.'
      setError(message)
      onError(message)
    } finally {
      setBusy(false)
    }
  }

  // Conferma in blocco: vale come attestazione di lettura delle prove per tutte
  // le proposte che una prova ce l'hanno; le altre restano proposte e vengono elencate.
  const confirmAllProposals = async () => {
    setBusy(true)
    setError('')
    try {
      const response = await fetch(`${endpoint}/conferma-proposte`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
        body: JSON.stringify({ evidence_acknowledged: true }),
      })
      const next = await response.json().catch(() => ({})) as CatalogPayload & { detail?: string; error?: string; message?: string; senza_prova?: { document_label: string }[]; errori?: { document_label: string; errore: string }[] }
      if (!response.ok || !Array.isArray(next.documents)) throw new Error(next.detail || next.error || 'Conferma delle proposte non completata.')
      setPayload(next)
      setBulkOpen(false)
      setBulkAttested(false)
      setReviewedEvidenceDocumentIds(new Set())
      onDone(next.message || 'Proposte confermate nel fascicolo.')
      if (next.errori?.length) setError(`Non confermate: ${next.errori.map((item) => `${item.document_label} (${item.errore})`).join('; ')}`)
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : 'Conferma delle proposte non completata.'
      setError(message)
      onError(message)
    } finally {
      setBusy(false)
    }
  }

  const confirm = async (documentId: string, status: 'confirmed' | 'review_required', evidenceAcknowledged = false) => {
    setBusy(true)
    setError('')
    try {
      const response = await fetch(
        `/api/v1/ui/fascicoli/${encodeURIComponent(fascicoloId)}/documenti-ai/${encodeURIComponent(documentId)}/catalogazione-documentale/revisione`,
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
          body: JSON.stringify({ status, evidence_acknowledged: evidenceAcknowledged }),
        },
      )
      const next = await response.json().catch(() => ({})) as { assignment?: CatalogAssignmentView; detail?: string; error?: string; message?: string }
      if (!response.ok || !next.assignment) throw new Error(next.detail || next.error || 'Revisione della catalogazione non registrata.')
      setPayload((current) => current ? {
        ...current,
        documents: current.documents.map((item) => item.document_id === documentId ? { ...item, assignment: next.assignment || item.assignment } : item),
      } : current)
      onDone(next.message || 'Revisione della catalogazione registrata nel fascicolo.')
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : 'Revisione della catalogazione non registrata.'
      setError(message)
      onError(message)
    } finally {
      setBusy(false)
    }
  }

  const override = async (documentId: string, draft: CatalogOverrideDraft) => {
    setBusy(true)
    setError('')
    try {
      const response = await fetch(
        `/api/v1/ui/fascicoli/${encodeURIComponent(fascicoloId)}/documenti-ai/${encodeURIComponent(documentId)}/catalogazione-documentale/sovrascrivi`,
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
          body: JSON.stringify(draft),
        },
      )
      const next = await response.json().catch(() => ({})) as { assignment?: CatalogAssignmentView; detail?: string; error?: string; message?: string }
      if (!response.ok || !next.assignment) throw new Error(next.detail || next.error || 'Correzione della catalogazione non registrata.')
      setPayload((current) => current ? {
        ...current,
        documents: current.documents.map((item) => item.document_id === documentId ? { ...item, assignment: next.assignment || item.assignment } : item),
      } : current)
      setEditingDocumentId('')
      onDone(next.message || 'Catalogazione corretta e confermata nel fascicolo.')
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : 'Correzione della catalogazione non registrata.'
      setError(message)
      onError(message)
    } finally {
      setBusy(false)
    }
  }

  if (!enabled) return <p className="iu-empty">L’elenco dei documenti compare appena il caricamento è concluso.</p>
  const summary = payload?.summary
  return (
    <section id="catalogazione-documentale" className={`iu-fas-catalog ${catalogOpen ? 'is-expanded' : 'is-collapsed'}`} aria-label="Catalogazione documentale del fascicolo">
      <header>
        <div>
          <span><FolderSearch2 size={16}/> Catalogazione documentale</span>
          <strong>Documenti, classificazione e fonti in un solo elenco.</strong>
          <p>Il contenuto identifica il documento; i dati del fascicolo e le fonti ufficiali ne motivano la collocazione. Ogni proposta resta verificabile e correggibile.</p>
        </div>
        <div className="iu-fas-catalog__header-actions">
          {summary ? <Badge tone={summary.errors ? 'danger' : summary.review_required ? 'warning' : summary.total ? 'success' : 'neutral'}>{summary.errors ? 'Aggiornamento parziale' : summary.review_required ? 'Revisione richiesta' : summary.total ? 'Catalogo letto' : 'Da aggiornare'}</Badge> : null}
          <button type="button" disabled={busy || loading || !summary} onClick={() => void update()} title="Riesegui la catalogazione sul contenuto SQL corrente"><RefreshCw size={15}/> {busy ? 'Catalogazione in corso…' : 'Aggiorna catalogazione'}</button>
          <button type="button" disabled={busy || !summary?.proposed} onClick={() => { setBulkOpen((current) => !current); setBulkAttested(false) }} title={summary?.proposed ? `Conferma in blocco le ${summary.proposed} proposte sotto la soglia di certezza, con prova letta dal contenuto` : 'Nessuna proposta da confermare: i documenti riconosciuti con certezza sono catalogati in automatico'} aria-expanded={bulkOpen}><CheckCircle2 size={15}/> Conferma tutte le proposte{summary?.proposed ? ` (${summary.proposed})` : ''}</button>
          <button
            type="button"
            className="iu-fas-catalog__toggle"
            aria-controls="catalogazione-documentale-contenuto"
            aria-expanded={catalogOpen}
            onClick={() => setCatalogOpen((current) => !current)}
            title={catalogOpen ? 'Chiudi pannello catalogazione' : 'Apri pannello catalogazione'}
            aria-label={catalogOpen ? 'Chiudi pannello catalogazione' : 'Apri pannello catalogazione'}
          >
            {catalogOpen ? <ChevronUp size={18}/> : <ChevronDown size={18}/>}
          </button>
        </div>
      </header>
      {loading ? <LoadingState title="Caricamento catalogo documenti" message={retryNotice || 'Caricamento dei documenti già acquisiti in corso.'}/> : null}
      {catalogOpen ? <div id="catalogazione-documentale-contenuto" className="iu-fas-catalog__content">
        {bulkOpen && summary?.proposed ? (
          <div className="iu-fas-catalog__bulk" role="group" aria-label="Conferma di tutte le proposte">
            <strong>Confermi in blocco {summary.proposed} propost{summary.proposed === 1 ? 'a' : 'e'}?</strong>
            <span>I documenti riconosciuti con certezza dal contenuto (affidabilità almeno {summary.certainty_threshold ?? 90}% e prova letta) sono già catalogati in automatico. Restano da confermare queste proposte; vengono confermate solo quelle con una prova letta dal contenuto. Ogni conferma è registrata nella revisione del fascicolo.</span>
            {proposalsToConfirm.length ? <ul className="iu-fas-catalog__bulk-list">{proposalsToConfirm.map((item) => <li key={item.id}><b>{item.label}</b>{item.note ? <span> — {item.note}</span> : null}</li>)}</ul> : null}
            <label className="iu-fas-catalog__check"><input type="checkbox" checked={bulkAttested} onChange={(event) => setBulkAttested(event.currentTarget.checked)}/> Ho letto le prove delle proposte e attesto la conferma</label>
            <div>
              <button type="button" disabled={busy || !bulkAttested} onClick={() => void confirmAllProposals()}><CheckCircle2 size={14}/> {busy ? 'Conferma in corso…' : `Conferma ${summary.proposed} propost${summary.proposed === 1 ? 'a' : 'e'}`}</button>
              <button type="button" disabled={busy} onClick={() => { setBulkOpen(false); setBulkAttested(false) }}>Annulla</button>
            </div>
          </div>
        ) : null}
        {summary ? <dl>
          <div><dt>Documenti</dt><dd>{summary.source_documents ?? documents.length}</dd></div>
          <div><dt>Catalogati</dt><dd>{summary.total}</dd></div>
          <div><dt>Automatici</dt><dd>{summary.catalogued}</dd></div><div><dt>Proposti</dt><dd>{summary.proposed}</dd></div>
          <div><dt>Confermati</dt><dd>{summary.confirmed}</dd></div>
          <div><dt>Da verificare</dt><dd>{summary.review_required}</dd></div>
          <div><dt>In attesa indice</dt><dd>{summary.waiting_for_index}</dd></div>
        </dl> : null}
        {error ? <p className="iu-fas-catalog__state iu-fas-catalog__state--error" role="alert"><AlertTriangle size={15}/> {error} <button type="button" className="iu-fas-catalog__retry" disabled={loading || busy} onClick={() => void load()}><RefreshCw size={14}/> Riprova</button></p> : null}
        {payload?.run.errors?.length ? <div className="iu-fas-catalog__warnings"><strong>Elaborazioni da riesaminare</strong><ul>{payload.run.errors.slice(0, 4).map((item) => <li key={item}>{item}</li>)}</ul></div> : null}
        {documentEntries.length ? <DocumentListToolbar controls={listControls} sections={documentListSectionOptions} visibleCount={listControls.visible.length} catalogoDisponibile={Boolean(summary)}/> : null}
        <div className="iu-fas-catalog__list">
          {documentEntries.length && !listControls.visible.length ? (
            <div className="iu-doclist-empty" role="status">
              <span>{listControls.query.trim() ? `Nessun documento corrisponde a “${listControls.query.trim()}” con i filtri scelti.` : 'Nessun documento corrisponde ai filtri scelti.'}</span>
              <button type="button" onClick={listControls.resetFilters}>Azzera filtri</button>
            </div>
          ) : null}
          {listControls.visible.map(({ value: item }) => {
            const assignment = item.assignment
            const document = documentsById.get(item.document_id)
            const needsConfirmation = assignment?.status === 'review_required' || assignment?.status === 'proposed'
            const hasEvidence = Boolean(assignment?.evidence?.length)
            const evidenceReviewed = reviewedEvidenceDocumentIds.has(item.document_id)
            const aperto = catalogoAperto.has(item.document_id)
            return (
              <article key={item.document_id || item.filename} className="iu-fas-catalog__entry">
                {document ? <DocumentRow doc={{ ...document, ...(assignment ? { type: assignment.document_label, catalogLabel: assignment.document_label, catalogSection: assignment.document_section } : {}) }} hideCatalogSummary aperto={aperto} onApriChiudi={() => apriChiudiCatalogo(item.document_id)} onPreview={onPreview} onDone={onDone} onError={onError} depositoHref={depositoHref} notificaHref={notificaHref}/> : null}
                <div className={`iu-fas-catalog__row is-${assignment?.status || 'waiting'}`} hidden={document ? !aperto : false}>
                <FolderSearch2 size={17}/>
                <div className="iu-fas-catalog__copy">
                  {!document ? <strong>{item.filename || 'Documento del fascicolo'}</strong> : null}
                  {assignment ? <span>{[catalogProfileLabel(assignment), assignment.source_state === 'manual_override' ? 'Confermata manualmente' : `Confidenza ${assignment.confidence}%`].filter(Boolean).join(' · ')}</span> : <span>{document?.actions.acquire ? 'Censito dal portale: acquisisci il file nel fascicolo per leggerne e catalogarne il contenuto.' : item.supported ? 'Lettura e catalogazione della versione corrente da aggiornare.' : 'Formato da acquisire o verificare prima della catalogazione'}</span>}
                  {assignment ? <small>{assignment.reason}</small> : null}
                  {assignment?.evidence?.length ? <em>{catalogSourceLabel(assignment.source_state)} · {assignment.evidence.filter((entry) => entry.type === 'legal_source').length} fonti collegate</em> : null}
                  {needsConfirmation && hasEvidence && !evidenceReviewed ? <small className="iu-fas-catalog__review-hint">Prima apri “Prova e fonti”: la conferma registra anche l’avvenuta lettura delle evidenze.</small> : null}
                  {needsConfirmation && !hasEvidence ? <small className="iu-fas-catalog__review-hint">Manca una prova dal contenuto: correggi il catalogo manualmente oppure aggiorna l’indice.</small> : null}
                </div>
                <div className="iu-fas-catalog__badges">
                  <Badge tone={catalogTone(assignment?.status || 'waiting')}>{!assignment && document?.actions.acquire ? 'Da acquisire' : catalogStatusLabel(assignment?.status || 'waiting')}</Badge>
                  {assignment?.deposit_candidate ? <Badge tone="primary">Valuta per deposito</Badge> : null}
                </div>
                <div className="iu-fas-catalog__actions">
                  {needsConfirmation && assignment?.source_state !== 'manual_override' ? <button type="button" disabled={busy} title="Rivaluta soltanto la categoria di questo documento dal testo già letto, conservando l'originale" onClick={() => void update(item.document_id)}><RefreshCw size={14}/> Rileggi categoria</button> : null}
                  {assignment?.evidence?.length ? <button type="button" disabled={busy} aria-expanded={evidenceDocumentId === item.document_id} onClick={() => { setEvidenceDocumentId((current) => current === item.document_id ? '' : item.document_id); setReviewedEvidenceDocumentIds((current) => new Set(current).add(item.document_id)) }}><FileSearch2 size={14}/> {evidenceDocumentId === item.document_id ? 'Nascondi prova' : 'Prova e fonti'}</button> : null}
                  {assignment?.status === 'review_required' && hasEvidence ? <button type="button" disabled={busy || !evidenceReviewed} title={evidenceReviewed ? 'Conferma la catalogazione dopo la lettura delle fonti' : 'Apri prima Prova e fonti'} onClick={() => void confirm(item.document_id, 'confirmed', true)}><CheckCircle2 size={14}/> Conferma</button> : null}
                  {assignment?.status === 'proposed' && hasEvidence ? <button type="button" disabled={busy || !evidenceReviewed} title={evidenceReviewed ? 'Conferma la proposta dopo la lettura delle fonti' : 'Apri prima Prova e fonti'} onClick={() => void confirm(item.document_id, 'confirmed', true)}><CheckCircle2 size={14}/> Conferma proposta</button> : null}
                  {assignment ? <button type="button" disabled={busy} onClick={() => setEditingDocumentId((current) => current === item.document_id ? '' : item.document_id)}><PencilLine size={14}/> Correggi catalogo</button> : null}
                </div>
                {assignment && evidenceDocumentId === item.document_id ? <CatalogEvidenceDisclosure assignment={assignment} document={document} onPreview={onPreview} /> : null}
                {assignment && editingDocumentId === item.document_id ? <CatalogCorrectionForm assignment={assignment} busy={busy} onSubmit={(draft) => void override(item.document_id, draft)} onCancel={() => setEditingDocumentId('')} /> : null}
                </div>
              </article>
            )
          })}
        </div>
        {!loading && payload && !payload.documents.length ? <p className="iu-empty">Nessun documento disponibile per la catalogazione nel fascicolo.</p> : null}
        {studioDrafts.length ? (
          <section className="iu-fas-catalog__drafts" aria-label="Bozze dello studio">
            <header><strong>Bozze dello studio ({studioDrafts.length})</strong><span>Preparate dal software per i prossimi passi: non sono documenti della causa e non entrano nei conteggi. Vanno riviste, completate e firmate; nessuna è stata inviata, depositata o notificata.</span></header>
            {studioDrafts.map((document) => <DocumentRow key={document.id} doc={document} hideCatalogSummary onPreview={onPreview} onDone={onDone} onError={onError} depositoHref={depositoHref} notificaHref={notificaHref}/>)}
          </section>
        ) : null}
        <footer>
          <span>La lettura non scarica fonti esterne e non modifica il documento originale.</span>
        </footer>
      </div> : null}
    </section>
  )
}

function RowActions({ item, archive = false, onDeleted, onError, className = '' }:{item:FascicoloRow; archive?:boolean; onDeleted?:(id:string, message?:string)=>void; onError?:(message:string)=>void; className?:string}) {
  const deleteHref = item.deleteHref || `/fascicoli/${encodeURIComponent(item.id)}/elimina`
  const depositoSelectionHref = quickPanelFascicoloActionHref(item, 'selezione_documenti', 'deposito')
  const notificationSelectionHref = quickPanelFascicoloActionHref(item, 'selezione_documenti', 'notifica')
  return (
    <div className={`iu-fas-actions ${className}`.trim()} aria-label={`Azioni fascicolo ${item.ref}`}>
      <a href={item.href} aria-label="Apri fascicolo" title="Apri fascicolo"><Eye size={15}/><span>Apri</span></a>
      {item.relataStatusLabel ? <a href={relataListHref(item)} aria-label={`Apri Relata notifica ${item.ref}`} title="Relata notifica"><FileSignature size={15}/><span>Relata</span></a> : null}
      {!archive ? <a href={item.editHref} aria-label="Modifica fascicolo" title="Modifica fascicolo"><PencilLine size={15}/><span>Modifica</span></a> : null}
      {!archive ? <a href={depositoSelectionHref} aria-label={`Deposito telematico fascicolo ${item.ref}`} title="Prepara deposito telematico"><UploadCloud size={15}/><span>Deposito</span></a> : null}
      {!archive ? <a href={notificationSelectionHref} aria-label={`Notifica in proprio fascicolo ${item.ref}`} title="Prepara notifica"><Send size={15}/><span>Notifica</span></a> : null}
      <a href={item.exportPdfHref} aria-label="Esporta PDF fascicolo" title="Esporta PDF fascicolo"><FileDown size={15}/><span>PDF</span></a>
      {archive && item.archive?.zipAvailable ? <a href={item.archiveZipHref} aria-label="Scarica ZIP archivio" title="Scarica archivio ZIP"><FileArchive size={15}/><span>ZIP</span></a> : null}
      <PostAction action={deleteHref} tone="danger" confirm={`Eliminare definitivamente il fascicolo ${item.ref}?`} confirmTitle="Elimina fascicolo" onDone={(message) => onDeleted?.(item.id, message)} onError={onError} title="Elimina fascicolo" ariaLabel={`Elimina fascicolo ${item.ref}`}><Trash2 size={15}/><span>Elimina</span></PostAction>
    </div>
  )
}

function StatusEditCell({ item, onSaved, onError }:{item:FascicoloRow; onSaved:(id:string, status:FascicoloRow['status'], tone:FascicoloRow['tone'], message?:string)=>void; onError:(message:string)=>void}) {
  const [saving, setSaving] = useState(false)
  useBusyActivity(saving, 'Salvataggio in corso…')
  // "da_archiviare" è uno stato derivato: nel select lo mostriamo come "Definito"
  // perché è il valore di dominio sottostante.
  const selectValue = item.status === 'da_archiviare' ? 'definito' : item.status
  const handleChange = async (next: Exclude<FascicoloStato, 'tutti'>) => {
    if (next === selectValue || saving) return
    setSaving(true)
    try {
      const result = await updateFascicoloStatus(item.id, next)
      onSaved(item.id, result.status as FascicoloRow['status'], result.tone as FascicoloRow['tone'], result.message)
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Cambio stato non riuscito.')
    } finally {
      setSaving(false)
    }
  }
  return (
    <select
      className={`iu-fas-status-select iu-fas-status-select--${item.tone}`}
      value={selectValue}
      disabled={saving}
      onChange={(event) => { void handleChange(event.target.value as Exclude<FascicoloStato, 'tutti'>) }}
      aria-label={`Stato fascicolo ${item.ref}`}
      title="Cambia stato del fascicolo"
    >
      {fascicoloStatusEditOptions.map((option) => (
        <option value={option.value} key={option.value}>{option.label}</option>
      ))}
    </select>
  )
}

function paymentAmountDraft(item: FascicoloPaymentItem): string {
  return item.importo === null || item.importo === undefined ? '' : String(item.importo).replace('.', ',')
}

function compactPaymentLabel(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, '')
}

function visibleDocumentSource(value?: string): string {
  const source = (value || '').trim().replace(/\s+/g, ' ')
  if (!source) return ''
  const normalised = source.toLowerCase()
  if (normalised.startsWith('sentenza_key:') || (normalised.includes('|') && normalised.includes('sentenza'))) {
    const dateMatch = source.match(/\b(20\d{2})-(\d{2})-(\d{2})\b/)
    if (dateMatch) return `Sentenza del ${dateMatch[3]}/${dateMatch[2]}/${dateMatch[1]}`
    return 'Sentenza indicizzata nel fascicolo'
  }
  const fileName = source.split(/[\\/]/).pop() || source
  const fileStem = fileName.replace(/\.[a-z0-9]{2,5}$/i, '').toLowerCase()
  if (/^\d{10,}$/.test(normalised) || /^\d{10,}$/.test(fileStem)) {
    return 'Documento indicizzato del fascicolo'
  }
  if (normalised.includes('autocertificazione') && (normalised.includes(' esenzione ') || normalised.includes(' cu ') || normalised.includes('contributo'))) {
    return 'Autocertificazione esenzione contributo unificato'
  }
  if (normalised.includes('esenzione') && (normalised.includes(' cu ') || normalised.includes('contributo unificato'))) {
    return 'Documento di esenzione contributo unificato'
  }
  if (normalised.includes('pagopa') || normalised.includes('pago pa')) {
    return 'Ricevuta pagoPA'
  }
  if (normalised.includes('ricevuta telematica') && normalised.includes('pagamento')) {
    return 'Ricevuta telematica pagoPA'
  }
  if (normalised.includes('sentenza')) {
    return 'Sentenza del fascicolo'
  }
  if (
    normalised.startsWith('document_id:')
    || normalised.startsWith('documento_id:')
    || normalised.startsWith('pst:')
    || /^docai[-_]/.test(normalised)
    || /^doc[-_][a-z0-9]/.test(normalised)
  ) {
    return 'Documento indicizzato del fascicolo'
  }
  if (normalised.includes('document ai') && normalised.includes('sentenza')) {
    return 'Sentenza letta automaticamente'
  }
  if (normalised.includes('document ai')) {
    return 'Documento letto automaticamente'
  }
  const readable = fileName
    .replace(/\.[a-z0-9]{2,5}$/i, '')
    .replace(/[_-]+/g, ' ')
    .replace(/\bcu\b/gi, 'contributo unificato')
    .replace(/\s+/g, ' ')
    .trim()
  if (!readable) return 'Documento del fascicolo'
  return readable.length > 72 ? `${readable.slice(0, 69)}...` : readable
}

function economicEvidenceLabel(kind: FascicoloPaymentKind, payment: FascicoloPaymentItem): string {
  const amount = payment.importoLabel
  if (kind === 'contributo_unificato') {
    if (payment.statoContributo?.etichetta) return payment.statoContributo.importoLabel ? `${payment.statoContributo.etichetta}: ${payment.statoContributo.importoLabel}` : payment.statoContributo.etichetta
    if (payment.status === 'non_previsto') return payment.statusLabel || 'Contributo da verificare'
    if (payment.status === 'pagato') return amount ? `Contributo pagato: ${amount}` : 'Contributo pagato'
    if (payment.status === 'parziale') return amount ? `Contributo parziale: ${amount}` : 'Contributo parziale'
    return amount ? `Contributo da registrare: ${amount}` : 'Contributo da verificare'
  }
  if (kind === 'liquidazione_giudice') {
    if (payment.status === 'pagato') return amount ? `Liquidazione trovata: ${amount}` : 'Liquidazione trovata'
    return amount ? `Liquidazione da controllare: ${amount}` : 'Liquidazione da controllare'
  }
  if (kind === 'parcella') {
    if (payment.status === 'da_emettere') return amount ? `Parcella da emettere: ${amount}` : 'Parcella da emettere'
    if (payment.status === 'pagato') return amount ? `Parcella pagata: ${amount}` : 'Parcella pagata'
    return amount ? `Parcella proposta: ${amount}` : 'Parcella da verificare'
  }
  if (kind === 'spese_esborsi') {
    if (payment.status === 'non_previsto') return 'Spese non risultano dai documenti'
    return amount ? `Spese/esborsi trovati: ${amount}` : 'Spese/esborsi da verificare'
  }
  return amount ? `${payment.statusLabel}: ${amount}` : payment.statusLabel
}

function economicAnalysisLabel(analysis: FascicoloPaymentSummary['analysis']): string {
  if (analysis.status === 'da_rianalizzare') return 'Nuovi documenti'
  if (analysis.status === 'da_analizzare') return 'Da controllare'
  if (analysis.status === 'aggiornato_con_rilievi') return 'Documenti controllati'
  if (analysis.status === 'aggiornato_provvisorio') return 'Documenti letti'
  return analysis.statusLabel || 'Controllo documenti'
}

function economicAnalysisMessage(analysis: FascicoloPaymentSummary['analysis']): string {
  if (analysis.status === 'da_rianalizzare') {
    return 'Sono entrati nuovi documenti: aggiorna il controllo prima di usare questi importi.'
  }
  if (analysis.status === 'da_analizzare') {
    return 'Avvia il controllo del fascicolo per contributo, sentenze, spese e parcella.'
  }
  if (analysis.status === 'aggiornato_provvisorio') {
    return 'Il sistema ha letto i documenti disponibili e segnala solo le informazioni utili.'
  }
  if (analysis.status === 'aggiornato_con_rilievi') {
    return analysis.reason || 'Presidio eseguito: alcuni dati non risultano dai documenti del fascicolo o dai documenti indicizzati in archivio centrale.'
  }
  if (analysis.relatedDuplicateFascicoli) {
    const suffix = analysis.relatedDuplicateFascicoli === 1 ? 'pratica collegata' : 'pratiche collegate'
    return `${analysis.relatedDuplicateFascicoli} ${suffix} da riconciliare.`
  }
  return ''
}

function EconomicPaymentSummary({ payment, kind, context }:{payment:FascicoloPaymentItem; kind:FascicoloPaymentKind; context:string}) {
  const label = paymentColumnLabels[kind] || payment.displayLabel || payment.label
  // Contributo unificato con autocertificazione di reddito: esente (art. 9, comma 1-bis, D.P.R. 115/2002), non «n.d.».
  const esenteCu = kind === 'contributo_unificato' && !payment.importoLabel && /autocertificazione|esenzione/i.test(payment.documentoFonte || '')
  const amount = payment.importoLabel || (esenteCu ? 'Esente' : payment.status === 'non_previsto' ? 'Non dovuto' : payment.status === 'da_emettere' ? 'Da calcolare' : 'Da verificare')
  const statusLabel = esenteCu ? 'Autocertificazione' : payment.statusLabel
  const tone = esenteCu ? 'success' : payment.tone
  const detail = payment.dataPagamento || visibleDocumentSource(payment.documentoFonte) || payment.updatedAtLabel || payment.metodo || payment.note || ''
  const title = [label, amount, statusLabel, detail].filter(Boolean).join(' - ')
  return (
    <EconomicSourceWindow payment={payment} context={context} className={`iu-fas-economic-summary iu-fas-economic-summary--${tone}`} label={`${title} — Apri fonte`}>
      <span className="iu-fas-economic-summary__value">
        <span>{label}</span>
        <strong>{amount}</strong>
      </span>
      <Badge tone={tone}>{statusLabel}</Badge>
      {detail ? <small>{detail}</small> : null}
    </EconomicSourceWindow>
  )
}

function DuplicatePracticeBadge({ item }:{item:FascicoloRow}) {
  if (!item.duplicateCount || item.duplicateCount < 2) return null
  const href = item.duplicateHref || `/fascicoli?rg=${encodeURIComponent(item.rg)}`
  const label = item.duplicateLabel || `${item.client} - ${item.rg}`
  return (
    <a className="iu-fas-duplicate-badge" href={href} title={`Verificare possibili doppioni: ${label}`}>
      <Copy size={13}/>
      <span>{item.duplicateCount} pratiche stesso cliente/RG</span>
    </a>
  )
}

function MissingRgBadge({ item, compact = false }:{item:FascicoloRow; compact?:boolean}) {
  if (!item.rgMissing) return null
  const label = item.rgStatusLabel || 'Acquisire il numero di ruolo dal portale o da un provvedimento del fascicolo.'
  const source = item.rgSourceLabel || 'Dato processuale da completare'
  return (
    <a className="iu-fas-rg-missing-badge" href={item.editHref} title={label}>
      <Landmark size={13}/>
      <span>RG da acquisire</span>
      {compact ? null : <strong>{source}</strong>}
    </a>
  )
}

function hasEconomicEvidence(row:FascicoloRow): boolean {
  const analysis = row.paymentSummary.analysis
  const proforma = row.paymentSummary.proformaPresidio
  const hasSource = economicPaymentKinds.some((kind) => {
    const payment = row.paymentSummary.items[kind]
    return Boolean(visibleDocumentSource(payment.documentoFonte || payment.origine))
  })
  const analysisVisible = Boolean(
    analysis.status
    && analysis.status !== 'aggiornato'
    && !(analysis.status === 'aggiornato_provvisorio' && hasSource)
  )
  return hasSource || analysisVisible || Boolean(proforma.message && proforma.status !== 'non_applicabile')
}

function EconomicEvidenceStrip({ row }:{row:FascicoloRow}) {
  const [open, setOpen] = useState(false)
  const analysis = row.paymentSummary.analysis
  const proforma = row.paymentSummary.proformaPresidio
  const evidences = economicPaymentKinds
    .map((kind) => {
      const payment = row.paymentSummary.items[kind]
      if (!payment.documentoFonte && !payment.origine) return null
      const source = visibleDocumentSource(payment.documentoFonte || payment.origine)
      if (!source) return null
      return { kind, label: economicEvidenceLabel(kind, payment), source, tone: payment.tone }
    })
    .filter(Boolean) as Array<{ kind:FascicoloPaymentKind; label:string; source:string; tone:FascicoloRow['tone'] }>
  const analysisVisible = Boolean(
    analysis.status
    && analysis.status !== 'aggiornato'
    && !(analysis.status === 'aggiornato_provvisorio' && evidences.length)
  )
  const proformaVisible = Boolean(proforma.message && proforma.status !== 'non_applicabile')
  const analysisMessage = economicAnalysisMessage(analysis)
  if (!evidences.length && !analysisVisible && !proformaVisible) return null
  return (
    <>
    <button type="button" className="iu-fas-economic-evidence-trigger" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)}><FileCheck2 size={15}/> Controllo documenti</button>
    {open ? <OperationalModal open ariaLabel={`Controllo documenti ${row.ref}`} eyebrow="Presidio economico" title="Controllo documenti" subtitle={`${row.ref} · ${row.client}`} onClose={() => setOpen(false)}>
    <div className="iu-fas-economic-evidence" aria-label={`Fonti economiche lette dai documenti per ${row.ref}`}>
      <span><FileCheck2 size={14}/> Controllo documenti</span>
      {proformaVisible ? (
        <small className="iu-fas-economic-evidence__proforma">
          <Badge tone={proforma.tone}>{proforma.statusLabel}</Badge>
          <a className="iu-fas-economic-evidence__source" href={proforma.href}>{proforma.message}</a>
        </small>
      ) : null}
      {analysisVisible ? (
        <small>
          <Badge tone={analysis.tone}>{economicAnalysisLabel(analysis)}</Badge>
          {analysisMessage ? <span className="iu-fas-economic-evidence__source">{analysisMessage}</span> : null}
        </small>
      ) : null}
      {evidences.map((item) => (
        <small key={item.kind}>
          <Badge tone={item.tone}>{item.label}</Badge>
          <span className="iu-fas-economic-evidence__source">{item.source}</span>
        </small>
      ))}
    </div>
    </OperationalModal> : null}
    </>
  )
}

function EconomicPaymentCell({ row, kind, onSaved, onError, onDraftChange, onSourceOpenChange, forceLabel = false }:{row:FascicoloRow; kind:FascicoloPaymentKind; onSaved:(id:string, paymentSummary:FascicoloRow['paymentSummary'], message?:string)=>void; onError:(message:string)=>void; onDraftChange?:(kind:FascicoloPaymentKind, draft:FascicoloPaymentUpdatePayload | null)=>void; onSourceOpenChange?:(open:boolean)=>void; forceLabel?:boolean}) {
  const payment = row.paymentSummary.items[kind]
  const paymentLabel = payment.displayLabel || payment.label || paymentFullLabels[kind]
  const paymentNatureLabel = payment.natura ? payment.natura.replace(/_/g, ' ') : ''
  const showPaymentNature = Boolean(paymentNatureLabel && compactPaymentLabel(paymentNatureLabel) !== compactPaymentLabel(paymentLabel))
  const showSpecificLabel = Boolean(showPaymentNature || paymentLabel !== paymentFullLabels[kind])
  const [status, setStatus] = useState<FascicoloPaymentStatus>(payment.status)
  const [amount, setAmount] = useState(paymentAmountDraft(payment))
  const [date, setDate] = useState(payment.dataPagamentoIso || '')
  const [method, setMethod] = useState(payment.metodo || '')
  const [note, setNote] = useState(payment.note || '')
  const [confirmedEvidence, setConfirmedEvidence] = useState(false)
  const [saving, setSaving] = useState(false)
  useBusyActivity(saving, 'Salvataggio in corso…')

  useEffect(() => {
    setStatus(payment.status)
    setAmount(paymentAmountDraft(payment))
    setDate(payment.dataPagamentoIso || '')
    setMethod(payment.metodo || '')
    setNote(payment.note || '')
  }, [payment.dataPagamentoIso, payment.importo, payment.metodo, payment.note, payment.status])

  useEffect(() => {
    setConfirmedEvidence(false)
  }, [row.id, kind, payment.discordanzaVersione, payment.richiedeConferma])

  const availableStatuses = kind === 'parcella'
    ? paymentStatusOptions
    : paymentStatusOptions.filter((option) => option.value !== 'da_emettere')
  const dirty = status !== payment.status
    || amount.trim() !== paymentAmountDraft(payment)
    || date !== (payment.dataPagamentoIso || '')
    || method.trim() !== (payment.metodo || '')
    || note.trim() !== (payment.note || '')
    || confirmedEvidence

  useEffect(() => {
    onDraftChange?.(kind, dirty ? {
      status,
      importo: amount.trim() === '' ? null : amount.trim(),
      dataPagamento: date,
      metodo: method.trim(),
      note: note.trim(),
      confermaDiscordanza: confirmedEvidence,
      discordanzaVersione: payment.discordanzaVersione,
    } : null)
  }, [amount, date, dirty, kind, method, note, onDraftChange, status, confirmedEvidence, payment.discordanzaVersione])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setSaving(true)
    try {
      const result = await updateFascicoloPayment(row.id, kind, {
        status,
        importo: amount.trim() === '' ? null : amount.trim(),
        dataPagamento: date,
        metodo: method.trim(),
        note: note.trim(),
        confermaDiscordanza: confirmedEvidence,
        discordanzaVersione: payment.discordanzaVersione,
      })
      onDraftChange?.(kind, null)
      onSaved(row.id, result.paymentSummary, result.message)
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Aggiornamento economico non riuscito.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className={`iu-fas-economic-cell iu-fas-economic-cell--${payment.tone}`} onSubmit={(event) => { void submit(event) }}>
      {forceLabel || showSpecificLabel ? (
        <div className="iu-fas-economic-cell__kind">
          <Badge tone={payment.tone}>{paymentLabel}</Badge>
          {showPaymentNature ? <small>{paymentNatureLabel}</small> : null}
        </div>
      ) : null}
      <label>
        <span>Stato</span>
        <select value={status} onChange={(event) => setStatus(event.target.value as FascicoloPaymentStatus)} aria-label={`${paymentLabel} - stato`}>
          {availableStatuses.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
        </select>
      </label>
      <label>
        <span>Importo</span>
        <input value={amount} onChange={(event) => setAmount(event.target.value)} inputMode="decimal" placeholder="vuoto" aria-label={`${paymentLabel} - importo`}/>
      </label>
      <label>
        <span>Data</span>
        <CampoData value={date} onChange={setDate} aria-label={`${paymentLabel} - data`}/>
      </label>
      <button type="submit" disabled={saving || !dirty} title="Salva aggiornamento economico" aria-label={`Salva ${paymentLabel} per ${row.ref}`}>
        {saving ? <RefreshCw size={14}/> : <Save size={14}/>}
      </button>
      <details className="iu-fas-economic-cell__details">
        <summary>
          <span>Dettagli</span>
          <small>{payment.metodo || payment.note || payment.updatedAtLabel || 'Metodo e note'}</small>
        </summary>
        <div>
          <label>
            <span>Metodo</span>
            <input value={method} onChange={(event) => setMethod(event.target.value)} placeholder="F24, bonifico..." aria-label={`${paymentLabel} - metodo`}/>
          </label>
          <label>
            <span>Note</span>
            <input value={note} onChange={(event) => setNote(event.target.value)} placeholder="nota interna" aria-label={`${paymentLabel} - note`}/>
          </label>
        </div>
      </details>
      <EconomicSourceWindow payment={payment} context={`${row.ref} · ${row.client}`} onOpenChange={onSourceOpenChange}/>
      {payment.richiedeConferma ? (
        <div className="iu-fas-economic-cell__verification">
          <label>
            <input type="checkbox" checked={confirmedEvidence} onChange={(event) => setConfirmedEvidence(event.target.checked)}/>
            <span>Confermo l’importo di {paymentLabel.toLowerCase()} dopo aver verificato le fonti</span>
          </label>
        </div>
      ) : null}
    </form>
  )
}

type EconomicPaymentDrafts = Partial<Record<FascicoloPaymentKind, FascicoloPaymentUpdatePayload>>

function economicProformaBasis(summary: FascicoloPaymentSummary): FascicoloProformaBasis | undefined {
  for (const sourceKind of ['parcella', 'liquidazione_giudice'] as const) {
    const payment = summary.items[sourceKind]
    if (payment.importo === null || payment.importo <= 0) continue
    return {
      sourceKind,
      status: payment.status,
      importo: payment.importo,
      dataPagamento: payment.dataPagamentoIso,
      metodo: payment.metodo,
      note: payment.note,
    }
  }
  return undefined
}

function EconomicEditorPanel({ row, onSaved, onError, onSourceOpenChange }:{row:FascicoloRow; onSaved:(id:string, paymentSummary:FascicoloRow['paymentSummary'], message?:string)=>void; onError:(message:string)=>void; onSourceOpenChange?:(open:boolean)=>void}) {
  const [drafts, setDrafts] = useState<EconomicPaymentDrafts>({})
  const [generating, setGenerating] = useState(false)
  const [operationMessage, setOperationMessage] = useState<{ tone: 'success' | 'error'; text: string } | null>(null)
  const registerDraft = useCallback((kind: FascicoloPaymentKind, draft: FascicoloPaymentUpdatePayload | null) => {
    setDrafts((current) => {
      const next = { ...current }
      if (draft) next[kind] = draft
      else delete next[kind]
      return next
    })
  }, [])
  useEffect(() => {
    setDrafts({})
    setOperationMessage(null)
  }, [row.id])

  const dirtyCount = Object.keys(drafts).length
  useEffect(() => {
    if (!dirtyCount && !generating) window.dispatchEvent(new Event(OPERATIONAL_REFRESH_RETRY))
    return () => { window.dispatchEvent(new Event(OPERATIONAL_REFRESH_RETRY)) }
  }, [dirtyCount, generating])
  const hasProforma = row.paymentSummary.proformaPresidio.status === 'presente'
  const generate = async () => {
    setGenerating(true)
    setOperationMessage(null)
    try {
      let latestSummary: FascicoloRow['paymentSummary'] | null = null
      for (const kind of economicPaymentKinds) {
        const draft = drafts[kind]
        if (!draft) continue
        const saved = await updateFascicoloPayment(row.id, kind, draft)
        latestSummary = saved.paymentSummary
      }
      if (latestSummary) onSaved(row.id, latestSummary, 'Dati economici salvati.')
      const generated = await generateFascicoloProforma(
        row.id,
        economicProformaBasis(latestSummary ?? row.paymentSummary),
      )
      setDrafts({})
      onSaved(row.id, generated.paymentSummary, generated.message)
      const destination = generated.redirectHref || (generated.proformaId
        ? `/fatturazione?id_documento=${encodeURIComponent(generated.proformaId)}`
        : '')
      setOperationMessage({ tone: 'success', text: generated.message || 'Proforma pronta.' })
      if (destination) window.location.assign(destination)
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Generazione della proforma non riuscita.'
      setOperationMessage({ tone: 'error', text: message })
      onError(message)
    } finally {
      setGenerating(false)
    }
  }

  return (
    <>
      <EconomicEvidenceStrip row={row}/>
      <div className="iu-fas-economic-edit-grid" data-fascicoli-economic-draft={dirtyCount || generating ? 'true' : undefined}>
        {economicPaymentKinds.map((kind) => (
          <EconomicPaymentCell row={row} kind={kind} onSaved={onSaved} onError={onError} onDraftChange={registerDraft} onSourceOpenChange={onSourceOpenChange} forceLabel key={kind}/>
        ))}
      </div>
      <div className="iu-fas-economic-editor__actions" aria-live="polite">
        <span>{dirtyCount ? `${dirtyCount} ${dirtyCount === 1 ? 'modifica da salvare' : 'modifiche da salvare'}` : hasProforma ? 'Proforma già collegata' : 'Proforma da generare'}</span>
        <button type="button" className="iu-fas-economic-generate" onClick={() => { void generate() }} disabled={generating}>
          {generating ? <RefreshCw size={15} className="iu-spin"/> : <FileText size={15}/>}
          <span>{generating ? 'Generazione…' : hasProforma ? 'Apri proforma' : 'Genera proforma'}</span>
        </button>
      </div>
      {operationMessage ? (
        <div className={`iu-fas-economic-editor__message iu-fas-economic-editor__message--${operationMessage.tone}`} role={operationMessage.tone === 'error' ? 'alert' : 'status'}>
          {operationMessage.tone === 'error' ? <AlertTriangle size={15}/> : <CheckCircle2 size={15}/>}
          <span>{operationMessage.text}</span>
        </div>
      ) : null}
    </>
  )
}

function DossierMobileCard({ item, checked, onToggle, archive = false, economic = false, onDeleted, onError, onPaymentSaved }:{item:FascicoloRow; checked:boolean; onToggle:()=>void; archive?:boolean; economic?:boolean; onDeleted?:(id:string, message?:string)=>void; onError?:(message:string)=>void; onPaymentSaved?:(id:string, paymentSummary:FascicoloRow['paymentSummary'], message?:string)=>void}) {
  return (
    <article className="iu-fas-mobile-card">
      <header>
        <label>
          <input type="checkbox" checked={checked} onChange={onToggle}/>
          <span>{item.ref}</span>
        </label>
        <Badge tone={item.tone}>{formatFascicoloStatus(item.status)}</Badge>
      </header>
      <a href={item.href} className="iu-fas-mobile-card__title">{item.title}</a>
      <p>{item.subtitle || item.court}</p>
      <DuplicatePracticeBadge item={item}/>
      <MissingRgBadge item={item}/>
      {item.relataStatusLabel ? (
        <a className={`iu-fas-relata-list-link iu-fas-relata-list-link--${item.relataTone}`} href={relataListHref(item)}>
          <FileSignature size={15}/>
          <span>Relata notifica</span>
          <strong>{item.relataStatusLabel}</strong>
        </a>
      ) : null}
      <dl>
        <div><dt>Cliente</dt><dd>{item.client}</dd></div>
        <div><dt>Tipo</dt><dd>{formatFascicoloType(item.type)}</dd></div>
        <div><dt>N. causa</dt><dd>{item.rgMissing ? 'Da acquisire' : item.rg}</dd></div>
        <div><dt>{archive ? 'Archiviazione' : 'Prossima scad.'}</dt><dd>{archive ? item.archive?.archivedAt || 'n.d.' : nextDeadlineCellLabel(item)}</dd></div>
      </dl>
      {economic ? (
        <div className="iu-fas-mobile-card__economic">
          <ul>
            {economicPaymentKinds.map((kind) => {
              const payment = item.paymentSummary.items[kind]
              const label = payment.displayLabel || payment.label || paymentFullLabels[kind]
              return (
                <li key={kind}>
                  <EconomicSourceWindow payment={payment} context={`${item.ref} · ${item.client}`} className="iu-fas-mobile-economic-source">
                  <span>{label}</span>
                  <strong>{payment.importoLabel || 'vuoto'}</strong>
                  <Badge tone={payment.tone}>{payment.statusLabel}</Badge>
                  </EconomicSourceWindow>
                </li>
              )
            })}
          </ul>
          <details className="iu-fas-mobile-economic-editor">
            <summary><Edit3 size={14}/> Modifica controllo economico</summary>
            <div>
              <EconomicEditorPanel row={item} onSaved={onPaymentSaved || (() => {})} onError={onError || (() => {})}/>
            </div>
          </details>
        </div>
      ) : null}
      <footer>
        <span><FileText size={14}/> {item.documents}</span>
        {item.unreadCommunications ? <span><Bell size={14}/> {item.unreadCommunications}</span> : null}
        {item.alerts ? <span><ShieldCheck size={14}/> {item.alerts}</span> : null}
        <RowActions item={item} archive={archive} onDeleted={onDeleted} onError={onError}/>
      </footer>
    </article>
  )
}

type QuickPanelState = { item: FascicoloRow; x: number; y: number }

type QuickPanelPstProfile = {
  schema: string
  tabellaMinisteriale: string
  servizioPstPreferito: string
  registroPortale: string
}

function quickPanelPstProfile(item: FascicoloRow): QuickPanelPstProfile {
  const raw = normaliseText([
    item.register,
    item.type,
    item.procedureType,
    item.section,
    item.sectionRole,
    item.court,
    item.title,
    item.object,
    item.subtitle,
  ].join(' '))
  if (raw.includes('cass') && raw.includes('penal')) {
    return { schema: 'cassazione penale', tabellaMinisteriale: 'JPW_CASSPE', servizioPstPreferito: 'JPW_CASSPE', registroPortale: 'CASSPE' }
  }
  if (raw.includes('cass') && raw.includes('civil')) {
    return { schema: 'cassazione civile', tabellaMinisteriale: 'JPW_CASSCI', servizioPstPreferito: 'JPW_CASSCI', registroPortale: 'CASSCI' }
  }
  if (raw.includes('lavor') || raw.includes('previd') || raw.includes('assistenz') || raw.includes('sicid_lavoro') || raw.includes('jpw_sil') || raw.includes('retribuz')) {
    return { schema: 'lavoro', tabellaMinisteriale: 'SICID_LAVORO', servizioPstPreferito: raw.includes('silp') ? 'JPW_SILP_DISTR' : 'JPW_SIL_DISTR', registroPortale: 'LAV' }
  }
  if (raw.includes('volontar') || raw.includes('sivg')) {
    return { schema: 'volontaria', tabellaMinisteriale: 'SICID_VOLONTARIA_GIURISDIZIONE', servizioPstPreferito: 'JPW_SIVG', registroPortale: 'VG' }
  }
  if (raw.includes('simin')) {
    return { schema: 'minori', tabellaMinisteriale: 'SICID_SIMIN', servizioPstPreferito: 'JPW_SIMIN', registroPortale: 'MIN' }
  }
  if (raw.includes('minor') || raw.includes('minoren') || raw.includes('sicid_minori') || raw.includes('jpw_min')) {
    return { schema: 'minori', tabellaMinisteriale: 'SICID_MINORI', servizioPstPreferito: 'JPW_MIN', registroPortale: 'MIN' }
  }
  if (raw.includes('falliment') || raw.includes('concors')) {
    return { schema: 'procedure concorsuali', tabellaMinisteriale: 'SIECIC_PROCEDURE_CONCORSUALI', servizioPstPreferito: 'JPW_SIECIC', registroPortale: 'FALL' }
  }
  if (raw.includes('immobil') || raw.includes('pignor')) {
    return { schema: 'esecuzioni immobiliari', tabellaMinisteriale: 'SIECIC_ESECUZIONI_IMMOBILIARI', servizioPstPreferito: 'JPW_SIECIC', registroPortale: 'ESIM' }
  }
  if (raw.includes('mobil') || raw.includes('esecuz') || raw.includes('siecic')) {
    const registro = raw.includes('siecic') && !raw.includes('esecuz') ? 'SIECIC' : 'ESM'
    return { schema: 'esecuzioni mobiliari', tabellaMinisteriale: 'SIECIC_ESECUZIONI_MOBILIARI', servizioPstPreferito: 'JPW_SIECIC', registroPortale: registro }
  }
  if (raw.includes('giudice di pace') || raw.includes('sigp') || raw.includes('gdp')) {
    return { schema: 'giudice di pace', tabellaMinisteriale: 'SIGP_GIUDICE_DI_PACE', servizioPstPreferito: 'JPW_SIGP', registroPortale: 'GDP' }
  }
  return { schema: 'civile', tabellaMinisteriale: 'SICID_CONTENZIOSO_CIVILE', servizioPstPreferito: 'JPW_SICID', registroPortale: 'CC' }
}

function quickPanelRegistroPortaleHref(item: FascicoloRow): string {
  const query = new URLSearchParams()
  const hasRg = !item.rgMissing && Boolean(item.rgNumber) && Boolean(item.rgYear)
  const hasOffice = Boolean(item.court && item.court !== 'n.d.' && item.court !== 'Ufficio non impostato')
  const profile = quickPanelPstProfile(item)
  query.set('fascicolo_id', item.id)
  query.set('mode', 'update_existing')
  if (hasRg) {
    query.set('numero', String(item.rgNumber))
    query.set('anno', String(item.rgYear))
  }
  if (hasOffice) query.set('ufficio', item.court)
  if (item.client && item.client !== 'n.d.') query.set('assistito', item.client)
  if (item.counterparty && item.counterparty !== 'n.d.') query.set('controparte', item.counterparty)
  if (item.title && item.title !== 'n.d.') query.set('oggetto', item.title)
  query.set('schema', profile.schema)
  query.set('tabella_ministeriale', profile.tabellaMinisteriale)
  query.set('servizio_pst_preferito', profile.servizioPstPreferito)
  query.set('registro_portale', profile.registroPortale)
  if (hasRg && hasOffice) query.set('auto_pst_test', '1')
  const suffix = query.toString()
  return `/portali/pst/acquisizione${suffix ? `?${suffix}` : ''}#wizard-acquisizione`
}

function quickPanelFascicoloActionHref(item: FascicoloRow, key: string, value: string): string {
  const [base, hash = ''] = item.href.split('#')
  const separator = base.includes('?') ? '&' : '?'
  return `${base}${separator}${encodeURIComponent(key)}=${encodeURIComponent(value)}${hash ? `#${hash}` : ''}`
}

function fascicoloGroupLabel(item: FascicoloRow, mode: FascicoliGroupMode): string {
  if (mode === 'gruppo') return item.groupName || 'Senza gruppo'
  if (mode === 'stato') return formatFascicoloStatus(item.status)
  if (mode === 'tipo') return formatFascicoloType(item.type)
  if (mode === 'ufficio') return item.court || 'Ufficio non impostato'
  if (mode === 'anno') return item.rgYear ? String(item.rgYear) : 'Anno RG non indicato'
  if (mode === 'responsabile') return item.responsible || 'Responsabile non indicato'
  return ''
}

function orderFascicoliByGroup(items: FascicoloRow[], mode: FascicoliGroupMode): FascicoloRow[] {
  if (mode === 'nessuno') return items
  return items
    .map((item, sourceIndex) => ({ item, sourceIndex }))
    .sort((left, right) => {
      const groupOrder = fascicoloGroupLabel(left.item, mode).localeCompare(fascicoloGroupLabel(right.item, mode), 'it', { sensitivity: 'base' })
      return groupOrder || left.sourceIndex - right.sourceIndex
    })
    .map(({ item }) => item)
}

function FascicoloQuickPanel({ state, onClose }:{state:QuickPanelState; onClose:()=>void}) {
  const { item } = state
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [message, setMessage] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    const onDown = (event: Event) => {
      if (panelRef.current && event.target instanceof Node && !panelRef.current.contains(event.target)) onClose()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onDown)
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('mousedown', onDown) }
  }, [onClose])
  // Il pannello resta nel viewport anche vicino ai bordi.
  const viewportWidth = typeof window !== 'undefined' ? window.innerWidth : 1024
  const viewportHeight = typeof window !== 'undefined' ? window.innerHeight : 768
  const width = 300
  const maxPanelHeight = Math.min(560, Math.max(280, viewportHeight - 16))
  const position = {
    x: Math.max(8, Math.min(state.x, viewportWidth - width - 8)),
    y: Math.max(8, Math.min(state.y, viewportHeight - maxPanelHeight - 8)),
  }
  const registroPortaleHref = quickPanelRegistroPortaleHref(item)
  const pagoPaHref = quickPanelFascicoloActionHref(item, 'pagopa', 'nuovo')
  const depositoSelectionHref = quickPanelFascicoloActionHref(item, 'selezione_documenti', 'deposito')
  const notificationSelectionHref = quickPanelFascicoloActionHref(item, 'selezione_documenti', 'notifica')
  const generaProforma = async () => {
    setBusy(true); setMessage('Generazione proforma...')
    try {
      const response = await fetch(`/api/v1/ui/fascicoli/${encodeURIComponent(item.id)}/proforma/genera`, {
        method: 'POST', credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: '{}',
      })
      const payload = await response.json().catch(() => ({})) as { message?:string; messaggio?:string; ok?:boolean }
      setMessage(payload.message || payload.messaggio || (response.ok ? 'Proforma collegata al fascicolo.' : 'Generazione non riuscita.'))
    } catch { setMessage('Generazione non riuscita.') } finally { setBusy(false) }
  }
  const caricaRicevuta = async (file: File) => {
    setBusy(true); setMessage('Verifica ricevuta telematica...')
    try {
      const form = new FormData()
      form.append('ricevuta', file)
      const response = await fetch(`/fascicoli/${encodeURIComponent(item.id)}/ricevuta-pagamento`, {
        method: 'POST', credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: form,
      })
      const payload = await response.json().catch(() => ({})) as { message?:string; ok?:boolean }
      setMessage(payload.message || 'Caricamento non riuscito.')
    } catch { setMessage('Caricamento non riuscito.') } finally { setBusy(false) }
  }
  const copiaRiferimento = async () => {
    try {
      await navigator.clipboard.writeText(`${item.ref} — ${item.client}`)
      setMessage('Riferimento copiato negli appunti.')
    } catch { setMessage('Copia non disponibile in questo browser.') }
  }
  return (
    <div className="iu-fas-quick-panel" ref={panelRef} role="menu" aria-label={`Pannello rapido ${item.ref}`} data-iusentra-quick-panel style={{ left: position.x, top: position.y, maxHeight: maxPanelHeight }}>
      <header>
        <strong>{item.ref}</strong>
        <span>{item.client}</span>
      </header>
      <a role="menuitem" href={item.href}><Eye size={15}/> Apri fascicolo</a>
      <a role="menuitem" href={registroPortaleHref}><Landmark size={15}/> Registro su portale servizi</a>
      <a role="menuitem" href={`/strumenti-legali/?tool=contributo_unificato&id_fascicolo=${encodeURIComponent(item.id)}`}><Calculator size={15}/> Calcola contributo unificato</a>
      <a role="menuitem" href={pagoPaHref}><Euro size={15}/> Paga contributo su pagoPA</a>
      <button role="menuitem" type="button" disabled={busy} onClick={() => fileRef.current?.click()}><FileCheck2 size={15}/> Carica ricevuta pagamento (RT)</button>
      <input ref={fileRef} type="file" accept=".xml,.p7m" hidden onChange={(event) => { const file = event.target.files?.[0]; if (file) caricaRicevuta(file); event.target.value = '' }}/>
      <button role="menuitem" type="button" disabled={busy} onClick={generaProforma}><Euro size={15}/> Genera fattura proforma</button>
      <a role="menuitem" href={depositoSelectionHref}><UploadCloud size={15}/> Deposito telematico</a>
      <a role="menuitem" href={notificationSelectionHref}><Send size={15}/> Notifica in proprio</a>
      <a role="menuitem" href={`/email/?id_fascicolo=${encodeURIComponent(item.id)}&cartella=TUTTE`}><Mail size={15}/> PEC del fascicolo</a>
      <button role="menuitem" type="button" onClick={copiaRiferimento}><Copy size={15}/> Copia riferimento</button>
      {message ? <p className="iu-fas-quick-panel__msg" role="status">{message}</p> : null}
      <footer>Il pagamento e il download della ricevuta avvengono sul portale ufficiale autenticato; qui la RT viene verificata e archiviata.</footer>
    </div>
  )
}

function FascicoliTableColumnsControl({ visibleColumns, rowDensity, onColumnsChange, onRowDensityChange }:{visibleColumns:FascicoliTableColumnKey[]; rowDensity:FascicoliRowDensity; onColumnsChange:(columns:FascicoliTableColumnKey[])=>void; onRowDensityChange:(density:FascicoliRowDensity)=>void}) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const selected = useMemo(() => new Set(visibleColumns), [visibleColumns])

  useEffect(() => {
    if (!open) return
    const closeOnOutside = (event: globalThis.MouseEvent) => {
      if (rootRef.current?.querySelector('[data-managed-existing-window="true"]')) return
      if (rootRef.current && event.target instanceof Node && !rootRef.current.contains(event.target)) setOpen(false)
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      if (rootRef.current?.querySelector('[data-managed-existing-window="true"]')) return
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', closeOnOutside)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      document.removeEventListener('mousedown', closeOnOutside)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [open])

  const applySelection = (columns: FascicoliTableColumnKey[]) => {
    const requested = new Set<FascicoliTableColumnKey>(['ref', 'title', ...columns])
    onColumnsChange(fascicoliTableColumns.filter((column) => requested.has(column.key)).map((column) => column.key))
  }
  const toggleColumn = (key: FascicoliTableColumnKey) => {
    const next = new Set(selected)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    applySelection(Array.from(next))
  }

  return (
    <div className="iu-fas-table-options">
      <div className="iu-fas-column-picker" ref={rootRef}>
        <button type="button" className="iu-fas-column-button" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen((current) => !current)}>
          <TableProperties size={15}/>
          <span>Colonne</span>
          <strong>{visibleColumns.length}</strong>
          <ChevronDown size={14}/>
        </button>
        {open ? (
          <>
          <div className="iu-fas-column-backdrop" aria-hidden="true" onClick={() => setOpen(false)}/>
          <section className="iu-fas-column-panel" role="dialog" aria-modal="true" aria-label="Scegli colonne della tabella">
            <header>
              <div>
                <strong>Colonne della tabella</strong>
                <span>{visibleColumns.length} di {fascicoliTableColumns.length} visibili</span>
              </div>
              <button type="button" onClick={() => setOpen(false)} aria-label="Chiudi scelta colonne"><X size={16}/></button>
            </header>
            <div className="iu-fas-column-presets" aria-label="Composizioni rapide">
              {fascicoliTableColumnPresets.map((preset) => (
                <button type="button" onClick={() => applySelection(preset.columns)} key={preset.label}>{preset.label}</button>
              ))}
            </div>
            <div className="iu-fas-column-groups">
              {fascicoliTableColumnGroups.map((group) => (
                <fieldset key={group}>
                  <legend>{group}</legend>
                  {fascicoliTableColumns.filter((column) => column.group === group).map((column) => (
                    <label key={column.key}>
                      <input type="checkbox" checked={selected.has(column.key)} disabled={column.required} onChange={() => toggleColumn(column.key)}/>
                      <span>{column.label}</span>
                    </label>
                  ))}
                </fieldset>
              ))}
            </div>
          </section>
          </>
        ) : null}
      </div>
      <label className="iu-fas-density-select">
        <span>Righe</span>
        <select value={rowDensity} onChange={(event) => onRowDensityChange(event.currentTarget.value as FascicoliRowDensity)}>
          <option value="compatta">Compatte</option>
          <option value="adattiva">Adattive</option>
        </select>
      </label>
    </div>
  )
}

function FascicoliTable({ items, selected, onToggle, onToggleAll, archive = false, filtered = false, onDeleted, onError, pagination, pageSize, onPageSizeChange, onPageChange, pendingPage = null, view = 'operativa', displayMode = 'tabella', groupBy = 'nessuno', visibleColumns = defaultFascicoliTableColumns, rowDensity = 'compatta', viewToggle, onPaymentSaved, onStatusSaved }:{items:FascicoloRow[]; selected:Set<string>; onToggle:(id:string)=>void; onToggleAll:()=>void; archive?:boolean; filtered?:boolean; onDeleted?:(id:string, message?:string)=>void; onError?:(message:string)=>void; pagination?:FascicoliPagination; pageSize?:number; onPageSizeChange?:(value:number)=>void; onPageChange?:(value:number)=>void; pendingPage?:number | null; view?:ListView; displayMode?:FascicoliDisplayMode; groupBy?:FascicoliGroupMode; visibleColumns?:FascicoliTableColumnKey[]; rowDensity?:FascicoliRowDensity; viewToggle?:ReactNode; onPaymentSaved?:(id:string, paymentSummary:FascicoloRow['paymentSummary'], message?:string)=>void; onStatusSaved?:(id:string, status:FascicoloRow['status'], tone:FascicoloRow['tone'], message?:string)=>void}) {
  const stageRef = useRef<HTMLDivElement>(null)
  const [expanded, setExpanded] = useState(false)
  const economic = view === 'economica' && !archive
  const displayItems = useMemo(() => orderFascicoliByGroup(items, groupBy), [groupBy, items])
  const allSelected = displayItems.length > 0 && displayItems.every((item) => selected.has(item.id))
  const total = pagination?.total ?? items.length
  const totalLabel = total === 1 ? (filtered ? 'fascicolo filtrato' : 'fascicolo') : (filtered ? 'fascicoli filtrati' : 'fascicoli')
  const handleError = onError || (() => {})
  const [expandedEconomicId, setExpandedEconomicId] = useState<string | null>(null)
  const [quickPanel, setQuickPanel] = useState<QuickPanelState | null>(null)
  useEffect(() => {
    const syncFullscreenState = () => setExpanded(document.fullscreenElement === stageRef.current)
    document.addEventListener('fullscreenchange', syncFullscreenState)
    return () => document.removeEventListener('fullscreenchange', syncFullscreenState)
  }, [])
  useEffect(() => {
    document.body.classList.toggle('iu-fascicoli-table-expanded', expanded)
    return () => document.body.classList.remove('iu-fascicoli-table-expanded')
  }, [expanded])
  const toggleExpanded = async () => {
    if (expanded) {
      setExpanded(false)
      if (document.fullscreenElement === stageRef.current) void document.exitFullscreen().catch(() => {})
      return
    }
    // Applica subito la superficie estesa: alcuni browser espongono requestFullscreen
    // ma non ne risolvono la Promise quando la richiesta viene negata.
    setExpanded(true)
    if (stageRef.current?.requestFullscreen) {
      void stageRef.current.requestFullscreen().catch(() => {})
    }
  }
  const statusCell = (item: FascicoloRow) => (
    !archive && onStatusSaved
      ? <StatusEditCell item={item} onSaved={onStatusSaved} onError={handleError}/>
      : <Badge tone={item.tone}>{formatFascicoloStatus(item.status)}</Badge>
  )
  const activeColumns = useMemo(() => {
    const selectedColumns = new Set<FascicoliTableColumnKey>(['ref', 'title', ...visibleColumns])
    return fascicoliTableColumns.filter((column) => selectedColumns.has(column.key))
  }, [visibleColumns])
  const activeColumnKeys = useMemo(() => new Set(activeColumns.map((column) => column.key)), [activeColumns])
  const textCell = (value: string | number | null | undefined) => {
    const label = String(value ?? '').trim() || 'n.d.'
    return <span className="iu-fas-table-value" title={label}>{label}</span>
  }
  const renderOperationalCell = (item: FascicoloRow, column: FascicoliTableColumnDefinition) => {
    let content: ReactNode
    switch (column.key) {
      case 'ref':
        content = <><strong>{item.ref}</strong>{!activeColumnKeys.has('internal_ref') && item.internalRef ? <span>{item.internalRef}</span> : null}</>
        break
      case 'internal_ref': content = textCell(item.internalRef); break
      case 'title':
        content = (
          <>
            <div className="iu-fas-title-line"><a href={item.href}>{item.title}</a></div>
            <span>{item.subtitle || item.court}</span>
            <RowActions item={item} archive={archive} onDeleted={onDeleted} onError={onError} className="iu-fas-title-actions"/>
            <DuplicatePracticeBadge item={item}/>
            <MissingRgBadge item={item}/>
            {item.relataStatusLabel ? (
              <a className={`iu-fas-relata-list-link iu-fas-relata-list-link--${item.relataTone}`} href={relataListHref(item)}>
                <FileSignature size={14}/><span>Relata notifica</span><strong>{item.relataStatusLabel}</strong>
              </a>
            ) : null}
          </>
        )
        break
      case 'object': content = textCell(item.object); break
      case 'type': content = <Badge tone="neutral">{formatFascicoloType(item.type)}</Badge>; break
      case 'client': content = textCell(item.client); break
      case 'court': content = textCell(item.court); break
      case 'procedure_type': content = textCell(item.procedureType); break
      case 'register': content = textCell(item.register); break
      case 'section': content = textCell(item.section); break
      case 'section_role': content = textCell(item.sectionRole); break
      case 'judge': content = textCell(item.judge); break
      case 'opposing_lawyer': content = textCell(item.opposingLawyer); break
      case 'holder': content = textCell(item.holder); break
      case 'responsible': content = textCell(item.responsible); break
      case 'counterparty': content = textCell(item.counterparty); break
      case 'claimant': content = textCell(item.claimant); break
      case 'clerk': content = textCell(item.clerk); break
      case 'ctu': content = textCell(item.ctu); break
      case 'ctp': content = textCell(item.ctp); break
      case 'notes': content = textCell(item.notes); break
      case 'operational_status': content = textCell(item.operationalStatus); break
      case 'custom_1': content = textCell(item.customText1); break
      case 'custom_2': content = textCell(item.customText2); break
      case 'group': content = textCell(item.groupName); break
      case 'case_value': content = textCell(item.caseValue > 0 ? formatCurrency(item.caseValue) : 'n.d.'); break
      case 'rg': content = item.rgMissing ? <MissingRgBadge item={item} compact/> : textCell(item.rg); break
      case 'rg_number': content = textCell(item.rgNumber || 'n.d.'); break
      case 'rg_year': content = textCell(item.rgYear || 'n.d.'); break
      case 'next_deadline': content = archive ? <span>{item.archive?.outcome || 'n.d.'}<small>{item.archive?.archivedAt || ''}</small></span> : textCell(nextDeadlineCellLabel(item)); break
      case 'status': content = statusCell(item); break
      case 'documents': content = <span className="iu-fas-doc-count">{item.documents}</span>; break
      case 'unread_communications': content = textCell(item.unreadCommunications); break
      case 'alerts': content = textCell(item.alerts); break
      case 'opened_at': content = textCell(formatDateIt(item.openedAt, 'n.d.')); break
      case 'closed_at': content = textCell(formatDateIt(item.closedAt || item.archive?.archivedAt, 'n.d.')); break
      case 'updated_at': content = textCell(formatDateTimeIt(item.updatedAt, 'n.d.')); break
      default: content = textCell('n.d.')
    }
    return <td className={`iu-fas-col iu-fas-col--${column.key} ${column.key === 'title' ? 'iu-fas-title-cell' : ''}`} key={column.key}>{content}</td>
  }
  const currentPage = pagination?.page ?? 1
  const totalPages = pagination?.pages ?? (items.length ? 1 : 0)
  const tableColumnCount = economic ? 6 : activeColumns.length + 1
  const pageBusy = Boolean(pendingPage && pendingPage !== currentPage)
  const pageNumbers = (() => {
    const last = Math.max(1, totalPages)
    const values = new Set<number>([1, currentPage - 1, currentPage, currentPage + 1, last])
    return Array.from(values).filter((value) => value >= 1 && value <= last).sort((a, b) => a - b)
  })()
  const pageSizeControl = onPageSizeChange ? (
    <label className="iu-fas-page-size">
      <span>Per pagina</span>
      <select value={pageSize || pagination?.pageSize || 5} onChange={(event) => onPageSizeChange(Number(event.target.value))}>
        {pageSize && ![5, 10, 25, 50].includes(pageSize) ? <option value={pageSize}>{pageSize}</option> : null}
        <option value={5}>5</option>
        <option value={10}>10</option>
        <option value={25}>25</option>
        <option value={50}>50</option>
      </select>
    </label>
  ) : null
  const paginationControls = onPageChange && pagination ? (
    <>
      <button type="button" onClick={() => onPageChange(1)} disabled={currentPage <= 1 || pageBusy}>Prima</button>
      <button type="button" onClick={() => onPageChange(currentPage - 1)} disabled={currentPage <= 1 || pageBusy}>Precedente</button>
      <span>Pagina {currentPage} di {Math.max(1, totalPages)} - {total} {totalLabel}</span>
      {pageBusy ? <span className="iu-fas-page-loading" role="status">Caricamento pagina {pendingPage}...</span> : null}
      <div className="iu-fas-page-jump" aria-label="Vai a pagina">
        {pageNumbers.map((value, index) => (
          <button
            type="button"
            className={value === currentPage ? 'is-current' : ''}
            onClick={() => onPageChange(value)}
            disabled={value === currentPage || pageBusy}
            aria-current={value === currentPage ? 'page' : undefined}
            key={value}
          >
            {index > 0 && value - pageNumbers[index - 1] > 1 ? `... ${value}` : value}
          </button>
        ))}
      </div>
      <button type="button" onClick={() => onPageChange(currentPage + 1)} disabled={totalPages === 0 || currentPage >= totalPages || pageBusy}>Successiva</button>
      <button type="button" onClick={() => onPageChange(Math.max(1, totalPages))} disabled={totalPages === 0 || currentPage >= totalPages || pageBusy}>Ultima</button>
    </>
  ) : null
  return (
    <div id="elenco-fascicoli" ref={stageRef} className={`iu-fas-table-stage ${expanded ? 'is-expanded' : ''}`}>
    <IusentraDataSurface
      title={`${total} ${totalLabel}`}
      subtitle={archive
        ? 'Archivio pratiche chiuse'
        : economic
          ? 'Elenco unico dello studio — vista economica (contributo, spese/esborsi, liquidazione, parcella)'
          : 'Elenco unico dello studio — vista operativa'}
      toolbar={(
        <div className="iu-fas-table-toolbar">
          <div className="iu-fas-table-toolbar__top">
            <button
              type="button"
              className="iu-fas-table-expand"
              onClick={() => void toggleExpanded()}
              aria-label={expanded ? 'Riduci elenco fascicoli' : 'Apri elenco fascicoli a tutto schermo'}
              title={expanded ? 'Riduci' : 'Tutto schermo'}
            >
              {expanded ? <Minimize2 size={16}/> : <Maximize2 size={16}/>}
              <span>{expanded ? 'Riduci' : 'Tutto schermo'}</span>
            </button>
          </div>
          {viewToggle}
          {pageSizeControl}
        </div>
      )}
      footer={paginationControls}
      fill
      className="iu-fas-table-card"
      ariaLabel={archive ? 'Archivio fascicoli' : 'Elenco fascicoli'}
      empty={!items.length ? <p className="iu-empty">Nessun fascicolo corrisponde ai filtri impostati.</p> : null}
    >
      <SyncedTopScrollbar className={`iu-fas-table-wrap ${economic ? 'iu-fas-table-wrap--economic' : 'iu-fas-table-wrap--operational'} iusentra-data-surface__scroll ${displayMode !== 'tabella' ? 'iu-fas-table-wrap--hidden' : ''}`}>
        <table className={economic ? 'iu-fas-table iu-fas-table--economic' : `iu-fas-table iu-fas-table--operational iu-fas-table--density-${rowDensity}`}>
          <thead>
            <tr>
              <th><input type="checkbox" checked={allSelected} onChange={onToggleAll} aria-label="Seleziona tutti i fascicoli visibili"/></th>
              {economic ? (
                <>
                  <th>Rif.</th>
                  <th>Cliente</th>
                  <th>Prossima scad.</th>
                  <th>Stato</th>
                  <th>Controllo economico</th>
                </>
              ) : activeColumns.map((column) => (
                <th className={`iu-fas-col iu-fas-col--${column.key}`} key={column.key}>{column.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {displayItems.map((item, itemIndex) => {
              const economicEditorOpen = economic && expandedEconomicId === item.id
              const economicEditorId = `economic-editor-${item.id.replace(/[^a-zA-Z0-9_-]/g, '-')}`
              const startsGroup = groupBy !== 'nessuno' && (itemIndex === 0 || fascicoloGroupLabel(displayItems[itemIndex - 1], groupBy) !== fascicoloGroupLabel(item, groupBy))
              return (
                <Fragment key={item.id}>
                  {startsGroup ? (
                    <tr className="iu-fas-table-group-row">
                      <td colSpan={tableColumnCount}>{fascicoloGroupLabel(item, groupBy)}</td>
                    </tr>
                  ) : null}
                  <tr
                    className={[economicEditorOpen ? 'is-economic-open' : '', item.duplicateCount > 1 ? 'iu-fas-row--duplicate' : ''].filter(Boolean).join(' ') || undefined}
                    onContextMenu={(event) => { event.preventDefault(); setQuickPanel({ item, x: event.clientX, y: event.clientY }) }}
                  >
                    <td><input type="checkbox" checked={selected.has(item.id)} onChange={() => onToggle(item.id)} aria-label={`Seleziona ${item.ref}`}/></td>
                    {economic ? (
                      <>
                        <td><span className="iu-fas-economic-ref"><a href={item.href}><strong>{item.ref}</strong></a><span>{item.title}</span><MissingRgBadge item={item} compact/></span></td>
                        <td className="iu-fas-economic-client-cell">
                          <div className="iu-fas-economic-client">
                            <strong>{item.client}</strong>
                            <DuplicatePracticeBadge item={item}/>
                            <button
                              type="button"
                              className="iu-fas-economic-edit-toggle"
                              aria-expanded={economicEditorOpen}
                              aria-controls={economicEditorId}
                              onClick={() => setExpandedEconomicId(economicEditorOpen ? null : item.id)}
                            >
                              <Edit3 size={14}/>
                              <span>{economicEditorOpen ? 'Chiudi modifica' : 'Modifica controllo economico'}</span>
                            </button>
                          </div>
                        </td>
                        <td>{nextDeadlineCellLabel(item)}</td>
                        <td>{statusCell(item)}</td>
                        <td className="iu-fas-economic-matrix">
                          <div className="iu-fas-economic-summary-grid" aria-label={`Sintesi economica ${item.ref}`}>
                            {economicPaymentKinds.map((kind) => (
                              <EconomicPaymentSummary payment={item.paymentSummary.items[kind]} kind={kind} context={`${item.ref} · ${item.client}`} key={kind}/>
                            ))}
                          </div>
                        </td>
                      </>
                    ) : activeColumns.map((column) => renderOperationalCell(item, column))}
                  </tr>
                  {economic ? (
                    <tr className="iu-fas-economic-evidence-row">
                      <td aria-hidden="true"/>
                      <td colSpan={4}><div className="iu-fas-economic-evidence-actions"><ContoEconomicoPulsante fascicoloId={item.id} riferimento={item.ref} cliente={item.client}/>{hasEconomicEvidence(item) ? <EconomicEvidenceStrip row={item}/> : null}</div></td>
                      <td aria-hidden="true"/>
                    </tr>
                  ) : null}
                  {economicEditorOpen ? (
                    <tr className="iu-fas-economic-editor-row">
                      <td colSpan={6}>
                        <section className="iu-fas-economic-editor" id={economicEditorId} aria-label={`Modifica controllo economico ${item.ref}`}>
                          <header>
                            <div>
                              <strong>Modifica controllo economico</strong>
                              <span>{item.ref} - {item.client}</span>
                            </div>
                            <button type="button" onClick={() => setExpandedEconomicId(null)} aria-label={`Chiudi modifica economica ${item.ref}`}>
                              <ChevronUp size={15}/>
                              <span>Chiudi</span>
                            </button>
                          </header>
                          <EconomicEditorPanel row={item} onSaved={onPaymentSaved || (() => {})} onError={handleError}/>
                        </section>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </SyncedTopScrollbar>
      {displayMode !== 'tabella' ? (
        <div className={displayMode === 'schede' ? 'iu-fas-card-grid' : 'iu-fas-compact-list'}>
          {displayItems.map((item, itemIndex) => {
            const startsGroup = groupBy !== 'nessuno' && (itemIndex === 0 || fascicoloGroupLabel(displayItems[itemIndex - 1], groupBy) !== fascicoloGroupLabel(item, groupBy))
            return (
              <Fragment key={`${displayMode}-${item.id}`}>
                {startsGroup ? <h3 className="iu-fas-collection-group">{fascicoloGroupLabel(item, groupBy)}</h3> : null}
                <article className="iu-fas-collection-item" onContextMenu={(event) => { event.preventDefault(); setQuickPanel({ item, x: event.clientX, y: event.clientY }) }}>
                  <label className="iu-fas-collection-select"><input type="checkbox" checked={selected.has(item.id)} onChange={() => onToggle(item.id)} aria-label={`Seleziona ${item.ref}`}/></label>
                  <div className="iu-fas-collection-main">
                    <span>{item.ref}{item.internalRef && item.internalRef !== 'n.d.' ? ` · ${item.internalRef}` : ''}</span>
                    <a href={item.href}>{item.title}</a>
                    <small>{[item.client, item.court, item.rgMissing ? '' : item.rg].filter(Boolean).join(' · ')}</small>
                  </div>
                  <div className="iu-fas-collection-meta">
                    <Badge tone="neutral">{formatFascicoloType(item.type)}</Badge>
                    {statusCell(item)}
                    {economic ? <strong>{item.paymentSummary.statoLabel}</strong> : <span><CalendarDays size={14}/>{nextDeadlineCellLabel(item)}</span>}
                    <span><FileText size={14}/>{item.documents}</span>
                  </div>
                  <RowActions item={item} archive={archive} onDeleted={onDeleted} onError={onError} className="iu-fas-row-actions"/>
                  {economic ? (
                    <div className="iu-fas-collection-economic">
                      <div className="iu-fas-economic-summary-grid">
                        {economicPaymentKinds.map((kind) => (
                          <EconomicPaymentSummary payment={item.paymentSummary.items[kind]} kind={kind} context={`${item.ref} · ${item.client}`} key={kind}/>
                        ))}
                      </div>
                      <div className="iu-fas-economic-evidence-actions"><ContoEconomicoPulsante fascicoloId={item.id} riferimento={item.ref} cliente={item.client}/><EconomicEvidenceStrip row={item}/></div>
                      <button
                        type="button"
                        className="iu-fas-economic-edit-toggle"
                        aria-expanded={expandedEconomicId === item.id}
                        onClick={() => setExpandedEconomicId((current) => current === item.id ? null : item.id)}
                      >
                        {expandedEconomicId === item.id ? <ChevronUp size={14}/> : <PencilLine size={14}/>}
                        <span>{expandedEconomicId === item.id ? 'Chiudi controllo economico' : 'Modifica controllo economico'}</span>
                      </button>
                      {expandedEconomicId === item.id ? (
                        <section className="iu-fas-economic-editor" aria-label={`Modifica controllo economico ${item.ref}`}>
                          <EconomicEditorPanel row={item} onSaved={onPaymentSaved || (() => {})} onError={handleError}/>
                        </section>
                      ) : null}
                    </div>
                  ) : null}
                </article>
              </Fragment>
            )
          })}
        </div>
      ) : null}
      {viewToggle ? (
        // Su telefono l'intestazione della tabella è nascosta: vista economica/operativa,
        // raggruppamento e righe per pagina restano raggiungibili da questo menu (FAS-30).
        <details className="iu-fas-mobile-view-menu">
          <summary><SlidersHorizontal size={15} aria-hidden="true"/> Vista<ChevronDown size={15} className="iu-fas-mobile-view-menu__chevron" aria-hidden="true"/></summary>
          <div className="iu-fas-mobile-view-menu__body">{viewToggle}{pageSizeControl}</div>
        </details>
      ) : null}
      <div className="iu-fas-mobile-list">
        {displayItems.map((item) => <DossierMobileCard item={item} checked={selected.has(item.id)} onToggle={() => onToggle(item.id)} archive={archive} economic={economic} onDeleted={onDeleted} onError={onError} onPaymentSaved={onPaymentSaved} key={item.id}/>) }
      </div>
      {quickPanel ? <FascicoloQuickPanel state={quickPanel} onClose={() => setQuickPanel(null)}/> : null}
    </IusentraDataSurface>
    </div>
  )
}

function ListFilters({ data, query, setQuery, type, setType, status, setStatus, sort, setSort, advancedOpen, setAdvancedOpen, refresh, onSavePreferences, preferencesState, preferencesUpdatedAt }:{data:FascicoliPageData; query:string; setQuery:(value:string)=>void; type:FascicoloTipo; setType:(value:FascicoloTipo)=>void; status:FascicoloStato; setStatus:(value:FascicoloStato)=>void; sort:SortKey; setSort:(value:SortKey)=>void; advancedOpen:boolean; setAdvancedOpen:(value:boolean)=>void; refresh:()=>void; onSavePreferences:()=>void; preferencesState:'idle'|'dirty'|'saving'|'saved'|'error'; preferencesUpdatedAt:string}) {
  const saveLabel = preferencesState === 'saving' ? 'Salvataggio...' : preferencesState === 'saved' ? 'Vista salvata' : 'Salva vista'
  const saveTitle = preferencesUpdatedAt ? `Vista salvata per questo studio: ${formatDateTimeIt(preferencesUpdatedAt)}` : 'Salva questi filtri come vista predefinita dello studio'
  return (
    <IusentraFiltersBar className="iu-fas-toolbar">
      <label className="iu-fas-search">
        <Search size={17}/>
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Cerca numero, anno, RG, cliente, titolo..."/>
      </label>
      <label className="iu-fas-filter-field iu-fas-filter-field--type">
        <span>Tipo</span>
        <select value={type} onChange={(event) => setType(event.target.value as FascicoloTipo)}>
          {data.facets.types.map((facet) => <option value={facet.value} key={facet.value}>{facet.label} ({facet.count})</option>)}
        </select>
      </label>
      <label className="iu-fas-filter-field iu-fas-filter-field--status">
        <span>Stato</span>
        <select value={status} onChange={(event) => setStatus(event.target.value as FascicoloStato)}>
          {data.facets.statuses.map((facet) => <option value={facet.value} key={facet.value}>{facet.label} ({facet.count})</option>)}
        </select>
      </label>
      <label className="iu-fas-filter-field iu-fas-filter-field--sort">
        <span>Ordine</span>
        <select value={sort} onChange={(event) => setSort(event.target.value as SortKey)}>{(Object.keys(sortLabels) as SortKey[]).map((item) => <option value={item} key={item}>{sortLabels[item]}</option>)}</select>
      </label>
      <button className="iu-fas-filter-btn" type="button" onClick={() => setAdvancedOpen(!advancedOpen)} aria-expanded={advancedOpen} aria-label="Filtri avanzati" title="Filtri avanzati"><Filter size={16}/><span className="iu-fas-toolbar-btn-label">Filtri</span></button>
      <button className={`iu-fas-filter-save iu-fas-filter-save--${preferencesState}`} type="button" onClick={onSavePreferences} disabled={preferencesState === 'saving'} aria-label={saveLabel} title={saveTitle}>
        {preferencesState === 'saving' ? <RefreshCw size={16}/> : <Save size={16}/>}
        <span className="iu-fas-toolbar-btn-label">{saveLabel}</span>
      </button>
      <button className="iu-fas-icon-btn" type="button" onClick={refresh} aria-label="Aggiorna fascicoli"><RefreshCw size={17}/></button>
    </IusentraFiltersBar>
  )
}

function InsightPanel({ data, visible }:{data:FascicoliPageData; visible:FascicoloRow[]}) {
  const urgent = visible.filter((item) => item.alerts > 0 || item.unreadCommunications > 0).slice(0, 4)
  const withoutDeadline = visible.filter((item) => item.status !== 'archiviato' && !item.nextDeadlineIso && item.nextDeadline === 'n.d.').length
  const deadlineCopy = deadlineUrgencyCopy(data.summary)
  return (
    <IusentraSupportRail className="iu-fas-insights">
      <IusentraPanelCard title="Cabina fascicoli" subtitle="Priorità dello studio" icon={Gauge}>
        <div className="iu-fas-briefing">
          <article>
            <span>Da governare ora</span>
            <strong>{deadlineCopy.overdue ? countIt(deadlineCopy.overdue, 'scadenza scaduta', 'scadenze scadute') : countIt(data.summary.deadlines30, 'scadenza nei prossimi 30 giorni', 'scadenze nei prossimi 30 giorni')}</strong>
            <small>{deadlineCopy.urgent ? `${countIt(deadlineCopy.urgent, 'scadenza urgente', 'scadenze urgenti')}: ${deadlineCopy.note}.` : 'Nessuna scadenza urgente aperta.'}</small>
          </article>
          <article>
            <span>Qualità archivio</span>
            <strong>{countIt(data.summary.toArchive, 'fascicolo da chiudere o archiviare', 'fascicoli da chiudere o archiviare')}</strong>
            <small>{countIt(data.summary.archived, 'fascicolo già archiviato', 'fascicoli già archiviati')}. {withoutDeadline} {withoutDeadline === 1 ? 'pratica attiva' : 'pratiche attive'} senza prossima scadenza visibile.</small>
          </article>
          {data.summary.duplicatePractices ? (
            <article>
              <span>Doppioni da verificare</span>
              <strong>{countIt(data.summary.duplicatePractices, 'gruppo stesso cliente/RG', 'gruppi stesso cliente/RG')}</strong>
              <small>Controlla prima di usare importi, scadenze o documenti come fonte operativa.</small>
            </article>
          ) : null}
          {data.summary.missingRg ? (
            <article>
              <span>Ruoli da completare</span>
              <strong>{data.summary.missingRg} {data.summary.missingRg === 1 ? 'fascicolo' : 'fascicoli'} senza RG</strong>
              <small>Acquisire il numero di ruolo dal portale o dai provvedimenti prima di deposito e notifiche.</small>
            </article>
          ) : null}
        </div>
      </IusentraPanelCard>
      <IusentraPanelCard title="Alert operativi" icon={Bell} badge={urgent.length} tone="warning">
        {urgent.length ? (
          <div className="iu-fas-alerts">
            {urgent.map((item) => (
              <a href={item.href} key={item.id}>
                <Badge tone={item.alerts ? 'warning' : 'primary'}>{item.alerts ? 'Controllo' : 'Comunicazione'}</Badge>
                <strong>{item.ref} - {item.client}</strong>
                <span>{item.alerts ? `${item.alerts} ${item.alerts === 1 ? 'elemento' : 'elementi'} da verificare` : `${item.unreadCommunications} ${item.unreadCommunications === 1 ? 'comunicazione non letta' : 'comunicazioni non lette'}`}</span>
              </a>
            ))}
          </div>
        ) : <p className="iu-empty">Nessun alert sui fascicoli visibili.</p>}
      </IusentraPanelCard>
      <IusentraPanelCard title="Azioni rapide" icon={Sparkles} tone="gold">
        <div className="iu-fas-quick-actions">
          <a href="/fascicoli/nuovo"><FolderPlus size={15}/> Nuovo fascicolo</a>
          <a href="/scadenziario/nuova"><CalendarDays size={15}/> Nuova scadenza</a>
          <a href="/redazione-atti"><FileCheck2 size={15}/> Redazione atti</a>
          <a href="/fascicoli/archivio"><Archive size={15}/> Archivio</a>
        </div>
      </IusentraPanelCard>
    </IusentraSupportRail>
  )
}

function FascicoliListPage() {
  const [data, setData] = useState<FascicoliPageData>(emptyFascicoliPage)
  const [loading, setLoading] = useState(true)
  const [listLoadError, setListLoadError] = useState('')
  useBusyActivity(loading, 'Caricamento dei fascicoli…')
  const [query, setQuery] = useState(() => initialUrlParam('q'))
  const [debouncedQuery, setDebouncedQuery] = useState(() => initialUrlParam('q'))
  const [type, setType] = useState<FascicoloTipo>(initialTypeFilter)
  const [status, setStatus] = useState<FascicoloStato>(initialStatusFilter)
  const [sort, setSort] = useState<SortKey>(initialSortFilter)
  const [secondarySort, setSecondarySort] = useState<SortKey | ''>(() => {
    const value = initialUrlParam('secondary_sort')
    return value in sortLabels ? value as SortKey : ''
  })
  const [court, setCourt] = useState(() => initialUrlParam('court'))
  const [identity, setIdentity] = useState(() => ({
    client: initialUrlParam('client'), rg: initialUrlParam('rg'),
  }))
  const [debouncedCourt, setDebouncedCourt] = useState(() => initialUrlParam('court'))
  const [fieldFilters, setFieldFilters] = useState<FascicoliFieldFilters>(initialFieldFilters)
  const [debouncedFieldFilters, setDebouncedFieldFilters] = useState<FascicoliFieldFilters>(initialFieldFilters)
  const [filterSection, setFilterSection] = useState<PracticeFilterSection>('pratica')
  const [alertsOnly, setAlertsOnly] = useState(() => initialUrlBool('alerts_only', 'alertsOnly'))
  const [communicationsOnly, setCommunicationsOnly] = useState(() => initialUrlBool('communications_only'))
  const [paymentsOnly, setPaymentsOnly] = useState(() => initialUrlBool('payments_only', 'paymentsOnly'))
  const [missingRgOnly, setMissingRgOnly] = useState(() => initialUrlBool('missing_rg_only', 'missingRgOnly'))
  const [duplicatesOnly, setDuplicatesOnly] = useState(() => initialUrlBool('duplicates_only', 'duplicatesOnly'))
  const [view, setView] = useState<ListView>(initialListView)
  const [resolvedView, setResolvedView] = useState<ListView>(initialListView)
  const [displayMode, setDisplayMode] = useState<FascicoliDisplayMode>(initialDisplayMode)
  const [groupBy, setGroupBy] = useState<FascicoliGroupMode>(initialGroupMode)
  const [visibleColumns, setVisibleColumns] = useState<FascicoliTableColumnKey[]>(() => [...defaultFascicoliTableColumns])
  const [rowDensity, setRowDensity] = useState<FascicoliRowDensity>('compatta')
  const [cuFilter, setCuFilter] = useState<FascicoloPaymentFilter>(() => initialPaymentFilter('cu'))
  const [liquidazioneFilter, setLiquidazioneFilter] = useState<FascicoloPaymentFilter>(() => initialPaymentFilter('liquidazione'))
  const [parcellaFilter, setParcellaFilter] = useState<FascicoloPaymentFilter>(() => initialPaymentFilter('parcella'))
  const [advancedOpen, setAdvancedOpen] = useState(() => Boolean(identity.client || identity.rg || communicationsOnly || alertsOnly || paymentsOnly || missingRgOnly || duplicatesOnly || cuFilter !== 'tutti' || liquidazioneFilter !== 'tutti' || parcellaFilter !== 'tutti'))
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [toast, setToast] = useState<{ tone: 'success' | 'warning' | 'danger'; message: string } | null>(null)
  const [bulkConfirmMessage, setBulkConfirmMessage] = useState('')
  const [page, setPage] = useState(() => initialListNumber(initialUrlParam('page'), 1, 100000))
  const [pageSize, setPageSize] = useState(() => initialListNumber(
    initialUrlParam('page_size', initialUrlParam('pageSize')), 25, 100,
  ))
  const [pendingPage, setPendingPage] = useState<number | null>(null)
  const pageCacheRef = useRef<Map<string, FascicoliPageData>>(new Map())
  const pageCacheGenerationRef = useRef(0)
  const resolvedListKeyRef = useRef('')
  const pageRequestsRef = useRef<Map<string, Promise<FascicoliPageData>>>(new Map())
  const economicPresidioRunRef = useRef('')
  const explicitListPreferenceParamsRef = useRef(hasExplicitListPreferenceParams())
  const savedFilterPreferencesSignatureRef = useRef('')
  const [preferencesReady, setPreferencesReady] = useState(() => explicitListPreferenceParamsRef.current)
  const [filterPreferencesState, setFilterPreferencesState] = useState<'idle'|'dirty'|'saving'|'saved'|'error'>('idle')
  const [filterPreferencesUpdatedAt, setFilterPreferencesUpdatedAt] = useState('')

  const listParams = (overrides: Partial<FascicoliPageParams> = {}): FascicoliPageParams => ({
    page,
    pageSize,
    q: debouncedQuery,
    ...identity,
    type,
    status,
    court: debouncedCourt,
    sort,
    secondarySort,
    groupBy,
    view,
    fieldFilters: debouncedFieldFilters,
    alertsOnly,
    communicationsOnly,
    paymentsOnly,
    missingRgOnly,
    duplicatesOnly,
    cu: cuFilter,
    liquidazione: liquidazioneFilter,
    parcella: parcellaFilter,
    ...overrides,
  })

  const currentFilterPreferences = useMemo<FascicoliFilterPreferences>(() => ({
    type,
    status,
    sort,
    secondarySort,
    view,
    displayMode,
    groupBy,
    visibleColumns,
    rowDensity,
    court: court.trim(),
    fieldFilters,
    alertsOnly,
    communicationsOnly,
    paymentsOnly,
    missingRgOnly,
    duplicatesOnly,
    cu: cuFilter,
    liquidazione: liquidazioneFilter,
    parcella: parcellaFilter,
    pageSize,
  }), [alertsOnly, communicationsOnly, court, cuFilter, displayMode, duplicatesOnly, fieldFilters, groupBy, liquidazioneFilter, missingRgOnly, pageSize, parcellaFilter, paymentsOnly, rowDensity, secondarySort, sort, status, type, view, visibleColumns])

  const currentFilterPreferencesSignature = useMemo(
    () => filterPreferencesSignature(currentFilterPreferences),
    [currentFilterPreferences],
  )

  const requestFascicoliPage = (params: FascicoliPageParams, options: { force?: boolean } = {}) => {
    const key = fascicoliListCacheKey(params)
    if (!options.force) {
      const cached = pageCacheRef.current.get(key)
      if (cached) return Promise.resolve(cached)
      const running = pageRequestsRef.current.get(key)
      if (running) return running
    }
    const generation = pageCacheGenerationRef.current
    const request = getFascicoliPage({ ...params, compact: params.view === 'operativa' }).then((payload) => {
      if (generation === pageCacheGenerationRef.current) pageCacheRef.current.set(key, payload)
      return payload
    }).finally(() => {
      if (pageRequestsRef.current.get(key) === request) pageRequestsRef.current.delete(key)
    })
    pageRequestsRef.current.set(key, request)
    return request
  }

  const invalidateListCache = () => {
    pageCacheGenerationRef.current += 1
    pageCacheRef.current.clear()
    pageRequestsRef.current.clear()
  }

  const latestListKeyRef = useRef('')
  latestListKeyRef.current = fascicoliListCacheKey(listParams())

  const refresh = (live = false) => {
    if (document.querySelector('[data-fascicoli-economic-draft="true"]')) {
      setToast({ tone: 'warning', message: 'Aggiornamento in attesa: conserva o termina le modifiche economiche aperte.' })
      return Promise.resolve(false)
    }
    invalidateListCache()
    const params = listParams()
    const requestKey = fascicoliListCacheKey(params)
    setPendingPage(params.page || page)
    setLoading(!live)
    setListLoadError('')
    return requestFascicoliPage(params, { force: true })
      .then((payload) => {
        if (latestListKeyRef.current !== requestKey) return false
        resolvedListKeyRef.current = requestKey
        setResolvedView(params.view === 'economica' ? 'economica' : 'operativa')
        setData(payload)
        setPendingPage(null)
        setToast((current) => current?.message.startsWith('Aggiornamento in attesa:') ? null : current)
        return true
      })
      .catch((error: unknown) => {
        if (latestListKeyRef.current !== requestKey) return false
        setPendingPage(null)
        setListLoadError(error instanceof Error ? error.message : 'Elenco non caricato. Riprova.')
        return false
      })
      .finally(() => { if (latestListKeyRef.current === requestKey) setLoading(false) })
  }

  useOperationalRefresh(['fascicoli'], () => refresh(true), {
    pacing: { minLiveIntervalMs: 10000, pauseWhenHidden: true },
  })

  useEffect(() => {
    if (explicitListPreferenceParamsRef.current) return
    let active = true
    getFascicoliFilterPreferences()
      .then((result) => {
        if (!active) return
        const preferences = result.preferences
        if (result.configured) {
          setPage(1)
          setType(preferences.type)
          setStatus(preferences.status)
          setSort(toSavedSortKey(String(preferences.sort)))
          setSecondarySort(preferences.secondarySort ? toSavedSortKey(String(preferences.secondarySort)) : '')
          setView(toSavedListView(String(preferences.view)))
          setDisplayMode(preferences.displayMode)
          setGroupBy(preferences.groupBy)
          setVisibleColumns(preferences.visibleColumns)
          setRowDensity(preferences.rowDensity)
          setCourt(preferences.court)
          setDebouncedCourt(preferences.court.trim())
          setFieldFilters(preferences.fieldFilters)
          setDebouncedFieldFilters(preferences.fieldFilters)
          setAlertsOnly(preferences.alertsOnly)
          setCommunicationsOnly(preferences.communicationsOnly)
          setPaymentsOnly(preferences.paymentsOnly)
          setMissingRgOnly(preferences.missingRgOnly)
          setDuplicatesOnly(preferences.duplicatesOnly)
          setCuFilter(toSavedPaymentFilter(String(preferences.cu)))
          setLiquidazioneFilter(toSavedPaymentFilter(String(preferences.liquidazione)))
          setParcellaFilter(toSavedPaymentFilter(String(preferences.parcella)))
          setPageSize(preferences.pageSize)
          setAdvancedOpen(Boolean(
            preferences.court.trim()
            || Object.values(preferences.fieldFilters).some((value) => value.trim())
            || preferences.alertsOnly
            || preferences.communicationsOnly
            || preferences.paymentsOnly
            || preferences.missingRgOnly
            || preferences.duplicatesOnly
            || preferences.cu !== 'tutti'
            || preferences.liquidazione !== 'tutti'
            || preferences.parcella !== 'tutti',
          ))
          savedFilterPreferencesSignatureRef.current = filterPreferencesSignature(preferences)
          setFilterPreferencesState('saved')
          setFilterPreferencesUpdatedAt(result.updatedAt)
        }
      })
      .catch(() => {
        if (active) setFilterPreferencesState('error')
      })
      .finally(() => {
        if (active) setPreferencesReady(true)
      })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const nextQuery = query.trim()
      const nextCourt = court.trim()
      const normalized = Object.fromEntries(
        Object.entries(fieldFilters).map(([key, value]) => [key, value.trim()]).filter(([, value]) => value),
      ) as FascicoliFieldFilters
      const sameFields = Object.keys(debouncedFieldFilters).length === Object.keys(normalized).length
        && Object.entries(debouncedFieldFilters).every(([key, value]) => normalized[key as FascicoliFieldFilterKey] === value)
      if (nextQuery === debouncedQuery && nextCourt === debouncedCourt && sameFields) return
      setPage(1)
      setDebouncedQuery(nextQuery)
      setDebouncedCourt(nextCourt)
      if (!sameFields) setDebouncedFieldFilters(normalized)
    }, 350)
    return () => window.clearTimeout(timer)
  }, [court, fieldFilters, query, debouncedCourt, debouncedFieldFilters, debouncedQuery])

  useEffect(() => {
    if (!preferencesReady) return
    let active = true
    const params = listParams()
    const hasCachedPage = pageCacheRef.current.has(fascicoliListCacheKey(params))
    setPendingPage(hasCachedPage ? null : params.page || page)
    setLoading(!hasCachedPage)
    setListLoadError('')
    const request = requestFascicoliPage(params)
    request
      .then((payload) => {
        if (!active) return
        resolvedListKeyRef.current = fascicoliListCacheKey(params)
        setResolvedView(params.view === 'economica' ? 'economica' : 'operativa')
        setData(payload)
        setPendingPage(null)
      })
      .catch((error: unknown) => {
        if (!active) return
        setPendingPage(null)
        setListLoadError(error instanceof Error ? error.message : 'Elenco non caricato. Riprova.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
    // listParams legge solo gli stati elencati sotto: la dipendenza esplicita evita refetch spurii.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [alertsOnly, communicationsOnly, cuFilter, debouncedCourt, debouncedFieldFilters, debouncedQuery, duplicatesOnly, groupBy, identity, liquidazioneFilter, missingRgOnly, page, pageSize, parcellaFilter, paymentsOnly, preferencesReady, secondarySort, sort, status, type, view])

  useEffect(() => {
    if (!preferencesReady) return
    if (filterPreferencesState === 'saving') return
    if (!savedFilterPreferencesSignatureRef.current) return
    setFilterPreferencesState(
      savedFilterPreferencesSignatureRef.current === currentFilterPreferencesSignature ? 'saved' : 'dirty',
    )
  }, [currentFilterPreferencesSignature, filterPreferencesState, preferencesReady])

  useEffect(() => {
    const presidioDue = Number(data.summary.economicAnalysisDue || 0)
    const presidioKey = `${view}:${data.summary.total || 0}:${presidioDue}:${data.items.map(item => `${item.id}:${item.paymentSummary.analysis.fingerprint}`).join(',')}`
    if (view !== 'economica' || loading || query !== debouncedQuery || resolvedListKeyRef.current !== fascicoliListCacheKey(listParams()) || !data.items.length || economicPresidioRunRef.current === presidioKey || presidioDue < 1) return
    economicPresidioRunRef.current = presidioKey
    runFascicoliEconomicPresidio(100, data.items.slice(0, 100).map(item => item.id))
      .then((result) => {
        const changed = result.createdCount + result.contributiUpdatedCount + result.documentAnalysisUpdatedCount + result.statusDefinedUpdatedCount
        if (changed > 0) {
          const parts = [
            result.contributiUpdatedCount ? result.contributiUpdatedCount === 1 ? '1 contributo unificato salvato' : `${result.contributiUpdatedCount} contributi unificati salvati` : '',
            result.documentAnalysisUpdatedCount ? result.documentAnalysisUpdatedCount === 1 ? '1 controllo documentale aggiornato' : `${result.documentAnalysisUpdatedCount} controlli documentali aggiornati` : '',
            result.statusDefinedUpdatedCount ? result.statusDefinedUpdatedCount === 1 ? '1 fascicolo definito' : `${result.statusDefinedUpdatedCount} fascicoli definiti` : '',
            result.createdCount ? `${result.createdCount} bozze proforma create` : '',
          ].filter(Boolean)
          setToast({ tone: 'success', message: `${parts.join(', ')}. I dati sono stati consolidati nel fascicolo.` })
          refresh()
        }
      })
      .catch((error) => {
        const message = error instanceof Error ? error.message.trim() : ''
        if (message && message !== 'Presidio economico non completato.') {
          setToast({ tone: 'warning', message: `Controllo economico da ricontrollare: ${message}` })
        }
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.items, data.summary.economicAnalysisDue, data.summary.total, debouncedQuery, loading, query, view])

  useEffect(() => {
    if (!preferencesReady) return
    syncListContextInUrl({ page, pageSize, view, status, sort, alertsOnly, communicationsOnly, paymentsOnly, missingRgOnly, duplicatesOnly, cu: cuFilter, liquidazione: liquidazioneFilter, parcella: parcellaFilter, hash: window.location.hash }, { q: query, type, court, fieldFilters })
  }, [preferencesReady, page, pageSize, view, status, sort, alertsOnly, communicationsOnly, paymentsOnly, missingRgOnly, duplicatesOnly, cuFilter, liquidazioneFilter, parcellaFilter, query, type, court, fieldFilters])

  const visible = data.items
  const economicFiltersActive = cuFilter !== 'tutti' || liquidazioneFilter !== 'tutti' || parcellaFilter !== 'tutti'
  const filtersActive = Boolean(query.trim() || identity.client || identity.rg || type !== 'tutti' || status !== 'tutti' || court.trim() || Object.values(fieldFilters).some((value) => value.trim()) || alertsOnly || communicationsOnly || paymentsOnly || missingRgOnly || duplicatesOnly || economicFiltersActive)
  const updateType = (value: FascicoloTipo) => { setPage(1); setType(value) }
  const updateStatus = (value: FascicoloStato) => { setPage(1); setStatus(value) }
  const updateSort = (value: SortKey) => { setPage(1); setSort(value) }
  const updateFieldFilter = (key: FascicoliFieldFilterKey, value: string) => {
    setPage(1)
    setFieldFilters((current) => ({ ...current, [key]: value }))
  }
  const resetPracticeFieldFilters = () => {
    setPage(1)
    setFieldFilters(emptyPracticeFieldFilters)
    setCourt('')
    setIdentity({ client: '', rg: '' })
    const url = new URL(window.location.href)
    url.searchParams.delete('client')
    url.searchParams.delete('rg')
    window.history.replaceState(window.history.state, '', url.href)
  }
  const updateAlertsOnly = (value: boolean) => { setPage(1); setAlertsOnly(value) }
  const updatePaymentsOnly = (value: boolean) => { setPage(1); setPaymentsOnly(value) }
  const updateCuFilter = (value: FascicoloPaymentFilter) => { setPage(1); setCuFilter(value) }
  const updateLiquidazioneFilter = (value: FascicoloPaymentFilter) => { setPage(1); setLiquidazioneFilter(value) }
  const updateParcellaFilter = (value: FascicoloPaymentFilter) => { setPage(1); setParcellaFilter(value) }
  const updateView = (value: ListView) => { setView(value); syncListViewInUrl(value) }
  const updateDisplayMode = (value: FascicoliDisplayMode) => {
    setDisplayMode(value)
    const url = new URL(window.location.href)
    if (value === 'tabella') url.searchParams.delete('visualizzazione')
    else url.searchParams.set('visualizzazione', value)
    window.history.replaceState({}, '', url.toString())
  }
  const updateGroupBy = (value: FascicoliGroupMode) => {
    setPage(1)
    setGroupBy(value)
    const url = new URL(window.location.href)
    if (value === 'nessuno') url.searchParams.delete('raggruppa')
    else url.searchParams.set('raggruppa', value)
    window.history.replaceState({}, '', url.toString())
  }
  const updatePageSize = (value: number) => { setPage(1); setPageSize(value) }
  const saveCurrentFilterPreferences = () => {
    setFilterPreferencesState('saving')
    saveFascicoliFilterPreferences(currentFilterPreferences)
      .then((result) => {
        savedFilterPreferencesSignatureRef.current = filterPreferencesSignature(result.preferences)
        setFilterPreferencesUpdatedAt(result.updatedAt)
        setFilterPreferencesState('saved')
        setToast({ tone: 'success', message: result.message || 'Vista fascicoli salvata per questo studio.' })
      })
      .catch((error) => {
        const message = error instanceof Error ? error.message.trim() : ''
        setFilterPreferencesState('error')
        setToast({ tone: 'danger', message: message || 'Preferenze filtri non salvate.' })
      })
  }
  const updatePage = (value: number) => {
    const maxPage = Math.max(1, data.pagination.pages || 1)
    const target = Math.max(1, Math.min(maxPage, value))
    if (target === page && target === data.pagination.page) return
    const cached = pageCacheRef.current.get(fascicoliListCacheKey(listParams({ page: target })))
    setPendingPage(target)
    setPage(target)
    if (cached) {
      setData(cached)
      setResolvedView(view)
      setLoading(false)
      setPendingPage(null)
    }
  }
  const statContextHref = (target: ListContextTarget) => listContextHref(target, { q: query, type, court, fieldFilters })
  const applyStatContext = (target: ListContextTarget) => (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    const next: Required<Omit<ListContextTarget, 'hash' | 'page' | 'pageSize'>> & { hash?: string } = {
      view: target.view || 'operativa',
      status: target.status || 'tutti',
      sort: target.sort || 'rg',
      alertsOnly: Boolean(target.alertsOnly),
      communicationsOnly: Boolean(target.communicationsOnly),
      paymentsOnly: Boolean(target.paymentsOnly),
      missingRgOnly: Boolean(target.missingRgOnly),
      duplicatesOnly: Boolean(target.duplicatesOnly),
      cu: target.cu || 'tutti',
      liquidazione: target.liquidazione || 'tutti',
      parcella: target.parcella || 'tutti',
      hash: target.hash,
    }
    setPage(1)
    setStatus(next.status)
    setSort(next.sort)
    setAlertsOnly(next.alertsOnly)
    setCommunicationsOnly(next.communicationsOnly)
    setPaymentsOnly(next.paymentsOnly)
    setMissingRgOnly(next.missingRgOnly)
    setDuplicatesOnly(next.duplicatesOnly)
    setView(next.view)
    setCuFilter(next.cu)
    setLiquidazioneFilter(next.liquidazione)
    setParcellaFilter(next.parcella)
    setSelected(new Set())
    syncListContextInUrl(next, { q: query, type, court, fieldFilters })
    if (next.hash) {
      window.setTimeout(() => document.querySelector(next.hash || '')?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 50)
    }
  }

  const selectedVisible = visible.filter((item) => selected.has(item.id)).length
  const selectedItems = visible.filter((item) => selected.has(item.id))
  const exportFilters = listParams({ q: query.trim(), court: court.trim(), fieldFilters })
  const exportDisabled = loading || Boolean(listLoadError)
  const toggle = (id: string) => setSelected((current) => { const next = new Set(current); next.has(id) ? next.delete(id) : next.add(id); return next })
  const toggleAll = () => setSelected((current) => {
    const allSelected = visible.length > 0 && visible.every((item) => current.has(item.id))
    if (allSelected) return new Set([...current].filter((id) => !visible.some((item) => item.id === id)))
    return new Set([...current, ...visible.map((item) => item.id)])
  })
  const requestBulkDelete = () => {
    if (!selectedItems.length) return
    const refs = selectedItems.map((item) => item.ref).join(', ')
    const message = selectedItems.length === 1
      ? `Eliminare definitivamente il fascicolo ${selectedItems[0].ref}?`
      : `Eliminare definitivamente ${selectedItems.length} fascicoli selezionati? ${refs}`
    setBulkConfirmMessage(message)
  }

  const handleBulkDelete = async () => {
    if (!selectedItems.length) return
    setBulkConfirmMessage('')
    setLoading(true)
    try {
      const deleted: string[] = []
      for (const item of selectedItems) {
        const response = await fetch(item.deleteHref || `/fascicoli/${encodeURIComponent(item.id)}/elimina`, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        })
        const contentType = response.headers.get('content-type') || ''
        const payload = contentType.includes('application/json') ? await response.json().catch(() => ({} as ActionPayload)) : {} as ActionPayload
        if (!response.ok || payload.ok === false) throw new Error(String(payload.messaggio || payload.errore || payload.error || `Eliminazione non riuscita: HTTP ${response.status}`))
        deleted.push(item.id)
      }
      setSelected((current) => new Set([...current].filter((id) => !deleted.includes(id))))
      setToast({ tone: 'success', message: deleted.length === 1 ? 'Fascicolo eliminato.' : `${deleted.length} fascicoli eliminati.` })
      refresh()
    } catch (err) {
      setLoading(false)
      setToast({ tone: 'danger', message: err instanceof Error ? err.message : 'Eliminazione selezione non riuscita.' })
    }
  }
  const handleFascicoloDeleted = (id: string, message?: string) => {
    setSelected((current) => { const next = new Set(current); next.delete(id); return next })
    setToast({ tone: 'success', message: message || 'Fascicolo eliminato.' })
    refresh()
  }
  const handleListError = (message: string) => setToast({ tone: 'danger', message })
  const handlePaymentSaved = (id: string, paymentSummary: FascicoloRow['paymentSummary'], message?: string) => {
    invalidateListCache()
    setData((current) => ({
      ...current,
      items: current.items.map((item) => item.id === id ? { ...item, paymentSummary } : item),
    }))
    setToast({ tone: 'success', message: message || 'Controllo economico aggiornato.' })
  }
  const handleStatusSaved = (id: string, statusValue: FascicoloRow['status'], tone: FascicoloRow['tone'], message?: string) => {
    invalidateListCache()
    setData((current) => ({
      ...current,
      items: current.items.map((item) => item.id === id ? { ...item, status: statusValue, tone } : item),
    }))
    setToast({ tone: 'success', message: message || 'Stato fascicolo aggiornato.' })
    // Con un filtro stato attivo la riga potrebbe non corrispondere più: riallinea conteggi e pagina.
    if (status !== 'tutti') refresh()
  }

  const viewToggle = (
    <>
      <div className="iu-fas-viewtoggle" role="tablist" aria-label="Contenuto elenco fascicoli">
        <button type="button" role="tab" aria-selected={view === 'operativa'} className={view === 'operativa' ? 'is-active' : ''} onClick={() => updateView('operativa')}>
          <FolderOpen size={14}/> Operativa
        </button>
        <button type="button" role="tab" aria-selected={view === 'economica'} className={view === 'economica' ? 'is-active' : ''} onClick={() => updateView('economica')}>
          <Euro size={14}/> Economica
        </button>
      </div>
      <div className="iu-fas-display-toggle" role="group" aria-label="Modalità di visualizzazione">
        <button type="button" className={displayMode === 'tabella' ? 'is-active' : ''} onClick={() => updateDisplayMode('tabella')} aria-pressed={displayMode === 'tabella'} title="Visualizzazione tabellare"><TableProperties size={15}/><span>Tabella</span></button>
        <button type="button" className={displayMode === 'compatta' ? 'is-active' : ''} onClick={() => updateDisplayMode('compatta')} aria-pressed={displayMode === 'compatta'} title="Visualizzazione compatta"><List size={15}/><span>Compatta</span></button>
        <button type="button" className={displayMode === 'schede' ? 'is-active' : ''} onClick={() => updateDisplayMode('schede')} aria-pressed={displayMode === 'schede'} title="Visualizzazione a schede"><LayoutGrid size={15}/><span>Schede</span></button>
      </div>
      <label className="iu-fas-group-select">
        <span>Raggruppa</span>
        <select value={groupBy} onChange={(event) => updateGroupBy(event.currentTarget.value as FascicoliGroupMode)}>
          <option value="nessuno">Nessun raggruppamento</option>
          <option value="gruppo">Gruppo</option>
          <option value="stato">Stato</option>
          <option value="tipo">Tipo</option>
          <option value="ufficio">Ufficio</option>
          <option value="anno">Anno RG</option>
          <option value="responsabile">Responsabile</option>
        </select>
      </label>
      {view === 'operativa' && displayMode === 'tabella' ? (
        <FascicoliTableColumnsControl visibleColumns={visibleColumns} rowDensity={rowDensity} onColumnsChange={setVisibleColumns} onRowDensityChange={setRowDensity}/>
      ) : null}
    </>
  )
  const deadlineCopy = deadlineUrgencyCopy(data.summary)
  const [todayDay, todayMonth, todayYear] = formatDateIt(new Date()).split('/').map(Number)
  const deadlineDay = (offset: number) => new Date(Date.UTC(todayYear, todayMonth - 1, todayDay + offset, 12)).toISOString().slice(0, 10)
  const urgentFrom = deadlineDay(-6)
  const urgentUntil = deadlineDay(7)
  const urgentDeadlinesHref = `/scadenziario?vista=aperte&dal=${urgentFrom}&al=${urgentUntil}`
  const deadlineAlertItems = data.deadlines
    .filter((item) => item.dateIso >= urgentFrom && item.dateIso <= urgentUntil)
    .sort((a, b) => a.dateIso.localeCompare(b.dateIso))
    .slice(0, 4)
  const deadlineAlertHeading = 'Scadenze aperte degli ultimi 7 giorni e dei prossimi 7 giorni'

  const listHeader = (
        <section className="iu-fas-hero">
          <div>
            <span className="iu-fas-eyebrow"><FolderOpen size={16}/> Fascicoli</span>
            <h1>Fascicoli</h1>
            <p>Fascicoli dello studio: scadenze, documenti, clienti e prossime azioni.</p>
          </div>
          <div className="iu-fas-hero__actions">
            <Button href={hrefExportFascicoli('csv', exportFilters)} disabled={exportDisabled}><Download size={15}/> Esporta CSV</Button>
            <Button href={hrefExportFascicoli('pdf', exportFilters)} disabled={exportDisabled}><Download size={15}/> Esporta PDF</Button>
            <Button href="/fascicoli/esporta">Opzioni di esportazione</Button>
            <Button href="/fascicoli/archivio"><Archive size={15}/> Archivio</Button>
            <Button variant="primary" href="/fascicoli/nuovo"><FolderPlus size={16}/> Nuovo fascicolo</Button>
          </div>
        </section>
  )
  if (!data.generatedAt) return (
    <div className="iu-content iu-fascicoli-page">
      <IusentraPageShell className="iu-fas-preset-shell">
        {listHeader}
        {listLoadError ? <section role="alert"><ErrorState title="Elenco non caricato" message={listLoadError}/><ActionButton onClick={() => { void refresh() }}>Riprova</ActionButton></section> : null}
      </IusentraPageShell>
    </div>
  )

  return (
    <div className="iu-content iu-fascicoli-page">
      <IusentraPageShell className="iu-fas-preset-shell">
        {listHeader}

        <p className="iu-fas-stats-hint" id="fas-hint">Scorri gli indicatori per filtrare.</p>
        <section className="iu-fas-stats" aria-label="Indicatori fascicoli" aria-describedby="fas-hint" tabIndex={0}>
          <StatCard icon={<FolderOpen size={19}/>} label="Attivi" selected={view === 'operativa' && status === 'tutti' && !alertsOnly && !communicationsOnly && !paymentsOnly && !missingRgOnly && !duplicatesOnly && sort !== 'documenti'} value={data.cardSummary.active} note="non archiviati" tone="primary" href={statContextHref({})} onClick={applyStatContext({})}/>
          <StatCard icon={<CheckCircle2 size={19}/>} label="In corso" selected={status === 'in_corso'} value={data.cardSummary.inProgress} note="da lavorare" tone="success" href={statContextHref({ status: 'in_corso' })} onClick={applyStatContext({ status: 'in_corso' })}/>
          <StatCard icon={<Archive size={19}/>} label="Da archiviare" selected={status === 'definito'} value={data.cardSummary.toArchive} note={`${data.cardSummary.toArchive} ${data.cardSummary.toArchive === 1 ? 'definito' : 'definiti'}, ${data.cardSummary.archived} nell’archivio studio`} tone="warning" href={statContextHref({ status: 'definito' })} onClick={applyStatContext({ status: 'definito' })}/>
          <StatCard icon={<Euro size={19}/>} label="Economico" selected={view === 'economica' && paymentsOnly} value={data.cardSummary.economicToReview} note="controlli da completare" tone="warning" href={statContextHref({ view: 'economica', paymentsOnly: true })} onClick={applyStatContext({ view: 'economica', paymentsOnly: true })}/>
          <StatCard icon={<WalletCards size={19}/>} label="Registrato" selected={view === 'economica' && !paymentsOnly && parcellaFilter === 'tutti'} value={formatCurrency(data.cardSummary.registeredAmount)} note="nel perimetro della ricerca" tone="success" href={statContextHref({ view: 'economica' })} onClick={applyStatContext({ view: 'economica' })}/>
          <StatCard icon={<FileCheck2 size={19}/>} label="Parcelle" selected={view === 'economica' && parcellaFilter === 'da_emettere'} value={`${data.cardSummary.invoiceMattersToReview} ${data.cardSummary.invoiceMattersToReview === 1 ? 'fascicolo' : 'fascicoli'}`} note={`con parcella da emettere · ${data.cardSummary.invoiceDraftsToReview} ${data.cardSummary.invoiceDraftsToReview === 1 ? 'bozza' : 'bozze'} da visionare`} tone="purple" href={statContextHref({ view: 'economica', parcella: 'da_emettere' })} onClick={applyStatContext({ view: 'economica', parcella: 'da_emettere' })}/>
          <StatCard icon={<CalendarDays size={19}/>} label="Scadenze urgenti" value={deadlineCopy.urgent} note={`Aperte studio: ${deadlineCopy.note}`} tone={deadlineCopy.tone} href={urgentDeadlinesHref}/>
          <StatCard icon={<Copy size={19}/>} label="Doppioni" selected={duplicatesOnly} value={data.cardSummary.duplicatePracticeRows} note={data.cardSummary.duplicatePractices ? `${data.cardSummary.duplicatePractices} ${data.cardSummary.duplicatePractices === 1 ? 'gruppo' : 'gruppi'} con stesso cliente e RG` : 'nessun gruppo rilevato'} tone={data.cardSummary.duplicatePractices ? 'warning' : 'success'} href={statContextHref({ duplicatesOnly: true })} onClick={applyStatContext({ duplicatesOnly: true })}/>
          <StatCard icon={<Landmark size={19}/>} label="RG da acquisire" selected={missingRgOnly} value={data.cardSummary.missingRg} note={data.cardSummary.missingRg ? 'completare da portale o provvedimento' : 'ruoli completi'} tone={data.cardSummary.missingRg ? 'warning' : 'success'} href={statContextHref({ missingRgOnly: true })} onClick={applyStatContext({ missingRgOnly: true })}/>
          <StatCard icon={<FileText size={19}/>} label="Documenti" selected={sort === 'documenti'} value={data.cardSummary.documents} note="ordina i fascicoli per documenti" tone="purple" href={statContextHref({ sort: 'documenti' })} onClick={applyStatContext({ sort: 'documenti' })}/>
          <StatCard icon={<Bell size={19}/>} label="Comunicazioni" selected={communicationsOnly} value={data.cardSummary.unreadCommunications} note={`non lette in ${data.cardSummary.communicationMatters} ${data.cardSummary.communicationMatters === 1 ? 'fascicolo' : 'fascicoli'}`} tone="info" href={statContextHref({ communicationsOnly: true })} onClick={applyStatContext({ communicationsOnly: true })}/>

        </section>

        {deadlineAlertItems.length ? (
          <section className="iu-fas-deadline-alert" id="scadenze-urgenti">
            <AlertIcon />
            <div>
              <strong>{deadlineAlertHeading}</strong>
              <div>{deadlineAlertItems.map((item) => <a href={`/scadenziario?focus=${encodeURIComponent(item.id)}`} key={item.id}>{titoloScadenzaSenzaRipetizioni(item.matterRef, item.title, item.date)} <span>{item.date}</span></a>)}</div>
              <Button href={urgentDeadlinesHref}>Visualizza tutte le {deadlineCopy.urgent} scadenze</Button>
            </div>
          </section>
        ) : null}

      <IusentraMainArea className="iu-fas-layout">
        <IusentraMainSurface className="iu-fas-main-list">
          <ListFilters data={data} query={query} setQuery={setQuery} type={type} setType={updateType} status={status} setStatus={updateStatus} sort={sort} setSort={updateSort} advancedOpen={advancedOpen} setAdvancedOpen={setAdvancedOpen} refresh={refresh} onSavePreferences={saveCurrentFilterPreferences} preferencesState={filterPreferencesState} preferencesUpdatedAt={filterPreferencesUpdatedAt}/>

      {advancedOpen ? (
      <IusentraContextFilters className="iu-fas-advanced is-open">
        <div className="iu-fas-context-summary">
          <strong>{sortLabels[sort]}</strong>
          <small>{court ? `Ufficio: ${court}` : 'Tutti gli uffici'}{alertsOnly ? ' · solo alert' : ''}{communicationsOnly ? ' · comunicazioni non lette' : ''}</small>
        </div>
        <div className="iu-fas-filter-tabs" role="tablist" aria-label="Categorie filtri fascicoli">
          {([['pratica', 'Pratica'], ['procedimento', 'Procedimento'], ['persone', 'Persone']] as Array<[PracticeFilterSection, string]>).map(([key, label]) => (
            <button type="button" role="tab" aria-selected={filterSection === key} className={filterSection === key ? 'is-active' : ''} onClick={() => setFilterSection(key)} key={key}>{label}</button>
          ))}
        </div>
        <div className="iu-fas-practice-filters">
          {filterSection === 'procedimento' ? <label><span>Ufficio giudiziario</span><input value={court} onChange={(event) => setCourt(event.target.value)} placeholder="Tribunale, TAR, GDP..."/></label> : null}
          {practiceFieldFilters.filter((field) => field.section === filterSection).map((field) => (
            <label key={field.key}>
              <span>{field.label}</span>
              <input value={fieldFilters[field.key] || ''} onChange={(event) => updateFieldFilter(field.key, event.currentTarget.value)} placeholder={field.placeholder} inputMode={field.inputMode}/>
            </label>
          ))}
        </div>
        <div className="iu-fas-filter-options">
          <label><span>Primo ordinamento</span><select value={sort} onChange={(event) => updateSort(event.target.value as SortKey)}>{(Object.keys(sortLabels) as SortKey[]).map((item) => <option value={item} key={item}>{sortLabels[item]}</option>)}</select></label>
          <label><span>Secondo ordinamento</span><select value={secondarySort} onChange={(event) => { setPage(1); setSecondarySort(event.target.value as SortKey | '') }}><option value="">Nessuno</option>{(Object.keys(sortLabels) as SortKey[]).filter((item) => item !== sort).map((item) => <option value={item} key={item}>{sortLabels[item]}</option>)}</select></label>
          <label className="iu-fas-check"><input type="checkbox" checked={communicationsOnly} onChange={(event) => { setPage(1); setCommunicationsOnly(event.target.checked) }}/><span>Solo fascicoli con comunicazioni non lette</span></label>
          <label className="iu-fas-check"><input type="checkbox" checked={alertsOnly} onChange={(event) => updateAlertsOnly(event.target.checked)}/><span>Solo fascicoli con alert o comunicazioni</span></label>
          <label className="iu-fas-check"><input type="checkbox" checked={paymentsOnly} onChange={(event) => updatePaymentsOnly(event.target.checked)}/><span>Solo controllo economico da completare</span></label>
          {(identity.client || identity.rg) && <span aria-label="Filtri cliente e RG">
            {[identity.client, identity.rg && `RG ${identity.rg}`].filter(Boolean).join(' · ')}
          </span>}
          <button type="button" className="iu-fas-reset-filters" onClick={resetPracticeFieldFilters}><RotateCcw size={15}/> Azzera ricerca dettagliata</button>
        </div>
        <div className="iu-fas-economic-filters" role="group" aria-label="Filtri per voce economica">
          <label><span>Contributo</span><select value={cuFilter} onChange={(event) => updateCuFilter(event.target.value as FascicoloPaymentFilter)}>{paymentFilterOptions.filter((option) => option.value !== 'da_emettere').map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select></label>
          <label><span>Liquidazione</span><select value={liquidazioneFilter} onChange={(event) => updateLiquidazioneFilter(event.target.value as FascicoloPaymentFilter)}>{paymentFilterOptions.filter((option) => option.value !== 'da_emettere').map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select></label>
          <label><span>Parcella</span><select value={parcellaFilter} onChange={(event) => updateParcellaFilter(event.target.value as FascicoloPaymentFilter)}>{paymentFilterOptions.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select></label>
        </div>
      </IusentraContextFilters>
      ) : null}

      <section className="iu-fas-status-line">
        <span className={loading ? '' : 'is-ok'}>{loading ? 'Sincronizzazione fascicoli...' : 'Dati aggiornati'}</span>
        {!loading && data.refreshPending?.count ? (
          <small role="status">{data.refreshPending.count === 1 ? '1 fascicolo' : `${data.refreshPending.count} fascicoli`} in aggiornamento dopo nuove letture di documenti o PEC: i loro dati si completano tra pochi secondi.</small>
        ) : null}
        <small><ShieldCheck size={14}/> Vista operativa aggiornata con salvataggi tracciati e controlli di studio già governati.</small>
        {selectedVisible ? <small className="iu-fas-selected">{selectedVisible} selezionati</small> : null}
      </section>

      {toast ? <section className={`iu-fas-toast iu-fas-toast--${toast.tone}`}><span>{toast.message}</span><button type="button" onClick={() => setToast(null)}>Chiudi</button></section> : null}

          {selectedVisible ? (
            <div className="iu-fas-bulkbar">
              <strong>{selectedVisible} fascicoli selezionati</strong>
              <Button href={hrefExportFascicoli('csv', exportFilters, selectedItems.map(item => item.id))} disabled={exportDisabled || !selectedItems.length}><Download size={14}/> Esporta selezione</Button>
              <button className="is-danger" type="button" onClick={requestBulkDelete}><Trash2 size={14}/> Elimina selezionati</button>
              <button type="button" onClick={() => setSelected(new Set())}>Annulla</button>
            </div>
          ) : null}
          {bulkConfirmMessage ? (
            <div className="iu-fas-confirm-modal" role="dialog" aria-modal="true" aria-label="Elimina fascicoli selezionati">
              <div className="iu-fas-confirm-modal__box">
                <strong>Elimina fascicoli selezionati</strong>
                <p>{bulkConfirmMessage}</p>
                <div>
                  <button type="button" onClick={() => setBulkConfirmMessage('')} disabled={loading}>Annulla</button>
                  <button type="button" className="is-danger" onClick={() => { void handleBulkDelete() }} disabled={loading}>Elimina</button>
                </div>
              </div>
            </div>
          ) : null}
          {listLoadError ? <section role="alert"><ErrorState title="Aggiornamento non confermato" message={listLoadError}/><ActionButton onClick={() => { void refresh() }}>Riprova</ActionButton></section> : null}
          <FascicoliTable items={visible} selected={selected} onToggle={toggle} onToggleAll={toggleAll} onDeleted={handleFascicoloDeleted} onError={handleListError} filtered={filtersActive} pagination={data.pagination} pageSize={pageSize} onPageSizeChange={updatePageSize} onPageChange={updatePage} pendingPage={pendingPage} view={resolvedView} displayMode={displayMode} groupBy={groupBy} visibleColumns={visibleColumns} rowDensity={rowDensity} viewToggle={viewToggle} onPaymentSaved={handlePaymentSaved} onStatusSaved={handleStatusSaved}/>
        </IusentraMainSurface>
        <InsightPanel data={data} visible={visible}/>
      </IusentraMainArea>

        <section className="iu-fas-lower-grid">
          <Panel title="Controllo qualità fascicoli" subtitle="Dati da controllare" icon={<BriefcaseBusiness size={17}/>}>
            <div className="iu-fas-checklist">
              <a href={statContextHref({ missingRgOnly: true, hash: '#elenco-fascicoli' })} onClick={applyStatContext({ missingRgOnly: true, hash: '#elenco-fascicoli' })}><Landmark size={16}/> Ruoli da acquisire <strong>{data.cardSummary.missingRg}</strong></a>
              <a href={statContextHref({ alertsOnly: true, hash: '#elenco-fascicoli' })} onClick={applyStatContext({ alertsOnly: true, hash: '#elenco-fascicoli' })}><Bell size={16}/> Alert e comunicazioni</a>
              <a href={urgentDeadlinesHref}><CalendarDays size={16}/> Scadenze aperte entro 7 giorni <strong>{deadlineCopy.urgent}</strong></a>
              <a href={statContextHref({ sort: 'documenti', hash: '#elenco-fascicoli' })} onClick={applyStatContext({ sort: 'documenti', hash: '#elenco-fascicoli' })}><FileText size={16}/> Documenti per fascicolo</a>
            </div>
          </Panel>
          <Panel title="Integrazioni pronte" subtitle="Portali telematici" icon={<Sparkles size={17}/>}>
            <div className="iu-fas-integrations">
              <a href="/polisWeb">PolisWeb / PST</a>
              <a href="/pdp">PDP Penale</a>
              <a href="/pat">PAT Amministrativo</a>
              <a href="/sigit">PTT Tributario</a>
            </div>
          </Panel>
        </section>
      </IusentraPageShell>

      <FloatingLex context="fascicoli" title="Lex AI fascicoli" body="Posso sintetizzare un fascicolo, evidenziare scadenze senza prossima azione, preparare una lista documenti e suggerire il percorso prima di deposito, udienza o archiviazione." primaryHref="#lex" primaryLabel="Apri Lex fascicoli" secondaryHref="/global-search?tipo=fascicoli" secondaryLabel="Cerca fascicoli" />
    </div>
  )
}

function AlertIcon() {
  return <ShieldCheck size={20}/>
}

function ArchivePage() {
  const [data, setData] = useState<FascicoliPageData>(emptyFascicoliPage)
  const [loading, setLoading] = useState(true)
  const [foregroundLoading, setForegroundLoading] = useState(true)
  useBusyActivity(foregroundLoading, 'Caricamento dell’archivio fascicoli…')
  const [query, setQuery] = useState(() => initialUrlParam('q'))
  const [identity, setIdentity] = useState(() => ({
    client: initialUrlParam('client'), court: initialUrlParam('court'), rg: initialUrlParam('rg'),
  }))
  const archiveParams = useMemo(() => new URLSearchParams(Object.entries({ q: query.trim(), ...identity })
    .filter(([, value]) => value)), [query, identity])
  const [filter, setFilter] = useState<'tutti' | 'zip' | 'esiti'>(() => {
    const value = initialUrlParam('filtro_archivio')
    return value === 'zip' || value === 'esiti' ? value : 'tutti'
  })
  const exportParams = new URLSearchParams(archiveParams)
  exportParams.set('stato', 'ARCHIVIATO')
  exportParams.set('archivio_filtrato', '1')
  if (filter !== 'tutti') exportParams.set('filtro_archivio', filter)
  const [error, setError] = useState('')
  const requestId = useRef(0)
  const mounted = useRef(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [toast, setToast] = useState<{ tone: 'success' | 'danger'; message: string } | null>(null)
  const refreshArchive = useCallback((silent = false) => {
    const request = ++requestId.current
    setForegroundLoading(!silent)
    setLoading(true)
    setError('')
    return getFascicoliArchive(archiveParams).then((payload) => {
      if (!mounted.current || request !== requestId.current) return false
      setData(payload)
      const available = new Set(payload.items.map(item => item.id))
      setSelected(current => new Set([...current].filter(id => available.has(id))))
      return true
    }).catch((reason: unknown) => {
      if (mounted.current && request === requestId.current) setError(reason instanceof Error ? reason.message : 'Impossibile caricare l’archivio. Riprova.')
      return false
    }).finally(() => {
      if (mounted.current && request === requestId.current) { setLoading(false); setForegroundLoading(false) }
    })
  }, [archiveParams])
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; requestId.current += 1 }
  }, [])
  useEffect(() => {
    const timer = window.setTimeout(() => { void refreshArchive() }, 200)
    return () => { window.clearTimeout(timer); requestId.current += 1 }
  }, [refreshArchive])
  useOperationalRefresh(['fascicoli'], () => refreshArchive(true))
  const visible = useMemo(() => data.items.filter(item => filter === 'tutti' || (filter === 'zip' ? item.archive?.zipAvailable : item.archive?.outcome)), [data.items, filter])
  const toggle = (id: string) => setSelected((current) => { const next = new Set(current); next.has(id) ? next.delete(id) : next.add(id); return next })
  const toggleAll = () => setSelected(current => {
    const next = new Set(current)
    const remove = visible.length > 0 && visible.every(item => current.has(item.id))
    visible.forEach(item => remove ? next.delete(item.id) : next.add(item.id))
    return next
  })
  const handleArchiveDeleted = (id: string, message?: string) => {
    setSelected((current) => { const next = new Set(current); next.delete(id); return next })
    setToast({ tone: 'success', message: message || 'Fascicolo eliminato.' })
    refreshArchive()
  }
  const handleArchiveError = (message: string) => setToast({ tone: 'danger', message })
  return (
    <main className="iu-content iu-fascicoli-page">
      <section className="iu-fas-hero iu-fas-hero--archive">
        <div><span className="iu-fas-eyebrow"><Archive size={16}/> Archivio</span><h1>Archivio Fascicoli</h1><p>Procedimenti definiti, archiviati, ZIP e possibilità di ripristino.</p></div>
        <div className="iu-fas-hero__actions"><Button href="/fascicoli"><FolderOpen size={15}/> Fascicoli attivi</Button><Button href={`/fascicoli/export.csv?${exportParams}`} disabled={loading || Boolean(error)}><Download size={15}/> Esporta CSV</Button><Button href={`/fascicoli/export.pdf?${exportParams}`} disabled={loading || Boolean(error)}><Download size={15}/> Esporta PDF</Button><Button href="/fascicoli/esporta">Opzioni di esportazione</Button></div>
      </section>
      <section className="iu-fas-stats" aria-label="Filtri archivio">
        {([
          { key: 'tutti', label: 'Archiviati', value: data.items.length, note: 'Tutti i fascicoli archiviati', icon: <Archive size={19}/> },
          { key: 'zip', label: 'ZIP', value: data.items.filter(item => item.archive?.zipAvailable).length, note: 'Archivi scaricabili', icon: <FileArchive size={19}/> },
          { key: 'esiti', label: 'Esiti', value: data.items.filter(item => item.archive?.outcome).length, note: 'Con esito finale', icon: <BadgeCheck size={19}/> },
        ] as const).map(card => <button type="button" key={card.key} className={`iu-fas-stat iu-fas-stat--primary${filter === card.key ? ' is-active' : ''}`} aria-pressed={filter === card.key} onClick={() => setFilter(card.key)}><div>{card.icon}</div><span>{card.label}</span><strong>{card.value}</strong><small>{card.note}</small></button>)}
      </section>
      <section className="iu-fas-toolbar iu-fas-archive-toolbar"><label className="iu-fas-search"><Search size={17}/><input aria-label="Cerca nell’archivio" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Cerca per numero, titolo, cliente..."/></label><button type="button" className="iu-button iu-button--secondary" onClick={() => { setQuery(''); setFilter('tutti'); setIdentity({ client: '', court: '', rg: '' }); window.history.replaceState(window.history.state, '', window.location.pathname) }}>Azzera filtri</button><button type="button" className="iu-button iu-button--secondary" disabled={loading} onClick={() => { void refreshArchive() }}><RefreshCw size={15}/>{loading ? 'Aggiornamento…' : 'Aggiorna'}</button></section>
      {(identity.client || identity.court || identity.rg) && <p aria-label="Filtri archivio attivi">
        {[identity.client, identity.court, identity.rg && `RG ${identity.rg}`].filter(Boolean).join(' · ')}
      </p>}
      <section className="iu-fas-status-line" aria-live="polite"><span className={!loading && !error ? 'is-ok' : ''}>{loading ? 'Caricamento archivio…' : error ? 'Archivio non aggiornato' : `${visible.length} di ${data.items.length} fascicoli · ${selected.size} ${selected.size === 1 ? 'selezionato' : 'selezionati'}`}</span><small><RotateCcw size={14}/> Le operazioni sull’archivio sono registrate nel registro attività.</small>{selected.size ? <button type="button" className="iu-button iu-button--secondary" onClick={() => setSelected(new Set())}>Annulla selezione</button> : null}</section>
      {error ? <section className="iu-fas-toast iu-fas-toast--danger" role="alert"><span>{error}</span><button type="button" className="iu-button iu-button--secondary" disabled={loading} onClick={() => { void refreshArchive() }}>Riprova</button></section> : null}
      {toast ? <section className={`iu-fas-toast iu-fas-toast--${toast.tone}`}><span>{toast.message}</span><button type="button" onClick={() => setToast(null)}>Chiudi</button></section> : null}
      <FascicoliTable items={visible} selected={selected} onToggle={toggle} onToggleAll={toggleAll} archive onDeleted={handleArchiveDeleted} onError={handleArchiveError}/>
      <FloatingLex context="archivio-fascicoli" title="Lex AI archivio" body="Posso aiutarti a controllare fascicoli archiviati, ZIP mancanti, esiti finali e criteri di conservazione." primaryHref="#lex" primaryLabel="Apri Lex archivio" secondaryHref="/fascicoli/archivio" secondaryLabel="Archivio fascicoli" />
    </main>
  )
}

function dateInputValue(value: string | number | boolean | undefined): string {
  const raw = String(value ?? '').trim()
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw
  const italian = raw.match(/^(\d{2})\/(\d{2})\/(\d{4})$/)
  if (italian) return `${italian[3]}-${italian[2]}-${italian[1]}`
  return ''
}

type LocalSignaturePinRequest = {
  filename: string
  outputFilename: string
  resolve: (pin: string) => void
  reject: (error: Error) => void
}

function Field({ label, name, defaultValue = '', type = 'text', required = false, readOnly = false, placeholder = '', step, min, inputMode, children }:{label:string; name:string; defaultValue?:string|number|boolean; type?:string; required?:boolean; readOnly?:boolean; placeholder?:string; step?:string|number; min?:string|number; inputMode?:'decimal'|'numeric'; children?:ReactNode}) {
  const value = type === 'date' ? dateInputValue(defaultValue) : String(defaultValue ?? '')
  return (
    <label className="iu-fas-field">
      <span>{label}{required ? <b>*</b> : null}</span>
      {children || (type === 'date' ? <CampoData name={name} defaultValue={value} required={required} readOnly={readOnly} min={min === undefined ? undefined : String(min)}/> : <input type={type} name={name} defaultValue={value} required={required} readOnly={readOnly} placeholder={placeholder} step={step} min={min} inputMode={inputMode}/>)}
    </label>
  )
}

function SelectField({ label, name, options, defaultValue = '', required = false, onChange }:{label:string; name:string; options:SelectOption[]; defaultValue?:string; required?:boolean; onChange?:(value:string) => void}) {
  return <Field label={label} name={name} required={required}><select name={name} defaultValue={defaultValue} required={required} onChange={onChange ? (event) => onChange(event.currentTarget.value) : undefined}>{options.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select></Field>
}

function TextAreaField({ label, name, defaultValue = '', rows = 3, placeholder = '', required = false }:{label:string; name:string; defaultValue?:string; rows?:number; placeholder?:string; required?:boolean}) {
  return <label className="iu-fas-field iu-fas-field--wide"><span>{label}{required ? <b>*</b> : null}</span><textarea name={name} rows={rows} defaultValue={defaultValue} placeholder={placeholder} required={required}/></label>
}

function getValue(data: FascicoloFormData, key: string): string {
  const value = data.fascicolo?.[key]
  return value === undefined || value === null ? '' : String(value)
}

function getBoolValue(data: FascicoloFormData, key: string): boolean {
  const value = data.fascicolo?.[key]
  return value === true || value === 'true' || value === '1' || value === 1
}

function StatoPraticaField({ data }:{data:FascicoloFormData}) {
  // Senza uno stato operativo scelto dall'avvocato vale lo stato del fascicolo: un fascicolo definito non si mostra «Aperta».
  const statoFascicolo = getValue(data, 'statusRaw').toUpperCase()
  const current = getValue(data, 'statoPraticaOperativa') || ({ ARCHIVIATO: 'archiviata', DEFINITO: 'definita', SOSPESO: 'sospesa' } as Record<string, string>)[statoFascicolo] || 'aperta'
  // Uno stato importato fuori elenco (es. «In attesa esito deposito») resta selezionato: senza questa voce il menu
  // mostrava «Bozza» e il salvataggio la scriveva sul fascicolo (verifica a vista del 02/11/2026).
  const opzioni: Array<{ value: string; label: string }> = STATI_PRATICA.map((stato) => ({ value: stato.value, label: stato.label }))
  if (!opzioni.some((opzione) => opzione.value === current)) opzioni.unshift({ value: current, label: current })
  return (
    <SelectField
      label={NUOVO_FASCICOLO_LABELS.fields.statoPratica}
      name="stato_pratica_operativa"
      options={opzioni}
      defaultValue={current}
    />
  )
}

function compactMeta(parts: Array<string | undefined>): string {
  return parts.map((part) => String(part || '').trim()).filter(Boolean).join(' - ')
}

function ClientChoiceField({ data }:{data:FascicoloFormData}) {
  const initialClientId = getValue(data, 'clientId') || data.query.id_cliente || ''
  const [clientId, setClientId] = useState(initialClientId)
  useEffect(() => setClientId(initialClientId), [initialClientId])
  const selected = data.clients.find((client) => client.id === clientId)
  return (
    <div className="iu-fas-field iu-fas-field--wide iu-fas-choice-field">
      <label>
        <span>Cliente</span>
        <select name="id_cliente" value={clientId} onChange={(event) => setClientId(event.currentTarget.value)}>
          <option value="">Seleziona cliente</option>
          {data.clients.map((client) => (
            <option value={client.id} key={client.id}>
              {compactMeta([client.label, client.taxCode || client.vat, client.pec || client.email])}
            </option>
          ))}
        </select>
      </label>
      {selected ? (
        <div className="iu-fas-choice-card">
          <Building2 size={17}/>
          <div>
            <strong>{selected.label}</strong>
            <span>{compactMeta([selected.taxCode || selected.vat, selected.pec || selected.email, selected.phone]) || 'Scheda cliente collegata.'}</span>
          </div>
          {selected.href ? <a href={selected.href}>Apri scheda</a> : null}
        </div>
      ) : (
        <div className="iu-fas-choice-card iu-fas-choice-card--empty">
          <UserRound size={17}/>
          <div>
            <strong>Nessun cliente selezionato</strong>
            <span>Puoi collegarlo ora o creare la scheda in un secondo momento.</span>
          </div>
          <a href="/clienti/nuovo" target="_blank" rel="noreferrer">Nuovo cliente</a>
        </div>
      )}
    </div>
  )
}

function CounterpartyFields({
  data,
  required,
  fascicoloId,
  onSubjectLinked,
}: {
  data: FascicoloFormData
  required: boolean
  fascicoloId?: string
  onSubjectLinked?: () => void
}) {
  const initialName = getValue(data, 'counterparty')
  const initialCode = getValue(data, 'counterpartyTaxCode') || getValue(data, 'cf_controparte')
  const [selectedId, setSelectedId] = useState('')
  const [counterpartyName, setCounterpartyName] = useState(initialName)
  const [counterpartyCode, setCounterpartyCode] = useState(initialCode)
  const [createSubject, setCreateSubject] = useState(false)
  const [subjectType, setSubjectType] = useState('PERSONA_GIURIDICA')
  const [linkingSubject, setLinkingSubject] = useState(false)
  const [linkMessage, setLinkMessage] = useState('')
  const [subjectPrefill, setSubjectPrefill] = useState({ nome: '', identificativo: '', email: '', pec: '', telefono: '' })
  const [subjectPrefillKey, setSubjectPrefillKey] = useState(0)
  const [additionalCounterparties, setAdditionalCounterparties] = useState(0)
  const principalRequired = required && additionalCounterparties === 0
  useEffect(() => {
    setCounterpartyName(initialName)
    setCounterpartyCode(initialCode)
  }, [initialName, initialCode])
  const selected = data.subjects.find((subject) => subject.id === selectedId)
  const selectedAlreadyLinked = Boolean(selected && data.linkedSubjects.some((subject) => subject.id === selected.id))
  const handleSubjectChange = (value: string) => {
    setSelectedId(value)
    setLinkMessage('')
    const subject = data.subjects.find((item) => item.id === value)
    if (subject) {
      setCreateSubject(false)
      setCounterpartyName(subject.label)
      setCounterpartyCode(subject.taxCode || subject.vat)
    }
  }
  const usePrincipalCounterparty = (candidate: ControparteCandidata) => {
    setLinkMessage('')
    if (candidate.idSoggetto) {
      handleSubjectChange(candidate.idSoggetto)
      setLinkMessage(`${candidate.nome} impostata come controparte principale dai Soggetti dello studio.`)
      return
    }
    const principalTypes = new Set(['PERSONA_FISICA', 'PERSONA_GIURIDICA', 'ENTE', 'PUBBLICA_AMMINISTRAZIONE', 'CONDOMINIO'])
    setSelectedId('')
    setCounterpartyName(candidate.nome)
    setCounterpartyCode(candidate.identificativo)
    setSubjectType(principalTypes.has(candidate.tipo) ? candidate.tipo : candidate.tipo === 'ASSOCIAZIONE' ? 'ENTE' : 'PERSONA_FISICA')
    setSubjectPrefill({ nome: candidate.nome, identificativo: candidate.identificativo, email: candidate.email, pec: candidate.pec, telefono: candidate.telefono })
    setSubjectPrefillKey((value) => value + 1)
    setCreateSubject(true)
    setLinkMessage(candidate.identificativo
      ? `${candidate.nome} impostata come controparte principale: verifica i dati, al salvataggio viene creata la scheda soggetto.`
      : `${candidate.nome} impostata come controparte principale: il registro non riporta C.F./P. IVA, completalo prima di salvare.`)
  }
  const linkSelectedSubject = async () => {
    if (!fascicoloId || !selected) {
      setLinkMessage('Seleziona prima una controparte già censita.')
      return
    }
    setLinkingSubject(true)
    setLinkMessage('Collegamento in corso...')
    try {
      const body = new FormData()
      body.set('id_soggetto', selected.id)
      body.set('ruolo', 'CONTROPARTE')
      body.set('note', 'Aggiunta dalla modifica del fascicolo.')
      body.set('next_url', `/fascicoli/${fascicoloId}/modifica`)
      const result = await submitFormJson(`/fascicoli/${encodeURIComponent(fascicoloId)}/parti/aggiungi`, body)
      setLinkMessage(result.message || 'Controparte collegata al fascicolo.')
      onSubjectLinked?.()
    } catch (error) {
      setLinkMessage(error instanceof Error ? error.message : 'Non ho potuto collegare la controparte.')
    } finally {
      setLinkingSubject(false)
    }
  }
  return (
    <>
      <div className="iu-fas-field iu-fas-field--wide iu-fas-choice-field">
        <label>
          <span>Soggetto controparte già censito</span>
          <select name="id_soggetto_controparte" value={selectedId} onChange={(event) => handleSubjectChange(event.currentTarget.value)}>
            <option value="">Cerca tra i soggetti</option>
            {data.subjects.map((subject) => (
              <option value={subject.id} key={subject.id}>
                {compactMeta([subject.label, subject.taxCode || subject.vat, subject.pec || subject.email])}
              </option>
            ))}
          </select>
        </label>
        {selected ? (
          <div className="iu-fas-choice-card">
            <UsersRound size={17}/>
            <div>
              <strong>{selected.label}</strong>
              <span>{compactMeta([selected.taxCode || selected.vat, selected.qualification, selected.pec || selected.email])}</span>
            </div>
            <div className="iu-fas-choice-card__actions">
              {selected.href ? <a href={selected.href}>Apri soggetto</a> : null}
              {fascicoloId ? (
                <button type="button" onClick={linkSelectedSubject} disabled={linkingSubject || selectedAlreadyLinked}>
                  <Plus size={13}/>{selectedAlreadyLinked ? 'Già collegata' : linkingSubject ? 'Collego...' : 'Aggiungi controparte al fascicolo'}
                </button>
              ) : null}
            </div>
            <em>Già in anagrafica: salvi il fascicolo o usi il pulsante per collegarla qui come controparte, senza creare duplicati.</em>
          </div>
        ) : <small className="iu-fas-field-help">Se il soggetto esiste già, selezionalo: nome e identificativo vengono riportati nel fascicolo e resta riutilizzabile negli altri fascicoli.</small>}
        {linkMessage ? <small className="iu-fas-field-help" role="status">{linkMessage}</small> : null}
      </div>
      {data.linkedSubjects.length ? (
        <div className="iu-fas-linked-parties iu-fas-field--wide" aria-label="Parti già collegate al fascicolo">
          <strong>Parti già collegate al fascicolo</strong>
          <div>
            {data.linkedSubjects.map((subject) => (
              <a href={subject.href || '/soggetti'} key={`${subject.id}-${subject.role}`}>
                <span>{subject.role || 'Soggetto'}</span>
                <b>{subject.name}</b>
                <small>{compactMeta([subject.taxCode, subject.pec || subject.email])}</small>
              </a>
            ))}
          </div>
        </div>
      ) : (
        <small className="iu-fas-field-help iu-fas-field--wide">Nessuna parte processuale collegata: seleziona un soggetto già censito o crea una nuova scheda, poi salva/collega.</small>
      )}
      <Field label="Controparte" name="controparte" required={principalRequired}>
        <input name="controparte" value={counterpartyName} onChange={(event) => setCounterpartyName(event.currentTarget.value)} required={principalRequired} placeholder="Nome o ragione sociale della controparte"/>
      </Field>
      <Field label="Codice fiscale / P. IVA controparte" name="cf_controparte" required={principalRequired}>
        <input name="cf_controparte" value={counterpartyCode} onChange={(event) => setCounterpartyCode(event.currentTarget.value)} required={principalRequired} placeholder="Dato necessario per la scheda soggetto"/>
      </Field>
      <Field label={NUOVO_FASCICOLO_LABELS.fields.attorePrincipale} name="attore_principale" defaultValue={getValue(data, 'attorePrincipale')}/>
      {!selected ? (
        <label className="iu-fas-check-field iu-fas-check-field--wide">
          <input type="checkbox" name="crea_soggetto_controparte" value="1" checked={createSubject} onChange={(event) => setCreateSubject(event.currentTarget.checked)}/>
          <span>Crea una nuova scheda soggetto della controparte</span>
          <small>Al salvataggio del fascicolo viene creata in Soggetti e Parti, collegata qui come controparte e resta riutilizzabile negli altri fascicoli.</small>
        </label>
      ) : (
        <small className="iu-fas-field-help iu-fas-field--wide">Per aggiungere una controparte diversa non ancora censita, svuota la selezione e attiva la creazione della nuova scheda.</small>
      )}
      {createSubject && !selected ? (
        <div className="iu-fas-inline-subject iu-fas-field--wide" key={`nuovo-soggetto-${subjectPrefillKey}`}>
          <Field label="Tipo soggetto" name="nuovo_soggetto_tipo" required>
            <select name="nuovo_soggetto_tipo" value={subjectType} onChange={(event) => setSubjectType(event.currentTarget.value)} required>
              <option value="PERSONA_FISICA">Persona fisica</option>
              <option value="PERSONA_GIURIDICA">Persona giuridica</option>
              <option value="ENTE">Ente</option>
              <option value="PUBBLICA_AMMINISTRAZIONE">Pubblica amministrazione</option>
              <option value="CONDOMINIO">Condominio</option>
            </select>
          </Field>
          <Field label="Nome completo / ragione sociale" name="nuovo_soggetto_nome_completo" defaultValue={subjectPrefill.nome} required placeholder="Dato obbligatorio"/>
          <Field label="Codice fiscale / P. IVA" name="nuovo_soggetto_identificativo" defaultValue={subjectPrefill.identificativo} required placeholder="Dato obbligatorio"/>
          <Field label="Email" name="nuovo_soggetto_email" type="email" defaultValue={subjectPrefill.email}/>
          <Field label="PEC" name="nuovo_soggetto_pec" type="email" defaultValue={subjectPrefill.pec}/>
          <Field label="Telefono" name="nuovo_soggetto_telefono" defaultValue={subjectPrefill.telefono}/>
        </div>
      ) : null}
      <ContropartiRegistriField
        subjects={data.subjects}
        linkedSubjects={data.linkedSubjects}
        principalName={counterpartyName}
        principalCode={counterpartyCode}
        onUsePrincipal={usePrincipalCounterparty}
        onCounterpartyRowsChange={setAdditionalCounterparties}
      />
    </>
  )
}

function JudicialOfficeField({ data, required }:{data:FascicoloFormData; required:boolean}) {
  const initial = getValue(data, 'court') || getValue(data, 'tribunale') || data.query.ufficio_competente || ''
  const initialComune = data.query.comune_competenza || ''
  const [officeName, setOfficeName] = useState(initial)
  const [competenceComune, setCompetenceComune] = useState(initialComune)
  const [selectedComune, setSelectedComune] = useState<ComuneOption | null>(null)
  const [comuneOptions, setComuneOptions] = useState<ComuneOption[]>([])
  const [comuneLoading, setComuneLoading] = useState(false)
  useBusyActivity(comuneLoading, 'Ricerca del comune…')
  const [officeKind, setOfficeKind] = useState('')
  const [includeSpeciali, setIncludeSpeciali] = useState(false)
  const [lookupLoading, setLookupLoading] = useState(false)
  useBusyActivity(lookupLoading, 'Ricerca anagrafica…')
  const [lookupError, setLookupError] = useState('')
  const [lookupResult, setLookupResult] = useState<StudioRuntimeResult | null>(null)
  const [selectedOfficialOffice, setSelectedOfficialOffice] = useState<StudioRuntimeOffice | null>(null)
  const [refreshTick, setRefreshTick] = useState(0)
  // FAS-13: il form riceve solo l'ufficio gia' scelto; gli altri si cercano mentre si scrive.
  const [officeOptions, setOfficeOptions] = useState<JudicialOfficeOption[]>(data.judicialOffices)
  const officeOptionsRef = useRef(officeOptions)
  officeOptionsRef.current = officeOptions
  const officeSearchedRef = useRef('')
  useEffect(() => setOfficeName(initial), [initial])
  useEffect(() => setCompetenceComune(initialComune), [initialComune])
  useEffect(() => setOfficeOptions(data.judicialOffices), [data.judicialOffices])
  useEffect(() => {
    const query = officeName.trim()
    const known = officeOptionsRef.current.some((office) => office.value.toLocaleLowerCase() === query.toLocaleLowerCase())
    if (query.length < 2 || known || officeSearchedRef.current === query) return
    let active = true
    const timer = window.setTimeout(() => {
      officeSearchedRef.current = query
      const endpoint = data.judicialOfficesSearch || '/api/v1/ui/uffici-giudiziari/opzioni'
      fetch(`${endpoint}?q=${encodeURIComponent(query)}&limit=30`, {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
      })
        .then((response) => response.ok ? response.json() : { items: [] })
        .then((payload) => {
          if (!active) return
          const found = normalizeJudicialOffices(payload.items)
          setOfficeOptions((current) => {
            const byValue = new Map(current.map((office) => [office.value.toLocaleLowerCase(), office]))
            found.forEach((office) => byValue.set(office.value.toLocaleLowerCase(), office))
            return Array.from(byValue.values())
          })
        })
        .catch(() => undefined)
    }, 250)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [officeName, data.judicialOfficesSearch])
  useEffect(() => {
    const query = competenceComune.trim()
    if (query.length < 2 || comuneOptionMatches(selectedComune, query)) {
      setComuneOptions([])
      return
    }
    let active = true
    const timer = window.setTimeout(() => {
      setComuneLoading(true)
      fetch(`/api/v1/ui/territorio/comuni?q=${encodeURIComponent(query)}&limit=8`, {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
      })
        .then((response) => response.ok ? response.json() : { items: [] })
        .then((payload) => {
          if (!active) return
          const items = Array.isArray(payload.items) ? payload.items : []
          setComuneOptions(items.map(comuneOptionFromPayload).filter((item: ComuneOption | null): item is ComuneOption => Boolean(item)))
        })
        .catch(() => {
          if (active) setComuneOptions([])
        })
        .finally(() => {
          if (active) setComuneLoading(false)
        })
    }, 220)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [competenceComune, selectedComune])
  useEffect(() => {
    const query = competenceComune.trim()
    if (query.length < 2) {
      setLookupResult(null)
      setLookupError('')
      setLookupLoading(false)
      return
    }
    let active = true
    const timer = window.setTimeout(() => {
      setLookupLoading(true)
      setLookupError('')
      const body = new FormData()
      body.set('comune', query)
      if (comuneOptionMatches(selectedComune, query) && selectedComune?.codiceIstat) {
        body.set('comune_istat', selectedComune.codiceIstat)
      }
      if (includeSpeciali) body.set('includi_speciali', '1')
      if (officeKind) body.append('tipo_ufficio', officeKind)
      const token = csrfToken()
      fetch('/api/v1/ui/strumenti-legali/uffici_competenti', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'X-Requested-With': 'XMLHttpRequest',
          ...(token ? { 'X-CSRFToken': token } : {}),
        },
        body,
      })
        .then(async (response) => {
          const result = normaliseStudioRuntimeResult(await response.json().catch(() => ({})))
          if (!response.ok || !result.ok) {
            throw new Error(result.message || 'Ricerca uffici non riuscita.')
          }
          return result
        })
        .then((result) => {
          if (!active) return
          setLookupResult(result)
          setLookupError(result.offices.length ? '' : 'Nessun ufficio trovato con il filtro selezionato.')
        })
        .catch((requestError) => {
          if (!active) return
          setLookupResult(null)
          setLookupError(requestError instanceof Error ? requestError.message : 'Ricerca uffici non riuscita.')
        })
        .finally(() => {
          if (active) setLookupLoading(false)
        })
    }, 360)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [competenceComune, selectedComune, officeKind, includeSpeciali, refreshTick])
  const selected = officeOptions.find((office) => office.value.toLocaleLowerCase() === officeName.toLocaleLowerCase())
  const selectedOfficeCode = selectedOfficialOffice ? officeDepositoCode(selectedOfficialOffice) : selected?.code || ''
  const selectedPstCode = selectedOfficialOffice ? selectedOfficialOffice.codiceMinistero : selected?.ministerialCode || ''
  const selectedRequiresTelematicCheck = Boolean(
    selectedOfficialOffice && !selectedOfficialOffice.codice && !selectedOfficialOffice.codiceMinistero,
  )
  const selectedHeaderMeta = selectedOfficialOffice
    ? officeCodeMeta(selectedOfficialOffice)
    : compactMeta([
        selectedOfficeCode || selectedPstCode ? 'deposito telematico verificato' : '',
      ])
  const applyOffice = (office: StudioRuntimeOffice) => {
    setOfficeName(office.name)
    setSelectedOfficialOffice(office)
  }
  const chooseComune = (option: ComuneOption) => {
    setSelectedComune(option)
    setCompetenceComune(option.label || option.nome)
    setComuneOptions([])
  }
  return (
    <div className="iu-fas-field iu-fas-field--wide iu-fas-office-field">
      <label>
        <span>{NUOVO_FASCICOLO_LABELS.fields.autoritaGiudiziaria}{required ? <b>*</b> : null}</span>
        <input
          list="fascicolo-uffici-giudiziari"
          name="tribunale"
          value={officeName}
          onChange={(event) => {
            setOfficeName(event.currentTarget.value)
            setSelectedOfficialOffice(null)
          }}
          required={required}
          placeholder="Cerca tribunale, corte, giudice di pace, TAR..."
        />
      </label>
      <input type="hidden" name="codice_ufficio_autorita" value={selectedOfficeCode}/>
      <input type="hidden" name="codice_ministero_autorita" value={selectedPstCode}/>
      <input type="hidden" name="codice_gl_autorita" value={selectedOfficialOffice?.codiceGiustiziaLocale || ''}/>
      <input type="hidden" name="codice_istat_sede_autorita" value={selectedOfficialOffice?.istatCode || ''}/>
      <input type="hidden" name="comune_competenza" value={competenceComune}/>
      <input type="hidden" name="tipo_ufficio_autorita" value={selectedOfficialOffice?.kind || ''}/>
      <input type="hidden" name="pec_ufficio_autorita" value={selectedOfficialOffice?.pec || selected?.pec || ''}/>
      <datalist id="fascicolo-uffici-giudiziari">
        {officeOptions.map((office) => <option value={office.value} label={office.label} key={`${office.code}-${office.value}`}/>)}
      </datalist>
      {selectedOfficialOffice ? (
        <div className="iu-fas-choice-card">
          <Landmark size={17}/>
          <div>
            <strong>{selectedOfficialOffice.name}</strong>
            <span>{compactMeta([selectedOfficialOffice.typeLabel, selectedOfficialOffice.city, selectedOfficialOffice.pec, officeCodeMeta(selectedOfficialOffice)]) || 'Ufficio applicato dalla competenza territoriale.'}</span>
            {selectedRequiresTelematicCheck ? (
              <em>Fonte territoriale verificata; prima del deposito conferma il canale sul portale ufficiale.</em>
            ) : null}
          </div>
        </div>
      ) : selected ? (
        <div className="iu-fas-choice-card">
          <Landmark size={17}/>
          <div>
            <strong>{selected.value}</strong>
            <span>{compactMeta([selected.kind, selected.district, selected.pec]) || 'Ufficio presente nel registro.'}</span>
          </div>
        </div>
      ) : <small className="iu-fas-field-help">Gli uffici arrivano dal registro giudiziario IUSENTRA. Per il fascicolo veloce scegli una voce dell'elenco.</small>}
      <section className="iu-fas-office-competence" aria-label="Uffici giudiziari per Comune">
        <header>
          <div>
            <span><MapPin size={15}/> Competenza territoriale</span>
            <strong>Uffici giudiziari per Comune</strong>
          </div>
          {selectedHeaderMeta ? <em>{selectedHeaderMeta}</em> : null}
        </header>
        <div className="iu-fas-office-competence__controls">
          <label className="iu-fas-office-comune-field">
            <span>Comune</span>
            <input
              value={competenceComune}
              onChange={(event) => {
                setCompetenceComune(event.currentTarget.value)
                if (!comuneOptionMatches(selectedComune, event.currentTarget.value)) setSelectedComune(null)
              }}
              placeholder="Esempio: Taurianova"
              autoComplete="off"
            />
            {comuneLoading ? <small>Ricerca Comune...</small> : null}
            {comuneOptions.length ? (
              <div className="iu-fas-comune-suggestions" role="listbox" aria-label="Comuni trovati">
                {comuneOptions.map((option) => (
                  <button type="button" onClick={() => chooseComune(option)} key={option.codiceIstat}>
                    <strong>{option.label}</strong>
                    <span>{compactMeta([option.provincia, option.cap.slice(0, 2).join(', ')])}</span>
                  </button>
                ))}
              </div>
            ) : null}
          </label>
          <div className="iu-fas-office-kind-filter" role="group" aria-label="Filtra per tipo ufficio">
            {FASCICOLO_OFFICE_KIND_FILTERS.map((option) => (
              <button
                type="button"
                className={officeKind === option.value ? 'is-active' : ''}
                onClick={() => setOfficeKind(option.value)}
                key={option.value || 'tutti'}
              >
                {option.label}
              </button>
            ))}
          </div>
          <label className="iu-fas-office-check">
            <input type="checkbox" checked={includeSpeciali} onChange={(event) => setIncludeSpeciali(event.currentTarget.checked)}/>
            <span>Anche uffici distrettuali e speciali</span>
          </label>
          <button className="iu-fas-office-refresh" type="button" onClick={() => setRefreshTick((value) => value + 1)} disabled={competenceComune.trim().length < 2 || lookupLoading}>
            <Search size={15}/>{lookupLoading ? 'Verifica...' : 'Aggiorna'}
          </button>
        </div>
        {lookupError ? <p className="iu-fas-office-error">{lookupError}</p> : null}
        {lookupResult ? (
          <div className="iu-fas-office-picker-results" aria-live="polite">
            <div className="iu-fas-office-picker-results__summary">
              <strong>{lookupResult.metrics.find((metric) => metric.label === 'Comune')?.value || competenceComune}</strong>
              <span>{lookupResult.offices.length} uffici visualizzati</span>
            </div>
            {lookupResult.offices.map((office) => {
              const isCurrent = office.name.toLocaleLowerCase() === officeName.toLocaleLowerCase()
              return (
                <article className={`iu-fas-office-pick-card ${isCurrent ? 'is-selected' : ''}`} key={office.id}>
                  <div>
                    <span><Landmark size={14}/>{office.typeLabel}</span>
                    <strong>{office.name}</strong>
                    <small>{compactMeta([office.city, office.pec, officeCodeMeta(office)]) || 'Ufficio presente nella fonte territoriale.'}</small>
                  </div>
                  <button type="button" onClick={() => applyOffice(office)}>
                    <CheckCircle2 size={15}/>{isCurrent ? 'Applicato' : 'Usa nel fascicolo'}
                  </button>
                </article>
              )
            })}
            {lookupResult.warnings.length ? <p className="iu-fas-office-warning">{lookupResult.warnings[0]}</p> : null}
          </div>
        ) : competenceComune.trim().length >= 2 && lookupLoading ? (
          <p className="iu-fas-field-help">Verifica degli uffici competenti in corso...</p>
        ) : (
          <small className="iu-fas-field-help">Scrivi il Comune per ricevere gli uffici territorialmente competenti e applicare quello corretto al fascicolo.</small>
        )}
      </section>
    </div>
  )
}

function PraticheCollegateField({ data }:{data:FascicoloFormData}) {
  const initialCode = getValue(data, 'codiceOggettoPst')
  const [selectedCode, setSelectedCode] = useState(initialCode)
  useEffect(() => setSelectedCode(initialCode), [initialCode])
  const selected = findPraticaCollegata(selectedCode)
  const currentProcedure = selected?.label || getValue(data, 'procedureType')
  const currentArea = selected?.area || getValue(data, 'practiceArea')
  const source = codiceOggettoPstSource(selectedCode)
  return (
    <div className="iu-fas-field iu-fas-field--wide iu-fas-catalog-field">
      <CodiceOggettoPstSearch
        name="codice_oggetto_pst"
        id="pratiche-collegate"
        label={NUOVO_FASCICOLO_LABELS.fields.praticheCollegate}
        value={selectedCode}
        help="Scegli dall’elenco ufficiale. La scelta resta modificabile finché non viene generata o inviata la busta."
        onChange={(codice) => setSelectedCode(codice)}
      />
      <input type="hidden" name="tipo_procedimento" value={currentProcedure}/>
      <input type="hidden" name="area_pratica" value={currentArea}/>
      <input type="hidden" name="fonte_codice_oggetto" value={selectedCode ? source.fonteCodiceOggetto : ''}/>
      <input type="hidden" name="file_fonte_codice_oggetto" value={selectedCode ? source.fileFonteCodiceOggetto : ''}/>
      <small id="pratiche-collegate-help" className="iu-fas-field-help">
        La scelta viene conservata nel fascicolo e sarà usata nei passaggi di deposito quando il flusso lo richiede.
      </small>
    </div>
  )
}

function FascicoloGuardrailsPanel({ guardrails }: { guardrails?: FascicoloFormData['guardrails'] }) {
  if (!guardrails?.available) return null
  const modeLabel = guardrails.mode === 'opening' ? 'apertura fascicolo' : 'controllo pratica'
  const panelTitle = guardrails.title?.toLowerCase().includes('guardrail')
    ? 'Presidio apertura fascicolo'
    : guardrails.title || 'Presidio apertura fascicolo'
  return (
    <CollapsibleFormPanel title={panelTitle} subtitle={`${guardrails.channelLabel} - ${modeLabel}`} icon={<ShieldCheck size={17}/>}>
      <div className="iu-fas-checklist iu-fas-guardrails">
        <span><CheckCircle2 size={16}/> Il fascicolo resta il centro operativo. La Guida Pratica legge questi dati solo se decidi di usarla.</span>
        <span><Landmark size={16}/> Codice pratica: <strong>{guardrails.channelLabel}</strong></span>
        {guardrails.requiredOpeningFields.length ? <span><ClipboardCheck size={16}/> Campi minimi apertura: {guardrails.requiredOpeningFields.join(', ')}</span> : null}
        {guardrails.blocking.map((issue) => <span key={issue.code || issue.message} className="iu-fas-issue iu-fas-issue--block"><ShieldCheck size={16}/> {issue.message}</span>)}
        {guardrails.warnings.map((issue) => <span key={issue.code || issue.message} className="iu-fas-issue iu-fas-issue--warning"><Bell size={16}/> {issue.message}</span>)}
        {guardrails.nextStep?.href ? <a className="iu-fas-inline-link" href={guardrails.nextStep.href}>{guardrails.nextStep.label || 'Apri fascicolo'}</a> : null}
      </div>
    </CollapsibleFormPanel>
  )
}

function FascicoloVeloceUploadSections({ enabled }:{enabled:boolean}) {
  if (!enabled) return null
  return (
    <>
      <CollapsibleFormPanel title="Documenti iniziali" subtitle="Multicaricamento degli atti e degli allegati da inserire subito nel fascicolo" icon={<UploadCloud size={17}/>} className="iu-fas-form-panel--quick">
        <div className="iu-fas-upload-zone">
          <label htmlFor="documenti-fascicolo-veloce">
            <span><FileText size={16}/> Documenti del fascicolo</span>
            <input
              id="documenti-fascicolo-veloce"
              type="file"
              name="documenti_fascicolo"
              multiple
              accept=".pdf,.pdfa,.p7m,.doc,.docx,.odt,.rtf,.txt,.jpg,.jpeg,.png,.tif,.tiff,.xml,.zip,.rar,.7z"
            />
          </label>
          <small>Alla creazione saranno archiviati nella sezione documenti del fascicolo con origine apertura rapida.</small>
        </div>
      </CollapsibleFormPanel>
      <CollapsibleFormPanel title="Email da conservare" subtitle="Multicaricamento dei messaggi EML da collegare al fascicolo" icon={<Mail size={17}/>} className="iu-fas-form-panel--quick">
        <div className="iu-fas-upload-zone">
          <label htmlFor="email-fascicolo-veloce">
            <span><Mail size={16}/> Email in formato EML</span>
            <input
              id="email-fascicolo-veloce"
              type="file"
              name="email_fascicolo"
              multiple
              accept=".eml,message/rfc822"
            />
          </label>
          <small>Sono accettati solo file EML, utili per PEC, ricevute e comunicazioni da conservare nel fascicolo.</small>
        </div>
      </CollapsibleFormPanel>
    </>
  )
}

function FascicoloFormPage({ mode, id }:{mode:'new'|'edit'; id?:string}) {
  const [data, setData] = useState<FascicoloFormData>(emptyFascicoloForm)
  const [loading, setLoading] = useState(true)
  useBusyActivity(loading, 'Caricamento del fascicolo…')
  const [fascicoloVeloce, setFascicoloVeloce] = useState(false)
  const [tipoScelto, setTipoScelto] = useState(() => (mode === 'new' && typeof window !== 'undefined' ? (new URLSearchParams(window.location.search).get('tipo') || '').toUpperCase() : ''))
  const [bozzaNoteLex] = useState(() => {
    const hash = window.location.hash
    return new URLSearchParams(hash.startsWith('#lex-note?') ? hash.slice('#lex-note?'.length) : '')
  })
  useEffect(() => {
    if (window.location.hash.startsWith('#lex-note?')) {
      window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
    }
  }, [])
  const [refreshKey, setRefreshKey] = useState(0)
  useEffect(() => {
    let active = true
    setLoading(true)
    getFascicoloForm(mode === 'edit' ? id : undefined, window.location.search)
      .then((payload) => { if (active) setData(payload) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [id, mode, refreshKey])
  const testoNoteLex = bozzaNoteLex.get('note')
  const bozzaNoteCorrisponde = mode === 'edit' && id && getValue(data, 'id') === id && bozzaNoteLex.get('id') === id
  const bozzaNoteValida = bozzaNoteCorrisponde && bozzaNoteLex.get('revisione') === getValue(data, 'editRevision')
  const noteRegistrate = getValue(data, 'notes')
  let noteIniziali = noteRegistrate
  if (bozzaNoteValida && testoNoteLex && Array.from(testoNoteLex).length <= 500) {
    noteIniziali = bozzaNoteLex.get('operazione') === 'aggiungi' && noteRegistrate
      ? noteRegistrate + (noteRegistrate.endsWith('\n') ? '' : '\n') + testoNoteLex
      : testoNoteLex
  }
  const labels = NUOVO_FASCICOLO_LABELS
  // Nel penale la «controparte» non c'è: il procedimento si identifica con ufficio e registro del PDP.
  const tipoPenale = (tipoScelto || getValue(data, 'typeRaw') || getValue(data, 'type')).toUpperCase() === 'PENALE'
  const tipoAmministrativo = (tipoScelto || getValue(data, 'typeRaw') || getValue(data, 'type')).toUpperCase() === 'AMMINISTRATIVO'
  const tipoTributario = (tipoScelto || getValue(data, 'typeRaw') || getValue(data, 'type')).toUpperCase() === 'TRIBUTARIO'
  const subjectContextParams = new URLSearchParams()
  subjectContextParams.set('tab', 'soggetto')
  subjectContextParams.set('ruolo', 'CONTROPARTE')
  if (id) {
    subjectContextParams.set('id_fascicolo', id)
    subjectContextParams.set('next_url', `/fascicoli/${id}/modifica`)
  }
  const contextualSubjectHref = `/soggetti/nuovo?${subjectContextParams.toString()}`
  if (!loading && data.notFound) {
    return (
      <main className="iu-content iu-fascicoli-page">
        <EmptyState icon={<FolderOpen size={34}/>} title={data.requestError ? 'Dati fascicolo non caricati' : 'Fascicolo non trovato'} action={<Button href="/fascicoli">Torna ai fascicoli</Button>}>
          {data.requestError || 'Il fascicolo non è disponibile o non hai i permessi per modificarlo.'}
        </EmptyState>
      </main>
    )
  }
  return (
    <main className="iu-content iu-fascicoli-page iu-fascicolo-form-page">
      <section className="iu-fas-hero">
        <div><span className="iu-fas-eyebrow">{mode === 'edit' ? <Edit3 size={16}/> : <FolderPlus size={16}/>} {mode === 'edit' ? 'Modifica fascicolo' : labels.title}</span><h1>{mode === 'edit' ? getValue(data, 'title') || 'Modifica fascicolo' : labels.title}</h1><p>{mode === 'edit' ? 'Aggiorna dati principali, procedimento e annotazioni operative.' : labels.subtitle}</p></div>
        <div className="iu-fas-hero__actions"><Button href={data.detailHref || data.backHref}><ArrowLeft size={15}/> {mode === 'edit' ? 'Fascicolo' : 'Fascicoli'}</Button></div>
      </section>
      {loading ? <p className="iu-empty">Caricamento dati fascicolo...</p> : null}
      {data.correction?.active ? <section className="iu-fas-correction"><Badge tone="primary">Correzione</Badge><div><strong>{data.correction.title}</strong><span>{data.correction.help}</span></div></section> : null}
      {!loading ? <section className="iu-fas-form-layout">
        <JsonPostForm key={`${mode}-${id || 'new'}-${data.generatedAt || getValue(data, 'id') || 'ready'}`} className="iu-fas-form" action={data.action || (mode === 'edit' && id ? `/fascicoli/${encodeURIComponent(id)}/modifica` : '/fascicoli/nuovo')} redirectTo={data.detailHref || data.backHref} conflictHref={mode === 'edit' && id ? `/fascicoli/${encodeURIComponent(id)}/modifica` : undefined} encType="multipart/form-data">
          {mode === 'edit' ? <input type="hidden" name="base_revision" value={getValue(data, 'editRevision')}/> : null}
          {mode === 'new' ? <><input type="hidden" name="source_preventivo" value={data.query.source_preventivo || ''}/><input type="hidden" name="source_conferimento" value={data.query.source_conferimento || ''}/><input type="hidden" name="from_page" value={data.query.from_page || ''}/></> : null}
          <CollapsibleFormPanel title={labels.sections.datiGenerali} subtitle="Pratica, oggetto, stato e date principali" icon={<FolderOpen size={17}/>}>
            <div className="iu-fas-form-grid">
              <Field label={labels.fields.pratica} name="titolo" defaultValue={getValue(data, 'title')} required placeholder="es. Rossi c/ Bianchi - Inadempimento contrattuale"/>
              <Field label={labels.fields.rifCartaceo} name="riferimento_cartaceo" defaultValue={getValue(data, 'riferimentoCartaceo')}/>
              <SelectField label="Tipo fascicolo" name="tipo" options={data.types} defaultValue={tipoScelto || getValue(data, 'typeRaw') || getValue(data, 'type').toUpperCase()} required onChange={setTipoScelto}/>
              <StatoPraticaField data={data}/>
              <Field label={labels.fields.dataApertura} name="data_apertura" type="date" defaultValue={getValue(data, 'dataAperturaIso') || formatDateInputIt(new Date())}/>
              <Field label={labels.fields.dataArchiviazione} name="data_chiusura" type="date" defaultValue={getValue(data, 'dataChiusuraIso')}/>
              <TextAreaField label={labels.fields.oggettoPratica} name="oggetto" defaultValue={getValue(data, 'object') || getValue(data, 'subtitle')} rows={2} required={fascicoloVeloce}/>
              <label className="iu-fas-check-field"><input type="checkbox" name="personalizzabile" value="1" defaultChecked={getBoolValue(data, 'personalizzabile')}/><span>{labels.fields.personalizzabile}</span></label>
              <PraticheCollegateField data={data}/>
              {mode === 'new' ? (
                <label className="iu-fas-check-field iu-fas-check-field--wide" htmlFor="fascicolo-veloce">
                  <input id="fascicolo-veloce" type="checkbox" name="fascicolo_veloce" value="1" checked={fascicoloVeloce} onChange={(event) => setFascicoloVeloce(event.currentTarget.checked)} aria-controls="documenti-fascicolo-veloce email-fascicolo-veloce"/>
                  <span>Fascicolo Veloce</span>
                  <small>Attiva caricamento iniziale di documenti ed email e, se serve, apre il controllo deposito assistito separato dalla Guida Pratica.</small>
                </label>
              ) : null}
            </div>
          </CollapsibleFormPanel>
          <CollapsibleFormPanel title="Parti" subtitle="Cliente, controparte e attore principale" icon={<UsersRound size={17}/>}>
            <div className="iu-fas-form-grid">
              <ClientChoiceField data={data}/>
              <CounterpartyFields
                data={data}
                required={fascicoloVeloce && !tipoPenale}
                fascicoloId={mode === 'edit' ? id : undefined}
                onSubjectLinked={() => setRefreshKey((value) => value + 1)}
              />
              {mode === 'edit' && id ? (
                <div className="iu-fas-party-context iu-fas-field--wide">
                  <div>
                    <strong>Altre parti processuali</strong>
                    <span>Per testimoni, CTU o altri ruoli apri la scheda completa del soggetto e rientra qui.</span>
                  </div>
                  <a className="iu-fas-inline-link" href={contextualSubjectHref}><Plus size={14}/> Scheda soggetto completa</a>
                </div>
              ) : (
                <a className="iu-fas-inline-link" href={contextualSubjectHref} target="_blank" rel="noreferrer"><Plus size={14}/> Nuovo soggetto</a>
              )}
            </div>
          </CollapsibleFormPanel>
          <CollapsibleFormPanel title={labels.sections.identificazioneGiudiziale} subtitle="Autorità, numero di ruolo e riferimenti dell'ufficio" icon={<Landmark size={17}/>}>
            <div className="iu-fas-form-grid">
              <JudicialOfficeField data={data} required={fascicoloVeloce}/>
              <Field label={labels.fields.numeroRuolo} name="numero_rg" defaultValue={getValue(data, 'numeroRg')}/>
              <Field label="Anno iscrizione" name="anno_rg" type="number" defaultValue={getValue(data, 'annoRg') || new Date().getFullYear()}/>
              <Field label="Sezione" name="sezione" defaultValue={getValue(data, 'section')}/>
              <Field label="Ruolo di sezione" name="ruolo_sezione" defaultValue={getValue(data, 'sectionRole')}/>
              <Field label={labels.fields.istruttorePmGip} name="istruttore_pm_gip" defaultValue={getValue(data, 'istruttorePmGip') || getValue(data, 'judge')}/>
              <Field label={labels.fields.cancelliere} name="cancelliere" defaultValue={getValue(data, 'cancelliere')}/>
              <Field label={labels.fields.ctu} name="ctu" defaultValue={getValue(data, 'ctu')}/>
              <Field label={labels.fields.ctp} name="ctp" defaultValue={getValue(data, 'ctp')}/>
              <Field label="Numero attori o ricorrenti" name="numero_attori" type="number" defaultValue={getValue(data, 'claimantsCount')} min="0" step="1" inputMode="numeric"/>
              <Field label="Numero convenuti o resistenti" name="numero_convenuti" type="number" defaultValue={getValue(data, 'respondentsCount')} min="0" step="1" inputMode="numeric"/>
              <Field label="Numero CCI" name="numero_cci" defaultValue={getValue(data, 'cciNumber')}/>
              <Field label="Valore causa (€)" name="valore_causa" type="number" defaultValue={getValue(data, 'valueRaw') || getValue(data, 'value')} placeholder="0,00" step="0.01" min="0" inputMode="decimal"/>
              <Field label="Compenso pattuito (€)" name="compenso_pattuito" type="number" defaultValue={getValue(data, 'agreedFeeRaw') || getValue(data, 'agreedFee')} readOnly={Boolean(getValue(data, 'agreedFee'))} step="0.01" min="0" inputMode="decimal"/>
              <Field label="Valore preventivato (€)" name="valore_preventivato" type="number" defaultValue={getValue(data, 'quotedValueRaw') || getValue(data, 'quotedValue')} readOnly={Boolean(getValue(data, 'quotedValue'))} step="0.01" min="0" inputMode="decimal"/>
              <input type="hidden" name="id_pratica" value={getValue(data, 'practiceId')}/>
              <input type="hidden" name="procedura_operativa_codice" value={getValue(data, 'proceduraOperativaCodice')}/>
              <Field label="Data prima udienza / comparizione" name="data_prima_udienza" type="date" defaultValue={getValue(data, 'firstHearingIso') || getValue(data, 'firstHearing')}/>
              <Field label="Data notificazione citazione" name="data_notifica_citazione" type="date" defaultValue={getValue(data, 'citationNotificationIso') || getValue(data, 'citationNotification')}/>
            </div>
          </CollapsibleFormPanel>
          {mode === 'new' && tipoPenale ? (
            <CollapsibleFormPanel title="Procedimento penale (PDP)" subtitle="Ufficio, registro e soggetti come li chiede il Portale Deposito atti Penali" icon={<Landmark size={17}/>}>
              <div className="iu-fas-form-grid">
                <ProcedimentoPdpApertura annoPredefinito={String(new Date().getFullYear())}/>
              </div>
            </CollapsibleFormPanel>
          ) : null}
          {mode === 'new' && tipoAmministrativo ? (
            <CollapsibleFormPanel title="Procedimento amministrativo (PAT)" subtitle="Sede, tipo di ricorso e contributo come li chiede il Formweb del Portale dell’Avvocato" icon={<Landmark size={17}/>}>
              <div className="iu-fas-form-grid">
                <PatApertura/>
              </div>
            </CollapsibleFormPanel>
          ) : null}
          {mode === 'new' && tipoTributario ? (
            <CollapsibleFormPanel title="Procedimento tributario (PTT)" subtitle="Corte, atto impugnato, valore della lite e notifica del ricorso come li chiede la nota di iscrizione a ruolo" icon={<Landmark size={17}/>}>
              <div className="iu-fas-form-grid">
                <PttApertura/>
              </div>
            </CollapsibleFormPanel>
          ) : null}
          <CollapsibleFormPanel title={labels.sections.annotazioni} subtitle="Referente, dominus e note operative" icon={<BriefcaseBusiness size={17}/>}>
            <div className="iu-fas-form-grid">
              <Field label="Avvocato referente" name="avvocato_referente" defaultValue={getValue(data, 'leadLawyer')}/>
              <Field label="Avvocato dominus" name="avvocato_dominus" defaultValue={getValue(data, 'dominus')}/>
              <Field label="Avvocato della controparte" name="avvocato_controparte" defaultValue={getValue(data, 'opposingLawyer')}/>
              <Field label="Qualifica processuale del titolare" name="qualifica_giudiziale_titolare" defaultValue={getValue(data, 'holderRole')}/>
              <Field label="Gruppo fascicolo" name="nome_gruppo" defaultValue={getValue(data, 'groupName')} placeholder="es. Contenzioso lavoro"/>
              <Field label="Collegamento cartella esterna" name="link_cartella_esterna" defaultValue={getValue(data, 'externalFolderLink')} placeholder="Percorso o collegamento"/>
              <Field label="Campo personalizzato 1" name="testo_personalizzabile_1" defaultValue={getValue(data, 'customText1')}/>
              <Field label="Campo personalizzato 2" name="testo_personalizzabile_2" defaultValue={getValue(data, 'customText2')}/>
              {bozzaNoteCorrisponde && !bozzaNoteValida ? <p role="status">Il fascicolo è cambiato dopo la proposta di Lex. Verifica le note attuali.</p> : null}
              <TextAreaField label={labels.fields.annotazioni} name="note" defaultValue={noteIniziali} rows={4}/>
            </div>
          </CollapsibleFormPanel>
          {mode === 'new' ? <FascicoloVeloceUploadSections enabled={fascicoloVeloce}/> : null}
          <div className="iu-fas-form-actions"><button className="iu-fas-submit" type="submit"><CheckCircle2 size={16}/> {mode === 'edit' ? 'Salva modifiche' : 'Crea fascicolo'}</button><a href={data.detailHref || data.backHref}>Annulla</a></div>
        </JsonPostForm>
        <aside className="iu-fas-form-side">
          <FascicoloGuardrailsPanel guardrails={data.guardrails} />
          {data.workflow ? <CollapsibleFormPanel title="Apertura pratica guidata" icon={<Sparkles size={17}/>}><div className="iu-fas-workflow-box"><div>{data.workflow.badges.map((badge) => <Badge tone="primary" key={badge}>{badge}</Badge>)}</div><p>{data.workflow.summary}</p>{data.workflow.values.map((item) => <span key={item.label}><strong>{item.label}</strong>{item.value}</span>)}<ul>{data.workflow.checklist.map((item) => <li key={item}>{item}</li>)}</ul></div></CollapsibleFormPanel> : null}
          <CollapsibleFormPanel title="Contesto fascicolo" icon={<BadgeCheck size={17}/>}><div className="iu-fas-help"><p><strong>RG</strong>: numero assegnato dall'ufficio quando la pratica è iscritta.</p><p><strong>Sezione</strong>: sezione competente, utile per filtri, udienze e notifiche.</p><p><strong>Valore causa</strong>: alimenta compensi, quadro economico e controllo incassi.</p></div></CollapsibleFormPanel>
          <CollapsibleFormPanel title="Guida Pratica facoltativa" icon={<ListChecks size={17}/>}><div className="iu-fas-help"><p>Dopo il salvataggio rientri nel fascicolo. Da lì puoi aprire Guida Pratica, documenti o deposito solo quando ti serve.</p></div></CollapsibleFormPanel>
        </aside>
      </section> : null}
      <FloatingLex context="fascicolo-form" title="Lex AI fascicolo" body="Posso aiutarti a completare oggetto, tipo procedimento, checklist iniziale, scadenze e dati mancanti prima della creazione o modifica." primaryHref="#lex" primaryLabel="Apri Lex fascicolo" secondaryHref="/fascicoli" secondaryLabel="Torna ai fascicoli" />
    </main>
  )
}

function KvGrid({ items }:{items:KeyValue[]}) {
  return <div className="iu-fas-kv-grid">{items.map((item) => {
    const value = String(item.value || '')
    const sizeClass = value.length > 34 ? 'iu-fas-kv-grid__item--full' : value.length > 18 ? 'iu-fas-kv-grid__item--wide' : ''
    return <div key={`${item.label}-${item.value}`} className={sizeClass || undefined}><span>{item.label}</span>{item.href ? <a href={item.href} className={item.mono ? 'mono' : ''}>{item.value || 'n.d.'}</a> : <strong className={item.mono ? 'mono' : ''}>{item.value || 'n.d.'}</strong>}</div>
  })}</div>
}

/** Date del portale: solo i valori ISO si convertono (gg/mm/aaaa resta com'è, mai riletto all'americana). */
function snapshotDateLabel(value: string | undefined, withTime = false): string {
  const raw = String(value || '').trim()
  if (!raw) return withTime ? '' : 'n.d.'
  if (!/^\d{4}-\d{2}-\d{2}/.test(raw)) return raw
  return withTime && /T\d{2}:\d{2}/.test(raw) ? formatDateTimeIt(raw, raw) : formatDateIt(raw, raw)
}

/** Stato del portale all'acquisizione: le chiavi tecniche («IMPORTATO») diventano testo italiano. */
function portalStateLabel(value: string | undefined): string {
  const raw = String(value || '').trim()
  if (!raw) return 'n.d.'
  const labels: Record<string, string> = { IMPORTATO: 'Importato dal portale', SINCRONIZZATO: 'Allineato al portale', LOCALE: 'Solo dati dello studio' }
  if (labels[raw.toUpperCase()]) return labels[raw.toUpperCase()]
  if (!/^[A-Z0-9_]+$/.test(raw)) return raw
  const words = raw.replace(/_/g, ' ').toLowerCase()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function SourceSnapshotPanel({ fascicolo }:{fascicolo:FascicoloFull}) {
  const snapshot = fascicolo.sourceSnapshot
  const counts = snapshot.counts || {}
  const hasSnapshot = Boolean(snapshot.portale || snapshot.externalId || Object.values(counts).some((value) => Number(value || 0) > 0))
  if (!hasSnapshot) return null
  const items: KeyValue[] = [
    { label: 'Portale', value: snapshot.portale || fascicolo.source || 'n.d.' },
    { label: 'Riferimento', value: snapshot.externalId || fascicolo.sourceExternalId || 'n.d.', mono: true },
    { label: 'Ufficio', value: [snapshot.ufficioNome, snapshot.ufficioCodice].filter(Boolean).join(' - ') || fascicolo.court || 'n.d.' },
    { label: 'Procedimento', value: snapshot.procedimento || fascicolo.procedureType || 'n.d.' },
    { label: 'Stato portale all’acquisizione', value: portalStateLabel(snapshot.stato || fascicolo.syncStatus) },
    { label: 'Data iscrizione', value: snapshotDateLabel(snapshot.dataIscrizione) },
    { label: 'Data udienza', value: snapshotDateLabel(snapshot.dataUdienza) },
    { label: 'Dati letti', value: [countIt(Number(counts.parti || 0), 'parte', 'parti'), countIt(Number(counts.documenti || 0), 'documento', 'documenti'), countIt(Number(counts.depositi || 0), 'deposito', 'depositi'), countIt(Number(counts.eventi || 0), 'evento', 'eventi')].join(', ') },
  ]
  const names = [...snapshot.parti, ...snapshot.controparti]
  return (
    <div className="iu-fas-source-panel">
      <header><Landmark size={16}/><strong>Fonte telematica acquisita</strong><span>{snapshotDateLabel(snapshot.acquisitoIl || fascicolo.lastSyncAt, true) || 'ultimo allineamento registrato'}</span></header>
      <KvGrid items={items}/>
      {snapshot.oggetto ? <p>{snapshot.oggetto}</p> : null}
      {names.length ? <div className="iu-fas-source-parties">{names.map((name) => <span key={name}>{name}</span>)}</div> : null}
    </div>
  )
}

function RegistroSyncButton({ fascicoloId, lastSyncAt }:{fascicoloId:string; lastSyncAt?:string}) {
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [message, setMessage] = useState('')
  const [tone, setTone] = useState<'info'|'success'|'warning'|'danger'>('info')
  const run = async () => {
    setBusy(true)
    setMessage('Interrogazione del registro di cancelleria in corso...')
    setTone('info')
    try {
      const response = await fetch(`/fascicoli/${encodeURIComponent(fascicoloId)}/sincronizza-registro`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      })
      const payload = await response.json() as { ok?:boolean; message?:string; requires_local_signer?:boolean; rg_mancante?:boolean }
      setMessage(payload.message || (payload.ok ? 'Registro allineato.' : 'Allineamento non riuscito.'))
      setTone(payload.ok ? 'success' : payload.requires_local_signer || payload.rg_mancante ? 'warning' : 'danger')
      if (payload.ok) setTimeout(() => window.location.reload(), 900)
    } catch {
      setMessage('Registro non raggiungibile in questo momento.')
      setTone('danger')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="iu-fas-registro-sync">
      <button type="button" onClick={run} disabled={busy} className="iu-fas-registro-sync__btn">
        <RefreshCw size={15}/> {busy ? 'Aggiornamento...' : 'Aggiorna dal registro'}
      </button>
      <span className="iu-fas-registro-sync__meta">{lastSyncAt ? `Registro aggiornato al ${lastSyncAt}` : 'Mai allineato dal registro'}</span>
      {message ? <p className={`iu-fas-registro-sync__msg iu-fas-registro-sync__msg--${tone}`}>{message}</p> : null}
    </div>
  )
}

type RegistroDifferenza = { id:string; tipo:string; messaggio:string; rilevataIl:string }

function RegistroCancelleriaPanel({ fascicoloId }:{fascicoloId:string}) {
  const [differenze, setDifferenze] = useState<RegistroDifferenza[]>([])
  const [monitorato, setMonitorato] = useState(false)
  const [expanded, setExpanded] = useState(false)
  useEffect(() => {
    fetch(`/api/v1/ui/fascicoli/${encodeURIComponent(fascicoloId)}/registro-cancelleria`, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then((response) => response.ok ? response.json() : {})
      .then((payload: { monitorato?: boolean; differenze?: RegistroDifferenza[] }) => {
        setMonitorato(Boolean(payload.monitorato))
        setDifferenze(Array.isArray(payload.differenze) ? payload.differenze.filter((d) => d && d.messaggio) : [])
      })
      .catch(() => {})
  }, [fascicoloId])
  if (!monitorato && !differenze.length) return null
  const visibili = expanded ? differenze : differenze.slice(0, 3)
  return (
    <div className="iu-fas-registro-diff" aria-label="Storico variazioni dal registro di cancelleria">
      <header>
        <span><Landmark size={14}/> Variazioni dal registro</span>
        {differenze.length ? <em>{differenze.length} rilevate</em> : <em>nessuna variazione dalle letture</em>}
      </header>
      {visibili.length ? (
        <ul>
          {visibili.map((diff) => (
            <li key={diff.id} className={`iu-fas-registro-diff__item--${diff.tipo}`}>
              <span>{diff.messaggio}</span>
              <small>{formatDateTimeIt(diff.rilevataIl, '')}</small>
            </li>
          ))}
        </ul>
      ) : null}
      {differenze.length > 3 ? (
        <button type="button" onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Mostra meno' : `Mostra tutte (${differenze.length})`}
        </button>
      ) : null}
    </div>
  )
}

type RegistroRgCandidate = { numeroRg:string; annoRg:number; ufficio:string; oggetto:string; parti:string }

function RegistroRgSearch({ fascicoloId }:{fascicoloId:string}) {
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [message, setMessage] = useState('')
  const [candidates, setCandidates] = useState<RegistroRgCandidate[]>([])
  const search = async () => {
    setBusy(true); setMessage('Ricerca nel registro di cancelleria...'); setCandidates([])
    try {
      const response = await fetch(`/fascicoli/${encodeURIComponent(fascicoloId)}/cerca-rg-registro`, {
        method: 'POST', credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      })
      const payload = await response.json() as { ok?:boolean; message?:string; candidati?:RegistroRgCandidate[] }
      setMessage(payload.message || '')
      setCandidates(Array.isArray(payload.candidati) ? payload.candidati : [])
    } catch {
      setMessage('Registro non raggiungibile in questo momento.')
    } finally { setBusy(false) }
  }
  const attach = async (candidate: RegistroRgCandidate) => {
    setBusy(true); setMessage(`Aggancio RG ${candidate.numeroRg}/${candidate.annoRg}...`)
    try {
      const response = await fetch(`/fascicoli/${encodeURIComponent(fascicoloId)}/aggancia-rg`, {
        method: 'POST', credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ numeroRg: candidate.numeroRg, annoRg: candidate.annoRg }),
      })
      const payload = await response.json() as { ok?:boolean; message?:string }
      setMessage(payload.message || (payload.ok ? 'RG agganciato.' : 'Aggancio non riuscito.'))
      if (payload.ok) setTimeout(() => window.location.reload(), 900)
    } catch {
      setMessage('Aggancio non riuscito.')
    } finally { setBusy(false) }
  }
  return (
    <div className="iu-fas-registro-sync">
      <button type="button" onClick={search} disabled={busy} className="iu-fas-registro-sync__btn"><Search size={15}/> Cerca RG nel registro</button>
      <span className="iu-fas-registro-sync__meta">Cerca il fascicolo nel registro per parte e ufficio, poi aggancia il numero di ruolo.</span>
      {message ? <p className="iu-fas-registro-sync__msg iu-fas-registro-sync__msg--info">{message}</p> : null}
      {candidates.length ? (
        <ul className="iu-fas-rg-candidates">
          {candidates.map((c) => (
            <li key={`${c.numeroRg}-${c.annoRg}`}>
              <div><strong>RG {c.numeroRg}/{c.annoRg}</strong><span>{c.ufficio}</span>{c.oggetto ? <em>{c.oggetto}</em> : null}</div>
              <button type="button" onClick={() => attach(c)} disabled={busy}><CheckCircle2 size={14}/> Aggancia</button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

function DetailSection({
  id,
  title,
  icon,
  count,
  defaultOpen = false,
  open,
  onOpen,
  onToggle,
  children,
}:{
  id:string
  title:string
  icon:ReactNode
  count?:number
  defaultOpen?:boolean
  open?:boolean
  onOpen?:()=>void
  onToggle?:(open:boolean)=>void
  children:ReactNode
}) {
  const isControlled = typeof open === 'boolean'
  const detailsRef = useRef<HTMLDetailsElement | null>(null)
  const [internalOpen, setInternalOpen] = useState(defaultOpen)
  const actualOpen = isControlled ? Boolean(open) : internalOpen
  const [visited, setVisited] = useState(actualOpen)
  useEffect(() => { if (actualOpen) setVisited(true) }, [actualOpen])
  useEffect(() => {
    if (!isControlled && defaultOpen) setInternalOpen(true)
  }, [defaultOpen, isControlled])
  useEffect(() => {
    if (detailsRef.current && detailsRef.current.open !== actualOpen) {
      detailsRef.current.open = actualOpen
    }
  }, [actualOpen])
  return (
    <details ref={detailsRef} id={id} open={actualOpen} className="iu-fas-detail-section" onToggle={(event) => {
      const nextOpen = event.currentTarget.open
      if (!isControlled) {
        setInternalOpen(nextOpen)
      } else if (nextOpen !== actualOpen && detailsRef.current) {
        window.setTimeout(() => {
          if (detailsRef.current) detailsRef.current.open = actualOpen
        }, 0)
      }
      if (nextOpen) onOpen?.()
      onToggle?.(nextOpen)
    }}>
      <summary className="iu-fas-detail-section__summary">
        <span className="iu-fas-detail-section__icon">{icon}</span>
        <span className="iu-fas-detail-section__title">{title}</span>
        {typeof count === 'number' ? <span className="iu-fas-detail-section__count">{count}</span> : null}
        <ChevronDown className="iu-fas-detail-section__chevron" size={17}/>
      </summary>
      <div className="iu-fas-detail-section__body">{actualOpen || visited ? children : null}</div>
    </details>
  )
}

type FascicoloOfficeSearchRow = {
  comune: string
  result?: StudioRuntimeResult
  error?: string
}

function splitOfficeComuneQuery(value: string): string[] {
  const seen = new Set<string>()
  return value
    .split(/[\n,;]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .filter((item) => {
      const key = item.toLowerCase()
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
    .slice(0, 8)
}

function officeLookupDetailLabel(key: string): string {
  const labels: Record<string, string> = {
    avviso: 'Avviso',
    email: 'Email',
    fax: 'Fax',
    note: 'Note',
    orari: 'Orari',
    pec: 'PEC',
    ricevimento: 'Ricevimento',
    telefono: 'Telefono',
  }
  return labels[key] || key.replace(/_/g, ' ')
}

function FascicoloOfficeContact({ icon: Icon, label, value, onCopy }:{icon:LucideIcon; label:string; value:string; onCopy:(value:string,label:string)=>void}) {
  if (!value) return null
  return (
    <div className="iu-fas-office-contact">
      <Icon size={15}/>
      <strong>{label}</strong>
      <span>{value}</span>
      <button type="button" onClick={() => onCopy(value, label)} title={`Copia ${label}`}>
        <Copy size={14}/>
      </button>
    </div>
  )
}

function FascicoloOfficeDetailBlock({ title, details }:{title:string; details:Record<string, string>}) {
  const entries = Object.entries(details).filter(([, value]) => value)
  if (!entries.length) return null
  return (
    <section className="iu-fas-office-detail">
      <strong>{title}</strong>
      {entries.slice(0, 4).map(([key, value]) => (
        <p key={`${title}-${key}`}>
          <span>{officeLookupDetailLabel(key)}</span>
          <em>{value}</em>
        </p>
      ))}
    </section>
  )
}

function FascicoloOfficeCard({ office, onCopy }:{office:StudioRuntimeOffice; onCopy:(value:string,label:string)=>void}) {
  return (
    <article className={`iu-fas-office-card ${office.primary ? 'is-primary' : ''}`}>
      <header>
        <span><Landmark size={15}/>{office.typeLabel}</span>
        <strong>{office.name}</strong>
        <p><MapPin size={15}/>{[office.address, office.cap, office.city].filter(Boolean).join(' - ') || 'Sede non indicata'}</p>
      </header>
      <div className="iu-fas-office-card__contacts">
        <FascicoloOfficeContact icon={Phone} label="Telefono" value={office.phone} onCopy={onCopy}/>
        <FascicoloOfficeContact icon={Mail} label="Email" value={office.email} onCopy={onCopy}/>
        <FascicoloOfficeContact icon={ShieldAlert} label="PEC" value={office.pec} onCopy={onCopy}/>
        <FascicoloOfficeContact icon={Landmark} label="Sito" value={office.site} onCopy={onCopy}/>
      </div>
      <FascicoloOfficeDetailBlock title="Assistenza depositi telematici" details={office.assistenzaPct}/>
      <FascicoloOfficeDetailBlock title="Casellario" details={office.casellario}/>
      {office.notes ? <p className="iu-fas-office-note">{office.notes}</p> : null}
    </article>
  )
}

function FascicoloOfficeResultsWindow({ rows, loading }:{rows:FascicoloOfficeSearchRow[]; loading:boolean}) {
  const [copied, setCopied] = useState('')
  const copyValue = (value: string, label: string) => {
    if (!value) return
    if (navigator.clipboard?.writeText) void navigator.clipboard.writeText(value)
    setCopied(`${label} copiato`)
    window.setTimeout(() => setCopied(''), 1600)
  }
  if (loading && !rows.length) {
    return <section className="iu-fas-office-window" aria-live="polite"><p className="iu-empty">Ricerca uffici in corso...</p></section>
  }
  if (!rows.length) {
    return <section className="iu-fas-office-window is-empty"><p className="iu-empty">Inserisci uno o più Comuni per visualizzare qui gli uffici competenti.</p></section>
  }
  return (
    <section className="iu-fas-office-window" aria-live="polite">
      <header>
        <div>
          <span><Landmark size={15}/> Risultato ricerca</span>
          <strong>{rows.length === 1 ? rows[0].comune : `${rows.length} Comuni cercati`}</strong>
        </div>
        {copied ? <em>{copied}</em> : null}
      </header>
      <div className="iu-fas-office-result-list">
        {rows.map((row) => (
          <section className="iu-fas-office-result-group" key={row.comune}>
            <div className="iu-fas-office-result-group__head">
              <strong>{row.comune}</strong>
              {row.result ? <span>{row.result.offices.length} uffici visualizzati</span> : null}
            </div>
            {row.error ? <p className="iu-fas-office-error">{row.error}</p> : null}
            {row.result?.metrics.length ? (
              <div className="iu-fas-office-metrics">
                {row.result.metrics.slice(0, 4).map((metric) => (
                  <article key={`${row.comune}-${metric.label}`}>
                    <span>{metric.label}</span>
                    <strong>{metric.value}</strong>
                    {metric.note ? <small>{metric.note}</small> : null}
                  </article>
                ))}
              </div>
            ) : null}
            <div className="iu-fas-office-cards">
              {row.result?.offices.map((office) => <FascicoloOfficeCard office={office} onCopy={copyValue} key={`${row.comune}-${office.id}`}/>)}
            </div>
            {row.result && !row.result.offices.length ? <p className="iu-empty">Nessun ufficio trovato per il Comune indicato.</p> : null}
            {row.result?.warnings.length || row.result?.notes.length ? (
              <div className="iu-fas-office-notes">
                {[...row.result.warnings, ...row.result.notes].slice(0, 4).map((note) => <span key={`${row.comune}-${note}`}>{note}</span>)}
              </div>
            ) : null}
          </section>
        ))}
      </div>
    </section>
  )
}

function FascicoloUfficiCompetentiPanel({ fascicolo }:{fascicolo:FascicoloFull}) {
  const [query, setQuery] = useState('')
  const [includeSpeciali, setIncludeSpeciali] = useState(false)
  const [rows, setRows] = useState<FascicoloOfficeSearchRow[]>([])
  const [loading, setLoading] = useState(false)
  useBusyActivity(loading, 'Caricamento del fascicolo…')
  const [error, setError] = useState('')
  const currentOffice = fascicolo.court
  const search = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const comuni = splitOfficeComuneQuery(query)
    if (!comuni.length) {
      setError('Inserisci almeno un Comune.')
      setRows([])
      return
    }
    setLoading(true)
    setError('')
    setRows(comuni.map((comune) => ({ comune })))
    const token = csrfToken()
    const nextRows = await Promise.all(comuni.map(async (comune): Promise<FascicoloOfficeSearchRow> => {
      const body = new FormData()
      body.set('comune', comune)
      if (includeSpeciali) body.set('includi_speciali', '1')
      try {
        const response = await fetch('/api/v1/ui/strumenti-legali/uffici_competenti', {
          method: 'POST',
          credentials: 'same-origin',
          headers: {
            Accept: 'application/json',
            'X-Requested-With': 'XMLHttpRequest',
            ...(token ? { 'X-CSRFToken': token } : {}),
          },
          body,
        })
        const result = normaliseStudioRuntimeResult(await response.json().catch(() => ({})))
        if (!response.ok || !result.ok) {
          return { comune, error: result.message || 'Ricerca non riuscita.' }
        }
        return { comune, result }
      } catch (requestError) {
        return { comune, error: requestError instanceof Error ? requestError.message : 'Ricerca non riuscita.' }
      }
    }))
    setRows(nextRows)
    setLoading(false)
  }
  return (
    <div className="iu-fas-office-lookup">
      <header>
        <div>
          <span><MapPin size={15}/> Competenza territoriale</span>
          <strong>Uffici giudiziari per Comune</strong>
          <p>La ricerca resta dentro il fascicolo e avvia la verifica solo quando la richiedi.</p>
        </div>
        <Badge tone="success">Nel fascicolo</Badge>
      </header>
      <form className="iu-fas-office-form" onSubmit={search}>
        <label>
          <span>Comuni da cercare</span>
          <textarea value={query} onChange={(event) => setQuery(event.currentTarget.value)} rows={2} placeholder="Esempio: Taurianova, Palmi"/>
        </label>
        <label className="iu-fas-office-check">
          <input type="checkbox" checked={includeSpeciali} onChange={(event) => setIncludeSpeciali(event.currentTarget.checked)}/>
          <span>Mostra anche uffici distrettuali e speciali</span>
        </label>
        <button type="submit" disabled={loading}><Search size={15}/>{loading ? 'Ricerca...' : 'Cerca uffici'}</button>
      </form>
      {currentOffice ? <p className="iu-fas-office-current"><strong>Ufficio nel fascicolo</strong><span>{currentOffice}</span></p> : null}
      {error ? <p className="iu-fas-office-error">{error}</p> : null}
      <FascicoloOfficeResultsWindow rows={rows} loading={loading}/>
    </div>
  )
}

type PreviewDocument = { name: string; url: string; downloadUrl: string; objectUrl?: string; mobileUrl?: string; operational?: boolean }
type LazySectionStatus = 'idle' | 'loading' | 'loaded' | 'error'
type EmbeddedRecordKind = 'cliente' | 'soggetti' | 'pagopa'
type EmbeddedRecordState = { kind: EmbeddedRecordKind; title: string; href: string; externalHref?: string }
type FascicoloContextMenuState = { x: number; y: number }

type PagoPaPrefillOutcome = {
  status: 'idle' | 'waiting' | 'filled' | 'partial' | 'blocked'
  message: string
}

function shouldUseNativeContextMenu(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  return Boolean(target.closest('input, textarea, select, [contenteditable="true"], .iu-fas-preview-modal, .iu-fas-document-flow-modal, .iu-fas-context-menu, .iu-fas-contributo-modal, .iu-fas-economic-control-modal'))
}

function clampFascicoloContextMenuPosition(x: number, y: number): FascicoloContextMenuState {
  if (typeof window === 'undefined') return { x, y }
  const menuWidth = 348
  const menuHeight = Math.min(620, window.innerHeight * 0.86)
  const margin = 12
  return {
    x: Math.max(margin, Math.min(x, window.innerWidth - menuWidth - margin)),
    y: Math.max(margin, Math.min(y, window.innerHeight - Math.min(menuHeight, window.innerHeight - margin * 2) - margin)),
  }
}

const emptyLazySections: Record<FascicoloDetailSection, LazySectionStatus> = {
  documenti: 'idle',
  attivita: 'idle',
  scadenze: 'idle',
  depositi: 'idle',
  regia: 'idle',
  relata: 'idle',
  audit: 'idle',
  lex: 'idle',
}

/** Il dettaglio iniziale con i campi delle sezioni già arrivate dalla loro chiamata, che restano quelli. */
function conservaSezioniCaricate(payload: FascicoloDetailData, current: FascicoloDetailData, loaded: Set<FascicoloDetailSection>): FascicoloDetailData {
  if (!loaded.size) return payload
  const next: FascicoloDetailData = { ...payload, quickCounts: { ...current.quickCounts, ...payload.quickCounts } }
  next.notificationCommunicationIds ??= current.notificationCommunicationIds
  if (loaded.has('documenti')) { next.documents = current.documents; next.lexIndexing = current.lexIndexing }
  if (loaded.has('attivita')) { next.activities = current.activities; next.technicalEvents = current.technicalEvents; next.requests = current.requests }
  if (loaded.has('scadenze')) { next.deadlines = current.deadlines; next.appointments = current.appointments; next.documentPresidio = current.documentPresidio }
  if (loaded.has('scadenze') || loaded.has('depositi') || loaded.has('relata')) next.operationalPresidio = current.operationalPresidio
  if (loaded.has('depositi')) { next.deposits = current.deposits; next.cancelleriaMessages = current.cancelleriaMessages }
  if (loaded.has('depositi') || loaded.has('regia')) next.depositCatalog = current.depositCatalog
  if (loaded.has('regia')) next.regia = current.regia
  if (loaded.has('relata')) next.notificationRelata = current.notificationRelata
  if (loaded.has('audit')) next.auditTrail = current.auditTrail
  if (loaded.has('lex')) next.lexIndexing = current.lexIndexing
  return next
}

function initialDetailIncludesFromHash(): FascicoloDetailSection[] {
  if (typeof window === 'undefined') return []
  const section = lazySectionForDetailHash(currentDetailHashSectionId())
  if (section === 'scadenze') return ['scadenze', 'documenti']
  return section ? [section] : []
}

function currentDetailHashSectionId(): string {
  if (typeof window === 'undefined') return ''
  const hash = window.location.hash
  if (hash.startsWith('#attivita?')) return 'attivita'
  if (hash.startsWith('#gestione?')) return 'gestione'
  if (hash.startsWith('#soggetti?')) return 'soggetti'
  if (hash.startsWith('#ctu?')) return 'ctu'
  if (hash.startsWith('#mediazione?')) return 'mediazione'
  if (hash.startsWith('#penale-pdp?')) return 'penale-pdp'
  if (hash.startsWith('#sezione-deposito?')) return 'sezione-deposito'
  return decodeURIComponent(hash.replace(/^#/, ''))
}

function lazySectionForDetailHash(sectionId: string): FascicoloDetailSection | undefined {
  switch (sectionId) {
    case 'documenti':
      return 'documenti'
    case 'attivita':
    case 'avanzamento':
      return 'attivita'
    case 'udienze':
      return 'scadenze'
    case 'cancelleria':
      return 'depositi'
    case 'sezione-termini':
      return 'scadenze'
    case 'presidio-fascicolo':
    case 'cabina-regia':
    case 'regia-operativa':
    case 'sezione-deposito':
    case 'sezione-economia':
    case 'presidio-economico':
    case 'economia':
      return 'regia'
    case 'relata-notifica':
      return 'relata'
    case 'audit':
      return 'audit'
    default:
      return undefined
  }
}

function mobilePreviewUrl(url: string): string {
  if (!url || !url.includes('/documenti/') || !url.includes('/visualizza')) return ''
  try {
    const parsed = new URL(url, typeof window !== 'undefined' ? window.location.origin : 'http://localhost')
    parsed.searchParams.set('viewer', 'mobile')
    return `${parsed.pathname}${parsed.search}${parsed.hash}`
  } catch {
    const separator = url.includes('?') ? '&' : '?'
    return `${url}${separator}viewer=mobile`
  }
}

function documentRotationSaveUrl(url: string): string {
  if (!url) return ''
  try {
    const parsed = new URL(url, typeof window !== 'undefined' ? window.location.origin : 'http://localhost')
    if (typeof window !== 'undefined' && parsed.origin !== window.location.origin) return ''
    const match = parsed.pathname.match(/^\/fascicoli\/([^/]+)\/documenti\/([^/]+)\/(?:visualizza|scarica)$/)
    if (!match) return ''
    return `/fascicoli/${encodeURIComponent(match[1])}/documenti/${encodeURIComponent(match[2])}/ruota`
  } catch {
    return ''
  }
}

function downloadDocumentFile(downloadUrl: string, fallbackName: string): string {
  const href = downloadUrl.trim()
  if (!href) throw new Error('Download non disponibile: manca il collegamento al documento.')
  const filename = fallbackName.replace(/[\\/:*?"<>|]/g, '_').trim() || 'documento'
  const anchor = document.createElement('a')
  // Il browser usa direttamente la route interna autorizzata: il lettore non
  // dipende da fetch/blob e il download conserva il nome dato dal server.
  anchor.href = href
  anchor.download = filename
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  return filename
}

function isInternalDocumentDownload(value: string): boolean {
  try {
    const url = new URL(value, window.location.origin)
    return url.origin === window.location.origin && /^\/fascicoli\/[^/]+\/documenti\/[^/]+\/scarica$/.test(url.pathname)
  } catch {
    return false
  }
}

function DocumentDownloadAction({ downloadUrl, name, onDone, onError }:{downloadUrl:string; name:string; onDone:(message?:string)=>void; onError:(message:string)=>void}) {
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const download = async () => {
    if (busy) return
    setBusy(true)
    try {
      const filename = await downloadDocumentFile(downloadUrl, name)
      onDone(`Download avviato per ${filename}.`)
    } catch (error) {
      onError(error instanceof Error ? error.message : 'Download non riuscito.')
    } finally {
      setBusy(false)
    }
  }
  return <button type="button" className="iu-fas-doc-action" onClick={() => void download()} disabled={busy} title="Scarica una copia locale del documento" aria-label={`Scarica ${name}`}><Download size={15}/><span>{busy ? 'Preparo…' : 'Scarica'}</span></button>
}

export function PdfPreviewModal({ preview, onClose, overDocumentFlow = false }:{preview:PreviewDocument | null; onClose:()=>void; overDocumentFlow?:boolean}) {
  const [expandedReader, setExpandedReader] = useState(false)
  const readerDrag = useReaderDrag(!expandedReader, preview?.url)
  useEffect(() => {
    setExpandedReader(false)
  }, [preview?.url])
  useEffect(() => {
    if (!expandedReader) return
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); setExpandedReader(false) }
    }
    let frameDocument: Document | null = null
    const attachFrame = () => {
      frameDocument?.removeEventListener('keydown', escape)
      try { frameDocument = iframeRef.current?.contentDocument || null } catch { frameDocument = null }
      frameDocument?.addEventListener('keydown', escape)
    }
    const frame = iframeRef.current
    attachFrame()
    frame?.addEventListener('load', attachFrame)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('keydown', escape)
      frame?.removeEventListener('load', attachFrame)
      frameDocument?.removeEventListener('keydown', escape)
    }
  }, [expandedReader])
  const [editorDirty, setEditorDirty] = useState(false)
  const [discardEditor, setDiscardEditor] = useState(false)
  const [editorSaving, setEditorSaving] = useState(false)
  useBusyActivity(editorSaving, 'Salvataggio del documento…')
  useEffect(() => { setEditorDirty(false); setDiscardEditor(false); setEditorSaving(false) }, [preview?.url])
  const [downloadState, setDownloadState] = useState('')
  const [downloading, setDownloading] = useState(false)
  useBusyActivity(downloading, 'Preparazione del download…')
  const [readerUrl, setReaderUrl] = useState('')
  const [readerDownloadUrl, setReaderDownloadUrl] = useState('')
  const [readerName, setReaderName] = useState('')
  const [rotation, setRotation] = useState(0)
  const [savingRotation, setSavingRotation] = useState(false)
  useBusyActivity(savingRotation, 'Salvataggio dell’orientamento…')
  const iframeRef = useRef<HTMLIFrameElement | null>(null)
  const rotationSaveUrl = documentRotationSaveUrl(readerUrl || preview?.url || readerDownloadUrl || preview?.downloadUrl || '')
  const normalizedRotation = ((rotation % 360) + 360) % 360
  const startDownload = useCallback(async (downloadUrl = preview?.downloadUrl || '', fallbackName = preview?.name || 'documento') => {
    if (downloading || !downloadUrl) return false
    setDownloading(true)
    setDownloadState('')
    try {
      const filename = await downloadDocumentFile(downloadUrl, fallbackName)
      setDownloadState(`Download avviato: ${filename}.`)
      return true
    } catch (error) {
      setDownloadState(error instanceof Error ? error.message : 'Download non riuscito.')
      return false
    } finally {
      setDownloading(false)
    }
  }, [downloading, preview?.downloadUrl, preview?.name])

  const pushRotationToReader = useCallback((value = normalizedRotation) => {
    try {
      iframeRef.current?.contentWindow?.postMessage(
        { type: 'iusentra.document.setRotation', rotation: value },
        window.location.origin,
      )
    } catch {
      // Se l'anteprima non è il lettore PDF interno, il comando resta innocuo.
    }
  }, [normalizedRotation])

  const rotatePreview = useCallback((delta: number) => {
    setRotation((value) => {
      const next = ((value + delta) % 360 + 360) % 360
      window.requestAnimationFrame(() => pushRotationToReader(next))
      setDownloadState(next ? `Documento ruotato a ${next} gradi. Premi “Salva rotazione” per registrare una copia nel fascicolo.` : '')
      return next
    })
  }, [pushRotationToReader])

  const saveRotation = useCallback(async () => {
    if (!rotationSaveUrl || !normalizedRotation || savingRotation) return
    setSavingRotation(true)
    setDownloadState('Salvataggio della copia ruotata nel fascicolo…')
    try {
      const response = await fetch(rotationSaveUrl, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          'X-Requested-With': 'XMLHttpRequest',
          'X-CSRFToken': csrfToken(),
        },
        body: JSON.stringify({ rotation: normalizedRotation }),
      })
      const payload = await response.json().catch(() => ({})) as {
        ok?: boolean
        messaggio?: string
        message?: string
        errore?: string
        nome?: string
        desktop_preview_url?: string
        preview_url?: string
        download_url?: string
      }
      if (!response.ok || payload.ok === false) {
        throw new Error(String(payload.messaggio || payload.errore || 'Rotazione non salvata.'))
      }
      if (payload.desktop_preview_url || payload.preview_url) setReaderUrl(String(payload.desktop_preview_url || payload.preview_url))
      if (payload.download_url) setReaderDownloadUrl(String(payload.download_url))
      if (payload.nome) setReaderName(String(payload.nome))
      setRotation(0)
      setDownloadState(String(payload.messaggio || payload.message || 'Copia ruotata salvata nel fascicolo.'))
    } catch (error) {
      setDownloadState(error instanceof Error ? error.message : 'Rotazione non salvata. Verifica il documento e riprova.')
    } finally {
      setSavingRotation(false)
    }
  }, [normalizedRotation, rotationSaveUrl, savingRotation])

  useEffect(() => {
    const objectUrl = preview?.objectUrl
    setReaderUrl(preview?.url || '')
    setReaderDownloadUrl(preview?.downloadUrl || '')
    setReaderName(preview?.name || '')
    setRotation(0)
    setDownloadState('')
    setDownloading(false)
    setSavingRotation(false)
    return () => {
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [preview?.downloadUrl, preview?.name, preview?.objectUrl, preview?.url])

  useEffect(() => {
    pushRotationToReader()
  }, [pushRotationToReader])

  useEffect(() => {
    const receiveFrameDownload = (event: MessageEvent<unknown>) => {
      if (event.origin !== window.location.origin || !event.data || typeof event.data !== 'object') return
      if (event.source !== iframeRef.current?.contentWindow) return
      const request = event.data as { type?: unknown; url?: unknown; filename?: unknown }
      if (request.type !== 'iusentra.document.download' || typeof request.url !== 'string' || !isInternalDocumentDownload(request.url)) return
      const filename = typeof request.filename === 'string' && request.filename.trim() ? request.filename.trim() : (preview?.name || 'documento')
      void startDownload(request.url, filename).then((ok) => {
        const destination = event.source as WindowProxy | null
        if (!destination) return
        destination.postMessage({
          type: 'iusentra.document.download.result',
          ok,
          message: ok ? 'Download avviato dal lettore IUSENTRA.' : 'Download non riuscito: controlla il messaggio nel lettore.',
        }, event.origin)
      })
    }
    window.addEventListener('message', receiveFrameDownload)
    return () => window.removeEventListener('message', receiveFrameDownload)
  }, [preview?.name, startDownload])

  if (!preview) return null
  const activeName = readerName || preview.name
  const activeUrl = readerUrl || preview.url
  const activeDownloadUrl = readerDownloadUrl || preview.downloadUrl
  const mobileUrl = preview.mobileUrl || mobilePreviewUrl(activeUrl)
  const viewerUrl = mobileUrl || activeUrl
  const previewModalClassName = ['iu-fas-preview-modal', overDocumentFlow ? 'iu-fas-preview-modal--over-document-flow' : '', expandedReader ? 'iu-fas-preview-modal--fullscreen' : ''].filter(Boolean).join(' ')
  return (
    <div className={previewModalClassName} role="dialog" aria-modal="true" aria-label={`Anteprima ${activeName}`}>
      <div ref={readerDrag.boxRef} style={readerDrag.boxStyle} className="iu-fas-preview-modal__box">
        <header {...readerDrag.headerProps}>
          <div className="iu-fas-preview-modal__title">
            <span><Eye size={14}/> {preview.operational ? 'Dettaglio scadenza' : 'Lettore documento'}</span>
            <strong>{activeName}</strong>
            {downloadState ? <small className="iu-fas-preview-download-status" role="status">{downloadState}</small> : null}
          </div>
          <nav>
            {!preview.operational && (overDocumentFlow || !documentRotationSaveUrl(activeUrl)) ? <>
            <button type="button" onClick={() => rotatePreview(-90)} aria-label={`Ruota ${activeName} a sinistra`} title="Ruota a sinistra"><RotateCcw size={15}/> Ruota sx</button>
            <button type="button" onClick={() => rotatePreview(90)} aria-label={`Ruota ${activeName} a destra`} title="Ruota a destra"><RotateCw size={15}/> Ruota dx</button>
            <button type="button" onClick={() => void saveRotation()} disabled={!normalizedRotation || !rotationSaveUrl || savingRotation} title={rotationSaveUrl ? 'Salva una copia ruotata nel fascicolo' : 'Salvataggio disponibile solo per documenti PDF del fascicolo'} aria-label={`Salva rotazione di ${activeName}`}>
              <Save size={15}/> {savingRotation ? 'Salvo…' : 'Salva rotazione'}
            </button>
            </> : null}
            <button type="button" onClick={() => setExpandedReader((value) => !value)} aria-pressed={expandedReader} aria-label={expandedReader ? 'Esci da tutto schermo' : 'Tutto schermo'} title={expandedReader ? 'Torna alla vista normale · Esc' : 'Espandi il lettore a tutto schermo'}>{expandedReader ? <Minimize2 size={15}/> : <Maximize2 size={15}/>} {expandedReader ? 'Riduci' : 'Tutto schermo'}</button>
            {!preview.operational ? <button type="button" onClick={() => void startDownload(activeDownloadUrl, activeName)} disabled={downloading} aria-label={`Scarica ${activeName}`}><Download size={15}/> {downloading ? 'Preparo…' : 'Scarica'}</button> : null}
            <button type="button" onClick={() => editorDirty || editorSaving ? setDiscardEditor(true) : onClose()} aria-label="Chiudi anteprima">Chiudi</button>
          </nav>
        </header>
        {!overDocumentFlow && documentRotationSaveUrl(activeUrl) ? <div className="iu-fas-preview-editor-body">
          {discardEditor ? <div className="iu-source-edit-discard" role="alert"><span>{editorSaving ? 'Salvataggio in corso. Attendi l’esito prima di chiudere.' : 'Ci sono modifiche non salvate.'}</span><button type="button" onClick={() => setDiscardEditor(false)}>Torna al documento</button><button type="button" disabled={editorSaving} onClick={onClose}>Scarta e chiudi</button></div> : null}
          <Suspense fallback={<LoadingState title="Caricamento visualizzatore" message="Preparazione del documento selezionato in corso."/>}><ViewerDocumentEditor key={activeUrl} source={{ href: activeUrl, label: activeName, context: 'Documento del fascicolo' }} readerRotation={normalizedRotation} readerRef={iframeRef} onDirty={setEditorDirty} onSaving={setEditorSaving}/></Suspense>
        </div> : <iframe ref={iframeRef} src={viewerUrl} title={`Anteprima documento ${activeName}`} onLoad={() => pushRotationToReader()}/>}
      </div>
    </div>
  )
}

function PagoPaActionButton({ onClick, variant = 'hero' }:{onClick:()=>void; variant?: 'hero' | 'side'}) {
  const className = variant === 'side'
    ? 'iu-fas-side-link iu-fas-pagopa-button iu-fas-pagopa-button--side'
    : 'iu-button iu-button--secondary iu-fas-pagopa-button'
  return (
    <button type="button" className={className} onClick={onClick} aria-label="Apri PagoPA PST nel fascicolo" title="PagoPA PST">
      <Landmark size={16} aria-hidden="true"/>
      <span>PagoPA</span>
    </button>
  )
}

function RecordOverlayButton({ onClick, icon, label, title }:{onClick:()=>void; icon:ReactNode; label:string; title:string}) {
  return (
    <button type="button" className="iu-button iu-button--secondary iu-fas-record-link" onClick={onClick} aria-label={title} title={title}>
      {icon}
      {label}
    </button>
  )
}

function pagoPaAmountInput(memory: ContributoUnificatoMemory): string {
  const amount = memory.totalValue ?? contributoAmountNumber(memory.result?.totale) ?? contributoAmountNumber(memory.totalLabel)
  return amount === null ? '' : formatEuroIt(amount).replace(/^€\s*/, '')
}

function normalizePagoPaText(value: unknown): string {
  return cleanDisplayText(value)
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
}

function controlIdentity(control: HTMLInputElement | HTMLTextAreaElement, doc: Document): string {
  const direct = [
    control.name,
    control.id,
    control.getAttribute('placeholder'),
    control.getAttribute('aria-label'),
    control.getAttribute('title'),
  ]
  const labels: string[] = []
  if (control.id) {
    try {
      doc.querySelectorAll<HTMLLabelElement>(`label[for="${control.id.replace(/"/g, '\\"')}"]`).forEach((label) => labels.push(label.textContent || ''))
    } catch {
      // Alcuni portali usano id non validi per i selettori CSS: in quel caso bastano name e placeholder.
    }
  }
  const wrapperText = control.closest('label')?.textContent || control.closest('tr')?.textContent || ''
  return normalizePagoPaText([...direct, ...labels, wrapperText].filter(Boolean).join(' '))
}

function setPagoPaControlValue(control: HTMLInputElement | HTMLTextAreaElement, value: string): boolean {
  if (!value || control.disabled || control.readOnly) return false
  const type = control instanceof HTMLInputElement ? normalizePagoPaText(control.type) : 'textarea'
  if (['button', 'checkbox', 'file', 'hidden', 'image', 'radio', 'reset', 'submit'].includes(type)) return false
  const current = cleanDisplayText(control.value)
  if (current && current !== '0' && current !== '0,00') return false
  control.focus({ preventScroll: true })
  control.value = value
  control.dispatchEvent(new Event('input', { bubbles: true }))
  control.dispatchEvent(new Event('change', { bubbles: true }))
  return true
}

function tryPrefillPagoPaFrame(iframe: HTMLIFrameElement | null, memory: ContributoUnificatoMemory | null): PagoPaPrefillOutcome {
  if (!memory) {
    return { status: 'waiting', message: 'Esegui o copia un calcolo del contributo per preparare i dati PagoPA.' }
  }
  const amount = pagoPaAmountInput(memory)
  const subject = cleanDisplayText(memory.objectLabel || memory.title)
  const reference = cleanDisplayText(memory.reference || memory.fascicoloId)
  const client = cleanDisplayText(memory.clientName)
  if (!amount && !subject && !reference && !client) {
    return { status: 'waiting', message: 'Calcolo disponibile, ma mancano dati compilabili per il portale PagoPA.' }
  }
  try {
    const doc = iframe?.contentDocument || iframe?.contentWindow?.document || null
    if (!doc) return { status: 'waiting', message: 'PagoPA è in caricamento: i dati restano in memoria.' }
    const controls = Array.from(doc.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('input, textarea'))
    const filled: string[] = []
    const fill = (label: string, patterns: RegExp[], value: string) => {
      if (!value || filled.includes(label)) return
      const target = controls.find((control) => patterns.some((pattern) => pattern.test(controlIdentity(control, doc))))
      if (target && setPagoPaControlValue(target, value)) filled.push(label)
    }
    fill('importo', [/\b(importo|totale|ammontare|somma|euro)\b/], amount)
    fill('oggetto', [/\b(oggetto|causale|descrizione|note|annotazioni)\b/], subject)
    fill('riferimento', [/\b(riferimento|rg|r\.g\.|ruolo|procedimento|fascicolo)\b/], reference)
    fill('cliente', [/\b(cliente|debitore|versante|contribuente|soggetto|nominativo|nome)\b/], client)
    if (filled.length >= 2) {
      return { status: 'filled', message: `Dati inseriti nei campi PagoPA visibili: ${filled.join(', ')}.` }
    }
    if (filled.length === 1) {
      return { status: 'partial', message: `Inserito ${filled[0]}; gli altri dati restano copiabili dal riepilogo.` }
    }
    return { status: 'waiting', message: 'Nuovo pagamento aperto. Il riepilogo resta pronto se il portale non espone campi compilabili in questa schermata.' }
  } catch {
    return { status: 'blocked', message: 'PagoPA ha isolato la pagina: il calcolo resta disponibile per copia manuale.' }
  }
}

function FascicoloContextMenuItem({
  icon,
  label,
  note,
  href,
  primary = false,
  disabled = false,
  onSelect,
}:{
  icon: ReactNode
  label: string
  note: string
  href?: string
  primary?: boolean
  disabled?: boolean
  onSelect?: () => void
}) {
  const className = `iu-fas-context-menu__item${primary ? ' is-primary' : ''}`
  const content = (
    <>
      <span className="iu-fas-context-menu__icon">{icon}</span>
      <span>
        <strong>{label}</strong>
        <small>{note}</small>
      </span>
    </>
  )
  if (href && !disabled) {
    return <a className={className} href={href} role="menuitem" onClick={onSelect}>{content}</a>
  }
  return (
    <button className={className} type="button" role="menuitem" disabled={disabled} onClick={onSelect}>
      {content}
    </button>
  )
}

function FascicoloContextMenu({
  position,
  title,
  reference,
  fascicoloId,
  clientName,
  editHref,
  compilerHref,
  exportPdfHref,
  archiveZipHref,
  auditBundleHref,
  onClose,
  onDeposit,
  onClient,
  onParties,
  onOfficePortal,
  onNotification,
  onContributoUnificato,
  onPagoPa,
  onEconomicControl,
  onMediazione,
  onSection,
}:{
  position: FascicoloContextMenuState | null
  title: string
  reference: string
  fascicoloId: string
  clientName: string
  editHref: string
  compilerHref: string
  exportPdfHref: string
  archiveZipHref: string
  auditBundleHref: string
  onClose: () => void
  onDeposit: () => void
  onClient: () => void
  onParties: () => void
  onOfficePortal: () => void
  onNotification: () => void
  onContributoUnificato: () => void
  onPagoPa: () => void
  onEconomicControl: () => void
  onMediazione: () => void
  onSection: (sectionId: string, lazySection?: FascicoloDetailSection) => void
}) {
  const menuRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!position) return undefined
    const frame = window.requestAnimationFrame(() => {
      const firstItem = menuRef.current?.querySelector<HTMLElement>('button.iu-fas-context-menu__item:not(:disabled), a.iu-fas-context-menu__item[href]')
      firstItem?.focus({ preventScroll: true })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [position])

  if (!position) return null
  return (
    <aside
      ref={menuRef}
      className="iu-fas-context-menu"
      style={{ left: position.x, top: position.y }}
      role="menu"
      aria-label="Azioni rapide del fascicolo"
      onContextMenu={(event) => event.preventDefault()}
    >
      <header>
        <span><FolderOpen size={15}/> Azioni fascicolo</span>
        <button type="button" onClick={onClose} aria-label="Chiudi menu azioni"><X size={15}/></button>
      </header>
      <div className="iu-fas-context-menu__summary">
        <strong>{title}</strong>
        <span>{[reference, clientName].filter(Boolean).join(' · ')}</span>
      </div>

      <div className="iu-fas-context-menu__group">
        <FascicoloContextMenuItem primary icon={<Send size={16}/>} label="Deposito telematico" note="Scegli documenti, firma e prepara la busta" onSelect={onDeposit}/>
        <FascicoloContextMenuItem icon={<Bell size={16}/>} label="Notifica" note="Prepara relata, allegati e prova" onSelect={onNotification}/>
        <FascicoloContextMenuItem icon={<FolderSearch2 size={16}/>} label="Visualizza fascicolo d’ufficio" note="Consultazione diretta e documenti disponibili" onSelect={onOfficePortal}/>
      </div>

      <div className="iu-fas-context-menu__group" aria-label="Mediazione e CTU">
        <span className="iu-fas-context-menu__group-title">Mediazione e CTU</span>
        <FascicoloContextMenuItem icon={<Handshake size={16}/>} label="Mediazione" note="Organismo, moduli, parti, incontri ed esito" onSelect={onMediazione}/>
        <FascicoloContextMenuItem icon={<Microscope size={16}/>} label="CTU e perizie" note="Incarichi, consulenti di parte e termini" onSelect={() => onSection('ctu')}/>
      </div>

      <div className="iu-fas-context-menu__group" aria-label="Anagrafiche">
        <span className="iu-fas-context-menu__group-title">Anagrafiche</span>
        <FascicoloContextMenuItem icon={<UserRound size={16}/>} label="Modifica anagrafica cliente" note="Apri la scheda cliente collegata" onSelect={onClient}/>
        <FascicoloContextMenuItem icon={<UsersRound size={16}/>} label="Soggetti" note="Assistiti, controparti e parti del fascicolo" onSelect={onParties}/>
        <FascicoloContextMenuItem icon={<Edit3 size={16}/>} label="Modifica" note="Dati principali e profilo del fascicolo" href={editHref} onSelect={onClose}/>
      </div>

      <div className="iu-fas-context-menu__group" aria-label="Economia e calendario">
        <span className="iu-fas-context-menu__group-title">Economia e calendario</span>
        <FascicoloContextMenuItem icon={<Calculator size={16}/>} label="Calcola contributo unificato" note="Calcolo rapido e memoria per PagoPA" onSelect={onContributoUnificato}/>
        <FascicoloContextMenuItem icon={<Euro size={16}/>} label="PagoPA" note="Contributo, ricevute e pagamenti PST" onSelect={onPagoPa}/>
        <FascicoloContextMenuItem icon={<WalletCards size={16}/>} label="Controllo economico" note="Contributo, ricevute, liquidazioni e parcella" onSelect={onEconomicControl}/>
        <FascicoloContextMenuItem icon={<CalendarDays size={16}/>} label="Nuova scadenza" note="Aggiungi un termine collegato al fascicolo" href={`/scadenziario/nuova?id_fascicolo=${encodeURIComponent(fascicoloId)}`} onSelect={onClose}/>
        <FascicoloContextMenuItem icon={<Clock3 size={16}/>} label="Nuovo appuntamento" note="Crea udienza o attività in Agenda" href={`/agenda/nuovo?id_fascicolo=${encodeURIComponent(fascicoloId)}`} onSelect={onClose}/>
      </div>

      <div className="iu-fas-context-menu__group" aria-label="Documenti e verifiche">
        <span className="iu-fas-context-menu__group-title">Documenti e verifiche</span>
        <FascicoloContextMenuItem icon={<FileText size={16}/>} label="Documenti e atti" note="Carica, visualizza, classifica e firma" onSelect={() => onSection('documenti', 'documenti')}/>
        <FascicoloContextMenuItem icon={<ClipboardCheck size={16}/>} label="Compilatore atti" note="Modelli e bozze dal fascicolo" href={compilerHref} onSelect={onClose}/>
        <FascicoloContextMenuItem icon={<FileDown size={16}/>} label="PDF fascicolo" note={exportPdfHref ? "Scarica il fascicolo in PDF" : "PDF non disponibile"} href={exportPdfHref} disabled={!exportPdfHref} onSelect={onClose}/>
        <FascicoloContextMenuItem icon={<FileArchive size={16}/>} label="Scarica ZIP" note={archiveZipHref ? "Archivio documenti del fascicolo" : "ZIP non ancora disponibile"} href={archiveZipHref} disabled={!archiveZipHref} onSelect={onClose}/>
        <FascicoloContextMenuItem icon={<Fingerprint size={16}/>} label="Audit" note={auditBundleHref ? 'Scarica il pacchetto di eventi e prove' : 'Apri eventi e prove del fascicolo'} href={auditBundleHref} onSelect={auditBundleHref ? onClose : () => onSection('audit', 'audit')}/>
      </div>
    </aside>
  )
}

function embeddedRecordIcon(kind: EmbeddedRecordKind) {
  if (kind === 'cliente') return <UserRound size={18}/>
  if (kind === 'soggetti') return <UsersRound size={18}/>
  return <img src={PAGOPA_LOGO_URL} alt="" aria-hidden="true"/>
}

function EmbeddedRecordModal({
  record: initialRecord,
  contributoMemory,
  onCopyContributoMemory,
  onClose,
}:{
  record:EmbeddedRecordState | null
  contributoMemory: ContributoUnificatoMemory | null
  onCopyContributoMemory: (memory: ContributoUnificatoMemory) => void
  onClose:()=>void
}) {
  const iframeRef = useRef<HTMLIFrameElement | null>(null)
  const [fullScreen, setFullScreen] = useState(false)
  const [prefillOutcome, setPrefillOutcome] = useState<PagoPaPrefillOutcome>({ status: 'idle', message: '' })
  const isPagoPa = initialRecord?.kind === 'pagopa'
  const [hasPagoPaAvvisi, setHasPagoPaAvvisi] = useState(false)
  const [pagoPaFrameMode, setPagoPaFrameMode] = useState<'auto' | 'nuovo' | 'ricevute'>('auto')
  const [pagoPaRefresh, setPagoPaRefresh] = useState(0)
  const pagoPaFascicolo = isPagoPa && initialRecord ? new URL(initialRecord.href, window.location.origin).searchParams.get('iusentra_fascicolo') || '' : ''

  useEffect(() => {
    if (!initialRecord) return undefined
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [initialRecord, onClose])

  useEffect(() => {
    setFullScreen(false)
    setHasPagoPaAvvisi(false)
    setPagoPaFrameMode('auto')
    setPrefillOutcome({ status: 'idle', message: '' })
  }, [initialRecord?.href])

  const runPagoPaPrefill = useCallback((event?: unknown) => {
    if (!isPagoPa) return
    setPrefillOutcome(tryPrefillPagoPaFrame(iframeRef.current, contributoMemory))
    if (event) {
      setPagoPaRefresh((value) => value + 1)
      try {
        if (iframeRef.current?.contentWindow?.location.pathname.endsWith('/pagopa_inviorich.wp')) setPagoPaFrameMode('auto')
      } catch { /* La navigazione esterna resta sotto il controllo del portale. */ }
    }
  }, [isPagoPa, contributoMemory])

  useEffect(() => {
    if (!isPagoPa || !contributoMemory) return undefined
    const timer = window.setTimeout(runPagoPaPrefill, 250)
    return () => window.clearTimeout(timer)
  }, [isPagoPa, contributoMemory, runPagoPaPrefill])

  if (!initialRecord) return null
  const record = isPagoPa && pagoPaFrameMode === 'ricevute'
    ? { ...initialRecord, href: `/api/v1/ui/pst/pagopa-proxy/it/pagopa_altripag.wp?iusentra_fascicolo=${encodeURIComponent(pagoPaFascicolo)}` }
    : initialRecord
  return (
    <div className={`iu-fas-preview-modal iu-fas-embedded-modal${isPagoPa ? ' iu-fas-embedded-modal--pagopa' : ''}${isPagoPa && contributoMemory ? ' iu-fas-embedded-modal--pagopa-memory' : ''}${isPagoPa && prefillOutcome.message ? ' iu-fas-embedded-modal--pagopa-prefill' : ''}${fullScreen ? ' iu-fas-embedded-modal--fullscreen' : ''}`} role="dialog" aria-modal="true" aria-label={record.title}>
      <div className="iu-fas-preview-modal__box">
        <header>
          <div>{embeddedRecordIcon(record.kind)}<strong>{record.title}</strong></div>
          <nav>
            {isPagoPa ? (
              <button type="button" onClick={() => setFullScreen((current) => !current)} aria-pressed={fullScreen}>
                {fullScreen ? <Minimize2 size={15}/> : <Maximize2 size={15}/>}
                {fullScreen ? 'Riduci' : 'Tutto schermo'}
              </button>
            ) : null}
            <a href={record.externalHref || record.href} target="_blank" rel="noopener noreferrer">Apri fuori</a>
            <button type="button" onClick={onClose} aria-label={`Chiudi ${record.title}`}><X size={16}/> Chiudi</button>
          </nav>
        </header>
        <div className="iu-fas-embedded-modal__body">
          {isPagoPa && pagoPaFascicolo && <PagoPaAvvisiPanel fascicoloId={pagoPaFascicolo}
            refreshKey={pagoPaRefresh} onHasAvvisi={setHasPagoPaAvvisi}
            onNuovo={() => setPagoPaFrameMode('nuovo')} onRicevute={() => setPagoPaFrameMode('ricevute')} />}
          {isPagoPa && (!hasPagoPaAvvisi || pagoPaFrameMode === 'nuovo') ? <p className="iu-fas-pagopa-proxy-note">Nuovo pagamento PagoPA PST: importo, RG, oggetto del ricorso e cliente restano pronti qui. IUSENTRA prova a compilare i campi visibili, senza inviare nulla.</p> : null}
          {isPagoPa && contributoMemory && (!hasPagoPaAvvisi || pagoPaFrameMode === 'nuovo') ? (
            <section className="iu-fas-pagopa-memory" aria-label="Calcolo contributo unificato in memoria">
              <div>
                <span>Calcolo contributo in memoria</span>
                <strong>{contributoMemory.totalLabel}</strong>
                <small>{[contributoMemory.reference, contributoMemory.clientName, contributoMemory.objectLabel].filter(Boolean).join(' · ')}</small>
              </div>
              <button type="button" onClick={() => onCopyContributoMemory(contributoMemory)}><Copy size={15}/> Copia calcolo</button>
            </section>
          ) : null}
          {isPagoPa && prefillOutcome.message && (!hasPagoPaAvvisi || pagoPaFrameMode === 'nuovo') ? (
            <p className={`iu-fas-pagopa-prefill iu-fas-pagopa-prefill--${prefillOutcome.status}`} aria-live="polite">
              {prefillOutcome.message}
            </p>
          ) : null}
          {(!isPagoPa || !hasPagoPaAvvisi || pagoPaFrameMode !== 'auto') && <iframe
            ref={iframeRef}
            src={record.href}
            title={record.title}
            onLoad={isPagoPa ? runPagoPaPrefill : undefined}
            sandbox={isPagoPa ? 'allow-same-origin allow-forms allow-scripts allow-popups allow-popups-to-escape-sandbox allow-downloads allow-top-navigation-by-user-activation' : undefined}
            referrerPolicy={isPagoPa ? 'same-origin' : undefined}
          />}
        </div>
      </div>
    </div>
  )
}

function italianDateOrRaw(value: string): string {
  const raw = cleanDisplayText(value)
  if (!raw) return ''
  if (/^\d{2}\/\d{2}\/\d{4}$/.test(raw)) return raw
  return formatDateIt(raw, raw)
}

function paymentValueLabel(item: FascicoloPaymentItem, fallback = 'n.d.'): string {
  return cleanDisplayText(item.importoLabel) || fallback
}

function paymentNote(item: FascicoloPaymentItem): string {
  return [item.metodo, item.documentoFonte, item.note, item.updatedAtLabel].map(cleanDisplayText).filter(Boolean).join(' · ')
}

function registroContributoRows(registro: FascicoloPaymentSummary['registroContributo']) {
  if (!registro.stato) return []
  const euro = (value: number) => value.toLocaleString('it-IT', { style: 'currency', currency: 'EUR' })
  const tone = registro.stato === 'insufficiente' ? 'danger'
    : registro.stato === 'pagato' || registro.stato === 'esente' || registro.stato === 'prenotato_a_debito' ? 'success'
      : 'warning'
  const note = [...registro.avvisi, registro.art30 > 0 ? `Anticipazione forfettaria art. 30: ${euro(registro.art30)}.` : ''].filter(Boolean).join(' ')
  return [{
    key: 'registro_contributo',
    label: 'Contributo dovuto',
    value: registro.dovuto === null ? 'Da verificare' : euro(registro.dovuto),
    status: registro.etichetta,
    tone,
    note: note || registro.baseDovuto,
  }]
}

function economicControlPaymentRow(item: FascicoloPaymentItem, label = item.displayLabel, fallback = 'n.d.') {
  return {
    key: item.kind,
    label,
    value: paymentValueLabel(item, fallback),
    status: item.statusLabel,
    tone: item.tone,
    note: paymentNote(item) || (item.previsto ? 'Importo da confermare nel fascicolo.' : 'Non previsto per il fascicolo.'),
  }
}

type BonificoInvoiceOption = { id: string; numero: string; totale: number; stato: string; dataPagamento?: string; registeredAmount?: number | null; revision?: string; canRegister?: boolean; canReadReceipts?: boolean; isProforma?: boolean; reason?: string }

function EconomicControlModal({
  open,
  data,
  contributoMemory,
  onClose,
  onPaymentSaved,
  onError,
  onOpenPagoPa,
  onOpenDocuments,
  onCalculateContribution,
}:{
  open: boolean
  data: FascicoloDetailData
  contributoMemory: ContributoUnificatoMemory | null
  onClose: () => void
  onPaymentSaved: (id:string, paymentSummary:FascicoloRow['paymentSummary'], message?:string) => void
  onError: (message:string) => void
  onOpenPagoPa: () => void
  onOpenDocuments: () => void
  onCalculateContribution: () => void
}) {
  const economicBodyRef = useRef<HTMLDivElement>(null)
  const bonificoPanelRef = useRef<HTMLElement>(null)
  const oggiIso = formatDateInputIt(new Date())
  const [editing, setEditing] = useState(false)
  const [bonificoOpen, setBonificoOpen] = useState(false)
  const [contributoSource, setContributoSource] = useState<{ href: string; label: string; context: string } | null>(null)
  const [economicSourceOpen, setEconomicSourceOpen] = useState(false)
  const [bonificoBusy, setBonificoBusy] = useState(false)
  const [bonificoOptionsLoading, setBonificoOptionsLoading] = useState(false)
  const [bonificoOptionsReady, setBonificoOptionsReady] = useState(false)
  const [bonificoOptionsError, setBonificoOptionsError] = useState('')
  const [bonificoNextCursor, setBonificoNextCursor] = useState('')
  const [bonificoRequestedCursor, setBonificoRequestedCursor] = useState('')
  const [bonificoOptionsRetry, setBonificoOptionsRetry] = useState(0)
  const bonificoInitializedRef = useRef(false)
  const bonificoSuggestionRef = useRef('')
  useBusyActivity(bonificoBusy || bonificoOptionsLoading, bonificoOptionsLoading ? 'Caricamento documenti economici…' : 'Preparazione del documento di pagamento…')
  const [bonificoError, setBonificoError] = useState('')
  const [bonificoDone, setBonificoDone] = useState<{ message: string; href: string } | null>(null)
  const [bonifico, setBonifico] = useState({ importo: '', data: '', note: '' })
  const [bonificoParcelle, setBonificoParcelle] = useState<BonificoInvoiceOption[]>([])
  const [bonificoParcellaId, setBonificoParcellaId] = useState('')
  const liquidazioneItem = data.fascicolo.paymentSummary.items.liquidazione_giudice
  const parcellaItem = data.fascicolo.paymentSummary.items.parcella
  const knownProformaId = parcellaItem.proformaId || liquidazioneItem.proformaId
  const registeredIncome = parcellaItem.incassoImporto ?? liquidazioneItem.incassoImporto
  const knownPaidIncome = Boolean(knownProformaId && registeredIncome != null && (parcellaItem.status === 'pagato' || liquidazioneItem.status === 'pagato'))
  const invoiceAmount = data.fascicolo.paymentSummary.proformaPresidio.existingCount === 1 ? data.fascicolo.paymentSummary.proformaPresidio.total : null
  const amountSuggestion = knownPaidIncome ? registeredIncome : invoiceAmount || parcellaItem.importo || liquidazioneItem.importo
  const importoSuggerito = amountSuggestion != null ? Number(amountSuggestion).toFixed(2).replace('.', ',') : ''
  const selectedPaidIncome = Boolean(bonificoParcelle.find(p => p.id === bonificoParcellaId)?.stato === 'PAGATA' || (knownPaidIncome && bonificoParcellaId === knownProformaId))
  const useReceiptLedger = bonificoParcelle.find(p => p.id === bonificoParcellaId)?.canReadReceipts === true
  const openBonifico = () => {
    bonificoSuggestionRef.current = importoSuggerito
    setBonifico({ importo: '', data: oggiIso, note: '' })
    setBonificoError('')
    setBonificoDone(null)
    setBonificoParcelle([])
    setBonificoParcellaId('')
    setBonificoOptionsReady(false)
    bonificoInitializedRef.current = false
    setBonificoOptionsError('')
    setBonificoRequestedCursor('')
    setBonificoNextCursor('')
    setBonificoOpen(true)
  }
  useEffect(() => {
    if (!open || !bonificoOpen) {
      setBonificoOptionsLoading(false)
      return undefined
    }
    const controller = new AbortController()
    setBonificoOptionsLoading(true)
    setBonificoOptionsError('')
    const query = new URLSearchParams({ limit: '50' })
    if (bonificoRequestedCursor) query.set('cursor', bonificoRequestedCursor)
    void fetch(`/api/v1/ui/fascicoli/${encodeURIComponent(data.fascicolo.id)}/bonifico-ricevuto?${query}`, {
      credentials: 'same-origin', headers: { Accept: 'application/json' }, signal: controller.signal,
    }).then(async response => {
      const result = await response.json() as { ok?: boolean; message?: string; items?: BonificoInvoiceOption[]; hasMore?: boolean; nextCursor?: string }
      if (!response.ok || !result.ok || !Array.isArray(result.items)) throw new Error(result.message || 'Documenti economici non disponibili.')
      if (controller.signal.aborted) return
      const items = result.items
      setBonificoParcelle(previous => bonificoRequestedCursor ? [...previous, ...items] : items)
      setBonificoNextCursor(result.hasMore ? result.nextCursor || '' : '')
      setBonificoOptionsReady(true)
      if (!bonificoRequestedCursor && !bonificoInitializedRef.current) {
        const only = items.length === 1 && !result.hasMore && (items[0].canRegister !== false || items[0].canReadReceipts) ? items[0] : null
        setBonificoParcellaId(only?.id || '')
        if (only) setBonifico(current => ({ ...current, importo: Number(only.stato === 'PAGATA' ? only.registeredAmount : only.totale).toFixed(2).replace('.', ','), data: only.stato === 'PAGATA' ? only.dataPagamento || '' : oggiIso }))
        else if (items.length) setBonifico(current => ({ ...current, importo: '', data: oggiIso }))
        else setBonifico(current => ({ ...current, importo: bonificoSuggestionRef.current }))
      }
      bonificoInitializedRef.current = true
    }).catch(error => {
      if (!controller.signal.aborted) setBonificoOptionsError(error instanceof Error ? error.message : 'Documenti economici non disponibili.')
    }).finally(() => {
      if (!controller.signal.aborted) setBonificoOptionsLoading(false)
    })
    return () => controller.abort()
  }, [open, bonificoOpen, data.fascicolo.id, bonificoRequestedCursor, bonificoOptionsRetry])
  const refreshBonificoDocuments = () => {
    setBonificoParcellaId('')
    setBonificoOptionsReady(false)
    setBonificoRequestedCursor('')
    setBonificoOptionsRetry(value => value + 1)
  }
  // Un passaggio solo: parcella pagata (creata se manca) e liquidazione a «Pagato», la stessa fonte di Fatturazione.
  const submitBonifico = async () => {
    if (!bonificoOptionsReady || bonificoOptionsLoading || bonificoOptionsError) return
    setBonificoBusy(true)
    setBonificoError('')
    try {
      const response = await fetch(`/api/v1/ui/fascicoli/${encodeURIComponent(data.fascicolo.id)}/bonifico-ricevuto`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
        body: JSON.stringify({ importo: bonifico.importo, data_pagamento: bonifico.data, note: bonifico.note, parcella_id: bonificoParcellaId || undefined, parcella_revision: bonificoParcelle.find(item => item.id === bonificoParcellaId)?.revision }),
      })
      const result = await response.json().catch(() => ({})) as { ok?: boolean; message?: string; errors?: Record<string, string>; paymentSummary?: FascicoloRow['paymentSummary']; redirectHref?: string; discordanza?: unknown; parcelle?: Array<{ id: string; numero: string; totale: number; stato: string; dataPagamento?: string }> }
      if ((response.status === 409 && !result.discordanza) || response.status === 404) refreshBonificoDocuments()
      if (!response.ok || !result.ok) throw new Error(result.message || Object.values(result.errors || {})[0] || 'Bonifico non registrato.')
      if (result.paymentSummary) onPaymentSaved(data.fascicolo.id, result.paymentSummary, result.message)
      setBonificoDone({ message: result.message || 'Bonifico registrato.', href: result.redirectHref || '/fatturazione' })
      setBonificoOpen(false)
    } catch (requestError) {
      const message = requestError instanceof Error ? requestError.message : 'Bonifico non registrato.'
      setBonificoError(message)
      onError(message)
    } finally {
      setBonificoBusy(false)
    }
  }
  useEffect(() => {
    if (!open) setEditing(false)
  }, [open])
  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !economicSourceOpen) onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose, economicSourceOpen])

  useEffect(() => {
    if (open && economicBodyRef.current) economicBodyRef.current.scrollTop = 0
  }, [open, editing])
  useEffect(() => {
    if (!bonificoOpen) return
    bonificoPanelRef.current?.scrollIntoView({ block: 'start', behavior: 'auto' })
    bonificoPanelRef.current?.querySelector('input')?.focus({ preventScroll: true })
  }, [bonificoOpen])

  if (!open) return null
  const f = data.fascicolo
  const summary = f.paymentSummary
  const items = summary.items
  const contribution = items.contributo_unificato
  const expenses = items.spese_esborsi
  const proformaNeedsConfirmation = summary.proformaPresidio.status === 'importi_da_confermare'
  const proformaStatus = proformaNeedsConfirmation ? 'Importi da confermare' : summary.proformaPresidio.statusLabel
  const proformaMessage = summary.proformaPresidio.message
    || (f.status === 'definito'
      ? 'Fascicolo definito: documento economico letto, ma importo da confermare prima della proforma.'
      : 'Controlla documenti economici, ricevute e importi prima di emettere la proforma.')
  const proformaEditorStatus = proformaNeedsConfirmation
    ? 'Proforma da preparare'
    : summary.proformaPresidio.status === 'presente'
      ? 'Proforma già collegata'
      : summary.proformaPresidio.statusLabel || 'Proforma da generare'
  const proformaEditorMessage = proformaNeedsConfirmation
    ? 'Importo o fonte economica letta dal fascicolo: verifica se emettere la proforma.'
    : proformaMessage
  // Stato unico del contributo unificato (pct/contributo_unificato_stato.py): stessa etichetta di card,
  // conto economico e quadro; la fonte è solo il documento che decide lo stato (art. 13 e art. 9 c. 1-bis D.P.R. 115/2002).
  const statoContributo = contribution.statoContributo || null
  const contributionStatusLabel = statoContributo?.etichetta || contribution.statusLabel
  const contributionTone = statoContributo?.tono || contribution.tone
  const contributionDocument = statoContributo?.documento || null
  const contributionNote = [statoContributo?.norma, statoContributo?.dettaglio].filter(Boolean).join(' · ')
  const rows: Array<{ key: string; label: string; value: string; status: string; tone: string; note: string; source?: { href: string; label: string } }> = [
    { ...economicControlPaymentRow(contribution, 'Contributo'), value: statoContributo?.importoLabel || paymentValueLabel(contribution, 'n.d.'), status: contributionStatusLabel, tone: contributionTone, note: contributionNote || paymentNote(contribution) || 'Stato del contributo da verificare.' },
    {
      key: 'ricevuta_pagopa',
      label: 'Fonte del contributo',
      value: contributionDocument?.nome || 'Nessun documento collegato',
      status: contributionDocument ? (statoContributo?.confermato ? 'Fonte collegata' : 'Fonte da confermare') : 'Da allegare',
      tone: contributionDocument ? (statoContributo?.confermato ? 'success' : 'warning') : 'warning',
      note: contributionDocument ? 'Documento che decide lo stato del contributo: aprilo per verificarlo.' : 'Collega la ricevuta pagoPA/F23, la nota di iscrizione a ruolo che lo riporta o l’autocertificazione di esenzione.',
      source: contributionDocument?.href ? { href: contributionDocument.href, label: contributionDocument.nome } : undefined,
    },
    ...registroContributoRows(summary.registroContributo),
    economicControlPaymentRow(expenses, 'Spese/esborsi'),
    economicControlPaymentRow(items.fondo_spese, 'Fondo spese'),
    economicControlPaymentRow(items.liquidazione_giudice, 'Liquidazione'),
    economicControlPaymentRow(items.parcella, 'Parcella', items.parcella.status === 'da_emettere' ? 'Da calcolare' : 'n.d.'),
    {
      key: 'controllo_documenti',
      label: 'Controllo documenti',
      value: proformaStatus,
      status: summary.analysis.statusLabel || summary.statoLabel,
      tone: summary.proformaPresidio.tone || summary.analysis.tone || summary.tone,
      note: proformaMessage,
    },
  ]
  const importHref = `/importa-pratiche-studio-telematico?fascicolo=${encodeURIComponent(f.id)}`
  const caseDate = italianDateOrRaw(f.sourceSnapshot.dataIscrizione || f.openedAt || f.dataAperturaIso)
  const objectLabel = fascicoloOggettoRicorso(f)
  const chips = [
    { label: contributionStatusLabel, tone: contributionTone },
    { label: contributionDocument ? 'Fonte del contributo collegata' : 'Fonte del contributo da allegare', tone: contributionDocument ? (statoContributo?.confermato ? 'success' : 'warning') : 'warning' },
    { label: (items.parcella.previsto && items.parcella.status === 'da_emettere') || summary.parcelleDaEmettere ? 'Parcella da emettere' : items.parcella.statusLabel, tone: items.parcella.tone },
    { label: proformaStatus, tone: proformaNeedsConfirmation ? 'warning' : summary.proformaPresidio.tone },
  ]
  return (
    <div className="iu-fas-economic-control-modal" role="dialog" aria-modal="true" aria-label="Controllo economico fascicolo">
      <div className="iu-fas-economic-control-modal__box">
        <header>
          <div>
            <span><WalletCards size={15}/> Presidio economico del fascicolo</span>
            <strong>{f.ref || f.rg || f.id}</strong>
            <small>{[f.title, data.client?.name || f.client].filter(Boolean).join(' · ')}</small>
          </div>
          <nav>
            <button type="button" onClick={() => setEditing((current) => !current)} aria-pressed={editing}>
              {editing ? <ListChecks size={15}/> : <PencilLine size={15}/>}
              {editing ? 'Riepilogo controllo' : 'Modifica controllo economico'}
            </button>
            <button type="button" onClick={onClose} aria-label="Chiudi controllo economico">Chiudi</button>
          </nav>
        </header>
        <div ref={economicBodyRef} className="iu-fas-economic-control-modal__body">
        <section className="iu-fas-economic-control-modal__summary" aria-label="Riepilogo pratica">
          <span><strong>RG</strong>{f.ref || f.rg || 'n.d.'}</span>
          <span><strong>Cliente</strong>{data.client?.name || f.client || 'n.d.'}</span>
          <span><strong>Data</strong>{caseDate || 'n.d.'}</span>
          <span><strong>Stato</strong>{formatFascicoloStatus(f.status)}</span>
          <span className="is-wide"><strong>Oggetto del ricorso</strong>{objectLabel || 'Oggetto non indicato'}</span>
        </section>
        {editing ? (
          <section className="iu-fas-economic-control-modal__editor" aria-label="Modifica controllo economico">
            <div className="iu-fas-economic-control-modal__editor-head">
              <Badge tone={summary.tone}>{summary.statoLabel}</Badge>
              <strong>Modifica controllo economico</strong>
              <span>{proformaEditorStatus}</span>
              <p>{proformaEditorMessage}</p>
            </div>
            <EconomicEditorPanel row={f} onSaved={onPaymentSaved} onError={onError} onSourceOpenChange={setEconomicSourceOpen}/>
          </section>
        ) : (
          <>
            <section className="iu-fas-economic-control-modal__rows" aria-label="Voci economiche">
              {rows.map((row) => (
                <article key={row.key}>
                  <div>
                    <span>{row.label}</span>
                    <strong>{row.value}</strong>
                    <small>{row.note}</small>
                    {row.source ? <button type="button" className="iu-fas-inline-link" onClick={() => setContributoSource({ href: row.source?.href || '', label: row.source?.label || 'Fonte del contributo', context: 'Fonte del contributo unificato' })}><Eye size={14}/> Apri fonte</button> : null}
                  </div>
                  <Badge tone={row.tone as FascicoloRow['tone']}>{row.status}</Badge>
                </article>
              ))}
              {economicPaymentKinds.map((kind) => <EconomicVerificationPanel key={kind} payment={items[kind]} onSourceOpenChange={setEconomicSourceOpen}/>)}
            </section>
            <SourceDocumentModal source={contributoSource} onClose={() => setContributoSource(null)}/>
            <section className="iu-fas-economic-control-modal__sentenze" aria-label="Evidenze economiche da provvedimenti">
              <header>
                <div>
                  <Badge tone={data.sentenzeEconomiche?.kpi.tone || 'neutral'}>{data.sentenzeEconomiche?.kpi.label || 'Provvedimenti economici'}</Badge>
                  <strong>{data.sentenzeEconomiche?.kpi.value || 'Nessuna evidenza economica letta'}</strong>
                  <small>{data.sentenzeEconomiche ? `${data.sentenzeEconomiche.totals.sentenze_lette} ${data.sentenzeEconomiche.totals.sentenze_lette === 1 ? 'provvedimento letto' : 'provvedimenti letti'} · ${data.sentenzeEconomiche.totals.da_verificare} ${data.sentenzeEconomiche.totals.da_verificare === 1 ? 'verifica aperta' : 'verifiche aperte'}` : 'Il controllo si alimenta solo da provvedimenti acquisiti e indicizzati nel fascicolo.'}</small>
                </div>
                <button type="button" onClick={onOpenDocuments}><FileText size={15}/> Apri documenti sorgente</button>
              </header>
              {data.sentenzeEconomiche?.worklist.length ? (
                <div>
                  {data.sentenzeEconomiche.worklist.map((item) => (
                    <article key={`${item.label}-${item.value}-${item.hint}`}>
                      <div><span>{item.label}</span><strong>{item.value}</strong><small>{item.hint}</small></div>
                      <Badge tone={item.tone}>{item.label.includes('verificare') ? 'Verifica' : 'Rilevato'}</Badge>
                    </article>
                  ))}
                </div>
              ) : <p>Nessun importo o avviso viene inventato: qui compariranno soltanto gli esiti estratti da una fonte documentale del fascicolo.</p>}
            </section>
            <aside className="iu-fas-economic-control-modal__presidio" aria-label="Presidio economico">
              <Badge tone={summary.tone}>{summary.statoLabel}</Badge>
              <strong>{proformaStatus}</strong>
              <p>{proformaMessage}</p>
              <div>
                {chips.map((chip, index) => <Badge tone={chip.tone as FascicoloRow['tone']} key={`${chip.label}-${index}`}>{chip.label}</Badge>)}
              </div>
              {contributoMemory ? <small>Calcolo CU in memoria per PagoPA: {contributoMemory.totalLabel}</small> : null}
            </aside>
          </>
        )}
        {bonificoOpen ? (
          <section ref={bonificoPanelRef} className="iu-fas-economic-control-modal__bonifico" aria-label="Registra bonifico ricevuto">
            <strong>Registra bonifico ricevuto</strong>
            <span>Registra l’incasso sul documento economico del fascicolo. Se risulta già pagato, collega il versamento esistente conservando la data originale. L’importo liquidato dalla sentenza resta distinto.</span>
            <div>
              {bonificoParcelle.length ? <label>Documento economico<select aria-label="Documento economico" disabled={bonificoOptionsLoading} value={bonificoParcellaId} onChange={event => {
                const id = event.currentTarget.value
                setBonificoError('')
                setBonificoParcellaId(id)
                const scelta = bonificoParcelle.find(p => p.id === id)
                if (scelta) setBonifico(current => ({ ...current, importo: Number(scelta.stato === 'PAGATA' ? scelta.registeredAmount : scelta.totale).toFixed(2).replace('.', ','), data: scelta.stato === 'PAGATA' ? scelta.dataPagamento || '' : selectedPaidIncome ? oggiIso : current.data }))
              }}><option value="">Scegli il documento del fascicolo</option>{bonificoParcelle.map(p => <option key={p.id} value={p.id} disabled={p.canRegister === false && !p.canReadReceipts}>{p.numero} · {formatEuroIt(p.totale)} · {p.canRegister === false ? p.reason || 'da verificare' : p.stato === 'PAGATA' ? 'già pagata' : p.stato === 'EMESSA' ? 'emessa' : p.stato === 'SCADUTA' ? 'scaduta' : 'bozza'}</option>)}</select></label> : null}
              {useReceiptLedger ? <Suspense fallback={<LoadingState title="Caricamento incassi" message="Lettura del documento del fascicolo." />}>
                <InvoiceReceiptsPanel key={bonificoParcellaId} invoiceId={bonificoParcellaId} onConfirmed={async summary => {
                  setBonificoDone({ message: 'Movimento registrato sul documento e in Prima nota.', href: `/fatturazione?id_documento=${encodeURIComponent(bonificoParcellaId)}` })
                  const dates = summary.receipts.filter(row => row.direction === 1 && !row.reversed).map(row => row.paid_on).sort()
                  setBonificoParcelle(previous => previous.map(row => row.id === summary.invoice_id ? { ...row,
                    stato: summary.invoice_state, registeredAmount: summary.paid_cents === null ? null : summary.paid_cents / 100,
                    dataPagamento: summary.status === 'PAID' ? dates.at(-1) || '' : '', reason: summary.reason || '',
                    canRegister: ['OPEN', 'PARTIAL'].includes(summary.status),
                  } : row))
                }} />
              </Suspense> : <>
              <label>Importo ricevuto (€)<input type="text" inputMode="decimal" readOnly={selectedPaidIncome || bonificoOptionsLoading || !bonificoOptionsReady} value={bonifico.importo} onChange={(event) => { const value = event.currentTarget.value; setBonifico((current) => ({ ...current, importo: value })) }} placeholder="es. 4500,00"/></label>
              <label>Data del bonifico<CampoData readOnly={selectedPaidIncome || bonificoOptionsLoading || !bonificoOptionsReady} value={bonifico.data} max={oggiIso} aria-label="Data del bonifico" onChange={(value) => { setBonifico((current) => ({ ...current, data: value })) }}/></label>
              <label>Nota (facoltativa)<input type="text" value={bonifico.note} maxLength={400} onChange={(event) => { const value = event.currentTarget.value; setBonifico((current) => ({ ...current, note: value })) }} placeholder="es. banca, causale"/></label>
              </>}
            </div>
            {bonificoOptionsError ? <p role="alert">{bonificoOptionsError} <button type="button" onClick={() => setBonificoOptionsRetry(value => value + 1)}>Riprova</button></p> : null}
            {bonificoNextCursor ? <button type="button" disabled={bonificoOptionsLoading} onClick={() => setBonificoRequestedCursor(bonificoNextCursor)}>Altri documenti</button> : null}
            {bonificoError ? <p role="alert">{bonificoError}</p> : null}
            <div>
              {!useReceiptLedger ? <button type="button" disabled={bonificoBusy || bonificoOptionsLoading || !bonificoOptionsReady || Boolean(bonificoOptionsError) || !bonifico.importo || (bonificoParcelle.length > 0 && !bonificoParcellaId)} onClick={() => void submitBonifico()}><CheckCircle2 size={15}/> {bonificoBusy ? 'Registrazione…' : selectedPaidIncome ? 'Collega incasso già registrato' : 'Conferma bonifico ricevuto'}</button> : null}
              <button type="button" disabled={bonificoBusy} onClick={() => setBonificoOpen(false)}>Annulla</button>
            </div>
          </section>
        ) : null}
        {bonificoDone ? <p className="iu-fas-economic-control-modal__done" role="status"><CheckCircle2 size={15}/> {bonificoDone.message} <a href={bonificoDone.href}>Apri in Fatturazione</a></p> : null}
        </div>
        <footer>
          <button type="button" className="is-primary" onClick={openBonifico} disabled={bonificoBusy} title="Segna pagata la parcella del fascicolo con il bonifico ricevuto e aggiorna la liquidazione"><Landmark size={15}/> Registra bonifico ricevuto</button>
          <button type="button" onClick={onCalculateContribution}><Calculator size={15}/> Calcola contributo</button>
          <button type="button" onClick={onOpenPagoPa}><Euro size={15}/> PagoPA nuovo pagamento</button>
          <a href={importHref}><UploadCloud size={15}/> Import pratiche</a>
        </footer>
      </div>
    </div>
  )
}

function recordText(row: Record<string, unknown> | undefined, key: string, fallback = '') {
  const value = row?.[key]
  return String(value ?? fallback).trim()
}

async function parseLocalSignerResponse(response: Response): Promise<Record<string, unknown>> {
  const rawText = await response.text().catch(() => '')
  const text = rawText.trim()
  if (!text) return {}
  try {
    const payload = JSON.parse(text)
    return payload && typeof payload === 'object' && !Array.isArray(payload)
      ? payload as Record<string, unknown>
      : { errore: text }
  } catch {
    return { errore: text }
  }
}

function recordBool(row: Record<string, unknown> | undefined, key: string) {
  const value = row?.[key]
  return value === true || value === 'true' || value === '1' || value === 1
}

function recordNumber(row: Record<string, unknown> | undefined, key: string, fallback = 0) {
  const value = Number(row?.[key] ?? fallback)
  return Number.isFinite(value) ? value : fallback
}

function recordHref(row: Record<string, unknown> | undefined, key: string, fallback = '') {
  const value = recordText(row, key, fallback)
  return value.startsWith('/') || value.startsWith('#') ? value : fallback
}

function regiaOperationalStateLabel(value: string): string {
  const technical = String(value || '').trim().toUpperCase()
  const labels: Record<string, string> = {
    DOCUMENTI_DA_COMPLETARE: 'Documenti da completare',
    ATTO_DA_REDIGERE: 'Atto da redigere',
    ATTO_DA_FIRMARE: 'Atto da firmare',
    VALIDAZIONE_IN_CORSO: 'Validazione in corso',
    BLOCCATO_DA_ERRORI: 'Bloccato da requisiti mancanti',
    PRONTO_AL_DEPOSITO: 'Pronto al deposito',
    DEPOSITO_IN_PREPARAZIONE: 'Deposito in preparazione',
    DEPOSITO_INVIATO: 'Deposito inviato',
    IN_ATTESA_RICEVUTE: 'In attesa delle ricevute',
    FASCICOLO_APERTO: 'Fascicolo in lavorazione',
    ACCETTATO_PEC: 'Accettato dal gestore PEC',
    CONSEGNATO: 'Consegnato al sistema ministeriale',
    IN_ATTESA_CONTROLLI: 'In attesa dei controlli automatici',
    CONTROLLI_OK: 'Controlli automatici superati',
    CONTROLLI_WARNING: 'Controlli automatici con avvisi',
    CONTROLLI_ERRORE: 'Controlli automatici con errori',
    IN_ATTESA_CANCELLERIA: 'In attesa della cancelleria',
    ACCETTATO_DA_CANCELLERIA: 'Accettato dalla cancelleria',
    RIFIUTATO_DA_CANCELLERIA: 'Rifiutato dalla cancelleria',
    ACQUISITO: 'Deposito acquisito',
    FASE_SUCCESSIVA: 'Fase successiva della pratica',
    DEFINITO: 'Procedimento definito',
    ARCHIVIATO: 'Fascicolo archiviato',
  }
  return labels[technical] || String(value || 'Da verificare').replace(/_/g, ' ')
}

function regiaWorkflowLabel(value: string): string {
  const technical = String(value || '').trim().toUpperCase()
  const labels: Record<string, string> = {
    WF_SIGP_GDP: 'SIGP — Giudice di Pace',
  }
  if (labels[technical]) return labels[technical]
  // Codice del percorso (es. WF_LAVORO_RETRIBUZIONE): all'avvocato si mostra «Lavoro retribuzione», mai il codice.
  const words = String(value || '').trim().replace(/^WF_/i, '').replace(/_/g, ' ').toLowerCase()
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : ''
}

function regiaValidationStatusLabel(value: string): string {
  const technical = String(value || '').trim().toUpperCase()
  const labels: Record<string, string> = {
    OK: 'Verifiche superate',
    BLOCCANTE: 'Requisiti mancanti',
    DA_COMPLETARE: 'Verifiche da completare',
    NON_IN_DEPOSITO: 'Nessun deposito in preparazione',
    NON_ESEGUITO: 'Verifica non ancora eseguita',
  }
  return labels[technical] || String(value || 'Da verificare').replace(/_/g, ' ')
}

function regiaChecklistStatusLabel(value: string): string {
  const technical = String(value || '').trim().toUpperCase()
  const labels: Record<string, string> = {
    BLOCCATO: 'Bloccato',
    COMPLETATO: 'Completato',
    DA_COMPLETARE: 'Da completare',
    NON_PERTINENTE: 'Non richiesto ora',
  }
  return labels[technical] || String(value || 'Da completare').replace(/_/g, ' ')
}

function RegiaActionCard({ label, value, note, href, tone = 'neutral' }:{label:string; value:string; note:string; href:string; tone?:FascicoloRow['tone']}) {
  return (
    <a className={`iu-fas-regia-action iu-fas-regia-action--${tone}`} href={href}>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{note}</small>
      <ChevronRight size={16} aria-hidden="true"/>
    </a>
  )
}

function RegiaActionButton({ label, value, note, onClick, tone = 'neutral' }:{label:string; value:string; note:string; onClick:()=>void; tone?:FascicoloRow['tone']}) {
  return (
    <button className={`iu-fas-regia-action iu-fas-regia-action--${tone}`} type="button" onClick={onClick}>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{note}</small>
      <ChevronRight size={16} aria-hidden="true"/>
    </button>
  )
}

type ProceduralProfileCandidate = {
  code: string
  name: string
  area: string
  channel: string
  registry: string
  confidence: string
  reason: string
  source: string
}

function formatProceduralConfidence(value: string): string {
  const numeric = Number(value.trim().replace('%', '').replace(',', '.'))
  if (!Number.isFinite(numeric) || numeric <= 0) return 'da verificare'
  return `${Math.round((numeric > 1 ? numeric / 100 : numeric) * 100)}%`
}

function proceduralProfileCandidates(regia: FascicoloDetailData['regia']): ProceduralProfileCandidate[] {
  const profile = regia.profile
  return proceduralProfileOptions(profile, [
    profile.candidate,
    ...(Array.isArray(profile.alternatives) ? profile.alternatives : []),
  ])
}

// «Cambia profilo» nella vista operativa: le sole alternative della materia e dell'ufficio del fascicolo.
function proceduralProfileChangeOptions(regia: FascicoloDetailData['regia']): ProceduralProfileCandidate[] {
  const options = regia.profile.changeOptions
  return proceduralProfileOptions(regia.profile, Array.isArray(options) ? options : [])
}

// Canale di deposito con il nome del portale ufficiale: all'avvocato mai il codice interno (PCT_LAVORO…).
const PROCEDURAL_CHANNEL_LABELS: Record<string, string> = {
  PCT_TELEMATICO: 'Processo civile telematico',
  PCT_CIVILE: 'Processo civile telematico',
  PCT_LAVORO: 'Processo civile telematico (lavoro)',
  SIGP_GDP: 'Processo civile telematico (giudice di pace)',
  PDP_PENALE: 'Portale deposito atti penali',
  PAT_AMMINISTRATIVO: 'Processo amministrativo telematico',
  PTT_TRIBUTARIO: 'Processo tributario telematico',
  PEC: 'Posta elettronica certificata',
  CARTACEO: 'Deposito cartaceo',
  ONLINE: 'Procedura online',
}

// Registro del profilo con il nome per esteso: all'avvocato mai il codice interno (RG_LAVORO…).
const PROCEDURAL_REGISTRY_LABELS: Record<string, string> = {
  RG_CIVILE: 'Ruolo generale civile',
  RG_LAVORO: 'Ruolo generale lavoro',
  RG_FAMIGLIA: 'Ruolo generale famiglia',
  PENALE: 'Registro penale',
  PAT_AMMINISTRATIVO: 'Processo amministrativo telematico',
  PTT_TRIBUTARIO: 'Processo tributario telematico',
  INTERNO_STUDIO: 'Registro interno dello studio',
  PROTOCOLLO_PA: 'Protocollo della pubblica amministrazione',
  ACCESSO_ATTI: 'Accesso agli atti',
  CCII: 'Codice della crisi d’impresa',
  LAVORO_DISCIPLINARE: 'Procedimento disciplinare (lavoro)',
  AUTORITA_AMBIENTALE: 'Autorità ambientale',
  ASSICURAZIONI: 'Assicurazioni',
  BANCARIO: 'Bancario e finanziario',
  CONSUMATORI: 'Consumatori',
  IMMIGRAZIONE: 'Immigrazione',
  MARCHI: 'Marchi',
  RISCOSSIONE: 'Riscossione',
  SUCCESSIONI: 'Successioni',
}

function proceduralRegistryLabel(code: string): string {
  const key = code.trim().toUpperCase()
  if (!key) return ''
  if (PROCEDURAL_REGISTRY_LABELS[key]) return PROCEDURAL_REGISTRY_LABELS[key]
  return key.includes('_') ? '' : code
}

function proceduralChannelLabel(code: string): string {
  const key = code.trim().toUpperCase()
  if (!key) return ''
  return PROCEDURAL_CHANNEL_LABELS[key] || (/^[A-Z0-9_]+$/.test(key) ? '' : code)
}

function proceduralProfileOptions(profile: Record<string, unknown>, source: unknown[]): ProceduralProfileCandidate[] {
  const rows = source.filter((row): row is Record<string, unknown> => Boolean(row) && typeof row === 'object' && !Array.isArray(row))
  const seen = new Set<string>()
  return rows.flatMap((row) => {
    const code = recordText(row, 'code') || recordText(row, 'procedureCode') || recordText(row, 'procedure_code')
    if (!code || seen.has(code)) return []
    seen.add(code)
    const confidence = formatProceduralConfidence(recordText(row, 'confidence') || recordText(profile, 'confidence'))
    return [{
      code,
      name: recordText(row, 'name') || recordText(row, 'practiceType') || code,
      area: recordText(row, 'area'),
      channel: proceduralChannelLabel(recordText(row, 'channel')),
      registry: proceduralRegistryLabel(recordText(row, 'registry')),
      confidence,
      reason: recordText(row, 'reason') || recordText(profile, 'reason') || 'Proposta del resolver procedurale.',
      source: recordText(row, 'source') || recordText(profile, 'source') || 'Catalogo procedurale IUSENTRA',
    }]
  })
}

function ProceduralProfileConfirmation({ data, onDone, onError }:{data:FascicoloDetailData; onDone:(message?:string)=>void; onError:(message:string)=>void}) {
  const regia = data.regia
  const candidates = proceduralProfileCandidates(regia)
  const action = recordText(regia.actions, 'applyProfile')
  const resolverReason = recordText(regia.profile, 'reason') || 'Il sistema non ha applicato alcun profilo in autonomia.'
  return (
    <div className="iu-fas-regia iu-fas-regia--profile-review">
      <header className="iu-fas-regia__header">
        <div>
          <Badge tone="warning">Conferma necessaria</Badge>
          <h3>Profilo procedurale da confermare</h3>
          <p>Il sistema ha preparato una proposta, ma non crea requisiti, checklist o azioni finché l’avvocato non la conferma.</p>
        </div>
      </header>
      <section className="iu-fas-regia__profile-source" aria-label="Origine della proposta procedurale">
        <strong>Come è stata prodotta la proposta</strong>
        <p>{resolverReason}</p>
        <small>La conferma salva il profilo scelto e registra l’azione nel fascicolo. Nessun termine, deposito o notifica viene creato da questa scelta.</small>
      </section>
      <ProceduralProfileChoices
        candidates={candidates}
        action={action}
        onDone={onDone}
        onError={onError}
        confirmLabel="Conferma profilo"
        reasonPrefix="Conferma esplicita dell’avvocato del profilo"
        emptyMessage="Nessun profilo candidato è disponibile. Completa i dati di procedimento o seleziona una procedura dal catalogo prima di creare controlli."
      />
    </div>
  )
}

function ProceduralProfileChoices({ candidates, action, onDone, onError, confirmLabel, reasonPrefix, emptyMessage }:{candidates:ProceduralProfileCandidate[]; action:string; onDone:(message?:string)=>void; onError:(message:string)=>void; confirmLabel:string; reasonPrefix:string; emptyMessage:string}) {
  return (
    <div className="iu-fas-regia__profile-candidates">
      {candidates.map((candidate) => (
        <article key={candidate.code}>
          <Badge tone="info">Confidenza {candidate.confidence}</Badge>
          <strong>{candidate.name}</strong>
          <span>{[candidate.area, candidate.channel, candidate.registry].filter(Boolean).join(' · ') || 'Canale e registro da verificare'}</span>
          <small>{candidate.reason}</small>
          <small className="iu-fas-regia__profile-source-label">Fonte del profilo: {candidate.source}</small>
          <JsonPostForm
            action={action}
            className="iu-fas-regia__profile-confirm"
            onDone={onDone}
            onError={onError}
          >
            <input type="hidden" name="profile_code" value={candidate.code}/>
            <input type="hidden" name="reason" value={`${reasonPrefix} ${candidate.code}.`}/>
            <button type="submit"><CheckCircle2 size={15}/> {confirmLabel}</button>
          </JsonPostForm>
        </article>
      ))}
      {!candidates.length ? <p className="iu-empty">{emptyMessage}</p> : null}
    </div>
  )
}

// Vista operativa: il profilo applicato si può cambiare con la stessa scelta della conferma (endpoint applica-profilo).
function ProceduralProfileChange({ data, onDone, onError }:{data:FascicoloDetailData; onDone:(message?:string)=>void; onError:(message:string)=>void}) {
  const [open, setOpen] = useState(false)
  const action = recordText(data.regia.actions, 'applyProfile')
  if (!action) return null
  return (
    <section className="iu-fas-regia__profile-source" aria-label="Cambio del profilo procedurale">
      <div className="iu-fas-regia__actions">
        <button type="button" aria-expanded={open} onClick={() => setOpen((value) => !value)}>{open ? 'Chiudi la scelta del profilo' : 'Cambia profilo'}</button>
      </div>
      {open ? (
        <>
          <small>La scelta sostituisce il profilo applicato, rigenera checklist e documenti richiesti e registra l’azione nel fascicolo. Nessun termine, deposito o notifica viene creato.</small>
          <ProceduralProfileChoices
            candidates={proceduralProfileChangeOptions(data.regia)}
            action={action}
            onDone={onDone}
            onError={onError}
            confirmLabel="Applica questo profilo"
            reasonPrefix="Cambio esplicito dell’avvocato al profilo"
            emptyMessage="Nessun altro profilo della stessa materia e dello stesso ufficio è disponibile per questo fascicolo."
          />
        </>
      ) : null}
    </section>
  )
}

function FascicoloCompliancePanel({ data, returnHref }:{data:FascicoloDetailData; returnHref:string}) {
  const fascicolo = data.fascicolo
  const qualityDestination = (label:string) => {
    const normalized = label.trim().toLowerCase()
    if (normalized === 'dati principali') return '#profilo'
    if (normalized === 'cliente') return data.client?.href || '#cliente'
    if (normalized === 'parti') return '#soggetti'
    if (normalized === 'documenti') return '#documenti'
    if (normalized === 'scadenze') return '#udienze'
    if (normalized === 'sync portale' || normalized === 'allineamento portale') return '#documenti'
    return '#presidio-conformita'
  }
  const qualityActionLabel = (label:string) => {
    const normalized = label.trim().toLowerCase()
    if (normalized === 'dati principali') return 'Apri dati principali e modifica il fascicolo'
    if (normalized === 'cliente') return 'Apri cliente e dati anagrafici'
    if (normalized === 'parti') return 'Apri soggetti e parti per la verifica'
    if (normalized === 'documenti') return 'Apri documenti e atti del fascicolo'
    if (normalized === 'scadenze') return 'Apri udienze e scadenze'
    if (normalized === 'sync portale' || normalized === 'allineamento portale') return 'Apri documenti acquisiti dal portale'
    return 'Apri il controllo di conformità'
  }
  const openQualityDestination = (event:MouseEvent<HTMLAnchorElement>, destination:string) => {
    // Per le sezioni del fascicolo non basta cambiare hash: il pannello può
    // essere chiuso. Lo apriamo, lo portiamo nel contesto visibile e lasciamo
    // il focus alla sua summary per la prosecuzione da tastiera.
    if (!destination.startsWith('#')) return
    event.preventDefault()
    const sectionId = destination.slice(1)
    openDetailSectionById(sectionId)
    window.requestAnimationFrame(() => {
      const target = document.getElementById(sectionId)
      const summary = target?.querySelector('summary')
      if (summary instanceof HTMLElement) summary.focus({ preventScroll: true })
    })
  }
  return (
    <section id="presidio-conformita" className="iu-fas-regia__quality" aria-labelledby="presidio-conformita-title">
      <span id="conformita" className="iu-fas-anchor-alias" aria-hidden="true"/>
      <header>
        <div>
          <h4 id="presidio-conformita-title">Conformità e qualità</h4>
          <p>Apri ogni esito, correggi il dato e lascia traccia dell'azione.</p>
        </div>
        <Badge tone={data.quality.some((item) => !item.ok) ? 'warning' : 'success'}>{data.quality.some((item) => !item.ok) ? 'Da verificare' : 'Controlli attivi'}</Badge>
      </header>
      <div className="iu-fas-quality-list">{data.quality.map((item) => {
        const destination = qualityDestination(item.label)
        return <a key={item.label} className="iu-fas-quality-list__item" href={destination} onClick={(event) => openQualityDestination(event, destination)} aria-label={qualityActionLabel(item.label)} title={qualityActionLabel(item.label)}><Badge tone={item.tone}>{item.ok ? 'OK' : 'Verifica'}</Badge><strong>{item.label}</strong><small>{item.value}</small></a>
      })}</div>
      <JsonPostForm className={`iu-fas-compliance-toggle ${fascicolo.complianceControlsEnabled ? 'is-on' : 'is-off'}`} action={fascicolo.complianceControlsEnabled ? data.actions.complianceOff : data.actions.complianceOn} redirectTo={returnHref}>
        <input type="hidden" name="enabled" value={fascicolo.complianceControlsEnabled ? '0' : '1'}/>
        <input type="hidden" name="next" value={returnHref}/>
        <button type="submit" aria-pressed={fascicolo.complianceControlsEnabled}><span className="iu-fas-compliance-toggle__switch" aria-hidden="true"><i/></span><span><strong>{fascicolo.complianceControlsEnabled ? 'Controlli automatici attivi' : 'Controlli automatici disattivati'}</strong><small>{fascicolo.complianceControlsEnabled ? 'Disattiva i controlli qualità sul fascicolo' : 'Riattiva i controlli qualità sul fascicolo'}</small></span></button>
      </JsonPostForm>
    </section>
  )
}

/**
 * Presidio del deposito telematico (sezione 7 della pagina del fascicolo, riorganizzazione del 10/11/2026):
 * profilo della procedura, validazione, checklist, documenti richiesti e busta. Le card che ripetevano dati
 * di altre sezioni (economia, comunicazioni, udienze, audit, conformità) vivono ora solo nella loro sezione.
 * Base: D.M. 44/2011 artt. 12 e 14 e Specifiche tecniche DGSIA per la busta.
 */
function RegiaOperativaSection({ data, onDone, onError, onOpen, defaultOpen = false, loading = false }:{data:FascicoloDetailData; onDone:(message?:string)=>void; onError:(message:string)=>void; onOpen?:()=>void; defaultOpen?:boolean; loading?:boolean}) {
  const regia = data.regia
  if (loading || regia.page_state === 'lazy_non_caricata') {
    return <DetailSection id="presidio-fascicolo" title="Presidio del deposito" icon={<ClipboardCheck size={17}/>} defaultOpen={defaultOpen} onOpen={onOpen}><p className="iu-empty" role="status">Caricamento dei controlli del deposito…</p></DetailSection>
  }
  if (regia.page_state === 'profilo_da_confermare') {
    return (
      <DetailSection id="presidio-fascicolo" title="Presidio del deposito" icon={<ClipboardCheck size={17}/>} count={proceduralProfileCandidates(regia).length} defaultOpen={defaultOpen} onOpen={onOpen}>
        <span id="cabina-regia" className="iu-fas-anchor-alias" aria-hidden="true"/>
        <span id="regia-operativa" className="iu-fas-anchor-alias" aria-hidden="true"/>
        {loading ? <p className="iu-empty">Caricamento del presidio del deposito...</p> : <ProceduralProfileConfirmation data={data} onDone={onDone} onError={onError}/>}
      </DetailSection>
    )
  }
  const h = regia.header
  const deposit = regia.deposit
  const evidence = regia.evidencePack
  const blocked = recordBool(deposit, 'blocked')
  const ready = recordBool(deposit, 'ready')
  const sendAction = recordText(deposit, 'sendAction')
  const prepareAction = recordText(deposit, 'prepareAction')
  const predepositAction = recordText(regia.actions, 'predepositCheck')
  const recalculateAction = recordText(regia.actions, 'recalculate')
  const evidenceHref = recordText(evidence, 'href')
  const blockReasons = Array.isArray(deposit.blockReasons) ? deposit.blockReasons.map((item) => String(item || '').trim()).filter(Boolean) : []
  const metaItems = [
    ['Area', h.area],
    ['Canale', proceduralChannelLabel(String(h.channel || ''))],
    ['Registro', h.registry],
    ['Percorso', regiaWorkflowLabel(h.workflow)],
    ['Fonte del profilo', recordText(regia.profile, 'sourceLabel')],
  ].filter(([, value]) => String(value || '').trim())
  const validationHasRun = Boolean(regia.validation.lastCheck || regia.validation.results.length || regia.validation.blockers.length || regia.validation.warnings.length)
  const validationMessage = regia.validation.blockers[0]
    ? recordText(regia.validation.blockers[0], 'message')
    : regia.validation.message
      ? regia.validation.message
      : regia.validation.warnings[0]
        ? recordText(regia.validation.warnings[0], 'message')
        : validationHasRun
          ? 'Verifica completata: nessun blocco critico rilevato.'
          : 'Avvia una verifica per controllare dati, documenti e deposito.'
  const depositPhaseActive = recordBool(h.depositPhase, 'inDeposito')
  const lastDeposit = (deposit.lastDeposit && typeof deposit.lastDeposit === 'object' ? deposit.lastDeposit : {}) as Record<string, unknown>
  const depositAcquired = recordText(lastDeposit, 'statoOperativo') === 'ACQUISITO' || recordText(deposit, 'status') === 'ACQUISITO'
  const depositoStorico = depositAcquired && (!depositPhaseActive || regia.validation.status === 'NON_IN_DEPOSITO')
  const depositTone: FascicoloRow['tone'] = depositAcquired ? 'success' : blocked ? 'danger' : ready ? 'success' : recordBool(lastDeposit, 'presente') ? 'primary' : 'warning'
  const completionDetail = h.completionDetail
  // La percentuale conta solo ciò che il software misura: le voci lasciate
  // all'avvocato e quelle rinviate al deposito si dichiarano accanto al numero.
  const completionManual = recordNumber(completionDetail, 'manual')
  const completionDeferred = recordNumber(completionDetail, 'deferred')
  const completionNote = recordNumber(completionDetail, 'total')
    ? [
        `${recordNumber(completionDetail, 'checked')} verifiche superate su ${recordNumber(completionDetail, 'total')}`,
        completionManual ? `${completionManual} da completare a mano` : '',
        completionDeferred ? `${completionDeferred} al deposito` : '',
      ].filter(Boolean).join(' · ')
    : 'completamento'
  const statusTone: FascicoloRow['tone'] = depositAcquired
    ? 'success'
    : regia.validation.ready
      ? 'success'
      : regia.validation.blockers.length
        ? 'danger'
        : depositPhaseActive
          ? 'warning'
          : 'neutral'
  const depositPhaseCode = recordText(h.depositPhase, 'codice')
  const depositPhaseReason = recordText(h.depositPhase, 'motivo')
  const depositNotRequired = depositPhaseCode === 'non_richiesta'
  const praticaConclusa = ['definito', 'da_archiviare', 'archiviato'].includes(data.fascicolo.status)
  const mostraPreparazione = !depositoStorico && !(praticaConclusa && depositNotRequired)
  const mostraStatoBusta = mostraPreparazione || depositAcquired || recordBool(lastDeposit, 'presente') || Boolean(evidenceHref)
  // Lo stato del presidio parla del deposito, non della pratica: lo stato della pratica è uno solo, nella testata.
  const depositStateLabel = depositPhaseCode === 'non_richiesta' && !depositAcquired
    ? 'Nessun deposito da preparare'
    : regiaOperationalStateLabel(h.operationalState)
  return (
    <DetailSection id="presidio-fascicolo" title="Presidio del deposito" icon={<ClipboardCheck size={17}/>} count={mostraPreparazione ? regia.checklist.length + regia.documentSlots.length : undefined} defaultOpen={defaultOpen} onOpen={onOpen}>
      <span id="cabina-regia" className="iu-fas-anchor-alias" aria-hidden="true"/>
      <span id="regia-operativa" className="iu-fas-anchor-alias" aria-hidden="true"/>
      {loading ? <p className="iu-empty">Caricamento del presidio del deposito...</p> : null}
      <div className="iu-fas-regia">
        <header className="iu-fas-regia__header">
          <div>
            <Badge tone={statusTone}>{depositStateLabel}</Badge>
            <h3>{h.practiceType || fLabel(data.fascicolo.title)}</h3>
            <p>{depositoStorico ? 'Le ricevute del deposito accettato sono consultabili nel fascicolo.'
              : depositPhaseCode === 'non_richiesta' && depositPhaseReason ? depositPhaseReason : h.nextAction || 'Completa i controlli del deposito.'}</p>
          </div>
          {mostraPreparazione ? <div className="iu-fas-regia__progress" aria-label="Completamento del presidio del deposito">
            <strong>{h.completion}%</strong>
            <span>verifiche disponibili</span>
            <small>{completionNote}</small>
          </div> : null}
        </header>
        {metaItems.length ? (
          <div className="iu-fas-regia__meta">
            {metaItems.map(([label, value]) => <span key={label}><strong>{label}</strong>{value}</span>)}
          </div>
        ) : null}
        <ProceduralProfileChange data={data} onDone={onDone} onError={onError}/>
        {mostraPreparazione ? <div className="iu-fas-regia__grid">
          <article>
            <h4>Validazione</h4>
            <Badge tone={statusTone}>{regiaValidationStatusLabel(regia.validation.status)}</Badge>
            <p>{validationMessage}</p>
            <div className="iu-fas-regia__actions">
              {!depositNotRequired && predepositAction ? <PostAction action={predepositAction} tone="secondary" onDone={onDone} onError={onError}><RefreshCw size={15}/> Verifica operativa</PostAction> : null}
              {!depositNotRequired && prepareAction ? <PostAction action={prepareAction} tone="secondary" onDone={onDone} onError={onError}><ClipboardCheck size={15}/> Prepara deposito</PostAction> : null}
            </div>
          </article>
        </div> : null}
        {mostraPreparazione ? <div className="iu-fas-regia__columns">
          <section>
            <h4>Checklist dinamica</h4>
            <div className="iu-fas-regia-list">
              {regia.checklist.map((item) => {
                const itemStatus = recordText(item, 'status')
                const itemTone: FascicoloRow['tone'] = itemStatus === 'BLOCCATO' ? 'danger' : itemStatus === 'COMPLETATO' ? 'success' : itemStatus === 'NON_PERTINENTE' ? 'neutral' : 'warning'
                return <article key={recordText(item, 'id') || recordText(item, 'key')}><Badge tone={itemTone}>{regiaChecklistStatusLabel(itemStatus)}</Badge><strong>{recordText(item, 'label')}</strong><span>{recordText(item, 'message')}</span><small>{recordText(item, 'suggestedAction')}</small></article>
              })}
              {!regia.checklist.length ? <div className="iu-fas-regia-empty-card"><strong>Checklist da creare</strong><span>La Regia genera i controlli dopo il profilo operativo del fascicolo.</span>{recalculateAction ? <PostAction action={recalculateAction} tone="secondary" onDone={onDone} onError={onError}><RefreshCw size={15}/> Aggiorna Regia</PostAction> : null}</div> : null}
            </div>
          </section>
          <section>
            <h4>Documenti richiesti</h4>
            <div className="iu-fas-regia-list">
              {regia.documentSlots.map((slot) => {
                const slotStatus = slotStatusDisplay(recordText(slot, 'status'), Boolean(recordText(slot, 'documentId')))
                return (
                  <article key={recordText(slot, 'slotKey')}>
                    <Badge tone={slotStatus.tone}>{slotStatus.label}</Badge>
                    <strong>{recordText(slot, 'label')}</strong>
                    <span>{recordText(slot, 'documentId') ? 'Documento collegato' : depositUserFacingMessage(recordText(slot, 'message', 'Documento non collegato'))}</span>
                    <small>{depositUserFacingMessage(recordText(slot, 'suggestedAction'))}</small>
                  </article>
                )
              })}
              {!regia.documentSlots.length ? <div className="iu-fas-regia-empty-card"><strong>Documenti da impostare</strong><span>Carica o classifica i documenti, poi aggiorna la Regia per creare le scelte richieste.</span><a href="#documenti"><FileText size={15}/> Vai ai documenti</a></div> : null}
            </div>
          </section>
        </div> : null}
        {mostraStatoBusta ? <div className="iu-fas-regia__deposit">
          <div>
            <Badge tone={depositNotRequired && !depositAcquired ? 'neutral' : depositTone}>
              {depositNotRequired && !depositAcquired ? depositStateLabel : recordText(deposit, 'statusLabel') || depositStatusLabel(recordText(deposit, 'status', 'Da preparare'))}
            </Badge>
            <strong>{recordText(deposit, 'label', 'Deposito')}</strong>
            <p>{recordText(deposit, 'message') || blockReasons[0] || 'Stato deposito non avviato.'}</p>
            {!depositoStorico && blockReasons.length ? <ul>{blockReasons.map((reason) => <li key={reason}>{reason}</li>)}</ul> : null}
          </div>
          <div className="iu-fas-regia__actions">
            {!depositoStorico && !depositNotRequired && (
              ready && sendAction ? <PostAction action={sendAction} tone="primary" onDone={onDone} onError={onError} confirm="Inviare il deposito con il canale configurato?" confirmTitle="Invia deposito"><Send size={15}/> Invia deposito</PostAction>
                : prepareAction ? <PostAction action={prepareAction} tone="secondary" onDone={onDone} onError={onError}><ClipboardCheck size={15}/> Prepara deposito</PostAction>
                  : <a href="#documenti"><FileText size={15}/> Controlla documenti</a>
            )}
            {evidenceHref ? <a className="iu-fas-side-link" href={evidenceHref}><FileArchive size={15}/> Evidence pack</a> : null}
          </div>
        </div> : null}
        {regia.timeline.length ? (
          <section>
            <h4>Timeline ricevute</h4>
            <div className="iu-fas-timeline">
              {regia.timeline.map((event) => <article key={recordText(event, 'id')}><time>{recordText(event, 'createdAt')}</time><strong>{recordText(event, 'status')}</strong><p>{recordText(event, 'message')}</p></article>)}
            </div>
          </section>
        ) : null}
      </div>
    </DetailSection>
  )
}

/**
 * Presidio economico del fascicolo (sezione 6 «Economia», accanto al Conto economico): ciò che il Conto
 * economico non mostra — preventivo accettato e conferimento firmato (art. 13 L. 247/2012), compenso pattuito,
 * provvedimenti economici da controllare e tempo registrato. Contributo unificato, parcella, pagamento, spese e
 * fattura si leggono solo nel Conto economico, per non mostrare lo stesso dato con due stati diversi.
 */
function PresidioEconomicoSection({ data, onOpen, onOpenEconomicControl, onCalculateContribution, defaultOpen = false, loading = false }:{data:FascicoloDetailData; onOpen?:()=>void; onOpenEconomicControl:()=>void; onCalculateContribution:()=>void; defaultOpen?:boolean; loading?:boolean}) {
  const regia = data.regia
  const economics = regia.economics
  const regiaReady = !loading && regia.page_state !== 'lazy_non_caricata'
  const preventivoHref = recordHref(economics, 'preventivoHref', `/preventivi/nuovo?id_fascicolo=${encodeURIComponent(data.fascicolo.id)}`)
  const conferimentoHref = recordHref(economics, 'conferimentoHref', `/preventivi/conferimento/nuovo?id_fascicolo=${encodeURIComponent(data.fascicolo.id)}`)
  const sentenzeCount = sentenzeEconomicheCount(data.sentenzeEconomiche)
  const tempo = data.economics.find((item) => item.id === 'tempo')
  const fatturazioneHref = recordHref(economics, 'fatturazioneHref', `/fatturazione?id_fascicolo=${encodeURIComponent(data.fascicolo.id)}`)
  return (
    <DetailSection id="presidio-economico" title="Preventivo, conferimento e controlli economici" icon={<WalletCards size={17}/>} defaultOpen={defaultOpen} onOpen={onOpen}>
      <article id="economia" className="iu-fas-regia">
        <span id="workflow" className="iu-fas-anchor-alias" aria-hidden="true"/>
        <span id="sentenze-economiche" className="iu-fas-anchor-alias" aria-hidden="true"/>
        <h4>Presidio economico</h4>
        {regiaReady ? (
          <>
            <div className="iu-fas-regia-action-list">
              <RegiaActionCard label="Preventivo accettato" value={recordBool(economics, 'preventivoAccepted') ? 'Si' : 'No'} note={recordBool(economics, 'preventivoAccepted') ? 'Apri preventivo' : 'Apri per accettare o creare'} href={preventivoHref} tone={recordBool(economics, 'preventivoAccepted') ? 'success' : 'warning'}/>
              <RegiaActionCard label="Conferimento firmato" value={recordBool(economics, 'conferimentoSigned') ? 'Si' : 'No'} note={recordBool(economics, 'conferimentoSigned') ? 'Apri conferimento' : 'Apri il conferimento'} href={conferimentoHref} tone={recordBool(economics, 'conferimentoSigned') ? 'success' : 'warning'}/>
              <RegiaActionButton label="Provvedimenti economici" value={sentenzeCount ? `${sentenzeCount} controlli` : 'Nessun controllo aperto'} note="Liquidazioni, spese e distrazioni lette dai provvedimenti del fascicolo." onClick={onOpenEconomicControl} tone={sentenzeCount ? 'warning' : 'neutral'}/>
            </div>
            {tempo ? <div className="iu-fas-regia-action-list iu-fas-regia-action-list--compact"><RegiaActionCard label={tempo.label} value={tempo.value} note={tempo.note} href={tempo.href || '#presidio-economico'} tone={tempo.tone}/></div> : null}
            <ul className="iu-fas-regia__facts">
              <li><span>Compenso pattuito</span><strong>{recordText(economics, 'agreedFee', '€ 0,00')}</strong></li>
            </ul>
            {Array.isArray(economics.overrides) && economics.overrides.length ? <p className="iu-fas-regia__warn">Variazione economica presente e registrata.</p> : null}
          </>
        ) : <p className="iu-empty" role="status">Caricamento del presidio economico…</p>}
        <div className="iu-fas-regia__actions" aria-label="Azioni presidio economico">
          <button type="button" onClick={onOpenEconomicControl}><WalletCards size={15}/> Apri presidio economico</button>
          <button type="button" onClick={onCalculateContribution}><Calculator size={15}/> Calcola contributo unificato</button>
          <a href={fatturazioneHref}><FileText size={15}/> Parcelle e proforma del fascicolo</a>
        </div>
      </article>
    </DetailSection>
  )
}

/**
 * Controlli del fascicolo (sezione 8 «Registro»): presìdi operativi e conformità e qualità dei dati,
 * con il comando di attivazione. Prima comparivano anche dentro il presidio, con un secondo riepilogo.
 */
function ControlliFascicoloSection({ data, returnHref, defaultOpen = false }:{data:FascicoloDetailData; returnHref:string; defaultOpen?:boolean}) {
  const operational = data.operationalPresidio
  const operationalNext = operational.nextAction || operational.actions[0]
  const operationalSource = visibleDocumentSource(operationalNext?.source || operationalNext?.evidence)
  const operationalCardNote = operationalNext
    ? [
        operationalNext.title,
        operationalSource
          ? `Fonte: ${operationalSource}`
          : 'Apri il controllo prioritario',
      ].join(' · ')
    : operational.summary || 'Nessun controllo prioritario aperto'
  const qualityIssues = data.quality.filter((item) => !item.ok).length
  return (
    <DetailSection id="controlli-fascicolo" title="Controlli di conformità e qualità" icon={<ShieldCheck size={17}/>} count={qualityIssues + operational.actions.length} defaultOpen={defaultOpen}>
      <h4>Controlli prioritari</h4>
      <div className="iu-fas-regia-action-list">
        <RegiaActionCard label="Presìdi del fascicolo" value={operational.statusLabel || 'Da verificare'} note={operationalCardNote} href={operationalNext?.href || '#presidio-conformita'} tone={operational.tone}/>
      </div>
      <FascicoloCompliancePanel data={data} returnHref={returnHref}/>
    </DetailSection>
  )
}

function relataStatusDisplayLabel(value: string): string {
  const key = normaliseText(value)
  if (key === 'superato') return 'completato'
  if (key === 'da acquisire') return 'da acquisire'
  if (key === 'da completare') return 'da completare'
  if (key === 'da preparare') return 'da preparare'
  if (key === 'da firmare') return 'da firmare'
  if (key === 'in attesa') return 'in attesa'
  if (key === 'monitorato') return 'monitorato'
  if (key === 'prova depositata') return 'prova depositata'
  if (key === 'storico gestito') return 'storico gestito'
  return value.replace(/_/g, ' ')
}

function NotificationRelataMonitor({ data }:{data:FascicoloDetailData}) {
  const monitor = data.notificationRelata
  const proofDeposited = monitor.proofDeposited || monitor.status === 'prova_depositata'
  const legacyHandled = monitor.legacyAssumedHandled || monitor.status === 'storico_gestito'
  const historicalEvidence = monitor.status === 'riscontri_storici'
  const alreadySent = proofDeposited || legacyHandled || monitor.notificationAlreadySent || ['ricevute_da_completare', 'prova_raccolta'].includes(monitor.status)
  const canPrepareNotification = !alreadySent && ['monitoraggio', 'nessuna_notifica', 'da_preparare', 'da_firmare', 'pronta_invio'].includes(monitor.status)
  const canDepositProof = !legacyHandled && !historicalEvidence && (alreadySent || monitor.proofDocuments > 0 || monitor.proofComplete)
  const actions = [
    { label: monitor.primaryLabel || 'Apri presidio', href: monitor.primaryHref, icon: monitor.status === 'da_acquisire' ? <FileDown size={15}/> : <FileSignature size={15}/>, show: true },
    { label: 'Acquisisci dal portale', href: monitor.acquisitionHref, icon: <FileDown size={15}/>, show: monitor.releaseDetected },
    { label: 'Prepara relata', href: monitor.prepareHref, icon: <FileSignature size={15}/>, show: canPrepareNotification },
    { label: monitor.depositLabel || (alreadySent ? 'Deposita prova' : 'Prepara deposito prova'), href: monitor.depositHref, icon: monitor.depositLabel ? <FileCheck2 size={15}/> : <Send size={15}/>, show: !proofDeposited && (Boolean(monitor.depositLabel) || canDepositProof) },
  ].filter((item, index, rows) => item.href && rows.findIndex((row) => row.href === item.href) === index)
    .filter((item) => item.show)
  return (
    <div className={`iu-fas-relata-monitor iu-fas-relata-monitor--${monitor.tone}`}>
      <header>
        <div>
          <Badge tone={monitor.tone}>{monitor.statusLabel}</Badge>
          <h3>Presidio notifica e prova</h3>
          <p>{monitor.systemNotification || 'Il fascicolo resta monitorato per documenti d\'ufficio, relata, firma, invio e prova.'}</p>
        </div>
      </header>
      <div className="iu-fas-relata-actions">
        {actions.map((action) => <a href={action.href} key={`${action.label}-${action.href}`}>{action.icon}{action.label}</a>)}
      </div>
      <div className="iu-fas-relata-flow">
        {monitor.steps.map((step, index) => (
          <article key={step.id || `${step.label}-${index}`} className={`iu-fas-relata-flow__step is-${step.status}`}>
            <span>{index + 1}</span>
            <div>
              <strong>{step.label}</strong>
              <small>{step.detail}</small>
            </div>
            <em>{relataStatusDisplayLabel(step.status)}</em>
          </article>
        ))}
      </div>
      {monitor.releasedDocuments.length ? (
        <section className="iu-fas-relata-list">
          <h4>Documenti rilasciati da acquisire</h4>
          {monitor.releasedDocuments.map((doc, index) => (
            <article key={doc.documentoId || doc.riferimentoPortale || `${doc.nome}-${index}`}>
              <FileDown size={16}/>
              <div>
                <strong>{doc.nome || doc.tipo || 'Documento d\'ufficio'}</strong>
                <span>{[doc.fontePortale || 'Portale Servizi', doc.ufficio, doc.numeroRg && doc.annoRg ? `R.G. ${doc.numeroRg}/${doc.annoRg}` : '', doc.dataDeposito ? formatDateIt(doc.dataDeposito, doc.dataDeposito) : ''].filter(Boolean).join(' · ')}</span>
              </div>
              {doc.notificaRichiesta ? <Badge tone="warning">Relata richiesta</Badge> : null}
            </article>
          ))}
        </section>
      ) : null}
      {monitor.documents.length ? (
        <details className="iu-fas-relata-list iu-fas-relata-monitorati">
          <summary><h4>Documenti monitorati ({monitor.documents.length})</h4></summary>
          {monitor.documents.map((doc, index) => (
            <article key={doc.id || `${doc.name}-${index}`}>
              <FileText size={16}/>
              <div>
                <strong>{doc.href ? <a href={doc.href}>{doc.name}</a> : doc.name}</strong>
                <span>{[doc.kindLabel || doc.kind.replace(/_/g, ' '), doc.statusLabel || relataStatusDisplayLabel(doc.status)].filter(Boolean).join(' · ')}</span>
              </div>
            </article>
          ))}
        </details>
      ) : null}
      {!monitor.releasedDocuments.length && !monitor.documents.length ? (
        <p className="iu-empty">Nessun documento d'ufficio da acquisire. Il collegamento al Portale Servizi resta pronto con dati del fascicolo.</p>
      ) : null}
    </div>
  )
}

function fLabel(value: string) {
  return value || 'Fascicolo'
}

type PortalCatalogRow = {
  id: string
  name: string
  type: string
  role: string
  date: string
  sender: string
  source: string
  imported: boolean
  available: boolean
  tone: FascicoloRow['tone']
}

const documentListSectionIds = ID_SEZIONI_DOCUMENTO

const catalogTransientStatuses = new Set([408, 423, 429, 502, 503, 504])

const documentListSectionOptions: DocumentSectionOption[] = [...SEZIONI_DOCUMENTO]

function documentSearchText(doc: FascicoloDocument): string {
  return normaliseText([doc.type, doc.rawType, doc.name, doc.source, doc.portalClass, doc.portalName, doc.portalSender, doc.statusLabel, doc.catalogRole, doc.catalogLabel, doc.catalogSection, doc.catalogEvidence, doc.depositRole, ...doc.tags].join(' '))
}

function uniqueFascicoloDocuments(documents: FascicoloDocument[]): FascicoloDocument[] {
  const seen = new Set<string>()
  return documents.filter((doc) => {
    if (!doc.id || seen.has(doc.id)) return false
    seen.add(doc.id)
    return true
  })
}

function visibleDocumentTags(doc: FascicoloDocument): string[] {
  const seen = new Set<string>()
  // I marcatori interni delle bozze («bozza-passo:…») non si mostrano: resta «Bozza preparata da IUSENTRA».
  return etichetteVisibili(doc.tags, doc.studioDraft)
    .filter((tag) => {
      const key = normaliseText(tag)
      if (!key || /(quickorganizer|import_esterno|backend|frontend|payload|runtime|legacy)/.test(key)) return false
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
}

function isPortalAcquiredDocument(doc: FascicoloDocument): boolean {
  const text = documentSearchText(doc)
  return Boolean(doc.portalClass || doc.portalName || doc.portalDate || doc.portalSender || /portale|polisweb|pst|pdp|pat|ptt|sigit|telematico/.test(text))
}

function isCommunicationDocument(doc: FascicoloDocument): boolean {
  if (doc.catalogRole === 'comunicazione') return true
  if (doc.catalogSection === 'comunicazioni' && !['prova_notifica', 'relata'].includes(doc.catalogRole)) return true
  return /(pec|cancelleria|comunicazion|notifica|relata|busta|rdac|rac|esito|ricevut|accettazion|consegna)/.test(documentSearchText(doc))
}

type NotificationProofKind = 'atto_notificato' | 'relata' | 'pec' | 'rac' | 'rdac' | 'attestazione' | ''

function notificationProofKind(doc: FascicoloDocument): NotificationProofKind {
  if (/^(?:copia\s+non\s+crittografata\s+)?deposito\s+telematico\s*:/i.test(doc.name.trim())) return ''
  const text = documentSearchText(doc)
  const notificationContext = /(notifica|notificaz|originale notificato|legge n\.?\s*53|l\.?\s*53|notifica[_\s-]*id)/.test(text)
  if (notificationContext && /relata/.test(text)) return 'relata'
  if (/originale notificato/.test(text) && /(ricorso|citazione|comparsa|memoria|istanza|atto|decreto)/.test(text)) return 'atto_notificato'
  if (notificationContext && /(accettazione|rac)/.test(text)) return 'rac'
  if (notificationContext && /(consegna|rdac|avvenuta consegna)/.test(text)) return 'rdac'
  if (notificationContext && /(pec inviata|postacert|messaggio pec|\.eml)/.test(text)) return 'pec'
  if (notificationContext && /attestazione di conform/.test(text)) return 'attestazione'
  return ''
}

function isNotificationProofDocument(doc: FascicoloDocument): boolean {
  return Boolean(notificationProofKind(doc))
}

function isNotificationCommunicationDocument(doc: FascicoloDocument): boolean {
  return ['atto_notificato', 'pec', 'rac', 'rdac', 'attestazione'].includes(notificationProofKind(doc))
}

function notificationProofLabel(doc: FascicoloDocument): string {
  const kind = notificationProofKind(doc)
  if (kind === 'atto_notificato') return 'Atto notificato'
  if (kind === 'relata') return 'Relata'
  if (kind === 'pec') return 'PEC inviata'
  if (kind === 'rac') return 'RAC'
  if (kind === 'rdac') return 'RdAC'
  if (kind === 'attestazione') return 'Attestazione'
  return 'Prova notifica'
}

function notificationCommunicationDetail(doc: FascicoloDocument, storico: boolean): string {
  const kind = notificationProofKind(doc)
  if (kind === 'atto_notificato') return storico
    ? 'Atto notificato conservato nel fascicolo. Le relative ricevute sono consultabili nello storico.'
    : 'Atto notificato: documento allegato alla PEC di notifica. Per la prova usa l’originale con RAC e RdAC (art. 3-bis L. 53/1994).'
  if (kind === 'rac') return 'Ricevuta di accettazione della notifica PEC conservata nel fascicolo.'
  if (kind === 'rdac') return 'Ricevuta di avvenuta consegna della notifica PEC conservata nel fascicolo.'
  if (kind === 'pec') return 'Messaggio PEC di invio notifica collegato al documento notificato.'
  if (kind === 'attestazione') return 'Attestazione di conformità collegata alla notifica.'
  return 'Prova di notifica conservata nel fascicolo.'
}

function depositIssueLabel(row: { label?: string; message?: string; note?: string }): string {
  const text = normaliseText(`${row.label || ''} ${row.message || ''}`)
  if (/atto principale/.test(text)) return 'Atto principale'
  if (/codice oggetto|catalogo/.test(text)) return 'Codice deposito'
  if (/ufficio|registro|rg/.test(text)) return 'Dati fascicolo'
  if (/pdf\/?a/.test(text)) return 'Formato atto'
  if (/file|slot|documento non collegato|documento vuoto/.test(text)) return 'Documento busta'
  if (/hash|datiatto|xml|schema|busta|indice/.test(text)) return 'Pacchetto'
  if (/firm|firma|pin|token/.test(text)) return 'Firma'
  if (/preventivo|conferimento|pagamento|acconto|fattura/.test(text)) return 'Informazione studio'
  return row.label || 'Controllo'
}

function depositIssueMessage(row: { message?: string; note?: string; label?: string }): string {
  const text = normaliseText(`${row.message || ''} ${row.note || ''} ${row.label || ''}`)
  if (/hash documento assente|calcolare l'?hash|calcol.*hash/.test(text)) return 'Ricalcola l’impronta del documento prima della generazione.'
  if (/file non collegato|documento non collegato|collega il documento/.test(text)) return 'Collega il documento richiesto alla busta.'
  if (/file non apribile|ricarica il documento|correggi il collegamento/.test(text)) return 'Ricarica il documento oppure correggi il collegamento.'
  if (/documento vuoto|file valido/.test(text)) return 'Ricarica un file valido.'
  return depositUserFacingMessage(row.message || row.note || row.label || 'Controllo registrato')
}

function isDecisiveDepositIssue(row: { tone?: string; label?: string; message?: string; note?: string }): boolean {
  if (row.tone !== 'danger') return false
  const text = normaliseText(`${row.label || ''} ${row.message || ''} ${row.note || ''}`)
  if (/firm|firma|pin|token|certificat/.test(text)) return false
  if (/preventivo|conferimento|pagamento|acconto|fattura|onorari|cliente|avvocato referente|recapito|email|controparte/.test(text)) return false
  return /(atto principale|codice oggetto|catalogo ufficiale|ufficio|registro|rg|documento selezionato|file|percorso|hash|datiatto|xml|schema|busta|indice|pdf\/?a|dimensione|slot|obbligator)/.test(text)
}

function requiresPackageSignature(doc: FascicoloDocument): boolean {
  const proofKind = notificationProofKind(doc)
  if (proofKind && proofKind !== 'relata') return false
  return !doc.signed
}

function documentHasSignedContainerExtension(doc: FascicoloDocument | undefined): boolean {
  return Boolean(doc?.name && /\.(p7m|sig|pkcs7)$/i.test(doc.name.trim()))
}

function documentExplicitlyRequiresSignature(doc: FascicoloDocument | undefined): boolean {
  if (!doc) return false
  const text = normaliseText(`${doc.name} ${doc.type} ${doc.tags.join(' ')}`)
  if (documentHasSignedContainerExtension(doc)) return false
  return /(firma richiesta|firma obbligatoria|firmare obbligatoriamente|sottoscrizione obbligatoria|da sottoscrivere)/.test(text)
}

function packageDocumentSignatureLabel(doc: FascicoloDocument): string {
  if (doc.signed) return 'Firmato'
  if (documentExplicitlyRequiresSignature(doc)) return 'Da firmare'
  return 'Firma non necessaria'
}

function defaultSignatureRequiredForDepositRole(doc: FascicoloDocument | undefined, role: DepositDocumentRole): boolean {
  if (!doc || doc.signed || !requiresPackageSignature(doc)) return false
  return role === 'atto_principale' || role === 'procura' || documentExplicitlyRequiresSignature(doc)
}

function buildDepositPecBody(documenti: string[]): string {
  const files = documenti.map((item) => item.trim()).filter(Boolean)
  const elenco = files.length
    ? `\n\nIl pacchetto contiene i seguenti documenti:\n${files.map((name) => `- ${name}`).join('\n')}`
    : ''
  return [
    'Egregio sig. Cancelliere,',
    '',
    `Allego alla presente il pacchetto di deposito telematico.${elenco}`,
    '',
    '',
  ].join('\n')
}

function portalCatalogRole(value: string): { label: string; tone: FascicoloRow['tone']; depositCandidate: boolean } {
  const text = normaliseText(value)
  if (/(sentenza|ordinanza|decreto|provvediment|verbale)/.test(text)) return { label: 'Provvedimento', tone: 'purple', depositCandidate: false }
  if (/(ricevut|accettazion|consegna|rdac|rac|esito|cancelleria|pec|comunicazion)/.test(text)) return { label: 'Ricevuta / cancelleria', tone: 'info', depositCandidate: false }
  if (/(atto principale|\batto\b|\bricorso\b|\bcitazione\b|\bcomparsa\b|\bmemoria\b|\bistanza\b|deduzion|conclusionale)/.test(text)) return { label: 'Atto', tone: 'primary', depositCandidate: true }
  if (/(allegato|procura|documento|contratto|quietanza)/.test(text)) return { label: 'Allegato', tone: 'neutral', depositCandidate: true }
  return { label: 'Da classificare', tone: 'warning', depositCandidate: false }
}

function isDepositCandidateDocument(doc: FascicoloDocument): boolean {
  if (['atto_principale', 'atto_difensivo', 'procura', 'prova_notifica', 'relata', 'contributo_unificato', 'nota_iscrizione_ruolo', 'provvedimento', 'allegato'].includes(doc.catalogRole)) {
    return doc.depositCandidate !== false
  }
  if (doc.depositCandidate !== undefined) return doc.depositCandidate
  if (isCommunicationDocument(doc)) return false
  if (!isPortalAcquiredDocument(doc)) return true
  return portalCatalogRole(`${doc.portalClass} ${doc.type} ${doc.name}`).depositCandidate
}

function isDepositManualSelectableDocument(doc: FascicoloDocument): boolean {
  if (doc.catalogRole === 'comunicazione' || doc.depositRole === 'fuori_busta') return false
  if (isCommunicationDocument(doc)) return false
  return true
}

function isMainActCandidateDocument(doc: FascicoloDocument): boolean {
  if (doc.catalogRole === 'atto_principale') return true
  if (doc.catalogRole === 'atto_difensivo' && doc.catalogConfidence >= 80) return true
  if (doc.catalogConfidence >= 70 && ['allegato', 'classificato_storico', 'comunicazione', 'contributo_unificato', 'economia_fascicolo', 'nota_iscrizione_ruolo', 'procura', 'prova_notifica', 'provvedimento', 'relata'].includes(doc.catalogRole)) return false
  const text = documentSearchText(doc)
  if (/(procura|contratto|contributo|pagopa|marca|nota iscrizione|nir|ricevut|accettazion|consegna|rdac|rac|relata|pec|notifica_id|perizia|ctu|ctp|perital|verbale|sentenza|ordinanza|decreto|provvediment|liquidazione)/.test(text)) return false
  return /(\batto\b|\bricorso\b|\bcitazione\b|\bcomparsa\b|\bmemoria\b|\bistanza\b|\bappello\b|\breclamo\b|\bopposizione\b|deduzion)/.test(text)
}

function isMainActSlot(slot: Record<string, unknown>): boolean {
  const slotKey = recordText(slot, 'slotKey').toUpperCase()
  const type = recordText(slot, 'type').toUpperCase()
  return slotKey === 'ATTO_PRINCIPALE' || type === 'ATTO_PRINCIPALE'
}

function mainActCandidateScore(doc: FascicoloDocument): number {
  if (!isMainActCandidateDocument(doc)) return 0
  const text = documentSearchText(doc)
  let score = 10
  if (doc.catalogRole === 'atto_principale') score += 80
  if (doc.catalogRole === 'atto_difensivo') score += 55
  if (doc.signed) score += 30
  if (/(^|[^a-z])atto([^a-z]|$)|attoacq|atto acquisito|atto giudiziario/.test(text)) score += 25
  if (/\bricorso\b|\bcitazione\b|\bcomparsa\b|\bappello\b|\breclamo\b|\bopposizione\b/.test(text)) score += 20
  if (/\bmemoria\b|\bistanza\b|deduzion|conclusion/.test(text)) score += 12
  return score
}

function preferredMainActCandidateDocument(documents: FascicoloDocument[]): FascicoloDocument | undefined {
  return documents
    .map((doc, index) => ({ doc, index, score: mainActCandidateScore(doc) }))
    .filter((row) => row.score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index)[0]?.doc
}

function documentOperationalRole(doc: FascicoloDocument): { label: string; detail: string; tone: FascicoloRow['tone'] } {
  if (isNotificationProofDocument(doc)) {
    return { label: notificationProofLabel(doc), detail: 'Prova di notifica già presente nel fascicolo: si usa per il deposito prova, senza nuovo invio.', tone: 'info' }
  }
  if (doc.catalogLabel && doc.catalogConfidence >= 70) {
    const tone: FascicoloRow['tone'] =
      doc.catalogSection === 'atti' ? 'primary'
        : doc.catalogSection === 'provvedimenti' ? 'purple'
          : doc.catalogSection === 'comunicazioni' ? 'info'
            : doc.catalogSection === 'pagamenti' ? 'success'
              : doc.catalogSection === 'allegati' ? 'neutral'
                : 'warning'
    const detail = doc.catalogEvidence
      ? `Catalogato da OCR e dati del fascicolo: ${doc.catalogEvidence}.`
      : 'Catalogato da OCR e dati del fascicolo.'
    return { label: doc.catalogLabel, detail, tone }
  }
  if (isCommunicationDocument(doc)) {
    return { label: 'Ricevuta / comunicazione', detail: 'Fuori dalla busta: presidio cancelleria e ricevute.', tone: 'info' }
  }
  if (isPortalAcquiredDocument(doc)) {
    const role = portalCatalogRole(`${doc.portalClass} ${doc.type} ${doc.name}`)
    return {
      label: role.label,
      detail: role.depositCandidate ? 'Documento portale candidato come allegato/atto.' : 'Documento portale tenuto come contesto ufficiale.',
      tone: role.tone,
    }
  }
  if (isDepositCandidateDocument(doc)) {
    return { label: 'Candidato busta', detail: 'Letto dall’intero fascicolo per atto o allegato.', tone: doc.signed ? 'success' : 'warning' }
  }
  return { label: 'Da classificare', detail: 'Presente nel fascicolo, da verificare prima del deposito.', tone: 'warning' }
}

function defaultDepositRoleForDocument(doc: FascicoloDocument | undefined, linkedSlotKey = '', isProposedMainAct = false): DepositDocumentRole {
  if (!doc) return 'allegato'
  const slot = normaliseText(linkedSlotKey)
  const text = documentSearchText(doc)
  if (isProposedMainAct || /atto principale|atto_principale|atto da notificare|atto_da_notificare/.test(slot)) return 'atto_principale'
  if (doc.depositRole === 'atto_principale') return 'atto_principale'
  if (doc.depositRole === 'procura') return 'procura'
  if (doc.depositRole === 'prova_notifica') return 'prova_notifica'
  if (doc.depositRole === 'fuori_busta') return 'fuori_busta'
  if (doc.depositRole === 'contributo_unificato' || doc.catalogRole === 'contributo_unificato') return 'allegato'
  if (doc.depositRole === 'allegato' || doc.catalogRole === 'provvedimento' || doc.catalogRole === 'allegato') return 'allegato'
  if (/procura/.test(slot) || /procura/.test(text)) return 'procura'
  if (/prova|notifica|ricevuta/.test(slot) || notificationProofKind(doc)) return 'prova_notifica'
  if (isCommunicationDocument(doc)) return 'fuori_busta'
  if (/contratto|quietanza|busta paga|cedolin|documento|allegat/.test(text)) return 'allegato'
  return 'allegato'
}

function depositRoleLabel(role: DepositDocumentRole): { label: string; tone: FascicoloRow['tone'] } {
  if (role === 'atto_principale') return { label: 'Atto principale', tone: 'primary' }
  if (role === 'procura') return { label: 'Procura alle liti', tone: 'purple' }
  if (role === 'allegato_prova') return { label: 'Allegato', tone: 'success' }
  if (role === 'prova_notifica') return { label: 'Prova notifica', tone: 'info' }
  if (role === 'fuori_busta') return { label: 'Fuori busta', tone: 'neutral' }
  return { label: 'Allegato', tone: 'neutral' }
}

function depositRoleDisplayLabelForDocument(doc: FascicoloDocument, role: DepositDocumentRole): string {
  const technicalLabel = depositRoleLabel(role).label
  if (role !== 'allegato' || !doc.catalogLabel || doc.catalogConfidence < 70) return technicalLabel
  if (['atto_difensivo', 'contributo_unificato', 'nota_iscrizione_ruolo', 'provvedimento', 'relata', 'prova_notifica', 'procura'].includes(doc.catalogRole)) {
    return `${doc.catalogLabel} (allegato busta)`
  }
  if (doc.catalogSection === 'pagamenti') return `${doc.catalogLabel} (allegato busta)`
  return technicalLabel
}

function normaliseDepositClassificationMainAct(
  classificationById: Record<string, DepositDocumentClassification>,
  preferredMainActId = '',
  validMainActIds?: ReadonlySet<string>,
): Record<string, DepositDocumentClassification> {
  const entries = Object.entries(classificationById)
  const preferredSelected = preferredMainActId ? entries.find(([id, row]) => id === preferredMainActId && row.selected) : undefined
  const validSelectedMain = entries.find(([id, row]) => row.selected && row.role === 'atto_principale' && (!validMainActIds || validMainActIds.has(id)))
  const selectedMain = validSelectedMain
    || preferredSelected
    || entries.find(([id, row]) => row.selected && row.role === 'atto_principale' && id === preferredMainActId)
    || entries.find(([, row]) => row.selected && row.role === 'atto_principale')
  const selectedMainId = selectedMain?.[0] || ''
  if (!selectedMainId) return classificationById
  let changed = false
  const next = Object.fromEntries(entries.map(([id, row]) => {
    if (id === selectedMainId && row.role !== 'atto_principale') {
      changed = true
      return [id, { ...row, role: 'atto_principale' as DepositDocumentRole }]
    }
    if (row.selected && row.role === 'atto_principale' && id !== selectedMainId) {
      changed = true
      return [id, { ...row, role: 'allegato' as DepositDocumentRole }]
    }
    return [id, row]
  }))
  return changed ? next : classificationById
}

function depositSelectionRole(doc: FascicoloDocument, isMainAct: boolean, selectedRole?: DepositDocumentRole): { label: string; tone: FascicoloRow['tone'] } {
  if (selectedRole) {
    const role = depositRoleLabel(selectedRole)
    if (selectedRole === 'atto_principale') return { label: role.label, tone: doc.signed ? 'success' : 'warning' }
    return role
  }
  if (isMainAct) return { label: 'Atto principale', tone: doc.signed ? 'success' : 'warning' }
  const proof = notificationProofKind(doc)
  if (proof) return { label: notificationProofLabel(doc), tone: 'info' }
  if (isMainActCandidateDocument(doc)) return { label: 'Atto candidato', tone: doc.signed ? 'success' : 'warning' }
  const role = documentOperationalRole(doc)
  if (role.label === 'Candidato busta') return { label: 'Allegato', tone: role.tone }
  return { label: role.label, tone: role.tone }
}

function depositDocumentMatchesSlot(slot: Record<string, unknown>, doc: FascicoloDocument): boolean {
  const slotText = normaliseText([
    recordText(slot, 'slotKey'),
    recordText(slot, 'label'),
    recordText(slot, 'type'),
    recordText(slot, 'message'),
  ].join(' '))
  const docText = documentSearchText(doc)
  if (/atto principale|atto_principale|atto da notificare|atto_da_notificare/.test(slotText)) return isMainActCandidateDocument(doc)
  if (/procura/.test(slotText)) return doc.catalogRole === 'procura' || /procura/.test(docText)
  if (/contributo|pagamento|pagopa/.test(slotText)) return doc.catalogRole === 'contributo_unificato' || /(contributo|unificato|pagopa|ricevuta telematica|rt xml)/.test(docText)
  if (/marca|bollo/.test(slotText)) return /(marca|bollo)/.test(docText)
  if (/nota iscrizione|nir/.test(slotText)) return /(nota iscrizione|nir|iscrizione a ruolo)/.test(docText)
  if (/prova|notifica|ricevuta/.test(slotText)) return Boolean(notificationProofKind(doc)) || /(prova|notifica|ricevut)/.test(docText)
  if (/allegat|documento/.test(slotText)) return isDepositCandidateDocument(doc) && !isMainActCandidateDocument(doc)
  return false
}

function slotMatchesDepositRole(slot: Record<string, unknown>, role: DepositDocumentRole): boolean {
  const uiRole = normaliseDepositRoleForUi(role)
  const slotText = normaliseText(`${recordText(slot, 'slotKey')} ${recordText(slot, 'label')} ${recordText(slot, 'type')}`)
  if (/atto principale|atto_principale|atto da notificare|atto_da_notificare/.test(slotText)) return uiRole === 'atto_principale'
  if (/procura/.test(slotText)) return uiRole === 'procura'
  if (/prova|notifica|ricevuta|rac|rdac/.test(slotText)) return uiRole === 'prova_notifica'
  if (/allegat|documento/.test(slotText)) return uiRole === 'allegato'
  return false
}

function depositSelectionSatisfiesSlot(
  slot: Record<string, unknown>,
  selectedDocuments: FascicoloDocument[],
  mainAct: FascicoloDocument | undefined,
  classificationById: Record<string, DepositDocumentClassification> = {},
): boolean {
  const linkedDocumentId = recordText(slot, 'documentId')
  if (linkedDocumentId) return selectedDocuments.some((doc) => doc.id === linkedDocumentId)
  const slotText = normaliseText(`${recordText(slot, 'slotKey')} ${recordText(slot, 'label')} ${recordText(slot, 'type')}`)
  if (/atto principale|atto_principale|atto da notificare|atto_da_notificare/.test(slotText)) return Boolean(mainAct)
  if (selectedDocuments.some((doc) => slotMatchesDepositRole(slot, classificationById[doc.id]?.role || defaultDepositRoleForDocument(doc)))) return true
  return selectedDocuments.some((doc) => depositDocumentMatchesSlot(slot, doc))
}

function slotStatusDisplay(value: string, linked = false): { label: string; tone: FascicoloRow['tone'] } {
  const key = String(value || '').trim().toUpperCase()
  if (key === 'VALIDO') return { label: 'Collegato', tone: 'success' }
  if (key === 'WARNING') return { label: 'Da verificare', tone: 'warning' }
  if (key === 'NON_APPLICABILE') return { label: 'Non richiesto', tone: 'neutral' }
  if (key === 'MANCANTE') return { label: linked ? 'Collegato' : 'Da scegliere', tone: linked ? 'primary' : 'warning' }
  if (key === 'NON_VALIDO') return { label: linked ? 'Da correggere' : 'Da scegliere', tone: 'warning' }
  return { label: linked ? 'Collegato' : 'Da scegliere', tone: linked ? 'primary' : 'warning' }
}

function depositCatalogRequirementLabel(value: string): string {
  const clean = value.trim().replace(/\s+/g, ' ')
  return clean ? clean.charAt(0).toUpperCase() + clean.slice(1) : 'Requisito deposito'
}

function depositCatalogRequirementKind(label: string): 'file' | 'data' {
  const text = normaliseText(label)
  if (/(anagrafica|valore causa|data citazione|istanze|riferimento procedimento|dati procedura|dati terzi|modifiche anagrafica)/.test(text)) return 'data'
  return 'file'
}

function depositCatalogSlotKey(label: string, index: number): string {
  const text = normaliseText(label)
  if (/atto da notificare/.test(text)) return 'ATTO_DA_NOTIFICARE'
  if (/atto principale/.test(text)) return 'ATTO_PRINCIPALE'
  if (/procura/.test(text)) return 'PROCURA'
  if (/contributo/.test(text)) return 'CONTRIBUTO_UNIFICATO'
  if (/nota iscrizione|nir/.test(text)) return 'NOTA_ISCRIZIONE_RUOLO'
  if (/provvedimento impugnato/.test(text)) return 'PROVVEDIMENTO_IMPUGNATO'
  if (/prova notifica/.test(text)) return 'PROVA_NOTIFICA'
  if (/relata|richiesta/.test(text)) return 'RELATA_NOTIFICA'
  if (/destinatari/.test(text)) return 'DESTINATARI'
  if (/ricevute/.test(text)) return 'RICEVUTE'
  if (/allegati/.test(text)) return 'ALLEGATI'
  return `REQUISITO_CATALOGO_${index + 1}`
}

function depositCatalogSlotType(label: string): string {
  const text = normaliseText(label)
  if (/atto da notificare/.test(text)) return 'ATTO_DA_NOTIFICARE'
  if (/atto principale/.test(text)) return 'ATTO_PRINCIPALE'
  if (/procura/.test(text)) return 'PROCURA'
  if (/contributo/.test(text)) return 'CONTRIBUTO_UNIFICATO'
  if (/nota iscrizione|nir/.test(text)) return 'NOTA_ISCRIZIONE_RUOLO'
  if (/prova notifica|provvedimento impugnato|relata|ricevute|allegati/.test(text)) return 'DOCUMENTO'
  return depositCatalogRequirementKind(label) === 'data' ? 'DATO_DEPOSITO' : 'DOCUMENTO'
}

function depositCatalogSlotRequired(label: string): boolean {
  const text = normaliseText(label)
  if (depositCatalogRequirementKind(label) === 'data') return false
  if (/allegati|ricevute|destinatari/.test(text)) return false
  return true
}

function buildDepositCatalogSlots(
  selectedType: FascicoloDepositCatalogEntry | undefined,
  baseSlots: Array<Record<string, unknown>>,
): Array<Record<string, unknown>> {
  const catalogDocuments = (selectedType?.ui.documents || []).map((item) => item.trim()).filter(Boolean)
  if (!catalogDocuments.length) return [...baseSlots]
  const baseByKey = new Map<string, Record<string, unknown>>()
  baseSlots.forEach((slot) => {
    const key = recordText(slot, 'slotKey').toUpperCase()
    if (key) baseByKey.set(key, slot)
  })
  const mainActBaseSlot = baseSlots.find((slot) => /atto principale|atto_principale/.test(normaliseText([
    recordText(slot, 'slotKey'),
    recordText(slot, 'label'),
    recordText(slot, 'type'),
  ].join(' '))))
  const used = new Set<string>()
  const catalogSlots: Array<Record<string, unknown>> = catalogDocuments.map((label, index) => {
    const slotKey = depositCatalogSlotKey(label, index)
    const baseSlotKey = slotKey === 'ATTO_DA_NOTIFICARE' ? 'ATTO_PRINCIPALE' : slotKey
    const baseSlot = baseByKey.get(slotKey) || baseByKey.get(baseSlotKey) || (slotKey === 'ATTO_DA_NOTIFICARE' ? mainActBaseSlot : undefined)
    if (baseSlot) used.add(baseSlotKey)
    if (baseSlot) {
      const actualBaseKey = recordText(baseSlot, 'slotKey').toUpperCase()
      if (actualBaseKey) used.add(actualBaseKey)
    }
    if (baseSlot && baseSlotKey !== slotKey) used.add(slotKey)
    const kind = depositCatalogRequirementKind(label)
    const labelText = depositCatalogRequirementLabel(label)
    const useCatalogLabel = slotKey === 'ATTO_DA_NOTIFICARE'
    return {
      ...(baseSlot || {}),
      slotKey,
      label: useCatalogLabel ? labelText : (recordText(baseSlot, 'label') || labelText),
      type: useCatalogLabel ? depositCatalogSlotType(label) : (recordText(baseSlot, 'type') || depositCatalogSlotType(label)),
      required: baseSlot ? recordBool(baseSlot, 'required') : depositCatalogSlotRequired(label),
      sortOrder: recordText(baseSlot, 'sortOrder') || String((index + 1) * 10),
      status: recordText(baseSlot, 'status') || (kind === 'data' ? 'WARNING' : 'MANCANTE'),
      catalogOnly: !baseSlot,
      catalogRequirementKind: kind,
      message: recordText(baseSlot, 'message') || (
        kind === 'data'
          ? 'Dato richiesto dal tipo deposito selezionato: verifica nel pannello dati deposito.'
          : 'Documento richiesto dal tipo deposito selezionato.'
      ),
      suggestedAction: recordText(baseSlot, 'suggestedAction') || (
        kind === 'data'
          ? 'Controlla il dato prima della generazione della busta.'
        : 'Classifica o seleziona il documento corretto nella lista Documenti da inviare.'
      ),
    }
  })
  const catalogUsesNotifiableAct = catalogSlots.some((slot) => recordText(slot, 'slotKey').toUpperCase() === 'ATTO_DA_NOTIFICARE')
  const linkedExtraSlots = baseSlots.filter((slot) => {
    const key = recordText(slot, 'slotKey').toUpperCase()
    const text = normaliseText([key, recordText(slot, 'label'), recordText(slot, 'type')].join(' '))
    if (catalogUsesNotifiableAct && /atto principale|atto_principale/.test(text)) return false
    return key && !used.has(key) && recordText(slot, 'documentId')
  })
  return [...catalogSlots, ...linkedExtraSlots]
}

function depositPackageKindLabel(value: string): string {
  const key = normaliseText(value)
  if (key.includes('pct_busta_enc')) return 'Pacchetto deposito'
  if (key.includes('sigp')) return 'Pacchetto Giudice di Pace'
  if (key.includes('pdp')) return 'Pacchetto deposito penale'
  if (key.includes('pat')) return 'Pacchetto giustizia amministrativa'
  if (key.includes('ptt')) return 'Pacchetto giustizia tributaria'
  if (key.includes('unep')) return 'Richiesta ufficio notifiche'
  if (key.includes('pec')) return 'Messaggio PEC con ricevute'
  if (key.includes('portal') || key.includes('upload')) return 'Pacchetto per portale ufficiale'
  return 'Pacchetto da verificare'
}

function depositDeliveryNote(note: string, officialChannel: string, practiceProfileName: string, fallbackChannel: string): string {
  const clean = note.trim()
  if (!clean) return ''
  const context = normaliseText(`${officialChannel} ${practiceProfileName} ${fallbackChannel}`)
  if (/(lavoro|rgl|retribuzion)/.test(context) && /pct civile|civile sicid/.test(normaliseText(clean))) {
    return 'Profilo lavoro applicato: usare il canale PCT lavoro/SICID; per altri registri la Regia richiede il canale corrispondente.'
  }
  return clean
}

function depositVisibleReference(primary: string, fallback: string): string {
  const value = String(primary || '').trim()
  const normalized = normaliseText(value).replace(/\s+/g, '')
  if (value && normalized !== 'nd' && normalized !== 'n.d.') return value
  return String(fallback || '').trim() || 'Da verificare'
}

function depositActCodeFromDocument(doc: FascicoloDocument | undefined, profile: Record<string, unknown>): string {
  const text = normaliseText(`${doc?.type || ''} ${doc?.name || ''} ${recordText(profile, 'procedureCode')} ${recordText(profile, 'practiceId')}`)
  if (/comparsa/.test(text)) return 'COMPARSA_RISPOSTA'
  if (/decreto ingiuntivo|ingiuntiv/.test(text)) return 'DECRETO_INGIUNTIVO'
  if (/appello|impugnazion|reclamo/.test(text)) return 'APPELLO'
  if (/citazion/.test(text)) return 'ATTO_DI_CITAZIONE'
  if (/ricorso/.test(text)) return 'RICORSO'
  if (/memoria|note scritte|conclusionale|replica/.test(text)) return 'MEMORIA'
  if (/istanza/.test(text)) return 'ISTANZA'
  return 'ATTO_GENERICO'
}

function depositRegistryCode(fascicolo: FascicoloFull): string {
  const text = normaliseText(`${fascicolo.type} ${fascicolo.procedureType} ${fascicolo.rg}`)
  if (/lavoro|rgl/.test(text)) return 'RGL'
  if (/volontaria|vg/.test(text)) return 'VG'
  if (/esecuz|rge/.test(text)) return 'RGE'
  return 'RG'
}

function depositActionBlockedReason(ready: boolean, mainAct: FascicoloDocument | undefined, missingSlots: number, unsignedDocs = 0): string {
  if (!mainAct) return 'Seleziona l’atto principale prima di generare la busta.'
  if (missingSlots === 1) return '1 scelta obbligatoria richiede la conferma dell’avvocato.'
  if (missingSlots) return `${missingSlots} scelte obbligatorie richiedono la conferma dell’avvocato.`
  if (unsignedDocs === 1) return '1 documento sarà firmato da IUSENTRA prima della busta.'
  if (unsignedDocs) return `${unsignedDocs} documenti saranno firmati da IUSENTRA prima della busta.`
  if (!ready) return 'Esegui e supera la verifica deposito prima dell’azione finale.'
  return ''
}

function depositGenerationBlockedReason(mainAct: FascicoloDocument | undefined, missingSlots: number): string {
  if (!mainAct) return 'Seleziona l’atto principale prima di generare la busta.'
  if (missingSlots) return `${missingSlots} scelte obbligatorie richiedono la selezione dell’avvocato.`
  return ''
}

function portalDepositHref(officialChannel: string, fallbackChannel: string): string {
  const text = normaliseText(`${officialChannel} ${fallbackChannel}`)
  if (/pdp|penale/.test(text)) return '/pdp'
  if (/pat|siga|amministrativ/.test(text)) return '/portali/pat/acquisizione'
  if (/ptt|sigit|tributar/.test(text)) return '/portali/ptt/acquisizione'
  if (/sigp|giudice di pace|gdp/.test(text)) return '/portali/pst/acquisizione'
  return '/portali/pst/acquisizione'
}

function buildPortalCatalogRows(data: FascicoloDetailData): PortalCatalogRow[] {
  const rows: PortalCatalogRow[] = []
  const add = (row: Omit<PortalCatalogRow, 'id' | 'role' | 'tone'>, seed: string) => {
    const role = portalCatalogRole(`${row.type} ${row.name}`)
    const id = normaliseText([seed, row.name, row.type, row.date, row.sender].filter(Boolean).join('|'))
    if (!id || rows.some((item) => item.id === id)) return
    rows.push({ ...row, id, role: role.label, tone: role.tone })
  }
  for (const dep of data.deposits) {
    for (const doc of dep.portalDocuments) {
      add({
        name: doc.name || 'Documento ufficiale',
        type: doc.type || dep.actType || 'Documento',
        date: doc.date || dep.timestamp,
        sender: doc.sender || dep.pec,
        source: dep.source || 'Portale Servizi',
        imported: doc.imported,
        available: doc.available,
      }, `deposito-${dep.id}`)
    }
  }
  for (const doc of data.documents.filter(isPortalAcquiredDocument)) {
    add({
      name: doc.portalName || doc.name || 'Documento ufficiale',
      type: doc.portalClass || doc.type || 'Documento',
      date: doc.portalDate || doc.documentDate || doc.uploadedAt,
      sender: doc.portalSender,
      source: doc.source || 'Portale Servizi',
      imported: true,
      available: true,
    }, `documento-${doc.id}`)
  }
  return rows.sort((a, b) => `${b.date} ${b.name}`.localeCompare(`${a.date} ${a.name}`, 'it'))
}

function documentAutoSectionId(doc: FascicoloDocument): string {
  if (doc.catalogRole === 'documento_identita') return 'identita'
  if (ID_SEZIONI_DOCUMENTO.has(doc.catalogSection)) return doc.catalogSection
  const text = documentSearchText(doc)
  if (/(relata|notificazion)/.test(text)) return 'notifiche'
  if (/(pec|cancelleria|comunicazion|notifica|busta|rdac|rac|esito|ricevut|accettazion)/.test(text)) return 'comunicazioni'
  if (/(sentenza|ordinanza|decreto|provvediment|verbale)/.test(text)) return 'provvedimenti'
  if (/(atto giudiziario|ricorso|citazione|comparsa|memoria|conclusionale|replica)/.test(text)) return 'atti'
  if (/procura/.test(text)) return 'procure'
  if (/contratto/.test(text)) return 'contratti'
  if (/(parcella|fattura|allegato|documento ufficiale)/.test(text)) return 'allegati'
  return 'da-verificare'
}

function depositCommunicationText(dep: FascicoloDeposit): string {
  return normaliseText([
    dep.status,
    dep.actType,
    dep.message,
    dep.pec,
    dep.source,
    dep.timestamp,
    dep.roleNumber,
    dep.externalId,
    dep.acceptedAt,
    dep.acceptedBy,
  ].join(' '))
}

// Atto del fascicolo d'ufficio acquisito dal portale: è già depositato presso l'ufficio (spesso da altri),
// non ha ricevute PEC dello studio da controllare.
function depositImportedFromPortal(dep: FascicoloDeposit): boolean {
  return /importato da portale/.test(normaliseText(dep.status).replace(/_/g, ' '))
}

// Le chiavi di raggruppamento interne («__2026-05-27__mittente», «COM:…») non sono l'IdBusta ministeriale.
function depositPublicExternalId(dep: FascicoloDeposit): string {
  const value = String(dep.externalId || '').trim()
  return /^__|^COM:/i.test(value) ? '' : value
}

// «27/05/2026 00:00»: l'ora a mezzanotte è il ripiego di una data senza ora, non un orario reale.
function depositDateLabel(value: string): string {
  return String(value || '').replace(/\s+00:00(?::00)?$/, '')
}

function depositMetaLine(dep: FascicoloDeposit): string {
  const docs = dep.documentsCount === 1 ? '1 documento' : dep.documentsCount > 1 ? `${dep.documentsCount} documenti` : ''
  const date = dep.acceptedAt
    ? `Accettato il ${depositDateLabel(dep.acceptedAt)}`
    : dep.sentAt
      ? `Depositato il ${depositDateLabel(dep.sentAt)}`
      : dep.timestamp || 'Data non indicata'
  const role = dep.roleNumber ? `RG ${dep.roleNumber}` : ''
  const publicExternalId = depositPublicExternalId(dep)
  const external = publicExternalId ? `IDBUSTA ${publicExternalId}` : ''
  const registered = /^(scheduler|system|sistema)$/i.test(dep.registeredBy || '') ? 'registrato automaticamente' : dep.registeredBy ? `registrato da ${dep.registeredBy}` : ''
  const source = /^PEC_PCT$/i.test(dep.source || '') ? 'PEC del deposito' : String(dep.source || '').replace(/_/g, ' ')
  return [date, role, external, registered, docs, source].filter(Boolean).join(' - ')
}

function depositStatusLabel(status: string): string {
  const clean = normaliseText(status).replace(/_/g, ' ').trim()
  if (!clean) return 'Da verificare'
  if (/importato da portale/.test(clean)) return 'Importato da portale'
  if (/accettato cancelleria/.test(clean)) return 'Deposito confermato'
  if (/warn controlli/.test(clean)) return 'Controlli con avvisi'
  if (/accettato pec/.test(clean)) return 'Accettato PEC'
  if (/consegnato/.test(clean)) return 'Consegnato'
  if (/errore/.test(clean)) return 'Errore'
  return clean
    .split(/\s+/)
    .map((word) => word ? `${word.charAt(0).toUpperCase()}${word.slice(1)}` : word)
    .join(' ')
}

function depositHasPersistedDryRunProof(dep: FascicoloDeposit): boolean {
  const text = normaliseText(`${dep.status} ${dep.message} ${dep.checks} ${dep.source}`)
  return dep.simulated || /prova\s+senza\s+invio/.test(text)
}

// La stessa ricevuta acquisita più volte (stessa impronta SHA-256) si mostra una volta sola:
// le copie restano nel fascicolo, ma l'elenco delle comunicazioni non le ripete.
function unaVoltaPerContenuto<T extends { hash?: string }>(docs: T[]): T[] {
  const viste = new Set<string>()
  return docs.filter((doc) => {
    const impronta = String(doc.hash || '').trim().toLowerCase()
    if (!impronta) return true
    if (viste.has(impronta)) return false
    viste.add(impronta)
    return true
  })
}

// Parti lette dal portale e non ancora registrate come soggetti: si mostrano con la loro fonte,
// senza crearle in automatico (l'anagrafica la conferma l'avvocato).
function partiLetteDaRegistrare(snapshot: { parti: string[]; controparti: string[] } | undefined, registrati: Array<{ name: string }>): string[] {
  const noti = new Set(registrati.map((party) => party.name.trim().toLowerCase()))
  const visti = new Set<string>()
  return [...(snapshot?.parti || []), ...(snapshot?.controparti || [])].filter((nome) => {
    const chiave = nome.trim().toLowerCase()
    if (!chiave || noti.has(chiave) || visti.has(chiave)) return false
    visti.add(chiave)
    return true
  })
}

function PartiLetteDalPortale({ nomi }: { nomi: string[] }) {
  if (!nomi.length) return null
  return (
    <div className="iu-fas-parti-lette">
      <p><strong>Parti lette dal portale</strong> · da registrare come soggetti del fascicolo</p>
      <div className="iu-fas-source-parties">{nomi.map((nome) => <span key={nome}>{nome}</span>)}</div>
    </div>
  )
}

function isCancelleriaCommunication(dep: FascicoloDeposit): boolean {
  const text = depositCommunicationText(dep)
  return /(accettazion|consegna|rdac|rac|esito|cancelleria|deposito|busta)/.test(text)
}

function depositNextSimulationLabel(dep: FascicoloDeposit): string {
  const next = dep.receiptSteps.find((step) => !step.done)
  if (!next) return 'Prova completata'
  if (next.id === 'accettazione') return 'Genera accettazione'
  if (next.id === 'consegna') return 'Genera consegna'
  if (next.id === 'controlli') return 'Genera controlli'
  if (next.id === 'cancelleria') return 'Genera conferma'
  return `Genera ${next.label.toLowerCase()}`
}

function depositPhaseSummary(dep: FascicoloDeposit): { label: string; body: string; tone: FascicoloRow['tone'] } {
  const status = normaliseText(`${dep.status} ${dep.checks}`)
  const done = new Set(dep.receiptSteps.filter((step) => step.done).map((step) => step.id))
  if (/accettato cancelleria/.test(status) || done.has('cancelleria')) {
    return { label: 'Deposito confermato', body: 'La conferma di cancelleria è registrata nel fascicolo.', tone: 'success' }
  }
  if (/errore|rifiutato/.test(status)) {
    return { label: 'Deposito da presidiare', body: 'È presente un esito negativo o un blocco: verifica le ricevute e gli allegati.', tone: 'danger' }
  }
  if (/warn controlli|warn/.test(status)) {
    return { label: 'Controlli automatici con avvisi', body: "La PEC dei controlli è arrivata: serve verifica dell'avvocato prima della conferma finale.", tone: 'warning' }
  }
  if (done.has('controlli')) {
    return { label: 'Controlli automatici ricevuti', body: 'La fase tecnica è registrata; resta da attendere la conferma della cancelleria.', tone: 'warning' }
  }
  if (done.has('consegna')) {
    return { label: 'Consegna PEC ricevuta', body: 'Il messaggio risulta consegnato: attendi i controlli automatici.', tone: 'primary' }
  }
  if (done.has('accettazione') || /accettato pec/.test(status)) {
    return { label: 'Accettazione PEC ricevuta', body: 'Il gestore PEC ha accettato il messaggio di deposito.', tone: 'success' }
  }
  if (/inviato/.test(status)) {
    return { label: 'Deposito inviato', body: 'Il deposito è registrato: verifica l’arrivo delle ricevute PEC.', tone: 'primary' }
  }
  if (depositImportedFromPortal(dep)) {
    return { label: 'Atto del fascicolo d’ufficio', body: 'Acquisito dal Portale Servizi Telematici: risulta già depositato presso l’ufficio, non ci sono ricevute PEC dello studio da controllare.', tone: 'info' }
  }
  return { label: 'Deposito da verificare', body: 'Apri il flusso PEC per controllare accettazione, consegna, controlli e conferma.', tone: 'neutral' }
}

function DepositReceiptSteps({ dep }:{dep:FascicoloDeposit}) {
  const visible = dep.simulated || dep.receiptSteps.some((step) => step.done)
  if (!visible || !dep.receiptSteps.length) return null
  return (
    <div className="iu-fas-receipt-steps" aria-label="Stato ricevute deposito">
      {dep.receiptSteps.map((step) => (
        <span className={step.done ? 'is-done' : ''} key={`${dep.id}-${step.id}`}>
          {step.done ? <CheckCircle2 size={13}/> : <Clock3 size={13}/>}
          {step.sourceHref ? <a href={step.sourceHref} className="underline">{step.label}</a> : step.label}
        </span>
      ))}
    </div>
  )
}

function DepositReceiptActions({ dep, onDone, onError }:{dep:FascicoloDeposit; onDone:(message?:string)=>void; onError:(message:string)=>void}) {
  const done = dep.receiptSteps.length > 0 && dep.receiptSteps.every((step) => step.done)
  if (!dep.checkReceiptsAction && !dep.nextSimulationAction && !dep.simulated) return null
  if (!dep.simulated && depositImportedFromPortal(dep)) return null
  return (
    <div className="iu-fas-comm-actions">
      {!dep.simulated && dep.checkReceiptsAction ? <PostAction action={dep.checkReceiptsAction} tone="secondary" onDone={onDone} onError={onError}><RefreshCw size={14}/> Controlla PEC</PostAction> : null}
      {dep.nextSimulationAction ? <PostAction action={dep.nextSimulationAction} tone="primary" onDone={onDone} onError={onError}><CheckCircle2 size={14}/> {depositNextSimulationLabel(dep)}</PostAction> : null}
      {dep.simulated ? <small>{done ? 'Prova senza invio reale completata' : 'Prova senza invio reale'}</small> : null}
      {!dep.simulated ? <small>La PEC viene sincronizzata automaticamente; usa il controllo manuale solo per anticipare.</small> : null}
    </div>
  )
}

// Mittente e autore della registrazione in chiaro: niente «Per conto di:», indirizzi tra <>, «scheduler»
// né Message-ID della PEC (riverifica visiva 03/11/2026).
function depositAcceptedByLabel(value: string | undefined): string {
  return String(value || '').replace(/^\s*per conto di:\s*/i, '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
}

function depositRegisteredByLabel(value: string): string {
  return /^(scheduler|system|sistema|automatic|auto)\b/i.test(value.trim()) ? 'dalla lettura automatica delle PEC' : `da ${value}`
}

function DepositStateSummary({ dep }:{dep:FascicoloDeposit}) {
  const summary = depositPhaseSummary(dep)
  const facts = [
    dep.roleNumber ? `RG ${dep.roleNumber}` : '',
    depositPublicExternalId(dep) ? `IDBUSTA ${depositPublicExternalId(dep)}` : '',
    dep.acceptedAt ? `Accettato il ${depositDateLabel(dep.acceptedAt)}` : '',
    depositAcceptedByLabel(dep.acceptedBy) ? `Da ${depositAcceptedByLabel(dep.acceptedBy)}` : '',
    dep.registeredBy ? `Registrato ${depositRegisteredByLabel(dep.registeredBy)}` : '',
  ].filter(Boolean)
  return (
    <div className={`iu-fas-deposit-state iu-fas-deposit-state--${summary.tone}`}>
      <Badge tone={summary.tone}>{summary.label}</Badge>
      <span>{summary.body}</span>
      {facts.length ? <small>{facts.join(' - ')}</small> : null}
    </div>
  )
}

function DocumentUploadWorkspace({
  data,
  documentoOcr,
  acquisizioneAperta,
  onDone,
  onError,
}: {
  data: FascicoloDetailData
  documentoOcr?: string
  acquisizioneAperta?: boolean
  onDone: (message?: string) => void
  onError: (message: string) => void
}) {
  const [files, setFiles] = useState<File[]>([])
  const [mode, setMode] = useState<'auto' | 'manuale'>('auto')
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [stato, setStato] = useState<StatoCaricamento | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const { dragging, dropHandlers } = useFileDropTarget(fileInputRef, setFiles)
  if (!data.actions.uploadDocument) return null
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = event.currentTarget
    const formData = new FormData(form)
    const selectedFiles = formData.getAll('files').filter((value): value is File => value instanceof File && Boolean(value.name))
    if (!selectedFiles.length) {
      onError('Seleziona almeno un documento da caricare.')
      return
    }
    setBusy(true)
    try {
      const result = await caricaDocumentiConAvanzamento(data.actions.uploadDocument, formData, setStato)
      form.reset()
      setFiles([])
      setMode('auto')
      onDone(result.message || 'Documenti caricati.')
      window.setTimeout(() => setStato(null), 2500)
    } catch (err) {
      setStato(null)
      onError(err instanceof Error ? err.message : 'Caricamento non riuscito.')
    } finally {
      setBusy(false)
    }
  }
  const typeOptions = data.options.documentTypes.length ? data.options.documentTypes : [{ value: 'ALTRO', label: 'Altro' }]
  return (
    <section className="iu-fas-doc-workspace" aria-label="Documenti e atti del fascicolo">
      <Suspense fallback={null}>
        <DocumentCapture key={data.fascicolo.id} fascicoloId={data.fascicolo.id} reference={data.fascicolo.ref} apertoIniziale={acquisizioneAperta} onSaved={onDone}/>
        <FascicoloOcr key={`ocr-${data.fascicolo.id}-${documentoOcr || ''}`} fascicoloId={data.fascicolo.id} reference={data.fascicolo.ref} documentoIniziale={documentoOcr} onSaved={onDone} onError={onError}/>
      </Suspense>
      <form className={`iu-fas-doc-upload${dragging ? ' is-dragging' : ''}`} onSubmit={submit} encType="multipart/form-data" {...dropHandlers}>
        <input type="hidden" name="classificazione_modalita" value={mode}/>
        <label className="iu-fas-field iu-fas-field--wide">
          <span>Carica documenti</span>
          {dragging ? <span className="iu-fas-doc-upload__drop-hint" role="status"><UploadCloud size={15} aria-hidden="true"/> Rilascia qui i file per aggiungerli al fascicolo</span> : null}
          <input
            ref={fileInputRef}
            type="file"
            name="files"
            multiple
            onChange={(event) => setFiles(Array.from(event.currentTarget.files || []))}
          />
          {files.length ? <small className="iu-fas-field-help">{files.length === 1 ? `Pronto per il caricamento: ${files[0].name}` : `Pronti per il caricamento: ${files.length} file`}</small> : null}
          <small className="iu-fas-field-help">Trascina i file in questo riquadro oppure selezionali: puoi caricarne più di uno. Il nome e il tipo dichiarato servono solo a organizzare provvisoriamente: dopo l’indicizzazione IUSENTRA legge il contenuto, propone il catalogo e richiede conferma quando le evidenze non bastano.</small>
        </label>
        <label className="iu-fas-field">
          <span>Classificazione</span>
          <select value={mode} onChange={(event) => setMode(event.target.value as 'auto' | 'manuale')}>
            <option value="auto">Automatica</option>
            <option value="manuale">Manuale</option>
          </select>
        </label>
        <label className="iu-fas-field">
          <span>Data documento</span>
          <CampoData name="data_documento"/>
        </label>
        <label className="iu-fas-field">
          <span>Etichette</span>
          <input name="tags" placeholder="urgenza, deposito, prova"/>
        </label>
        <label className="iu-fas-field">
          <span>Note</span>
          <input name="note" placeholder="Nota interna sul documento"/>
        </label>
        <label className="iu-fas-check-field">
          <input type="checkbox" name="firmato" value="1"/>
          <span>Già firmato</span>
        </label>
        {mode === 'manuale' ? (
          <div className="iu-fas-upload-preview" aria-label="Classificazione manuale dei file selezionati">
            {files.length ? files.map((file, index) => (
              <label key={`${file.name}-${index}`}>
                <span>{file.name}</span>
                <select name={`tipo_doc_${index}`} defaultValue="ALTRO">
                  {typeOptions.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}
                </select>
              </label>
            )) : <p className="iu-empty">Seleziona uno o più file per assegnare il tipo documento.</p>}
          </div>
        ) : null}
        <button type="submit" disabled={busy}><UploadCloud size={15}/> {busy ? (stato?.fase === 'invio' ? `Caricamento ${stato.percento}%` : 'Registrazione nel fascicolo…') : 'Carica documenti'}</button>
        {stato ? <AvanzamentoCaricamento stato={stato}/> : null}
      </form>
    </section>
  )
}

function documentCatalogMethodLabel(doc: FascicoloDocument): { label: string; tone: FascicoloRow['tone']; detail: string } {
  if (doc.catalogMethod === 'contenuto') return { label: 'Catalogato dal contenuto', tone: 'success', detail: doc.catalogEvidence || 'Classificazione prodotta dalla lettura indicizzata.' }
  if (doc.catalogMethod === 'manuale') return { label: 'Catalogazione confermata manualmente', tone: 'primary', detail: doc.catalogEvidence || 'Correzione registrata nell’elenco dei documenti del fascicolo.' }
  if (doc.catalogMethod === 'metadati_portale') return { label: 'Metadati del portale: contenuto non letto', tone: 'info', detail: doc.catalogEvidence || 'Acquisisci il file per permettere lettura e catalogazione.' }
  return { label: 'Da indicizzare: contenuto non letto', tone: 'warning', detail: doc.catalogEvidence || 'Esegui la lettura documentale prima di usare una classificazione.' }
}

function DocumentRow({ doc, onPreview, onDone, onError, hideCatalogSummary = false, aperto, onApriChiudi, depositoHref = '', notificaHref = '' }:{doc:FascicoloDocument; onPreview:(preview:PreviewDocument)=>void; onDone:(message?:string)=>void; onError:(message:string)=>void; hideCatalogSummary?:boolean; aperto?:boolean; onApriChiudi?:()=>void; depositoHref?:string; notificaHref?:string}) {
  const [renaming, setRenaming] = useState(false)
  const [draftName, setDraftName] = useState(doc.name)
  const [renameBusy, setRenameBusy] = useState(false)
  useBusyActivity(renameBusy, 'Aggiornamento del nome del documento…')
  const [renameMessage, setRenameMessage] = useState('')
  const tags = visibleDocumentTags(doc)
  const documentoUtilizzabile = Boolean(doc.actions.download || doc.actions.preview)
  const catalogMethod = documentCatalogMethodLabel(doc)
  const catalogTone: FascicoloRow['tone'] =
    doc.catalogSection === 'atti' ? 'primary'
      : doc.catalogSection === 'provvedimenti' ? 'purple'
        : doc.catalogSection === 'comunicazioni' ? 'info'
          : doc.catalogSection === 'pagamenti' ? 'success'
            : doc.catalogSection === 'allegati' ? 'neutral'
              : 'warning'

  const startRename = () => {
    setDraftName(doc.name)
    setRenameMessage('')
    setRenaming(true)
  }

  const submitRename = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!doc.actions.rename || renameBusy) return
    const value = draftName.trim()
    if (!value) {
      setRenameMessage('Indica il nuovo nome del documento.')
      return
    }
    setRenameBusy(true)
    setRenameMessage('')
    const formData = new FormData()
    formData.set('nome_file', value)
    try {
      const response = await fetch(doc.actions.rename, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'X-Requested-With': 'XMLHttpRequest',
          'X-CSRFToken': csrfToken(),
        },
        body: formData,
      })
      const payload = await response.json().catch(() => ({})) as Record<string, unknown>
      const message = String(payload.message || payload.messaggio || '')
      if (!response.ok || payload.ok === false) throw new Error(message || 'Rinomina non completata.')
      setRenaming(false)
      onDone(message || 'Nome documento aggiornato.')
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Rinomina non completata.'
      setRenameMessage(message)
      onError(message)
    } finally {
      setRenameBusy(false)
    }
  }

  return (
    <article className="iu-fas-doc-row">
      <div className="iu-fas-doc-icon-cell">
        {onApriChiudi ? (
          <button
            type="button"
            className="iu-fas-doc-toggle"
            aria-expanded={Boolean(aperto)}
            title={aperto ? 'Chiudi il documento' : 'Apri il documento'}
            aria-label={`${aperto ? 'Chiudi' : 'Apri'} il documento ${doc.name}`}
            onClick={onApriChiudi}
          >
            {aperto ? <ChevronDown size={16}/> : <ChevronRight size={16}/>}
          </button>
        ) : null}
        <FileText size={18}/>
        {doc.actions.rename ? (
          <button type="button" title="Rinomina file" aria-label={`Rinomina file ${doc.name}`} onClick={startRename}>
            <PencilLine size={13}/>
          </button>
        ) : null}
      </div>
      <div><strong>{doc.name}</strong><span>{doc.type} · {doc.size || 'dimensione n.d.'} · {doc.documentDate || doc.uploadedAt || 'data n.d.'}</span><DocumentoOriginePec origine={doc.pecOrigin} nome={doc.name}/>{doc.notes ? <p>{doc.notes}</p> : null}{!hideCatalogSummary ? <small className="iu-fas-doc-catalog-state"><Badge tone={catalogMethod.tone}>{catalogMethod.label}</Badge>{catalogMethod.detail}</small> : null}{tags.length ? <em>{tags.join(', ')}</em> : null}</div>
      {renaming ? (
        <form className="iu-fas-doc-rename-form" onSubmit={submitRename}>
          <input value={draftName} onChange={(event) => setDraftName(event.currentTarget.value)} aria-label={`Nuovo nome file ${doc.name}`} />
          <button type="submit" disabled={renameBusy}>{renameBusy ? 'Salvo...' : 'Salva nome'}</button>
          <button type="button" onClick={() => setRenaming(false)} disabled={renameBusy}>Annulla</button>
          {renameMessage ? <small>{renameMessage}</small> : null}
        </form>
      ) : null}
      <div className="iu-fas-doc-badges" hidden={onApriChiudi ? !aperto : false}><Badge tone={doc.signed ? doc.statusTone : doc.signatureCheck === 'non_confermata' ? 'warning' : 'neutral'}>{doc.signed ? (doc.statusLabel || 'Firmato') : doc.studioDraft ? 'Bozza da firmare' : doc.signatureCheck === 'non_confermata' ? 'Firma da verificare' : 'Senza firma digitale'}</Badge>{doc.pdfa ? <Badge tone="success">{doc.pdfa}</Badge> : null}{doc.catalogLabel ? <Badge tone={catalogTone}>{doc.catalogLabel}</Badge> : null}{doc.source ? <Badge tone="neutral">{doc.source}</Badge> : null}{doc.portalClass ? <Badge tone="info">{doc.portalClass}</Badge> : null}</div>
      <div className="iu-fas-actions iu-fas-actions--wrap iu-fas-doc-actions" hidden={onApriChiudi ? !aperto : false} aria-label={`Azioni per ${doc.name}`}>
        {doc.actions.acquire ? <a className="iu-fas-doc-action" href={doc.actions.acquire} title="Acquisisci il file dal portale con sessione autenticata o Local Signer"><Download size={15}/><span>Acquisisci dal PST</span></a> : null}
        {doc.actions.preview ? <button type="button" className="iu-fas-doc-action" title="Apri il documento nel lettore interno" aria-label={`Apri ${doc.name} nel lettore interno`} onClick={() => onPreview({ name: doc.name, url: doc.actions.preview, downloadUrl: doc.actions.download })}><Eye size={15}/><span>Visualizza</span></button> : null}
        {doc.actions.download ? <DocumentDownloadAction downloadUrl={doc.actions.download} name={doc.name} onDone={onDone} onError={onError}/> : null}
        {doc.actions.edit ? <a className="iu-fas-doc-action" href={doc.actions.edit} title="Apri l’editor del documento" aria-label={`Modifica documento ${doc.name}`}><PencilLine size={15}/><span>Modifica</span></a> : null}
        {doc.actions.sign ? <a className="iu-fas-doc-action" href={doc.actions.sign} title="Apri la firma digitale del documento"><ShieldCheck size={15}/><span>Firma</span></a> : null}
        {doc.actions.attest ? <AttestazioneConformitaAzione action={doc.actions.attest} documento={doc.name} documentoId={doc.id} onDone={onDone} onError={onError}/> : null}
        {doc.actions.pdfa ? <PostAction action={doc.actions.pdfa} tone="secondary" confirm="Convertire il documento in PDF/A-2B?" confirmTitle="Conversione PDF/A" onDone={onDone} onError={onError} title="Converti in PDF/A-2B"><FileCheck2 size={14}/><span>PDF/A</span></PostAction> : null}
        {/* Deposito e notifica di questo solo documento: si apre direttamente la pagina, con il documento già scelto. */}
        {documentoUtilizzabile && depositoHref ? <a className="iu-fas-doc-action" href={documentoSingoloHref(depositoHref, doc.id, true)} title="Prepara il deposito telematico con questo documento come atto principale" aria-label={`Deposita ${doc.name}`}><Send size={15}/><span>Deposito</span></a> : null}
        {documentoUtilizzabile && notificaHref ? <a className="iu-fas-doc-action" href={documentoSingoloHref(notificaHref, doc.id, false)} title="Prepara la notifica di questo documento: relata e attestazione di conformità" aria-label={`Notifica ${doc.name}`}><Mail size={15}/><span>Notifica</span></a> : null}
        {doc.actions.delete ? <PostAction action={doc.actions.delete} tone="danger" confirm="Eliminare il documento dal fascicolo?" confirmTitle="Elimina documento" onDone={onDone} onError={onError} title="Elimina documento"><Trash2 size={14}/><span>Elimina</span></PostAction> : null}
      </div>
    </article>
  )
}

type DocumentFlowMode = 'notifica' | 'deposito'

function documentFlowTitle(mode: DocumentFlowMode): string {
  return mode === 'deposito' ? 'Prepara deposito telematico' : 'Prepara notifica'
}

function documentFlowPrimaryLabel(mode: DocumentFlowMode): string {
  return mode === 'deposito' ? 'Continua al deposito' : 'Continua alla notifica'
}

function appendSelectedDocumentsToHref(href: string, documentIds: string[]): string {
  if (!documentIds.length) return href
  try {
    const base = typeof window !== 'undefined' ? window.location.origin : 'https://app.iusentra.it'
    const parsed = new URL(href, base)
    parsed.searchParams.set('documenti', documentIds.join(','))
    return `${parsed.pathname}${parsed.search}${parsed.hash}`
  } catch {
    const separator = href.includes('?') ? '&' : '?'
    return `${href}${separator}documenti=${encodeURIComponent(documentIds.join(','))}`
  }
}

/** Collegamento a deposito o notifica per un solo documento, senza passare dalla scelta dei documenti. */
function documentoSingoloHref(href: string, documentId: string, attoPrincipale: boolean): string {
  const conDocumento = appendSelectedDocumentsToHref(href, [documentId])
  if (!attoPrincipale) return conDocumento
  const separatore = conDocumento.includes('?') ? '&' : '?'
  return `${conDocumento}${separatore}atto_principale=${encodeURIComponent(documentId)}`
}

function isNotificationSelectableDocument(doc: FascicoloDocument): boolean {
  const name = doc.name || ''
  const text = normaliseText(`${doc.name} ${doc.type} ${doc.rawType} ${doc.catalogLabel} ${doc.catalogRole} ${doc.notes} ${doc.tags.join(' ')}`)
  if (/\.(eml|msg)$/i.test(name)) return false
  if (/\.(pdf|pdfa|p7m)$/i.test(name)) return true
  return /(atto|ricorso|procura|decreto|sentenza|provvedimento|contratto|relata|documento)/.test(text)
}

function documentFlowDateTimestamp(value: string): number {
  const raw = value.trim()
  if (!raw) return 0

  const italian = raw.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?/)
  if (italian) {
    const [, day, month, year, hour = '0', minute = '0', second = '0'] = italian
    return Date.UTC(Number(year), Number(month) - 1, Number(day), Number(hour), Number(minute), Number(second))
  }

  const iso = raw.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2})(?::(\d{2}))?)?/)
  if (iso) {
    const [, year, month, day, hour = '0', minute = '0', second = '0'] = iso
    return Date.UTC(Number(year), Number(month) - 1, Number(day), Number(hour), Number(minute), Number(second))
  }

  const parsed = Date.parse(raw)
  return Number.isFinite(parsed) ? parsed : 0
}

function documentFlowDocumentTimestamp(doc: FascicoloDocument): number {
  return documentFlowDateTimestamp(doc.documentDate)
    || documentFlowDateTimestamp(doc.uploadedAt)
    || documentFlowDateTimestamp(doc.portalDate)
}

function compareDocumentFlowByRecentDate(a: FascicoloDocument, b: FascicoloDocument): number {
  const byDate = documentFlowDocumentTimestamp(b) - documentFlowDocumentTimestamp(a)
  if (byDate !== 0) return byDate
  return normaliseText(a.name).localeCompare(normaliseText(b.name), 'it')
}

function DocumentFlowSelectionModal({
  mode,
  documents,
  loading,
  baseHref,
  onPreview,
  onClose,
}: {
  mode: DocumentFlowMode
  documents: FascicoloDocument[]
  loading: boolean
  baseHref: string
  onPreview: (doc: FascicoloDocument) => void
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const documentSignature = documents.map((doc) => doc.id).join('|')
  useEffect(() => {
    setQuery('')
    setSelectedIds([])
  }, [documentSignature, mode])
  const sortedDocuments = useMemo(() => [...documents].sort(compareDocumentFlowByRecentDate), [documents])
  const visibleDocuments = useMemo(() => {
    const tokens = normaliseText(query).split(' ').filter(Boolean)
    if (!tokens.length) return sortedDocuments
    return sortedDocuments.filter((doc) => {
      const search = normaliseText(`${doc.name} ${doc.type} ${doc.rawType} ${doc.catalogLabel} ${doc.source} ${doc.tags.join(' ')}`)
      return tokens.every((token) => search.includes(token))
    })
  }, [query, sortedDocuments])
  const suggestedIds = useMemo(() => sortedDocuments
    .filter((doc) => mode === 'deposito' ? (doc.depositCandidate || isDepositCandidateDocument(doc) || isDepositManualSelectableDocument(doc)) : isNotificationSelectableDocument(doc))
    .map((doc) => doc.id)
    .filter(Boolean), [mode, sortedDocuments])
  const selectedDocuments = sortedDocuments.filter((doc) => selectedIds.includes(doc.id))
  const targetHref = appendSelectedDocumentsToHref(baseHref, selectedIds)
  const toggleDocument = (doc: FascicoloDocument, checked: boolean) => {
    setSelectedIds((current) => checked
      ? Array.from(new Set([...current, doc.id]))
      : current.filter((id) => id !== doc.id))
  }
  return (
    <div className="iu-fas-document-flow-modal" role="dialog" aria-modal="true" aria-label={documentFlowTitle(mode)}>
      <section className="iu-fas-document-flow-modal__box">
        <header>
          <div className="iu-fas-preview-modal__title">
            <span><FileText size={14}/> Documenti del fascicolo</span>
            <strong>{documentFlowTitle(mode)}</strong>
          </div>
          <button type="button" onClick={onClose} aria-label="Chiudi selezione documenti"><X size={16}/> Chiudi</button>
        </header>
        <div className="iu-fas-document-flow-toolbar">
          <label>
            <Search size={16}/>
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.currentTarget.value)}
              placeholder="Cerca documento, tipo o tag"
            />
          </label>
          <button type="button" onClick={() => setSelectedIds(suggestedIds)} disabled={!suggestedIds.length}>
            <CheckCircle2 size={15}/> Seleziona proposti
          </button>
          <button type="button" onClick={() => setSelectedIds([])} disabled={!selectedIds.length}>
            <Trash2 size={15}/> Svuota
          </button>
        </div>
        <div className="iu-fas-document-flow-summary">
          <strong>{selectedIds.length ? `${selectedIds.length} documenti selezionati` : 'Nessun documento selezionato'}</strong>
          <span>{selectedIds.length ? 'La pagina successiva riceverà solo questi documenti come perimetro iniziale.' : 'Documenti ordinati dal più recente: puoi continuare senza selezione oppure scegliere i file da usare.'}</span>
        </div>
        <div className="iu-fas-document-flow-list">
          {loading ? <p className="iu-empty">Caricamento documenti del fascicolo...</p> : null}
          {!loading && visibleDocuments.map((doc) => (
            <article className="iu-fas-document-flow-row" key={doc.id}>
              <label className="iu-fas-document-flow-row__selection">
                <input
                  type="checkbox"
                  checked={selectedIds.includes(doc.id)}
                  onChange={(event) => toggleDocument(doc, event.currentTarget.checked)}
                />
                <span>
                  <strong>{doc.name}</strong>
                  <small>{[doc.type, doc.documentDate || doc.uploadedAt, doc.statusLabel].filter(Boolean).join(' · ')}</small>
                  {doc.notes ? <em>{doc.notes}</em> : null}
                </span>
              </label>
              {doc.actions.preview ? (
                <button
                  type="button"
                  className="iu-fas-document-flow-row__preview"
                  onClick={() => onPreview(doc)}
                  title={'Visualizza ' + doc.name + ' prima di selezionarlo'}
                  aria-label={'Visualizza ' + doc.name + ' prima di selezionarlo'}
                >
                  <Eye size={15}/> Visualizza
                </button>
              ) : (
                <span className="iu-fas-document-flow-row__preview iu-fas-document-flow-row__preview--unavailable" title="Il contenuto non è disponibile localmente: acquisiscilo prima dal PST.">
                  <EyeOff size={15}/> Anteprima non disponibile
                </span>
              )}
            </article>
          ))}
          {!loading && !visibleDocuments.length ? <p className="iu-empty">Nessun documento corrisponde alla ricerca.</p> : null}
        </div>
        <footer>
          <a className="iu-button iu-button--secondary" href={baseHref}>Apri senza selezione</a>
          <a className="iu-button iu-button--primary" href={targetHref}>
            <Send size={15}/> {documentFlowPrimaryLabel(mode)}
          </a>
        </footer>
        {selectedDocuments.length ? (
          <div className="iu-fas-document-flow-selected" aria-label="Documenti scelti">
            {selectedDocuments.slice(0, 5).map((doc) => <span key={`chosen-${doc.id}`}>{doc.name}</span>)}
            {selectedDocuments.length > 5 ? <span>+{selectedDocuments.length - 5} altri</span> : null}
          </div>
        ) : null}
      </section>
    </div>
  )
}

type LocalSignerToken = { slot_id?: number | string; label?: string; manufacturer?: string; model?: string; serial?: string }
type LocalSignerWindowsCertificate = {
  thumbprint?: string
  soggetto?: string
  soggetto_completo?: string
  emittente?: string
  emittente_completo?: string
  scadenza?: string
  codice_fiscale?: string
  auto_selezionato?: boolean
}
type LocalSignerStatus = {
  ok?: boolean
  token?: LocalSignerToken[]
  token_probe_fresh?: LocalSignerToken[]
  certificato_windows_firma_selezionato?: LocalSignerWindowsCertificate
  certificato_windows_selezionato?: LocalSignerWindowsCertificate
  versione?: string
  version?: string
  piattaforma?: string
  messaggio?: string
  error?: string
  errore_token?: string
  errore_libreria?: string
  riavvio_signer_consigliato?: boolean
  nota_riavvio_signer?: string
  __iusentra_base_url?: string
  __iusentra_probe_urls?: string[]
  __iusentra_last_error?: string
}
type LocalSignerRecoveryOptions = {
  onMessage?: (message: string) => void
}
type LocalNetworkRequestInit = RequestInit & { targetAddressSpace?: 'loopback' }
type FirmaInfo = {
  firme?: unknown[]
  nome?: string
  errore?: string
  signed_status?: Record<string, unknown>
  signed_ui?: { label?: string; tone?: FascicoloRow['tone']; detail?: string }
}
type EsitoEidas = {
  numero: number
  formato: string
  esito: string
  ades_subindicazione: string
  integrita: boolean
  catena_fidata: boolean
  revoca_verificata: boolean
  certificato_qualificato: boolean
  qscd: boolean
  tipo_certificato?: string | null
  errore?: string | null
}
type VerificaEidas = {
  fonte_fiducia?: string
  verifica_al?: string
  copertura?: { paesi_verificati: string[]; paesi_non_disponibili: string[] }
  firme?: EsitoEidas[]
  errore?: string
}

function esitoEidasIt(esito: string): string {
  if (esito === 'firma_qualificata') return 'Firma elettronica qualificata'
  if (esito === 'sigillo_qualificato') return 'Sigillo elettronico qualificato'
  if (esito === 'certificato_qualificato') return 'Certificato qualificato; dispositivo da accertare'
  if (esito === 'firma_non_valida') return 'Firma non valida'
  return 'Qualifica non accertata'
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer)
  let binary = ''
  const chunkSize = 0x8000
  for (let index = 0; index < bytes.length; index += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize))
  }
  return btoa(binary)
}

function base64ToUint8Array(value: string): Uint8Array {
  const binary = atob(value)
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index)
  return bytes
}

const CMS_ENVELOPED_DATA_OID = [0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x07, 0x03]

function bytesIncludeSequence(bytes: Uint8Array, sequence: number[], limit = bytes.length): boolean {
  const end = Math.min(bytes.length, limit)
  if (!sequence.length || end < sequence.length) return false
  for (let index = 0; index <= end - sequence.length; index += 1) {
    let ok = true
    for (let offset = 0; offset < sequence.length; offset += 1) {
      if (bytes[index + offset] !== sequence[offset]) {
        ok = false
        break
      }
    }
    if (ok) return true
  }
  return false
}

function looksLikeCmsEnvelopedData(bytes: Uint8Array): boolean {
  return bytes.length > 128 && bytes[0] === 0x30 && bytesIncludeSequence(bytes, CMS_ENVELOPED_DATA_OID, 512)
}

function assertLocalPecAttoEncBase64(localPayload: Record<string, unknown>): void {
  const attachments = Array.isArray(localPayload.attachments) ? localPayload.attachments : []
  const attoEnc = attachments.find((item) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return false
    return recordText(item as Record<string, unknown>, 'filename').toLowerCase() === 'atto.enc'
  })
  if (!attoEnc || typeof attoEnc !== 'object' || Array.isArray(attoEnc)) {
    throw new Error('Pacchetto deposito mancante. Premi di nuovo «Invia deposito reale»: il pacchetto viene rigenerato e ricontrollato.')
  }
  const contentBase64 = recordText(attoEnc as Record<string, unknown>, 'content_base64').trim()
  if (!contentBase64) {
    throw new Error('Pacchetto deposito non leggibile. Premi di nuovo «Invia deposito reale»: il pacchetto viene rigenerato e ricontrollato.')
  }
  let decoded: Uint8Array
  try {
    decoded = base64ToUint8Array(contentBase64)
  } catch {
    throw new Error('Pacchetto deposito non valido. Premi di nuovo «Invia deposito reale»: il pacchetto viene rigenerato e ricontrollato.')
  }
  if (!decoded.length || !looksLikeCmsEnvelopedData(decoded)) {
    throw new Error('Pacchetto deposito non conforme. Premi di nuovo «Invia deposito reale»: il pacchetto viene rigenerato e ricontrollato.')
  }
  if (!recordBool(attoEnc as Record<string, unknown>, 'ministerial_busta_verified')) {
    throw new Error('Pacchetto deposito non verificato. Premi di nuovo «Invia deposito reale»: il controllo PEC viene rieseguito.')
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

const LOCAL_SIGNER_RESTART_URI = 'iusentra-local-signer://restart'
const LOCAL_SIGNER_UPDATE_URI = 'iusentra-local-signer://update'
const LOCAL_SIGNER_BATCH_TIMEOUT_MS = 45000
const LOCAL_SIGNER_BROWSER_PROBE_TIMEOUT_MS = 9000
const LOCAL_SIGNER_DEFAULT_BASE_URLS = ['http://127.0.0.1:27272', 'http://localhost:27272']

function isDesktopLocalSignerHost(): boolean {
  if (typeof navigator === 'undefined') return true
  const userAgent = String(navigator.userAgent || '').toLowerCase()
  const platformName = String(navigator.platform || '').toLowerCase()
  const isMobileOrTablet = /android|iphone|ipad|ipod|mobile|tablet|silk|kindle/.test(userAgent)
  const isIpadDesktopMode = platformName.includes('mac') && Number(navigator.maxTouchPoints || 0) > 1
  return !isMobileOrTablet && !isIpadDesktopMode
}

function canRequestLocalSignerProtocol(): boolean {
  if (!isDesktopLocalSignerHost()) return false
  if (typeof navigator === 'undefined') return true
  const activation = (navigator as Navigator & { userActivation?: { isActive?: boolean } }).userActivation
  return activation?.isActive !== false
}

function requestLocalSignerStart(): boolean {
  if (!canRequestLocalSignerProtocol()) return false
  const link = document.createElement('a')
  link.href = LOCAL_SIGNER_RESTART_URI
  link.rel = 'noreferrer'
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  window.setTimeout(() => link.remove(), 1500)
  return true
}

function requestLocalSignerUpdate(): boolean {
  if (!canRequestLocalSignerProtocol()) return false
  const link = document.createElement('a')
  link.href = LOCAL_SIGNER_UPDATE_URI
  link.rel = 'noreferrer'
  link.style.display = 'none'
  document.body.appendChild(link)
  link.click()
  window.setTimeout(() => link.remove(), 1500)
  return true
}

function localSignerTokenLabel(token?: LocalSignerToken): string {
  if (!token) return ''
  return [token.label, token.manufacturer, token.model].filter(Boolean).join(' - ') || 'Dispositivo USB'
}

function localSignerWindowsCertificate(status?: LocalSignerStatus | null): LocalSignerWindowsCertificate | null {
  const cert = status?.certificato_windows_firma_selezionato || status?.certificato_windows_selezionato
  return cert?.thumbprint ? cert : null
}

function localSignerWindowsCertificateLabel(cert?: LocalSignerWindowsCertificate | null): string {
  if (!cert) return ''
  return cert.soggetto || cert.soggetto_completo || 'Certificato Windows'
}

type VisibleSignatureMode = 'laterale' | 'basso_sinistra' | 'basso_destra'
const visibleSignatureOptions: Array<{ value: VisibleSignatureMode; label: string }> = [
  { value: 'laterale', label: 'Laterale verticale' },
  { value: 'basso_sinistra', label: 'In basso a sinistra' },
  { value: 'basso_destra', label: 'In basso a destra' },
]
type VisibleSignatureDatetimeMode = 'data_ora' | 'solo_data' | 'nessuna'
const visibleSignatureDatetimeOptions: Array<{ value: VisibleSignatureDatetimeMode; label: string }> = [
  { value: 'data_ora', label: 'Data e ora' },
  { value: 'solo_data', label: 'Solo data' },
  { value: 'nessuna', label: 'Senza data' },
]
const visibleSignatureStorageKey = 'hacs.firma_visibile.mode'
const visibleSignatureDatetimeStorageKey = 'hacs.firma_visibile.data_ora'

declare global {
  interface Window {
    __IUSENTRA_LOCAL_SIGNER_URL__?: string
    __IUSENTRA_LOCAL_SIGNER_LATEST_VERSION__?: string
  }
}

function normalizeLocalSignerBaseUrl(value?: string): string {
  return String(value || '').trim().replace(/\/+$/, '')
}

function localSignerCandidateBaseUrls(): string[] {
  const configured = typeof window !== 'undefined' ? normalizeLocalSignerBaseUrl(window.__IUSENTRA_LOCAL_SIGNER_URL__) : ''
  const urls = configured ? [configured, ...LOCAL_SIGNER_DEFAULT_BASE_URLS] : LOCAL_SIGNER_DEFAULT_BASE_URLS
  return Array.from(new Set(urls.map((url) => normalizeLocalSignerBaseUrl(url)).filter(Boolean)))
}

function localSignerBaseUrl(): string {
  return localSignerCandidateBaseUrls()[0] || LOCAL_SIGNER_DEFAULT_BASE_URLS[0]
}

function localSignerEndpoint(path: string, baseUrl = localSignerBaseUrl()): string {
  const suffix = path.startsWith('/') ? path : `/${path}`
  return `${normalizeLocalSignerBaseUrl(baseUrl)}${suffix}`
}

function localSignerStatusBaseUrl(status?: LocalSignerStatus | null): string {
  return normalizeLocalSignerBaseUrl(status?.__iusentra_base_url) || localSignerBaseUrl()
}

function localSignerEndpointForStatus(path: string, status?: LocalSignerStatus | null): string {
  return localSignerEndpoint(path, localSignerStatusBaseUrl(status))
}

function localSignerEndpointForPayload(endpoint: string, path: string, status?: LocalSignerStatus | null): string {
  const fallback = localSignerEndpointForStatus(path, status)
  const raw = String(endpoint || '').trim()
  if (!raw) return fallback
  try {
    const parsed = new URL(raw)
    if (['127.0.0.1', 'localhost'].includes(parsed.hostname) && (!parsed.port || parsed.port === '27272')) {
      return `${localSignerStatusBaseUrl(status)}${parsed.pathname}${parsed.search}${parsed.hash}`
    }
  } catch {
    return raw
  }
  return raw
}

function localSignerProbeFailureMessage(status: LocalSignerStatus | null | undefined, action: string): string {
  const probes = Array.isArray(status?.__iusentra_probe_urls) ? status?.__iusentra_probe_urls?.join(', ') : ''
  const detail = String(status?.__iusentra_last_error || status?.messaggio || status?.error || '').trim()
  const suffix = [probes ? `Endpoint provati: ${probes}.` : '', detail ? `Dettaglio browser: ${detail}.` : ''].filter(Boolean).join(' ')
  return `Local Signer non raggiungibile dal browser per ${action}. Avvia il servizio locale sul PC in uso e ripeti la prova deposito.${suffix ? ` ${suffix}` : ''}`
}

function localSignerLatestVersion(): string {
  if (typeof window === 'undefined') return ''
  const configured = window.__IUSENTRA_LOCAL_SIGNER_LATEST_VERSION__
  const monitor = document.getElementById('iusentra-local-signer-monitor') as HTMLElement | null
  return String(configured || monitor?.dataset.latestVersion || '').trim()
}

function compareLocalSignerVersions(left: string, right: string): number {
  const parse = (value: string) => String(value || '').split('.').map((part) => Number.parseInt(part, 10) || 0)
  const a = parse(left)
  const b = parse(right)
  const max = Math.max(a.length, b.length)
  for (let index = 0; index < max; index += 1) {
    const delta = (a[index] || 0) - (b[index] || 0)
    if (delta !== 0) return delta
  }
  return 0
}

function localSignerInstalledVersion(status?: LocalSignerStatus | null): string {
  return String(status?.versione || status?.version || '').trim()
}

function localSignerStatusOutdated(status?: LocalSignerStatus | null): boolean {
  const latest = localSignerLatestVersion()
  const installed = localSignerInstalledVersion(status)
  return Boolean(latest && installed && compareLocalSignerVersions(installed, latest) < 0)
}

function localSignerNeedsRestart(status?: LocalSignerStatus | null): boolean {
  return Boolean((status?.token_probe_fresh?.length && !status?.token?.length) || (status?.riavvio_signer_consigliato && !status?.token?.length))
}

function localSignerStatusCanSign(status?: LocalSignerStatus | null): boolean {
  return Boolean((status?.token?.[0] || localSignerWindowsCertificate(status)) && !localSignerNeedsRestart(status) && !localSignerStatusOutdated(status))
}

async function fetchLocalSignerStatus(timeoutMs = 3500): Promise<LocalSignerStatus | null> {
  const candidateBaseUrls = localSignerCandidateBaseUrls()
  const candidateEndpoints = candidateBaseUrls.length
    ? candidateBaseUrls.map((baseUrl) => ({ baseUrl, endpoint: localSignerEndpoint('/ping', baseUrl) }))
    : [{ baseUrl: localSignerBaseUrl(), endpoint: localSignerEndpoint('/ping') }]
  let lastError = ''
  for (const candidate of candidateEndpoints) {
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort(), timeoutMs)
    try {
      const requestOptions: LocalNetworkRequestInit = {
        cache: 'no-store',
        mode: 'cors',
        targetAddressSpace: 'loopback',
        signal: controller.signal,
      }
      const response = await fetch(candidate.endpoint, requestOptions)
      const payload = await response.json().catch(() => ({} as LocalSignerStatus))
      return {
        ...payload,
        ok: response.ok ? payload.ok : false,
        __iusentra_base_url: candidate.baseUrl,
        __iusentra_probe_urls: candidateEndpoints.map((item) => item.endpoint),
      }
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error || '')
    } finally {
      window.clearTimeout(timeout)
    }
  }
  return {
    ok: false,
    messaggio: 'Local Signer non rilevato su questo PC.',
    __iusentra_base_url: localSignerBaseUrl(),
    __iusentra_probe_urls: candidateEndpoints.map((item) => item.endpoint),
    __iusentra_last_error: lastError,
  }
}

async function pollLocalSignerStatus(
  attempts = 10,
  delayMs = 900,
  minimumVersion = '',
  maxDurationMs = 0,
): Promise<LocalSignerStatus | null> {
  const startedAt = Date.now()
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (maxDurationMs > 0 && Date.now() - startedAt >= maxDurationMs) break
    if (attempt > 0) await sleep(delayMs)
    const payload = await fetchLocalSignerStatus(minimumVersion ? 1500 : 3500)
    const installedVersion = localSignerInstalledVersion(payload)
    if (
      payload
      && payload.ok !== false
      && (!minimumVersion || (installedVersion && compareLocalSignerVersions(installedVersion, minimumVersion) >= 0))
    ) return payload
  }
  return null
}

async function recoverLocalSignerAutomatically(
  status: LocalSignerStatus,
  options: LocalSignerRecoveryOptions = {},
): Promise<LocalSignerStatus> {
  if (localSignerStatusOutdated(status)) {
    const latest = localSignerLatestVersion()
    const installed = localSignerInstalledVersion(status)
    options.onMessage?.(`Local Signer ${installed || 'installato'} da aggiornare alla versione ${latest}. IUSENTRA avvia l'aggiornamento automatico e ricontrolla il servizio.`)
    try {
      const updateRequestOptions: LocalNetworkRequestInit = {
        method: 'POST',
        cache: 'no-store',
        mode: 'cors',
        targetAddressSpace: 'loopback',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ base_url: window.location.origin }),
      }
      const updateResponse = await fetch(localSignerEndpointForStatus('/update', status), updateRequestOptions)
      const updatePayload = await updateResponse.json().catch(() => ({} as Record<string, unknown>))
      if (!updateResponse.ok || updatePayload.ok === false) throw new Error('Aggiornamento locale non avviato')
    } catch {
      requestLocalSignerUpdate()
    }
    const updated = await pollLocalSignerStatus(240, 1500, latest, 360000)
    return updated || status
  }
  if (localSignerNeedsRestart(status)) {
    options.onMessage?.('IUSENTRA sta riallineando automaticamente Local Signer perché il dispositivo di firma è stato rilevato da un controllo fresco.')
    requestLocalSignerStart()
    const restarted = await pollLocalSignerStatus(12, 900)
    return restarted || status
  }
  return status
}

function normalizeVisibleSignatureMode(value?: string): VisibleSignatureMode {
  const raw = String(value || '').trim().toLowerCase().replace(/[-\s]+/g, '_')
  if (['bottom_left', 'left', 'sinistra', 'sx', 'basso_sx'].includes(raw)) return 'basso_sinistra'
  if (['bottom_right', 'right', 'destra', 'dx', 'basso_dx'].includes(raw)) return 'basso_destra'
  if (['laterale', 'side', 'verticale', 'margine', 'margine_destro', 'laterale_dx'].includes(raw)) return 'laterale'
  return raw === 'basso_sinistra' || raw === 'basso_destra' ? raw : 'laterale'
}

function normalizeVisibleSignatureDatetimeMode(value?: string): VisibleSignatureDatetimeMode {
  const raw = String(value || '').trim().toLowerCase().replace(/[-\s]+/g, '_')
  if (['solo_data', 'data', 'date', 'giorno'].includes(raw)) return 'solo_data'
  if (['nessuna', 'nessuno', 'none', 'off', 'senza_data', 'no'].includes(raw)) return 'nessuna'
  return 'data_ora'
}

function loadVisibleSignatureMode(defaultMode: string): VisibleSignatureMode {
  try {
    const stored = window.localStorage.getItem(visibleSignatureStorageKey)
    return normalizeVisibleSignatureMode(stored || defaultMode)
  } catch {
    return normalizeVisibleSignatureMode(defaultMode)
  }
}

function SignaturePage({ id, documentId }:{id:string; documentId:string}) {
  const [data, setData] = useState<FascicoloDetailData>(emptyFascicoloDetail)
  const [loading, setLoading] = useState(true)
  useBusyActivity(loading, 'Caricamento del fascicolo…')
  const [info, setInfo] = useState<FirmaInfo | null>(null)
  const [eidas, setEidas] = useState<VerificaEidas | null>(null)
  const [checkingEidas, setCheckingEidas] = useState(false)
  useBusyActivity(checkingEidas, 'Verifica delle firme…')
  const [localSigner, setLocalSigner] = useState<LocalSignerStatus | null>(null)
  const [checkingSigner, setCheckingSigner] = useState(false)
  const [pin, setPin] = useState('')
  const [confirmResign, setConfirmResign] = useState(false)
  const [visibleSignatureMode, setVisibleSignatureMode] = useState<VisibleSignatureMode>('laterale')
  const [visibleSignaturePlace, setVisibleSignaturePlace] = useState('')
  const [visibleSignatureDatetimeMode, setVisibleSignatureDatetimeMode] = useState<VisibleSignatureDatetimeMode>('nessuna')
  const [busy, setBusy] = useState(false)
  useBusyActivity(busy, 'Operazione sul fascicolo in corso…')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const encodedId = encodeURIComponent(id)
  const encodedDocId = encodeURIComponent(documentId)
  const improntaAttesa = new URLSearchParams(window.location.search).get('impronta')
  const parametriFirma = improntaAttesa ? `?impronta=${encodeURIComponent(improntaAttesa)}` : ''
  const firmaUrl = `/fascicoli/${encodedId}/documenti/${encodedDocId}/firma${parametriFirma}`
  const infoUrl = `/api/fascicoli/${encodedId}/documenti/${encodedDocId}/info-firma`
  const detailUrl = `/fascicoli/${encodedId}#documenti`
  const doc = data.documents.find((item) => item.id === documentId)
  const primaryToken = localSigner?.token?.[0]
  const freshToken = localSigner?.token_probe_fresh?.[0]
  const selectedWindowsCertificate = localSignerWindowsCertificate(localSigner)
  const restartSuggested = localSignerNeedsRestart(localSigner)
  const displayToken = primaryToken || (restartSuggested ? freshToken : selectedWindowsCertificate ? undefined : freshToken)
  const signerRestartRequired = Boolean(restartSuggested && freshToken && !primaryToken)
  const localSignerReachable = Boolean(localSigner && localSigner.ok !== false && (localSigner.versione || localSigner.version || localSigner.piattaforma || localSigner.token || localSigner.token_probe_fresh || selectedWindowsCertificate))
  const localSignerOutdated = localSignerStatusOutdated(localSigner)
  const localSignerCanSign = localSignerStatusCanSign(localSigner)
  const localSignerVersion = localSigner?.versione || localSigner?.version || ''
  const localSignerStatusTitle = restartSuggested
    ? 'Dispositivo di firma rilevato, riallineamento automatico'
    : selectedWindowsCertificate
    ? 'Local Signer pronto con certificato Windows'
    : displayToken
    ? (localSignerOutdated ? 'Local Signer da aggiornare' : 'Local Signer rilevato')
    : localSignerReachable
      ? (localSignerOutdated ? 'Local Signer da aggiornare' : 'Local Signer attivo senza dispositivo di firma')
      : checkingSigner
        ? 'Verifica Local Signer...'
        : 'Local Signer non rilevato'
  const localSignerStatusMessage = restartSuggested
    ? localSigner?.nota_riavvio_signer || 'Il dispositivo di firma è stato rilevato da un controllo fresco. IUSENTRA sta riallineando Local Signer prima della firma.'
    : selectedWindowsCertificate
    ? `${localSignerWindowsCertificateLabel(selectedWindowsCertificate)}${selectedWindowsCertificate.scadenza ? ` - scadenza ${formatDateIt(selectedWindowsCertificate.scadenza)}` : ''}`
    : displayToken
    ? (localSignerOutdated
        ? `Versione rilevata ${localSignerVersion || 'non disponibile'}: IUSENTRA avvia l'aggiornamento automatico prima della firma.`
        : restartSuggested
        ? localSigner?.nota_riavvio_signer || 'Il dispositivo di firma è stato rilevato da un controllo fresco. IUSENTRA sta riallineando Local Signer prima della firma.'
        : `${localSignerTokenLabel(displayToken)} - lettore ${displayToken.slot_id}`)
    : localSignerReachable
      ? localSigner?.errore_token || localSigner?.errore_libreria || localSigner?.messaggio || 'Servizio locale attivo, ma nessun dispositivo di firma disponibile.'
      : localSigner?.messaggio || localSigner?.error || 'Usa Riallinea automaticamente per avviare il Local Signer dal PC in uso.'
  const signatureCount = info?.firme?.length || 0
  const alreadySigned = Boolean(doc?.signed || signatureCount > 0)
  useEffect(() => {
    if (doc && window.location.hash === '#firma-esterna') {
      document.getElementById('firma-esterna')?.scrollIntoView()
    }
  }, [doc])

  const setVisibleSignatureChoice = (mode: VisibleSignatureMode) => {
    const normalized = normalizeVisibleSignatureMode(mode)
    setVisibleSignatureMode(normalized)
    try {
      window.localStorage.setItem(visibleSignatureStorageKey, normalized)
    } catch {
      // La preferenza locale e' un aiuto UX, non deve bloccare la firma.
    }
  }

  const setVisibleSignatureDatetimeChoice = (mode: VisibleSignatureDatetimeMode) => {
    const normalized = normalizeVisibleSignatureDatetimeMode(mode)
    setVisibleSignatureDatetimeMode(normalized)
    try {
      window.localStorage.setItem(visibleSignatureDatetimeStorageKey, normalized)
    } catch {
      // La preferenza locale e' un aiuto UX, non deve bloccare la firma.
    }
  }

  const scheduleLocalSignerRestartCheck = () => {
    setError('')
    setMessage('IUSENTRA sta riallineando automaticamente Local Signer e ricontrolla il dispositivo di firma.')
    requestLocalSignerStart()
    for (const delay of [2500, 5000, 8500, 12000]) {
      window.setTimeout(() => { void checkLocalSigner(false) }, delay)
    }
  }

  const refreshInfo = () => {
    fetch(infoUrl, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then((response) => response.json())
      .then((payload) => setInfo(payload as FirmaInfo))
      .catch(() => setInfo({ errore: 'Stato firma non disponibile.' }))
  }

  const verifyEidas = async () => {
    setCheckingEidas(true)
    setEidas(null)
    try {
      const response = await fetch(
        `/api/fascicoli/${encodedId}/documenti/${encodedDocId}/verifica-eidas`,
        { credentials: 'same-origin', headers: { Accept: 'application/json' } },
      )
      const payload = await response.json() as VerificaEidas
      setEidas(response.ok ? payload : { errore: payload.errore || 'Verifica eIDAS non disponibile.' })
    } catch {
      setEidas({ errore: 'Verifica eIDAS non disponibile. Controlla la connessione e riprova.' })
    } finally {
      setCheckingEidas(false)
    }
  }

  const checkLocalSigner = async (tryStart = false): Promise<LocalSignerStatus | null> => {
    setCheckingSigner(true)
    setError('')
    if (tryStart) {
      setMessage('IUSENTRA sta avviando e verificando automaticamente Local Signer su questo PC.')
      requestLocalSignerStart()
    }
    const attempts = tryStart ? 10 : 1
    try {
      for (let attempt = 0; attempt < attempts; attempt += 1) {
        if (attempt > 0) await sleep(900)
        const payload = await fetchLocalSignerStatus()
        if (payload) {
          const next = await recoverLocalSignerAutomatically(payload, { onMessage: setMessage })
          setLocalSigner(next)
          if (localSignerStatusCanSign(next)) setMessage('')
          return next
        } else {
          if (attempt === attempts - 1) {
            setLocalSigner({ ok: false, messaggio: 'Local Signer non rilevato su questo PC.' })
          }
        }
      }
      return null
    } finally {
      setCheckingSigner(false)
    }
  }

  useEffect(() => {
    let active = true
    setLoading(true)
    getFascicoloDetail(id, { include: 'all' }).then((payload) => { if (active) setData(payload) }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [id])

  useEffect(() => {
    const settings = data.signature
    // Da «Attesta»: firma visibile in basso («Per autentica e sottoscrizione») e luogo dell'attestazione.
    const richiesta = new URLSearchParams(window.location.search)
    const modoRichiesto = richiesta.get('firma_visibile')
    setVisibleSignatureMode(modoRichiesto ? normalizeVisibleSignatureMode(modoRichiesto) : loadVisibleSignatureMode(settings?.visibleSignatureMode || 'laterale'))
    setVisibleSignaturePlace(richiesta.get('luogo') || '')
  }, [data.signature?.visibleSignatureMode])

  useEffect(() => {
    refreshInfo()
    checkLocalSigner(false)
  }, [infoUrl])

  const firmaConLocalSigner = async () => {
    if (!doc) return
    if (restartSuggested || localSignerOutdated) {
      const next = await checkLocalSigner(true)
      if (!localSignerStatusCanSign(next)) {
        setError('IUSENTRA ha tentato il riallineamento automatico del Local Signer. Il PIN verrà richiesto solo quando il dispositivo sarà pronto per la firma.')
      }
      return
    }
    if (!selectedWindowsCertificate && !primaryToken?.slot_id && primaryToken?.slot_id !== 0) {
      const next = await checkLocalSigner(true)
      if (!localSignerStatusCanSign(next)) {
        setError('Local Signer non ha restituito un dispositivo di firma utilizzabile. Se il dispositivo fisico è inserito, IUSENTRA ha già tentato avvio, aggiornamento e riverifica.')
      }
      return
    }
    if (!pin.trim()) {
      setError('Inserisci il PIN nel pannello Local Signer. Il PIN resta sul PC e non viene salvato.')
      return
    }
    setBusy(true)
    setError('')
    setMessage('Firma in corso tramite Local Signer...')
    try {
      const downloadResponse = await fetch(doc.actions.download, { credentials: 'same-origin' })
      if (!downloadResponse.ok) throw new Error(`Download documento non riuscito: HTTP ${downloadResponse.status}`)
      const sourceBuffer = await downloadResponse.arrayBuffer()
      const signRequestOptions: LocalNetworkRequestInit = {
        method: 'POST',
        mode: 'cors',
        targetAddressSpace: 'loopback',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          documento: arrayBufferToBase64(sourceBuffer),
          pin,
          slot_id: primaryToken?.slot_id,
          cert_thumbprint: selectedWindowsCertificate?.thumbprint,
          visible_signature_mode: visibleSignatureMode,
          visible_signature_place: visibleSignaturePlace,
          visible_signature_datetime_mode: visibleSignatureDatetimeMode,
          produttore: data.signature?.produttoreDispositivo || undefined,
        }),
      }
      const signResponse = await fetch(localSignerEndpointForStatus('/firma', localSigner), signRequestOptions)
      const signedPayload = await parseLocalSignerResponse(signResponse)
      if (signedPayload.gia_firmato === true) {
        // Stesso dispositivo: la firma dell'avvocato è già sul documento, non si ripete.
        setPin('')
        setMessage(String(signedPayload.errore || signedPayload.messaggio || 'Il documento reca già la firma dell’avvocato con questo dispositivo.'))
        return
      }
      if (!signResponse.ok || !signedPayload.ok) {
        throw new Error(String(signedPayload.errore || signedPayload.messaggio || `Firma non riuscita: HTTP ${signResponse.status}`))
      }
      const signedBytes = base64ToUint8Array(String(signedPayload.firmato_b64 || ''))
      if (!signedBytes.length) throw new Error('Local Signer non ha restituito il file firmato.')
      const form = new FormData()
      const signedName = doc.name.toLowerCase().endsWith('.p7m') ? doc.name : `${doc.name}.p7m`
      const signedBuffer = new ArrayBuffer(signedBytes.byteLength)
      new Uint8Array(signedBuffer).set(signedBytes)
      form.append('file', new File([signedBuffer], signedName, { type: 'application/pkcs7-mime' }))
      form.append('note', 'Versione firmata tramite Local Signer')
      form.append('visible_signature_mode', visibleSignatureMode)
      form.append('visible_signature_place', visibleSignaturePlace)
      form.append('visible_signature_datetime_mode', visibleSignatureDatetimeMode)
      if (alreadySigned && confirmResign) form.append('confirm_resign', '1')
      const uploadResponse = await fetch(firmaUrl, {
        method: 'POST',
        body: form,
        credentials: 'same-origin',
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
      })
      const uploadPayload = await uploadResponse.json().catch(() => ({}))
      if (!uploadResponse.ok || uploadPayload.ok === false) {
        throw new Error(String(uploadPayload.messaggio || `Caricamento firma non riuscito: HTTP ${uploadResponse.status}`))
      }
      setPin('')
      setMessage(String(uploadPayload.messaggio || 'Documento firmato e registrato correttamente.'))
      refreshInfo()
      getFascicoloDetail(id, { include: 'all' }).then(setData)
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : String(exc))
      setMessage('')
    } finally {
      setBusy(false)
    }
  }

  if (!loading && data.notFound) {
    const requestError = data.requestError || ''
    return (
      <main className="iu-content iu-fascicoli-page">
        <EmptyState icon={<ShieldCheck size={34}/>} title={requestError ? 'Dati fascicolo non caricati' : 'Fascicolo non disponibile'} action={<Button href="/fascicoli">Torna ai fascicoli</Button>}>
          {requestError || 'Il fascicolo non è disponibile o non hai i permessi per aprire la firma del documento.'}
        </EmptyState>
      </main>
    )
  }

  if (!loading && !doc) {
    return (
      <main className="iu-content iu-fascicoli-page">
        <EmptyState icon={<FileText size={34}/>} title="Documento non trovato" action={<Button href={detailUrl}>Torna ai documenti</Button>}>
          Il documento richiesto non risulta collegato al fascicolo.
        </EmptyState>
      </main>
    )
  }

  return (
    <main className="iu-content iu-fascicoli-page iu-fascicolo-signature-page">
      <section className="iu-fas-hero iu-fas-detail-hero">
        <div>
          <span className="iu-fas-eyebrow"><ShieldCheck size={16}/> Firma documento</span>
          <h1>{doc?.name || 'Documento in caricamento'}</h1>
          <p><Badge tone={doc?.signed ? 'success' : 'warning'}>{doc?.signed ? 'Firmato' : 'Da firmare'}</Badge><span>{data.fascicolo.ref} - {data.fascicolo.client}</span></p>
        </div>
        <div className="iu-fas-hero__actions">
          <Button href={detailUrl}><ArrowLeft size={15}/> Torna al fascicolo</Button>
          {doc?.actions.preview ? <Button href={doc.actions.preview}><Eye size={15}/> Anteprima</Button> : null}
          {doc?.actions.download ? <Button variant="primary" href={doc.actions.download}><Download size={15}/> Scarica originale</Button> : null}
        </div>
      </section>

      {message ? <section className="iu-fas-signature-alert iu-fas-signature-alert--ok"><CheckCircle2 size={18}/><span>{message}</span></section> : null}
      {error ? <section className="iu-fas-signature-alert iu-fas-signature-alert--error"><ShieldCheck size={18}/><span>{error}</span></section> : null}
      {alreadySigned ? (
        <section className="iu-fas-signature-alert iu-fas-signature-alert--warning">
          <ShieldCheck size={18}/>
          <span>
            <strong>Attenzione: documento già firmato.</strong> Se continui rischi di corrompere il file o di creare
            una versione firmata non valida. Procedi solo se devi sostituire consapevolmente il file firmato.
          </span>
        </section>
      ) : null}

      <section className="iu-fas-signature-grid">
        <Panel title="Documento" subtitle="Dati operativi del fascicolo" icon={<FileText size={17}/>}>
          <KvGrid items={[
            { label: 'Nome', value: doc?.name || 'n.d.' },
            { label: 'Tipo', value: doc?.type || 'n.d.' },
            { label: 'Dimensione', value: doc?.size || 'n.d.' },
            { label: 'Data documento', value: doc?.documentDate || doc?.uploadedAt || 'n.d.' },
            { label: 'Impronta', value: doc?.hash || 'n.d.', mono: true },
            { label: 'Fonte', value: doc?.source || 'Studio' },
          ]}/>
        </Panel>

        <Panel title="Modalità firma visibile nel PDF" subtitle="Impostazioni e firma sul PC dell'avvocato" icon={<ShieldCheck size={17}/>} action={<button className="iu-fas-mini-action" type="button" onClick={() => checkLocalSigner(false)} disabled={checkingSigner}><RefreshCw size={14}/> Riverifica</button>}>
          <div className="iu-fas-signature-box">
            <div className="iu-fas-visible-signature">
              <strong>Modalità firma visibile nel PDF</strong>
              <small>Scegli come mostrare la dicitura grafica sul PDF. La validità legale resta nella firma digitale.</small>
              <span>Posizione firma visibile</span>
              <div>
                {visibleSignatureOptions.map((option) => (
                  <label key={option.value}>
                    <input type="radio" name="firma_visibile_mode" value={option.value} checked={visibleSignatureMode === option.value} onChange={() => setVisibleSignatureChoice(option.value)}/>
                    <span>{option.label}</span>
                  </label>
                ))}
              </div>
              <label className="iu-fas-field iu-fas-visible-signature-field">
                <span>Luogo firma</span>
                <input type="text" value={visibleSignaturePlace} onChange={(event) => setVisibleSignaturePlace(event.target.value)} placeholder="Luogo da mostrare nel timbro" maxLength={48}/>
              </label>
              <span>Data e orario nel timbro</span>
              <div>
                {visibleSignatureDatetimeOptions.map((option) => (
                  <label key={option.value}>
                    <input type="radio" name="firma_visibile_data_ora" value={option.value} checked={visibleSignatureDatetimeMode === option.value} onChange={() => setVisibleSignatureDatetimeChoice(option.value)}/>
                    <span>{option.label}</span>
                  </label>
                ))}
              </div>
            </div>
            {data.signature?.canale !== 'remota' ? (<>
            <div className={`iu-fas-signer-status ${localSignerCanSign ? 'is-ok' : 'is-warn'}`}>
              <strong>{localSignerStatusTitle}</strong>
              <span>{depositUserFacingMessage(localSignerStatusMessage)}</span>
              {displayToken && signerRestartRequired ? <small>{localSignerTokenLabel(displayToken)} - lettore {displayToken.slot_id}</small> : null}
              {selectedWindowsCertificate?.codice_fiscale ? <small>Codice fiscale certificato {selectedWindowsCertificate.codice_fiscale}</small> : null}
              {localSignerVersion ? <small>Versione {localSignerVersion}</small> : null}
            </div>
            {restartSuggested || localSignerOutdated || !localSignerReachable ? (
              <div className="iu-fas-signer-actions">
                <a className="iu-fas-mini-action iu-fas-mini-action--restart" href={LOCAL_SIGNER_RESTART_URI} onClick={scheduleLocalSignerRestartCheck}>
                  <RefreshCw size={14}/> Riallinea automaticamente
                </a>
                <button className="iu-fas-mini-action" type="button" onClick={() => checkLocalSigner(false)} disabled={checkingSigner}>
                  <RefreshCw size={14}/> Riverifica
                </button>
                {localSignerReachable ? <a className="iu-fas-mini-action" href={localSignerEndpoint('/diagnosi')} target="_blank" rel="noreferrer">Diagnosi locale</a> : null}
              </div>
            ) : null}
            <label className="iu-fas-field">
              <span>PIN dispositivo <b>*</b></span>
              <input type="password" value={pin} onChange={(event) => setPin(event.target.value)} autoComplete="off" placeholder="Il PIN non viene salvato" disabled={!localSignerCanSign}/>
            </label>
            {alreadySigned ? (
              <label className="iu-fas-resign-confirm">
                <input type="checkbox" checked={confirmResign} onChange={(event) => setConfirmResign(event.target.checked)}/>
                <span>Ho verificato che il documento è già firmato e autorizzo una nuova firma/sostituzione del file.</span>
              </label>
            ) : null}
            <button className="iu-fas-submit" type="button" disabled={busy || !localSignerCanSign || (alreadySigned && !confirmResign)} onClick={firmaConLocalSigner}>
              <ShieldCheck size={16}/> {busy ? 'Firma in corso...' : 'Firma tramite Local Signer'}
            </button>
            <p className="iu-fas-signature-help">La firma integrata usa il servizio locale installato su questo PC. IUSENTRA non salva PIN, password o credenziali del dispositivo.</p>
            {!localSignerCanSign ? (
              <div className="iu-fas-signer-next-step">
                <strong>{signerRestartRequired || localSignerOutdated ? 'Riallineamento automatico in corso.' : 'Dispositivo non pronto per la firma.'}</strong>
                <span>{signerRestartRequired || localSignerOutdated ? 'Il PIN comparirà solo quando il dispositivo sarà pronto.' : 'Inserisci il dispositivo di firma: IUSENTRA gestisce avvio e aggiornamento del Local Signer.'}</span>
              </div>
            ) : null}
            </>) : null}
          </div>
        </Panel>

        {data.signature?.canale === 'remota' && doc ? (
          <Panel title="Firma remota" subtitle="Password e codice OTP del prestatore, anche dal telefono" icon={<ShieldCheck size={17}/>}>
            <Suspense fallback={<p role="status">Carico la firma remota…</p>}>
              <FirmaRemotaPannello fascicoloId={id} documentoId={documentId} nomeDocumento={doc.name} giaFirmato={alreadySigned} confermaRifirma={confirmResign}
                visibile={{ mode: visibleSignatureMode, place: visibleSignaturePlace, datetimeMode: visibleSignatureDatetimeMode }}
                onFirmato={(testo) => { setMessage(testo); setError(''); refreshInfo(); getFascicoloDetail(id, { include: 'all' }).then(setData) }}/>
            </Suspense>
          </Panel>
        ) : null}

        <div id="firma-esterna">
        <Panel title="Firma esterna" subtitle="ArubaSign, Dike o altro software di firma" icon={<UploadCloud size={17}/>}>
          <JsonPostForm className="iu-fas-signature-form" action={firmaUrl} encType="multipart/form-data">
            <p>Scarica il documento, firmalo con il software di firma e carica qui il file firmato.</p>
            <label className="iu-fas-field">
              <span>File firmato <b>*</b></span>
              <input type="file" name="file" accept=".p7m,.sig,.pkcs7,.pdf" required/>
            </label>
            <label className="iu-fas-field">
              <span>Note operative</span>
              <input type="text" name="note" defaultValue="Versione firmata per deposito"/>
            </label>
            <input type="hidden" name="visible_signature_mode" value={visibleSignatureMode}/>
            <input type="hidden" name="visible_signature_place" value={visibleSignaturePlace}/>
            <input type="hidden" name="visible_signature_datetime_mode" value={visibleSignatureDatetimeMode}/>
            {alreadySigned ? (
              <label className="iu-fas-resign-confirm">
                <input type="checkbox" checked={confirmResign} onChange={(event) => setConfirmResign(event.target.checked)}/>
                <span>Ho verificato che il documento è già firmato e autorizzo una nuova firma/sostituzione del file.</span>
              </label>
            ) : null}
            {alreadySigned && confirmResign ? <input type="hidden" name="confirm_resign" value="1"/> : null}
            <button className="iu-fas-submit" type="submit" disabled={alreadySigned && !confirmResign}><UploadCloud size={16}/> Carica file firmato</button>
          </JsonPostForm>
        </Panel>

        </div>

        <Panel title="Verifica firma" subtitle="Esito letto dal documento salvato" icon={<FileCheck2 size={17}/>} count={info?.firme?.length || 0}>
          <div className="iu-fas-signature-box">
            {info?.errore ? <p className="iu-empty">{info.errore}</p> : null}
            <KvGrid items={[
              { label: 'Nome verificato', value: info?.nome || doc?.name || 'n.d.' },
              { label: 'Firme rilevate', value: String(info?.firme?.length || 0) },
              { label: 'Stato UI', value: info?.signed_ui?.label || doc?.statusLabel || 'n.d.' },
            ]}/>
            <button className="iu-fas-mini-action" type="button" onClick={refreshInfo}><RefreshCw size={14}/> Aggiorna verifica</button>
          </div>
        </Panel>

        <Panel title="Verifica eIDAS" subtitle="Catena, revoca e qualifica dalla Trusted List UE" icon={<BadgeCheck size={17}/>}>
          <div className="iu-fas-signature-box">
            <p>Controllo online del documento salvato. Le liste nazionali devono avere una firma valida; un controllo non disponibile resta indeterminato.</p>
            <button className="iu-fas-mini-action" type="button" onClick={() => void verifyEidas()} disabled={checkingEidas}>
              <RefreshCw size={14}/> {checkingEidas ? 'Verifica in corso...' : 'Verifica catena, revoca e qualifica'}
            </button>
            {eidas?.errore ? <p role="alert">{eidas.errore}</p> : null}
            {eidas && !eidas.errore ? <>
              <KvGrid items={[
                { label: 'Verifica eseguita', value: formatDateTimeIt(eidas.verifica_al, 'n.d.') },
                { label: 'Trusted List utilizzabili', value: String(eidas.copertura?.paesi_verificati.length || 0) },
                { label: 'Liste non disponibili', value: eidas.copertura?.paesi_non_disponibili.join(', ') || 'Nessuna' },
              ]}/>
              {eidas.firme?.length ? eidas.firme.map((firma) => (
                <div className="iu-fas-signer-status" key={firma.numero}>
                  <strong>Firma {firma.numero} · {firma.formato}: {esitoEidasIt(firma.esito)}</strong>
                  <span>Integrità: {firma.integrita ? 'verificata' : 'non verificata'} · Catena: {firma.catena_fidata ? 'fidata' : 'non accertata'} · Revoca: {firma.revoca_verificata ? 'verificata' : 'non accertata'}</span>
                  <span>Certificato qualificato: {firma.certificato_qualificato ? 'sì' : 'non accertato'} · QSCD: {firma.qscd ? 'sì' : 'non accertato'}</span>
                  {firma.errore ? <small>La verifica non è conclusiva: controlla integrità, catena e revoca indicate sopra.</small> : null}
                </div>
              )) : <p>Nessuna firma digitale rilevata nel documento.</p>}
            </> : null}
          </div>
        </Panel>
      </section>
      <FloatingLex context="firma-documento" title="Lex AI firma" body="Posso spiegare differenze tra firma integrata, firma esterna e controlli prima del deposito, senza sostituire la verifica del documento." primaryHref="#lex" primaryLabel="Apri Lex firma" secondaryHref={detailUrl} secondaryLabel="Torna ai documenti" />
    </main>
  )
}

const activityUrlPattern = /(https?:\/\/[^\s<>"']+)/gi

function renderActivityText(value: string): ReactNode {
  if (!value) return null
  const parts = value.split(activityUrlPattern)
  return parts.map((part, index) => {
    if (!/^https?:\/\//i.test(part)) return <Fragment key={`text-${index}`}>{part}</Fragment>
    const cleanHref = part.replace(/[),.;:]+$/g, '')
    const suffix = part.slice(cleanHref.length)
    return (
      <Fragment key={`url-${index}`}>
        <a className="iu-fas-inline-link" href={cleanHref} target="_blank" rel="noopener noreferrer">{cleanHref}</a>
        {suffix}
      </Fragment>
    )
  })
}

function activityTypeLabel(value: string): string {
  const text = normaliseText(value).replaceAll('_', ' ')
  return text ? `${text.slice(0, 1).toLocaleUpperCase('it-IT')}${text.slice(1).toLocaleLowerCase('it-IT')}` : 'Evento'
}

function ActivityRow({ activity, onPreview }:{activity:FascicoloActivity; onPreview?:(preview:PreviewDocument)=>void}) {
  const resultText = normaliseText(activity.result)
  const sourceDerived = Boolean(activity.sourceIsDerived)
  const sourceRejected = sourceDerived && resultText === 'annullato'
  const readOnlySystemEvent = Boolean(activity.readOnly || sourceDerived)
  const typeLabel = activityTypeLabel(activity.type)
  const displayTitle = sourceDerived ? `${typeLabel} rilevata dal documento` : activity.title
  const displayDescription = sourceDerived ? '' : activity.description
  const badgeText = readOnlySystemEvent
    ? (sourceRejected ? 'Rilevazione rettificata' : sourceDerived ? 'Rilevazione' : 'Registrato')
    : !resultText || /non applicabile/.test(resultText)
    ? (activity.type || 'Evento')
    : depositStatusLabel(activity.result)
  const metaLine = [typeLabel, activity.place, activity.lawyer].filter(Boolean).join(' · ')
  const remoteUrl = activity.remoteHearingVerified ? activity.remoteHearingUrl || '' : ''
  const remoteMeta = [
    activity.remoteHearingMode ? `Modalità: ${activity.remoteHearingMode.replaceAll('_', ' ')}` : '',
    activity.hearingTime ? `Ora: ${activity.hearingTime}` : '',
    activity.remoteHearingPlatform ? `Piattaforma: ${activity.remoteHearingPlatform}` : '',
    activity.remoteHearingMeetingId ? `ID riunione: ${activity.remoteHearingMeetingId}` : '',
    activity.remoteHearingPasscode ? `Codice di accesso: ${activity.remoteHearingPasscode}` : '',
    activity.remoteHearingSource ? `Fonte: ${activity.remoteHearingSource}` : '',
  ].filter(Boolean)
  return (
    <article className="iu-fas-activity-row">
      <div className="iu-fas-activity-date"><Badge tone={activity.tone}>{badgeText}</Badge><time>{activity.date || 'n.d.'}</time></div>
      <div className="iu-fas-activity-main">
        <strong>{displayTitle}</strong>
        {sourceDerived ? <span className="iu-fas-activity-derived">{sourceRejected ? 'La verifica della fonte ha escluso questa rilevazione dai dati operativi.' : 'Rilevazione dal contenuto: consulta la fonte prima di agire.'}</span> : null}
        {metaLine ? <span>{metaLine}</span> : null}
        {sourceDerived && !sourceRejected ? <p className="iu-fas-activity-derived-summary">Informazione estratta dal contenuto indicizzato: il passaggio verificabile è riportato nella fonte qui sotto.</p> : null}
        {displayDescription ? <p>{renderActivityText(displayDescription)}</p> : null}
        {activity.notes ? <em>{renderActivityText(activity.notes)}</em> : null}
        {activity.sourceDocumentHref ? (
          <section className="iu-fas-activity-source" aria-label="Fonte documentale dell'informazione">
            <div>
              <small>Fonte dell'informazione</small>
              <strong>{activity.sourceDocumentLabel || 'Documento indicizzato del fascicolo'}</strong>
              {activity.sourceExcerpt ? <p>Passaggio letto: {activity.sourceExcerpt}</p> : null}
            </div>
            {onPreview ? (
              <button
                type="button"
                onClick={() => onPreview({
                  name: activity.sourceDocumentLabel || 'Documento del fascicolo',
                  url: activity.sourceDocumentHref || '',
                  downloadUrl: activity.sourceDocumentDownloadHref || '',
                })}
                title="Apri nel lettore interno la fonte da cui deriva l'informazione"
              >
                <Eye size={14}/>
                Apri fonte
              </button>
            ) : null}
          </section>
        ) : null}
        {activity.remoteHearingDetected ? (
          <div className="iu-fas-activity-remote">
            {remoteMeta.map((item) => <small key={item}>{item}</small>)}
            {activity.remoteHearingAccessInfo ? <small>{activity.remoteHearingAccessInfo}</small> : null}
            {remoteUrl ? (
              <a href={remoteUrl} target="_blank" rel="noopener noreferrer">
                <Video size={14}/>
                Collegati all'udienza
              </a>
            ) : <small>Collegamento audiovisivo da verificare.</small>}
          </div>
        ) : null}
      </div>
      <div className="iu-fas-actions iu-fas-actions--wrap iu-fas-activity-actions">
        {!readOnlySystemEvent && activity.updateAction ? <JsonPostForm action={activity.updateAction} className="iu-fas-mini-form iu-fas-mini-form--activity"><select name="esito" defaultValue={activity.result || 'IN_ATTESA'} aria-label="Esito attività"><option value="IN_ATTESA">In attesa</option><option value="FAVOREVOLE">Favorevole</option><option value="PARZIALE">Parziale</option><option value="SFAVOREVOLE">Sfavorevole</option><option value="RINVIATO">Rinviato</option><option value="ANNULLATO">Annullato</option></select><button type="submit"><CheckCircle2 size={13}/> Salva</button></JsonPostForm> : null}
        {!readOnlySystemEvent && activity.deleteAction ? <PostAction action={activity.deleteAction} tone="danger" confirm="Eliminare questa attività?"><Trash2 size={14}/></PostAction> : null}
      </div>
    </article>
  )
}

function DeadlineRow({ deadline }:{deadline:FascicoloDeadline}) {
  return <a className="iu-fas-deadline-row" href={deadline.href}><Badge tone={deadline.tone}>{deadline.priority || deadline.type || 'termine'}</Badge><strong>{deadline.title}</strong><span>{deadline.date}{deadline.peremptory ? ' · perentorio' : ''}</span></a>
}

function documentPresidioDeadlineHref(action: FascicoloDocumentPresidioAction, fascicoloId: string): string {
  const params = new URLSearchParams({
    id_fascicolo: fascicoloId,
    titolo: action.title,
    data_scadenza: action.dateIso,
    tipo: normaliseText(action.type).includes('udienza') ? 'UDIENZA' : 'ALTRO',
    descrizione: action.description,
    note: `Proposta dal presidio documentale. Fonte: ${visibleDocumentSource(action.source)}.`,
  })
  if (action.peremptory) params.set('perentorio', '1')
  return `/scadenziario/nuova?${params.toString()}`
}

function DocumentPresidioPanel({ data, fascicoloId, onOpenDocuments, onPreview, onDone, onError }:{data:FascicoloDetailData; fascicoloId:string; onOpenDocuments:(event: MouseEvent<HTMLAnchorElement>)=>void; onPreview:(preview:PreviewDocument)=>void; onDone:(message?:string)=>void; onError:(message:string)=>void}) {
  const presidio = data.documentPresidio
  const actions = presidio.actions || []
  const [mostraTutte, impostaMostraTutte] = useState(false)
  return (
    <section className={`iu-fas-document-presidio iu-fas-document-presidio--${presidio.tone}`}>
      <header>
        <div>
          {actions.length > 0 ? <Badge tone={presidio.tone}>{actions.length}</Badge> : null}
          <strong>{actions.length && actions.every((action) => action.historical) ? 'Udienze e termini storici' : 'Date rilevate nei documenti'}</strong>
        </div>
        <FileCheck2 size={20}/>
      </header>
      {actions.length ? (
        <div className="iu-fas-presidio-actions">
          {(mostraTutte ? actions : actions.slice(0, 6)).map((action) => {
            const sourceDocument = data.documents.find((document) => document.id === action.documentId)
            const canPrepareDeadline = Boolean(action.dateIso) && !action.requiresCommunicationDate && !action.requiresConfirmation && !action.historical && !action.registeredHref
            return (
              <article key={action.id}>
                <Badge tone={action.tone}>{action.date || 'Data da confermare'}</Badge>
                <strong>{action.title}</strong>
                <span>{action.description}</span>
                <small>
                  {visibleDocumentSource(action.source)}
                  {action.peremptory ? ' · termine perentorio' : ''}
                  {action.requiresCommunicationDate ? ' · serve data comunicazione' : ''}
                </small>
                <div className="iu-fas-presidio-action-links">
                  {action.sourceHref ? (
                    <button type="button" className="iu-fas-inline-link" onClick={() => onPreview({ name: action.source, url: action.sourceHref!, downloadUrl: action.sourceHref! })}><Eye size={14}/> Apri fonte</button>
                  ) : sourceDocument?.actions.preview ? (
                    <button type="button" className="iu-fas-inline-link" onClick={() => onPreview({ name: sourceDocument.name, url: sourceDocument.actions.preview, downloadUrl: sourceDocument.actions.download })}><Eye size={14}/> Apri fonte</button>
                  ) : (
                    <a className="iu-fas-inline-link" href="#documenti" onClick={onOpenDocuments}><FolderOpen size={14}/> Cerca la fonte</a>
                  )}
                  {action.registeredHref ? <button type="button" className="iu-fas-inline-link" onClick={() => {
                    const url = new URL(action.registeredHref!, window.location.origin)
                    url.searchParams.set('embed', 'source')
                    onPreview({ name: `${action.title} · ${action.date}`, url: url.pathname + url.search, downloadUrl: '', operational: true })
                  }}><CalendarDays size={14}/> {action.registeredHref.startsWith("/agenda/") ? "Apri appuntamento" : "Apri scadenza"}</button> : action.historical ? <span className="iu-muted">Data storica</span> : null}
                  {canPrepareDeadline ? <a className="iu-fas-inline-link" href={documentPresidioDeadlineHref(action, fascicoloId)}><CalendarDays size={14}/> Prepara scadenza</a> : null}
                </div>
                {action.requiresCommunicationDate ? <p className="iu-fas-presidio-action-note">La data di comunicazione non è stata letta: apri la fonte e registrala prima di predisporre il termine.</p> : null}
              </article>
            )
          })}
        </div>
      ) : <p className="iu-empty">{presidio.summary}</p>}
      {actions.length > 6 ? (
        <button type="button" className="iu-fas-inline-link" aria-expanded={mostraTutte} onClick={() => impostaMostraTutte(!mostraTutte)}>
          {mostraTutte ? 'Mostra meno date' : `Mostra tutte le date (${actions.length})`}
        </button>
      ) : null}
      {presidio.warnings.length ? (
        <div className="iu-fas-presidio-warnings">
          {presidio.warnings.slice(0, 3).map((warning) => <span key={warning}><AlertTriangle size={13}/>{warning}</span>)}
        </div>
      ) : null}
      <div className="iu-fas-presidio-controls">
        <PostAction action={data.actions.refreshLexIndex} tone="secondary" onDone={onDone} onError={onError}><RefreshCw size={14}/> Riesegui lettura documentale</PostAction>
        <a className="iu-fas-inline-link" href="#documenti" onClick={onOpenDocuments}><FolderOpen size={14}/> Apri tutti i documenti</a>
      </div>
    </section>
  )
}

function operationalSectorIcon(sectorId: string): ReactNode {
  if (sectorId === 'pec') return <Mail size={18}/>
  if (sectorId === 'documenti') return <FileText size={18}/>
  if (sectorId === 'relata') return <FileSignature size={18}/>
  if (sectorId === 'economico') return <WalletCards size={18}/>
  if (sectorId === 'doppioni') return <Copy size={18}/>
  return <ClipboardCheck size={18}/>
}

function OperationalPresidioPanel({ data, onOpenSector }:{data:FascicoloDetailData; onOpenSector:(href:string, lazySection?:FascicoloDetailSection)=>void}) {
  const presidio = data.operationalPresidio
  const next = presidio.nextAction || presidio.actions[0]
  const remainingActions = presidio.actions.filter((action) => action.id !== next?.id)
  const sectors = presidio.sectors.length ? presidio.sectors : []
  const sectorTargets: Record<string, FascicoloDetailSection | undefined> = {
    pec: 'depositi',
    documenti: 'documenti',
    relata: 'relata',
    economico: undefined,
    doppioni: undefined,
  }
  const handleSectorClick = (href: string, sectorId?: string) => (event: MouseEvent<HTMLAnchorElement>) => {
    const hashIndex = href.indexOf('#')
    const target = hashIndex >= 0 ? href.slice(hashIndex) : href
    if (!target || !target.startsWith('#')) return
    event.preventDefault()
    onOpenSector(target, sectorTargets[sectorId || ''])
  }
  return (
    <section id="presidio-operativo" className={`iu-fas-operational-presidio iu-fas-operational-presidio--${presidio.tone}`} aria-label="Presidio operativo del fascicolo">
      <header>
        <div>
          <span><ShieldCheck size={16}/> Presidio operativo</span>
          <strong>{next?.title || presidio.statusLabel}</strong>
          <p>{next?.reason || presidio.summary}</p>
        </div>
        <Badge tone={presidio.tone}>{presidio.statusLabel}</Badge>
      </header>
      {next ? (
        <div className="iu-fas-operational-next">
          <Badge tone={next.tone}>{next.priority}</Badge>
          <strong>{next.date || 'Data da confermare'}</strong>
          <span>{next.legalBasis || next.source || 'Fonte fascicolo'}</span>
          {next.href ? <a href={next.href} onClick={handleSectorClick(next.href, next.sector)}>Apri controllo</a> : null}
        </div>
      ) : null}
      <div className="iu-fas-operational-sectors">
        {sectors.map((sector) => (
          <a href={sector.href || '#'} onClick={handleSectorClick(sector.href, sector.id)} className={`iu-fas-operational-sector iu-fas-operational-sector--${sector.tone}`} key={sector.id}>
            <span>{operationalSectorIcon(sector.id)}</span>
            <div>
              <Badge tone={sector.tone}>{sector.statusLabel}</Badge>
              <strong>{sector.label}</strong>
              <small>{sector.summary}</small>
            </div>
          </a>
        ))}
      </div>
      <div className="iu-fas-operational-actions">
        {remainingActions.slice(0, 5).map((action) => (
          <article key={action.id}>
            <Badge tone={action.tone}>{action.priority}</Badge>
            <div>
              <strong>{action.title}</strong>
              <span>{action.date ? `${action.date} - ` : ''}{action.reason}</span>
              <small>{[action.legalBasis, visibleDocumentSource(action.source || action.evidence)].filter(Boolean).join(' - ')}</small>
            </div>
            {action.href ? <a href={action.href} onClick={handleSectorClick(action.href, action.sector)}>Apri</a> : null}
          </article>
        ))}
      </div>
      <details className="iu-fas-operational-questions">
        <summary>Domande che il software presidia prima dell'avvocato</summary>
        <ul>
          {(presidio.questions.length ? presidio.questions : sectors.flatMap((sector) => sector.questions)).slice(0, 8).map((question) => <li key={question}>{question}</li>)}
        </ul>
      </details>
    </section>
  )
}

function formatAuditDate(value: string) {
  if (!value) return 'n.d.'
  return formatDateTimeIt(value, value)
}

function copyAuditHash(value: string) {
  if (!value || typeof navigator === 'undefined' || !navigator.clipboard) return
  void navigator.clipboard.writeText(value)
}

function sentenzeEconomicheCount(data: FascicoloSentenzeEconomiche | null) {
  if (!data) return 0
  return Math.max(data.worklist.length, data.totals.sentenze_lette ? 1 : 0)
}

function AuditTrailSection({ audit, bundleHref, onOpen, onOpenDocuments, onPreview, loading = false, loadState = 'idle', defaultOpen = false }:{audit:FascicoloAuditTrail; bundleHref:string; onOpen?:()=>void; onOpenDocuments:(event: MouseEvent<HTMLAnchorElement>)=>void; onPreview:(preview:PreviewDocument)=>void; loading?:boolean; loadState?:LazySectionStatus; defaultOpen?:boolean}) {
  const hasEvents = audit.events.length > 0
  const effectiveBundleHref = audit.enabled && hasEvents ? (audit.actions.bundle || bundleHref) : ''
  const legalEvents = audit.events.filter((event) => !event.operational)
  const hasLegalEvidence = legalEvents.length > 0
  const operationalOnly = !hasLegalEvidence && audit.status === 'operational'
  return (
    <DetailSection id="audit" title="Audit" icon={<Fingerprint size={17}/>} count={loadState === 'loaded' ? audit.summary.total : undefined} defaultOpen={defaultOpen} onOpen={onOpen}>
      {loading ? <p className="iu-empty">Caricamento audit...</p> : null}
      {hasEvents ? (
        <>
          {audit.message ? <p className="iu-fas-audit-context"><Badge tone={operationalOnly ? 'info' : 'neutral'}>{operationalOnly ? 'Registro operativo' : 'Presidio probatorio'}</Badge>{audit.message}</p> : null}
          {hasLegalEvidence ? <div className="iu-fas-audit-summary">
            <span><Badge tone={audit.summary.signed === legalEvents.length && legalEvents.length ? 'success' : 'warning'}>{audit.summary.signed}</Badge><strong>Firmati</strong></span>
            <span><Badge tone={audit.summary.worm === legalEvents.length && legalEvents.length ? 'success' : 'warning'}>{audit.summary.worm}</Badge><strong>WORM</strong></span>
            <span><Badge tone={audit.summary.snapshotted ? 'success' : 'neutral'}>{audit.summary.snapshotted}</Badge><strong>In snapshot</strong></span>
            <span><Badge tone={audit.summary.tsaVerified ? 'success' : 'neutral'}>{audit.summary.tsaVerified}</Badge><strong>TSA verificata</strong></span>
          </div> : null}
          <div className="iu-fas-audit-actions">
            {effectiveBundleHref ? <a href={effectiveBundleHref}><PackageCheck size={15}/> Scarica il pacchetto probatorio</a> : null}
          </div>
        </>
      ) : loadState === 'error' ? (
        <div className="iu-fas-empty-action">
          <Badge tone="warning">Registro non caricato</Badge>
          <strong>Il registro audit non è disponibile in questo momento.</strong>
          <p>Riapri Audit per riprovare: finché il caricamento non termina, il fascicolo non dichiara l’assenza di evidenze.</p>
        </div>
      ) : loadState === 'loaded' && !loading ? (
        <div className="iu-fas-empty-action">
          <Badge tone={audit.enabled ? 'warning' : 'neutral'}>{audit.enabled ? 'Nessuna evidenza' : 'Da configurare'}</Badge>
          <strong>{audit.enabled ? 'Nessun riscontro operativo o probatorio registrato per questo fascicolo.' : 'Presidio probatorio non attivo per questo studio.'}</strong>
          <p>{audit.message || (audit.enabled ? 'Le consultazioni e i download compaiono qui dopo l’azione; firme, ricevute e pacchetti probatori restano tracciati separatamente.' : 'Attivare il presidio audit prima di usare il pacchetto come prova operativa.')}</p>
          <div>
            <a href="#documenti" onClick={onOpenDocuments}><FileText size={14}/> Apri documenti e registra una verifica</a>
            {audit.enabled ? <span>Il pacchetto probatorio si scarica dopo il primo evento registrato.</span> : null}
          </div>
        </div>
      ) : null}
      <div className="iu-fas-audit-list">
        {audit.events.map((event) => (
          <article className={`iu-fas-audit-row${event.operational ? ' is-operational' : ''}`} key={event.eventId}>
            <div>
              <Badge tone={event.tone}>{event.kindLabel}</Badge>
              <time>{formatAuditDate(event.eventTsUtc)}</time>
            </div>
            <div>
              <strong>{event.message || event.eventHashShort || event.eventHash || 'Evento registrato'}</strong>
              <span>{event.reason || (event.prevEventHash ? 'Concatenato al precedente evento' : event.operational ? 'Tracciato nel registro operativo del fascicolo' : 'Primo evento del fascicolo')}</span>
            </div>
            <div className="iu-fas-audit-badges">
              {event.operational ? <Badge tone="info">Operativo</Badge> : event.signed ? <Badge tone="success">Firmato</Badge> : <Badge tone="warning">Firma da verificare</Badge>}
              {!event.operational ? (event.worm ? <Badge tone="success">WORM</Badge> : <Badge tone="warning">Conservazione da verificare</Badge>) : null}
              {!event.operational ? (event.inSnapshot ? <Badge tone="success">In snapshot</Badge> : <Badge tone="neutral">Snapshot in attesa</Badge>) : null}
              {event.tsaVerified ? <Badge tone="success">TSA verificata</Badge> : null}
            </div>
            <div className="iu-fas-actions iu-fas-actions--wrap">
              {event.eventHash ? <button type="button" title="Copia impronta completa" onClick={() => copyAuditHash(event.eventHash)}><Copy size={15}/></button> : null}
              {event.sourceDocumentHref ? <button type="button" className="iu-fas-inline-link" onClick={() => onPreview({ name: event.sourceDocumentLabel || 'Documento del fascicolo', url: event.sourceDocumentHref || '', downloadUrl: event.sourceDocumentDownloadHref || '' })}><Eye size={14}/> Apri documento</button> : null}
              {event.proofHref ? <a href={event.proofHref} title="Scarica prova"><Download size={15}/> Apri riscontro</a> : null}
            </div>
          </article>
        ))}
      </div>
    </DetailSection>
  )
}

function EsitoDepositoLex({ fascicoloId, onSaved }: { fascicoloId: string; onSaved: () => void }) {
  const [bozza] = useState(() => {
    const marker = '#sezione-deposito?'
    const hash = window.location.hash
    return new URLSearchParams(hash.startsWith(marker) ? hash.slice(marker.length) : '')
  })
  const [salvato, setSalvato] = useState(false)
  if (bozza.get('esito_deposito') !== '1') return null
  const deposito = bozza.get('deposito')
  const base = '/fascicoli/' + encodeURIComponent(fascicoloId) + '/depositi/'
  const action = base + (deposito ? encodeURIComponent(deposito) + '/modifica' : 'aggiungi')
  return (
    <DetailSection id="esito-deposito-manuale" title={deposito ? 'Rettifica esito di deposito' : 'Registra esito di deposito'} icon={<FileCheck2 size={17}/>} defaultOpen>
      {salvato ? <p role="status">{deposito ? 'Esito deposito aggiornato.' : 'Esito deposito registrato nel fascicolo.'}</p> : (
        <JsonPostForm className="iu-fas-side-form" action={action}
          onDone={() => {
            setSalvato(true)
            window.history.replaceState(window.history.state, '', '#sezione-deposito')
            onSaved()
          }}>
          <input type="hidden" name="risposta_json" value="1"/>
          {deposito ? <>
            <input type="hidden" name="revision" value={bozza.get('revision') || ''}/>
            <p>Deposito {deposito} · {bozza.get('tipo_atto')} · Stato registrato {bozza.get('stato_precedente')}</p>
          </> : <Field label="Tipo di atto" name="tipo_atto" defaultValue={bozza.get('tipo_atto') || ''} required/>}
          <Field label="Stato del deposito" name="stato" defaultValue={bozza.get('stato') || ''} required/>
          {deposito ? null : <Field label="PEC destinatario" name="pec_destinatario" type="email"/>}
          <label><span>Note</span><textarea name="note" maxLength={500} defaultValue={bozza.get('note') || ''}/></label>
          <button type="submit"><CheckCircle2 size={15}/> {deposito ? 'Conferma rettifica' : 'Registra esito'}</button>
        </JsonPostForm>
      )}
    </DetailSection>
  )
}

function DetailPage({ id }:{id:string}) {
  const [bozzaAttivita] = useState(() => {
    const hash = window.location.hash
    return new URLSearchParams(hash.startsWith('#attivita?') ? hash.slice('#attivita?'.length) : '')
  })
  useEffect(() => {
    if (window.location.hash.startsWith('#attivita?')) {
      window.history.replaceState(window.history.state, '', '#attivita')
    }
  }, [])
  const [bozzaGestione] = useState(() => {
    const hash = window.location.hash
    return new URLSearchParams(hash.startsWith('#gestione?') ? hash.slice('#gestione?'.length) : '')
  })
  useEffect(() => {
    if (window.location.hash.startsWith('#gestione?')) {
      window.history.replaceState(window.history.state, '', '#gestione')
    }
  }, [])
  const [bozzaParte] = useState(() => {
    const hash = window.location.hash
    return new URLSearchParams(hash.startsWith('#soggetti?') ? hash.slice('#soggetti?'.length) : '')
  })
  useEffect(() => {
    if (window.location.hash.startsWith('#soggetti?')) {
      window.history.replaceState(window.history.state, '', '#soggetti')
    }
  }, [])
  const [bozzaCtu] = useState(() => {
    const hash = window.location.hash
    return hash.startsWith('#ctu?') ? hash.slice('#ctu?'.length) : ''
  })
  useEffect(() => {
    if (bozzaCtu && window.location.hash.startsWith('#ctu?')) {
      window.history.replaceState(window.history.state, '', '#ctu')
    }
  }, [bozzaCtu])
  const [mediazioneLex] = useState(() => {
    const hash = window.location.hash
    const dati = new URLSearchParams(hash.startsWith('#mediazione?') ? hash.slice('#mediazione?'.length) : '')
    return dati.get('fascicolo') === id ? dati : null
  })
  useEffect(() => {
    if (mediazioneLex && window.location.hash.startsWith('#mediazione?')) {
      window.history.replaceState(window.history.state, '', '#mediazione')
    }
  }, [mediazioneLex])
  const [data, setData] = useState<FascicoloDetailData>(emptyFascicoloDetail)
  const [loading, setLoading] = useState(true)
  useBusyActivity(loading && Boolean(data.fascicolo.id), 'Caricamento del fascicolo…')
  const [toast, setToast] = useState<{ tone: 'success' | 'danger'; message: string } | null>(null)
  const [previewDoc, setLocalPreviewDoc] = useState<PreviewDocument | null>(null)
  const [embeddedRecord, setEmbeddedRecord] = useState<EmbeddedRecordState | null>(null)
  const [documentFlowMode, setDocumentFlowMode] = useState<DocumentFlowMode | null>(null)
  const setPreviewDoc = useCallback((preview: PreviewDocument | null) => {
    const forwarded = preview && !documentFlowMode
      ? documentWorkPreview(preview, window.location.origin) : null
    if (forwarded) window.dispatchEvent(new CustomEvent('iusentra:open-document-window', { detail: { preview: forwarded } }))
    else setLocalPreviewDoc(preview)
  }, [documentFlowMode])
  const [contextMenu, setContextMenu] = useState<FascicoloContextMenuState | null>(null)
  const [contributoModalOpen, setContributoModalOpen] = useState(false)
  const [economicControlOpen, setEconomicControlOpen] = useState(false)
  const [editorVisited, setEditorVisited] = useState(() => currentDetailHashSectionId() === 'editor-fascicolo')
  const [contributoMemory, setContributoMemory] = useState<ContributoUnificatoMemory | null>(null)
  const [officeDocumentsOpenRequest, setOfficeDocumentsOpenRequest] = useState<OfficeDocumentsOpenRequest | null>(null)
  const [lazyStatus, setLazyStatus] = useState<Record<FascicoloDetailSection, LazySectionStatus>>(emptyLazySections)
  const [activeHashSection, setActiveHashSection] = useState(() => currentDetailHashSectionId())
  const queryDocumenti = new URLSearchParams(window.location.search)
  const documentoOcr = queryDocumenti.get('ocr_documento') || ''
  const acquisizioneAperta = queryDocumenti.get('acquisizione') === '1'
  const [mediazioneVisited, setMediazioneVisited] = useState(() => currentDetailHashSectionId() === 'mediazione')
  const [propostaAccessoPdp] = useState(() => {
    const prefisso = '#penale-pdp?'
    const hash = window.location.hash
    return hash.startsWith(prefisso) ? hash.slice(prefisso.length) : ''
  })
  const [penaleVisited, setPenaleVisited] = useState(() => currentDetailHashSectionId() === 'penale-pdp')
  const [patVisited, setPatVisited] = useState(() => currentDetailHashSectionId() === 'pat-formweb')
  const [schedaPttIniziale] = useState(() => new URLSearchParams(window.location.search).get('scheda_ptt'))
  const [pttVisited, setPttVisited] = useState(() => currentDetailHashSectionId() === 'ptt-sigit')
  const [letturaOpen, setLetturaOpen] = useState(() => currentDetailHashSectionId() === 'lettura-fascicolo')
  const [collaboratoriOpen, setCollaboratoriOpen] = useState(() => currentDetailHashSectionId() === 'collaboratori-fascicolo')
  const [contoOpen, setContoOpen] = useState(() => currentDetailHashSectionId() === 'conto-economico')
  const [ctuVisible, setCtuVisible] = useState(() => currentDetailHashSectionId() === 'ctu')
  const [ctuMediazioneRichieste, setCtuMediazioneRichieste] = useState(() => ['ctu', 'mediazione'].includes(currentDetailHashSectionId()))
  const quadro = useQuadroFascicolo(id)
  const revisioneLettura = useRef({ fascicoloId: '', impronta: '' })
  const quadroCorrente = useRef(quadro.lettura)
  quadroCorrente.current = quadro.lettura
  const presenzaCtuMediazione = usePresenzaCtuMediazione(!loading && data.fascicolo.id === id && quadro.lettura.fase !== 'caricamento' ? id : '')
  const requestedRefreshSections = useRef(new Set<FascicoloDetailSection>())
  const requestedDetailRefresh = useRef(false)
  const initialDetailRequest = useRef<{ id: string; settled: Promise<void> } | null>(null)
  const confirmedDetailView = useRef<{ revisions?: OperationalRevisions; context?: string; sections: FascicoloDetailSection[] }>({ sections: [] })
  // Sezioni già arrivate con la loro chiamata: il dettaglio iniziale, se arriva dopo, non le sovrascrive.
  const lazyLoadedSections = useRef(new Set<FascicoloDetailSection>())
  const lazyPendingSections = useRef(new Set<FascicoloDetailSection>())
  const refreshWorkspaceId = useRef(id)
  if (refreshWorkspaceId.current !== id) {
    refreshWorkspaceId.current = id
    requestedRefreshSections.current.clear()
    requestedDetailRefresh.current = false
    confirmedDetailView.current = { sections: [] }
    lazyLoadedSections.current = new Set()
    lazyPendingSections.current = new Set()
  }
  useEffect(() => {
    let active = true
    const initialIncludes = initialDetailIncludesFromHash()
    setActiveHashSection(currentDetailHashSectionId())
    setLoading(true)
    setLazyStatus({ ...emptyLazySections })
    for (const section of initialIncludes) loadLazySection(section)
    const settled: Promise<void> = getFascicoloDetail(id, { confirmRevision: true }).then((payload) => {
      if (active) {
        setData((current) => conservaSezioniCaricate(payload, current, lazyLoadedSections.current))
        if (payload.readRevision) {
          confirmedDetailView.current = {
            revisions: payload.readRevision,
            context: payload.readRevisionContext,
            sections: [...lazyLoadedSections.current],
          }
        }
      }
    }).finally(() => {
      if (initialDetailRequest.current?.settled === settled) initialDetailRequest.current = null
      if (active) setLoading(false)
    })
    initialDetailRequest.current = { id, settled }
    return () => { active = false }
  }, [id])
  const f = data.fascicolo
  const encodedId = encodeURIComponent(f.id || id)
  const operationalHref = f.operationalHref || `/fascicoli/${encodedId}`
  const quadroHref = `/fascicoli/${encodedId}/quadro`
  const notificationHref = `/notifiche-legali?id_fascicolo=${encodedId}&fase=notifica`
  const compilerHref = `/template-atti/catalogo?id_fascicolo=${encodedId}`
  const detailReturnHref = `/fascicoli/${encodeURIComponent(f.id || id)}#presidio-conformita`
  const exportPdfHref = data.actions.exportPdf || f.exportPdfHref
  const depositTelematicHref = data.telematic.find((item) => /deposito telematico/i.test(item.label))?.href || `/fascicoli/${encodedId}/deposito/prepara`
  const clientId = data.client?.id || f.clientId
  const clientRecordHref = clientId ? `/clienti/${encodeURIComponent(clientId)}/cartella?embed=source` : '/clienti'
  const partiesRecordHref = `/soggetti?fascicolo=${encodedId}`
  const pagoPaEmbeddedHref = `${PAGOPA_PROXY_NEW_PAYMENT_URL}?iusentra_fascicolo=${encodedId}`
  const openPagoPaModal = useCallback(() => {
    setEmbeddedRecord({ kind: 'pagopa', title: 'Nuovo pagamento PagoPA PST', href: pagoPaEmbeddedHref, externalHref: PAGOPA_PST_NEW_PAYMENT_URL })
  }, [pagoPaEmbeddedHref])
  useEffect(() => {
    if (typeof window === 'undefined') return
    const params = new URLSearchParams(window.location.search)
    if (params.get('pagopa') !== 'nuovo') return
    openPagoPaModal()
    params.delete('pagopa')
    const nextQuery = params.toString()
    const nextUrl = `${window.location.pathname}${nextQuery ? `?${nextQuery}` : ''}${window.location.hash}`
    window.history.replaceState(null, '', nextUrl)
  }, [openPagoPaModal])
  const signedDocuments = data.documents.filter((doc) => doc.signed).length
  const documentsCount = data.quickCounts.documenti || data.documents.length
  const unsignedDocuments = Math.max(0, documentsCount - signedDocuments)
  const qualityIssues = data.quality.filter((item) => !item.ok).length + (Number(f.alerts) || 0)
  const nextDeadline = prossimaScadenza(data.deadlines)
  const nextAppointment = data.appointments.find((app) => !app.past)
  const preventivo = data.workflow.find((item) => /preventiv/i.test(item.label))
  const conferimento = data.workflow.find((item) => /conferiment|incaric/i.test(item.label))
  const communicationIds = data.notificationCommunicationIds && new Set(data.notificationCommunicationIds)
  const notificationCommunicationDocuments = communicationIds
    ? data.documents.filter((doc) => communicationIds.has(doc.id))
    : unaVoltaPerContenuto(data.documents.filter(isNotificationCommunicationDocument))
  const comunicazioniRows = data.deposits.filter((dep) => !isCancelleriaCommunication(dep))
  const cancelleriaRows = data.deposits.filter(isCancelleriaCommunication)
  const communicationTotal = notificationCommunicationDocuments.length + comunicazioniRows.length + cancelleriaRows.length + data.cancelleriaMessages.length
  const displayedCommunicationTotal = lazyStatus.depositi === 'loaded' && lazyStatus.documenti === 'loaded'
    ? communicationTotal
    : data.quickCounts.comunicazioni ?? communicationTotal
  const shouldAutoOpenCommunications =
    activeHashSection === 'cancelleria'
    || activeHashSection === 'comunicazioni-notifica'
    || activeHashSection === 'relata-notifica'
  const auditNavigation = lazyStatus.audit === 'loaded'
    ? { value: String(data.auditTrail.summary.total), label: data.auditTrail.summary.total ? `${data.auditTrail.summary.total} ${data.auditTrail.summary.total === 1 ? 'evidenza audit registrata' : 'evidenze audit registrate'}` : 'Nessuna evidenza audit registrata' }
    : lazyStatus.audit === 'loading'
      ? { value: '…', label: 'Caricamento registro audit' }
      : lazyStatus.audit === 'error'
        ? { value: '!', label: 'Registro audit da ricaricare' }
        : { value: '—', label: 'Audit del fascicolo' }
  const loadLazySection = (section: FascicoloDetailSection) => {
    const pending = lazyPendingSections.current
    const valida = () => lazyPendingSections.current === pending && refreshWorkspaceId.current === id
    if (pending.has(section) || lazyLoadedSections.current.has(section)) return
    pending.add(section)
    setLazyStatus((current) => ({ ...current, [section]: 'loading' }))
    getFascicoloDetailSection(id, section)
      .then((payload) => {
        if (!valida()) return
        setData((current) => ({
          ...current,
          quickCounts: { ...current.quickCounts, ...payload.quickCounts },
          notificationCommunicationIds: payload.notificationCommunicationIds ?? current.notificationCommunicationIds,
          documents: section === 'documenti' || (section === 'depositi' && payload.documents.length) ? payload.documents : current.documents,
          activities: section === 'attivita' ? payload.activities : current.activities,
          technicalEvents: section === 'attivita' ? payload.technicalEvents : current.technicalEvents,
          requests: section === 'attivita' ? payload.requests : current.requests,
          deadlines: section === 'scadenze' ? payload.deadlines : current.deadlines,
          appointments: section === 'scadenze' ? payload.appointments : current.appointments,
          documentPresidio: section === 'scadenze' ? payload.documentPresidio : current.documentPresidio,
          operationalPresidio: section === 'scadenze' || section === 'depositi' || section === 'relata' ? payload.operationalPresidio : current.operationalPresidio,
          deposits: section === 'depositi' ? payload.deposits : current.deposits,
          cancelleriaMessages: section === 'depositi' ? payload.cancelleriaMessages : current.cancelleriaMessages,
          depositCatalog: section === 'depositi' || section === 'regia' ? payload.depositCatalog : current.depositCatalog,
          regia: section === 'regia' ? payload.regia : current.regia,
          notificationRelata: section === 'relata' ? payload.notificationRelata : current.notificationRelata,
          auditTrail: section === 'audit' ? payload.auditTrail : current.auditTrail,
          lexIndexing: section === 'lex' ? payload.lexIndexing : current.lexIndexing,
        }))
        lazyLoadedSections.current.add(section)
        // Letta dopo la revisione confermata del dettaglio: è almeno altrettanto aggiornata.
        if (confirmedDetailView.current.revisions && !confirmedDetailView.current.sections.includes(section)) {
          confirmedDetailView.current = { ...confirmedDetailView.current, sections: [...confirmedDetailView.current.sections, section] }
        }
        setLazyStatus((current) => ({
          ...current,
          [section]: 'loaded',
        }))
      })
      .catch((err) => {
        if (!valida()) return
        setLazyStatus((current) => ({ ...current, [section]: 'error' }))
        setToast({ tone: 'danger', message: err instanceof Error ? err.message : 'Caricamento sezione non riuscito.' })
      }).finally(() => pending.delete(section))
  }
  const openDocumentFlow = (mode: DocumentFlowMode) => {
    setContextMenu(null)
    setDocumentFlowMode(mode)
    if (lazyStatus.documenti === 'idle') loadLazySection('documenti')
  }
  useEffect(() => {
    if (typeof window === 'undefined') return
    const params = new URLSearchParams(window.location.search)
    const requested = params.get('selezione_documenti')
    if (requested !== 'deposito' && requested !== 'notifica') return

    setContextMenu(null)
    setDocumentFlowMode(requested)
    if (lazyStatus.documenti === 'idle') loadLazySection('documenti')

    params.delete('selezione_documenti')
    const nextQuery = params.toString()
    const nextUrl = `${window.location.pathname}${nextQuery ? `?${nextQuery}` : ''}${window.location.hash}`
    window.history.replaceState(null, '', nextUrl)
  }, [id, lazyStatus.documenti])
  const openSectionFromContext = (sectionId: string, lazySection?: FascicoloDetailSection) => {
    setContextMenu(null)
    if (lazySection) loadLazySection(lazySection)
    if (sectionId === 'ctu' || sectionId === 'mediazione') {
      // CTU e mediazione compaiono solo se il fascicolo ne ha: dal menu si mostrano e poi si apre la richiesta.
      setCtuMediazioneRichieste(true)
      window.setTimeout(() => openDetailSectionById(sectionId), 0)
      return
    }
    openDetailSectionById(sectionId)
  }
  const openOfficeDocumentsFromContext = () => {
    let foregroundGrant
    try {
      foregroundGrant = beginLocalSignerForegroundGrant()
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Attivazione Windows non disponibile.'
      setToast({ tone: 'danger', message })
      return
    }
    setContextMenu(null)
    if (lazyStatus.documenti === 'idle') loadLazySection('documenti')
    openDetailSectionById('documenti')
    setOfficeDocumentsOpenRequest((current) => ({
      requestId: (current?.requestId || 0) + 1,
      foregroundGrant,
    }))
  }
  const openContributoUnificatoFromContext = () => {
    setContextMenu(null)
    setContributoModalOpen(true)
  }
  const openEconomicControlFromContext = () => {
    setContextMenu(null)
    setEconomicControlOpen(true)
  }
  const rememberContributoUnificato = (memory: ContributoUnificatoMemory, message?: string) => {
    setContributoMemory(memory)
    if (message) setToast({ tone: 'success', message })
  }
  const copyContributionMemory = (memory: ContributoUnificatoMemory) => {
    void copyTextForUser(memory.copyText)
      .then(() => setToast({ tone: 'success', message: 'Calcolo contributo copiato negli appunti.' }))
      .catch(() => setToast({ tone: 'danger', message: 'Il browser ha bloccato la copia negli appunti.' }))
  }
  const openFascicoloContextMenu = (event: MouseEvent<HTMLElement>) => {
    if (shouldUseNativeContextMenu(event.target)) return
    event.preventDefault()
    setContextMenu(clampFascicoloContextMenuPosition(event.clientX, event.clientY))
  }
  useEffect(() => {
    if (!contextMenu) return undefined
    const close = () => setContextMenu(null)
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    const onScroll = (event: Event) => {
      if (event.target instanceof Element && event.target.closest('.iu-fas-context-menu')) return
      close()
    }
    window.addEventListener('click', close)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('keydown', onKeyDown)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('resize', close)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [contextMenu])
  useEffect(() => {
    const currentId = f.id || id
    setContributoMemory(readContributionMemory(currentId))
  }, [f.id, id])
  // Il dettaglio porta già gli impegni dell'agenda compatta. Il pannello
  // completo richiede separatamente il presidio documentale e i suoi riscontri.
  useEffect(() => {
    if (!id || loading || data.notFound || data.agendaLoaded || data.fascicolo.id !== id) return
    loadLazySection('scadenze')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, loading, data.notFound, data.agendaLoaded, data.fascicolo.id])
  useEffect(() => {
    if (loading) return undefined
    const openHashSection = () => {
      const sectionId = currentDetailHashSectionId()
      if (!sectionId) return
      setActiveHashSection(sectionId)
      const lazySection = lazySectionForDetailHash(sectionId)
      if (lazySection) loadLazySection(lazySection)
      // «Controlli» punta a un'ancora dentro il pannello dei controlli del Registro, che disegna il contenuto
      // solo da aperto: si aprono sezione e pannello e si attende l'ancora prima di scorrere (verifica visiva 02/11/2026).
      const parentSection = sectionId === 'conformita' || sectionId === 'presidio-conformita' ? 'controlli-fascicolo' : sectionId === 'avanzamento' ? 'attivita' : ''
      if (parentSection && !document.getElementById(sectionId)) {
        apriContenitoriDi(document.getElementById(parentSection))
        let attempts = 0
        const waitAnchor = () => {
          if (document.getElementById(sectionId) || attempts >= 40) { openDetailSectionById(sectionId); return }
          attempts += 1
          window.setTimeout(waitAnchor, 250)
        }
        window.setTimeout(waitAnchor, 80)
        return
      }
      window.setTimeout(() => openDetailSectionById(sectionId), 80)
    }
    openHashSection()
    window.addEventListener('hashchange', openHashSection)
    return () => window.removeEventListener('hashchange', openHashSection)
  }, [loading, data.fascicolo.id])
  const refreshDetail = (message?: string) => {
    if (message) setToast({ tone: 'success', message })
    requestedDetailRefresh.current = true
    scheduleDetailRefresh()
  }
  const detailRefreshDomains = ['clienti', 'soggetti', 'fascicoli', 'agenda', 'scadenze', 'comunicazioni', 'fatturazione', 'incassi', 'preventivi', 'timesheet'] as const
  const scheduleDetailRefresh = useOperationalRefresh([...detailRefreshDomains], async ({ live, revisions, revisionContext }) => {
    const initial = initialDetailRequest.current
    if (live && initial?.id === id) {
      // La lettura iniziale può già coprire la revisione notificata.
      await initial.settled.catch(() => undefined)
      if (refreshWorkspaceId.current !== id) return
    }
    // Only sections already used by this workspace; retain the open windows,
    // editor drafts, scroll and unloaded sections. No include=all background scan.
    const required = [...requestedRefreshSections.current]
    const detailRequested = requestedDetailRefresh.current
    requestedRefreshSections.current.clear()
    requestedDetailRefresh.current = false
    const include = [...new Set([
      ...(live || detailRequested ? (Object.entries(lazyStatus) as [FascicoloDetailSection, LazySectionStatus][])
        .filter(([, state]) => state === 'loaded').map(([section]) => section) : []),
      ...required,
    ])]
    if (live && !detailRequested && !required.length
      && include.every(section => confirmedDetailView.current.sections.includes(section))
      && coversRevisionProof(confirmedDetailView.current.revisions, revisions, [...detailRefreshDomains], confirmedDetailView.current.context, revisionContext)) return
    let payload: FascicoloDetailData
    try {
      payload = await getFascicoloDetail(id, { ...(include.length ? { include } : {}), confirmRevision: true })
      if (refreshWorkspaceId.current !== id) return
      if (payload.readFailed) throw new Error('Alcuni dati del fascicolo non sono stati letti. Riprova aggiornamento.')
      if (payload.fascicolo.id !== id) throw new Error('Aggiornamento live del fascicolo non riuscito.')
    } catch (error) {
      if (refreshWorkspaceId.current !== id) return
      required.forEach(section => requestedRefreshSections.current.add(section))
      if (detailRequested) requestedDetailRefresh.current = true
      setToast({ tone: 'danger', message: error instanceof Error ? error.message : 'Aggiornamento live del fascicolo non riuscito.' })
      throw error
    }
    setData(current => ({ ...payload,
      notificationCommunicationIds: payload.notificationCommunicationIds ?? current.notificationCommunicationIds,
      documents: include.includes('documenti') ? payload.documents : current.documents,
      activities: include.includes('attivita') ? payload.activities : current.activities,
      technicalEvents: include.includes('attivita') ? payload.technicalEvents : current.technicalEvents,
      requests: include.includes('attivita') ? payload.requests : current.requests,
      deadlines: include.includes('scadenze') ? payload.deadlines : current.deadlines,
      appointments: include.includes('scadenze') ? payload.appointments : current.appointments,
      deposits: include.includes('depositi') ? payload.deposits : current.deposits,
      depositCatalog: include.includes('depositi') || include.includes('regia') ? payload.depositCatalog : current.depositCatalog,
      regia: include.includes('regia') ? payload.regia : current.regia,
      auditTrail: include.includes('audit') ? payload.auditTrail : current.auditTrail,
      notificationRelata: include.includes('relata') ? payload.notificationRelata : current.notificationRelata,
      lexIndexing: include.includes('lex') || include.includes('documenti') ? payload.lexIndexing : current.lexIndexing,
    }))
    confirmedDetailView.current = { revisions: payload.readRevision, context: payload.readRevisionContext, sections: include }
    if (required.length) setLazyStatus(current => {
      const next = { ...current }
      required.forEach(section => { next[section] = 'loaded' })
      return next
    })
    // Un precedente errore resta visibile fino al recupero confermato della
    // stessa pratica; altri avvisi operativi non vengono rimossi dal refresh.
    setToast(current => current?.message === 'Aggiornamento live del fascicolo non riuscito.' ? null : current)
  }, { pacing: { pauseWhenHidden: true } })
  const refreshDocuments = (message?: string) => {
    if (message) setToast({ tone: 'success', message })
    requestedRefreshSections.current.add('documenti')
    requestedRefreshSections.current.add('lex')
    scheduleDetailRefresh()
  }
  const failDetail = useCallback((message: string) => setToast({ tone: 'danger', message }), [])
  const ricaricaQuadro = quadro.riprova
  const letturaPronta = useCallback((lettura: LetturaFascicolo) => {
    setToast((current) => (
      current?.tone === 'danger' && /^Lettura del fascicolo/i.test(current.message) ? null : current
    ))
    const impronta = lettura.ragionamento?.impronta || ''
    if (revisioneLettura.current.fascicoloId === id && revisioneLettura.current.impronta === impronta) return
    const primaLettura = revisioneLettura.current.fascicoloId !== id
    revisioneLettura.current = { fascicoloId: id, impronta }
    // Alla prima Lettura del fascicolo il Quadro appena ricevuto (o in arrivo) è già ricomposto dalla stessa
    // Lettura salvata: si ricarica solo se dichiarava una Lettura in preparazione o superata.
    const statoQuadro = quadroCorrente.current
    if (primaLettura && (statoQuadro.fase === 'caricamento' || (statoQuadro.fase === 'pronto'
      && !statoQuadro.dati.letturaInPreparazione && !statoQuadro.dati.letturaPrecedente && !statoQuadro.dati.quadroInAggiornamento))) return
    ricaricaQuadro()
  }, [id, ricaricaQuadro])
  const handleDetailPaymentSaved = useCallback((savedId: string, paymentSummary: FascicoloRow['paymentSummary'], message?: string) => {
    setData((current) => {
      const currentId = current.fascicolo.id || id
      if (savedId && currentId && savedId !== currentId) return current
      return {
        ...current,
        fascicolo: {
          ...current.fascicolo,
          paymentSummary,
        },
      }
    })
    setToast({ tone: 'success', message: message || 'Controllo economico aggiornato.' })
  }, [id])
  const parteDaRimuovere = bozzaParte.get('parte')
  const propostaParte = bozzaParte.get('fascicolo') === f.id && bozzaParte.get('soggetto') && bozzaParte.get('ruolo')
  const statoAttuale = statoSelezionabile(f.status)
  const statoRichiesto = bozzaGestione.get('stato')
  const bozzaGestioneValida = bozzaGestione.get('id') === f.id && bozzaGestione.get('stato_attuale') === statoAttuale
  const propostaStato = bozzaGestioneValida && (
    (statoRichiesto === 'SOSPESO' && ['APERTO', 'IN_CORSO'].includes(statoAttuale))
    || (statoRichiesto === 'IN_CORSO' && statoAttuale === 'SOSPESO')
  ) ? statoRichiesto : null
  const esitoProposto = bozzaGestioneValida && statoAttuale !== 'ARCHIVIATO' ? bozzaGestione.get('esito_finale') : null
  const propostaDefinizione = esitoProposto && esitoProposto.length <= 500 ? {
    esito: esitoProposto,
    motivo: (bozzaGestione.get('motivo') || '').slice(0, 500),
    note: (bozzaGestione.get('note') || '').slice(0, 500),
  } : null
  const mostraCtu = ctuMediazioneRichieste || presenzaCtuMediazione.ctu || activeHashSection === 'ctu'
  const mostraMediazione = ctuMediazioneRichieste || presenzaCtuMediazione.mediazione || activeHashSection === 'mediazione'
  const regiaLetta = lazyStatus.regia === 'loaded' && data.regia.page_state !== 'lazy_non_caricata'
  const ricevuteCancelleria = data.regia.courtDepositReceipts
  const fasePresidio = regiaLetta ? data.regia.header.depositPhase : data.depositPhaseSummary
  const faseDeposito = fasePresidio ? recordText(fasePresidio, 'codice') : ''
  const depositoAttivo = faseDeposito === 'preparazione' || faseDeposito === 'in_corso'
  const depositoSezione = !regiaLetta && !depositoAttivo
    ? { apri: activeHashSection === 'sezione-deposito', evidenza: false, avviso: lazyStatus.regia === 'error' ? 'Verifica del deposito non riuscita: apri la sezione per riprovare' : lazyStatus.regia === 'loading' ? 'Verifica del deposito in corso…' : 'Apri la sezione per consultare lo stato del deposito' }
    : faseDeposito === 'preparazione'
      ? { apri: true, evidenza: true, avviso: 'Deposito da preparare: checklist, documenti richiesti e busta' }
      : faseDeposito === 'in_corso'
        ? { apri: true, evidenza: false, avviso: regiaLetta ? recordText(fasePresidio, 'motivo') || 'Deposito in corso' : 'Deposito registrato · verifica delle ricevute in corso' }
        : { apri: activeHashSection === 'sezione-deposito', evidenza: false, avviso: ricevuteCancelleria.items.length ? 'Accettazioni della cancelleria disponibili' : data.regia.page_state === 'profilo_da_confermare' ? 'Nessun deposito da preparare · profilo della procedura da confermare' : 'Nessun deposito da preparare' }
  const statoQuadro = quadro.lettura.fase === 'pronto' ? quadro.lettura.dati.stato : null
  // Controparte, difensore e valore come li legge il modello della causa negli atti (una sola verità con il quadro).
  const testataAtti = quadro.lettura.fase === 'pronto' ? quadro.lettura.dati.testata : undefined
  const statoTestata: { etichetta: string; tono: FascicoloRow['tone']; dettaglio: string } = statoQuadro?.etichetta
    ? { etichetta: statoQuadro.etichetta, tono: statoPraticaTono(statoQuadro.codice, f.tone), dettaglio: statoQuadro.dettaglio }
    : { etichetta: f.status === 'definito' && f.archiveReady ? 'Definito, da archiviare' : formatFascicoloStatus(f.status), tono: f.tone, dettaglio: '' }
  const sezioneCounts: Record<string, number> = {
    'sezione-pratica': data.parties.length + (data.client ? 1 : 0),
    'sezione-andamento': data.quickCounts.attivita || 0,
    'sezione-termini': data.quickCounts.udienze_scadenze || 0,
    'sezione-documenti': data.quickCounts.documenti || 0,
    'sezione-comunicazioni': displayedCommunicationTotal,
    'sezione-deposito': faseDeposito === 'preparazione' || faseDeposito === 'in_corso' ? data.regia.checklist.length + data.regia.documentSlots.length : 0,
  }
  const openSection = (sectionId: string, lazySection?: FascicoloDetailSection) => (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault()
    if (lazySection) loadLazySection(lazySection)
    openDetailSectionById(sectionId)
  }
  const quadroFascicolo = (
    <QuadroFascicolo fascicoloId={f.id || id} lettura={quadro.lettura} onRiprova={quadro.riprova} onApriSezione={(sezione) => {
      const destinazione = sezione === 'sezione-andamento' ? 'lettura-fascicolo' : sezione === 'sezione-economia' ? 'conto-economico' : sezione
      // Il Quadro può essere visibile prima che siano montate le sezioni del fascicolo.
      setActiveHashSection(destinazione)
      openDetailSectionById(destinazione)
    }}/>
  )
  if (loading && data.fascicolo.id !== id) return (
    <main className="iu-content iu-fascicoli-page iu-fascicolo-detail-page">
      {quadro.lettura.fase === 'pronto' ? quadroFascicolo : null}
      <LoadingState title="Caricamento fascicolo" message="Caricamento delle sezioni del fascicolo."/>
    </main>
  )
  if (!loading && data.notFound) return <main className="iu-content iu-fascicoli-page"><EmptyState icon={<FolderOpen size={34}/>} title={data.requestError ? 'Dati fascicolo non caricati' : 'Fascicolo non trovato'} action={<Button href="/fascicoli">Torna ai fascicoli</Button>}>{data.requestError || 'Il fascicolo non è disponibile o non hai i permessi per aprirlo.'}</EmptyState></main>
  return (
    <main id="fascicolo-top" className="iu-content iu-fascicoli-page iu-fascicolo-detail-page" onContextMenu={openFascicoloContextMenu}>
      <section className="iu-fas-hero iu-fas-detail-hero">
        <div><span className="iu-fas-eyebrow"><FolderOpen size={16}/> Fascicolo</span><h1>{f.title}</h1><p><Badge tone="neutral">{formatFascicoloType(f.type)}</Badge><span>{f.object || f.subtitle}</span></p></div>
        <div className="iu-fas-hero__actions"><Button href="/fascicoli"><ArrowLeft size={15}/> Fascicoli</Button><a className="iu-button iu-button--secondary iu-fas-tools-shortcut" href={`/strumenti-legali/?id_fascicolo=${encodeURIComponent(f.id || id)}`} aria-label="Strumenti Forensi del fascicolo" title="Strumenti Forensi del fascicolo"><Calculator size={18}/></a><a className="iu-button iu-button--secondary iu-fas-tools-shortcut" href={`/email/?id_fascicolo=${encodeURIComponent(f.id || id)}&cartella=TUTTE`} aria-label="PEC del fascicolo" title="PEC del fascicolo: ricevute, inviate e cestino"><Mail size={18}/></a><FascicoloNormativaButton fascicoloId={f.id || id}/>{f.type === 'penale' ? <a className="iu-button iu-button--primary" href="#penale-pdp" onClick={(event) => { setPenaleVisited(true); openSection('penale-pdp')(event) }}><Send size={15}/> Deposito penale (PDP)</a> : f.type === 'amministrativo' ? <a className="iu-button iu-button--primary" href="#pat-formweb" onClick={(event) => { setPatVisited(true); openSection('pat-formweb')(event) }}><Send size={15}/> Deposito amministrativo (PAT)</a> : f.type === 'tributario' ? <a className="iu-button iu-button--primary" href="#ptt-sigit" onClick={(event) => { setPttVisited(true); openSection('ptt-sigit')(event) }}><Send size={15}/> Deposito tributario (PTT)</a> : <button className="iu-button iu-button--primary" type="button" onClick={() => openDocumentFlow('deposito')}><Send size={15}/> Deposito telematico</button>}<RecordOverlayButton icon={<UserRound size={15}/>} label="Cliente" title="Visualizza cliente nel fascicolo" onClick={() => setEmbeddedRecord({ kind: 'cliente', title: data.client?.name || f.client || 'Cliente', href: clientRecordHref })}/><RecordOverlayButton icon={<UsersRound size={15}/>} label="Soggetti" title="Visualizza soggetti e parti nel fascicolo" onClick={() => setEmbeddedRecord({ kind: 'soggetti', title: 'Soggetti e parti', href: partiesRecordHref })}/><Button href={f.editHref}><Edit3 size={15}/> Modifica</Button><button className="iu-button iu-button--secondary" type="button" title="Prepara una notifica legale per questa pratica" onClick={() => openDocumentFlow('notifica')}><Bell size={15}/> Notifica</button><Button href={`${operationalHref}/copertina`}><FileText size={15}/> Copertina (PDF)</Button><Button href={exportPdfHref} disabled={!exportPdfHref} title={!exportPdfHref ? 'PDF fascicolo non disponibile' : undefined}><FileDown size={15}/> PDF</Button><PagoPaActionButton onClick={openPagoPaModal}/></div>
      </section>
      <TestataFascicolo rg={f.rg || f.ref} ufficio={f.court} rito={f.procedureType} giudice={f.judge} cliente={data.client?.name || f.client} controparte={testataAtti?.controparte || f.counterparty} difensoreControparte={testataAtti?.difensoreControparte} fonteControparte={testataAtti?.fonteControparte} valoreDagliAtti={testataAtti?.valore} fonteValore={testataAtti?.fonteValore} valore={Number(f.caseValue) || 0} stato={statoTestata.etichetta} statoTono={statoTestata.tono} statoDettaglio={statoTestata.dettaglio}/>
      {toast ? <section className={`iu-fas-toast iu-fas-toast--${toast.tone}`}><span>{toast.message}</span><button type="button" onClick={() => setToast(null)}>Chiudi</button></section> : null}
      {quadroFascicolo}
      <ControlloCatena fascicoloId={f.id || id} aggiornamento={quadro.lettura.fase === 'pronto' ? quadro.lettura.dati.generatoIl : quadro.lettura.fase}/>
      <nav className="iu-fas-section-nav" aria-label="Sezioni del fascicolo">{SEZIONI_FASCICOLO.map((sezione) => <a key={sezione.id} href={`#${sezione.id}`} onClick={openSection(sezione.id)} title={`${sezione.titolo}: ${sezione.descrizione}`}>{sezione.numero}. {sezione.breve}{sezioneCounts[sezione.id] ? <b>{sezioneCounts[sezione.id]}</b> : null}</a>)}</nav>
      <section className="iu-fas-detail-grid iu-fas-detail-grid--with-guide">
        <aside className="iu-fas-guide-column" aria-label="Guida pratica facoltativa del fascicolo">
          <Suspense fallback={null}>
            <GuidaPraticaSidebar fascicoloId={f.id || id} codice={f.codiceOggettoPst} fascicoloTitle={f.title} valoreFascicolo={f.caseValue}/>
          </Suspense>
        </aside>
        <div className="iu-fas-detail-content-column">
        <div className="iu-fas-detail-main">
        <SezioneFascicolo id="sezione-pratica">
          <DetailSection id="profilo" title="Profilo fascicolo" icon={<BadgeCheck size={17}/>}><KvGrid items={data.profile}/><a className="iu-fas-inline-link" href={f.editHref}><Edit3 size={14}/> Modifica dati fascicolo</a><SourceSnapshotPanel fascicolo={f}/>{f.notes ? <div className="iu-fas-note"><strong>Note</strong><p>{f.notes}</p></div> : null}</DetailSection>
          <DetailSection id="cliente" title="Cliente" icon={<UserRound size={17}/>} count={data.client ? 1 : 0}>{data.client ? <><KvGrid items={[{ label: 'Nome', value: data.client.name, href: data.client.href }, { label: 'Codice fiscale', value: data.client.taxCode, mono: true }, { label: 'P. IVA', value: data.client.vat, mono: true }, { label: 'Email', value: data.client.email }, { label: 'PEC', value: data.client.pec }, { label: 'Telefono', value: data.client.phone }, { label: 'Indirizzo', value: data.client.address }]}/><a className="iu-fas-inline-link" href={data.client.href}><Edit3 size={14}/> Apri e modifica anagrafica cliente</a></> : <><p className="iu-empty">Cliente non collegato.</p><a className="iu-fas-inline-link" href={f.editHref}><Edit3 size={14}/> Collega un cliente al fascicolo</a></>}</DetailSection>
          <DetailSection id="soggetti" title="Soggetti e parti" icon={<UsersRound size={17}/>} count={data.parties.length} defaultOpen={activeHashSection === 'soggetti'}>
            {propostaParte ? <JsonPostForm
              action={`/fascicoli/${encodeURIComponent(f.id)}/parti/${parteDaRimuovere ? encodeURIComponent(parteDaRimuovere) + '/rimuovi' : 'aggiungi'}`}
              redirectTo={`/fascicoli/${encodeURIComponent(f.id)}#soggetti`}
            >
              <p>{bozzaParte.get('nome')} · {bozzaParte.get('etichetta')}</p>
              <input type="hidden" name="id_soggetto" value={bozzaParte.get('soggetto') || ''}/>
              <input type="hidden" name="ruolo" value={bozzaParte.get('ruolo') || ''}/>
              <input type="hidden" name="next_url" value={`/fascicoli/${encodeURIComponent(f.id)}#soggetti`}/>
              {parteDaRimuovere ? <input type="hidden" name="expected_revision" value={bozzaParte.get('revisione') || ''}/> : null}
              <button type="submit">{parteDaRimuovere ? 'Scollega soggetto' : 'Collega soggetto'}</button>
            </JsonPostForm> : null}
            <div className="iu-fas-party-list">{data.parties.map((party) => <a href={party.href} key={party.id}><strong>{party.name}</strong><span>{party.role || 'Soggetto'} · {party.taxCode || 'C.F. n.d.'}</span><small>{party.email || party.pec || party.phone}</small></a>)}{!data.parties.length && !partiLetteDaRegistrare(f.sourceSnapshot, data.parties).length ? <p className="iu-empty">Nessun soggetto collegato.</p> : null}</div><PartiLetteDalPortale nomi={partiLetteDaRegistrare(f.sourceSnapshot, data.parties)}/><a className="iu-fas-inline-link" href={`/soggetti/nuovo?id_fascicolo=${encodeURIComponent(f.id)}`}><Plus size={14}/> Nuovo soggetto</a></DetailSection>
          <DetailSection id="uffici-competenti" title="Uffici giudiziari per Comune" icon={<MapPin size={17}/>} defaultOpen={activeHashSection === 'uffici-competenti'}>
            <FascicoloUfficiCompetentiPanel fascicolo={f}/>
          </DetailSection>
          <DetailSection id="collaboratori-fascicolo" title="Collaboratori del fascicolo" icon={<UsersRound size={17}/>} defaultOpen={activeHashSection === 'collaboratori-fascicolo'} onToggle={setCollaboratoriOpen}><Suspense fallback={null}><CollaboratoriFascicoloPanel fascicoloId={f.id || id} active={collaboratoriOpen}/></Suspense></DetailSection>
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-andamento">
          <DetailSection id="lettura-fascicolo" title="Lettura del fascicolo" icon={<BookOpen size={17}/>} defaultOpen={activeHashSection === 'lettura-fascicolo'} onToggle={setLetturaOpen}>
            <LetturaFascicoloPanel active={letturaOpen} fascicoloId={f.id || id} initialLettura={data.initialLettura as LetturaFascicolo | null} onError={failDetail} onReady={letturaPronta}/>
          </DetailSection>
          <DetailSection id="attivita" title="Cronologia della pratica" icon={<ListChecks size={17}/>} count={(data.quickCounts.attivita || 0) + data.history.length} defaultOpen={activeHashSection === 'attivita' || activeHashSection === 'avanzamento'} onOpen={() => loadLazySection('attivita')}>
            <p className="iu-fas-section-intro">Attività processuali e avanzamento della pratica in un solo elenco: prima le attività, poi i cambi di stato registrati.</p>
            <JsonPostForm className="iu-fas-add-activity" action={data.actions.addActivity}><select name="tipo" defaultValue={data.options.activityTypes.some((option) => option.value === bozzaAttivita.get('tipo')) ? bozzaAttivita.get('tipo') || 'ALTRO' : 'ALTRO'}>{data.options.activityTypes.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select><CampoData name="data" defaultValue={bozzaAttivita.get('data') || undefined} required/><input name="titolo" placeholder="Titolo attività" defaultValue={bozzaAttivita.get('titolo') || undefined} required/><input name="luogo" placeholder="Luogo"/><select name="esito" defaultValue="IN_ATTESA">{data.options.activityResults.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select><input name="avvocato" placeholder="Avvocato"/><textarea name="descrizione" placeholder="Descrizione" defaultValue={bozzaAttivita.get('descrizione') || undefined}/><button type="submit"><Plus size={15}/> Aggiungi</button></JsonPostForm>
            <div className="iu-fas-activity-list">{lazyStatus.attivita === 'loading' ? <p className="iu-empty">Caricamento attività...</p> : null}{data.activities.map((activity) => <ActivityRow activity={activity} key={activity.id} onPreview={setPreviewDoc}/>)}{lazyStatus.attivita === 'loaded' && !data.activities.length ? <p className="iu-empty">Nessuna attività processuale registrata.</p> : null}{lazyStatus.attivita === 'idle' ? <p className="iu-empty">Apri la sezione per caricare la timeline processuale.</p> : null}</div>
            <section className="iu-fas-cronologia-stati" aria-labelledby="cronologia-stati-titolo">
              <span id="avanzamento" className="iu-fas-anchor-alias" aria-hidden="true"/>
              <h4 id="cronologia-stati-titolo">Avanzamento: cambi di stato della pratica</h4>
              <div className="iu-fas-timeline">{data.history.map((item) => <article key={`${item.date}-${item.description}`}><time>{item.date}</time><strong>{item.description}</strong>{item.from && item.to ? <span>{item.from} → {item.to}</span> : null}<p>{item.notes}</p></article>)}{!data.history.length ? <div className="iu-fas-empty-action"><Badge tone="neutral">Nessun evento</Badge><strong>Nessun avanzamento registrato.</strong><p>Registra l'attività o una scadenza effettiva: lo storico del fascicolo verrà aggiornato con data, autore ed esito.</p><div><a href="#attivita" onClick={openSection('attivita', 'attivita')}><ListChecks size={14}/> Registra attività processuale</a><a href="#udienze" onClick={openSection('udienze', 'scadenze')}><CalendarDays size={14}/> Registra udienza o termine</a></div></div> : null}</div>
            </section>
          </DetailSection>
          {mostraMediazione ? (
            <DetailSection id="mediazione" title="Mediazione" icon={<Gavel size={17}/>} defaultOpen={activeHashSection === 'mediazione'} onOpen={() => setMediazioneVisited(true)}>
              {mediazioneVisited ? <Suspense fallback={<LoadingState title="Caricamento mediazione" message="Preparazione della sezione richiesta in corso."/>}><MediazioneFascicolo key={f.id || id} id={f.id || id} preview={setPreviewDoc} onDocuments={refreshDocuments} procedimentoLex={mediazioneLex?.get('procedimento') || ''} nuovaLex={mediazioneLex?.get('nuova') === '1' ? mediazioneLex : null}
                incontroLex={mediazioneLex?.get('data_ora') ? mediazioneLex : null}
                documentoLex={mediazioneLex?.get('documento') ? mediazioneLex : null}
                parteLex={mediazioneLex?.get('parte') === '1' ? mediazioneLex : null}
                prorogaLex={mediazioneLex?.get('proroga') === '1' ? mediazioneLex : null}
                esitoLex={mediazioneLex?.get('esito') === '1' ? mediazioneLex : null}
                depositoLex={mediazioneLex?.get('deposito') === '1' ? mediazioneLex : null}
                apriStorico={mediazioneLex?.get('storico') === '1'}/></Suspense> : null}
            </DetailSection>
          ) : null}
          {mostraCtu ? (
            <DetailSection id="ctu" title="CTU e perizie" icon={<Gavel size={17}/>} defaultOpen={activeHashSection === 'ctu'} onToggle={setCtuVisible}><Suspense fallback={<LoadingState title="Caricamento incarichi CTU" message="Preparazione della sezione richiesta in corso."/>}><CtuSection key={f.id} fascicoloId={f.id} active={ctuVisible} propostaLex={bozzaCtu}/></Suspense></DetailSection>
          ) : null}
          {!mostraCtu || !mostraMediazione ? (
            <div className="iu-fas-sezione__azioni">
              <button type="button" onClick={() => setCtuMediazioneRichieste(true)}><Plus size={15}/> Aggiungi CTU / mediazione</button>
            </div>
          ) : null}
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-termini">
          <AgendaFascicoloCompatta fascicoloId={f.id || id} scadenze={data.deadlines} appuntamenti={data.appointments} stato={data.agendaLoaded ? 'loaded' : lazyStatus.scadenze} onTutti={openSection('udienze', 'scadenze')}/>
          <DetailSection id="udienze" title="Udienze e scadenze" icon={<CalendarDays size={17}/>} count={data.quickCounts.udienze_scadenze || 0} defaultOpen={activeHashSection === 'udienze'} onOpen={() => { loadLazySection('scadenze'); loadLazySection('documenti') }}>
            {lazyStatus.scadenze === 'loading' ? <p className="iu-empty">Caricamento udienze e scadenze...</p> : null}
            {lazyStatus.scadenze === 'idle' ? <p className="iu-empty">Apri la sezione per caricare udienze e scadenze collegate.</p> : null}
          <DocumentPresidioPanel data={data} fascicoloId={f.id} onOpenDocuments={openSection('documenti', 'documenti')} onPreview={setPreviewDoc} onDone={refreshDocuments} onError={failDetail}/>
            <AgendaFascicolo fascicoloId={f.id} scadenze={data.deadlines} appuntamenti={data.appointments} caricato={lazyStatus.scadenze === 'loaded'}/>
          </DetailSection>
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-documenti">
          <DetailSection id="documenti" title="Documenti e atti" icon={<FileText size={17}/>} count={data.quickCounts.documenti || 0} defaultOpen={activeHashSection === 'documenti'} onOpen={() => { loadLazySection('documenti'); loadLazySection('lex') }}>
            <Suspense fallback={<LoadingState title="Caricamento documenti d’ufficio" message="Preparazione degli strumenti di consultazione in corso."/>}>
              <OfficeDocumentsPanel data={data} onDone={refreshDocuments} onError={failDetail} openOfficeDocumentsRequest={officeDocumentsOpenRequest}/>
            </Suspense>
            {lazyStatus.lex === 'loaded' ? (
              <LexIndexingPanel summary={data.lexIndexing} refreshAction={data.actions.refreshLexIndex} retryAction={data.actions.retryLexIndexErrors} onDone={refreshDetail} onError={failDetail}/>
            ) : lazyStatus.documenti === 'error' || lazyStatus.lex === 'error' ? (
              <div className="iu-fas-lex__warnings" role="alert"><p>Caricamento dell’indice non riuscito. I conteggi non sono disponibili.</p><button type="button" className="iu-fas-catalog__retry" onClick={() => { loadLazySection('documenti'); loadLazySection('lex') }}><RefreshCw size={14}/> Riprova caricamento</button></div>
            ) : lazyStatus.documenti === 'loading' ? <LoadingState title="Caricamento documenti" message="Lettura dell’elenco dei documenti del fascicolo in corso."/> : null}
            <CatalogazioneDocumentalePanel
              fascicoloId={f.id || id}
              enabled={lazyStatus.documenti === 'loaded'}
              documents={data.documents}
              depositoHref={depositTelematicHref}
              notificaHref={notificationHref}
              onPreview={setPreviewDoc}
              onDone={refreshDetail}
              onError={failDetail}
            />
            <OriginaliNotificatiPanel key={f.id || id} fascicoloId={f.id || id} active={lazyStatus.documenti === 'loaded'} revision={data.documents}/>
            {/* Prima l'elenco dei documenti; caricamento, scanner e riconoscimento del testo si aprono su richiesta. */}
            <details className="iu-fas-aggiungi-documenti" open={acquisizioneAperta || Boolean(documentoOcr) || !data.quickCounts.documenti}>
              <summary><UploadCloud size={15}/> Aggiungi documenti, scanner e riconoscimento del testo</summary>
              <DocumentUploadWorkspace data={data} documentoOcr={documentoOcr} acquisizioneAperta={acquisizioneAperta} onDone={refreshDocuments} onError={failDetail}/>
            </details>
            <nav className="iu-fas-toolbar iu-fas-azioni" aria-label="Cestino documenti del fascicolo">
              <Button href={`/documenti?scope=cestino&fascicolo=${encodeURIComponent(f.id || id)}`}><Trash2 size={15}/> Cestino del fascicolo</Button>
            </nav>
          </DetailSection>
          <DetailSection id="editor-fascicolo" title="Editor e redazione" icon={<Edit3 size={17}/>} defaultOpen={activeHashSection === 'editor-fascicolo'} onOpen={() => setEditorVisited(true)}>
            <nav className="iu-fas-toolbar iu-fas-azioni" aria-label="Scrittura nel fascicolo">
              <Button href={`/editor-professionale?fascicolo=${encodeURIComponent(f.id || id)}`}><Edit3 size={15}/> Modifica documenti e versioni</Button>
              <Button href="#documenti"><BookOpen size={15}/> Consulta le fonti</Button>
              {f.clientId ? <Button href={`/clienti/${encodeURIComponent(f.clientId)}/modifica?id_fascicolo=${encodeURIComponent(f.id || id)}`}><UserRound size={15}/> Anagrafica da documento</Button> : null}
            </nav>
            {editorVisited ? <Suspense fallback={<LoadingState title="Caricamento redazione" message="Preparazione dell’editor del fascicolo in corso."/>}>
              <FascicoloRedazioneWizard initialMatter={{ id: f.id || id, numero: f.ref, titolo: f.title, clienteId: f.clientId }}/>
            </Suspense> : null}
          </DetailSection>
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-comunicazioni">
          <DetailSection id="comunicazioni-notifica" title="Comunicazioni, PEC e notifica" icon={<Mail size={17}/>} count={displayedCommunicationTotal} defaultOpen={shouldAutoOpenCommunications} onOpen={() => { loadLazySection('depositi'); loadLazySection('documenti'); loadLazySection('relata') }}>
            <span id="cancelleria" className="iu-fas-anchor-alias" aria-hidden="true"/>
            <span id="relata-notifica" className="iu-fas-anchor-alias" aria-hidden="true"/>
            {lazyStatus.relata === 'loaded' ? <NotificationRelataMonitor data={data}/> : lazyStatus.relata === 'error' ? (
              <div role="alert">
                <p>Lo stato della notifica non è disponibile.</p>
                <button type="button" className="iu-fas-catalog__retry" onClick={() => loadLazySection('relata')}>Riprova</button>
              </div>
            ) : <p className="iu-empty" role="status">Apertura del presidio notifica…</p>}
            <div className="iu-fas-comm-dep-grid">
              <div className="iu-fas-comm-column">
                <Panel title="Comunicazioni" icon={<Mail size={17}/>} count={notificationCommunicationDocuments.length + comunicazioniRows.length + data.cancelleriaMessages.length}>
                  <div className="iu-fas-comm-list">
                    {lazyStatus.depositi === 'loading' || lazyStatus.documenti === 'loading' ? <p className="iu-empty">Caricamento comunicazioni...</p> : null}
                    {notificationCommunicationDocuments.map((doc) => (
                      <article className="iu-fas-comm-row" key={`notifica-prova-${doc.id}`}>
                        <Badge tone="info">{notificationProofLabel(doc)}</Badge>
                        <strong>{doc.name}</strong>
                        <span>{[doc.portalDate || doc.documentDate || doc.uploadedAt, doc.source, doc.size].filter(Boolean).join(' - ')}</span>
                        <small>{notificationCommunicationDetail(doc, data.notificationRelata.status === 'riscontri_storici')}</small>
                        {doc.actions.preview ? <a className="iu-fas-inline-link" href={doc.actions.preview} onClick={(event) => { event.preventDefault(); setPreviewDoc({ name: doc.name, url: doc.actions.preview, downloadUrl: doc.actions.download }) }}><Eye size={14}/> Visualizza</a> : null}
                      </article>
                    ))}
                    {data.cancelleriaMessages.map((pec) => (
                      <article className="iu-fas-comm-row" key={`pec-canc-${pec.id}`}>
                        <Badge tone="info">PEC di cancelleria</Badge>
                        <strong>{fraseDelRegistro(pec.subject) || 'Comunicazione di cancelleria'}</strong>
                        <span>{[pec.date, pec.sender].filter(Boolean).join(' - ')}</span>
                        {pec.text ? <TestoMessaggioPec corpo={pec.text}/> : pec.description ? <small>{pec.description}</small> : null}
                      </article>
                    ))}
                    {comunicazioniRows.map((dep) => (
                      <article className="iu-fas-comm-row" key={`comm-${dep.id}`}>
                        <Badge tone={dep.tone}>{depositStatusLabel(dep.status)}</Badge>
                        <strong>{dep.message || dep.pec || dep.actType || 'Comunicazione PEC'}</strong>
                        <span>{depositMetaLine(dep)}</span>
                        {dep.actType ? <small>{dep.actType}</small> : null}
                        <DepositStateSummary dep={dep}/>
                        <DepositReceiptSteps dep={dep}/>
                        <DepositReceiptActions dep={dep} onDone={refreshDetail} onError={failDetail}/>
                      </article>
                    ))}
                    {lazyStatus.depositi === 'loaded' && lazyStatus.documenti === 'loaded' && !notificationCommunicationDocuments.length && !comunicazioniRows.length && !data.cancelleriaMessages.length ? <p className="iu-empty">Nessuna comunicazione PEC collegata al fascicolo.</p> : null}
                    {lazyStatus.depositi === 'idle' && lazyStatus.documenti === 'idle' ? <p className="iu-empty">Apri la sezione per caricare comunicazioni PEC e prove notifica del fascicolo.</p> : null}
                  </div>
                </Panel>
              </div>
              <div className="iu-fas-deposit-column">
                <Panel title="Cancelleria" icon={<Mail size={17}/>} count={cancelleriaRows.length}>
                  <p className="iu-fas-sync-note">
                    <RefreshCw size={14}/>
                    La casella PEC viene sincronizzata automaticamente: le nuove ricevute aggiornano stato deposito e fascicolo.
                  </p>
                  <div className="iu-fas-comm-list">
                    {lazyStatus.depositi === 'loading' ? <p className="iu-empty">Caricamento cancelleria...</p> : null}
                    {cancelleriaRows.map((dep) => (
                      <article className="iu-fas-comm-row" key={`canc-${dep.id}`}>
                        <Badge tone={dep.tone}>{depositStatusLabel(dep.status)}</Badge>
                        <strong>{dep.mainFile || dep.message || dep.actType || 'PEC di accettazione deposito'}</strong>
                        <span>{depositMetaLine(dep)}</span>
                        {dep.actType ? <small>{dep.actType}</small> : null}
                        <DepositStateSummary dep={dep}/>
                        <DepositReceiptSteps dep={dep}/>
                        <DepositReceiptActions dep={dep} onDone={refreshDetail} onError={failDetail}/>
                      </article>
                    ))}
                    {lazyStatus.depositi === 'loaded' && !cancelleriaRows.length ? <p className="iu-empty">Nessuna PEC di accettazione o esito collegata.</p> : null}
                    {lazyStatus.depositi === 'idle' ? <p className="iu-empty">Apri la sezione per caricare le PEC di accettazione del deposito.</p> : null}
                  </div>
                </Panel>
              </div>
            </div>
          </DetailSection>
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-economia">
          <DetailSection id="conto-economico" title="Conto economico" icon={<Calculator size={17}/>} defaultOpen={activeHashSection === 'conto-economico'} onToggle={setContoOpen}>
            <ContoEconomicoPanel active={contoOpen} fascicoloId={f.id || id} onReady={ricaricaQuadro}/>
          </DetailSection>
          <PresidioEconomicoSection
            data={data}
            onOpen={() => loadLazySection('regia')}
            onOpenEconomicControl={() => setEconomicControlOpen(true)}
            onCalculateContribution={() => setContributoModalOpen(true)}
            defaultOpen={activeHashSection === 'presidio-economico' || activeHashSection === 'economia' || activeHashSection === 'workflow' || activeHashSection === 'sentenze-economiche'}
            loading={lazyStatus.regia === 'loading'}
          />
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-deposito" onOpen={() => loadLazySection('regia')} apriQuando={depositoSezione.apri} evidenza={depositoSezione.evidenza} avviso={depositoSezione.avviso}>
          <EsitoDepositoLex key={f.id || id} fascicoloId={f.id || id} onSaved={refreshDetail}/>
          <RegiaOperativaSection
            data={data}
            onDone={refreshDetail}
            onError={failDetail}
            onOpen={() => loadLazySection('regia')}
            defaultOpen={activeHashSection === 'presidio-fascicolo' || activeHashSection === 'cabina-regia' || activeHashSection === 'regia-operativa'}
            loading={lazyStatus.regia === 'loading'}
          />
          {ricevuteCancelleria.items.length || ricevuteCancelleria.error ? (
            <DetailSection id="ricevute-cancelleria-depositi" title="Accettazioni della cancelleria" icon={<Mail size={17}/>} count={ricevuteCancelleria.items.length} defaultOpen={activeHashSection === 'sezione-deposito'}>
              {ricevuteCancelleria.error ? <p className="iu-empty">{ricevuteCancelleria.error}</p> : null}
              <div className="iu-fas-side-cards">
                {ricevuteCancelleria.items.map((ricevuta) => (
                  <a href={ricevuta.href} key={ricevuta.id}>
                    <strong>{ricevuta.title}</strong>
                    <span>{formatDateTimeIt(ricevuta.date, 'Data della ricevuta da verificare')}{ricevuta.idBusta ? ` · IdBusta ${ricevuta.idBusta}` : ''}</span>
                    <span>Apri PEC di accettazione</span>
                  </a>
                ))}
              </div>
            </DetailSection>
          ) : null}
          {f.type === 'penale' ? (
            <DetailSection id="penale-pdp" title="Deposito penale (PDP)" icon={<Send size={17}/>} defaultOpen={activeHashSection === 'penale-pdp'} onOpen={() => setPenaleVisited(true)}>
              {penaleVisited ? <Suspense fallback={<LoadingState title="Caricamento deposito penale" message="Preparazione della sezione richiesta in corso."/>}><PenalePdpSezione propostaAccesso={propostaAccessoPdp} key={f.id || id} fascicoloId={f.id || id} onDocumenti={() => refreshDocuments()}/></Suspense> : null}
            </DetailSection>
          ) : null}
          {f.type === 'amministrativo' ? (
            <DetailSection id="pat-formweb" title="Deposito amministrativo (PAT)" icon={<Send size={17}/>} defaultOpen={activeHashSection === 'pat-formweb'} onOpen={() => setPatVisited(true)}>
              {patVisited ? <Suspense fallback={<LoadingState title="Caricamento deposito amministrativo" message="Preparazione della sezione richiesta in corso."/>}><PatFormwebSezione key={f.id || id} fascicoloId={f.id || id} onDocumenti={() => refreshDocuments()} onPreview={setPreviewDoc}/></Suspense> : null}
            </DetailSection>
          ) : null}
          {f.type === 'tributario' ? (
            <DetailSection id="ptt-sigit" title="Deposito tributario (PTT)" icon={<Send size={17}/>} defaultOpen={activeHashSection === 'ptt-sigit'} onOpen={() => setPttVisited(true)}>
              {pttVisited ? <Suspense fallback={<LoadingState title="Caricamento deposito tributario" message="Preparazione della sezione richiesta in corso."/>}><PttSezione key={f.id || id} fascicoloId={f.id || id} schedaIniziale={schedaPttIniziale} onDocumenti={() => refreshDocuments()}/></Suspense> : null}
            </DetailSection>
          ) : null}
          <DetailSection id="telematico" title="Servizi telematici" icon={<Send size={17}/>} count={data.telematic.length}><RegistroSyncButton fascicoloId={f.id} lastSyncAt={f.lastSyncAt}/><RegistroCancelleriaPanel fascicoloId={f.id}/><RegistroRgSearch fascicoloId={f.id}/><div className="iu-fas-side-cards">{data.telematic.map((item) => <a href={item.href} key={item.label}><Badge tone={item.tone}>{item.label}</Badge><strong>{item.value}</strong><span>{item.note}</span></a>)}</div></DetailSection>
        </SezioneFascicolo>
        <SezioneFascicolo id="sezione-registro" apriQuando={false} avviso={`${auditNavigation.label} · eventi tecnici, conservazione, gestione e controlli`}>
          <ControlliFascicoloSection data={data} returnHref={detailReturnHref} defaultOpen={activeHashSection === 'controlli-fascicolo' || activeHashSection === 'conformita' || activeHashSection === 'presidio-conformita'}/>
          <AuditTrailSection audit={data.auditTrail} bundleHref={data.actions.auditBundle} onOpen={() => loadLazySection('audit')} onOpenDocuments={openSection('documenti', 'documenti')} onPreview={setPreviewDoc} loading={lazyStatus.audit === 'loading'} loadState={lazyStatus.audit} defaultOpen={activeHashSection === 'audit'}/>
          <DetailSection id="eventi-tecnici" title="Eventi tecnici e acquisizioni" icon={<RefreshCw size={17}/>} count={data.quickCounts.eventi_tecnici || 0} defaultOpen={activeHashSection === 'eventi-tecnici'} onOpen={() => loadLazySection('attivita')}>
            <p className="iu-fas-section-intro">Registrazioni delle acquisizioni disponibili nel fascicolo, separate dalle attività processuali. Ogni voce indica cosa è stato effettivamente acquisito.</p>
            <div className="iu-fas-activity-list">{lazyStatus.attivita === 'loading' ? <p className="iu-empty">Caricamento eventi tecnici...</p> : null}{data.technicalEvents.map((activity) => <ActivityRow activity={activity} key={`technical-${activity.id}`} onPreview={setPreviewDoc}/>)}{lazyStatus.attivita === 'loaded' && !data.technicalEvents.length ? <p className="iu-empty">Non è disponibile una registrazione dell'acquisizione. Questo non significa che il fascicolo sia privo di documenti: puoi consultarli in Documenti e atti.</p> : null}{lazyStatus.attivita === 'idle' ? <p className="iu-empty">Apri la sezione per leggere le acquisizioni registrate.</p> : null}</div>
          </DetailSection>
          <DetailSection id="conservazione" title="Conservazione a norma" icon={<Archive size={17}/>} defaultOpen={activeHashSection === 'conservazione'}><Suspense fallback={<p className="iu-empty">Caricamento…</p>}><ConservazionePanel fascicoloId={f.id}/></Suspense></DetailSection>
          <DetailSection id="gestione" title="Gestione fascicolo" icon={<Gauge size={17}/>} defaultOpen={activeHashSection === 'gestione'}>
            <JsonPostForm className="iu-fas-side-form" action={data.actions.changeState}><label><span>Cambia stato</span><select name="stato" key={f.id + (propostaStato || statoAttuale)} defaultValue={propostaStato || statoAttuale}>{data.options.states.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select></label><input name="avvocato" placeholder="Avvocato"/><textarea name="note" placeholder="Note cambio stato"/><button type="submit"><RefreshCw size={15}/> Aggiorna stato</button></JsonPostForm>
            <div className="iu-fas-action-stack"><JsonPostForm action={data.actions.define} key={f.id + (propostaDefinizione?.esito || '')}><input name="esito_finale" placeholder="Esito finale" defaultValue={propostaDefinizione?.esito}/><input name="motivo" placeholder="Motivo" defaultValue={propostaDefinizione?.motivo}/><input name="avvocato" placeholder="Avvocato"/><textarea name="note" placeholder="Note definizione" defaultValue={propostaDefinizione?.note}/><button type="submit"><CheckCircle2 size={15}/> Definisci</button></JsonPostForm><PostAction action={data.actions.archive} tone="primary" confirm="Archiviare il fascicolo?" confirmTitle="Archivia fascicolo"><Archive size={15}/> Archivia con ZIP</PostAction><PostAction action={data.actions.restore} tone="secondary" confirm="Ripristinare il fascicolo?" confirmTitle="Ripristina fascicolo"><RotateCcw size={15}/> Ripristina</PostAction>{exportPdfHref ? <a className="iu-fas-side-link" href={exportPdfHref}><FileDown size={15}/> PDF fascicolo</a> : <button className="iu-fas-side-link is-disabled" type="button" disabled title="PDF fascicolo non disponibile"><FileDown size={15}/> PDF fascicolo</button>}<PagoPaActionButton variant="side" onClick={openPagoPaModal}/>{data.actions.archiveZip ? <a className="iu-fas-side-link" href={data.actions.archiveZip}><FileArchive size={15}/> Scarica ZIP</a> : null}<PostAction action={data.actions.delete} tone="danger" confirm="Eliminare definitivamente il fascicolo?" confirmTitle="Elimina fascicolo" redirectTo="/fascicoli"><Trash2 size={15}/> Elimina</PostAction></div>
          </DetailSection>
        </SezioneFascicolo>
        </div>
        </div>
      </section>
      <FascicoloContextMenu
        position={contextMenu}
        title={f.title}
        reference={f.ref}
        fascicoloId={f.id || id}
        clientName={data.client?.name || f.client}
        editHref={f.editHref}
        compilerHref={compilerHref}
        exportPdfHref={exportPdfHref}
        archiveZipHref={data.actions.archiveZip || f.archiveZipHref}
        auditBundleHref={data.actions.auditBundle}
        onClose={() => setContextMenu(null)}
        onDeposit={() => openDocumentFlow('deposito')}
        onClient={() => {
          setContextMenu(null)
          setEmbeddedRecord({ kind: 'cliente', title: 'Modifica anagrafica cliente', href: clientRecordHref })
        }}
        onParties={() => {
          setContextMenu(null)
          setEmbeddedRecord({ kind: 'soggetti', title: 'Soggetti e parti', href: partiesRecordHref })
        }}
        onOfficePortal={openOfficeDocumentsFromContext}
        onNotification={() => openDocumentFlow('notifica')}
        onContributoUnificato={openContributoUnificatoFromContext}
        onPagoPa={() => {
          setContextMenu(null)
          openPagoPaModal()
        }}
        onEconomicControl={openEconomicControlFromContext}
        onMediazione={() => {
          setMediazioneVisited(true)
          openSectionFromContext('mediazione')
        }}
        onSection={openSectionFromContext}
      />
      {documentFlowMode ? (
        <DocumentFlowSelectionModal
          mode={documentFlowMode}
          documents={data.documents}
          loading={lazyStatus.documenti === 'loading'}
          baseHref={documentFlowMode === 'deposito' ? depositTelematicHref : notificationHref}
          onPreview={(doc) => setPreviewDoc({ name: doc.name, url: doc.actions.preview, downloadUrl: doc.actions.download })}
          onClose={() => setDocumentFlowMode(null)}
        />
      ) : null}
      {contributoModalOpen ? (
        <Suspense fallback={null}>
          <ContributoUnificatoModal
            open={contributoModalOpen}
            fascicolo={f}
            clientName={data.client?.name || f.client}
            onClose={() => setContributoModalOpen(false)}
            onMemory={rememberContributoUnificato}
            onOpenPagoPa={openPagoPaModal}
          />
        </Suspense>
      ) : null}
      <PdfPreviewModal preview={previewDoc} onClose={() => setPreviewDoc(null)} overDocumentFlow={Boolean(documentFlowMode)}/>
      <EmbeddedRecordModal
        record={embeddedRecord}
        contributoMemory={contributoMemory}
        onCopyContributoMemory={copyContributionMemory}
        onClose={() => setEmbeddedRecord(null)}
      />
      <EconomicControlModal
        open={economicControlOpen}
        data={data}
        contributoMemory={contributoMemory}
        onClose={() => setEconomicControlOpen(false)}
        onPaymentSaved={handleDetailPaymentSaved}
        onError={failDetail}
        onOpenPagoPa={() => {
          setEconomicControlOpen(false)
          openPagoPaModal()
        }}
        onOpenDocuments={() => {
          setEconomicControlOpen(false)
          loadLazySection('documenti')
          openDetailSectionById('documenti')
        }}
        onCalculateContribution={() => {
          setEconomicControlOpen(false)
          setContributoModalOpen(true)
        }}
      />
      <a className="iu-fas-back-top" href="#fascicolo-top" aria-label="Torna su" title="Torna su"><ChevronUp size={18}/></a>
      <FloatingLex
        context="fascicolo-dettaglio"
        contextType="case"
        caseId={f.id || id}
        clientId={clientId}
        activeContext={{ context_type: 'case', case_id: f.id || id, client_id: clientId }}
        title="Lex AI fascicolo"
        body="Posso sintetizzare profilo, documenti, attività, scadenze, cancelleria, parti e prossime azioni del fascicolo aperto."
        primaryHref="#lex"
        primaryLabel="Apri Lex fascicolo"
        secondaryHref={quadroHref}
        secondaryLabel="Quadro fascicolo"
      />
    </main>
  )
}

function moneyFrom(data: FascicoloDetailData, id: string, fallback = '€ 0,00') {
  return data.economics.find((item) => item.id === id)?.value || fallback
}

function workflowFrom(data: FascicoloDetailData, matcher: RegExp, fallbackLabel: string) {
  return data.workflow.find((item) => matcher.test(item.label)) || { label: fallbackLabel, value: 'Non collegato', note: 'Collega la fase operativa registrata quando serve.', tone: 'neutral' as const, href: '/preventivi/' }
}

function QuadroMiniCard({ label, value, note, tone = 'neutral', href, actionLabel = 'Apri controllo' }:{label:string; value:string|number; note?:string; tone?:FascicoloRow['tone']; href?:string; actionLabel?:string}) {
  const body = <><Badge tone={tone}>{label}</Badge><strong>{value}</strong>{note ? <span>{note}</span> : null}{href && href !== '#' ? <small className="iu-fas-quadro-mini__action"><ChevronRight size={14}/>{actionLabel}</small> : null}</>
  return href && href !== '#' ? <a className="iu-fas-quadro-mini" href={href}>{body}</a> : <article className="iu-fas-quadro-mini">{body}</article>
}

function QuadroAxis({ id, title, icon, status, tone = 'primary', actionHref, actionLabel, children }:{id:string; title:string; icon:ReactNode; status:string; tone?:FascicoloRow['tone']; actionHref?:string; actionLabel?:string; children:ReactNode}) {
  return (
    <section id={id} className="iu-fas-quadro-axis">
      <header>
        <span>{icon}</span>
        <div><strong>{title}</strong><small>{status}</small></div>
        <Badge tone={tone}>{status}</Badge>
      </header>
      <div className="iu-fas-quadro-axis__body">{children}{actionHref && actionLabel ? <a className="iu-fas-quadro-axis__action" href={actionHref}><ChevronRight size={15}/>{actionLabel}</a> : null}</div>
    </section>
  )
}

function QuadroPage({ id }:{id:string}) {
  const [data, setData] = useState<FascicoloDetailData>(emptyFascicoloDetail)
  const [loading, setLoading] = useState(true)
  useBusyActivity(loading, 'Caricamento del fascicolo…')
  useEffect(() => { let active = true; getFascicoloDetail(id, { include: 'all' }).then((payload) => { if (active) setData(payload) }).finally(() => { if (active) setLoading(false) }); return () => { active = false } }, [id])
  const f = data.fascicolo
  const clientId = data.client?.id || f.clientId
  const encodedId = encodeURIComponent(f.id || id)
  const operationalHref = f.operationalHref || `/fascicoli/${encodedId}`
  const detailHref = f.href || `/fascicoli/${encodedId}`
  // La fatturazione si apre già filtrata sul fascicolo (solo parcelle e proforma della pratica).
  const fatturazioneHref = recordHref(data.regia.economics, 'fatturazioneHref', `/fatturazione?id_fascicolo=${encodedId}`)
  const exportPdfHref = data.actions.exportPdf || f.exportPdfHref
  const preventivo = workflowFrom(data, /preventiv/i, 'Preventivo')
  const conferimento = workflowFrom(data, /conferiment|incaric/i, 'Conferimento')
  const localDocuments = data.documents.filter((doc) => !doc.actions.acquire)
  const localDocumentCount = data.quickCounts.documenti || localDocuments.length
  const portalDocumentsToAcquire = Math.max(0, data.documents.length - localDocuments.length)
  const signedDocuments = localDocuments.filter((doc) => doc.signed).length
  const unsignedDocuments = Math.max(0, localDocumentCount - signedDocuments)
  const qualityOk = data.quality.filter((item) => item.ok).length
  const qualityIssues = Math.max(0, data.quality.length - qualityOk + (Number(f.alerts) || 0))
  const qualityStatus = qualityIssues ? `${qualityIssues} ${qualityIssues === 1 ? 'verifica' : 'verifiche'}` : 'OK'
  const nextDeadline = prossimaScadenza(data.deadlines)
  const nextAppointment = data.appointments.find((app) => !app.past)
  const valore = moneyFrom(data, 'valore', f.value || '€ 0,00')
  const compenso = moneyFrom(data, 'compenso', f.agreedFee || f.quotedValue || '€ 0,00')
  const parcelle = moneyFrom(data, 'parcelle')
  const tempo = moneyFrom(data, 'tempo', '0 h')
  const fatturaPa = data.economics.find((item) => item.id === 'fatturapa')
  if (loading && !data.fascicolo.id) return <main className="iu-content iu-fascicoli-page"><EmptyState icon={<Gauge size={34}/>} title="Caricamento quadro fascicolo">Lettura dei dati operativi, documentali e di conformità in corso.</EmptyState></main>
  if (!loading && data.notFound) return <main className="iu-content iu-fascicoli-page"><EmptyState icon={<Gauge size={34}/>} title={data.requestError ? 'Dati fascicolo non caricati' : 'Quadro non disponibile'} action={<Button href="/fascicoli">Torna ai fascicoli</Button>}>{data.requestError || 'Il fascicolo non è disponibile o non hai i permessi per aprire il quadro.'}</EmptyState></main>
  return (
    <main id="fascicolo-quadro-top" className="iu-content iu-fascicoli-page iu-fascicolo-quadro-page">
      <section className="iu-fas-hero iu-fas-quadro-hero">
        <div><span className="iu-fas-eyebrow"><Gauge size={16}/> Quadro fascicolo</span><h1>{f.ref} - {f.title}</h1><p><Badge tone={f.tone}>{formatFascicoloStatus(f.status)}</Badge><Badge tone="neutral">{formatFascicoloType(f.type)}</Badge><span>{f.object || f.subtitle || 'Vista sinottica della pratica'}</span></p></div>
        <div className="iu-fas-hero__actions"><Button href={detailHref}><FolderOpen size={15}/> Dettaglio</Button><Button href={f.editHref}><Edit3 size={15}/> Modifica</Button><Button href={`${operationalHref}/copertina`}><FileText size={15}/> Copertina (PDF)</Button><Button variant="primary" href={exportPdfHref} disabled={!exportPdfHref} title={!exportPdfHref ? 'PDF fascicolo non disponibile' : undefined}><FileDown size={15}/> PDF</Button></div>
      </section>
      <section className="iu-fas-quadro-strip"><strong>{f.rg}</strong><span>{f.court}</span><span>{f.client}</span><span>{loading ? 'Caricamento quadro...' : 'Dati aggiornati'}</span></section>
      <section className="iu-fas-quadro-kpis" aria-label="Indicatori quadro fascicolo">
        <StatCard icon={<FileText size={19}/>} label="Documenti" value={localDocumentCount} note={portalDocumentsToAcquire ? `${portalDocumentsToAcquire} dal portale da acquisire` : `${signedDocuments} firmati`} tone="primary" href={`${detailHref}#documenti`}/>
        <StatCard icon={<FileCheck2 size={19}/>} label="Da firmare" value={unsignedDocuments} note="firma / verifica" tone={unsignedDocuments ? 'warning' : 'success'} href={`${detailHref}#documenti`}/>
        <StatCard icon={<Send size={19}/>} label="Cancelleria" value={data.deposits.length} note={data.deposits[0]?.status || 'nessuna PEC'} tone="purple" href={`${detailHref}#cancelleria`}/>
        <StatCard icon={<Clock3 size={19}/>} label="Scadenze aperte" value={data.deadlines.length + data.appointments.length} note={nextDeadline?.date || nextAppointment?.date || 'nessuna data'} tone="info" href={`${detailHref}#udienze`}/>
        <StatCard icon={<WalletCards size={19}/>} label="Parcelle" value={parcelle} note={`valore ${valore}`} tone="orange" href={fatturazioneHref}/>
        <StatCard icon={<ShieldCheck size={19}/>} label="Conformità" value={qualityStatus} note={qualityIssues ? 'da verificare' : 'nessun blocco critico'} tone={qualityIssues ? 'warning' : 'success'} href="#conformita"/>
      </section>
      <section className="iu-fas-quadro-client">
        <Panel title="Cliente e dati processuali" icon={<UserRound size={17}/>} count={data.client ? 1 : 0}><KvGrid items={[{ label: 'Cliente', value: f.client, href: data.client?.href }, { label: 'Tribunale', value: f.court }, { label: 'RG', value: f.rg, mono: true }, { label: 'Giudice', value: f.judge || 'n.d.' }, { label: 'Sezione', value: f.section || 'n.d.' }, { label: 'Valore', value: valore }]}/></Panel>
      </section>
      <section className="iu-fas-quadro-grid">
        <QuadroAxis id="commerciale" title="Commerciale" icon={<BriefcaseBusiness size={18}/>} status={conferimento.value !== 'Non collegato' && conferimento.value !== '0' ? 'Conferito' : preventivo.value !== 'Non collegato' && preventivo.value !== '0' ? 'Da conferire' : 'Da creare'} tone={conferimento.value !== 'Non collegato' && conferimento.value !== '0' ? 'success' : 'warning'} actionHref="/preventivi/" actionLabel="Gestisci preventivi e incarichi"><div className="iu-fas-quadro-flow"><QuadroMiniCard label="Preventivo" value={preventivo.value} note={preventivo.note} tone={preventivo.tone} href={preventivo.href} actionLabel="Crea o apri preventivo"/><QuadroMiniCard label="Conferimento" value={conferimento.value} note={conferimento.note} tone={conferimento.tone} href={conferimento.href} actionLabel="Collega incarico"/><QuadroMiniCard label="Compenso" value={compenso} note="dato contrattuale del fascicolo" tone="purple" href="/preventivi/" actionLabel="Gestisci compenso"/></div></QuadroAxis>
        <QuadroAxis id="operativo" title="Operativo" icon={<ClipboardCheck size={18}/>} status={formatFascicoloStatus(f.status)} tone={f.tone} actionHref={`${detailHref}#gestione`} actionLabel="Aggiorna stato e avanzamento"><div className="iu-fas-quadro-flow"><QuadroMiniCard label="Stato" value={formatFascicoloStatus(f.status)} note={f.nextDeadline || 'nessuna prossima scadenza'} tone={f.tone} href={`${detailHref}#gestione`} actionLabel="Apri gestione"/><QuadroMiniCard label="Udienze / scadenze" value={data.deadlines.length + data.appointments.length} note={nextDeadline?.title || nextAppointment?.title || 'nessun evento registrato'} tone="info" href={`${detailHref}#udienze`} actionLabel="Registra o verifica"/><QuadroMiniCard label="Cancelleria" value={data.deposits.length} note={data.deposits[0]?.status || 'nessuna PEC collegata'} tone="purple" href={`${detailHref}#cancelleria`} actionLabel="Apri comunicazioni"/></div></QuadroAxis>
        <QuadroAxis id="conformita" title="Conformità" icon={<ShieldCheck size={18}/>} status={qualityStatus} tone={qualityIssues ? 'warning' : 'success'} actionHref={`${detailHref}#conformita`} actionLabel="Esamina controlli qualità"><div className="iu-fas-quadro-quality">{data.quality.map((item) => <span key={item.label}><Badge tone={item.tone}>{item.ok ? 'OK' : 'Verifica'}</Badge><strong>{item.label}</strong><small>{item.value}</small></span>)}{!data.quality.length ? <p className="iu-empty">Nessuna verifica registrata.</p> : null}</div></QuadroAxis>
        <QuadroAxis id="economico" title="Contesto economico" icon={<WalletCards size={18}/>} status={parcelle === '€ 0,00' ? 'Da valorizzare' : 'Valorizzato'} tone={parcelle === '€ 0,00' ? 'warning' : 'success'} actionHref={`${detailHref}#economia`} actionLabel="Apri controlli economici"><div className="iu-fas-quadro-flow"><QuadroMiniCard label="Valore causa" value={valore} note="profilo fascicolo" tone="primary" href={`${detailHref}#profilo`} actionLabel="Apri profilo"/><QuadroMiniCard label="Parcelle" value={parcelle} note="documenti economici collegati" tone="success" href={fatturazioneHref} actionLabel="Apri fatturazione"/>{fatturaPa ? <QuadroMiniCard label={fatturaPa.label} value={fatturaPa.value} note={fatturaPa.note} tone={fatturaPa.tone} href={fatturaPa.href} actionLabel="Genera FatturaPA"/> : null}<QuadroMiniCard label="Tempo" value={tempo} note="voci timesheet valorizzabili" tone="info" href="/timesheet" actionLabel="Apri timesheet"/></div></QuadroAxis>
        <QuadroAxis id="documenti" title="Documenti" icon={<FileText size={18}/>} status={unsignedDocuments ? `${unsignedDocuments} da firmare` : 'Completi'} tone={unsignedDocuments ? 'warning' : 'success'} actionHref={`${detailHref}#documenti`} actionLabel="Apri documenti e controlli"><div className="iu-fas-quadro-flow"><QuadroMiniCard label="Nel fascicolo" value={localDocumentCount} note="documenti acquisiti" tone="primary" href={`${detailHref}#documenti`} actionLabel="Apri documenti"/><QuadroMiniCard label="Firmati" value={signedDocuments} note="depositabili / verificati" tone="success" href={`${detailHref}#documenti`} actionLabel="Verifica firme"/><QuadroMiniCard label="Da firmare" value={unsignedDocuments} note="controllo operativo" tone={unsignedDocuments ? 'warning' : 'success'} href={`${detailHref}#documenti`} actionLabel="Apri da firmare"/>{portalDocumentsToAcquire ? <QuadroMiniCard label="Dal portale" value={portalDocumentsToAcquire} note="ancora da acquisire" tone="info" href={`${detailHref}#documenti`} actionLabel="Acquisisci dal portale"/> : null}</div></QuadroAxis>
        <QuadroAxis id="soggetti" title="Soggetti e parti" icon={<UsersRound size={18}/>} status={data.parties.length ? `${data.parties.length} collegati` : 'Da verificare'} tone={data.parties.length ? 'success' : 'warning'} actionHref={`${detailHref}#soggetti`} actionLabel="Apri soggetti e parti"><div className="iu-fas-quadro-flow"><QuadroMiniCard label="Totale" value={data.parties.length} note="assistiti, controparti e ruoli" tone={data.parties.length ? 'success' : 'warning'} href={`${detailHref}#soggetti`} actionLabel="Apri soggetti"/><QuadroMiniCard label="Cliente" value={data.client?.name || f.client || 'n.d.'} note="assistito principale" tone="primary" href={data.client?.href || `${detailHref}#profilo`} actionLabel="Apri cliente"/><QuadroMiniCard label="Controparte" value={f.counterparty || 'n.d.'} note="dato fascicolo o parte strutturata" tone={f.counterparty ? 'orange' : 'neutral'} href={`${detailHref}#soggetti`} actionLabel="Verifica controparte"/></div></QuadroAxis>
        <QuadroAxis id="cancelleria" title="Comunicazioni e cancelleria" icon={<Gavel size={18}/>} status={data.deposits.length ? `${data.deposits.length} PEC` : 'Nessuna PEC'} tone={data.deposits.length ? 'purple' : 'neutral'} actionHref={`${detailHref}#cancelleria`} actionLabel="Apri comunicazioni"><div className="iu-fas-quadro-flow"><QuadroMiniCard label="Comunicazioni" value={data.deposits.length} note={data.deposits[0]?.message || 'nessuna PEC collegata'} tone="purple" href={`${detailHref}#cancelleria`} actionLabel="Apri PEC"/><QuadroMiniCard label="Storico" value={data.history.length} note="transizioni e stati fascicolo" tone="info" href={`${detailHref}#avanzamento`} actionLabel="Apri avanzamento"/></div></QuadroAxis>
        <QuadroAxis id="telematico" title="Servizi telematici" icon={<Send size={18}/>} status={data.telematic.length ? 'Presidiati' : 'Da configurare'} tone={data.telematic.length ? 'primary' : 'warning'} actionHref="/telematico" actionLabel="Apri servizi telematici"><div className="iu-fas-quadro-flow">{data.telematic.slice(0, 3).map((item) => <QuadroMiniCard key={item.label} label={item.label} value={item.value} note={item.note} tone={item.tone} href={item.href} actionLabel="Apri servizio"/>)}</div></QuadroAxis>
      </section>
      <a className="iu-fas-back-top" href="#fascicolo-quadro-top" aria-label="Torna su" title="Torna su"><ChevronUp size={18}/></a>
      <FloatingLex
        context="fascicolo-quadro"
        contextType="case"
        caseId={f.id || id}
        clientId={clientId}
        activeContext={{ context_type: 'case', case_id: f.id || id, client_id: clientId }}
        title="Lex AI quadro"
        body="Posso leggere il quadro della pratica, riassumere commerciale, operativo, conformità, economico e documenti, e suggerire la prossima azione utile."
        primaryHref="#lex"
        primaryLabel="Apri Lex quadro"
        secondaryHref={detailHref}
        secondaryLabel="Apri dettaglio"
      />
    </main>
  )
}

function ExportPage() {
  const [data, setData] = useState<FascicoliExportData>(emptyFascicoliExport)
  const [loading, setLoading] = useState(true)
  useBusyActivity(loading, 'Caricamento del fascicolo…')
  const [format, setFormat] = useState('pdf')
  const [type, setType] = useState<FascicoloTipo>('tutti')
  const [status, setStatus] = useState<FascicoloStato>('tutti')
  const [query, setQuery] = useState('')
  useEffect(() => { let active = true; getFascicoliExport().then((payload) => { if (active) setData(payload) }).finally(() => { if (active) setLoading(false) }); return () => { active = false } }, [])
  const params = new URLSearchParams()
  if (query) params.set('q', query)
  if (type !== 'tutti') params.set('tipo', type.toUpperCase())
  if (status !== 'tutti') params.set('stato', status.toUpperCase())
  const href = `/fascicoli/export.${format === 'csv' ? 'csv' : 'pdf'}${params.toString() ? `?${params.toString()}` : ''}`
  return (
    <main className="iu-content iu-fascicoli-page iu-fas-export-page">
      <section className="iu-fas-hero"><div><span className="iu-fas-eyebrow"><Download size={16}/> Esporta</span><h1>Esporta fascicoli</h1><p>PDF lista, CSV operativo, PDF fascicolo singolo e ZIP archivio, con operazioni tracciate.</p></div><div className="iu-fas-hero__actions"><Button href="/fascicoli"><FolderOpen size={15}/> Fascicoli</Button><Button href="/fascicoli/archivio"><Archive size={15}/> Archivio</Button></div></section>
      <section className="iu-fas-stats"><StatCard icon={<FolderOpen size={19}/>} label="Totali" value={data.summary.total} note="fascicoli dello studio, archiviati compresi" tone="primary"/><StatCard icon={<Archive size={19}/>} label="Archiviati" value={data.summary.archived} note="nell’archivio studio" tone="neutral"/><StatCard icon={<FileText size={19}/>} label="Documenti" value={data.summary.documents} note="nei fascicoli attivi" tone="purple"/></section>
      <section className="iu-fas-export-layout"><Panel title="Esportazione fascicoli" subtitle={loading ? 'Caricamento…' : 'Elenco filtrato in PDF o CSV'} icon={<FileDown size={17}/>}><div className="iu-fas-export-builder"><label><span>Formato</span><select value={format} onChange={(event) => setFormat(event.target.value)}><option value="pdf">PDF lista</option><option value="csv">CSV</option></select></label><label><span>Ricerca</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="numero, titolo, cliente..."/></label><label><span>Tipo</span><select value={type} onChange={(event) => setType(event.target.value as FascicoloTipo)}>{data.facets.types.map((facet) => <option value={facet.value} key={facet.value}>{facet.label}</option>)}</select></label><label><span>Stato</span><select value={status} onChange={(event) => setStatus(event.target.value as FascicoloStato)}>{data.facets.statuses.map((facet) => <option value={facet.value} key={facet.value}>{facet.label}</option>)}</select></label><a className="iu-fas-download-main" href={href}><Download size={16}/> Scarica export</a></div></Panel><Panel title="Campi inclusi" subtitle="Colonne presenti nell’export" icon={<ListChecks size={17}/>}><div className="iu-fas-export-fields">{data.fields.map((field) => <label key={field.key}><input type="checkbox" checked={field.checked} disabled readOnly/> {field.label}</label>)}</div></Panel><Panel title="Preset rapidi" icon={<Sparkles size={17}/>}><div className="iu-fas-side-cards">{data.presets.map((preset) => <a href={preset.href} key={preset.label}><Badge tone={preset.tone}>{preset.label}</Badge><span>{preset.description}</span></a>)}</div></Panel></section>
      <Panel title="Fascicoli recenti esportabili singolarmente" icon={<FolderOpen size={17}/>} count={data.recent.length}><div className="iu-fas-export-recent">{data.recent.map((item) => <a href={item.exportPdfHref} key={item.id}><FileDown size={15}/><strong>{item.ref}</strong><span>{item.title}</span></a>)}</div></Panel>
      <FloatingLex context="export-fascicoli" title="Lex AI export" body="Posso suggerire quali campi esportare, preparare una sintesi per il cliente o controllare se mancano dati prima dell'archiviazione." primaryHref="#lex" primaryLabel="Apri Lex export" secondaryHref="/fascicoli/esporta" secondaryLabel="Esporta fascicoli" />
    </main>
  )
}

function FascicoloDepositoLoading({ id }: { id: string }) {
  return (
    <main className="iu-content iu-fascicoli-page iu-fascicolo-deposit-page">
      <section className="iu-fas-hero iu-fas-detail-hero">
        <div>
          <span className="iu-fas-eyebrow"><Send size={16}/> Deposito telematico</span>
          <h1>Prepara deposito</h1>
          <p>Caricamento del modulo deposito richiesto dall'avvocato.</p>
        </div>
        <div className="iu-fas-hero__actions">
          <Button href={`/fascicoli/${encodeURIComponent(id)}`}><ArrowLeft size={15}/> Torna al fascicolo</Button>
        </div>
      </section>
      <section className="iu-fas-loading-panel" aria-live="polite">
        <RefreshCw size={18}/>
        <div>
          <strong>Sto aprendo il deposito</strong>
          <span>Il resto dell'applicazione resta leggero: busta, firme e controlli vengono caricati solo adesso.</span>
        </div>
      </section>
    </main>
  )
}

export function FascicoliPage() {
  const route = parseRoute()
  if (route.kind === 'archive') return <ArchivePage/>
  if (route.kind === 'new') return <FascicoloFormPage mode="new"/>
  if (route.kind === 'export') return <ExportPage/>
  if (route.kind === 'quadro') return <QuadroPage id={route.id}/>
  if (route.kind === 'depositPrepare') {
    return (
      <Suspense fallback={<FascicoloDepositoLoading id={route.id}/>}>
        <FascicoloDepositoPage id={route.id}/>
      </Suspense>
    )
  }
  if (route.kind === 'signature') return <SignaturePage id={route.id} documentId={route.documentId}/>
  if (route.kind === 'edit') return <FascicoloFormPage mode="edit" id={route.id}/>
  if (route.kind === 'detail') return <DetailPage id={route.id}/>
  return <FascicoliListPage/>
}
