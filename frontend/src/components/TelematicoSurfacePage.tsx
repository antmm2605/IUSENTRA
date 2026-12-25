import { confrontaOriginalePst } from '../services/riscontroPdfPst'
import { useBusyActivity } from '../ui/useBusyActivity'
import { VerificaModuloFirmato } from './patFormweb/VerificaModuloFirmato'
import { useEffect, useMemo, useRef, useState, type ChangeEvent, type MouseEvent, type ReactNode } from 'react'
import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  Building2,
  CheckCircle2,
  Clock3,
  ClipboardCheck,
  Copy,
  Download,
  ExternalLink,
  FileCheck2,
  FileText,
  FolderOpen,
  Mail,
  MonitorCheck,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  UploadCloud,
type LucideIcon,
} from 'lucide-react'
import { Badge, Panel } from './dashboard'
import { FloatingLex } from './FloatingLex'
import { PatPagina } from './patFormweb/PatPagina'
import { PttPagina } from './pttSigit/PttPagina'
import { ESTENSIONI_FILE_PORTALE, separaFileCartella } from './telematico/fileCartellaPortale'
import {
  emptyTelematicoSurface,
  getTelematicoSurfacePage,
  type ChecklistGroup,
  type OfficeRow,
  type PatProcedureField,
  type PatProcedureModule,
  type PatXfaField,
  type PatXfaSection,
  type SurfaceAction,
  type SurfaceCard,
  type TelematicoSurfaceData,
  type TelematicoSurfaceId,
} from '../telematicoSurfacesData'
import type { Tone } from '../data'
import { formatDateTimeIt } from '../formatting'
import {
  PST_EVENT_CLASSIFICATIONS,
  PST_ROLE_OPTIONS,
  pstAutomaticSchemasForOffice,
  pstRegistryOptionForSchema,
  resolvedPstDocumentMode,
  uniquePstValues,
} from '../features/telematico/pstImportParity'
import {
  beginLocalSignerForegroundGrant,
  waitLocalSignerForegroundGrant,
  type LocalSignerForegroundGrant,
} from '../features/telematico/localSignerForeground'
import './TelematicoSurfacePage.css'

import { CampoData } from '../ui/CampoData'
const iconMap: Record<string, LucideIcon> = {
  monitor: MonitorCheck,
  download: Download,
  external: ExternalLink,
  shield: ShieldCheck,
  folder: FolderOpen,
  mail: Mail,
  search: Search,
  refresh: RefreshCw,
  workflow: ClipboardCheck,
}

const surfaceFallbacks: Record<TelematicoSurfaceId, { title: string; context: string }> = {
  polisweb: { title: 'PolisWeb / PST', context: 'telematico-polisweb' },
  pdp: { title: 'PDP Penale', context: 'telematico-pdp' },
  pat: { title: 'PAT Amministrativo', context: 'telematico-pat' },
  ptt: { title: 'PTT Tributario', context: 'telematico-ptt' },
  tribunali: { title: 'Tribunali / PEC', context: 'telematico-tribunali' },
  checklist: { title: 'Controlli Atti', context: 'telematico-checklist' },
  firma: { title: 'Guida firma digitale', context: 'telematico-firma' },
}

const surfaceAppPaths: Record<TelematicoSurfaceId, string> = {
  polisweb: '/polisWeb',
  pdp: '/pdp',
  pat: '/pat',
  ptt: '/sigit',
  tribunali: '/tribunali',
  checklist: '/deposito/checklist',
  firma: '/guida/firma-digitale',
}

const surfacePortals: Partial<Record<TelematicoSurfaceId, 'pst' | 'pdp' | 'pat' | 'ptt'>> = {
  polisweb: 'pst',
  pdp: 'pdp',
  pat: 'pat',
  ptt: 'ptt',
}

type AnteprimaModuloPat = {
  versione: string
  modelloIntatto: boolean
  impronta: string
  sezioni: Array<{ titolo: string; righe: Array<{ etichetta: string; valore: string }> }>
}

function initialSurfaceData(surfaceId: TelematicoSurfaceId): TelematicoSurfaceData {
  const fallback = surfaceFallbacks[surfaceId]
  return {
    ...emptyTelematicoSurface,
    surface: {
      ...emptyTelematicoSurface.surface,
      id: surfaceId,
      portal: surfacePortals[surfaceId] || '',
      title: fallback.title,
      appHref: surfaceAppPaths[surfaceId],
      legacyHref: surfaceAppPaths[surfaceId],
      officialHref: '',
    },
  }
}

type JsonRecord = Record<string, unknown>

type AcquisitionQuery = {
  ufficio: string
  ufficioCodice: string
  ufficioNome: string
  numero: string
  anno: string
  assistito: string
  controparte: string
  cf: string
  oggetto: string
  materia: string
  registro: string
  schema: string
  tabellaMinisteriale: string
  servizioPstPreferito: string
  subProcedimento?: string
  idDfa?: string
  idFascicoloPortale?: string
  registroPortale: string
  ruoloPolisweb: string
}

type AcquisitionFile = {
  nome: string
  nome_file_originale: string
  contenuto_b64: string
  payload_json: JsonRecord | null
  origine: string
  data_documento: string
  content_type: string
  id_documento_portale: string
  id_deposito_esterno: string
  id_deposito_pct: string
  tipo_atto: string
  tipo: string
  id_cat?: string
  id_repeatto?: string
  id_reperto?: string
  msg_id?: string
  numero_documento?: string
  id_doc_mittente?: string
  id_documento_padre?: string
  parent_nome?: string
  is_allegato?: boolean
  original_documento_portale: boolean
  modalita_documento_portale: 'originale' | 'copia'
}

type AcquisitionResult = {
  id: string
  title: string
  subtitle: string
  badge: string
  meta: string
  raw: JsonRecord
}

type AcquisitionOptions = {
  scarica_originale_portale: boolean
  mantieni_albero_originale: boolean
  importa_documenti: boolean
  importa_eventi: boolean
  importa_scadenze: boolean
  importa_parti: boolean
}

type AcquisitionMapping = {
  mode: 'create_new' | 'attach_existing' | 'update_existing'
  target_fascicolo_id: string
  procedimento: string
  materia: string
  grado: string
}

type AcquisitionTargetDocument = {
  singleDocument: boolean
  documento: string
  idDocumento: string
  hash: string
  pecId: string
  tipoDocumento: string
  nonDuplicare: boolean
  faseSuccessiva: string
}

const acquisitionMappingModes: Array<[AcquisitionMapping['mode'], string, string]> = [
  ['create_new', 'Crea nuova pratica', 'Precompila area, procedimento, RG e parti dal portale.'],
  ['update_existing', 'Usa pratica esistente', 'Inserisce dati e documenti nel fascicolo locale scelto.'],
]

type BrowserLocalSignerStatus = {
  checked: boolean
  checking: boolean
  ok: boolean
  outdated: boolean
  unsupported: boolean
  version: string
  tokenLabel: string
  message: string
  baseUrl?: string
  probeUrls?: string[]
}

type LocalSignerBrowserRequestResult = {
  payload: JsonRecord
  status: number
  ok: boolean
  transport: 'fetch' | 'xhr'
}

type LocalNetworkRequestInit = RequestInit & { targetAddressSpace?: 'loopback' }

type AssistantSession = {
  session_id: string
  local_session_id: string
  portale: string
  official_url: string
  status: string
  local_connector_available: boolean
  downloaded_files: JsonRecord[]
  message: string
}

type PatDocumentRole = 'atto_principale' | 'procura' | 'notifica' | 'ricevuta_pagamento' | 'allegato'

type PatFascicoloDocument = {
  id: string
  name: string
  type: string
  sizeBytes: number
  sizeLabel: string
  signed: boolean
  suggestedRole: PatDocumentRole
  uploadedAt: string
  documentDate: string
  source: string
  previewUrl: string
  downloadUrl: string
}

type PatPrefillMatter = {
  id: string
  title: string
  subtitle: string
  rg: string
  office: string
  client: string
  counterparty: string
  source: string
  fields: Record<string, string>
  documents: PatFascicoloDocument[]
  documentsSummary: string
  warnings: string[]
}

type PstCertificate = {
  thumbprint: string
  soggetto: string
  emittente: string
  scadenza: string
  tokenSlot: string
  codiceFiscale: string
}

type PstSession = {
  sessionId: string
  tribunale: string
  certThumbprint: string
  expiresAt: number
}

type PstDownloadResult = {
  files: AcquisitionFile[]
  failures: string[]
  failedDocuments: JsonRecord[]
  selection: JsonRecord
}

type ImportProgress = {
  active: boolean
  phase: string
  current: string
  completed: number
  total: number
  failures: string[]
}

type AcquisitionHistoryEvent = TelematicoSurfaceData['recentEvents'][number] & {
  local?: boolean
  retryDocuments?: JsonRecord[]
  retryScope?: 'search' | 'documents'
}

const REACT_PST_CERT_KEY = 'iusentra.react.pst.cert.v2'
const REACT_PST_SESSION_KEY = 'iusentra.react.pst.session.v2'
const REACT_PST_SESSION_PURPOSE = 'view'
const REACT_PST_MINISTERIAL_PROFILE_KEY = 'iusentra.react.pst.ministerial.profiles.v1'
const REACT_ACQUISITION_HISTORY_KEY = 'iusentra.react.portali.acquisition.history'
const REACT_ACQUISITION_HISTORY_LIMIT = 10
const LOCAL_SIGNER_DEFAULT_TIMEOUT_MS = 45_000
const LOCAL_SIGNER_PST_SEARCH_TIMEOUT_MS = 360_000
const LOCAL_SIGNER_PST_DOWNLOAD_TIMEOUT_MS = 480_000
const LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS = 60_000
const LOCAL_SIGNER_PST_CERT_PREFLIGHT_TIMEOUT_MS = 3_500
const LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS = 8_000
const LOCAL_SIGNER_DEFAULT_BASE_URLS = ['http://127.0.0.1:27272', 'http://localhost:27272']

function surfaceFromCurrentPath(): TelematicoSurfaceId {
  const raw = window.location.pathname.replace(/\/+$/, '') || '/'
  const route = raw.toLowerCase().startsWith('/app-v2/') ? raw.slice('/app-v2'.length).toLowerCase() : raw.toLowerCase()
  if (route.startsWith('/pdp') || route.startsWith('/portali/pdp')) return 'pdp'
  if (route.startsWith('/pat') || route.startsWith('/portali/pat')) return 'pat'
  if (route.startsWith('/ptt') || route.startsWith('/sigit') || route.startsWith('/portali/ptt') || route.startsWith('/portali/sigit')) return 'ptt'
  if (route.startsWith('/tribunali')) return 'tribunali'
  if (route.startsWith('/deposito/checklist')) return 'checklist'
  if (route.startsWith('/guida/firma-digitale')) return 'firma'
  if (
    route.startsWith('/polisweb') ||
    route.startsWith('/pst') ||
    route.startsWith('/portali/pst')
  ) return 'polisweb'
  return 'polisweb'
}

function normaliseSearch(value: string) {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

function isRecord(value: unknown): value is JsonRecord {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function asText(value: unknown, fallback = ''): string {
  const raw = String(value ?? fallback).trim()
  return raw || fallback
}

function asNumber(value: unknown): number {
  const parsed = Number(value ?? 0)
  return Number.isFinite(parsed) ? parsed : 0
}

function asRecord(value: unknown): JsonRecord {
  return isRecord(value) ? value : {}
}

function asList(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

function normalizeLocalSignerBaseUrl(value: unknown): string {
  return asText(value).replace(/\/+$/, '')
}

function localSignerCandidateBaseUrls(...values: unknown[]): string[] {
  return Array.from(new Set(
    [...values, ...LOCAL_SIGNER_DEFAULT_BASE_URLS]
      .map(normalizeLocalSignerBaseUrl)
      .filter(Boolean),
  ))
}

function localSignerEndpoint(path: string, baseUrl: string): string {
  const suffix = path.startsWith('/') ? path : `/${path}`
  return `${normalizeLocalSignerBaseUrl(baseUrl)}${suffix}`
}

function localSignerErrorText(error: unknown): string {
  if (error instanceof DOMException && error.name === 'AbortError') return 'tempo massimo superato'
  if (error instanceof Error) return error.message
  return asText(error)
}

function localSignerIsTimeoutError(error: unknown): boolean {
  if (error instanceof DOMException && error.name === 'AbortError') return true
  return localSignerErrorText(error).toLowerCase().includes('tempo massimo superato')
}

function localSignerProbeFailureMessage(probeUrls: string[], detail = ''): string {
  void probeUrls
  void detail
  return 'Local Signer non raggiungibile dal browser. Premi Avvia e verifica: IUSENTRA prova ad avviare il servizio locale e ricontrolla automaticamente.'
}

function parseLocalSignerResponseText(text: string): JsonRecord {
  try {
    return asRecord(text ? JSON.parse(text) : {})
  } catch {
    throw new Error('Risposta non valida dal Local Signer.')
  }
}

async function localSignerFetchJson(
  endpoint: string,
  body?: JsonRecord,
  timeoutMs = LOCAL_SIGNER_DEFAULT_TIMEOUT_MS,
): Promise<LocalSignerBrowserRequestResult> {
  if (typeof fetch !== 'function') throw new Error('Canale locale non disponibile.')
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  try {
    const requestOptions: LocalNetworkRequestInit = {
      method: body ? 'POST' : 'GET',
      cache: 'no-store',
      mode: 'cors',
      targetAddressSpace: 'loopback',
      headers: body ? { Accept: 'application/json', 'Content-Type': 'application/json' } : { Accept: 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    }
    const response = await fetch(endpoint, requestOptions)
    const text = await response.text()
    return {
      payload: parseLocalSignerResponseText(text),
      status: response.status,
      ok: response.ok,
      transport: 'fetch',
    }
  } finally {
    window.clearTimeout(timer)
  }
}

function localSignerXhrJson(
  endpoint: string,
  body?: JsonRecord,
  timeoutMs = LOCAL_SIGNER_DEFAULT_TIMEOUT_MS,
): Promise<LocalSignerBrowserRequestResult> {
  if (typeof XMLHttpRequest === 'undefined') {
    return Promise.reject(new Error('Canale locale non disponibile.'))
  }
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(body ? 'POST' : 'GET', endpoint, true)
    xhr.timeout = timeoutMs
    xhr.setRequestHeader('Accept', 'application/json')
    if (body) xhr.setRequestHeader('Content-Type', 'application/json')
    xhr.onload = () => {
      try {
        resolve({
          payload: parseLocalSignerResponseText(xhr.responseText || ''),
          status: xhr.status,
          ok: xhr.status >= 200 && xhr.status < 300,
          transport: 'xhr',
        })
      } catch (error: unknown) {
        reject(error)
      }
    }
    xhr.onerror = () => reject(new Error('Canale locale non raggiungibile.'))
    xhr.ontimeout = () => reject(new Error('tempo massimo superato'))
    xhr.onabort = () => reject(new Error('richiesta annullata dal browser'))
    xhr.send(body ? JSON.stringify(body) : undefined)
  })
}

async function localSignerBrowserJson(
  endpoint: string,
  body?: JsonRecord,
  timeoutMs = LOCAL_SIGNER_DEFAULT_TIMEOUT_MS,
): Promise<LocalSignerBrowserRequestResult> {
  let fetchError: unknown = null
  try {
    return await localSignerFetchJson(endpoint, body, timeoutMs)
  } catch (error: unknown) {
    fetchError = error
  }
  try {
    return await localSignerXhrJson(endpoint, body, timeoutMs)
  } catch {
    void fetchError
    throw new Error('Canale locale non raggiungibile dal browser.')
  }
}

type LocalSignerBrowserTransport = 'fetch' | 'xhr'
type LocalSignerBrowserRoute = { baseUrl: string; transport: LocalSignerBrowserTransport }

let resolvedLocalSignerBrowserRoute: LocalSignerBrowserRoute | null = null
let pendingLocalSignerBrowserRoute: Promise<LocalSignerBrowserRoute> | null = null

function localSignerBrowserRequest(
  endpoint: string,
  body: JsonRecord | undefined,
  timeoutMs: number,
  transport: LocalSignerBrowserTransport,
): Promise<LocalSignerBrowserRequestResult> {
  return transport === 'fetch'
    ? localSignerFetchJson(endpoint, body, timeoutMs)
    : localSignerXhrJson(endpoint, body, timeoutMs)
}

function alternateLocalSignerBrowserTransport(transport: LocalSignerBrowserTransport): LocalSignerBrowserTransport {
  return transport === 'fetch' ? 'xhr' : 'fetch'
}

function isLocalSignerTransportFailure(error: unknown): boolean {
  if (localSignerIsTimeoutError(error)) return false
  const message = localSignerErrorText(error).toLowerCase()
  return Boolean(
    message.includes('failed to fetch')
    || message.includes('networkerror')
    || message.includes('load failed')
    || message.includes('canale locale non disponibile')
    || message.includes('canale locale non raggiungibile')
    || message.includes('richiesta annullata dal browser'),
  )
}

async function localSignerBrowserRequestWithFallback(
  endpoint: string,
  body: JsonRecord | undefined,
  timeoutMs: number,
  route: LocalSignerBrowserRoute,
): Promise<{ result: LocalSignerBrowserRequestResult; route: LocalSignerBrowserRoute }> {
  try {
    return {
      result: await localSignerBrowserRequest(endpoint, body, timeoutMs, route.transport),
      route,
    }
  } catch (error: unknown) {
    if (!isLocalSignerTransportFailure(error)) throw error
    const alternateRoute = {
      baseUrl: route.baseUrl,
      transport: alternateLocalSignerBrowserTransport(route.transport),
    }
    return {
      result: await localSignerBrowserRequest(endpoint, body, timeoutMs, alternateRoute.transport),
      route: alternateRoute,
    }
  }
}

async function resolveLocalSignerBrowserRoute(baseUrls: string[]): Promise<LocalSignerBrowserRoute> {
  if (resolvedLocalSignerBrowserRoute && baseUrls.includes(resolvedLocalSignerBrowserRoute.baseUrl)) {
    return resolvedLocalSignerBrowserRoute
  }
  if (pendingLocalSignerBrowserRoute) return pendingLocalSignerBrowserRoute

  const probe = (async () => {
    let lastError: unknown = null
    for (const baseUrl of baseUrls) {
      for (const transport of ['fetch', 'xhr'] as const) {
        try {
          const result = await localSignerBrowserRequest(
            localSignerEndpoint('/ping?light=1', baseUrl),
            undefined,
            LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS,
            transport,
          )
          if (!result.ok || result.payload.ok === false) {
            throw new Error(asText(result.payload.errore || result.payload.error, `Local Signer non pronto (${result.status}).`))
          }
          const route = { baseUrl, transport }
          resolvedLocalSignerBrowserRoute = route
          return route
        } catch (error: unknown) {
          lastError = error
        }
      }
    }
    throw lastError instanceof Error ? lastError : new Error('Canale locale non raggiungibile dal browser.')
  })()
  pendingLocalSignerBrowserRoute = probe
  try {
    return await probe
  } finally {
    if (pendingLocalSignerBrowserRoute === probe) pendingLocalSignerBrowserRoute = null
  }
}

function createLocalSignerOperationId(prefix: 'pst-view' | 'pst-import'): string {
  const suffix = typeof window.crypto?.randomUUID === 'function'
    ? window.crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`
  return `${prefix}-${suffix}`
}

function readStoredRecord(key: string): JsonRecord | null {
  try {
    const raw = window.sessionStorage?.getItem(key)
    if (!raw) return null
    const parsed = JSON.parse(raw) as unknown
    return isRecord(parsed) ? parsed : null
  } catch {
    return null
  }
}

function writeStoredRecord(key: string, value: JsonRecord | null) {
  try {
    if (!value) {
      window.sessionStorage?.removeItem(key)
      return
    }
    window.sessionStorage?.setItem(key, JSON.stringify(value))
  } catch {
    // sessionStorage puo essere disabilitato: il flusso resta valido in memoria.
  }
}

const PST_SILENT_RETRY_QUERY_PARAMS = [
  'oggetto',
  'materia',
  'registro',
  'schema',
  'tabella',
  'tabella_ministeriale',
  'servizio_pst',
  'servizio_pst_preferito',
  'registro_portale',
  'quick_filter',
  'auto_pst_test',
]

function silentPstRetryHref(value: string): string {
  try {
    const url = new URL(value, window.location.origin)
    if (url.pathname !== '/portali/pst/acquisizione') return value
    PST_SILENT_RETRY_QUERY_PARAMS.forEach((key) => url.searchParams.delete(key))
    return `${url.pathname}${url.search}${url.hash}`
  } catch {
    return value
  }
}

function acquisitionRetryHrefWithId(value: string, retryId: string): string {
  try {
    const url = new URL(value, window.location.origin)
    if (url.pathname !== '/portali/pst/acquisizione' || !asText(retryId)) return value
    url.searchParams.set('retry_id', retryId)
    return `${url.pathname}${url.search}${url.hash}`
  } catch {
    return value
  }
}

function normaliseAcquisitionHistoryEvent(value: unknown): AcquisitionHistoryEvent | null {
  const row = asRecord(value)
  const href = asText(row.href)
  const title = asText(row.title)
  if (!href || !title) return null
  const id = asText(row.id, `local-acq-${Date.now()}`)
  const retryScope = asText(row.retryScope || row.retry_scope).toLowerCase() === 'documents'
    || /\b(?:scaric|document)/i.test(title)
    ? 'documents'
    : 'search'
  const retryDocuments = asList(row.retryDocuments || row.retry_documents)
    .map(asRecord)
    .filter((item) => pstDocumentIdentifierValues(item).length > 0)
  const silentHref = silentPstRetryHref(href)
  return {
    id,
    portal: asText(row.portal || 'pst') as AcquisitionHistoryEvent['portal'],
    title,
    subtitle: asText(row.subtitle),
    timestamp: asText(row.timestamp),
    href: retryScope === 'documents' ? acquisitionRetryHrefWithId(silentHref, id) : silentHref,
    tone: asText(row.tone, 'warning') as Tone,
    badge: asText(row.badge, 'Riprova'),
    local: row.local !== false,
    retryDocuments,
    retryScope,
  }
}

function userFacingTelematicoText(value: string): string {
  return value
    .replace(/\bFailed to fetch\b/gi, 'connessione non riuscita')
    .replace(/\bNetworkError\b/gi, 'errore di rete')
}

function acquisitionEventTimestampLabel(value: string): string {
  return formatDateTimeIt(value, value)
}

function readAcquisitionHistory(portal = ''): AcquisitionHistoryEvent[] {
  try {
    const raw = window.localStorage?.getItem(REACT_ACQUISITION_HISTORY_KEY)
    const parsed = JSON.parse(raw || '[]') as unknown
    return asList(parsed)
      .map(normaliseAcquisitionHistoryEvent)
      .filter((item): item is AcquisitionHistoryEvent => Boolean(item))
      .filter((item) => !portal || item.portal === portal)
      .slice(0, REACT_ACQUISITION_HISTORY_LIMIT)
  } catch {
    return []
  }
}

function writeAcquisitionHistory(items: AcquisitionHistoryEvent[]) {
  try {
    window.localStorage?.setItem(
      REACT_ACQUISITION_HISTORY_KEY,
      JSON.stringify(items.slice(0, REACT_ACQUISITION_HISTORY_LIMIT)),
    )
  } catch {
    // La cronologia locale e' un aiuto operativo: non deve bloccare il wizard.
  }
}

function acquisitionRetryHref(portal: string, query: AcquisitionQuery, mapping: AcquisitionMapping, retryId = ''): string {
  const params = new URLSearchParams()
  const add = (key: string, value: string) => {
    const clean = asText(value)
    if (clean) params.set(key, clean)
  }
  add('ufficio', query.ufficioNome || query.ufficio)
  add('ufficio_codice', query.ufficioCodice)
  add('numero', query.numero)
  add('anno', query.anno)
  if (portal === 'pst') {
    add('ruolo_polisweb', query.ruoloPolisweb)
    add('assistito', query.assistito)
    add('controparte', query.controparte)
    add('cf', query.cf)
    add('registro_portale', query.registroPortale)
    add('servizio_pst_preferito', query.servizioPstPreferito)
    add('sub_procedimento', query.subProcedimento || '')
    add('id_dfa', query.idDfa || '')
    add('id_fascicolo_portale', query.idFascicoloPortale || '')
  } else {
    add('oggetto', query.oggetto)
    add('materia', query.materia)
    add('registro', query.registro)
    add('schema', query.schema)
    add('tabella_ministeriale', query.tabellaMinisteriale)
    add('servizio_pst_preferito', query.servizioPstPreferito)
    add('registro_portale', query.registroPortale)
  }
  if (mapping.target_fascicolo_id) {
    params.set('fascicolo_id', mapping.target_fascicolo_id)
    params.set('mode', mapping.mode === 'create_new' ? 'update_existing' : mapping.mode)
  }
  add('retry_id', retryId)
  const queryString = params.toString()
  return `/portali/${encodeURIComponent(portal)}/acquisizione${queryString ? `?${queryString}` : ''}#wizard-acquisizione`
}

function acquisitionRetryContextFromLocation(): { requested: boolean; scope: 'search' | 'documents'; documents: JsonRecord[] } {
  try {
    const retryId = asText(new URLSearchParams(window.location.search).get('retry_id'))
    if (!retryId) return { requested: false, scope: 'search', documents: [] }
    const event = readAcquisitionHistory().find((item) => item.id === retryId)
    return {
      requested: true,
      scope: event?.retryScope === 'documents' ? 'documents' : 'search',
      documents: event?.retryDocuments || [],
    }
  } catch {
    return { requested: false, scope: 'search', documents: [] }
  }
}

function pstMinisterialProfileCacheKey(values: {
  ufficio?: string
  ufficioCodice?: string
  numero?: string
  anno?: string
}): string {
  const office = normaliseSearch(asText(values.ufficioCodice || values.ufficio))
  const numero = normaliseSearch(asText(values.numero)).replace(/^0+/, '')
  const anno = normaliseSearch(asText(values.anno))
  if (!office || !numero || !anno) return ''
  return [office, numero, anno].join('|')
}

function appInternalHref(value: unknown): string {
  const raw = asText(value)
  if (!raw) return ''
  if (raw.startsWith('/')) return raw
  try {
    const parsed = new URL(raw, window.location.origin)
    if (parsed.origin !== window.location.origin) return ''
    return `${parsed.pathname}${parsed.search}${parsed.hash}`
  } catch {
    return ''
  }
}

function importResultRedirectHref(result: JsonRecord): string {
  const payload = asRecord(result)
  const nested = asRecord(payload.result)
  const summary = importSummary(payload)
  const candidates = [
    payload.redirect_url,
    payload.documenti_url,
    nested.redirect_url,
    nested.documenti_url,
    summary.redirect_url,
    summary.documenti_url,
    payload.fascicolo_url,
    payload.dettaglio_url,
    nested.fascicolo_url,
    nested.dettaglio_url,
    summary.fascicolo_url,
    summary.dettaglio_url,
    payload.quadro_url,
    nested.quadro_url,
    summary.quadro_url,
    payload.url,
    nested.url,
    summary.url,
  ]
  for (const candidate of candidates) {
    const href = appInternalHref(candidate)
    if (href) return href
  }
  const fascicoloId = asText(
    payload.id_fascicolo
    || payload.fascicolo_id
    || nested.id_fascicolo
    || nested.fascicolo_id
    || summary.id_fascicolo
    || summary.fascicolo_id,
  )
  return fascicoloId ? `/fascicoli/${encodeURIComponent(fascicoloId)}#sezione-documenti-fascicolo` : ''
}

function friendlyAcquisitionReason(value: unknown): string {
  const raw = userFacingTelematicoText(asText(value, 'Operazione non completata.'))
  const lower = raw.toLowerCase()
  if (lower.includes('tempo massimo') || lower.includes('timeout') || lower.includes('non ha risposto')) {
    return 'Il portale ufficiale non ha risposto entro il tempo massimo; possibile sovraffollamento, puoi riprovare con gli stessi dati.'
  }
  if (lower.includes('401') || lower.includes('unauthorized') || lower.includes('pin') || lower.includes('certificato') || lower.includes('autentic')) {
    return 'Certificato o PIN non confermati/accettati sul PC; verifica il dispositivo e riprova.'
  }
  if (lower.includes('documenti reali presenti') || lower.includes('primo elemento da verificare')) {
    return raw
  }
  if (lower.includes('file reali') || lower.includes('solo catalogo') || lower.includes('metadati') || lower.includes('lotto scaricato')) {
    return 'Il PST ha esposto il catalogo, ma non ha consegnato file reali al Local Signer.'
  }
  if (lower.includes('sessione')) {
    return 'Sessione del portale scaduta o non più valida; riapri il canale e riprova.'
  }
  if (lower.includes('nessun fascicolo')) {
    return 'Nessun fascicolo restituito dal portale con questi dati; verifica ufficio, numero e anno.'
  }
  return raw
}

function acquisitionHistorySubtitle(query: AcquisitionQuery, reason: string): string {
  const rg = [query.numero, query.anno].filter(Boolean).join('/')
  const parts = [
    query.ufficioNome || query.ufficio || 'Ufficio non indicato',
    rg ? `R.G. ${rg}` : '',
    userFacingTelematicoText(reason),
  ].filter(Boolean)
  return parts.join(' - ')
}

function pushAcquisitionHistoryEvent(event: AcquisitionHistoryEvent) {
  const current = readAcquisitionHistory()
  const next = [
    event,
    ...current.filter((item) => item.id !== event.id && item.href !== event.href),
  ].slice(0, REACT_ACQUISITION_HISTORY_LIMIT)
  writeAcquisitionHistory(next)
  window.dispatchEvent(new CustomEvent('iusentra:portal-acquisition-history', { detail: event }))
}

function loadPstCertificate(): PstCertificate | null {
  const saved = readStoredRecord(REACT_PST_CERT_KEY)
  const thumbprint = asText(saved?.thumbprint)
  if (!thumbprint) return null
  return {
    thumbprint,
    soggetto: asText(saved?.soggetto),
    emittente: asText(saved?.emittente),
    scadenza: asText(saved?.scadenza),
    tokenSlot: asText(saved?.tokenSlot || saved?.token_slot),
    codiceFiscale: asText(saved?.codiceFiscale || saved?.codice_fiscale),
  }
}

function storePstCertificate(cert: PstCertificate | null) {
  writeStoredRecord(REACT_PST_CERT_KEY, cert ? {
    thumbprint: cert.thumbprint,
    soggetto: cert.soggetto,
    emittente: cert.emittente,
    scadenza: cert.scadenza,
    tokenSlot: cert.tokenSlot,
    codiceFiscale: cert.codiceFiscale,
  } : null)
}

function extractItalianFiscalCode(value: unknown): string {
  const match = asText(value).toUpperCase().match(/\b([A-Z]{6}[0-9A-Z]{2}[A-Z][0-9A-Z]{2}[A-Z][0-9A-Z]{3}[A-Z])\b/)
  return match?.[1] || ''
}

function coercePstCertificate(value: unknown): PstCertificate | null {
  const root = asRecord(value)
  const record = asRecord(root.certificato_windows_selezionato || root.certificato || root)
  const thumbprint = asText(record.thumbprint)
  if (!thumbprint) return null
  return {
    thumbprint,
    soggetto: asText(record.soggetto || record.subject || record.soggetto_completo),
    emittente: asText(record.emittente || record.issuer || record.emittente_completo),
    scadenza: asText(record.scadenza),
    tokenSlot: asText(record.tokenSlot || record.token_slot),
    codiceFiscale: extractItalianFiscalCode(
      record.codice_fiscale
      || record.codiceFiscale
      || record.codice_fiscale_avvocato
      || `${asText(record.soggetto)} ${asText(record.soggetto_completo)}`,
    ),
  }
}

function certificateMatchesPstPreferences(cert: PstCertificate | null, prefs: JsonRecord, status: JsonRecord): cert is PstCertificate {
  if (!cert?.thumbprint) return false
  const preferCf = extractItalianFiscalCode(prefs.prefer_cf || status.codice_fiscale_avvocato)
  if (!preferCf) return true
  const certText = `${cert.codiceFiscale} ${cert.soggetto}`.toUpperCase()
  return certText.includes(preferCf)
}

function statusHasPstCertificatePreference(status: JsonRecord): boolean {
  const prefs = asRecord(status.cert_preferences)
  return Boolean(extractItalianFiscalCode(prefs.prefer_cf || status.codice_fiscale_avvocato))
}

function loadPstSession(): PstSession | null {
  const saved = readStoredRecord(REACT_PST_SESSION_KEY)
  const sessionId = asText(saved?.sessionId || saved?.session_id)
  if (!sessionId) return null
  return {
    sessionId,
    tribunale: asText(saved?.tribunale),
    certThumbprint: asText(saved?.certThumbprint || saved?.cert_thumbprint),
    expiresAt: asNumber(saved?.expiresAt || saved?.expires_at),
  }
}

function storePstSession(session: PstSession | null) {
  writeStoredRecord(REACT_PST_SESSION_KEY, session ? {
    sessionId: session.sessionId,
    tribunale: session.tribunale,
    certThumbprint: session.certThumbprint,
    expiresAt: session.expiresAt,
  } : null)
}

function isPstSessionActive(session: PstSession | null, tribunale: string, cert: PstCertificate): session is PstSession {
  if (!session?.sessionId) return false
  if (session.expiresAt && session.expiresAt < Date.now()) return false
  const wantedTribunale = asText(tribunale)
  if (wantedTribunale && session.tribunale && wantedTribunale !== session.tribunale) return false
  const savedThumb = session.certThumbprint.toUpperCase()
  const currentThumb = cert.thumbprint.toUpperCase()
  if (savedThumb && currentThumb && savedThumb !== currentThumb) return false
  return true
}

function parsePstSessionExpiry(value: unknown, ttlSeconds: unknown): number {
  const numeric = Number(value ?? 0)
  if (Number.isFinite(numeric) && numeric > 0) {
    return numeric < 100000000000 ? numeric * 1000 : numeric
  }
  const parsedDate = Date.parse(asText(value))
  if (Number.isFinite(parsedDate)) return parsedDate
  const ttl = asNumber(ttlSeconds) || 900
  return Date.now() + ttl * 1000
}

function coercePstSessionFromPayload(
  value: unknown,
  tribunale: string,
  cert: PstCertificate,
): PstSession | null {
  const record = asRecord(value)
  const sessionId = asText(
    record.sessionId
    || record.session_id
    || record.pst_session_id
    || record.view_session_id
    || record.import_session_id,
  )
  if (!sessionId) return null
  const session: PstSession = {
    sessionId,
    tribunale: asText(record.tribunale || record.codice_ufficio || tribunale),
    certThumbprint: asText(record.certThumbprint || record.cert_thumbprint || record.cert_key || cert.thumbprint),
    expiresAt: parsePstSessionExpiry(
      record.expiresAt || record.expires_at || record.view_expires_at || record.import_expires_at,
      record.pst_session_ttl_seconds,
    ),
  }
  return isPstSessionActive(session, tribunale, cert) ? session : null
}

function acquisitionInitialFascicoloId(): string {
  const params = new URLSearchParams(window.location.search)
  return asText(
    params.get('id_fasc')
    || params.get('fascicolo_id')
    || params.get('target_fascicolo_id'),
  )
}

function ministerialProfileFromSchema(value: unknown): JsonRecord {
  const raw = normaliseSearch(asText(value))
  if (!raw) return {}
  if (raw.includes('cass') && raw.includes('penal')) {
    return {
      schema: 'cassazione penale',
      materia: 'Cassazione penale',
      registro: 'CASSPE',
      tipo_registro: 'CASSPE',
      quick_filter: 'cassazione penale',
      tabella_ministeriale: 'JPW_CASSPE',
      servizio_pst_preferito: 'JPW_CASSPE',
      registro_portale: 'CASSPE',
    }
  }
  if (raw.includes('cass') && raw.includes('civil')) {
    return {
      schema: 'cassazione civile',
      materia: 'Cassazione civile',
      registro: 'CASSCI',
      tipo_registro: 'CASSCI',
      quick_filter: 'cassazione civile',
      tabella_ministeriale: 'JPW_CASSCI',
      servizio_pst_preferito: 'JPW_CASSCI',
      registro_portale: 'CASSCI',
    }
  }
  if (raw.includes('lavor') || raw.includes('previd') || raw.includes('assistenz') || raw.includes('sicid_lavoro') || raw.includes('jpw_sil')) {
    return {
      schema: 'lavoro',
      materia: 'Lavoro e previdenza',
      registro: 'LAV',
      tipo_registro: 'LAV',
      quick_filter: 'lavoro',
      tabella_ministeriale: 'SICID_LAVORO',
      servizio_pst_preferito: raw.includes('silp') ? 'JPW_SILP_DISTR' : 'JPW_SIL_DISTR',
      registro_portale: 'LAV',
    }
  }
  if (raw.includes('volontar') || raw.includes('sivg')) {
    return {
      schema: 'volontaria',
      materia: 'Volontaria giurisdizione',
      registro: 'VG',
      tipo_registro: 'VG',
      quick_filter: 'volontaria',
      tabella_ministeriale: 'SICID_VOLONTARIA_GIURISDIZIONE',
      servizio_pst_preferito: 'JPW_SIVG',
      registro_portale: 'VG',
    }
  }
  if (raw.includes('simin')) {
    return {
      schema: 'minori',
      materia: 'Minorenni',
      registro: 'MIN',
      tipo_registro: 'MIN',
      quick_filter: 'minori',
      tabella_ministeriale: 'SICID_SIMIN',
      servizio_pst_preferito: 'JPW_SIMIN',
      registro_portale: 'MIN',
    }
  }
  if (raw.includes('minor') || raw.includes('minoren') || raw.includes('sicid_minori') || raw.includes('jpw_min')) {
    return {
      schema: 'minori',
      materia: 'Minorenni',
      registro: 'MIN',
      tipo_registro: 'MIN',
      quick_filter: 'minori',
      tabella_ministeriale: 'SICID_MINORI',
      servizio_pst_preferito: 'JPW_MIN',
      registro_portale: 'MIN',
    }
  }
  if (raw.includes('falliment') || raw.includes('concors')) {
    return {
      schema: 'procedure concorsuali',
      materia: 'Procedure concorsuali',
      registro: 'FALL',
      tipo_registro: 'FALL',
      quick_filter: 'procedure concorsuali',
      tabella_ministeriale: 'SIECIC_PROCEDURE_CONCORSUALI',
      servizio_pst_preferito: 'JPW_SIECIC',
      registro_portale: 'FALL',
    }
  }
  if (raw.includes('immobil') || raw.includes('pignor')) {
    return {
      schema: 'esecuzioni immobiliari',
      materia: 'Esecuzioni immobiliari',
      registro: 'ESIM',
      tipo_registro: 'ESIM',
      quick_filter: 'esecuzioni immobiliari',
      tabella_ministeriale: 'SIECIC_ESECUZIONI_IMMOBILIARI',
      servizio_pst_preferito: 'JPW_SIECIC',
      registro_portale: 'ESIM',
    }
  }
  if (raw.includes('mobil') || raw.includes('esecuz') || raw.includes('siecic')) {
    return {
      schema: 'esecuzioni mobiliari',
      materia: 'Esecuzioni mobiliari',
      registro: raw.includes('siecic') && !raw.includes('esecuz') ? 'SIECIC' : 'ESM',
      tipo_registro: raw.includes('siecic') && !raw.includes('esecuz') ? 'SIECIC' : 'ESM',
      quick_filter: 'esecuzioni mobiliari',
      tabella_ministeriale: 'SIECIC_ESECUZIONI_MOBILIARI',
      servizio_pst_preferito: 'JPW_SIECIC',
      registro_portale: raw.includes('siecic') && !raw.includes('esecuz') ? 'SIECIC' : 'ESM',
    }
  }
  if (raw.includes('giudice di pace') || raw.includes('sigp') || raw.includes('gdp')) {
    return {
      schema: 'giudice di pace',
      materia: 'Giudice di Pace',
      registro: 'GDP',
      tipo_registro: 'GDP',
      quick_filter: 'giudice di pace',
      tabella_ministeriale: 'SIGP_GIUDICE_DI_PACE',
      servizio_pst_preferito: 'JPW_SIGP',
      registro_portale: 'GDP',
    }
  }
  if (raw.includes('sicid') || raw.includes('civil') || raw.includes('rgn') || raw.includes('contenzioso')) {
    return {
      schema: 'civile',
      materia: 'Civile ordinario',
      registro: 'CC',
      tipo_registro: 'CC',
      quick_filter: 'civile',
      tabella_ministeriale: 'SICID_CONTENZIOSO_CIVILE',
      servizio_pst_preferito: 'JPW_SICID',
      registro_portale: 'CC',
    }
  }
  return {}
}

function acquisitionInitialQuery(): AcquisitionQuery {
  const params = new URLSearchParams(window.location.search)
  const documento = asText(params.get('documento') || params.get('documento_portale'))
  const rawSchema = asText(params.get('schema') || params.get('tabella') || params.get('tabella_ministeriale') || params.get('quick_filter'))
  const profile = ministerialProfileFromSchema(
    [
      params.get('servizio_pst_preferito'),
      params.get('servizio_pst'),
      params.get('registro_portale'),
      params.get('tabella_ministeriale'),
      rawSchema,
    ].filter(Boolean).join(' '),
  )
  const schema = asText(profile.schema || rawSchema)
  const materia = asText(params.get('materia') || schema || params.get('oggetto') || documento)
  const registro = asText(params.get('registro') || params.get('tipo_registro') || params.get('quick_filter') || schema)
  return {
    ufficio: asText(params.get('ufficio')),
    ufficioCodice: asText(params.get('ufficio_codice')),
    ufficioNome: asText(params.get('ufficio')),
    numero: asText(params.get('numero')),
    anno: asText(params.get('anno'), String(new Date().getFullYear())),
    assistito: asText(params.get('assistito')),
    controparte: asText(params.get('controparte')),
    cf: asText(params.get('cf') || params.get('codice_fiscale')),
    oggetto: asText(params.get('oggetto') || documento),
    materia,
    registro,
    schema,
    tabellaMinisteriale: asText(params.get('tabella_ministeriale') || profile.tabella_ministeriale),
    servizioPstPreferito: asText(params.get('servizio_pst_preferito') || params.get('servizio_pst') || profile.servizio_pst_preferito),
    registroPortale: asText(params.get('registro_portale') || profile.registro_portale),
    subProcedimento: asText(params.get('sub_procedimento')),
    idDfa: asText(params.get('id_dfa')),
    idFascicoloPortale: asText(params.get('id_fascicolo_portale')),
    ruoloPolisweb: asText(params.get('ruolo_polisweb') || params.get('ruolo'), 'AVV').toUpperCase(),
  }
}

function acquisitionTargetDocument(): AcquisitionTargetDocument {
  const params = new URLSearchParams(window.location.search)
  const singleRaw = asText(params.get('single_document')).toLowerCase()
  const noDuplicateRaw = asText(params.get('non_duplicare_documenti')).toLowerCase()
  return {
    singleDocument: ['1', 'true', 'si', 'sì'].includes(singleRaw),
    documento: asText(params.get('documento') || params.get('documento_portale')),
    idDocumento: asText(params.get('id_documento')),
    hash: asText(params.get('hash')).toLowerCase(),
    pecId: asText(params.get('pec_id')),
    tipoDocumento: asText(params.get('tipo_documento')),
    nonDuplicare: ['1', 'true', 'si', 'sì'].includes(noDuplicateRaw),
    faseSuccessiva: asText(params.get('fase_successiva')),
  }
}

function acquisitionTargetPayload(target: AcquisitionTargetDocument): JsonRecord {
  if (!target.singleDocument) return {}
  return {
    singleDocument: target.singleDocument,
    documento: target.documento,
    idDocumento: target.idDocumento,
    hash: target.hash,
    pecId: target.pecId,
    tipoDocumento: target.tipoDocumento,
    nonDuplicare: target.nonDuplicare,
    faseSuccessiva: target.faseSuccessiva,
  }
}

function ministerialSchemaFromQuery(query: AcquisitionQuery): string {
  const profile = ministerialProfileFromSchema(
    [
      query.servizioPstPreferito,
      query.tabellaMinisteriale,
      query.registroPortale,
      query.schema,
      query.registro,
      query.materia,
    ].filter(Boolean).join(' '),
  )
  return asText(profile.schema || query.schema)
}

function ministerialHintsFromQuery(query: AcquisitionQuery): JsonRecord {
  const schema = ministerialSchemaFromQuery(query)
  const profile = ministerialProfileFromSchema(
    [
      query.servizioPstPreferito,
      query.tabellaMinisteriale,
      query.registroPortale,
      schema,
      query.registro,
      query.materia,
    ].filter(Boolean).join(' '),
  )
  const resolvedSchema = asText(profile.schema || schema)
  const resolvedMateria = asText(query.materia || profile.materia || query.oggetto || resolvedSchema)
  const resolvedRegistro = asText(query.registro || profile.registro || resolvedSchema)
  return {
    materia: resolvedMateria,
    registro: resolvedRegistro,
    schema: resolvedSchema,
    tipo_registro: asText(profile.tipo_registro || resolvedRegistro),
    quick_filter: asText(profile.quick_filter || resolvedSchema),
    tabella_ministeriale: asText(query.tabellaMinisteriale || profile.tabella_ministeriale),
    servizio_pst_preferito: asText(query.servizioPstPreferito || profile.servizio_pst_preferito),
    registro_portale: asText(query.registroPortale || profile.registro_portale),
    ...(query.subProcedimento ? { sub_procedimento: query.subProcedimento } : {}),
    ...(query.idDfa ? { id_dfa: query.idDfa } : {}),
    ruolo_polisweb: asText(query.ruoloPolisweb, 'AVV').toUpperCase(),
  }
}

function queryWithMinisterialSchema(query: AcquisitionQuery, schemaValue: string): AcquisitionQuery {
  const profile = ministerialProfileFromSchema(schemaValue)
  if (!Object.keys(profile).length) return query
  return {
    ...query,
    schema: asText(profile.schema || schemaValue),
    registro: asText(profile.registro || schemaValue || query.registro),
    materia: asText(profile.materia || schemaValue || query.materia),
    tabellaMinisteriale: asText(profile.tabella_ministeriale),
    servizioPstPreferito: asText(profile.servizio_pst_preferito),
    registroPortale: asText(profile.registro_portale),
  }
}

function rememberPstMinisterialProfile(query: AcquisitionQuery, source = 'wizard'): void {
  try {
    const key = pstMinisterialProfileCacheKey(query)
    if (!key) return
    const profile = ministerialHintsFromQuery(query)
    if (!asText(profile.schema || profile.tabella_ministeriale || profile.servizio_pst_preferito)) return
    const records = asRecord(JSON.parse(window.localStorage?.getItem(REACT_PST_MINISTERIAL_PROFILE_KEY) || '{}'))
    records[key] = {
      ...profile,
      ufficio: query.ufficioNome || query.ufficio,
      ufficio_codice: query.ufficioCodice,
      numero: query.numero,
      anno: query.anno,
      source,
      updated_at: new Date().toISOString(),
    }
    window.localStorage?.setItem(REACT_PST_MINISTERIAL_PROFILE_KEY, JSON.stringify(records))
  } catch {
    // Cache locale solo operativa: non deve mai bloccare il wizard.
  }
}

function acquisitionInitialMappingMode(targetFascicoloId = acquisitionInitialFascicoloId()): AcquisitionMapping['mode'] {
  const params = new URLSearchParams(window.location.search)
  const requestedMode = asText(params.get('mode')).toLowerCase()
  if (requestedMode === 'attach_existing' || requestedMode === 'update_existing') return 'update_existing'
  if (requestedMode === 'create_new' && !targetFascicoloId) return 'create_new'
  return targetFascicoloId ? 'update_existing' : 'create_new'
}

function isPstSessionExpiredError(error: unknown): boolean {
  const text = String(error instanceof Error ? error.message : error || '')
  return text.includes('session_expired') || text.includes('Sessione accesso PST scaduta') || text.includes('riaprire il canale autenticato')
}

function italianDate(value: unknown): string {
  const raw = asText(value)
  if (!raw) return 'n.d.'
  const iso = raw.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2}))?/)
  if (iso) {
    const [, year, month, day, hour, minute] = iso
    return hour && minute ? `${day}/${month}/${year} ${hour}:${minute}` : `${day}/${month}/${year}`
  }
  return raw
}

function portalFromSurface(surfaceId: TelematicoSurfaceId, data: TelematicoSurfaceData): 'pst' | 'pdp' | 'pat' | 'ptt' | '' {
  const fromPayload = data.surface.portal
  if (fromPayload === 'pst' || fromPayload === 'pdp' || fromPayload === 'pat' || fromPayload === 'ptt') return fromPayload
  return surfacePortals[surfaceId] || ''
}

function isAcquisitionPath(portal: string): boolean {
  if (!portal) return false
  const route = normalizeAppPath(window.location.pathname)
  if (portal === 'ptt' && (route === '/portali/sigit/acquisizione' || route.startsWith('/portali/sigit/acquisizione/'))) return true
  return route === `/portali/${portal}/acquisizione` || route.startsWith(`/portali/${portal}/acquisizione/`)
}

function formatGeneratedAt(value: string) {
  if (!value) return ''
  const fallback = value.replace(/^(\d{2}\/\d{2}\/\d{4}),\s*(\d{2}:\d{2})$/, '$1 $2')
  return formatDateTimeIt(value, fallback)
}

const OFFICE_TYPE_LABELS: Record<string, string> = {
  TRIBUNALE: 'Tribunale',
  CORTE_APPELLO: "Corte d'Appello",
  PROCURA: 'Procura della Repubblica',
  PROCURA_GENERALE: 'Procura Generale',
  CORTE_CASSAZIONE: 'Corte di Cassazione',
  TM: 'Tribunale per i Minorenni',
  SORVEGLIANZA: 'Tribunale di Sorveglianza',
  CORTE_ASSISE: "Corte d'Assise",
  CORTE_APPELLO_SEZIONE: "Sezione di Corte d'Appello",
  GDP: 'Giudice di Pace',
  UNEP: 'UNEP',
  TAR: 'TAR',
  CDS: 'Consiglio di Stato',
  CGARS: 'Consiglio di Giustizia Amministrativa',
  CGT: 'Corte di Giustizia Tributaria di secondo grado',
  CPT: 'Corte di Giustizia Tributaria di primo grado',
}

function officeTypeLabel(value: string): string {
  const normalized = asText(value).toUpperCase()
  return OFFICE_TYPE_LABELS[normalized] || normalized.replaceAll('_', ' ')
}

function officeSuggestionDetails(office: OfficeRow): string {
  const seen = new Set<string>()
  return [
    officeTypeLabel(office.tipo),
    office.distretto,
    office.comune || office.provincia,
    office.codice || office.codiceMinistero,
  ]
    .map((value) => asText(value))
    .filter((value) => {
      if (!value) return false
      const key = value.toLocaleLowerCase('it-IT')
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
    .join(' - ')
}

function linkKindLabel(kind: string) {
  const labels: Record<string, string> = {
    react: 'Operativo',
    operativo: 'Modulo',
    esterno: 'Esterno',
    download: 'Download',
    api: 'Servizio',
    link: 'Link',
  }
  return labels[kind] || 'Link'
}

function sameOriginUrl(href: string): URL | null {
  try {
    const url = new URL(href, window.location.origin)
    return url.origin === window.location.origin ? url : null
  } catch {
    return null
  }
}

function normalizeAppPath(pathname: string): string {
  const clean = pathname.replace(/\/+$/, '').toLowerCase() || '/'
  return clean.startsWith('/app-v2/') ? clean.slice('/app-v2'.length) || '/' : clean
}

function isSameSurfaceAction(surfaceId: TelematicoSurfaceId, action: SurfaceAction): boolean {
  if (action.method === 'POST' || action.external) return false
  const url = sameOriginUrl(action.href)
  if (!url) return false
  const actionPath = normalizeAppPath(url.pathname)
  const currentSurfacePath = normalizeAppPath(surfaceAppPaths[surfaceId])
  const aliases: Partial<Record<TelematicoSurfaceId, string[]>> = {
    polisweb: ['/polisweb', '/pst', '/portali/pst', '/portali/pst/acquisizione'],
    pdp: ['/pdp', '/portali/pdp', '/portali/pdp/acquisizione'],
    pat: ['/pat', '/portali/pat', '/portali/pat/acquisizione'],
    ptt: ['/ptt', '/sigit', '/portali/ptt', '/portali/sigit', '/portali/ptt/acquisizione', '/portali/sigit/acquisizione'],
  }
  return actionPath === currentSurfacePath || Boolean(aliases[surfaceId]?.some((alias) => actionPath === alias || actionPath.startsWith(`${alias}/`)))
}

function scrollToSurfaceTarget(targetId: string) {
  const target = document.getElementById(targetId)
  if (!target) return
  const topbar = document.querySelector<HTMLElement>('.iu-topbar')
  const offset = (topbar?.getBoundingClientRect().height || 76) + 18
  const top = Math.max(0, target.getBoundingClientRect().top + window.scrollY - offset)
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  window.scrollTo({ top, behavior: reducedMotion ? 'auto' : 'smooth' })
}

function statToneClass(tone: Tone) {
  return `iu-tel-surface-stat iu-tel-surface-stat--${tone}`
}

function Stat({ label, value, tone = 'primary', icon }:{ label:string; value:number|string; tone?:Tone; icon:ReactNode }) {
  return (
    <article className={statToneClass(tone)}>
      <div>{icon}</div>
      <span>{label}</span>
      <strong>{value}</strong>
    </article>
  )
}

function ActionLink({
  action,
  onPost,
  onNavigate,
}:{
  action:SurfaceAction
  onPost:(action:SurfaceAction)=>void
  onNavigate:(event: MouseEvent<HTMLAnchorElement>, action:SurfaceAction)=>void
}) {
  if (action.method === 'POST') {
    return (
      <button type="button" onClick={() => onPost(action)}>
        <RefreshCw size={15}/> {action.label}
      </button>
    )
  }
  return (
    <a href={action.href} onClick={(event) => onNavigate(event, action)} target={action.external ? '_blank' : undefined} rel={action.external ? 'noreferrer' : undefined}>
      {action.external ? <ExternalLink size={15}/> : <ArrowRight size={15}/>} {action.label}
    </a>
  )
}

function OperationCard({
  card,
  selected,
  onPost,
  onNavigate,
}:{
  card:SurfaceCard
  selected:boolean
  onPost:(action:SurfaceAction)=>void
  onNavigate:(event: MouseEvent<HTMLAnchorElement>, card:SurfaceCard, action:SurfaceAction)=>void
}) {
  const Icon = iconMap[card.icon] || ClipboardCheck
  return (
    <article className={`iu-tel-op-card iu-tel-op-card--${card.tone} ${selected ? 'is-selected' : ''}`}>
      <header>
        <div><Icon size={20}/></div>
        <span>{card.title}</span>
      </header>
      <p>{card.body}</p>
      {card.metrics.length ? (
        <dl>
          {card.metrics.map((metric) => (
            <div key={metric.label}>
              <dt>{metric.label}</dt>
              <dd>{metric.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {card.actions.length ? (
        <footer>
          {card.actions.map((action) => (
            <ActionLink
              action={action}
              onPost={onPost}
              onNavigate={(event, selectedAction) => onNavigate(event, card, selectedAction)}
              key={action.id}
            />
          ))}
        </footer>
      ) : null}
    </article>
  )
}

function ActiveOperationPanel({
  surfaceId,
  title,
  card,
  action,
  onLex,
}:{
  surfaceId: TelematicoSurfaceId
  title:string
  card:SurfaceCard
  action:SurfaceAction
  onLex:()=>void
}) {
  const Icon = iconMap[card.icon] || ClipboardCheck
  const checklistHref = surfaceId === 'checklist' ? surfaceAppPaths.checklist : `${surfaceAppPaths[surfaceId]}#checklist-operativa`
  return (
    <section id="operazione-attiva" className={`iu-tel-active-op iu-tel-active-op--${card.tone}`}>
      <div className="iu-tel-active-op__icon"><Icon size={23}/></div>
      <div className="iu-tel-active-op__copy">
        <span>Operazione pronta</span>
        <h2>{action.label || card.title}</h2>
        <p>{card.body}</p>
        <dl>
          <div><dt>Superficie</dt><dd>{title}</dd></div>
          <div><dt>Modalità</dt><dd>Operativa</dd></div>
          <div><dt>Canale</dt><dd>{surfaceId === 'polisweb' ? 'PST / PolisWeb' : surfaceId.toUpperCase()}</dd></div>
        </dl>
      </div>
      <div className="iu-tel-active-op__actions">
        <a href="/fascicoli">Scegli fascicolo</a>
        <a href={checklistHref}>Controlli</a>
        <button type="button" onClick={onLex}>Chiedi a Lex</button>
      </div>
    </section>
  )
}

function ChecklistPanel({
  groups,
  surfaceId,
}:{
  groups: ChecklistGroup[]
  surfaceId: TelematicoSurfaceId
}) {
  const storagePrefix = `iusentra.telematico.${surfaceId}.check.`
  const [checked, setChecked] = useState<Record<string, boolean>>({})

  useEffect(() => {
    const next: Record<string, boolean> = {}
    groups.forEach((group) => {
      group.items.forEach((item) => {
        next[item.id] = window.localStorage.getItem(`${storagePrefix}${item.id}`) === '1'
      })
    })
    setChecked(next)
  }, [groups, storagePrefix])

  const total = groups.reduce((sum, group) => sum + group.items.length, 0)
  const done = Object.values(checked).filter(Boolean).length
  if (!groups.length) return null

  return (
    <section id="checklist-operativa" className="iu-tel-anchor-target">
      <Panel title="Checklist operativa" subtitle="Le spunte restano salvate sulla postazione in uso" icon={<ClipboardCheck size={17}/>} count={`${done}/${total}`}>
        <div className="iu-tel-checklist">
          {groups.map((group) => (
            <section key={group.id}>
              <h3>{group.title}</h3>
              {group.items.map((item) => {
                const itemId = `${surfaceId}-${group.id}-${item.id}`
                return (
                  <label className="iu-tel-check-item" htmlFor={itemId} key={item.id}>
                    <input
                      id={itemId}
                      type="checkbox"
                      checked={Boolean(checked[item.id])}
                      onChange={(event) => {
                        const value = event.currentTarget.checked
                        setChecked((current) => ({ ...current, [item.id]: value }))
                        window.localStorage.setItem(`${storagePrefix}${item.id}`, value ? '1' : '0')
                      }}
                    />
                    <span>
                      <strong>{item.label}</strong>
                      <small>{item.description}</small>
                    </span>
                    {item.critical ? <Badge tone="danger">Critico</Badge> : null}
                  </label>
                )
              })}
            </section>
          ))}
        </div>
      </Panel>
    </section>
  )
}

function ControlList({ title, items, empty }:{ title:string; items:TelematicoSurfaceData['controlTower']['warnings']; empty:string }) {
  return (
    <Panel title={title} icon={<ShieldCheck size={17}/>} count={items.length}>
      {items.length ? (
        <div className="iu-tel-surface-list">
          {items.map((item) => (
            <a href={item.href} key={item.id}>
              <Badge tone={item.tone}>{item.badge}</Badge>
              <div>
                <strong>{item.title}</strong>
                <span>{item.subtitle}</span>
              </div>
            </a>
          ))}
        </div>
      ) : <p className="iu-empty">{empty}</p>}
    </Panel>
  )
}

function CasesPanel({ data }:{ data:TelematicoSurfaceData }) {
  return (
    <Panel title="Pratiche collegate" subtitle="Fascicoli e import del canale" icon={<FolderOpen size={17}/>} count={data.recentCases.length}>
      {data.recentCases.length ? (
        <div className="iu-tel-surface-cases">
          {data.recentCases.map((item) => (
            <a href={item.href} key={item.id}>
              <Badge tone={item.tone}>{item.portalLabel}</Badge>
              <div>
                <strong>{item.title}</strong>
                <span>{item.subtitle}</span>
                <small>{item.subject || 'Oggetto non indicato'}</small>
              </div>
              <em>{item.documentsCount === 1 ? '1 documento' : `${item.documentsCount} documenti`}</em>
            </a>
          ))}
        </div>
      ) : <p className="iu-empty">Nessuna pratica collegata a questa pagina.</p>}
    </Panel>
  )
}

function mergeAcquisitionEvents(
  serverEvents: TelematicoSurfaceData['recentEvents'],
  localEvents: AcquisitionHistoryEvent[],
): AcquisitionHistoryEvent[] {
  const seen = new Set<string>()
  return [...localEvents, ...serverEvents].filter((event) => {
    const key = `${event.href}|${event.title}|${event.timestamp}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  }).slice(0, 14)
}

function EventsPanel({ data, localEvents = [] }:{ data:TelematicoSurfaceData; localEvents?: AcquisitionHistoryEvent[] }) {
  const events = mergeAcquisitionEvents(data.recentEvents, localEvents)
  return (
    <Panel title="Cronologia" subtitle="Import, esiti e azioni recenti" icon={<RefreshCw size={17}/>} count={events.length}>
      {events.length ? (
        <div className="iu-tel-surface-events">
          {events.map((item) => (
            <a href={item.href} key={item.id} className={item.local ? 'is-retry-event' : undefined}>
              <Badge tone={item.tone}>{item.badge || 'Evento'}</Badge>
              <div>
                <strong>{item.title}</strong>
                <span>{userFacingTelematicoText(item.subtitle)}</span>
                <time>{acquisitionEventTimestampLabel(item.timestamp)}</time>
              </div>
              {item.local ? <em>Riprova</em> : null}
            </a>
          ))}
        </div>
      ) : <p className="iu-empty">Nessun evento telematico recente.</p>}
    </Panel>
  )
}

function AcquisitionProgressView({ progress }: { progress: ImportProgress }) {
  if (!(progress.active || progress.phase || progress.failures.length)) return null
  const phase = progress.phase || (progress.active ? 'Operazione in corso' : 'Operazione non avviata')
  const current = progress.current || (progress.active ? 'Preparazione dati' : 'Controllo fermo')
  const documentDownload = /scaricamento documenti dal pst|documenti ricevuti|scaricamento non completato/i.test(phase)
  const summary = progress.total
    ? `${progress.completed}/${progress.total} ${documentDownload ? 'documenti elaborati' : 'passaggi'}`
    : progress.active
      ? 'Operazione in corso'
      : 'Nessun passaggio avviato'
  return (
    <div className="iu-tel-acq-progress" aria-live="polite">
      <div>
        <strong>{phase}</strong>
        <span>{current}</span>
        <small>{summary}</small>
      </div>
      {progress.active ? <progress aria-label={documentDownload ? 'Avanzamento scaricamento documenti PST' : 'Avanzamento acquisizione'} value={progress.total ? progress.completed : undefined} max={progress.total || undefined}/> : null}
      {progress.failures.length ? (
        <ul>
          {progress.failures.slice(0, 5).map((failure) => <li key={failure}>{failure}</li>)}
        </ul>
      ) : null}
    </div>
  )
}

function certificateTone(office: OfficeRow): Tone {
  if (!office.certificatoCifratura.richiesto) return 'neutral'
  if (office.certificatoCifratura.verificato) return 'success'
  return office.certificatoCifratura.presente ? 'warning' : 'danger'
}

function certificateLabel(office: OfficeRow): string {
  const cert = office.certificatoCifratura
  if (!cert.richiesto) return 'Non richiesto'
  if (cert.verificato) return 'Certificato verificato'
  if (cert.presente) return 'Certificato da validare'
  return 'Certificato da acquisire'
}

// Denominazioni per esteso dei tipi di ufficio (codici di pct/uffici_giudiziari.TIPI_UFFICIO).
// Corti di giustizia tributaria di primo e secondo grado: denominazione introdotta dalla L. 130/2022, art. 1.
const TIPO_UFFICIO_ETICHETTE: Record<string, string> = {
  TRIBUNALE: 'Tribunale',
  CORTE_APPELLO: "Corte d'Appello",
  CORTE_APPELLO_SEZIONE: "Sezione distaccata di Corte d'Appello",
  PROCURA: 'Procura della Repubblica',
  PROCURA_GENERALE: 'Procura Generale',
  CORTE_CASSAZIONE: 'Corte di Cassazione',
  TM: 'Tribunale per i Minorenni',
  SORVEGLIANZA: 'Tribunale di Sorveglianza',
  CORTE_ASSISE: "Corte d'Assise",
  GDP: 'Giudice di Pace',
  UNEP: 'UNEP',
  TAR: 'TAR',
  CDS: 'Consiglio di Stato',
  CGARS: 'Consiglio di Giustizia Amministrativa per la Regione Siciliana',
  CGT: 'Corte di giustizia tributaria di secondo grado',
  CPT: 'Corte di giustizia tributaria di primo grado',
}

function OfficeDirectory({ data }:{ data:TelematicoSurfaceData }) {
  const [params] = useState(() => new URLSearchParams(window.location.search))
  const [query, setQuery] = useState(() => (params.get('q') || '').slice(0, 160))
  const [requestedType, setTypeFilter] = useState(() => params.get('tipo') || 'tutti')
  const [copied, setCopied] = useState('')
  const types = useMemo(() => ['tutti', ...Object.keys(data.officeSummary.perType || {}).sort()], [data.officeSummary.perType])
  const typeFilter = types.includes(requestedType) ? requestedType : 'tutti'
  const certificateSummary = data.officeSummary.certificates
  const offices = useMemo(() => {
    const needle = normaliseSearch(query)
    return data.offices.filter((office) => {
      const haystack = normaliseSearch([
        office.nome,
        office.codice,
        office.codiceMinistero,
        office.pec,
        office.tipo,
        office.distretto,
        office.comune,
        office.provincia,
        office.nomeCertificatoCifra,
        office.certificatoMimetype,
        office.certificatoCifratura.codiceUfficio,
        office.certificatoCifratura.stato,
        office.certificatoCifratura.nomeCertificatoCifra,
      ].join(' '))
      const typeOk = typeFilter === 'tutti' || office.tipo === typeFilter
      return typeOk && (!needle || haystack.includes(needle))
    }).slice(0, 80)
  }, [data.offices, query, typeFilter])

  const copyPec = async (office: OfficeRow) => {
    if (!office.pec) return
    try {
      await navigator.clipboard.writeText(office.pec)
      setCopied(office.id)
      window.setTimeout(() => setCopied(''), 1400)
    } catch {
      setCopied('')
    }
  }

  return (
    <section className="iu-tel-offices">
      <header>
        <div>
          <span>Elenco uffici</span>
          <h2>Tribunali e indirizzi PEC</h2>
          <p>{certificateSummary.present} certificati associati su {certificateSummary.required} uffici con protezione deposito.</p>
        </div>
        <div className="iu-tel-offices__tools" aria-label="Filtri elenco uffici">
          <label><Search size={16}/><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Cerca ufficio, PEC o distretto..."/></label>
          <select value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)} aria-label="Filtra tipo ufficio">
            {types.map((type) => <option value={type} key={type}>{type === 'tutti' ? 'Tutti i tipi' : TIPO_UFFICIO_ETICHETTE[type] || type}</option>)}
          </select>
        </div>
      </header>
      <div className="iu-tel-office-list">
        {offices.map((office) => (
          <article key={office.id}>
            <div>
              <Badge tone="primary">{TIPO_UFFICIO_ETICHETTE[office.tipo] || office.tipo || 'Ufficio'}</Badge>
              <Badge tone={certificateTone(office)}>{certificateLabel(office)}</Badge>
              <strong>{office.nome}</strong>
              <span>{[office.distretto, office.comune || office.provincia].filter(Boolean).join(' - ')}</span>
              <small className="iu-tel-office-cert">
                <ShieldCheck size={14}/>
                {office.certificatoCifratura.richiesto
                  ? [
                      office.certificatoCifratura.verificato ? 'Certificato ufficio verificato' : office.certificatoCifratura.presente ? 'Certificato ufficio da validare' : 'Certificato ufficio da acquisire',
                      office.certificatoCifratura.notValidAfter ? `valido fino al ${formatGeneratedAt(office.certificatoCifratura.notValidAfter)}` : '',
                    ].filter(Boolean).join(' - ')
                  : 'Protezione deposito non richiesta'}
              </small>
            </div>
            <button type="button" onClick={() => copyPec(office)} disabled={!office.pec}>
              <Copy size={15}/> {office.pec ? (copied === office.id ? 'Copiata' : office.pec) : 'PEC assente'}
            </button>
          </article>
        ))}
      </div>
    </section>
  )
}

function LinksPanel({ data }:{ data:TelematicoSurfaceData }) {
  return (
    <Panel title="Collegamenti rapidi" icon={<ExternalLink size={17}/>} count={data.links.length}>
      <div className="iu-tel-surface-links">
        {data.links.map((link) => (
          <a href={link.href} key={`${link.kind}-${link.href}`}>
            <span>{linkKindLabel(link.kind)}</span>
            <strong>{link.label}</strong>
            <ArrowRight size={15}/>
          </a>
        ))}
      </div>
    </Panel>
  )
}

function SurfaceSidePanels({ data }:{ data:TelematicoSurfaceData }) {
  return (
    <>
      <ControlList title="Esiti in attesa" items={data.controlTower.pendingOutcomes} empty="Nessun esito in attesa."/>
      <ControlList title="Import incompleti" items={data.controlTower.incompleteImports} empty="Nessun import incompleto."/>
      <ControlList title="Controlli predeposito" items={[...data.controlTower.blockedCases, ...data.controlTower.predeposito]} empty="Nessun blocco predeposito."/>
      <LinksPanel data={data}/>
    </>
  )
}

function LexPanel({ data }:{ data:TelematicoSurfaceData }) {
  return (
    <Panel title="Suggerimenti Lex AI" icon={<Sparkles size={17}/>} count={data.lexSuggestions.length}>
      {data.lexSuggestions.length ? (
        <div className="iu-tel-surface-lex">
          {data.lexSuggestions.map((item) => <span key={item}><Sparkles size={15}/>{item}</span>)}
        </div>
      ) : <p className="iu-empty">Lex non segnala ulteriori priorità su questa pagina.</p>}
    </Panel>
  )
}

const PAT_DOCUMENT_ROLE_LABELS: Record<PatDocumentRole, string> = {
  atto_principale: 'Atto principale',
  procura: 'Procura',
  notifica: 'Notifica o relata',
  ricevuta_pagamento: 'Ricevuta pagamento',
  allegato: 'Allegato',
}

const PAT_DOCUMENT_ROLES = Object.entries(PAT_DOCUMENT_ROLE_LABELS) as Array<[PatDocumentRole, string]>

function normalisePatDocumentRole(value: string): PatDocumentRole {
  if (value === 'atto_principale' || value === 'procura' || value === 'notifica' || value === 'ricevuta_pagamento' || value === 'allegato') {
    return value
  }
  return 'allegato'
}

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${Math.round(bytes)} B`
  const kb = bytes / 1024
  if (kb < 1024) return `${kb.toFixed(kb >= 10 ? 0 : 1)} KB`
  const mb = kb / 1024
  return `${mb.toFixed(mb >= 10 ? 0 : 1)} MB`
}

function PatProcedureWorkspace({ data }:{ data:TelematicoSurfaceData }) {
  const procedure = data.patProcedure
  const [moduleQuery, setModuleQuery] = useState('')
  const [selectedDepositId, setSelectedDepositId] = useState('')
  const [selectedModuleId, setSelectedModuleId] = useState('')
  const [selectedFascicoloId, setSelectedFascicoloId] = useState('')
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([])
  const [documentRoles, setDocumentRoles] = useState<Record<string, PatDocumentRole>>({})
  const [documentSignatureRequired, setDocumentSignatureRequired] = useState<Record<string, boolean>>({})
  const [draftValues, setDraftValues] = useState<Record<string, string>>({})
  const [xfaValues, setXfaValues] = useState<Record<string, string>>({})
  const [xfaRowCounts, setXfaRowCounts] = useState<Record<string, number>>({})
  const [prefillMatters, setPrefillMatters] = useState<PatPrefillMatter[]>([])
  const [prefillBusy, setPrefillBusy] = useState(false)
  useBusyActivity(prefillBusy, 'Caricamento dei dati per la compilazione…')
  const [prefillMessage, setPrefillMessage] = useState('')
  const [pdfBusy, setPdfBusy] = useState(false)
  useBusyActivity(pdfBusy, 'Preparazione dell’anteprima del modulo…')
  const [pdfPreviewUrl, setPdfPreviewUrl] = useState('')
  const [anteprimaModulo, setAnteprimaModulo] = useState<AnteprimaModuloPat | null>(null)
  const [pdfDownloadUrl, setPdfDownloadUrl] = useState('')
  const [pdfFileName, setPdfFileName] = useState('')
  const [pdfSizeLabel, setPdfSizeLabel] = useState('')
  const [draftMessage, setDraftMessage] = useState('')
  const [previewDocument, setPreviewDocument] = useState<PatFascicoloDocument | null>(null)
  const [portalSessionStarted, setPortalSessionStarted] = useState(false)
  const [portalSession, setPortalSession] = useState<AssistantSession | null>(null)
  const [portalSessionBusy, setPortalSessionBusy] = useState<'start' | 'collect' | 'close' | ''>('')
  useBusyActivity(Boolean(portalSessionBusy), 'Aggiornamento della sessione del portale…')
  const [portalSessionMessage, setPortalSessionMessage] = useState('')
  const activeDeposit = useMemo(() => {
    const items = procedure?.formwebDeposits || []
    return items.find((deposit) => deposit.id === selectedDepositId) || items[0] || null
  }, [procedure, selectedDepositId])
  const activeModule = useMemo(() => {
    const items = procedure?.modules || []
    const moduleId = selectedModuleId || activeDeposit?.moduleId || ''
    return items.find((module) => module.id === moduleId) || items[0] || null
  }, [procedure, selectedModuleId, activeDeposit?.moduleId])
  const modules = useMemo(() => {
    const items = procedure?.modules || []
    const needle = normaliseSearch(moduleQuery)
    if (!needle) return items
    return items.filter((module) => normaliseSearch([
      module.title,
      module.version,
      module.formwebTypes.join(' '),
      module.recommendedFor.join(' '),
      module.requiredData.join(' '),
      module.attachments.join(' '),
      module.keywords.join(' '),
    ].join(' ')).includes(needle))
  }, [procedure, moduleQuery])
  const depositsByModule = useMemo(() => {
    const map = new Map<string, string[]>()
    ;(procedure?.formwebDeposits || []).forEach((deposit) => {
      const current = map.get(deposit.moduleId) || []
      current.push(deposit.title)
      map.set(deposit.moduleId, current)
    })
    return map
  }, [procedure])
  const selectedPrefillMatter = useMemo(() => (
    prefillMatters.find((item) => item.id === selectedFascicoloId) || null
  ), [prefillMatters, selectedFascicoloId])
  const selectedPatDocuments = useMemo(() => {
    const docs = selectedPrefillMatter?.documents || []
    const selected = new Set(selectedDocumentIds)
    return docs.filter((doc) => selected.has(doc.id))
  }, [selectedPrefillMatter, selectedDocumentIds])
  const documentSelectionLimit = procedure?.limits.formweb.maxFiles || 50
  const selectedMatterDocuments = selectedPrefillMatter?.documents || []
  const selectedMatterDocumentsOverFileLimit = selectedMatterDocuments.length > documentSelectionLimit
  const unselectedMatterDocumentsCount = selectedMatterDocuments.filter((doc) => !selectedDocumentIds.includes(doc.id)).length
  const selectedDocumentsSizeMb = selectedPatDocuments.reduce((total, doc) => total + doc.sizeBytes, 0) / (1024 * 1024)
  const selectedDocumentsOverLimit = selectedPatDocuments.length > documentSelectionLimit
    || selectedDocumentsSizeMb > (procedure?.limits.formweb.maxTotalSizeMb || 300)
    || selectedPatDocuments.some((doc) => (doc.sizeBytes / (1024 * 1024)) > (procedure?.limits.formweb.maxSingleFileSizeMb || 300))
  const requiredFields = useMemo(
    () => (activeModule?.fillableFields || []).filter((field) => field.required),
    [activeModule],
  )
  const missingRequiredFields = useMemo(
    () => requiredFields.filter((field) => !draftValues[field.id]?.trim()),
    [requiredFields, draftValues],
  )
  const requiredCompletion = `${Math.max(0, requiredFields.length - missingRequiredFields.length)}/${requiredFields.length}`
  const activeXfaSections = useMemo(
    () => (activeModule?.xfaSchema.sections || []).filter((section) => section.fields.length || section.actions.length),
    [activeModule],
  )
  const activeXfaBoundFieldIds = useMemo(() => {
    const ids = new Set<string>()
    activeXfaSections.forEach((section) => {
      section.fields.forEach((field) => {
        if (field.bindingFieldId) ids.add(field.bindingFieldId)
      })
    })
    return ids
  }, [activeXfaSections])
  const unmappedModuleFields = useMemo(
    () => (activeModule?.fillableFields || []).filter((field) => !activeXfaBoundFieldIds.has(field.id)),
    [activeModule, activeXfaBoundFieldIds],
  )
  const activeXfaFieldCount = activeModule?.xfaSchema.fieldCount || activeModule?.fillableFields.length || 0
  const activeXfaRawFieldCount = activeModule?.xfaSchema.rawFieldCount || activeXfaFieldCount
  const activeXfaOperationalFieldCount = activeModule?.xfaSchema.operationalFieldCount || activeXfaFieldCount

  useEffect(() => {
    if (!procedure) return
    setSelectedDepositId((current) => (
      current && procedure.formwebDeposits.some((deposit) => deposit.id === current)
        ? current
        : procedure.formwebDeposits[0]?.id || ''
    ))
    setSelectedModuleId((current) => (
      current && procedure.modules.some((module) => module.id === current)
        ? current
        : procedure.formwebDeposits[0]?.moduleId || procedure.modules[0]?.id || ''
    ))
  }, [procedure])

  useEffect(() => {
    setXfaRowCounts({})
  }, [activeModule?.id])

  useEffect(() => {
    if (!procedure) return
    let cancelled = false
    const loadPrefill = async () => {
      setPrefillBusy(true)
      setPrefillMessage('Carico fascicoli e anagrafiche da IUSENTRA...')
      try {
        const response = await fetch('/api/v1/ui/pat/moduli/prefill', {
          method: 'GET',
          credentials: 'same-origin',
          headers: { Accept: 'application/json' },
        })
        const payload = asRecord(await response.json().catch(() => ({})))
        if (!response.ok || payload.ok === false) {
          throw new Error(asText(payload.errore || payload.message, 'Dati fascicolo non disponibili.'))
        }
        const matters = asList(payload.matters).map((item) => {
          const row = asRecord(item)
          const fieldsRaw = asRecord(row.fields)
          const fields: Record<string, string> = {}
          Object.entries(fieldsRaw).forEach(([key, value]) => {
            fields[key] = asText(value)
          })
          const documents = asList(row.documents).map((docRaw) => {
            const doc = asRecord(docRaw)
            return {
              id: asText(doc.id),
              name: asText(doc.name, 'Documento'),
              type: asText(doc.type, 'Documento'),
              sizeBytes: asNumber(doc.sizeBytes),
              sizeLabel: asText(doc.sizeLabel),
              signed: Boolean(doc.signed),
              suggestedRole: normalisePatDocumentRole(asText(doc.suggestedRole)),
              uploadedAt: asText(doc.uploadedAt),
              documentDate: asText(doc.documentDate),
              source: asText(doc.source),
              previewUrl: asText(doc.previewUrl),
              downloadUrl: asText(doc.downloadUrl),
            }
          }).filter((doc) => doc.id)
          return {
            id: asText(row.id),
            title: asText(row.title, 'Fascicolo'),
            subtitle: asText(row.subtitle),
            rg: asText(row.rg),
            office: asText(row.office),
            client: asText(row.client),
            counterparty: asText(row.counterparty),
            source: asText(row.source, 'repository IUSENTRA'),
            fields,
            documents,
            documentsSummary: asText(row.documentsSummary, `${documents.length} documenti disponibili nel fascicolo`),
            warnings: asList(row.warnings).map((warning) => asText(warning)).filter(Boolean),
          }
        }).filter((item) => item.id)
        if (cancelled) return
        setPrefillMatters(matters)
        setPrefillMessage(matters.length ? `${matters.length} fascicoli disponibili per la precompilazione.` : 'Nessun fascicolo attivo disponibile per la precompilazione.')
      } catch (error: unknown) {
        if (cancelled) return
        setPrefillMatters([])
        setPrefillMessage(asText(error instanceof Error ? error.message : error, 'Precompilazione non disponibile.'))
      } finally {
        if (!cancelled) setPrefillBusy(false)
      }
    }
    void loadPrefill()
    return () => { cancelled = true }
  }, [procedure])

  useEffect(() => () => {
    if (pdfPreviewUrl.startsWith('blob:')) URL.revokeObjectURL(pdfPreviewUrl)
  }, [pdfPreviewUrl])

  if (!procedure) return null

  const selectDeposit = (depositId: string, moduleId: string) => {
    setSelectedDepositId(depositId)
    setSelectedModuleId(moduleId)
    setDraftMessage('Percorso deposito selezionato. I campi compatibili restano compilati.')
  }

  const selectModule = (module: PatProcedureModule) => {
    setSelectedModuleId(module.id)
    setDraftMessage(`Modulo "${module.title}" pronto per la compilazione interna.`)
  }

  const updateDraftField = (fieldId: string, value: string) => {
    setDraftValues((current) => ({ ...current, [fieldId]: value }))
  }

  const xfaPathForField = (field: PatXfaField, rowIndex = 0) => {
    if (!field.repeatableGroup) return field.path
    return field.path.replace(field.repeatableGroup, `${field.repeatableGroup}[${rowIndex}]`)
  }

  const xfaValueForField = (field: PatXfaField, path = field.path) => (
    field.bindingFieldId && (!field.repeatableGroup || path.includes('[0]'))
      ? xfaValues[path] || draftValues[field.bindingFieldId] || ''
      : xfaValues[path] || ''
  )

  const updateXfaField = (field: PatXfaField, path: string, value: string) => {
    if (field.bindingFieldId && (!field.repeatableGroup || path.includes('[0]'))) updateDraftField(field.bindingFieldId, value)
    setXfaValues((current) => ({ ...current, [path]: value }))
  }

  const xfaRowsForGroup = (groupPath: string) => Math.max(1, xfaRowCounts[groupPath] || 1)

  const addXfaRow = (groupPath: string) => {
    setXfaRowCounts((current) => ({ ...current, [groupPath]: Math.min(50, xfaRowsForGroup(groupPath) + 1) }))
  }

  const removeXfaRow = (groupPath: string) => {
    setXfaRowCounts((current) => ({ ...current, [groupPath]: Math.max(1, xfaRowsForGroup(groupPath) - 1) }))
  }

  const buildCurrentXfaValues = () => {
    const values: Record<string, string> = {}
    activeXfaSections.forEach((section) => {
      section.fields.forEach((field) => {
        if (!field.path) return
        const rowCount = field.repeatableGroup ? xfaRowsForGroup(field.repeatableGroup) : 1
        for (let rowIndex = 0; rowIndex < rowCount; rowIndex += 1) {
          const path = xfaPathForField(field, rowIndex)
          const value = xfaValueForField(field, path).trim()
          if (value) values[path] = value
        }
      })
    })
    return values
  }

  const toggleDocument = (documentId: string, checked: boolean) => {
    if (checked && !selectedDocumentIds.includes(documentId) && selectedDocumentIds.length >= documentSelectionLimit) {
      setDraftMessage(`Limite Formweb raggiunto: puoi allegare al massimo ${documentSelectionLimit} file. Deseleziona un documento prima di aggiungerne un altro.`)
      return
    }
    setSelectedDocumentIds((current) => {
      if (checked) return current.includes(documentId) ? current : [...current, documentId]
      return current.filter((item) => item !== documentId)
    })
  }

  const setAllDocuments = (checked: boolean) => {
    const docs = selectedPrefillMatter?.documents || []
    const nextIds = checked ? docs.slice(0, documentSelectionLimit).map((doc) => doc.id) : []
    setSelectedDocumentIds(nextIds)
    if (checked && docs.length > documentSelectionLimit) {
      setDraftMessage(`Formweb accetta massimo ${documentSelectionLimit} file: IUSENTRA ha selezionato i primi ${documentSelectionLimit}. Puoi sostituire gli esclusi deselezionando un allegato.`)
    }
  }

  const updateDocumentRole = (documentId: string, role: PatDocumentRole) => {
    setDocumentRoles((current) => ({ ...current, [documentId]: role }))
  }

  const updateDocumentSignature = (documentId: string, required: boolean) => {
    setDocumentSignatureRequired((current) => ({ ...current, [documentId]: required }))
  }

  const applyPrefillMatter = (matter: PatPrefillMatter | null) => {
    if (!matter || !activeModule) return
    const allowed = new Set(activeModule.fillableFields.map((field) => field.id))
    const next: Record<string, string> = {}
    Object.entries(matter.fields).forEach(([key, value]) => {
        if (allowed.has(key) && value.trim()) next[key] = value
    })
    setDraftValues((current) => ({ ...current, ...next }))
    const selectedDocs = matter.documents.slice(0, documentSelectionLimit)
    setSelectedDocumentIds(selectedDocs.map((doc) => doc.id))
    setDocumentRoles(() => {
      const nextRoles: Record<string, PatDocumentRole> = {}
      matter.documents.forEach((doc) => {
        nextRoles[doc.id] = doc.suggestedRole || 'allegato'
      })
      return nextRoles
    })
    setDocumentSignatureRequired(() => {
      const nextRequired: Record<string, boolean> = {}
      matter.documents.forEach((doc) => {
        nextRequired[doc.id] = doc.suggestedRole === 'atto_principale' && !doc.signed
      })
      return nextRequired
    })
    setDraftMessage(
      matter.documents.length > documentSelectionLimit
        ? `Dati del fascicolo "${matter.title}" applicati. Formweb accetta massimo ${documentSelectionLimit} file: selezionati i primi ${documentSelectionLimit}, gli altri restano disponibili per sostituzione manuale.`
        : `Dati del fascicolo "${matter.title}" applicati al modulo. Completa solo i campi mancanti.`,
    )
  }

  const selectPrefillMatter = (matterId: string) => {
    setSelectedFascicoloId(matterId)
    const matter = prefillMatters.find((item) => item.id === matterId) || null
    applyPrefillMatter(matter)
  }

  const generateInternalPdf = async () => {
    if (!activeModule) return
    if (missingRequiredFields.length) {
      setDraftMessage(`Completa prima: ${missingRequiredFields.map((field) => field.label).join(', ')}.`)
      return
    }
    if (selectedDocumentsOverLimit) {
      setDraftMessage(`Riduci gli allegati: Formweb consente ${procedure.limits.formweb.maxFiles} file e ${procedure.limits.formweb.maxTotalSizeMb} MB complessivi.`)
      return
    }
    setPdfBusy(true)
    setDraftMessage('Compilo il modello ministeriale PAT originale con i dati del fascicolo...')
    try {
      const response = await fetch('/api/v1/ui/pat/moduli/compila', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json', 'X-IUSENTRA-PAT-Preview': '1' },
        body: JSON.stringify({
          moduleId: activeModule.id,
          depositId: activeDeposit?.id || '',
          fascicoloId: selectedFascicoloId,
          fields: draftValues,
          xfaValues: buildCurrentXfaValues(),
          documents: selectedPatDocuments.map((doc) => ({
            id: doc.id,
            name: doc.name,
            role: documentRoles[doc.id] || doc.suggestedRole || 'allegato',
            requiresSignature: Boolean(documentSignatureRequired[doc.id]),
          })),
        }),
      })
      const payload = asRecord(await response.json().catch(() => ({})))
      if (!response.ok || payload.ok === false) {
        throw new Error(asText(payload.errore || payload.message, 'PDF non generato. Controlla i campi obbligatori.'))
      }
      const previewUrl = asText(payload.previewUrl)
      const lette = asRecord(payload.anteprima)
      setAnteprimaModulo(payload.anteprima ? {
        versione: asText(lette.versione),
        modelloIntatto: lette.modelloIntatto === true,
        impronta: asText(lette.impronta),
        sezioni: (Array.isArray(lette.sezioni) ? lette.sezioni : []).map((sezione) => {
          const voce = asRecord(sezione)
          return {
            titolo: asText(voce.titolo),
            righe: (Array.isArray(voce.righe) ? voce.righe : []).map((riga) => ({ etichetta: asText(asRecord(riga).etichetta), valore: asText(asRecord(riga).valore) })),
          }
        }),
      } : null)
      const downloadUrl = asText(payload.downloadUrl || payload.previewUrl)
      if (!previewUrl) throw new Error('Anteprima PDF non disponibile. Rigenera il modulo PAT.')
      setPdfPreviewUrl((current) => {
        if (current.startsWith('blob:')) URL.revokeObjectURL(current)
        return previewUrl
      })
      setPdfDownloadUrl(downloadUrl || previewUrl)
      setPdfFileName(asText(payload.filename, `${activeModule.id}-compilato-iusentra.pdf`))
      const sizeBytes = asNumber(payload.sizeBytes)
      setPdfSizeLabel(sizeBytes ? formatFileSize(sizeBytes) : '')
      setDraftMessage('Modulo ministeriale compilato. Aprilo con Adobe Acrobat Reader, incorpora ricorso, procura e documenti con i pulsanti «Allega» («Carica ricorso» per il ricorso), salva e firma in PAdES sul campo firma del modulo; poi caricalo qui sotto per la verifica.')
    } catch (error: unknown) {
      setDraftMessage(asText(error instanceof Error ? error.message : error, 'Generazione PDF non riuscita.'))
    } finally {
      setPdfBusy(false)
    }
  }

  const renderFieldControl = (field: PatProcedureField) => {
    const value = draftValues[field.id] || ''
    if (field.type === 'textarea') {
      return (
        <textarea
          value={value}
          onChange={(event) => updateDraftField(field.id, event.target.value)}
          placeholder={field.placeholder}
          rows={4}
        />
      )
    }
    if (field.type === 'select') {
      return (
        <select value={value} onChange={(event) => updateDraftField(field.id, event.target.value)}>
          <option value="">Seleziona</option>
          {field.options.map((option) => <option value={option} key={option}>{option}</option>)}
        </select>
      )
    }
    if (field.type === 'date') {
      return <CampoData value={value} onChange={(valore) => updateDraftField(field.id, valore)} />
    }
    return (
      <input
        type="text"
        value={value}
        onChange={(event) => updateDraftField(field.id, event.target.value)}
        placeholder={field.placeholder}
      />
    )
  }

  const renderXfaFieldControl = (field: PatXfaField, path: string, technical = false) => {
    const value = xfaValueForField(field, path)
    const disabled = technical
    const controlId = `pat-xfa-${path.replace(/[^a-zA-Z0-9_-]+/g, '-')}`
    if (field.type === 'textarea') {
      return (
        <textarea
          value={value}
          onChange={(event) => updateXfaField(field, path, event.target.value)}
          rows={3}
          disabled={disabled}
        />
      )
    }
    if (field.type === 'radio') {
      return (
        <div className="iu-pat-xfa-radio-group">
          {field.options.map((option) => (
            <label key={`${path}-${option.value}`}>
              <input
                type="radio"
                name={path}
                value={option.value}
                checked={value === option.value || value === option.export}
                disabled={disabled}
                onChange={(event) => updateXfaField(field, path, event.target.value)}
              />
              <span>{option.label}</span>
            </label>
          ))}
        </div>
      )
    }
    if (field.type === 'checkbox') {
      const checkedValue = field.options[0]?.value || field.options[0]?.export || 'S'
      return (
        <label className="iu-pat-xfa-checkbox">
          <input
            type="checkbox"
            checked={value === checkedValue || value === 'true'}
            disabled={disabled}
            onChange={(event) => updateXfaField(field, path, event.target.checked ? checkedValue : '')}
          />
          <span>{value ? 'Sì' : 'No'}</span>
        </label>
      )
    }
    if (field.type === 'select' && field.options.length) {
      return (
        <select value={value} disabled={disabled} onChange={(event) => updateXfaField(field, path, event.target.value)}>
          <option value="">Seleziona</option>
          {field.options.map((option) => <option value={option.value} key={`${path}-${option.value}`}>{option.label}</option>)}
        </select>
      )
    }
    if (field.type === 'document') {
      return (
        <>
          <input
            type="text"
            list={`${controlId}-docs`}
            value={value}
            disabled={disabled}
            onChange={(event) => updateXfaField(field, path, event.target.value)}
            placeholder="Nome file dal fascicolo"
          />
          <datalist id={`${controlId}-docs`}>
            {selectedMatterDocuments.map((doc) => <option value={doc.name} key={`${path}-${doc.id}`} />)}
          </datalist>
        </>
      )
    }
    if (field.type === 'date') {
      return <CampoData value={value} disabled={disabled} onChange={(valore) => updateXfaField(field, path, valore)} />
    }
    return (
      <input
        type="text"
        value={value}
        disabled={disabled}
        onChange={(event) => updateXfaField(field, path, event.target.value)}
      />
    )
  }

  const renderXfaFields = (fields: PatXfaField[], technical = false) => {
    const singles: PatXfaField[] = []
    const groups = new Map<string, PatXfaField[]>()
    fields.forEach((field) => {
      if (field.repeatableGroup) {
        groups.set(field.repeatableGroup, [...(groups.get(field.repeatableGroup) || []), field])
      } else {
        singles.push(field)
      }
    })
    return (
      <>
        {singles.length ? (
          <div className="iu-pat-form-grid iu-pat-xfa-field-grid">
            {singles.map((field) => (
              <label className={`iu-pat-field ${field.type === 'textarea' || field.type === 'radio' ? 'iu-pat-field--wide' : ''} ${field.technical ? 'iu-pat-xfa-field--technical' : ''}`} key={field.id}>
                <span>{field.label}{field.required ? ' *' : ''}</span>
                {renderXfaFieldControl(field, field.path, technical || field.technical)}
                {technical || field.technical ? <small>{field.path}</small> : null}
              </label>
            ))}
          </div>
        ) : null}
        {[...groups.entries()].map(([groupPath, groupFields]) => {
          const rows = xfaRowsForGroup(groupPath)
          const label = groupFields[0]?.repeatableLabel || 'Riga ministeriale'
          return (
            <section className="iu-pat-xfa-repeatable" key={groupPath}>
              <header>
                <div>
                  <strong>{label}</strong>
                  <small>{technical ? groupPath : 'Sezione ripetibile del modello ministeriale'}</small>
                </div>
                {!technical ? (
                  <div>
                    <button type="button" onClick={() => addXfaRow(groupPath)}>Aggiungi riga</button>
                    <button type="button" disabled={rows <= 1} onClick={() => removeXfaRow(groupPath)}>Rimuovi riga</button>
                  </div>
                ) : null}
              </header>
              {Array.from({ length: rows }).map((_, rowIndex) => (
                <div className="iu-pat-xfa-repeatable-row" key={`${groupPath}-${rowIndex}`}>
                  <span>Riga {rowIndex + 1}</span>
                  <div className="iu-pat-form-grid iu-pat-xfa-field-grid">
                    {groupFields.map((field) => {
                      const path = xfaPathForField(field, rowIndex)
                      return (
                        <label className={`iu-pat-field ${field.type === 'textarea' || field.type === 'radio' ? 'iu-pat-field--wide' : ''} ${field.technical ? 'iu-pat-xfa-field--technical' : ''}`} key={`${field.id}-${rowIndex}`}>
                          <span>{field.label}{field.required ? ' *' : ''}</span>
                          {renderXfaFieldControl(field, path, technical || field.technical)}
                          {technical || field.technical ? <small>{path}</small> : null}
                        </label>
                      )
                    })}
                  </div>
                </div>
              ))}
            </section>
          )
        })}
      </>
    )
  }

  const renderXfaSection = (section: PatXfaSection, index: number) => {
    const operationalFields = section.fields.filter((field) => !field.technical)
    const technicalFields = section.fields.filter((field) => field.technical)
    const defaultOpen = operationalFields.length > 0 && ['sede', 'ricorso', 'atti', 'documenti'].includes(section.id)
    return (
      <details className="iu-pat-xfa-section" open={defaultOpen} key={section.id}>
        <summary>
          <span>{section.title}</span>
          <small>{operationalFields.length} campi, {technicalFields.length} tecnici, {section.actions.length} azioni</small>
        </summary>
        {operationalFields.length ? renderXfaFields(operationalFields) : <p className="iu-pat-state-note">Questa sezione contiene solo campi tecnici del modello.</p>}
        {technicalFields.length ? (
          <details className="iu-pat-xfa-technical">
            <summary>Campi tecnici del modello ({technicalFields.length})</summary>
            {renderXfaFields(technicalFields, true)}
          </details>
        ) : null}
      </details>
    )
  }

  const patAssistantJson = async (path: string, body?: JsonRecord): Promise<JsonRecord> => {
    const response = await fetch(`/api/portali/pat/assistant${path}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    })
    const payload = asRecord(await response.json().catch(() => ({ ok: false, errore: 'Risposta non valida dalla sessione PAT.' })))
    if (!response.ok || payload.ok === false) {
      throw new Error(asText(payload.errore || payload.message, 'Sessione PAT non disponibile.'))
    }
    return payload
  }

  const patLocalConnectorJson = async (path: string, body?: JsonRecord): Promise<JsonRecord> => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS)
    try {
      const baseUrl = asText(data.localSigner.browserUrl, 'http://127.0.0.1:27272').replace(/\/+$/, '')
      const requestOptions: LocalNetworkRequestInit = {
        method: body ? 'POST' : 'GET',
        cache: 'no-store',
        mode: 'cors',
        targetAddressSpace: 'loopback',
        headers: body ? { Accept: 'application/json', 'Content-Type': 'application/json' } : { Accept: 'application/json' },
        body: body ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      }
      const response = await fetch(`${baseUrl}${path}`, requestOptions)
      const payload = asRecord(await response.json().catch(() => ({ ok: false, errore: 'Risposta non valida dal Local Connector.' })))
      if (!response.ok || payload.ok === false) {
        throw new Error(asText(payload.errore || payload.error || payload.message, `Local Connector non disponibile (${response.status}).`))
      }
      return payload
    } catch (error: unknown) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        throw new Error('Il Local Connector del PC non ha risposto entro il tempo massimo. Verifica che Local Signer sia attivo e riprova.')
      }
      throw error
    } finally {
      window.clearTimeout(timer)
    }
  }

  const rememberPatSession = (payload: JsonRecord): AssistantSession => {
    const session = {
      session_id: asText(payload.session_id),
      local_session_id: asText(payload.local_session_id || payload.localSessionId),
      portale: asText(payload.portale || 'pat'),
      official_url: asText(payload.official_url || procedure.portal.officialUrl),
      status: asText(payload.status),
      local_connector_available: Boolean(payload.local_connector_available),
      downloaded_files: asList(payload.downloaded_files).map(asRecord),
      message: asText(payload.message),
    }
    setPortalSession(session)
    setPortalSessionStarted(session.status === 'portale_ufficiale_assistito_aperto' || session.status === 'monitor_download_attivo')
    return session
  }

  const startOfficialSession = async () => {
    setPortalSessionBusy('start')
    setPortalSessionMessage('Avvio della sessione PAT/SIGA governata dal Local Connector...')
    try {
      const started = rememberPatSession(await patAssistantJson('/start', { purpose: 'deposito_formweb' }))
      const localStarted = await patLocalConnectorJson('/portal-assistant/session/start', {
        session_id: started.session_id,
        portale: 'pat',
        official_url: started.official_url || procedure.portal.officialUrl,
        purpose: 'deposito_formweb',
      })
      const localSessionId = asText(localStarted.session_id || started.session_id)
      const opened = await patLocalConnectorJson(`/portal-assistant/session/${encodeURIComponent(localSessionId)}/open`, {
        official_url: started.official_url || procedure.portal.officialUrl,
      })
      const monitored = await patLocalConnectorJson(`/portal-assistant/session/${encodeURIComponent(localSessionId)}/watch-downloads`, {
        portale: 'pat',
      })
      const synced = rememberPatSession({
        ...started,
        local_connector_available: true,
        local_session_id: localSessionId,
        status: asText(monitored.status || opened.status || localStarted.status, 'monitor_download_attivo'),
        message: asText(monitored.message || opened.message || localStarted.message, 'Monitor download della sessione assistita attivo.'),
      })
      setPortalSessionStarted(true)
      setPortalSessionMessage(synced.message || 'Sessione PAT/SIGA aperta: IUSENTRA resta cabina di lavoro e raccoglie i file ufficiali scaricati.')
    } catch (error: unknown) {
      setPortalSessionStarted(false)
      setPortalSessionMessage(asText(error instanceof Error ? error.message : error, 'Sessione PAT/SIGA non avviata.'))
    } finally {
      setPortalSessionBusy('')
    }
  }

  const collectOfficialFiles = async () => {
    if (!portalSession?.session_id) return
    setPortalSessionBusy('collect')
    try {
      const localFiles = portalSession.local_session_id
        ? await patLocalConnectorJson(`/portal-assistant/session/${encodeURIComponent(portalSession.local_session_id)}/collect`, { portale: 'pat' })
        : {}
      const collected = rememberPatSession(await patAssistantJson(`/${encodeURIComponent(portalSession.session_id)}/collect`, {
        files: asList(localFiles.files),
      }))
      const count = collected.downloaded_files.length
      setPortalSessionMessage(count ? `${count} file ufficiali PAT raccolti e pronti per l'importazione nel fascicolo.` : collected.message || 'Nessun file ufficiale PAT ancora raccolto.')
    } catch (error: unknown) {
      setPortalSessionMessage(asText(error instanceof Error ? error.message : error, 'Raccolta file PAT non riuscita.'))
    } finally {
      setPortalSessionBusy('')
    }
  }

  const closeOfficialSession = async () => {
    if (!portalSession?.session_id) return
    setPortalSessionBusy('close')
    try {
      if (portalSession.local_session_id) {
        await patLocalConnectorJson(`/portal-assistant/session/${encodeURIComponent(portalSession.local_session_id)}/close`, { portale: 'pat' }).catch(() => ({}))
      }
      const closed = rememberPatSession(await patAssistantJson(`/${encodeURIComponent(portalSession.session_id)}/close`))
      setPortalSessionStarted(false)
      setPortalSessionMessage(closed.message || 'Sessione PAT/SIGA chiusa.')
    } catch (error: unknown) {
      setPortalSessionMessage(asText(error instanceof Error ? error.message : error, 'Chiusura sessione PAT/SIGA non riuscita.'))
    } finally {
      setPortalSessionBusy('')
    }
  }

  return (
    <section className="iu-pat-workspace iu-pat-workspace--focused iu-tel-anchor-target" id="procedura-pat">
      <header className="iu-pat-op-header">
        <div>
          <span><FileText size={15}/> PAT / SIGA</span>
          <h2>Prepara deposito PAT</h2>
          <p>Lavora dal fascicolo IUSENTRA: dati, documenti, modulo ufficiale e consegna finale sul Portale Avvocato.</p>
        </div>
        <aside>
          <Badge tone="success">{procedure.regime.formwebPriorityLabel}</Badge>
          <Badge tone="info">{procedure.limits.formweb.maxFiles} file</Badge>
          <Badge tone={selectedDocumentsOverLimit ? 'danger' : 'warning'}>
            {selectedPatDocuments.length} selezionati, {selectedDocumentsSizeMb.toFixed(1).replace('.', ',')} MB
          </Badge>
        </aside>
      </header>

      <nav className="iu-pat-op-steps" aria-label="Passaggi deposito PAT">
        {['Fascicolo', 'Deposito', 'Documenti', 'Modulo', 'SIGA'].map((step, index) => (
          <a href={`#pat-step-${index + 1}`} key={step}>
            <span>{index + 1}</span>
            <strong>{step}</strong>
          </a>
        ))}
      </nav>

      <div className="iu-pat-op-grid">
        <section className="iu-pat-step-card" id="pat-step-1">
          <header>
            <span>1. Fascicolo</span>
            <Badge tone={prefillMatters.length ? 'success' : 'warning'}>{prefillBusy ? 'Carico' : `${prefillMatters.length}`}</Badge>
          </header>
          <label className="iu-pat-select-line">
            <span>Fascicolo IUSENTRA</span>
            <select value={selectedFascicoloId} onChange={(event) => selectPrefillMatter(event.target.value)}>
              <option value="">Scegli fascicolo</option>
              {prefillMatters.map((matter) => (
                <option value={matter.id} key={matter.id}>{matter.title}{matter.rg ? `, RG ${matter.rg}` : ''}</option>
              ))}
            </select>
          </label>
          {selectedPrefillMatter ? (
            <div className="iu-pat-selected-matter">
              <strong>{selectedPrefillMatter.title}</strong>
              <dl>
                <div><dt>Sede</dt><dd>{selectedPrefillMatter.office || 'Da indicare'}</dd></div>
                <div><dt>Cliente</dt><dd>{selectedPrefillMatter.client || 'Da indicare'}</dd></div>
                <div><dt>Controparte</dt><dd>{selectedPrefillMatter.counterparty || 'Da indicare'}</dd></div>
                <div><dt>Documenti</dt><dd>{selectedPrefillMatter.documentsSummary}</dd></div>
              </dl>
              {selectedPrefillMatter.warnings.length ? (
                <ul>
                  {selectedPrefillMatter.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                </ul>
              ) : null}
              <button type="button" onClick={() => applyPrefillMatter(selectedPrefillMatter)}>
                <Copy size={15}/> Aggiorna dati dal fascicolo
              </button>
            </div>
          ) : <p className="iu-pat-state-note">{prefillMessage}</p>}
        </section>

        <section className="iu-pat-step-card" id="pat-step-2">
          <header>
            <span>2. Deposito</span>
            <Badge tone="info">{activeDeposit?.steps || 'step'}</Badge>
          </header>
          <label className="iu-pat-select-line">
            <span>Tipo deposito Formweb</span>
            <select
              value={activeDeposit?.id || ''}
              onChange={(event) => {
                const deposit = procedure.formwebDeposits.find((item) => item.id === event.target.value)
                if (deposit) selectDeposit(deposit.id, deposit.moduleId)
              }}
            >
              {procedure.formwebDeposits.map((deposit) => (
                <option value={deposit.id} key={deposit.id}>{deposit.title}</option>
              ))}
            </select>
          </label>
          <div className="iu-pat-deposit-summary">
            <strong>{activeDeposit?.title || 'Deposito da scegliere'}</strong>
            <span>{activeDeposit?.mandatoryFocus.join(', ') || 'Scegli il percorso operativo.'}</span>
            <small>{activeDeposit?.produces.join(', ') || ''}</small>
          </div>
        </section>

        <section className="iu-pat-step-card iu-pat-step-card--wide" id="pat-step-3">
          <header>
            <span>3. Documenti del fascicolo</span>
            <Badge tone={selectedPatDocuments.length ? 'success' : 'warning'}>{selectedPatDocuments.length} allegati</Badge>
          </header>
          <div className="iu-pat-document-toolbar">
            <p>Apri i documenti, scegli cosa depositare e assegna il ruolo che entrerà nel modulo ufficiale.</p>
            <div>
              <button type="button" disabled={!selectedPrefillMatter?.documents.length} onClick={() => setAllDocuments(true)}>
                Seleziona tutti
              </button>
              <button type="button" disabled={!selectedPatDocuments.length} onClick={() => setAllDocuments(false)}>
                Nessuno
              </button>
            </div>
          </div>
          {selectedMatterDocumentsOverFileLimit ? (
            <p className="iu-pat-limit-note">
              Formweb accetta massimo {documentSelectionLimit} file per deposito: {selectedPatDocuments.length} selezionati, {unselectedMatterDocumentsCount} disponibili non selezionati. Deseleziona un allegato per sostituirlo.
            </p>
          ) : null}
          {selectedPrefillMatter?.documents.length ? (
            <div className="iu-pat-document-list" role="list">
              {selectedPrefillMatter.documents.map((doc) => {
                const selected = selectedDocumentIds.includes(doc.id)
                const role = documentRoles[doc.id] || doc.suggestedRole || 'allegato'
                return (
                  <article className={`iu-pat-doc-row ${selected ? 'is-selected' : ''}`} key={doc.id} role="listitem">
                    <input
                      type="checkbox"
                      checked={selected}
                      onChange={(event) => toggleDocument(doc.id, event.target.checked)}
                      aria-label={`Allega ${doc.name}`}
                    />
                    <div className="iu-pat-doc-main">
                      <strong>{doc.name}</strong>
                      <span>{doc.type} · {doc.sizeLabel || 'dimensione non indicata'} · {doc.signed ? 'Firmato' : 'Non firmato'}</span>
                    </div>
                    <div className="iu-pat-doc-actions">
                      <button type="button" onClick={() => setPreviewDocument(doc)}>Visualizza</button>
                      <a href={doc.downloadUrl} target="_blank" rel="noreferrer">Scarica</a>
                    </div>
                    <label className="iu-pat-doc-role">
                      <span>Ruolo</span>
                      <select value={role} disabled={!selected} onChange={(event) => updateDocumentRole(doc.id, normalisePatDocumentRole(event.target.value))}>
                        {PAT_DOCUMENT_ROLES.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
                      </select>
                    </label>
                    <label className="iu-pat-doc-signature">
                      <input
                        type="checkbox"
                        checked={Boolean(documentSignatureRequired[doc.id])}
                        disabled={!selected}
                        onChange={(event) => updateDocumentSignature(doc.id, event.target.checked)}
                      />
                      <span>Firma digitale</span>
                    </label>
                  </article>
                )
              })}
            </div>
          ) : (
            <p className="iu-pat-state-note">Seleziona un fascicolo con documenti caricati per prepararli al deposito.</p>
          )}
          {selectedDocumentsOverLimit ? (
            <p className="iu-pat-warning-text">Riduci allegati o dimensione: Formweb consente {procedure.limits.formweb.maxFiles} file, {procedure.limits.formweb.maxSingleFileSizeMb} MB per file e {procedure.limits.formweb.maxTotalSizeMb} MB complessivi.</p>
          ) : null}
        </section>

        <section className="iu-pat-step-card iu-pat-step-card--wide" id="pat-step-4">
          <header>
            <span>4. Modulo ufficiale</span>
            <Badge tone={missingRequiredFields.length ? 'warning' : 'success'}>{requiredCompletion}</Badge>
          </header>
          <div className="iu-pat-module-line">
            <label className="iu-pat-select-line">
              <span>Modulo ministeriale</span>
              <select
                value={activeModule?.id || ''}
                onChange={(event) => {
                  const module = procedure.modules.find((item) => item.id === event.target.value)
                  if (module) selectModule(module)
                }}
              >
                {procedure.modules.map((module) => (
                  <option value={module.id} key={module.id}>{module.title}, versione {module.version}</option>
                ))}
              </select>
            </label>
            <div>
              <strong>{activeModule?.title || 'Modulo PAT'}</strong>
              <span>{activeModule?.note || 'Compila i campi richiesti con dati del fascicolo.'}</span>
              {activeModule?.xfaSchema.templateFile ? (
                <small>{activeModule.xfaSchema.templateFile}: {activeXfaRawFieldCount} campi XFA, {activeXfaOperationalFieldCount} campi operativi, {activeModule.xfaSchema.actionCount} azioni ministeriali.</small>
              ) : null}
            </div>
          </div>
          {activeXfaSections.length ? (
            <div className="iu-pat-xfa-schema">
              {unmappedModuleFields.length ? (
                <section className="iu-pat-xfa-required-bridge">
                  <header>
                    <strong>Dati obbligatori IUSENTRA</strong>
                    <span>Campi necessari alla validazione interna che non duplicano un campo XFA già esposto.</span>
                  </header>
                  <div className="iu-pat-form-grid">
                    {unmappedModuleFields.map((field) => (
                      <label className={`iu-pat-field ${field.type === 'textarea' ? 'iu-pat-field--wide' : ''}`} key={field.id}>
                        <span>{field.label}{field.required ? ' *' : ''}</span>
                        {renderFieldControl(field)}
                        {field.help ? <small>{field.help}</small> : null}
                      </label>
                    ))}
                  </div>
                </section>
              ) : null}
              {activeXfaSections.map((section, index) => renderXfaSection(section, index))}
            </div>
          ) : (
            <div className="iu-pat-form-grid">
              {(activeModule?.fillableFields || []).map((field) => (
                <label className={`iu-pat-field ${field.type === 'textarea' ? 'iu-pat-field--wide' : ''}`} key={field.id}>
                  <span>{field.label}{field.required ? ' *' : ''}</span>
                  {renderFieldControl(field)}
                  {field.help ? <small>{field.help}</small> : null}
                </label>
              ))}
            </div>
          )}
          <div className="iu-pat-compiler-actions">
            <button type="button" disabled={!activeModule || pdfBusy || selectedDocumentsOverLimit} onClick={generateInternalPdf}>
              <FileCheck2 size={16}/> {pdfBusy ? 'Genero modulo...' : 'Genera modulo ufficiale'}
            </button>
            <span>{missingRequiredFields.length ? `Mancano: ${missingRequiredFields.map((field) => field.label).join(', ')}` : 'Campi obbligatori compilati.'}</span>
          </div>
          {draftMessage ? <p className="iu-pat-session-message">{draftMessage}</p> : null}
          {pdfPreviewUrl ? (
            <div className="iu-pat-pdf-ready">
              <strong>Modulo ufficiale pronto</strong>
              <span>{pdfFileName || 'PDF PAT compilato'}: i {selectedPatDocuments.length} allegati selezionati si incorporano nel modulo con i pulsanti «Allega» in Adobe Acrobat Reader (per il Formweb restano file separati).</span>
              <div className="iu-pat-pdf-ready__actions">
                {pdfDownloadUrl ? <a href={pdfDownloadUrl} target="_blank" rel="noreferrer">Scarica il modulo (da aprire in Adobe Reader)</a> : null}
              </div>
            </div>
          ) : null}
          {pdfPreviewUrl ? (
            <div className="iu-pat-generated-pdf-viewer">
              <header>
                <strong>Anteprima del modulo compilato</strong>
                <span>Dati riletti dal PDF generato{anteprimaModulo?.versione ? ` (modulo ${anteprimaModulo.versione})` : ''}: sono quelli che troverai aprendo il file in Adobe Reader. Il browser non mostra il modello ministeriale XFA; in Reader incorpori gli allegati con «Allega», poi firmi in PAdES sul campo firma del modulo, che prima esegue i suoi controlli.</span>
                {anteprimaModulo && !anteprimaModulo.modelloIntatto ? <span className="iu-pat-testo-errore">Il file non parte dal modello ministeriale originale: rigeneralo.</span> : null}
              </header>
              <div className="iu-pat-generated-review">
                {(anteprimaModulo?.sezioni || []).map((sezione) => (
                  <section key={`anteprima-${sezione.titolo}`}>
                    <strong>{sezione.titolo}</strong>
                    <dl>
                      {sezione.righe.map((riga, indice) => (
                        <div key={`${sezione.titolo}-${riga.etichetta}-${indice}`}>
                          <dt>{riga.etichetta}</dt>
                          <dd>{riga.valore}</dd>
                        </div>
                      ))}
                    </dl>
                  </section>
                ))}
                {!anteprimaModulo ? <section><strong>Anteprima non disponibile</strong><span>Scarica il modulo e controllalo in Adobe Reader prima di firmarlo.</span></section> : null}
                <section>
                  <strong>Allegati pronti per Formweb</strong>
                  <span>{selectedPatDocuments.length} file selezionati dal fascicolo{pdfSizeLabel ? ` · modulo ${pdfSizeLabel}` : ''}</span>
                  <ul>
                    {selectedPatDocuments.map((doc) => (
                      <li key={`pdf-doc-${doc.id}`}>
                        <span>{doc.name}</span>
                        <small>{PAT_DOCUMENT_ROLE_LABELS[documentRoles[doc.id] || doc.suggestedRole || 'allegato']} · {doc.sizeLabel || formatFileSize(doc.sizeBytes)}</small>
                      </li>
                    ))}
                  </ul>
                </section>
              </div>
              <VerificaModuloFirmato/>
            </div>
          ) : null}
        </section>

        <section className="iu-pat-step-card iu-pat-step-card--wide" id="pat-step-5">
          <header>
            <span>5. Consegna SIGA</span>
            <Badge tone={portalSessionStarted ? 'success' : 'warning'}>{portalSessionStarted ? 'Avviata' : 'Da avviare'}</Badge>
          </header>
          <div className="iu-pat-session-board iu-pat-session-board--compact">
            <section>
              <strong>Prima dell'accesso</strong>
              <span>Modulo ufficiale generato, documenti scelti e firme controllate.</span>
            </section>
            <section>
              <strong>Durante Formweb</strong>
              <span>Carica PDF e allegati preparati da IUSENTRA, poi completa il riepilogo ufficiale.</span>
            </section>
            <section>
              <strong>Rientro</strong>
              <span>Importa ricevute e deposito originale nel fascicolo.</span>
            </section>
          </div>
          <div className="iu-pat-session-actions">
            <div className="iu-pat-session-toolbar">
              <button
                type="button"
                className="iu-pat-session-launch"
                disabled={portalSessionBusy === 'start'}
                onClick={startOfficialSession}
              >
                <ExternalLink size={15}/> {portalSessionBusy === 'start' ? 'Avvio sessione...' : 'Avvia SIGA'}
              </button>
              <button type="button" disabled={!portalSession?.session_id || portalSessionBusy === 'collect'} onClick={collectOfficialFiles}>
                <Download size={15}/> Raccogli ricevute
              </button>
              <button type="button" disabled={!portalSession?.session_id || portalSessionBusy === 'close'} onClick={closeOfficialSession}>
                <CheckCircle2 size={15}/> Chiudi sessione
              </button>
            </div>
            <span>Il portale ufficiale resta la fase finale di consegna; IUSENTRA prepara dati, modulo e allegati senza intercettare credenziali, PIN o token.</span>
            {portalSession ? (
              <div className="iu-pat-session-status">
                <strong>Stato sessione</strong>
                <span>{portalSession.status || 'Da verificare'}</span>
                <small>{portalSession.downloaded_files.length ? `${portalSession.downloaded_files.length} file raccolti` : 'Nessuna ricevuta ancora raccolta'}</small>
              </div>
            ) : null}
            {portalSessionMessage ? <p className="iu-pat-session-message">{portalSessionMessage}</p> : null}
          </div>
        </section>
      </div>
      {previewDocument ? (
        <div className="iu-pat-preview-backdrop" role="dialog" aria-modal="true" aria-label={`Anteprima ${previewDocument.name}`}>
          <div className="iu-pat-preview-panel">
            <header>
              <div>
                <span>Documento del fascicolo</span>
                <strong>{previewDocument.name}</strong>
                <small>{previewDocument.type} · {previewDocument.sizeLabel || 'dimensione non indicata'} · {previewDocument.signed ? 'Firmato' : 'Non firmato'}</small>
              </div>
              <div>
                <a href={previewDocument.previewUrl} target="_blank" rel="noreferrer">Apri in nuova scheda</a>
                <button type="button" onClick={() => setPreviewDocument(null)}>Chiudi</button>
              </div>
            </header>
            <object data={previewDocument.previewUrl} type="application/pdf" aria-label={`Anteprima documento ${previewDocument.name}`}>
              <p>Anteprima non disponibile. Apri il documento in nuova scheda per leggerlo.</p>
            </object>
          </div>
        </div>
      ) : null}
    </section>
  )

}

function portalLabel(portal: string): string {
  const labels: Record<string, string> = {
    pst: 'PST / PolisWeb',
    pdp: 'PDP Penale',
    pat: 'PAT / SIGA',
    ptt: 'PTT / SIGIT',
  }
  return labels[portal] || 'Portale'
}

function compareVersions(left: string, right: string): number {
  const leftParts = left.split('.').map((part) => Number.parseInt(part, 10) || 0)
  const rightParts = right.split('.').map((part) => Number.parseInt(part, 10) || 0)
  const max = Math.max(leftParts.length, rightParts.length)
  for (let index = 0; index < max; index += 1) {
    const diff = (leftParts[index] || 0) - (rightParts[index] || 0)
    if (diff !== 0) return diff
  }
  return 0
}

function localSignerInstallHref(data: TelematicoSurfaceData): string {
  const platform = navigator.platform.toLowerCase()
  if (platform.includes('mac')) return data.localSigner.macosUrl
  if (platform.includes('linux')) return data.localSigner.linuxUrl
  return data.localSigner.windowsUrl
}

function isDesktopLocalSignerHost(): boolean {
  if (typeof navigator === 'undefined') return true
  const userAgent = String(navigator.userAgent || '').toLowerCase()
  const platformName = String(navigator.platform || '').toLowerCase()
  const isMobileOrTablet = /android|iphone|ipad|ipod|mobile|tablet|silk|kindle/.test(userAgent)
  const isIpadDesktopMode = platformName.includes('mac') && Number(navigator.maxTouchPoints || 0) > 1
  return !isMobileOrTablet && !isIpadDesktopMode
}

function requestLocalSignerProtocol(uri: string) {
  if (!isDesktopLocalSignerHost()) return
  const iframe = document.createElement('iframe')
  iframe.hidden = true
  iframe.src = uri
  document.body.appendChild(iframe)
  const link = document.createElement('a')
  link.href = uri
  link.style.display = 'none'
  link.rel = 'noopener'
  document.body.appendChild(link)
  link.click()
  window.setTimeout(() => iframe.remove(), 3000)
  window.setTimeout(() => link.remove(), 3000)
}

function requestLocalSignerStart() {
  requestLocalSignerProtocol('iusentra-local-signer://restart')
}

function requestLocalSignerUpdate() {
  requestLocalSignerProtocol('iusentra-local-signer://update')
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

function officialPortalHref(portal: string): string {
  const urls: Record<string, string> = {
    pst: 'https://pst.giustizia.it/PST/it/services.page',
    pdp: 'https://servizipst.giustizia.it/PST/authentication/it/pst_ar.wp',
    pat: 'https://pe.prod.cloud.giustizia-amministrativa.it',
    ptt: 'https://sigit.giustiziatributaria.gov.it/Sigit/index.do',
  }
  return urls[portal] || ''
}

function isOfficialAssistantPortal(portal: string): boolean {
  return ['pdp', 'pat', 'ptt'].includes(portal)
}

function diagnosticPayloadForServer(value: unknown): unknown {
  if (Array.isArray(value)) return value.slice(0, 80).map(diagnosticPayloadForServer)
  if (isRecord(value)) {
    const cleaned: JsonRecord = {}
    Object.entries(value).slice(0, 120).forEach(([key, item]) => {
      const lowered = key.toLowerCase()
      if (['pin', 'password', 'password_pec', 'authorization', 'access_token', 'refresh_token', 'secret', 'api_key'].includes(lowered)) {
        cleaned[key] = '[omesso]'
        return
      }
      const safeKey = lowered === 'token' ? 'dispositivi' : key
      cleaned[safeKey] = diagnosticPayloadForServer(item)
    })
    return cleaned
  }
  if (typeof value === 'string') return value.length > 12000 ? `${value.slice(0, 12000)}... [troncato]` : value
  return value
}

async function saveLocalSignerDiagnostic(payload: JsonRecord): Promise<void> {
  try {
    await fetch('/api/v1/ui/local-signer/diagnostics', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(diagnosticPayloadForServer(payload)),
    })
  } catch {
    // La diagnosi non deve bloccare l'operazione principale sul portale.
  }
}

async function portalJson(portal: string, endpoint: string, body?: JsonRecord): Promise<JsonRecord> {
  const response = await fetch(`/api/portali/${encodeURIComponent(portal)}/acquisizione/${endpoint}`, {
    method: body ? 'POST' : 'GET',
    credentials: 'same-origin',
    headers: body ? { Accept: 'application/json', 'Content-Type': 'application/json' } : { Accept: 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  const payload = await response.json().catch(() => ({}))
  return isRecord(payload) ? payload : {}
}

function normaliseAcquisitionResult(value: unknown, index: number): AcquisitionResult {
  const row = asRecord(value)
  const title = asText(row.title || row.titolo || row.numero_rg || row.rg || row.numero, `Fascicolo ${index + 1}`)
  const office = asText(row.ufficio || row.tribunale || row.office_name || row.court)
  const party = asText(row.assistito || row.cliente || row.parte || row.ricorrente || row.imputato)
  const counterparty = asText(row.controparte || row.resistente || row.parte_offesa)
  return {
    id: asText(row.id || row.id_fascicolo || row.practice_id || row.numero_rg || row.numero, `result-${index}`),
    title,
    subtitle: [office, party, counterparty].filter(Boolean).join(' - ') || 'Risultato dal canale autorizzato',
    badge: asText(row.stato || row.status || row.registro || row.tipo, 'Fascicolo'),
    meta: italianDate(row.data || row.data_iscrizione || row.updated_at || row.last_sync_at),
    raw: row,
  }
}

function normalisePstAcquisitionResult(value: unknown, index: number, query: AcquisitionQuery, tribunale: string): AcquisitionResult {
  const row = asRecord(value)
  const partiDettaglio = asList(row.parti_dettaglio).map(asRecord)
  const contropartiDaRuolo = partiDettaglio
    .filter((item) => /convenuto|resistente|controparte/i.test(asText(item.tipo)))
    .map((item) => asText(item.nome))
    .filter(Boolean)
  const partiDaRuolo = partiDettaglio
    .filter((item) => !/convenuto|resistente|controparte/i.test(asText(item.tipo)))
    .map((item) => asText(item.nome))
    .filter(Boolean)
  const numero = asText(row.numero_rg || row.numero)
  const anno = asNumber(row.anno_rg || row.anno)
  const procedimento = asText(row.ruolo || row.procedimento || row.tipo)
  const registroPortale = asText(row.registro_portale || row.tipo_registro || procedimento)
  const codiceUfficio = asText(row.codice_ufficio || row.ufficio_codice || tribunale)
  const nomeUfficio = asText(row.nome_ufficio || row.ufficio_nome || query.ufficioNome || query.ufficio)
  const parti = asList(row.parti).map((item) => asText(item)).filter(Boolean)
  const controparti = asList(row.controparti).map((item) => asText(item)).filter(Boolean)
  const localMatch = asRecord(row.local_match)
  const raw = {
    external_id: [
      codiceUfficio,
      numero,
      anno || '',
      registroPortale,
      asText(row.sub_procedimento) ? `sub=${asText(row.sub_procedimento)}` : '',
      asText(row.id_dfa) ? `dfa=${asText(row.id_dfa)}` : '',
      asText(row.id_fascicolo) ? `id=${asText(row.id_fascicolo)}` : '',
    ].filter(Boolean).join(':'),
    id_fascicolo: asText(row.id_fascicolo),
    numero,
    anno,
    ufficio_codice: codiceUfficio,
    ufficio_nome: nomeUfficio,
    procedimento,
    sub_procedimento: asText(row.sub_procedimento),
    id_dfa: asText(row.id_dfa),
    sezione: asText(row.sezione),
    stato: asText(row.stato),
    oggetto: asText(row.oggetto || query.oggetto),
    parti: parti.length ? parti : (partiDaRuolo.length ? partiDaRuolo : query.assistito.split(/[;,]/).map((item) => item.trim()).filter(Boolean)),
    controparti: controparti.length ? controparti : (contropartiDaRuolo.length ? contropartiDaRuolo : query.controparte.split(/[;,]/).map((item) => item.trim()).filter(Boolean)),
    data_iscrizione: asText(row.data_iscrizione),
    data_udienza: asText(row.data_udienza),
    ultima_attivita: asText(row.data_udienza || row.data_iscrizione || row.ultima_attivita),
    servizio_pst: asText(row.servizio_pst),
    registro_portale: registroPortale,
    tipo_registro: asText(row.tipo_registro || registroPortale),
    tabella_ministeriale: asText(row.tabella_ministeriale),
    ruolo_polisweb: asText(row.ruolo_polisweb || query.ruoloPolisweb, 'AVV').toUpperCase(),
    fascicolo_locale_id: asText(row.fascicolo_locale_id || localMatch.id),
    local_match: localMatch,
    already_present: Boolean(row.already_present || row.fascicolo_locale_id || localMatch.id),
    mapping_mode: asText(row.mapping_mode || row.suggested_mode),
    payload: row,
  }
  return {
    id: asText(raw.id_fascicolo || raw.external_id || numero, `pst-${index}`),
    title: numero && anno ? `RG ${numero}/${anno}` : asText(row.title || row.titolo, `Fascicolo ${index + 1}`),
    subtitle: [nomeUfficio, raw.parti[0], raw.controparti[0]].filter(Boolean).join(' - ') || 'Risultato dal canale autorizzato',
    badge: asText(raw.stato || raw.procedimento, 'Fascicolo'),
    meta: italianDate(raw.ultima_attivita),
    raw,
  }
}

function acquisitionResultLocalTargetId(result: AcquisitionResult | null): string {
  if (!result) return ''
  const localMatch = asRecord(result.raw.local_match)
  return asText(result.raw.fascicolo_locale_id || localMatch.id)
}

function pstLocalMatchIdentity(raw: JsonRecord): JsonRecord {
  return {
    external_id: asText(raw.external_id),
    id_fascicolo: asText(raw.id_fascicolo),
    numero: asText(raw.numero),
    anno: asNumber(raw.anno),
    ufficio_codice: asText(raw.ufficio_codice),
    ufficio_nome: asText(raw.ufficio_nome),
    procedimento: asText(raw.procedimento),
    sub_procedimento: asText(raw.sub_procedimento),
    id_dfa: asText(raw.id_dfa),
    registro_portale: asText(raw.registro_portale),
    tipo_registro: asText(raw.tipo_registro || raw.registro_portale),
    servizio_pst: asText(raw.servizio_pst),
  }
}

function previewCount(preview: JsonRecord, key: string): number {
  const counts = asRecord(preview.counts)
  const counted = asNumber(counts[key])
  if (key === 'documenti') {
    const docs = pstCatalogDocuments(preview)
    if (docs.length) return docs.length
  }
  if (key === 'eventi') {
    const timelineRows = previewEvents(preview)
    if (timelineRows.length) return Math.max(counted, timelineRows.length)
  }
  if (counted) return counted
  const value = preview[key]
  if (Array.isArray(value)) return value.length
  if (isRecord(value)) return Object.keys(value).length
  return 0
}

function previewIdentity(preview: JsonRecord): JsonRecord {
  return asRecord(preview.identity || preview.fascicolo || preview.procedimento || preview.ricorso || preview.controversia)
}

function rawPreviewDocumentTitle(row: JsonRecord): string {
  return asText(row.nome || row.nome_documento || row.nome_file_originale || row.filename || row.name)
}

function pstPreviewDocumentIsDownloadable(row: JsonRecord, index: number): boolean {
  const identifiers = pstDocumentIdentifierValues(row)
  if (!identifiers.length) return false
  const title = rawPreviewDocumentTitle(row)
  const type = asText(row.tipo_atto || row.tipo)
  const date = asText(row.data_deposito || row.data_documento || row.data)
  const searchable = normaliseSearch([title, type].filter(Boolean).join(' '))
  if (/\.(pdf|p7m|xml|eml|msg|docx?|rtf|txt)$/i.test(title)) return true
  if (type && normaliseSearch(type) !== 'documento' && (date || identifiers.some((id) => /\d{4,}/.test(id)))) return true
  if (date && title && !/^[A-ZÀ-Ý' -]{2,42}$/.test(title)) return true
  return /\b(citazione|sentenza|verbale|ordinanza|decreto|scritti|note|produzione|intimazione|consegna)\b/.test(searchable)
}

function pstDocumentHasDirectPortalDownload(row: JsonRecord): boolean {
  const url = asText(row.download_url || row.download_url_portale)
  const mode = asText(row.download_mode || row.modalita_download).toLowerCase()
  return Boolean(url.includes('downloadDocumentoSemplice.action') || mode === 'downloaddocumentosemplice')
}

function pstPreviewDocumentContentKey(row: JsonRecord, index: number): string {
  const rawTitle = rawPreviewDocumentTitle(row) || previewDocumentTitle(row, index)
  const title = normaliseSearch(rawTitle)
  if (!title || /^documento(\s+\d+)?$/.test(title)) return ''
  const specificTitle = /\.(pdf|p7m|xml|eml|msg|docx?|rtf|txt)$/i.test(rawTitle) || title.length > 8
  if (!specificTitle) return ''
  const date = asText(row.data_documento || row.data_deposito || row.data)
  const type = normaliseSearch(asText(row.tipo_atto || row.tipo))
  const sender = normaliseSearch(asText(row.mittente || row.depositante))
  const deposit = asText(row.id_deposito || row.id_deposito_esterno || row.id_deposito_pct)
  const parent = normaliseSearch(asText(row.id_documento_padre || row.parent_id_documento || row.parent_nome))
  const role = row.is_allegato || parent ? 'allegato' : 'principale'
  return [title, date, type, sender, deposit, parent, role].filter(Boolean).join('::')
}

function pstPreviewDocumentPresentationKey(row: JsonRecord, index: number): string {
  const title = normaliseSearch(rawPreviewDocumentTitle(row) || previewDocumentTitle(row, index))
  const date = asText(row.data_documento || row.data_deposito || row.data)
  const type = normaliseSearch(asText(row.tipo_atto || row.tipo))
  const sender = normaliseSearch(asText(row.mittente || row.depositante))
  // Il PST può ripetere lo stesso catalogo in risposta alla ricerca e nel
  // dettaglio del fascicolo, attribuendogli identificativi di contenitore
  // diversi. Un file con gli stessi metadati esposti va mostrato e scaricato
  // una sola volta: l'identificativo migliore viene mantenuto sotto.
  return title && date && type ? [title, date, type, sender].join('::') : ''
}

function mergePstPreviewDocumentRows(current: JsonRecord, incoming: JsonRecord): JsonRecord {
  const merged: JsonRecord = { ...current }
  Object.entries(incoming).forEach(([key, value]) => {
    const existing = merged[key]
    if (existing === undefined || existing === null || existing === '' || (Array.isArray(existing) && !existing.length)) {
      merged[key] = value
    }
  })
  const candidates = uniquePstValues([
    ...asList(current.id_documento_candidates).map((value) => asText(value)),
    ...pstDocumentIdentifierValues(current),
    ...asList(incoming.id_documento_candidates).map((value) => asText(value)),
    ...pstDocumentIdentifierValues(incoming),
  ])
  if (candidates.length) merged.id_documento_candidates = candidates
  return merged
}

/**
 * Il Local Signer può rendere il medesimo catalogo in rami diversi della
 * risposta (documenti, catalogo, snapshot e sezioni). Non scegliere il primo
 * ramo non vuoto: gli allegati aggiuntivi possono essere presenti soltanto in
 * uno degli altri rami, soprattutto fra versioni differenti del connettore.
 */
function pstCatalogRows(...sources: JsonRecord[]): JsonRecord[] {
  return sources.flatMap((source) => {
    const sections = asRecord(source.sezioni)
    return [
      source.documenti,
      source.documents,
      source.catalogo,
      source.documenti_catalogo,
      source.documentiCatalogo,
      source.catalogo_documenti,
      source.catalogoDocumenti,
      sections.documenti_fascicolo,
      sections.documentiFascicolo,
      sections.documenti_catalogo,
      sections.documentiCatalogo,
      sections.allegati,
      sections.attachments,
      source.allegati,
      source.attachments,
    ].flatMap((rows) => asList(rows).map(asRecord))
  })
}

function pstCatalogDocuments(preview: JsonRecord): JsonRecord[] {
  const flatten = (rows: JsonRecord[], parent?: JsonRecord): JsonRecord[] => rows.flatMap((row) => {
    const current = parent && !asText(row.parent_id_documento || row.id_documento_padre)
      ? {
          ...row,
          parent_id_documento: asText(parent.id_documento || parent.id_cat || parent.id_reperto),
          id_documento_padre: asText(parent.id_documento || parent.id_cat || parent.id_reperto),
          parent_nome: asText(parent.nome || parent.nome_documento),
          is_allegato: true,
        }
      : row
    const children = [
      ...asList(row.allegati).map(asRecord),
      ...asList(row.attachments).map(asRecord),
      ...asList(row.children).map(asRecord),
      ...asList(row.documenti_collegati).map(asRecord),
      ...asList(row.docs_secondari).map(asRecord),
      ...asList(row.docsSecondari).map(asRecord),
    ]
    return children.length ? [current, ...flatten(children, current)] : [current]
  })
  const snapshot = asRecord(preview.snapshot)
  const mergedRows: JsonRecord[] = []
  const seenIdentity = new Set<string>()
  const seenContent = new Set<string>()
  const presentationIndex = new Map<string, number>()
  const appendRows = (rows: JsonRecord[]) => {
    for (const row of rows) {
      const ids = pstDocumentIdentifierValues(row).join('|')
      const identityKey = [
        ids,
        normaliseSearch(rawPreviewDocumentTitle(row)),
        asText(row.data_documento || row.data_deposito || row.data),
        asText(row.id_deposito || row.id_deposito_esterno || row.id_deposito_pct),
      ].filter(Boolean).join('::')
      const contentKey = pstPreviewDocumentContentKey(row, mergedRows.length)
      const presentationKey = pstPreviewDocumentPresentationKey(row, mergedRows.length)
      const duplicateIndex = presentationKey ? presentationIndex.get(presentationKey) : undefined
      if (duplicateIndex !== undefined) {
        mergedRows[duplicateIndex] = mergePstPreviewDocumentRows(mergedRows[duplicateIndex], row)
        continue
      }
      if ((identityKey && seenIdentity.has(identityKey)) || (contentKey && seenContent.has(contentKey))) continue
      if (identityKey) seenIdentity.add(identityKey)
      if (contentKey) seenContent.add(contentKey)
      if (presentationKey) presentationIndex.set(presentationKey, mergedRows.length)
      mergedRows.push(row)
    }
  }
  appendRows(flatten(pstCatalogRows(preview)))
  appendRows(flatten(pstCatalogRows(snapshot)))
  appendRows(asList(preview.depositi).map(asRecord).flatMap((deposito) => {
    const docs = flatten(asList(deposito.documenti).map(asRecord))
    return docs.map((documento) => ({
      ...documento,
      id_deposito_pct: asText(documento.id_deposito_pct || deposito.id_deposito_pct),
      id_deposito_esterno: asText(documento.id_deposito_esterno || deposito.id_deposito_esterno || deposito.id_deposito),
      tipo_atto: asText(documento.tipo_atto || deposito.tipo_atto),
      data_deposito: asText(documento.data_deposito || deposito.data_deposito),
      mittente: asText(documento.mittente || deposito.mittente),
    }))
  }))
  return mergedRows
}

function pstPreviewDocuments(preview: JsonRecord): JsonRecord[] {
  return pstCatalogDocuments(preview)
    .filter((row, index) => pstPreviewDocumentIsDownloadable(row, index))
}

function previewPersonName(item: unknown): string {
  if (!isRecord(item)) return asText(item)
  const nested = item.parte || item.soggetto || item.anagrafica
  const cognome = asText(item.cognome || item.cognome_persona)
  const nome = asText(item.nome_persona || item.nome_proprio)
  if (cognome && nome) return `${cognome} ${nome}`
  const direct = asText(
    item.nominativo
    || item.nome
    || item.denominazione
    || item.ragione_sociale
    || item.name
    || item.label,
  )
  if (direct) return direct
  return isRecord(nested) ? previewPersonName(nested) : ''
}

function previewPeople(preview: JsonRecord): string[] {
  const values: string[] = []
  const seen = new Set<string>()
  const append = (value: unknown) => {
    const text = asText(value)
    const key = normaliseSearch(text)
    if (text && !seen.has(key)) {
      seen.add(key)
      values.push(text)
    }
  }
  const identity = previewIdentity(preview)
  const payload = asRecord(preview.payload)
  const snapshot = asRecord(preview.snapshot)
  const snapshotIdentity = asRecord(snapshot.fascicolo || snapshot.identity || snapshot.procedimento || snapshot.ricorso || snapshot.controversia)
  const collect = (source: unknown) => {
    const rows = Array.isArray(source) ? source : (isRecord(source) ? Object.values(source) : [])
    rows.forEach((item) => append(previewPersonName(item)))
  }
  ;[
    preview.parti,
    preview.controparti,
    preview.parti_dettaglio,
    preview.anagrafiche,
    identity.parti,
    identity.controparti,
    identity.parti_dettaglio,
    identity.anagrafiche,
    payload.parti,
    payload.controparti,
    payload.parti_dettaglio,
    snapshot.parti,
    snapshot.controparti,
    snapshot.parti_dettaglio,
    snapshotIdentity.parti,
    snapshotIdentity.controparti,
    snapshotIdentity.parti_dettaglio,
  ].forEach(collect)
  return values
}

function previewPartyMetric(preview: JsonRecord, parties: string[]): number {
  return parties.length || previewCount(preview, 'parti')
}

function previewPartyCountLabel(preview: JsonRecord, parties: string[]): string {
  const rawRows = previewCount(preview, 'parti')
  const uniqueNames = parties.length
  if (!uniqueNames && rawRows) return 'Righe PST rilevate'
  if (!uniqueNames) return 'Nessuna parte indicata'
  if (rawRows > uniqueNames) return `${uniqueNames} nominativi unici, ${rawRows} righe PST`
  return `${uniqueNames} nominativi visualizzati`
}

function previewEvents(preview: JsonRecord): JsonRecord[] {
  const groups: Array<[string, unknown[]]> = [
    ['eventi', asList(preview.eventi)],
    ['udienze', asList(preview.udienze)],
    ['comunicazioni', asList(preview.comunicazioni)],
    ['istanze', asList(preview.istanze)],
    ['depositi_telematici', asList(preview.depositi_telematici)],
  ]
  const rows: JsonRecord[] = groups.flatMap(([source, values]) => values.map((value, index) => {
    const row: JsonRecord = {
      ...asRecord(value),
      __pst_event_source: source,
      __pst_event_index: index,
    }
    return row
  }))
  // Lo storico PST può esporre righe con lo stesso titolo/data in sezioni diverse.
  // Non vanno collassate: l'avvocato deve poter decidere e classificare ogni riga.
  return rows
}

function pstEventSelectionKey(row: JsonRecord): string {
  return [
    asText(row.__pst_event_source, 'eventi'),
    asText(row.id || row.evento_uid || row.udienza_uid),
    asText(row.label || row.tipo || row.tipo_atto || row.oggetto),
    asText(row.data || row.data_evento || row.data_udienza || row.data_deposito),
    asText(row.__pst_event_index),
  ].join('::')
}

function filterPreviewForSelectedEvents(
  preview: JsonRecord,
  selectedEventKeys: string[],
  classifications: Readonly<Record<string, string>>,
): JsonRecord {
  if (!selectedEventKeys.length) {
    return {
      ...preview,
      identity: { ...asRecord(preview.identity), data_udienza: '' },
      eventi: [],
      udienze: [],
      comunicazioni: [],
      istanze: [],
      depositi_telematici: [],
      counts: { ...asRecord(preview.counts), eventi: 0, udienze: 0, comunicazioni: 0, istanze: 0, esiti: 0 },
    }
  }
  const selected = new Set(selectedEventKeys)
  const next: JsonRecord = { ...preview }
  const countKeys = ['eventi', 'udienze', 'comunicazioni', 'istanze', 'depositi_telematici'] as const
  countKeys.forEach((source) => {
    next[source] = asList(preview[source]).map(asRecord).flatMap((row, index) => {
      const key = pstEventSelectionKey({ ...row, __pst_event_source: source, __pst_event_index: index })
      if (!selected.has(key)) return []
      const classification = asText(classifications[key])
      return [{
        ...row,
        ...(classification ? { classificazione_importazione: classification } : {}),
      }]
    })
  })
  const counts = { ...asRecord(preview.counts) }
  counts.eventi = asList(next.eventi).length
  counts.udienze = asList(next.udienze).length
  counts.comunicazioni = asList(next.comunicazioni).length
  counts.istanze = asList(next.istanze).length
  counts.esiti = asList(next.depositi_telematici).length
  next.counts = counts
  const selectedHearing = [
    ...asList(next.udienze),
    ...asList(next.eventi).filter((row) => asText(asRecord(row).classificazione_importazione) === 'Udienza'),
  ].map(asRecord).find((row) => {
    const classification = asText(row.classificazione_importazione)
    return !classification || classification === 'Udienza'
  })
  next.identity = {
    ...asRecord(preview.identity),
    data_udienza: selectedHearing
      ? asText(selectedHearing.data || selectedHearing.data_udienza || selectedHearing.data_evento)
      : '',
  }
  return next
}

function previewPartyName(row: JsonRecord): string {
  return asText(row.nome || row.denominazione || row.ragione_sociale || row.descrizione || previewPersonName(row))
}

function pstPartySelectionKey(row: JsonRecord, index: number): string {
  return [
    normaliseSearch(previewPartyName(row)),
    asText(row.codice_fiscale || row.cf || row.codice),
    normaliseSearch(asText(row.tipo || row.ruolo)),
    String(index),
  ].join('::')
}

function pstPreviewParties(preview: JsonRecord, selection: JsonRecord | null): JsonRecord[] {
  const payload = asRecord(selection?.payload)
  const detailRows = [
    ...asList(preview.parti_dettaglio).map(asRecord),
    ...asList(payload.parti_dettaglio).map(asRecord),
  ].filter((row) => previewPartyName(row))
  const detailed: JsonRecord[] = []
  const detailedIndexByName = new Map<string, number>()
  const detailedIndexByFiscalCode = new Map<string, number>()
  for (const row of detailRows) {
    const nameKey = normaliseSearch(previewPartyName(row))
    const fiscalCode = normaliseSearch(asText(row.codice_fiscale || row.cf || row.codice))
    const indexedByFiscalCode = fiscalCode ? detailedIndexByFiscalCode.get(fiscalCode) : undefined
    const duplicateIndex = indexedByFiscalCode ?? detailedIndexByName.get(nameKey)
    if (duplicateIndex !== undefined) {
      detailed[duplicateIndex] = { ...row, ...detailed[duplicateIndex] }
      continue
    }
    const index = detailed.length
    detailed.push(row)
    if (nameKey) detailedIndexByName.set(nameKey, index)
    if (fiscalCode) detailedIndexByFiscalCode.set(fiscalCode, index)
  }
  const seenNames = new Set(detailed.map((row) => normaliseSearch(previewPartyName(row))).filter(Boolean))
  const simple = [
    ...asList(preview.parti),
    ...asList(preview.controparti),
    ...asList(selection?.parti),
    ...asList(selection?.controparti),
  ].flatMap((value) => {
    const name = asText(value)
    const key = normaliseSearch(name)
    if (!name || seenNames.has(key)) return []
    seenNames.add(key)
    return [{ nome: name }]
  })
  return [...detailed, ...simple]
}

function selectionWithSelectedPstParties(selection: JsonRecord, selectedParties: JsonRecord[]): JsonRecord {
  const payload = asRecord(selection.payload)
  const originalParti = new Set(asList(selection.parti).map((item) => normaliseSearch(asText(item))))
  const originalControparti = new Set(asList(selection.controparti).map((item) => normaliseSearch(asText(item))))
  const details = selectedParties.map((row) => ({ ...row }))
  const names = details.map(previewPartyName).filter(Boolean)
  const parti = names.filter((name) => originalParti.has(normaliseSearch(name)))
  const controparti = names.filter((name) => originalControparti.has(normaliseSearch(name)))
  const isCounterparty = (name: string) => /convenuto|resistente|controparte/i.test(
    asText(details.find((row) => previewPartyName(row) === name)?.tipo),
  )
  return {
    ...selection,
    parti: parti.length ? parti : names.filter((name) => !isCounterparty(name)),
    controparti: controparti.length ? controparti : names.filter(isCounterparty),
    payload: { ...payload, parti: names, parti_dettaglio: details },
  }
}

function previewDocumentTitle(row: JsonRecord, index: number): string {
  return asText(
    row.nome
    || row.nome_documento
    || row.nome_file_originale
    || row.filename
    || row.name,
    `Documento ${index + 1}`,
  )
}

function previewDocumentMeta(row: JsonRecord): string {
  return [
    asText(row.tipo_atto || row.tipo),
    italianDate(row.data_deposito || row.data_documento || row.data),
    asText(row.mittente),
  ].filter(Boolean).join(' - ')
}

const scadenziarioDocumentHints: Array<[string, string[]]> = [
  ['Fissazione termine', ['fissazione', 'termine']],
  ['Fissazione udienza', ['fissazione', 'udienza']],
  ['Sostituzione udienza', ['sostituzione', 'udienza']],
  ['Rinvio udienza', ['rinvio', 'udienza']],
  ['Trattazione scritta', ['trattazione', 'scritta']],
  ['Termine note', ['termine', 'note']],
  ['Verbale udienza', ['verbale', 'udienza']],
  ['Comunicazione udienza', ['comunicazione', 'udienza']],
  ['Ordinanza con termini', ['ordinanza', 'termine']],
  ['Decreto con termini', ['decreto', 'termine']],
  ['Provvedimento con termini', ['provvedimento', 'termine']],
]

function compactDeadlineText(value: string): string {
  return normaliseSearch(value).replace(/[^a-z0-9]+/g, '')
}

function deadlineDocumentReason(row: JsonRecord, index: number): string {
  const searchable = [
    previewDocumentTitle(row, index),
    asText(row.tipo_atto || row.tipo),
    asText(row.descrizione || row.oggetto),
  ].join(' ')
  const compact = compactDeadlineText(searchable)
  const match = scadenziarioDocumentHints.find(([, tokens]) => (
    tokens.every((token) => compact.includes(compactDeadlineText(token)))
  ))
  return match ? match[0] : ''
}

function previewDeadlineSourceDocuments(preview: JsonRecord): JsonRecord[] {
  const direct = asList(preview.documenti_scadenziario || preview.documentiScadenziario).map(asRecord)
  if (direct.length) return direct
  const identity = previewIdentity(preview)
  if (asText(identity.data_udienza) || asList(preview.udienze).length) return []
  return pstPreviewDocuments(preview)
    .map((row, index) => ({ ...row, motivo: deadlineDocumentReason(row, index) }))
    .filter((row) => asText(row.motivo))
}

function previewStructuredHearingLabel(preview: JsonRecord): string {
  const identity = previewIdentity(preview)
  const identityDate = italianDate(identity.data_udienza)
  if (identityDate) return identityDate
  const structured = asList(preview.udienze).map(asRecord).find((row) => italianDate(row.data || row.data_udienza))
  return structured ? italianDate(structured.data || structured.data_udienza) : ''
}

function previewIdentityRows(identity: JsonRecord, selection: AcquisitionResult | null): Array<[string, string]> {
  return [
    ['R.G.', asText(identity.numero_rg || identity.rg || identity.numero || selection?.title, 'n.d.')],
    ['Ufficio', asText(identity.ufficio_nome || identity.ufficio || identity.tribunale || identity.court, 'Ufficio non indicato')],
    ['Procedimento', asText(identity.procedimento || identity.ruolo || identity.tipo_registro || identity.tipo, 'n.d.')],
    ['Stato', asText(identity.stato || identity.fase, 'n.d.')],
    ['Sezione', asText(identity.sezione || identity.sub_procedimento, 'n.d.')],
    ['Oggetto', asText(identity.oggetto || identity.materia || identity.reato, 'n.d.')],
    ['Iscrizione', italianDate(identity.data_iscrizione || identity.data_deposito)],
    ['Ultima attività', italianDate(identity.ultima_attivita || identity.data_udienza)],
  ]
}

function formatDownloadFailure(row: JsonRecord, index: number): string {
  const name = asText(row.nome_documento || row.nome || row.id_documento, `Documento ${index + 1}`)
  const detail = asText(row.errore || row.message, 'non scaricato')
  return `${name}: ${detail}`
}

function pstDocumentIdentifierValues(item: JsonRecord): string[] {
  const values: string[] = []
  const weakValues: string[] = []
  const appendTo = (target: string[], value: unknown) => {
    const text = asText(value)
    if (!text || text.startsWith('#') || target.includes(text)) return
    target.push(text)
  }
  ;[
    item.id_reperto,
    item.idReperto,
    item.idRaccoglitore,
    item.id_raccoglitore,
    item.msg_id,
    item.msgId,
    item.msgid,
  ].forEach((value) => appendTo(weakValues, value))
  const appendStrong = (value: unknown) => {
    const text = asText(value)
    if (!text || weakValues.includes(text)) return
    appendTo(values, text)
  }
  asList(item.id_documento_candidates).forEach(appendStrong)
  ;[
    item.id_documento,
    item.id_documento_portale,
    item.idDocumento,
    item.idDoc,
    item.id_cat,
    item.idCat,
    item.id_repeatto,
    item.idRepeatto,
    item.idRepeatTo,
    item.numero_documento,
    item.numeroDocumento,
    item.id_doc_mittente,
    item.idDocMittente,
  ].forEach(appendStrong)
  return values.length ? values : weakValues
}

function pstDocumentSelectionKey(item: JsonRecord, index: number): string {
  const identifiers = pstDocumentIdentifierValues(item).join('|')
  const deposito = asText(item.id_deposito_pct || item.id_deposito_esterno || item.id_deposito)
  const title = normaliseSearch(previewDocumentTitle(item, index))
  const date = asText(item.data_documento || item.data_deposito || item.data)
  const type = normaliseSearch(asText(item.tipo_atto || item.tipo))
  return [identifiers, deposito, title, date, type, String(index)].filter(Boolean).join('::')
}

function pstDocumentsMatch(left: JsonRecord, right: JsonRecord): boolean {
  const leftIds = new Set(pstDocumentIdentifierValues(left))
  const rightIds = pstDocumentIdentifierValues(right)
  if (rightIds.some((id) => leftIds.has(id))) return true
  const leftName = normaliseSearch(previewDocumentTitle(left, 0))
  const rightName = normaliseSearch(previewDocumentTitle(right, 0))
  if (!leftName || leftName !== rightName) return false
  const leftDeposit = asText(left.id_deposito_pct || left.id_deposito_esterno || left.id_deposito)
  const rightDeposit = asText(right.id_deposito_pct || right.id_deposito_esterno || right.id_deposito)
  const leftDate = asText(left.data_documento || left.data_deposito || left.data)
  const rightDate = asText(right.data_documento || right.data_deposito || right.data)
  return (!leftDeposit || !rightDeposit || leftDeposit === rightDeposit)
    && (!leftDate || !rightDate || leftDate === rightDate)
}

function pstDocumentsShareIdentifier(left: JsonRecord, right: JsonRecord): boolean {
  const leftIds = new Set(pstDocumentIdentifierValues(left))
  const rightIds = pstDocumentIdentifierValues(right)
  return leftIds.size > 0 && rightIds.some((id) => leftIds.has(id))
}

function acquisitionFilePstRecord(file: AcquisitionFile): JsonRecord {
  return {
    nome: file.nome,
    nome_documento: file.nome,
    nome_file_originale: file.nome_file_originale,
    filename: file.nome_file_originale || file.nome,
    data_documento: file.data_documento,
    data_deposito: file.data_documento,
    id_documento: file.id_documento_portale,
    id_documento_portale: file.id_documento_portale,
    id_deposito: file.id_deposito_esterno,
    id_deposito_esterno: file.id_deposito_esterno,
    id_deposito_pct: file.id_deposito_pct,
    tipo_atto: file.tipo_atto,
    tipo: file.tipo,
    id_cat: file.id_cat,
    idCat: file.id_cat,
    id_repeatto: file.id_repeatto,
    idRepeatto: file.id_repeatto,
    id_reperto: asText(file.id_reperto),
    idReperto: asText(file.id_reperto),
    msg_id: file.msg_id,
    msgId: file.msg_id,
    numero_documento: file.numero_documento,
    numeroDocumento: file.numero_documento,
    id_doc_mittente: file.id_doc_mittente,
    idDocMittente: file.id_doc_mittente,
  }
}

function filterDownloadedFilesForSelectedPstDocuments(files: AcquisitionFile[], selectedDocuments: JsonRecord[]): AcquisitionFile[] {
  if (!selectedDocuments.length) return files
  return files.filter((file) => selectedDocuments.some((doc) => pstDocumentsMatch(acquisitionFilePstRecord(file), doc)))
}

function missingPstDocumentsForDownload(selectedDocuments: JsonRecord[], files: AcquisitionFile[]): JsonRecord[] {
  if (!selectedDocuments.length) return []
  return selectedDocuments.filter((doc) => !files.some((file) => pstDocumentsMatch(acquisitionFilePstRecord(file), doc)))
}

function pstDocumentIsProvision(row: JsonRecord): boolean {
  return /sentenza|ordinanza|decreto|provvedimento/i.test(asText(row.tipo_atto || row.tipo))
}

function filterPreviewForSelectedDocuments(preview: JsonRecord, selectedDocuments: JsonRecord[]): JsonRecord {
  if (!selectedDocuments.length) return preview
  const allDocuments = pstPreviewDocuments(preview)
  if (!allDocuments.length || selectedDocuments.length >= allDocuments.length) return preview
  const selected = selectedDocuments.map(asRecord)
  const documenti = allDocuments.flatMap((doc) => {
    const selectedDocument = selected.find((candidate) => pstDocumentsMatch(doc, candidate))
    return selectedDocument ? [selectedDocument] : []
  })
  const depositi: JsonRecord[] = []
  asList(preview.depositi).map(asRecord).forEach((deposito) => {
    const depositoDocumenti = asList(deposito.documenti)
      .map(asRecord)
      .filter((doc) => selected.some((candidate) => pstDocumentsMatch(doc, candidate)))
    if (depositoDocumenti.length) {
      depositi.push({ ...deposito, documenti: depositoDocumenti })
    }
  })
  const documentiScadenziario = previewDeadlineSourceDocuments({ ...preview, documenti, documenti_scadenziario: [] })
  return {
    ...preview,
    documenti,
    documenti_scadenziario: documentiScadenziario,
    depositi,
    counts: {
      ...asRecord(preview.counts),
      documenti: documenti.length,
      provvedimenti: documenti.filter(pstDocumentIsProvision).length,
      depositi: depositi.length,
      fonti_scadenziario: documentiScadenziario.length,
    },
  }
}

function pstDownloadDocumentPayload(item: JsonRecord, original: boolean): JsonRecord {
  return {
    id_documento: asText(item.id_documento || item.id_documento_portale),
    nome_documento: asText(item.nome || item.nome_documento || item.nome_file_originale),
    id_cat: asText(item.id_cat),
    id_repeatto: asText(item.id_repeatto),
    id_reperto: asText(item.id_reperto),
    msg_id: asText(item.msg_id),
    numero_documento: asText(item.numero_documento),
    id_doc_mittente: asText(item.id_doc_mittente),
    id_documento_candidates: pstDocumentIdentifierValues(item),
    data_documento: asText(item.data_documento || item.data_deposito),
    id_deposito_esterno: asText(item.id_deposito_esterno || item.id_deposito),
    id_deposito_pct: asText(item.id_deposito_pct),
    tipo_atto: asText(item.tipo_atto),
    tipo: asText(item.tipo),
    id_documento_padre: asText(item.id_documento_padre || item.parent_id_documento),
    parent_nome: asText(item.parent_nome),
    is_allegato: Boolean(item.is_allegato),
    original,
    original_documento_portale: original,
    modalita_documento_portale: original ? 'originale' : 'copia',
  }
}

function issueRows(analysis: JsonRecord, key: string): JsonRecord[] {
  const direct = asList(analysis[key]).map(asRecord)
  if (direct.length) return direct
  const grouped = asRecord(analysis.issues)
  return asList(grouped[key]).map(asRecord)
}

function importSummary(result: JsonRecord): JsonRecord {
  const summary = asRecord(result.summary)
  if (Object.keys(summary).length) return summary
  const nested = asRecord(asRecord(result.result).summary)
  if (Object.keys(nested).length) return nested
  return asRecord(result.result || result)
}

function fileDate(value: number): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toISOString().slice(0, 10)
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error(`Impossibile leggere il file ${file.name}`))
    reader.onload = () => resolve(String(reader.result || ''))
    reader.readAsDataURL(file)
  })
}

function readFileAsText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error(`Impossibile leggere il file ${file.name}`))
    reader.onload = () => resolve(String(reader.result || ''))
    reader.readAsText(file)
  })
}

const PST_ANTEPRIMA_ALTERNATIVA = 'Se il portale resta non disponibile, apri il fascicolo in IUSENTRA e carica nella sezione Documenti i file già scaricati.'

async function collectAcquisitionFiles(rows: readonly File[], originalMode: boolean): Promise<AcquisitionFile[]> {
  const collected: AcquisitionFile[] = []
  for (const file of rows) {
    const dataUrl = await readFileAsDataUrl(file)
    const [, content = dataUrl] = dataUrl.split(',', 2)
    let payloadJson: JsonRecord | null = null
    if (/\.json$/i.test(file.name)) {
      const parsed = JSON.parse(await readFileAsText(file)) as unknown
      payloadJson = isRecord(parsed) ? parsed : null
    }
    const path = asText((file as File & { webkitRelativePath?: string }).webkitRelativePath)
    collected.push({
      nome: file.name,
      nome_file_originale: file.name,
      contenuto_b64: content,
      payload_json: payloadJson,
      origine: path ? `upload-cartella:${path}` : `upload:${file.name}`,
      data_documento: fileDate(file.lastModified),
      content_type: asText(file.type),
      id_documento_portale: '',
      id_deposito_esterno: '',
      id_deposito_pct: '',
      tipo_atto: '',
      tipo: '',
      original_documento_portale: originalMode,
      modalita_documento_portale: originalMode ? 'originale' : 'copia',
    })
  }
  return collected
}

function assistantFilesToAcquisitionFiles(rows: unknown[], originalMode: boolean): AcquisitionFile[] {
  const collected: AcquisitionFile[] = []
  for (const value of rows) {
    const row = asRecord(value)
    const filename = asText(row.filename || row.name || row.nome || row.nome_file || row.nomeFile || row.nome_documento || row.nomeDocumento)
    const content = asText(row.content_base64 || row.base64 || row.contenuto_b64 || row.contenuto_base64 || row.contenutoBase64 || row.file_base64 || row.fileBase64 || row.bytes_base64 || row.bytesBase64)
    if (!filename || !content) continue
    collected.push({
      nome: filename,
      nome_file_originale: asText(row.nome_file_originale || row.nomeFileOriginale || filename),
      contenuto_b64: content,
      payload_json: null,
      origine: asText(row.source || row.local_temp_ref, `sessione-assistita:${filename}`),
      data_documento: asText(row.detected_at).slice(0, 10),
      content_type: asText(row.content_type),
      id_documento_portale: asText(row.id_documento_portale || row.id_documento || row.idDocumento || row.idDoc),
      id_deposito_esterno: asText(row.id_deposito_esterno || row.id_deposito || row.idDeposito),
      id_deposito_pct: asText(row.id_deposito_pct),
      tipo_atto: asText(row.tipo_atto),
      tipo: asText(row.tipo),
      id_cat: asText(row.id_cat || row.idCat),
      id_repeatto: asText(row.id_repeatto || row.idRepeatto || row.idRepeatTo),
      id_reperto: asText(row.id_reperto || row.idReperto),
      msg_id: asText(row.msg_id || row.msgId || row.msgid),
      numero_documento: asText(row.numero_documento || row.numeroDocumento),
      id_doc_mittente: asText(row.id_doc_mittente || row.idDocMittente),
      id_documento_padre: asText(row.id_documento_padre || row.parent_id_documento),
      parent_nome: asText(row.parent_nome),
      is_allegato: Boolean(row.is_allegato),
      original_documento_portale: originalMode,
      modalita_documento_portale: originalMode ? 'originale' : 'copia',
    })
  }
  return collected
}

function signerFilesToAcquisitionFiles(rows: unknown[], originalMode: boolean): AcquisitionFile[] {
  const collected: AcquisitionFile[] = []
  for (const value of rows) {
    const row = asRecord(value)
    const filename = asText(row.nome || row.filename || row.name || row.nome_documento || row.nomeDocumento || row.nome_file || row.nomeFile || row.nome_file_originale || row.nomeFileOriginale)
    const content = asText(row.contenuto_b64 || row.content_base64 || row.base64 || row.contenuto_base64 || row.contenutoBase64 || row.file_base64 || row.fileBase64 || row.bytes_base64 || row.bytesBase64)
    if (!filename || !content) continue
    collected.push({
      nome: filename,
      nome_file_originale: asText(row.nome_file_originale || row.nomeFileOriginale || row.filename || row.name || row.nome_file || filename),
      contenuto_b64: content,
      payload_json: null,
      origine: asText(row.origine || row.source, `pst:${filename}`),
      data_documento: asText(row.data_documento || row.data_deposito || row.detected_at).slice(0, 10),
      content_type: asText(row.content_type),
      id_documento_portale: asText(row.id_documento_portale || row.id_documento || row.idDocumento || row.idDoc),
      id_deposito_esterno: asText(row.id_deposito_esterno || row.id_deposito || row.idDeposito),
      id_deposito_pct: asText(row.id_deposito_pct),
      tipo_atto: asText(row.tipo_atto),
      tipo: asText(row.tipo),
      id_cat: asText(row.id_cat || row.idCat),
      id_repeatto: asText(row.id_repeatto || row.idRepeatto || row.idRepeatTo),
      id_reperto: asText(row.id_reperto || row.idReperto),
      msg_id: asText(row.msg_id || row.msgId || row.msgid),
      numero_documento: asText(row.numero_documento || row.numeroDocumento),
      id_doc_mittente: asText(row.id_doc_mittente || row.idDocMittente),
      id_documento_padre: asText(row.id_documento_padre || row.parent_id_documento),
      parent_nome: asText(row.parent_nome),
      is_allegato: Boolean(row.is_allegato),
      original_documento_portale: 'original_documento_portale' in row ? Boolean(row.original_documento_portale) : originalMode,
      modalita_documento_portale: asText(row.modalita_documento_portale) === 'originale' || ('original_documento_portale' in row ? Boolean(row.original_documento_portale) : originalMode) ? 'originale' : 'copia',
    })
  }
  return collected
}

function acquisitionFileMergeKey(file: AcquisitionFile): string {
  const portalIds = [
    file.id_cat,
    file.id_documento_portale,
    file.id_deposito_pct,
    file.id_deposito_esterno,
    file.id_repeatto,
    file.id_reperto,
    file.msg_id,
    file.numero_documento,
    file.id_doc_mittente,
  ].map((value) => asText(value)).filter(Boolean).join('|')
  const name = file.nome_file_originale.toLowerCase() || file.nome.toLowerCase()
  const metadata = [
    file.data_documento,
    file.tipo_atto,
    file.tipo,
    file.id_documento_padre,
    file.parent_nome,
    file.is_allegato ? 'allegato' : '',
  ].map((value) => asText(value)).filter(Boolean).join('|')
  if (portalIds) return `pst:${portalIds}::${name}::${metadata}`
  return `file:${name}::${file.contenuto_b64.length}::${file.contenuto_b64.slice(0, 96)}`
}

function mergeAcquisitionFiles(current: AcquisitionFile[], incoming: AcquisitionFile[]): AcquisitionFile[] {
  const merged = [...current]
  const seen = new Set(current.map(acquisitionFileMergeKey))
  for (const file of incoming) {
    const key = acquisitionFileMergeKey(file)
    if (seen.has(key)) continue
    seen.add(key)
    merged.push(file)
  }
  return merged
}

function authorisedPayload(files: AcquisitionFile[]): JsonRecord | null {
  for (const file of files) {
    const payload = file.payload_json
    if (!payload) continue
    const nested = payload.payload || payload.raw_payload
    if (isRecord(nested)) return nested
    if (payload.selection || payload.preview || payload.fascicolo || payload.procedimento || payload.ricorso || payload.controversia) {
      return payload
    }
  }
  return null
}

function AcquisitionWizard({
  surfaceId,
  data,
  localEvents = [],
}:{
  surfaceId: TelematicoSurfaceId
  data: TelematicoSurfaceData
  localEvents?: AcquisitionHistoryEvent[]
}) {
  const portal = portalFromSurface(surfaceId, data)
  const visible = isAcquisitionPath(portal)
  const portalUsesOfficialAssistant = isOfficialAssistantPortal(portal)
  const accessoRichiesto = new URLSearchParams(window.location.search).get('passo') === 'accesso'
  const passoIniziale = portalUsesOfficialAssistant || accessoRichiesto ? 1 : 2
  const [step, setStep] = useState(passoIniziale)
  const [busy, setBusy] = useState('')
  useBusyActivity(Boolean(busy), 'Operazione sul portale in corso…')
  const [message, setMessage] = useState('')
  const [status, setStatus] = useState<JsonRecord>({})
  const targetDocument = useMemo(() => acquisitionTargetDocument(), [])
  const verificaPst = portal === 'pst' && new URLSearchParams(window.location.search).get('verifica_pst') === '1'
  const identitaVerificaPst = useMemo(() => acquisitionInitialQuery(), [])
  const documentoArchiviatoPst = useMemo(() => new URLSearchParams(window.location.search).get('id_documento_archiviato') || '', [])
  const [confrontoPdfPst, setConfrontoPdfPst] = useState('')
  const targetDocumentPayload = useMemo(() => acquisitionTargetPayload(targetDocument), [targetDocument])
  const [query, setQuery] = useState<AcquisitionQuery>(() => acquisitionInitialQuery())
  const [pstSchemaHint, setPstSchemaHint] = useState<JsonRecord>({})
  const [pstSchemaHintCheckedKey, setPstSchemaHintCheckedKey] = useState('')
  const [results, setResults] = useState<AcquisitionResult[]>([])
  const [selection, setSelection] = useState<AcquisitionResult | null>(null)
  const [preview, setPreview] = useState<JsonRecord>({})
  const [analysis, setAnalysis] = useState<JsonRecord>({})
  const [files, setFiles] = useState<AcquisitionFile[]>([])
  const [selectedDocumentKeys, setSelectedDocumentKeys] = useState<string[]>([])
  const [documentDownloadModes, setDocumentDownloadModes] = useState<Record<string, 'originale' | 'copia'>>({})
  const retryContext = useMemo(() => acquisitionRetryContextFromLocation(), [])
  const retryDocuments = retryContext.documents
  const isDocumentRetry = retryContext.requested && retryContext.scope === 'documents'
  const [selectedPartyKeys, setSelectedPartyKeys] = useState<string[]>([])
  const [partyClassifications, setPartyClassifications] = useState<Record<string, string>>({})
  const [selectedEventKeys, setSelectedEventKeys] = useState<string[]>([])
  const [eventClassifications, setEventClassifications] = useState<Record<string, string>>({})
  const [selectedPstOfficeCodes, setSelectedPstOfficeCodes] = useState<string[]>([])
  const [isAcquisitionFullscreen, setIsAcquisitionFullscreen] = useState(false)
  const [importResult, setImportResult] = useState<JsonRecord>({})
  const [importProgress, setImportProgress] = useState<ImportProgress>({
    active: false,
    phase: '',
    current: '',
    completed: 0,
    total: 0,
    failures: [],
  })
  const [options, setOptions] = useState<AcquisitionOptions>({
    scarica_originale_portale: portal !== 'pst' || targetDocument.singleDocument,
    mantieni_albero_originale: false,
    importa_documenti: true,
    importa_eventi: !targetDocument.singleDocument,
    importa_scadenze: !targetDocument.singleDocument,
    importa_parti: !targetDocument.singleDocument,
  })
  const initialTargetFascicoloId = useMemo(() => acquisitionInitialFascicoloId(), [])
  const [mapping, setMapping] = useState<AcquisitionMapping>({
    mode: acquisitionInitialMappingMode(initialTargetFascicoloId),
    target_fascicolo_id: initialTargetFascicoloId,
    procedimento: '',
    materia: '',
    grado: '',
  })
  const [officeTypeFilter, setOfficeTypeFilter] = useState('tutti')
  const localSignerDesktopSupported = useMemo(() => isDesktopLocalSignerHost(), [])
  const [localSigner, setLocalSigner] = useState<BrowserLocalSignerStatus>({
    checked: false,
    checking: false,
    ok: false,
    outdated: false,
    unsupported: !isDesktopLocalSignerHost(),
    version: '',
    tokenLabel: '',
    baseUrl: localSignerCandidateBaseUrls(data.localSigner.browserUrl)[0] || LOCAL_SIGNER_DEFAULT_BASE_URLS[0],
    message: isDesktopLocalSignerHost()
      ? 'Controllo Local Signer non ancora eseguito su questo PC.'
      : 'Local Signer disponibile solo su PC desktop Windows, macOS o Linux. Da mobile o tablet il controllo non viene eseguito.',
  })
  const [pstCert, setPstCert] = useState<PstCertificate | null>(() => loadPstCertificate())
  const [pstSession, setPstSession] = useState<PstSession | null>(() => loadPstSession())
  const [assistantSession, setAssistantSession] = useState<AssistantSession | null>(null)
  const [assistantMonitoring, setAssistantMonitoring] = useState(false)
  const assistantTimerRef = useRef<number | null>(null)
  const autoPstTestStartedRef = useRef(false)
  const pstSearchOperationRef = useRef<Promise<void> | null>(null)
  const pstDownloadOperationRef = useRef<Promise<PstDownloadResult> | null>(null)
  const pendingPstFailedDocumentsRef = useRef<JsonRecord[]>([])
  const autoMatchedTargetRef = useRef('')
  const mappingTargetOptions = useMemo(() => {
    const rows: Array<{ id: string; title: string }> = []
    const add = (id: string, title: string) => {
      const cleanId = asText(id)
      if (!cleanId || rows.some((item) => item.id === cleanId)) return
      rows.push({ id: cleanId, title: asText(title, 'Pratica locale selezionata') })
    }
    add(initialTargetFascicoloId, 'Pratica locale selezionata')
    const localMatch = asRecord(selection?.raw.local_match)
    add(
      acquisitionResultLocalTargetId(selection),
      asText(localMatch.titolo || localMatch.title || selection?.title, 'Fascicolo locale già presente'),
    )
    data.recentCases.forEach((item) => {
      add(item.practiceId || item.id, item.title)
    })
    return rows
  }, [data.recentCases, initialTargetFascicoloId, selection])
  const previewCatalogDocuments = useMemo(() => pstCatalogDocuments(preview), [preview])
  const previewDocuments = useMemo(() => pstPreviewDocuments(preview), [preview])
  const previewPartyRows = useMemo(() => pstPreviewParties(preview, selection?.raw || null), [preview, selection])
  const previewTimelineRows = useMemo(() => previewEvents(preview), [preview])
  const structuredHearingLabel = useMemo(() => previewStructuredHearingLabel(preview), [preview])
  const deadlineSourceDocuments = useMemo(() => previewDeadlineSourceDocuments(preview), [preview])
  const previewDocumentKeys = useMemo(
    () => previewDocuments.map((doc, index) => pstDocumentSelectionKey(doc, index)),
    [previewDocuments],
  )
  const previewPartyKeys = useMemo(
    () => previewPartyRows.map((party, index) => pstPartySelectionKey(party, index)),
    [previewPartyRows],
  )
  const previewEventKeys = useMemo(
    () => previewTimelineRows.map(pstEventSelectionKey),
    [previewTimelineRows],
  )
  const targetedPreviewDocumentKeys = useMemo(() => {
    if (!targetDocument.singleDocument) return []
    const nameKey = normaliseSearch(targetDocument.documento)
    const idKey = asText(targetDocument.idDocumento)
    const hashKey = asText(targetDocument.hash).toLowerCase()
    const typeKey = normaliseSearch(targetDocument.tipoDocumento)
    return previewDocuments.flatMap((doc, index) => {
      const identifiers = pstDocumentIdentifierValues(doc)
      const title = normaliseSearch(previewDocumentTitle(doc, index))
      const documentHash = asText(doc.sha256 || doc.hash_sha256).toLowerCase()
      const searchableType = normaliseSearch([
        asText(doc.tipo_atto || doc.tipo),
        asText(doc.descrizione || doc.oggetto),
        previewDocumentTitle(doc, index),
      ].filter(Boolean).join(' '))
      const matches = idKey ? identifiers.includes(idKey) : Boolean(
        (nameKey && title === nameKey)
        || (hashKey && documentHash === hashKey)
        || (typeKey && searchableType.includes(typeKey))
      )
      return matches ? [pstDocumentSelectionKey(doc, index)] : []
    })
  }, [previewDocuments, targetDocument.documento, targetDocument.hash, targetDocument.idDocumento, targetDocument.singleDocument, targetDocument.tipoDocumento])
  const exactPreviewDocumentKeysFor = (documents: JsonRecord[]): string[] => {
    if (!documents.length) return []
    const keys = documents.flatMap((documentToMatch) => {
      const matches = previewDocuments.flatMap((document, index) => (
        pstDocumentsShareIdentifier(document, documentToMatch)
          ? [pstDocumentSelectionKey(document, index)]
          : []
      ))
      return matches.length === 1 ? matches : []
    })
    return [...new Set(keys)]
  }
  const retryPreviewDocumentKeys = useMemo(() => {
    return exactPreviewDocumentKeysFor(retryDocuments)
  }, [previewDocuments, retryDocuments])
  const previewDocumentKeySignature = previewDocumentKeys.join('\u001f')
  const targetedPreviewDocumentKeySignature = targetedPreviewDocumentKeys.join('\u001f')
  const retryPreviewDocumentKeySignature = retryPreviewDocumentKeys.join('\u001f')
  useEffect(() => {
    setSelectedDocumentKeys((current) => {
      if (!previewDocumentKeys.length) return current.length ? [] : current
      if (isDocumentRetry) return retryPreviewDocumentKeys
      const available = new Set(previewDocumentKeys)
      const kept = current.filter((key) => available.has(key))
      if (kept.length) return kept
      if (targetDocument.singleDocument) {
        return targetedPreviewDocumentKeys.length === 1 ? targetedPreviewDocumentKeys : []
      }
      return previewDocumentKeys
    })
  }, [isDocumentRetry, previewDocumentKeySignature, retryPreviewDocumentKeySignature, targetDocument.singleDocument, targetedPreviewDocumentKeySignature])
  useEffect(() => {
    if (!isDocumentRetry || !retryPreviewDocumentKeys.length) return
    setDocumentDownloadModes((current) => {
      let changed = false
      const next = { ...current }
      previewDocuments.forEach((document, index) => {
        const retryDocument = retryDocuments.find((item) => pstDocumentsShareIdentifier(document, item))
        if (!retryDocument) return
        const key = pstDocumentSelectionKey(document, index)
        const mode = asText(retryDocument.modalita_documento_portale) === 'originale'
          || retryDocument.original_documento_portale === true
          ? 'originale'
          : 'copia'
        if (next[key] !== mode) {
          next[key] = mode
          changed = true
        }
      })
      return changed ? next : current
    })
  }, [isDocumentRetry, previewDocuments, retryDocuments, retryPreviewDocumentKeySignature])
  const previewPartyKeySignature = previewPartyKeys.join('\u001f')
  useEffect(() => {
    setSelectedPartyKeys((current) => {
      if (!previewPartyKeys.length) return current.length ? [] : current
      const kept = current.filter((key) => previewPartyKeys.includes(key))
      return kept.length ? kept : previewPartyKeys
    })
  }, [previewPartyKeySignature])
  const previewEventKeySignature = previewEventKeys.join('\u001f')
  useEffect(() => {
    setSelectedEventKeys((current) => {
      if (!previewEventKeys.length) return current.length ? [] : current
      const kept = current.filter((key) => previewEventKeys.includes(key))
      return kept.length ? kept : previewEventKeys
    })
  }, [previewEventKeySignature])
  const selectedDocumentKeySet = useMemo(() => new Set(selectedDocumentKeys), [selectedDocumentKeys])
  const selectedPartyKeySet = useMemo(() => new Set(selectedPartyKeys), [selectedPartyKeys])
  const selectedEventKeySet = useMemo(() => new Set(selectedEventKeys), [selectedEventKeys])
  const selectedPreviewDocuments = useMemo(
    () => previewDocuments.filter((doc, index) => selectedDocumentKeySet.has(pstDocumentSelectionKey(doc, index))),
    [previewDocuments, selectedDocumentKeySet],
  )
  const selectedPreviewDocumentsForImport = useMemo(
    () => previewDocuments.flatMap((doc, index) => {
      const key = pstDocumentSelectionKey(doc, index)
      if (!selectedDocumentKeySet.has(key)) return []
      const mode = resolvedPstDocumentMode(documentDownloadModes, key, options.scarica_originale_portale)
      return [{
        ...doc,
        modalita_documento_portale: mode,
        original_documento_portale: mode === 'originale',
      }]
    }),
    [documentDownloadModes, options.scarica_originale_portale, previewDocuments, selectedDocumentKeySet],
  )
  const selectedPreviewParties = useMemo(
    () => previewPartyRows.flatMap((party, index) => {
      const key = pstPartySelectionKey(party, index)
      if (!selectedPartyKeySet.has(key)) return []
      const classification = asText(partyClassifications[key])
      return [{ ...party, ...(classification ? { tipo: classification } : {}) }]
    }),
    [partyClassifications, previewPartyRows, selectedPartyKeySet],
  )
  const downloadedPstDocumentCount = useMemo(
    () => files.filter((file) => (
      !file.payload_json
      && (
        asText(file.origine).startsWith('pst:')
        || Boolean(file.id_documento_portale)
        || Boolean(file.id_cat)
        || Boolean(file.id_repeatto)
        || Boolean(file.msg_id)
      )
    )).length,
    [files],
  )
  const downloadedPstDocumentKeySet = useMemo(() => {
    const downloaded = files
      .filter((file) => !file.payload_json)
      .map(acquisitionFilePstRecord)
    const keys = new Set<string>()
    previewDocuments.forEach((doc, index) => {
      if (downloaded.some((file) => pstDocumentsMatch(file, doc))) {
        keys.add(pstDocumentSelectionKey(doc, index))
      }
    })
    return keys
  }, [files, previewDocuments])

  useEffect(() => {
    if (!visible || !portal) return
    setStep(passoIniziale)
  }, [portal, passoIniziale, visible])

  useEffect(() => {
    if (!visible || !portal) return
    let active = true
    portalJson(portal, 'status')
      .then((payload) => {
        if (!active) return
        setStatus(asRecord(payload.status))
      })
      .catch((error: unknown) => {
        if (active) setMessage(asText(error, 'Stato canale non disponibile.'))
      })
    return () => { active = false }
  }, [portal, visible])

  const checkLocalSigner = async (
    tryStart = false,
    options: { silent?: boolean; timeoutMs?: number; verifyPstDevice?: boolean } = {},
  ): Promise<BrowserLocalSignerStatus> => {
    if (!localSignerDesktopSupported) {
      const next = {
        checked: true,
        checking: false,
        ok: false,
        outdated: false,
        unsupported: true,
        version: '',
        tokenLabel: '',
        message: 'Local Signer disponibile solo su PC desktop Windows, macOS o Linux. Da mobile o tablet il controllo non viene eseguito.',
      }
      if (!options.silent) setLocalSigner(next)
      return next
    }
    if (tryStart) requestLocalSignerStart()
    if (!options.silent) {
      setLocalSigner((current) => ({
        ...current,
        checked: true,
        checking: true,
        message: tryStart ? 'Avvio Local Signer e verifico il servizio locale...' : 'Verifica Local Signer in corso...',
      }))
    }
    const candidateBaseUrls = localSignerCandidateBaseUrls(localSigner.baseUrl, data.localSigner.browserUrl)
    const probeUrls: string[] = []
    let lastError = ''
    for (const baseUrl of candidateBaseUrls) {
      const endpoint = localSignerEndpoint('/ping?light=1', baseUrl)
      probeUrls.push(endpoint)
      try {
        const { payload, ok, transport } = await localSignerBrowserJson(endpoint, undefined, options.timeoutMs || 3500)
        const version = asText(payload.versione || payload.version || payload.local_signer_version)
        const outdated = Boolean(data.localSigner.latestVersion && version && compareVersions(version, data.localSigner.latestVersion) < 0)
        const reachable = ok && Boolean(payload.ok !== false)
        if (!reachable) {
          lastError = asText(payload.messaggio || payload.error, 'Local Signer raggiunto ma non pronto.')
          continue
        }
        resolvedLocalSignerBrowserRoute = { baseUrl, transport }
        let tokenLabel = ''
        let message = outdated
          ? `Local Signer rilevato su questo PC, ma serve la versione ${data.localSigner.latestVersion}. Aggiorno prima di avviare la ricerca.`
          : 'Local Signer raggiungibile su questo PC.'
        if (!outdated && portal === 'pst' && options.verifyPstDevice) {
          try {
            const percorso = `/ping${signerCertPreferenceQuery(status)}`
            const { payload: dispositivo, ok: esito } = await localSignerBrowserJson(
              localSignerEndpoint(percorso, baseUrl), undefined, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS,
            )
            if (!esito || dispositivo.ok === false) throw new Error('Verifica dispositivo non disponibile')
            const token = asList(dispositivo.token || dispositivo.tokens)
            const primo = asRecord(token[0])
            tokenLabel = asText(primo.label || primo.manufacturer || primo.subject)
            const certificato = coercePstCertificate(dispositivo)
            if (certificateMatchesPstPreferences(certificato, asRecord(status.cert_preferences), status)) {
              message = 'Local Signer raggiungibile. Certificato PST individuato. La sessione si verifica al momento dell’accesso.'
            } else if (token.length > 0) {
              message = 'Local Signer raggiungibile. Token rilevato. La disponibilità del certificato PST si verifica al momento dell’accesso.'
            } else {
              message = 'Local Signer raggiungibile. Nessun token o certificato PST compatibile rilevato. Controlla il collegamento della smart card e i driver del dispositivo.'
            }
          } catch {
            message = 'Local Signer raggiungibile. Il controllo della smart card non ha restituito un esito. Ripeti la verifica del dispositivo.'
          }
        }
        const next = {
        checked: true,
        checking: false,
        ok: reachable,
        outdated,
        unsupported: false,
        version,
        tokenLabel,
        baseUrl,
        probeUrls,
        message,
      }
        if (!options.silent) setLocalSigner(next)
        if (outdated && reachable && !options.silent) {
          const updated = await updateLocalSignerAutomatically()
          return updated || next
        }
        return next
      } catch (error: unknown) {
        lastError = localSignerErrorText(error)
      }
    }
    {
      const next = {
        checked: true,
        checking: false,
        ok: false,
        outdated: false,
        unsupported: false,
        version: '',
        tokenLabel: '',
        baseUrl: candidateBaseUrls[0] || LOCAL_SIGNER_DEFAULT_BASE_URLS[0],
        probeUrls,
        message: localSignerProbeFailureMessage(probeUrls, lastError),
      }
      if (!options.silent) setLocalSigner(next)
      return next
    }
  }

  const updateLocalSignerAutomatically = async (): Promise<BrowserLocalSignerStatus | null> => {
    if (!localSignerDesktopSupported) return null
    setLocalSigner((current) => ({
      ...current,
      checked: true,
      checking: true,
      message: 'Aggiornamento automatico Local Signer avviato. IUSENTRA usa il pacchetto ufficiale e poi ricontrolla il servizio locale.',
    }))
    let updateStarted = false
    let updateTargetStillOld = false
    try {
      const updatePayload = await localSignerJson('/update', { base_url: window.location.origin }, 60000)
      updateStarted = updatePayload.ok !== false
      const updateVersion = asText(
        updatePayload.versione_destinazione
        || updatePayload.versione
        || updatePayload.versione_corrente,
      )
      updateTargetStillOld = Boolean(
        data.localSigner.latestVersion
        && updateVersion
        && compareVersions(updateVersion, data.localSigner.latestVersion) < 0,
      )
    } catch {
      updateStarted = false
    }
    if (!updateStarted || updateTargetStillOld) {
      requestLocalSignerUpdate()
    }
    const updateDeadline = Date.now() + 360000
    for (let attempt = 0; attempt < 240 && Date.now() < updateDeadline; attempt += 1) {
      await wait(1500)
      const next = await checkLocalSigner(false, { silent: true, timeoutMs: 1500 })
      if (next.ok && !next.outdated) {
        setLocalSigner(next)
        setMessage(`Local Signer aggiornato alla versione ${next.version || data.localSigner.latestVersion}.`)
        return next
      }
    }
    const next = {
      checked: true,
      checking: false,
      ok: Boolean(localSigner.ok),
      outdated: true,
      unsupported: false,
      version: localSigner.version,
      tokenLabel: localSigner.tokenLabel,
      message: 'Aggiornamento automatico non completato. Usa Installa o aggiorna e poi esegui una nuova verifica.',
    }
    setLocalSigner(next)
    return next
  }

  const loadPortalStatus = async (): Promise<JsonRecord> => {
    const payload = await portalJson(portal, 'status')
    const nextStatus = asRecord(payload.status)
    setStatus(nextStatus)
    return nextStatus
  }

  const statusForPstCertificate = async (): Promise<JsonRecord> => {
    if (statusHasPstCertificatePreference(status)) return status
    try {
      const refreshed = await loadPortalStatus()
      return Object.keys(refreshed).length ? refreshed : status
    } catch {
      return status
    }
  }

  const localSignerJson = async (path: string, body?: JsonRecord, timeoutMs = LOCAL_SIGNER_DEFAULT_TIMEOUT_MS): Promise<JsonRecord> => {
    const candidateBaseUrls = localSignerCandidateBaseUrls(localSigner.baseUrl, data.localSigner.browserUrl)
    const probeUrls = candidateBaseUrls.map((baseUrl) => localSignerEndpoint('/ping?light=1', baseUrl))
    let route: LocalSignerBrowserRoute
    try {
      route = await resolveLocalSignerBrowserRoute(candidateBaseUrls)
    } catch (error: unknown) {
      if (localSignerIsTimeoutError(error)) {
        throw new Error(`${localSignerProbeFailureMessage(probeUrls, 'tempo massimo superato')}`)
      }
      throw new Error(localSignerProbeFailureMessage(probeUrls, localSignerErrorText(error)))
    }

    const endpoint = localSignerEndpoint(path, route.baseUrl)
    try {
      const request = await localSignerBrowserRequestWithFallback(endpoint, body, timeoutMs, route)
      const { payload, ok, status } = request.result
      route = request.route
      resolvedLocalSignerBrowserRoute = route
      if (!ok || payload.ok === false) {
        throw new Error(asText(payload.errore || payload.error || payload.message, `Local Signer non disponibile (${status}).`))
      }
      setLocalSigner((current) => (
        current.baseUrl === route.baseUrl
          ? current
          : { ...current, baseUrl: route.baseUrl, probeUrls }
      ))
      return payload
    } catch (error: unknown) {
      if (resolvedLocalSignerBrowserRoute === route) resolvedLocalSignerBrowserRoute = null
      if (localSignerIsTimeoutError(error)) {
        if (path.includes('/pst/download-documenti-batch')) {
          throw new Error('Scaricamento dal PST ancora in attesa: il portale ufficiale non ha risposto entro il tempo massimo. L’operazione è stata annullata senza avviare un secondo PIN; riprova dalla stessa schermata.')
        }
        if (path.includes('/pst/')) {
          throw new Error('Consultazione PST ancora in attesa: il portale ufficiale non ha risposto entro il tempo massimo. L’operazione è stata annullata senza avviare un secondo PIN; riprova dalla stessa schermata.')
        }
      }
      throw error instanceof Error
        ? error
        : new Error(localSignerProbeFailureMessage([endpoint], localSignerErrorText(error)))
    }
  }

  const localSignerDelay = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))

  const localSignerPstFascicoloSnapshotJob = async (body: JsonRecord, timeoutMs = LOCAL_SIGNER_PST_SEARCH_TIMEOUT_MS): Promise<JsonRecord> => {
    const startedAt = Date.now()
    let jobPayload = await localSignerJson('/pst/fascicolo-snapshot-job', body, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS)
    const jobId = asText(jobPayload.job_id)
    if (!jobId) throw new Error('Local Signer non ha avviato il lavoro di visualizzazione PST.')

    while (Date.now() - startedAt < timeoutMs) {
      const status = asText(jobPayload.status)
      const phase = asText(jobPayload.phase, 'Visualizzazione fascicolo PST')
      const current = asText(jobPayload.current, 'Lettura scheda ministeriale in corso')
      const elapsed = asNumber(jobPayload.elapsed_seconds)
      setImportProgress((progress) => ({
        ...progress,
        active: status !== 'completed' && status !== 'failed',
        phase,
        current: elapsed ? `${current} · attesa ${Math.round(elapsed)}s` : current,
        completed: Math.max(progress.completed, status === 'completed' ? (progress.total || 3) : 1),
      }))
      if (status === 'completed') {
        const result = asRecord(jobPayload.result)
        if (result.ok === false) throw new Error(asText(result.errore || result.error, 'Visualizzazione PST non completata.'))
        return result
      }
      if (status === 'failed') {
        throw new Error(asText(jobPayload.errore || jobPayload.error, 'Visualizzazione PST non completata dal Local Signer.'))
      }
      await localSignerDelay(2500)
      jobPayload = await localSignerJson(`/pst/jobs/${encodeURIComponent(jobId)}`, {}, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS)
    }
    throw new Error('Visualizzazione PST ancora in attesa: il portale ufficiale non ha completato la scheda entro il tempo massimo. Riprova dalla stessa schermata mantenendo inserito il token.')
  }

  const localSignerPstDownloadBatchJob = async (body: JsonRecord, timeoutMs = LOCAL_SIGNER_PST_DOWNLOAD_TIMEOUT_MS): Promise<JsonRecord> => {
    const startedAt = Date.now()
    let jobPayload = await localSignerJson('/pst/download-documenti-batch-job', body, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS)
    const jobId = asText(jobPayload.job_id)
    if (!jobId) throw new Error('Local Signer non ha avviato il lotto documentale PST.')

    while (Date.now() - startedAt < timeoutMs) {
      const status = asText(jobPayload.status)
      const phase = asText(jobPayload.phase, 'Scaricamento documenti dal PST')
      const current = asText(jobPayload.current, 'Ricevo il documento dal PST')
      const total = Math.max(0, asNumber(jobPayload.total))
      const completed = Math.max(0, Math.min(total || Number.MAX_SAFE_INTEGER, asNumber(jobPayload.completed)))
      const failedDocuments = Math.max(0, asNumber(jobPayload.failed_documents))
      setImportProgress((progress) => ({
        ...progress,
        active: status !== 'completed' && status !== 'failed',
        phase,
        current: failedDocuments ? `${current} · ${failedDocuments} con avviso` : current,
        completed: Math.max(progress.completed, completed),
        total: total || progress.total,
        failures: progress.failures,
      }))
      if (status === 'completed') {
        const result = asRecord(jobPayload.result)
        if (result.ok === false) throw new Error(asText(result.errore || result.error, 'Scaricamento documenti non completato dal Local Signer.'))
        return result
      }
      if (status === 'failed') {
        throw new Error(asText(jobPayload.errore || jobPayload.error, 'Scaricamento documenti non completato dal Local Signer.'))
      }
      await localSignerDelay(650)
      jobPayload = await localSignerJson(`/pst/jobs/${encodeURIComponent(jobId)}`, {}, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS)
    }
    throw new Error('Scaricamento dal PST ancora in attesa: il portale ufficiale non ha completato il lotto entro il tempo massimo. L’operazione è stata annullata senza avviare un secondo PIN; riprova dalla stessa schermata.')
  }

  const requireLocalSignerBrowserBridge = async () => {
    try {
      await localSignerJson('/ping?light=1', undefined, LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS)
    } catch (error: unknown) {
      throw new Error(
        'Local Signer non ha risposto dal browser entro pochi secondi: non apro il PIN e non lascio la ricerca bloccata. ' +
        'Verifica che il servizio locale sia avviato su questo PC, poi premi di nuovo Cerca fascicolo.',
      )
    }
  }

  const signerCertPreferenceQuery = (sourceStatus: JsonRecord = status) => {
    const prefs = asRecord(sourceStatus.cert_preferences)
    const params = new URLSearchParams()
    const autoPref = asText(prefs.auto).toLowerCase()
    if (prefs.auto !== false && autoPref !== '0' && autoPref !== 'false') params.set('auto', '1')
    const preferIssuer = asText(prefs.prefer_issuer)
    const preferSubject = asText(prefs.prefer_subject)
    const preferCf = asText(prefs.prefer_cf || sourceStatus.codice_fiscale_avvocato)
    if (preferIssuer) params.set('prefer_issuer', preferIssuer)
    if (preferSubject) params.set('prefer_subject', preferSubject)
    if (preferCf) params.set('prefer_cf', preferCf)
    const queryString = params.toString()
    return queryString ? `?${queryString}` : ''
  }

  const ensurePstCertificate = async (forceDialog = false): Promise<PstCertificate> => {
    const certificateStatus = await statusForPstCertificate()
    const prefs = asRecord(certificateStatus.cert_preferences)
    if (!forceDialog) {
      const savedCert = pstCert || loadPstCertificate()
      const savedThumbprint = asText(savedCert?.thumbprint)
      if (certificateMatchesPstPreferences(savedCert, prefs, certificateStatus)) {
        if (!pstCert) setPstCert(savedCert)
        return savedCert
      }
      if (savedThumbprint) {
        setPstCert(null)
        storePstCertificate(null)
      }
      try {
        const signerStatus = await localSignerJson(`/ping${signerCertPreferenceQuery(certificateStatus)}`, undefined, LOCAL_SIGNER_PST_STATUS_TIMEOUT_MS)
        const autoCert = coercePstCertificate(signerStatus)
        if (certificateMatchesPstPreferences(autoCert, prefs, certificateStatus)) {
          setPstCert(autoCert)
          storePstCertificate(autoCert)
          return autoCert
        }
      } catch {
        // La selezione esplicita gestira' il messaggio operativo se il servizio locale non risponde.
      }
    }
    const payload = await localSignerJson(`/seleziona-certificato${signerCertPreferenceQuery(certificateStatus)}`, undefined, 120000)
    const cert = coercePstCertificate(payload)
    if (!cert?.thumbprint) throw new Error('Seleziona il certificato di firma sul PC e riprova.')
    setPstCert(cert)
    storePstCertificate(cert)
    return cert
  }

  const requirePstCertificateBeforeSearch = async (): Promise<PstCertificate> => {
    const certificateStatus = await statusForPstCertificate()
    const prefs = asRecord(certificateStatus.cert_preferences)
    const savedCert = pstCert || loadPstCertificate()
    const savedThumbprint = asText(savedCert?.thumbprint)
    if (certificateMatchesPstPreferences(savedCert, prefs, certificateStatus)) {
      if (!pstCert) setPstCert(savedCert)
      return savedCert
    }
    if (savedThumbprint) {
      setPstCert(null)
      storePstCertificate(null)
    }
    let signerStatus: JsonRecord
    try {
      signerStatus = await localSignerJson(`/ping${signerCertPreferenceQuery(certificateStatus)}`, undefined, LOCAL_SIGNER_PST_CERT_PREFLIGHT_TIMEOUT_MS)
    } catch (error: unknown) {
      const motivo = localSignerErrorText(error)
      throw new Error(`Ricerca PST non avviata: la verifica di Local Signer non è riuscita. ${motivo}`.trim())
    }
    const autoCert = coercePstCertificate(signerStatus)
    if (certificateMatchesPstPreferences(autoCert, prefs, certificateStatus)) {
      setPstCert(autoCert)
      storePstCertificate(autoCert)
      return autoCert
    }
    throw new Error(
      'Ricerca PST non avviata: Local Signer risponde, ma su questo PC non risulta un certificato CNS/CIE valido per l’accesso al PST. ' +
      'Collega il dispositivo o seleziona un certificato abilitato, poi ripeti la verifica.',
    )
  }

  const pstAttorneyFiscalCode = (cert?: PstCertificate | null) => asText(
    cert?.codiceFiscale || status.codice_fiscale_avvocato || '',
  )

  const pstAttorneyFiscalCodeSource = (cert?: PstCertificate | null) => (
    asText(cert?.codiceFiscale) ? 'certificato' : (asText(status.codice_fiscale_avvocato) ? 'impostazioni_studio' : '')
  )

  const rememberPstSession = (payload: JsonRecord, tribunale: string, cert: PstCertificate): PstSession | null => {
    const snapshot = asRecord(payload.snapshot)
    const session = (
      coercePstSessionFromPayload(payload, tribunale, cert)
      || coercePstSessionFromPayload(payload.pst_session, tribunale, cert)
      || coercePstSessionFromPayload(payload.session, tribunale, cert)
      || coercePstSessionFromPayload(snapshot.pst_session, tribunale, cert)
    )
    if (!session) return null
    setPstSession(session)
    storePstSession(session)
    return session
  }

  const clearPstSession = () => {
    setPstSession(null)
    storePstSession(null)
  }

  const keepPstSession = (session: PstSession | null): PstSession | null => {
    if (!session) return null
    setPstSession(session)
    storePstSession(session)
    return session
  }

  const activePstSessionFor = (tribunale: string, cert: PstCertificate): PstSession | null => {
    const currentSession = isPstSessionActive(pstSession, tribunale, cert) ? pstSession : null
    if (currentSession) return currentSession
    const recoveredSession = (
      coercePstSessionFromPayload(selection?.raw?.pst_session, tribunale, cert)
      || coercePstSessionFromPayload(preview.pst_session, tribunale, cert)
    )
    return keepPstSession(recoveredSession)
  }

  const pstSessionForServer = (session: PstSession, cert: PstCertificate): JsonRecord => ({
    session_id: session.sessionId,
    pst_session_id: session.sessionId,
    purpose: REACT_PST_SESSION_PURPOSE,
    cert_thumbprint: cert.thumbprint,
    cert_key: cert.thumbprint,
    expires_at: session.expiresAt,
  })

  const invalidateImportCheck = () => {
    setAnalysis({})
    setImportResult({})
  }
  const updateQuery = (key: keyof AcquisitionQuery, value: string) => {
    setQuery((current) => ({ ...current, [key]: value }))
    invalidateImportCheck()
  }
  const applyMinisterialSchema = (schemaValue: string) => {
    invalidateImportCheck()
    if (!schemaValue) {
      setQuery((current) => ({
        ...current,
        schema: '',
        registro: '',
        materia: '',
        tabellaMinisteriale: '',
        servizioPstPreferito: '',
        registroPortale: '',
      }))
      setPstSchemaHint({})
      return
    }
    const profile = ministerialProfileFromSchema(schemaValue)
    setQuery((current) => {
      const next = {
        ...current,
        schema: asText(profile.schema || schemaValue),
        registro: asText(profile.registro || schemaValue || current.registro),
        materia: asText(profile.materia || schemaValue || current.materia),
        tabellaMinisteriale: asText(profile.tabella_ministeriale),
        servizioPstPreferito: asText(profile.servizio_pst_preferito),
        registroPortale: asText(profile.registro_portale),
      }
      rememberPstMinisterialProfile(next, 'manual')
      return next
    })
  }
  const updateOption = (key: keyof AcquisitionOptions, value: boolean) => {
    setOptions((current) => ({ ...current, [key]: value }))
    invalidateImportCheck()
  }
  const updateMapping = (key: keyof AcquisitionMapping, value: string) => {
    setMapping((current) => {
      const next = { ...current, [key]: value } as AcquisitionMapping
      if (key === 'target_fascicolo_id' && value && current.mode === 'create_new') {
        next.mode = 'update_existing'
      }
      if (key === 'mode' && value === 'create_new') {
        next.target_fascicolo_id = ''
      }
      return next
    })
    invalidateImportCheck()
  }
  const applyAutomaticDestination = (result: AcquisitionResult | null) => {
    const targetId = acquisitionResultLocalTargetId(result)
    const previousAutoTarget = autoMatchedTargetRef.current
    setMapping((current) => {
      if (targetId) {
        autoMatchedTargetRef.current = targetId
        return {
          ...current,
          mode: 'update_existing',
          target_fascicolo_id: targetId,
        }
      }
      if (previousAutoTarget && current.target_fascicolo_id === previousAutoTarget) {
        autoMatchedTargetRef.current = ''
        return {
          ...current,
          mode: 'create_new',
          target_fascicolo_id: '',
        }
      }
      return current
    })
  }
  const portalNeedsLocalSigner = ['pst', 'pdp', 'pat', 'ptt'].includes(portal)
  const requiresBrowserLocalSigner = portalNeedsLocalSigner && localSignerDesktopSupported
  const pstSchemaLookupKey = useMemo(() => {
    if (!visible || portal !== 'pst') return ''
    if (!asText(query.numero) || !asText(query.anno) || !asText(query.ufficio || query.ufficioCodice)) return ''
    return [
      asText(query.ufficioCodice || query.ufficio).toLowerCase(),
      asText(query.numero),
      asText(query.anno),
      initialTargetFascicoloId,
    ].join('|')
  }, [initialTargetFascicoloId, portal, query.anno, query.numero, query.ufficio, query.ufficioCodice, visible])
  const pstSchemaHintPending = Boolean(
    pstSchemaLookupKey
    && !asText(query.schema || query.tabellaMinisteriale || query.servizioPstPreferito)
    && pstSchemaHintCheckedKey !== pstSchemaLookupKey,
  )

  const officeTypes = useMemo(() => ['tutti', ...Array.from(new Set(data.offices.map((office) => office.tipo).filter(Boolean))).sort()], [data.offices])
  const officeMatches = useMemo(() => {
    const needle = normaliseSearch(query.ufficio)
    if (needle.length < 2) return []
    return data.offices.filter((office) => {
      if (officeTypeFilter !== 'tutti' && office.tipo !== officeTypeFilter) return false
      const haystack = normaliseSearch([
        office.nome,
        office.descrizione,
        office.codice,
        office.codiceMinistero,
        office.codicePortale,
        office.distretto,
        office.comune,
        office.provincia,
        office.regione,
        office.servizioPst,
        ...office.servizi,
      ].filter(Boolean).join(' '))
      return haystack.includes(needle)
    }).slice(0, 10)
  }, [data.offices, officeTypeFilter, query.ufficio])

  const officeMatchesCode = (office: OfficeRow, value: string) => {
    const needle = normaliseSearch(value)
    return Boolean(needle) && (
      normaliseSearch(office.codice) === needle
      || normaliseSearch(office.codiceMinistero) === needle
      || normaliseSearch(office.codicePortale || '') === needle
    )
  }

  const selectedOfficeMatches = (office: OfficeRow) => officeMatchesCode(office, asText(query.ufficioCodice))

  const selectOffice = (office: OfficeRow) => {
    const officeCode = office.codice || office.codiceMinistero
    setQuery((current) => ({
      ...current,
      ufficio: office.nome,
      ufficioCodice: officeCode,
      ufficioNome: office.nome,
    }))
    if (portal === 'pst' && officeCode) {
      setSelectedPstOfficeCodes((current) => {
        const next = uniquePstValues([...current, officeCode])
        if (next.length > 20) {
          setMessage('Puoi selezionare fino a 20 uffici PST nella stessa ricerca.')
          return current
        }
        return next
      })
    }
  }

  const resolvedOfficeCode = () => {
    const explicitOfficeCode = asText(query.ufficioCodice)
    if (explicitOfficeCode) {
      const fromExistingCode = data.offices.find((office) => officeMatchesCode(office, explicitOfficeCode))
      return fromExistingCode?.codice || explicitOfficeCode
    }
    const typed = normaliseSearch(query.ufficio)
    const exact = data.offices.find((office) => {
      return normaliseSearch(office.nome) === typed
        || normaliseSearch(office.codice) === typed
        || normaliseSearch(office.codiceMinistero) === typed
        || normaliseSearch(office.codicePortale || '') === typed
    })
    return exact?.codice || exact?.codiceMinistero || query.ufficio
  }

  const selectedPstOffices = useMemo(() => {
    const fallback = resolvedOfficeCode()
    const codes = uniquePstValues([...selectedPstOfficeCodes, fallback]).slice(0, 20)
    return codes.map((code) => {
      const office = data.offices.find((item) => officeMatchesCode(item, code))
      return {
        codice: office?.codice || office?.codiceMinistero || code,
        nome: office?.nome || (code === fallback ? query.ufficioNome || query.ufficio : code),
      }
    }).filter((office) => asText(office.codice))
  }, [data.offices, query.ufficio, query.ufficioCodice, query.ufficioNome, selectedPstOfficeCodes])

  const automaticPstSchemas = useMemo(() => {
    const explicit = pstRegistryOptionForSchema(asText(ministerialProfileFromSchema([
      query.schema,
      query.registro,
      query.materia,
      query.tabellaMinisteriale,
      query.servizioPstPreferito,
      query.registroPortale,
      pstSchemaHint.schema,
      pstSchemaHint.registro,
      pstSchemaHint.materia,
      pstSchemaHint.tabella_ministeriale,
      pstSchemaHint.servizio_pst_preferito,
    ].filter(Boolean).join(' ')).schema))
    if (explicit) return [explicit.schema]
    const compatible = uniquePstValues(selectedPstOffices.flatMap((selectedOffice) => {
      const office = data.offices.find((candidate) => officeMatchesCode(candidate, selectedOffice.codice))
      return office ? pstAutomaticSchemasForOffice(office.tipo, office.servizi) : []
    }))
    return compatible
  }, [data.offices, pstSchemaHint, query.materia, query.registro, query.registroPortale, query.schema, query.servizioPstPreferito, query.tabellaMinisteriale, selectedPstOffices])

  const selectedPstSearchSchemas = useMemo(() => {
    // Le tabelle restano invisibili all'avvocato. Prima della richiesta
    // autenticata, un eventuale fascicolo locale con lo stesso ufficio/RG/anno
    // determina una sola tabella esatta. Non usiamo cache generiche né
    // facciamo tentativi PST successivi su registri diversi.
    const explicit = ministerialSchemaFromQuery(query)
    if (explicit) return [explicit]
    const resolvedHint = asText(ministerialProfileFromSchema([
      pstSchemaHint.schema,
      pstSchemaHint.registro,
      pstSchemaHint.materia,
      pstSchemaHint.tabella_ministeriale,
      pstSchemaHint.servizio_pst_preferito,
      pstSchemaHint.registro_portale,
    ].filter(Boolean).join(' ')).schema)
    return resolvedHint ? [resolvedHint] : ['']
  }, [pstSchemaHint, query])

  const removePstOffice = (officeCode: string) => {
    invalidateImportCheck()
    setSelectedPstOfficeCodes((current) => current.filter((code) => normaliseSearch(code) !== normaliseSearch(officeCode)))
    if (normaliseSearch(resolvedOfficeCode()) === normaliseSearch(officeCode)) {
      setQuery((current) => ({ ...current, ufficio: '', ufficioCodice: '', ufficioNome: '' }))
    }
  }

  const currentLocalSignerDiagnosticContext = (event: string, extra: JsonRecord = {}): JsonRecord => ({
    event,
    portal,
    ufficio: query.ufficioNome || query.ufficio,
    ufficio_codice: resolvedOfficeCode(),
    ufficio_codice_input: asText(query.ufficioCodice),
    numero: query.numero,
    anno: query.anno,
    schema: ministerialSchemaFromQuery(query),
    registro: asText(query.registro),
    materia: asText(query.materia || query.oggetto),
    local_signer_version: localSigner.version,
    latest_local_signer_version: data.localSigner.latestVersion,
    generated_at: new Date().toISOString(),
    ...extra,
  })

  const recordAcquisitionHistory = (
    kind: 'empty' | 'failed' | 'warning',
    title: string,
    reason: unknown,
    retryDocuments: JsonRecord[] = [],
    retryScope: 'search' | 'documents' = 'search',
  ) => {
    const friendlyReason = friendlyAcquisitionReason(reason)
    const timestamp = new Date().toISOString()
    const id = `local-${portal}-${kind}-${Date.now()}`
    const retryRows = retryDocuments
      .map(asRecord)
      .filter((item) => pstDocumentIdentifierValues(item).length > 0)
      .map((item) => pstDownloadDocumentPayload(
        item,
        asText(item.modalita_documento_portale) === 'originale' || item.original_documento_portale === true,
      ))
    const retryHref = acquisitionRetryHref(portal, query, mapping, retryScope === 'documents' ? id : '')
    pushAcquisitionHistoryEvent({
      id,
      portal: portal as AcquisitionHistoryEvent['portal'],
      title,
      subtitle: acquisitionHistorySubtitle(query, friendlyReason),
      timestamp,
      href: retryHref,
      tone: kind === 'failed' ? 'danger' : 'warning',
      badge: kind === 'failed' ? 'Non scaricato' : 'Riprova',
      local: true,
      retryDocuments: retryRows,
      retryScope,
    })
  }

  const collectAndSaveLocalSignerDiagnostic = async (event: string, extra: JsonRecord = {}) => {
    if (!portalNeedsLocalSigner || localSigner.unsupported) return
    const diagnosi = await localSignerJson('/diagnosi', undefined, 45000).catch((error: unknown) => ({
      ok: false,
      errore: asText(error instanceof Error ? error.message : error),
    }))
    const logs = await localSignerJson('/logs/recent?lines=240', undefined, 45000).catch((error: unknown) => ({
      ok: false,
      errore: asText(error instanceof Error ? error.message : error),
      nota: 'Coda log disponibile dal Local Signer 1.6.41.',
    }))
    await saveLocalSignerDiagnostic({
      source: 'browser-local-signer',
      context: currentLocalSignerDiagnosticContext(event, extra),
      local_signer: diagnosi,
      local_logs: logs,
    })
  }

  const pstHasPartySearch = () => Boolean(
    asText(query.assistito)
    || asText(query.controparte)
    || asText(query.cf),
  )
  const pstHasExactOrPartySearch = () => Boolean(
    (asText(query.numero) && asText(query.anno))
    || pstHasPartySearch(),
  )
  const pstHasYearSearch = () => portal === 'pst' && Boolean(asText(query.anno) && !asText(query.numero) && !pstHasPartySearch())
  const pstHasSearchCriteria = () => pstHasExactOrPartySearch() || pstHasYearSearch()

  useEffect(() => {
    if (!pstSchemaLookupKey || pstSchemaHintCheckedKey === pstSchemaLookupKey) return
    let cancelled = false
    const params = new URLSearchParams()
    params.set('numero', query.numero)
    params.set('anno', query.anno)
    if (query.ufficio) params.set('ufficio', query.ufficio)
    if (query.ufficioCodice) params.set('ufficio_codice', query.ufficioCodice)
    if (initialTargetFascicoloId) params.set('fascicolo_id', initialTargetFascicoloId)
    fetch(`/api/v1/ui/telematico/pst/schema-hint?${params.toString()}`, {
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    })
      .then((response) => (response.ok ? response.json() : null))
      .then((payload: unknown) => {
        if (cancelled) return
        const hint = asRecord(asRecord(payload).hint)
        setPstSchemaHint(hint)
      })
      .catch(() => {
        if (!cancelled) setPstSchemaHint({})
      })
      .finally(() => {
        if (!cancelled) setPstSchemaHintCheckedKey(pstSchemaLookupKey)
      })
    return () => {
      cancelled = true
    }
  }, [initialTargetFascicoloId, pstSchemaHintCheckedKey, pstSchemaLookupKey, query.anno, query.numero, query.ufficio, query.ufficioCodice])

  const canUsePstSearchSnapshot = (searchQuery: AcquisitionQuery = query, tribunale = resolvedOfficeCode()) => Boolean(
    portal === 'pst'
    && asText(tribunale)
    && asText(searchQuery.numero)
    && asText(searchQuery.anno)
    && !/giudice\s+di\s+pace|\bgp\b/i.test([
      asText(searchQuery.schema),
      asText(searchQuery.materia),
      asText(searchQuery.servizioPstPreferito),
      asText(searchQuery.ufficio),
    ].join(' ')),
  )

  const searchPayload = () => ({
    ufficio_codice: resolvedOfficeCode(),
    ufficio: query.ufficioNome || query.ufficio,
    numero: query.numero,
    anno: query.anno,
    assistito: query.assistito,
    controparte: query.controparte,
    cf: query.cf,
    oggetto: query.oggetto,
    ...ministerialHintsFromQuery(query),
    target_document: targetDocumentPayload,
  })

  const executeSearch = async (operationId = '', foregroundGrant: LocalSignerForegroundGrant | null = null) => {
    const previousAutoTarget = autoMatchedTargetRef.current
    if (previousAutoTarget) {
      setMapping((current) => current.target_fascicolo_id === previousAutoTarget
        ? { ...current, mode: 'create_new', target_fascicolo_id: '' }
        : current)
      autoMatchedTargetRef.current = ''
    }
    setResults([])
    setSelection(null)
    setPreview({})
    setFiles([])
    setSelectedDocumentKeys([])
    setDocumentDownloadModes({})
    pendingPstFailedDocumentsRef.current = []
    setSelectedPartyKeys([])
    setPartyClassifications({})
    setSelectedEventKeys([])
    setEventClassifications({})
    invalidateImportCheck()
    let precheckedPstCert: PstCertificate | null = null
    if (portalUsesOfficialAssistant) {
      setStep(1)
      setMessage('Per questo canale la ricerca e la consultazione avvengono nella sessione assistita IUSENTRA. Raccogli file o dati autorizzati e poi importali nel fascicolo interno.')
      return
    }
    if (portalNeedsLocalSigner && !localSignerDesktopSupported) {
      setStep(1)
      setMessage('Il canale Local Signer è disponibile solo da PC desktop Windows, macOS o Linux. Da mobile o tablet il controllo non viene eseguito.')
      return
    }
    if (portal === 'pst') {
      if ((query.ufficio || query.ufficioCodice) && !data.offices.length) {
        setMessage('Il catalogo uffici non è disponibile. Attendi il caricamento e ripeti la ricerca.')
        return
      }
      if (pstSchemaHintPending) {
        setStep(2)
        setMessage('Attendo la selezione automatica della tabella ministeriale dal fascicolo locale.')
        return
      }
      setStep(1)
      setMessage('Controllo certificato PST sul PC: senza certificato la ricerca fascicolo non parte.')
      try {
        precheckedPstCert = await requirePstCertificateBeforeSearch()
      } catch (error: unknown) {
        const errorMessage = asText(error instanceof Error ? error.message : error, 'Ricerca PST non avviata: certificato non disponibile sul PC.')
        setImportProgress({
          active: false,
          phase: 'Ricerca non avviata',
          current: errorMessage,
          completed: 0,
          total: 0,
          failures: [errorMessage],
        })
        setMessage(errorMessage)
        return
      }
    }
    if (requiresBrowserLocalSigner) {
      setStep(1)
      setMessage('Verifico Local Signer sul PC e proseguo appena il servizio locale risponde.')
      let checkedSigner = localSigner.ok ? localSigner : null
      if (!checkedSigner && precheckedPstCert) {
        checkedSigner = {
          checked: true,
          checking: false,
          ok: true,
          outdated: false,
          unsupported: false,
          version: localSigner.version,
          tokenLabel: localSigner.tokenLabel,
          baseUrl: localSigner.baseUrl,
          probeUrls: localSigner.probeUrls,
          message: 'Local Signer rilevato: certificato PST già confermato sul PC. Proseguo senza riavviare il servizio locale.',
        }
        setLocalSigner(checkedSigner)
      }
      if (!checkedSigner) {
        checkedSigner = await checkLocalSigner(true)
      }
      if (!checkedSigner.ok) {
        setMessage('Local Signer non raggiungibile sul PC dopo il tentativo di avvio automatico. Avvialo dal pacchetto installato o reinstalla il pacchetto ufficiale, poi ripeti la ricerca.')
        return
      }
      if (checkedSigner.outdated) {
        setMessage(`Local Signer ${checkedSigner.version || ''} da aggiornare alla versione ${data.localSigner.latestVersion}. Avvio l'aggiornamento prima della ricerca.`)
        const updatedSigner = await updateLocalSignerAutomatically()
        checkedSigner = updatedSigner || checkedSigner
        if (!checkedSigner.ok || checkedSigner.outdated) {
          setMessage('Aggiornamento Local Signer non completato: installa il pacchetto ufficiale aperto dal browser, poi premi Cerca di nuovo.')
          return
        }
      }
      setStep(2)
    }
    setBusy('search')
    setMessage(portal === 'pst'
      ? 'Controllo certificato PST sul PC prima della ricerca: se manca, la ricerca fascicolo non parte.'
      : '')
    setImportResult({})
    setImportProgress(portal === 'pst'
      ? {
        active: true,
        phase: 'Controllo prerequisiti PST',
        current: 'Verifica certificato locale prima di aprire la ricerca fascicolo',
        completed: 0,
        total: 4,
        failures: [],
      }
      : { active: false, phase: '', current: '', completed: 0, total: 0, failures: [] })
    let rows: AcquisitionResult[] = []
    let pstSignerPayload: JsonRecord | null = null
    let pstCertForDiagnostic: PstCertificate | null = null
    let pstCfForDiagnostic = ''
    let pstCfSourceForDiagnostic = ''
    let pstSearchFailures: string[] = []
    const progressStartedAt = Date.now()
    let progressHeartbeat: number | null = null
    if (portal === 'pst') {
      progressHeartbeat = window.setInterval(() => {
        setImportProgress((current) => {
          if (!current.active) return current
          const baseCurrent = current.current.replace(/\s·\sattesa\s+\d+s$/i, '')
          const elapsedSeconds = Math.max(1, Math.round((Date.now() - progressStartedAt) / 1000))
          return {
            ...current,
            current: `${baseCurrent} · attesa ${elapsedSeconds}s`,
          }
        })
      }, 15_000)
    }
    try {
      if (portal === 'pst') {
        setImportProgress((current) => ({
          ...current,
          current: 'Controllo collegamento Local Signer dal browser',
        }))
        await requireLocalSignerBrowserBridge()
        const foregroundNonce = foregroundGrant
          ? await waitLocalSignerForegroundGrant(localSignerJson, foregroundGrant)
          : ''
        if (!pstHasSearchCriteria()) {
          throw new Error("Indica numero e anno, un anno per vedere l'elenco fascicoli, oppure almeno una parte o un codice fiscale per interrogare il PST.")
        }
        const searchTargets = selectedPstOffices.flatMap((office) => selectedPstSearchSchemas.map((schema) => ({ office, schema })))
        if (!searchTargets.length) throw new Error('Seleziona almeno un ufficio giudiziario PST.')
        const collectedRows: AcquisitionResult[] = []
        for (const [targetIndex, target] of searchTargets.entries()) {
          const tribunale = asText(target.office.codice)
          const searchQuery = target.schema ? queryWithMinisterialSchema(query, target.schema) : query
          let signerPayload: JsonRecord | null = null
          try {
            let cert = precheckedPstCert || await requirePstCertificateBeforeSearch()
            setImportProgress((current) => ({
              ...current,
              current: `Ricerca ${targetIndex + 1}/${searchTargets.length}: ${target.office.nome || tribunale}${target.schema ? ` — ${target.schema}` : ''}`,
              completed: Math.max(current.completed, 1),
              total: Math.max(current.total, searchTargets.length + 3),
            }))
            pstCertForDiagnostic = cert
            pstCfForDiagnostic = pstAttorneyFiscalCode(cert)
            pstCfSourceForDiagnostic = pstAttorneyFiscalCodeSource(cert)
            let session = activePstSessionFor(tribunale, cert)
            const exactPstSearch = Boolean(asText(searchQuery.numero) && asText(searchQuery.anno))
            if (canUsePstSearchSnapshot(searchQuery, tribunale)) {
              try {
                signerPayload = await localSignerJson('/pst/ricerca-snapshot', {
                  tribunale,
                  numero_rg: searchQuery.numero,
                  anno_rg: searchQuery.anno,
                  nome_parte: exactPstSearch ? '' : (searchQuery.assistito || searchQuery.controparte),
                  cf_parte: exactPstSearch ? '' : searchQuery.cf,
                  oggetto: searchQuery.oggetto,
                  ...ministerialHintsFromQuery(searchQuery),
                  ufficio_nome: target.office.nome || searchQuery.ufficioNome || searchQuery.ufficio,
                  cf_avvocato: pstCfForDiagnostic,
                  cert_thumbprint: cert.thumbprint || null,
                  cert_key: cert.thumbprint || '',
                  operation_id: operationId ? `${operationId}-${targetIndex + 1}-snapshot` : '',
                  purpose: 'view',
                  pst_session_id: session?.sessionId || '',
                  foreground_nonce: foregroundNonce,
                  // Un solo lotto curl autenticato acquisisce dati, catalogo e
                  // sezioni del fascicolo. L'anteprima usa il risultato già
                  // ricevuto e non apre un secondo PIN o un job nascosto.
                  search_only: false,
                  include_full_snapshot: true,
                  single_interactive_batch: true,
                }, LOCAL_SIGNER_PST_SEARCH_TIMEOUT_MS)
              } catch (error: unknown) {
                const message = asText(error instanceof Error ? error.message : error)
                if (!/not found/i.test(message)) throw error
              }
            }
            if (!signerPayload) {
              cert = precheckedPstCert || await requirePstCertificateBeforeSearch()
              pstCertForDiagnostic = cert
              pstCfForDiagnostic = pstAttorneyFiscalCode(cert)
              pstCfSourceForDiagnostic = pstAttorneyFiscalCodeSource(cert)
              session = activePstSessionFor(tribunale, cert)
              signerPayload = await localSignerJson('/pst/ricerca', {
                tribunale,
                numero_rg: searchQuery.numero,
                anno_rg: searchQuery.anno,
                nome_parte: exactPstSearch ? '' : (searchQuery.assistito || searchQuery.controparte),
                cf_parte: exactPstSearch ? '' : searchQuery.cf,
                oggetto: searchQuery.oggetto,
                ...ministerialHintsFromQuery(searchQuery),
                cf_avvocato: pstCfForDiagnostic,
                cert_thumbprint: cert.thumbprint || null,
                cert_key: cert.thumbprint || '',
                operation_id: operationId ? `${operationId}-${targetIndex + 1}-search` : '',
                purpose: 'view',
                pst_session_id: session?.sessionId || '',
                foreground_nonce: foregroundNonce,
              }, LOCAL_SIGNER_PST_SEARCH_TIMEOUT_MS)
            }
            const nextSession = rememberPstSession(signerPayload, tribunale, cert) || session
            if (!nextSession) throw new Error('Sessione PST non inizializzata dal Local Signer.')
            pstSignerPayload = signerPayload
            const snapshot = asRecord(signerPayload.snapshot)
            const signerRows = asList(signerPayload.fascicoli || signerPayload.results)
            const snapshotFascicolo = asRecord(snapshot.fascicolo)
            const snapshotDocumenti = pstCatalogRows(snapshot)
            const signerDocumenti = pstCatalogRows(signerPayload)
            const searchDocumenti = snapshotDocumenti.length ? snapshotDocumenti : signerDocumenti
            const sourceRows = signerRows.length
              ? signerRows
              : (Object.keys(snapshotFascicolo).length || searchDocumenti.length ? [snapshotFascicolo] : [])
            const completeSearchSnapshot = Boolean(
              signerPayload.full_snapshot
              || signerPayload.master_detail
              || snapshot.full_snapshot
              || snapshot.master_detail
              || (
                Object.keys(snapshotFascicolo).length
                && searchDocumenti.length
                && (
                  Object.prototype.hasOwnProperty.call(snapshot, 'eventi')
                  || Object.prototype.hasOwnProperty.call(snapshot, 'events')
                )
              )
            )
            collectedRows.push(...sourceRows.map((row, index) => {
              const item = normalisePstAcquisitionResult(row, index, searchQuery, tribunale)
              return {
                ...item,
                raw: {
                  ...item.raw,
                  ...(Object.keys(snapshot).length ? { snapshot } : {}),
                  ...(searchDocumenti.length ? { documenti: searchDocumenti } : {}),
                  full_snapshot: completeSearchSnapshot,
                  master_detail: completeSearchSnapshot,
                  pst_view_session: pstSessionForServer(nextSession, cert),
                  pst_session: pstSessionForServer(nextSession, cert),
                },
              }
            }))
          } catch (error: unknown) {
            const detail = asText(error instanceof Error ? error.message : error, 'ricerca non completata')
            pstSearchFailures.push(`${target.office.nome || tribunale}${target.schema ? ` — ${target.schema}` : ''}: ${detail}`)
          }
        }
        if (!collectedRows.length && pstSearchFailures.length) {
          throw new Error(pstSearchFailures.join(' | '))
        }
        const seenResults = new Set<string>()
        rows = collectedRows.filter((item) => {
          const key = asText(item.raw.external_id || item.id)
          if (!key || !seenResults.has(key)) {
            seenResults.add(key)
            return true
          }
          return false
        })
      } else {
        const payload = await portalJson(portal, 'search', searchPayload())
        if (payload.ok === false) throw new Error(asText(payload.errore, 'Ricerca non completata.'))
        rows = asList(payload.results || payload.fascicoli).map(normaliseAcquisitionResult)
      }
      if (portal === 'pst' && (targetDocument.singleDocument || verificaPst)) {
        rows = rows.filter(({raw}) =>
          (!query.idFascicoloPortale || asText(raw.id_fascicolo) === query.idFascicoloPortale)
          && (!query.idDfa || asText(raw.id_dfa) === query.idDfa)
          && (!query.subProcedimento || asText(raw.sub_procedimento) === query.subProcedimento)
        )
      }
      if (verificaPst) {
        const numeroRg = (valore: unknown) => asText(valore).replace(/^0+(?=\d)/, '')
        const registro = (valore: unknown) => {
          const codice = asText(valore).toUpperCase().replace(/^SIECIC_(ESIM|ESM|FALL)$/, '$1')
          return codice === 'GDP' ? 'GP' : codice
        }
        const atteso = identitaVerificaPst
        rows = rows.filter(({raw}) => {
          const ricevuto = asRecord(raw.payload)
          const codice = asText(ricevuto.codice_ufficio || ricevuto.ufficio_codice)
          const registroRicevuto = registro(ricevuto.registro_risposta || ricevuto.registro_portale || ricevuto.tipo_registro)
          const nomeUfficio = (valore: unknown) => normaliseSearch(asText(valore))
            .split(/[^a-z0-9]+/).filter((termine) => termine
              && !['di', 'del', 'della', 'd', 'ordinario', 'ordinaria'].includes(termine)).sort().join(' ')
          const ufficioRicevuto = nomeUfficio(ricevuto.nome_ufficio || ricevuto.ufficio_nome)
          const nomeAtteso = nomeUfficio(atteso.ufficioNome)
          const denominazioneCompleta = (nome: string) => /\b(tribunale|corte|giudice|procura|tar)\b/.test(nome)
          const denominazioniDiscordanti = denominazioneCompleta(nomeAtteso) && denominazioneCompleta(ufficioRicevuto)
            && nomeAtteso !== ufficioRicevuto
          const ufficioAtteso = atteso.ufficioCodice ? codice === atteso.ufficioCodice && !denominazioniDiscordanti
            : !!nomeAtteso && ufficioRicevuto === nomeAtteso
          return numeroRg(raw.numero) === numeroRg(atteso.numero) && asNumber(raw.anno) === asNumber(atteso.anno)
            && ufficioAtteso
            && (!atteso.registroPortale || registroRicevuto === registro(atteso.registroPortale))
            && (!atteso.idFascicoloPortale || asText(raw.id_fascicolo) === atteso.idFascicoloPortale)
            && (!atteso.idDfa || asText(raw.id_dfa) === atteso.idDfa)
            && (!atteso.subProcedimento || asText(raw.sub_procedimento) === atteso.subProcedimento)
        })
        if (rows.length > 1) throw new Error('PolisWeb ha restituito più fascicoli corrispondenti. La verifica richiede un risultato univoco.')
      }
      if (portal === 'pst' && rows.length && !verificaPst) {
        const localMatchesPayload = await portalJson('pst', 'local-matches', {
          results: rows.map((result) => pstLocalMatchIdentity(result.raw)),
        })
        if (localMatchesPayload.ok === false) {
          throw new Error('La verifica dei fascicoli già presenti non è riuscita. Ripeti la ricerca prima di importare.')
        }
        const annotatedRows = asList(localMatchesPayload.results).map(asRecord)
        rows = rows.map((result, index) => {
          const annotated = annotatedRows[index] || {}
          const localMatch = asRecord(annotated.local_match)
          return {
            ...result,
            raw: {
              ...result.raw,
              fascicolo_locale_id: asText(annotated.fascicolo_locale_id || localMatch.id),
              local_match: localMatch,
              already_present: Boolean(annotated.already_present || annotated.fascicolo_locale_id || localMatch.id),
              mapping_mode: asText(annotated.mapping_mode || annotated.suggested_mode),
            },
          }
        })
      }
      setResults(rows)
      const firstResult = rows[0] || null
      setSelection(firstResult)
      applyAutomaticDestination(firstResult)
      setStep(2)
      setMessage(verificaPst && rows.length === 1
        ? 'PolisWeb ha restituito un fascicolo corrispondente. Carica l’anteprima per consultare i dati.'
        : rows.length
        ? `${rows.length} risultati trovati.${pstSearchFailures.length ? ` ${pstSearchFailures.length} ricerca${pstSearchFailures.length === 1 ? '' : 'he'} non ha prodotto risultati: controlla gli avvisi.` : ''}`
        : 'Nessun fascicolo trovato con questi filtri.')
      setImportProgress((current) => ({
        ...current,
        active: false,
        phase: rows.length ? 'Ricerca completata' : 'Ricerca completata senza risultati',
        current: rows.length ? 'Seleziona il fascicolo da visualizzare' : 'Nessun fascicolo trovato con questi filtri',
        completed: current.total || 4,
        total: current.total || 4,
        failures: pstSearchFailures.length ? pstSearchFailures : current.failures,
      }))
      if (!rows.length) {
        recordAcquisitionHistory('empty', 'Fascicolo non scaricato dal portale', 'Nessun fascicolo trovato con questi filtri.')
      }
      if (portal === 'pst') {
        void collectAndSaveLocalSignerDiagnostic(rows.length ? 'pst_search_success' : 'pst_search_empty', {
          risultati: rows.length,
          cf_avvocato_usato: pstCfForDiagnostic,
          cf_avvocato_fonte: pstCfSourceForDiagnostic,
          cf_avvocato_certificato: asText(pstCertForDiagnostic?.codiceFiscale),
          cf_avvocato_impostazioni: asText(status.codice_fiscale_avvocato),
          cert_thumbprint: asText(pstCertForDiagnostic?.thumbprint),
          signer_result: pstSignerPayload ? {
            ok: pstSignerPayload.ok !== false,
            raw_xml: asText(pstSignerPayload.raw_xml),
            fascicoli: asList(pstSignerPayload.fascicoli || pstSignerPayload.results).length,
            documenti: asList(pstSignerPayload.documenti).length,
            snapshot: asRecord(pstSignerPayload.snapshot),
            pst_session_purpose: asText(pstSignerPayload.pst_session_purpose),
          } : {},
        })
      }
    } catch (error: unknown) {
      if (portal === 'pst' && isPstSessionExpiredError(error)) clearPstSession()
      const errorMessage = asText(error instanceof Error ? error.message : error, 'Ricerca non disponibile.')
      setMessage(errorMessage)
      setImportProgress((current) => ({
        ...current,
        active: false,
        phase: current.phase || 'Ricerca non completata',
        failures: current.failures.length ? current.failures : [errorMessage],
      }))
      recordAcquisitionHistory('failed', 'Fascicolo non scaricato dal portale', errorMessage)
      if (portal === 'pst') {
        void collectAndSaveLocalSignerDiagnostic('pst_search_error', {
          errore: errorMessage,
          cf_avvocato_usato: pstCfForDiagnostic,
          cf_avvocato_fonte: pstCfSourceForDiagnostic,
          cf_avvocato_certificato: asText(pstCertForDiagnostic?.codiceFiscale),
          cf_avvocato_impostazioni: asText(status.codice_fiscale_avvocato),
          cert_thumbprint: asText(pstCertForDiagnostic?.thumbprint),
        })
      }
    } finally {
      if (progressHeartbeat !== null) window.clearInterval(progressHeartbeat)
      setBusy('')
    }
  }

  const runSearch = async (): Promise<void> => {
    if (portal !== 'pst') {
      await executeSearch()
      return
    }
    const activeOperation = pstSearchOperationRef.current
    if (activeOperation) {
      setMessage('Ricerca PST già in corso. Attendi il risultato senza aprire una seconda richiesta PIN.')
      await activeOperation
      return
    }
    let foregroundGrant: LocalSignerForegroundGrant
    try {
      foregroundGrant = beginLocalSignerForegroundGrant()
    } catch (error: unknown) {
      setMessage(asText(error instanceof Error ? error.message : error, 'Ricerca PST non avviata.'))
      return
    }
    const operation = executeSearch(createLocalSignerOperationId('pst-view'), foregroundGrant)
    pstSearchOperationRef.current = operation
    try {
      await operation
    } finally {
      if (pstSearchOperationRef.current === operation) pstSearchOperationRef.current = null
    }
  }

  useEffect(() => {
    if (!visible || portal !== 'pst') return
    const params = new URLSearchParams(window.location.search)
    if (params.get('auto_pst_test') !== '1') return
    if (autoPstTestStartedRef.current) return
    if (!query.numero || !query.anno || !(query.ufficio || query.ufficioCodice)) return
    if ((query.ufficio || query.ufficioCodice) && !data.offices.length) return
    if (pstSchemaHintPending) return
    autoPstTestStartedRef.current = true
    const timer = window.setTimeout(() => {
      void runSearch()
    }, 600)
    return () => window.clearTimeout(timer)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.offices.length, pstSchemaHintPending, query.anno, query.numero, query.ufficio, query.ufficioCodice, visible, portal])

  const runPreview = async (activeSelection: AcquisitionResult | null = selection) => {
    if (!activeSelection) {
      setMessage('Seleziona prima un fascicolo dal risultato della ricerca.')
      return
    }
    setSelection(activeSelection)
    setPreview({})
    setConfrontoPdfPst('')
    setFiles([])
    setSelectedDocumentKeys([])
    setDocumentDownloadModes({})
    setSelectedPartyKeys([])
    setPartyClassifications({})
    setSelectedEventKeys([])
    setEventClassifications({})
    invalidateImportCheck()
    setBusy('preview')
    try {
      let payload: JsonRecord
      if (portal === 'pst') {
        setImportProgress({
          active: true,
          phase: 'Visualizzazione fascicolo PST',
          current: 'Carico scheda, documenti, eventi e comunicazioni disponibili',
          completed: 0,
          total: 3,
          failures: [],
        })
        const tribunale = asText(activeSelection.raw.ufficio_codice || resolvedOfficeCode())
        let snapshot = asRecord(activeSelection.raw.snapshot)
        const rawDocumenti = pstCatalogRows(activeSelection.raw)
        let documenti = pstCatalogRows(snapshot)
        if (!documenti.length && rawDocumenti.length) {
          documenti = rawDocumenti
        }
        if (!Object.keys(snapshot).length) {
          snapshot = { fascicolo: activeSelection.raw, documenti, catalogo: documenti }
        } else if (!Object.keys(asRecord(snapshot.fascicolo)).length) {
          snapshot = { ...snapshot, fascicolo: activeSelection.raw }
        }
        if (documenti.length) {
          const snapshotHasDocuments = pstCatalogRows(snapshot).length > 0
          if (!snapshotHasDocuments) {
            snapshot = { ...snapshot, documenti, catalogo: documenti }
          }
        }
        let pstSessionPayload = asRecord(activeSelection.raw.pst_view_session || activeSelection.raw.pst_session)
        const hasSearchSnapshotPayload = Object.keys(snapshot).length > 0 && documenti.length > 0
        const hasSearchSnapshotDocuments = hasSearchSnapshotPayload && documenti.length > 0
        const hasCompleteSearchSnapshotDocuments = hasSearchSnapshotDocuments && Boolean(
          activeSelection.raw.full_snapshot
          || activeSelection.raw.master_detail
          || snapshot.full_snapshot
          || snapshot.master_detail
          || (
            Object.keys(asRecord(snapshot.fascicolo)).length
            && documenti.length
            && (
              Object.prototype.hasOwnProperty.call(snapshot, 'eventi')
              || Object.prototype.hasOwnProperty.call(snapshot, 'events')
            )
          )
        )
        if (hasSearchSnapshotPayload) {
          setImportProgress((current) => ({
            ...current,
            current: hasCompleteSearchSnapshotDocuments
              ? 'Uso il catalogo documenti completo già ricevuto dalla ricerca PST'
              : 'Uso i documenti già ricevuti dalla ricerca PST',
            completed: Math.max(current.completed, 2),
          }))
        } else {
          const cert = await ensurePstCertificate()
          const session = activePstSessionFor(tribunale, cert)
          setImportProgress((current) => ({
            ...current,
            current: 'Aggiorno scheda ministeriale, allegati e comunicazioni disponibili',
            completed: Math.max(current.completed, 1),
          }))
          try {
            const signerPayload = await localSignerPstFascicoloSnapshotJob({
            selection: activeSelection.raw,
            codice_ufficio: tribunale,
            numero_rg: asText(activeSelection.raw.numero || query.numero),
            anno_rg: asText(activeSelection.raw.anno || query.anno),
            id_fascicolo: asText(activeSelection.raw.id_fascicolo),
            sub_procedimento: asText(activeSelection.raw.sub_procedimento),
            id_dfa: asText(activeSelection.raw.id_dfa),
            servizio_pst: asText(activeSelection.raw.servizio_pst || asRecord(asRecord(activeSelection.raw.snapshot).fascicolo).servizio_pst),
            registro_portale: asText(activeSelection.raw.registro_portale || asRecord(asRecord(activeSelection.raw.snapshot).fascicolo).registro_portale),
            tabella_ministeriale: asText(activeSelection.raw.tabella_ministeriale || asRecord(asRecord(activeSelection.raw.snapshot).fascicolo).tabella_ministeriale),
            ...ministerialHintsFromQuery(query),
            cf_avvocato: pstAttorneyFiscalCode(cert),
            cert_thumbprint: cert.thumbprint || null,
            cert_key: cert.thumbprint || '',
            purpose: 'view',
            pst_session_id: session?.sessionId || '',
          }, LOCAL_SIGNER_PST_SEARCH_TIMEOUT_MS)
          const nextSession = rememberPstSession(signerPayload, tribunale, cert) || session
          if (!nextSession) throw new Error('Sessione PST non inizializzata dal Local Signer.')
          const refreshedSnapshot = asRecord(signerPayload.snapshot)
          if (Object.keys(refreshedSnapshot).length) {
            snapshot = refreshedSnapshot
          }
          const refreshedDocumenti = pstCatalogRows(snapshot, signerPayload)
          if (refreshedDocumenti.length) {
            documenti = refreshedDocumenti
          }
            pstSessionPayload = pstSessionForServer(nextSession, cert)
          } catch (refreshError: unknown) {
            if (!documenti.length && !Object.keys(snapshot).length) throw refreshError
            const refreshMessage = asText(refreshError instanceof Error ? refreshError.message : refreshError)
            setImportProgress((current) => ({
              ...current,
              current: 'Apro l\'anteprima con i documenti già disponibili',
              completed: Math.max(current.completed, 2),
              failures: refreshMessage ? [...current.failures, refreshMessage] : current.failures,
            }))
          }
        }
        payload = await portalJson(portal, 'preview', {
          selection: {
            ...activeSelection.raw,
            snapshot,
            pst_view_session: pstSessionPayload,
            pst_session: pstSessionPayload,
          },
          snapshot,
          documenti,
          pst_view_session: pstSessionPayload,
          pst_session: pstSessionPayload,
          ...(verificaPst && initialTargetFascicoloId ? {
            verifica_fascicolo_id: initialTargetFascicoloId,
            verifica_documento_archiviato: documentoArchiviatoPst,
            verifica_impronta_documento: new URLSearchParams(window.location.search).get('impronta_documento_archiviato') || '',
          } : {}),
          target_document: verificaPst ? { idDocumento: targetDocument.idDocumento } : targetDocumentPayload,
        })
      } else {
        payload = await portalJson(portal, 'preview', { selection: activeSelection.raw, target_document: targetDocumentPayload })
      }
      if (payload.ok === false) throw new Error(asText(payload.errore, 'Anteprima non completata.'))
      setPreview(asRecord(payload.preview))
      setStep(3)
      setMessage('Anteprima caricata: verifica dati, parti, eventi e documenti.')
      if (portal === 'pst') {
        setImportProgress((current) => ({
          ...current,
          active: false,
          phase: 'Fascicolo visualizzato',
          current: 'Dati fascicolo, documenti ed eventi caricati',
          completed: current.total || 3,
          total: current.total || 3,
        }))
      }
    } catch (error: unknown) {
      const sessioneScaduta = portal === 'pst' && isPstSessionExpiredError(error)
      if (sessioneScaduta) clearPstSession()
      const errorMessage = asText(error instanceof Error ? error.message : error, 'Anteprima non disponibile.')
      // Senza anteprima il PST non dà ufficio, ruolo e parti: si indica la strada che resta aperta.
      setMessage(portal === 'pst' && !sessioneScaduta ? `${errorMessage} ${PST_ANTEPRIMA_ALTERNATIVA}` : errorMessage)
      if (portal === 'pst') {
        setImportProgress((current) => ({
          ...current,
          active: false,
          phase: current.phase || 'Visualizzazione non completata',
          failures: current.failures.length ? current.failures : [errorMessage],
        }))
      }
    } finally {
      setBusy('')
    }
  }

  const runAnalysis = async () => {
    if (portalUsesOfficialAssistant && (!selection || !Object.keys(preview).length)) {
      const hasFiles = Boolean(files.length || assistantSession?.downloaded_files?.length)
      const localBlockers: JsonRecord[] = []
      if (!mapping.target_fascicolo_id) {
        localBlockers.push({ code: 'Fascicolo interno', message: 'Seleziona il fascicolo interno in cui importare file, ricevute ed esiti.' })
      }
      if (!hasFiles) {
        localBlockers.push({ code: 'File ufficiali', message: 'Raccogli file dalla sessione assistita o seleziona dati autorizzati.' })
      }
      setAnalysis({
        status: localBlockers.length ? 'block' : 'ok',
        score: localBlockers.length ? 40 : 100,
        blockers: localBlockers,
        warnings: [],
        ok: localBlockers.length ? [] : [
          { code: 'Sessione IUSENTRA', message: 'Importazione pronta nel fascicolo interno selezionato.' },
        ],
      })
      setStep(6)
      setMessage(localBlockers.length ? 'Completa fascicolo interno e file raccolti prima di importare.' : 'Verifica completata: puoi importare nel fascicolo interno.')
      return
    }
    if (!selection || !Object.keys(preview).length) {
      setMessage("Carica prima l'anteprima del fascicolo.")
      return
    }
    if (targetDocument.singleDocument && selectedPreviewDocuments.length !== 1) {
      setMessage('Verifica bloccata: seleziona un solo provvedimento originale del portale.')
      setStep(4)
      return
    }
    setBusy('analysis')
    try {
      let previewForAnalysis = portal === 'pst' && options.importa_documenti && selectedPreviewDocumentsForImport.length
        ? filterPreviewForSelectedDocuments(preview, selectedPreviewDocumentsForImport)
        : preview
      if (portal === 'pst') {
        previewForAnalysis = filterPreviewForSelectedEvents(
          previewForAnalysis,
          options.importa_eventi ? selectedEventKeys : [],
          eventClassifications,
        )
      }
      const selectionForAnalysis = portal === 'pst' && options.importa_parti
        ? selectionWithSelectedPstParties(selection.raw, selectedPreviewParties)
        : selection.raw
      const payload = await portalJson(portal, 'analyze', {
        selection: selectionForAnalysis,
        preview: previewForAnalysis,
        options,
        mapping,
        target_document: targetDocumentPayload,
      })
      if (payload.ok === false) throw new Error(asText(payload.errore, 'Analisi non completata.'))
      const nextAnalysis = asRecord(payload.analysis)
      const autoTargetId = asText(nextAnalysis.auto_target_fascicolo_id)
      if (asText(nextAnalysis.resolved_mode) === 'update_existing' && autoTargetId) {
        autoMatchedTargetRef.current = autoTargetId
        setMapping((current) => ({
          ...current,
          mode: 'update_existing',
          target_fascicolo_id: autoTargetId,
        }))
      }
      setAnalysis(nextAnalysis)
      setStep(6)
      setMessage("Analisi completata: controlla blocchi, avvisi e corrispondenze prima dell'importazione.")
    } catch (error: unknown) {
      setMessage(asText(error instanceof Error ? error.message : error, 'Analisi non disponibile.'))
    } finally {
      setBusy('')
    }
  }

  const onFiles = async (event: ChangeEvent<HTMLInputElement>) => {
    invalidateImportCheck()
    setBusy('files')
    setMessage('Preparazione dei file selezionati...')
    try {
      const { ammessi, esclusi } = separaFileCartella(Array.from(event.currentTarget.files || []).filter((file) => file.name))
      const collected = await collectAcquisitionFiles(ammessi, options.scarica_originale_portale)
      setFiles(collected)
      const avvisoEsclusi = esclusi ? ` ${esclusi === 1 ? 'Escluso 1 file' : `Esclusi ${esclusi} file`} della cartella che non ${esclusi === 1 ? 'è un atto' : 'sono atti'} del portale.` : ''
      setMessage(collected.length ? `${collected.length} file pronti per l'importazione manuale.${avvisoEsclusi}` : `Nessun file selezionato.${avvisoEsclusi}`)
    } catch (error: unknown) {
      setFiles([])
      setMessage(asText(error instanceof Error ? error.message : error, 'File non leggibile.'))
    } finally {
      setBusy('')
    }
  }

  const togglePreviewDocument = (doc: JsonRecord, index: number, checked: boolean) => {
    invalidateImportCheck()
    const key = pstDocumentSelectionKey(doc, index)
    setSelectedDocumentKeys((current) => {
      const next = new Set(current)
      if (checked) next.add(key)
      else next.delete(key)
      const values = Array.from(next)
      if (!values.length) setOptions((currentOptions) => ({ ...currentOptions, importa_documenti: false }))
      else setOptions((currentOptions) => ({ ...currentOptions, importa_documenti: true }))
      return values
    })
  }

  const selectAllPreviewDocuments = () => {
    invalidateImportCheck()
    setSelectedDocumentKeys(previewDocumentKeys)
    if (previewDocumentKeys.length) setOptions((current) => ({ ...current, importa_documenti: true }))
  }

  const clearPreviewDocumentSelection = () => {
    invalidateImportCheck()
    setSelectedDocumentKeys([])
    setOptions((current) => ({ ...current, importa_documenti: false }))
  }

  const updatePreviewDocumentMode = (doc: JsonRecord, index: number, mode: 'originale' | 'copia') => {
    invalidateImportCheck()
    const documentKey = pstDocumentSelectionKey(doc, index)
    const previousMode = resolvedPstDocumentMode(documentDownloadModes, documentKey, options.scarica_originale_portale)
    setDocumentDownloadModes((current) => ({ ...current, [documentKey]: mode }))
    if (previousMode !== mode && files.some((file) => !file.payload_json && pstDocumentsMatch(acquisitionFilePstRecord(file), doc))) {
      setFiles((current) => current.filter((file) => file.payload_json || !pstDocumentsMatch(acquisitionFilePstRecord(file), doc)))
      setMessage('Modalità documento aggiornata: il file verrà scaricato nuovamente prima dell’importazione.')
    }
  }

  const togglePreviewParty = (party: JsonRecord, index: number, checked: boolean) => {
    invalidateImportCheck()
    const key = pstPartySelectionKey(party, index)
    setSelectedPartyKeys((current) => {
      const next = new Set(current)
      if (checked) next.add(key)
      else next.delete(key)
      const values = Array.from(next)
      setOptions((currentOptions) => ({ ...currentOptions, importa_parti: values.length > 0 }))
      return values
    })
  }

  const updatePreviewPartyClassification = (party: JsonRecord, index: number, classification: string) => {
    invalidateImportCheck()
    const key = pstPartySelectionKey(party, index)
    setPartyClassifications((current) => ({ ...current, [key]: classification }))
  }

  const togglePreviewEvent = (event: JsonRecord, checked: boolean) => {
    invalidateImportCheck()
    const key = pstEventSelectionKey(event)
    setSelectedEventKeys((current) => {
      const next = new Set(current)
      if (checked) next.add(key)
      else next.delete(key)
      const values = Array.from(next)
      setOptions((currentOptions) => ({ ...currentOptions, importa_eventi: values.length > 0 }))
      return values
    })
  }

  const updatePreviewEventClassification = (event: JsonRecord, classification: string) => {
    invalidateImportCheck()
    const key = pstEventSelectionKey(event)
    setEventClassifications((current) => ({ ...current, [key]: classification }))
  }

  const executeDownloadPstDocumentsFromSigner = async (
    documentsToDownload: JsonRecord[],
    activeSelection: JsonRecord = selection?.raw || {},
    operationId = '',
    confrontoOriginale = false,
  ): Promise<PstDownloadResult> => {
    const documenti = documentsToDownload
      .map((item) => {
        const previewIndex = previewDocuments.findIndex((candidate) => pstDocumentsMatch(candidate, item))
        const documentKey = previewIndex >= 0 ? pstDocumentSelectionKey(previewDocuments[previewIndex], previewIndex) : ''
        const mode = resolvedPstDocumentMode(documentDownloadModes, documentKey, options.scarica_originale_portale)
        return pstDownloadDocumentPayload(item, confrontoOriginale || mode === 'originale')
      })
      .filter((item) => pstDocumentIdentifierValues(item).length)
    if (!documenti.length) {
      throw new Error('Nessun documento selezionato contiene identificativi PST scaricabili.')
    }
    const firstName = asText(documenti[0]?.nome_documento || documenti[0]?.id_documento, 'documenti del fascicolo')
    setImportProgress({
      active: true,
      phase: 'Scaricamento documenti dal PST',
      current: firstName,
      completed: 0,
      total: documenti.length,
      failures: [],
    })
    const tribunale = asText(activeSelection.ufficio_codice || resolvedOfficeCode())
    const cert = await ensurePstCertificate()
    const session = activePstSessionFor(tribunale, cert)
    const signerPayload = await localSignerPstDownloadBatchJob({
      tribunale,
      cf_avvocato: pstAttorneyFiscalCode(cert),
      cert_thumbprint: cert.thumbprint || null,
      cert_key: cert.thumbprint || '',
      operation_id: operationId,
      purpose: REACT_PST_SESSION_PURPOSE,
      pst_session_id: session?.sessionId || '',
      preflight_auth: false,
      original: confrontoOriginale || options.scarica_originale_portale,
      servizio_pst: asText(activeSelection.servizio_pst || asRecord(asRecord(activeSelection.snapshot).fascicolo).servizio_pst),
      registro_portale: asText(activeSelection.registro_portale || asRecord(asRecord(activeSelection.snapshot).fascicolo).registro_portale),
      tabella_ministeriale: asText(activeSelection.tabella_ministeriale || asRecord(asRecord(activeSelection.snapshot).fascicolo).tabella_ministeriale),
      ...ministerialHintsFromQuery(query),
      documents: documenti,
    }, LOCAL_SIGNER_PST_DOWNLOAD_TIMEOUT_MS)
    const nextSession = rememberPstSession(signerPayload, tribunale, cert) || session
    if (!nextSession) throw new Error('Sessione PST non inizializzata dal Local Signer.')
    const signerRows = asList(signerPayload.files).map(asRecord)
    const signerFiles = signerFilesToAcquisitionFiles(signerRows, confrontoOriginale || options.scarica_originale_portale)
    const failures = asList(signerPayload.failures).map(asRecord)
    const failureMessages = failures.map(formatDownloadFailure)
    const failedDocuments = failures.reduce<JsonRecord[]>((items, failure) => {
      const matched = documenti.find((document) => pstDocumentsShareIdentifier(document, failure))
      const candidate = matched || (documenti.length === 1 ? documenti[0] : null)
      if (!candidate) return items
      const candidateKey = pstDocumentIdentifierValues(candidate).join('|')
      return candidateKey && !items.some((item) => pstDocumentIdentifierValues(item).join('|') === candidateKey)
        ? [...items, candidate]
        : items
    }, [])
    setImportProgress({
      active: true,
      phase: signerFiles.length ? 'Documenti ricevuti dal PST' : 'Scaricamento non completato',
      current: signerFiles.length ? asText(signerFiles[signerFiles.length - 1]?.nome || firstName) : firstName,
      completed: Math.max(signerFiles.length + failureMessages.length, 0),
      total: asNumber(signerPayload.documenti_richiesti) || documenti.length,
      failures: failureMessages,
    })
    return {
      files: signerFiles,
      failures: failureMessages,
      failedDocuments,
      selection: {
        ...activeSelection,
        pst_session: pstSessionForServer(nextSession, cert),
      },
    }
  }

  const downloadPstDocumentsFromSigner = async (
    documentsToDownload: JsonRecord[],
    activeSelection: JsonRecord = selection?.raw || {},
    confrontoOriginale = false,
  ): Promise<PstDownloadResult> => {
    if (pstDownloadOperationRef.current) {
      throw new Error('Uno scaricamento PST è già in corso. Attendi il completamento senza aprire una seconda richiesta PIN.')
    }
    const operation = executeDownloadPstDocumentsFromSigner(
      documentsToDownload,
      activeSelection,
      createLocalSignerOperationId(confrontoOriginale ? 'pst-view' : 'pst-import'),
      confrontoOriginale,
    )
    pstDownloadOperationRef.current = operation
    try {
      return await operation
    } finally {
      if (pstDownloadOperationRef.current === operation) pstDownloadOperationRef.current = null
    }
  }

  const downloadSelectedPstDocuments = async (documentsOverride?: JsonRecord[]) => {
    if (pstDownloadOperationRef.current) {
      setMessage('Scaricamento PST già in corso. Attendi il completamento senza aprire una seconda richiesta PIN.')
      return
    }
    const docsToDownload = documentsOverride || selectedPreviewDocuments
    if (targetDocument.singleDocument && docsToDownload.length !== 1) {
      setMessage('Acquisizione mirata: seleziona un solo provvedimento originale del portale.')
      setStep(4)
      return
    }
    if (!docsToDownload.length) {
      setMessage('Seleziona almeno un documento PST da scaricare.')
      return
    }
    setBusy('download')
    try {
      const downloaded = await downloadPstDocumentsFromSigner(docsToDownload)
      pendingPstFailedDocumentsRef.current = downloaded.failedDocuments
      if (!downloaded.files.length) {
        const failureReason = downloaded.failures[0] || 'Nessun documento è stato ricevuto dal portale ufficiale.'
        setMessage(downloaded.failedDocuments.length > 1
          ? `Scaricamento non completato: i ${downloaded.failedDocuments.length} documenti restano disponibili per una ripresa mirata.`
          : 'Scaricamento non completato: il documento resta disponibile per una ripresa mirata.')
        recordAcquisitionHistory('warning', 'Scarico completato con documenti da riprovare', failureReason, downloaded.failedDocuments, 'documents')
        return
      }
      const merged = mergeAcquisitionFiles(files, downloaded.files)
      setFiles(merged)
      setSelection((current) => current ? { ...current, raw: downloaded.selection } : current)
      setImportProgress((current) => ({
        ...current,
        active: false,
        phase: downloaded.failures.length ? 'Documenti ricevuti con avvisi' : 'Documenti ricevuti',
        completed: Math.max(current.completed, downloaded.files.length + downloaded.failures.length),
        total: current.total || docsToDownload.length,
        failures: downloaded.failures,
      }))
      setMessage(`${downloaded.files.length} documenti PST scaricati e pronti per l'importazione.`)
      if (downloaded.failures.length) {
        recordAcquisitionHistory('warning', 'Scarico completato con documenti da riprovare', downloaded.failures.join(' | '), downloaded.failedDocuments, 'documents')
      } else if (Object.keys(analysis).length && !issueRows(analysis, 'blockers').length) {
        setMessage(`${downloaded.files.length} documenti PST ricevuti. Registro e apro il fascicolo.`)
        await runImport(merged)
      }
    } catch (error: unknown) {
      if (portal === 'pst' && isPstSessionExpiredError(error)) clearPstSession()
      pendingPstFailedDocumentsRef.current = []
      const errorMessage = asText(error instanceof Error ? error.message : error, 'Scaricamento documenti non completato.')
      setMessage(errorMessage)
      recordAcquisitionHistory('failed', 'Fascicolo non scaricato dal portale', errorMessage, [], 'documents')
      setImportProgress((current) => ({
        ...current,
        active: false,
        phase: current.phase || 'Scaricamento non completato',
        failures: current.failures.length ? current.failures : [errorMessage],
      }))
    } finally {
      setBusy('')
    }
  }

  async function runImport(overrideFiles?: AcquisitionFile[]) {
    if (portal === 'pst' && pstDownloadOperationRef.current) {
      setMessage('Scaricamento PST già in corso. L’importazione riprenderà quando i documenti saranno disponibili.')
      return
    }
    let activeFiles = overrideFiles || files
    if (portalUsesOfficialAssistant && assistantSession?.downloaded_files?.length) {
      activeFiles = mergeAcquisitionFiles(
        activeFiles,
        assistantFilesToAcquisitionFiles(assistantSession.downloaded_files, options.scarica_originale_portale),
      )
    }
    const payloadJson = authorisedPayload(activeFiles)
    const selectedDocsForImport = portal === 'pst' && options.importa_documenti ? selectedPreviewDocumentsForImport : []
    if (targetDocument.singleDocument && selectedDocsForImport.length !== 1) {
      setMessage('Importazione bloccata: il presidio richiede un solo provvedimento originale del portale.')
      setStep(4)
      return
    }
    let downloadedFiles = activeFiles.filter((file) => !file.payload_json)
    if (portal === 'pst' && selectedDocsForImport.length) {
      downloadedFiles = filterDownloadedFilesForSelectedPstDocuments(downloadedFiles, selectedDocsForImport)
    }
    if (!payloadJson && portalUsesOfficialAssistant && downloadedFiles.length && !mapping.target_fascicolo_id) {
      setMessage('Seleziona il fascicolo interno in cui importare file, ricevute ed esiti.')
      setStep(5)
      return
    }
    if (!payloadJson && !portalUsesOfficialAssistant && (!selection || !Object.keys(preview).length)) {
      setMessage('Import bloccato: selezione e anteprima sono obbligatorie.')
      return
    }
    if (!payloadJson && portalUsesOfficialAssistant && !downloadedFiles.length && (!selection || !Object.keys(preview).length)) {
      setMessage('Raccogli file dalla sessione assistita o seleziona dati autorizzati prima di importare.')
      setStep(4)
      return
    }
    if (mapping.mode === 'update_existing' && !mapping.target_fascicolo_id) {
      setMessage('Seleziona il fascicolo interno in cui registrare dati e documenti.')
      setStep(5)
      return
    }
    const currentBlockers = issueRows(analysis, 'blockers')
    if (!Object.keys(analysis).length) {
      setMessage("Esegui prima l'analisi dei conflitti e dei dati da importare.")
      setStep(6)
      return
    }
    if (currentBlockers.length) {
      setMessage('Risolvi i blocchi indicati nella verifica prima di importare.')
      setStep(6)
      return
    }
    setBusy('import')
    setImportProgress({ active: true, phase: 'Preparazione importazione', current: '', completed: 0, total: 0, failures: [] })
    let downloadFailureMessages: string[] = []
    let downloadFailureRecorded = false
    try {
      let activeSelection: JsonRecord = selection?.raw || {}
      let activePreview = preview
      if (selectedDocsForImport.length) {
        activePreview = filterPreviewForSelectedDocuments(preview, selectedDocsForImport)
      }
      if (portal === 'pst') {
        activePreview = filterPreviewForSelectedEvents(
          activePreview,
          options.importa_eventi ? selectedEventKeys : [],
          eventClassifications,
        )
        if (options.importa_parti) {
          activeSelection = selectionWithSelectedPstParties(activeSelection, selectedPreviewParties)
        }
      }
      if (!payloadJson && portal === 'pst' && options.importa_documenti) {
        const documentsToDownload = selectedDocsForImport.length ? selectedDocsForImport : pstPreviewDocuments(preview)
        const missingDocuments = selectedDocsForImport.length
          ? missingPstDocumentsForDownload(selectedDocsForImport, downloadedFiles)
          : (downloadedFiles.length ? [] : documentsToDownload)
        if (missingDocuments.length) {
          const downloaded = await downloadPstDocumentsFromSigner(missingDocuments, activeSelection)
          downloadFailureMessages = downloaded.failures
          downloadedFiles.push(...downloaded.files)
          activeFiles = mergeAcquisitionFiles(activeFiles, downloaded.files)
          if (selectedDocsForImport.length) {
            downloadedFiles = filterDownloadedFilesForSelectedPstDocuments(downloadedFiles, selectedDocsForImport)
          }
          activeSelection = downloaded.selection
          pendingPstFailedDocumentsRef.current = downloaded.failedDocuments
          if (downloaded.failures.length) {
            const failedDocumentKeys = exactPreviewDocumentKeysFor(downloaded.failedDocuments)
            const retryReady = downloaded.failedDocuments.length > 0
              && failedDocumentKeys.length === downloaded.failedDocuments.length
            setSelectedDocumentKeys(failedDocumentKeys)
            recordAcquisitionHistory(
              'warning',
              'Scarico completato con documenti da riprovare',
              downloaded.failures.join(' | '),
              downloaded.failedDocuments,
              'documents',
            )
            downloadFailureRecorded = true
            if (!downloaded.files.length) {
              setFiles(activeFiles)
              setStep(4)
              setMessage(retryReady
                ? (failedDocumentKeys.length === 1
                  ? 'Scaricamento non completato: è selezionato soltanto il documento da riprendere.'
                  : `Scaricamento non completato: sono selezionati soltanto i ${failedDocumentKeys.length} documenti da riprendere.`)
                : 'Scaricamento non completato: nessun documento viene sostituito o preselezionato senza identificativo ufficiale.')
              return
            }
          }
        }
      }
      let payload: JsonRecord
      if (payloadJson) {
        payload = await portalJson(portal, 'importa-payload', {
            payload: payloadJson,
            options,
            mapping,
            fascicolo_locale_id: mapping.target_fascicolo_id,
            downloaded_files: downloadedFiles,
            target_document: targetDocumentPayload,
          })
      } else if (portalUsesOfficialAssistant && downloadedFiles.length) {
        payload = await portalJson(portal, 'importa-file', {
          fascicolo_id: mapping.target_fascicolo_id,
          assistant_session_id: assistantSession?.session_id || '',
          downloaded_files: downloadedFiles,
          options,
          target_document: targetDocumentPayload,
          mapping: {
            ...mapping,
            mode: mapping.mode === 'create_new' ? 'update_existing' : mapping.mode,
          },
        })
      } else {
        if (!selection || !Object.keys(preview).length) {
          throw new Error('Selezione e anteprima sono obbligatorie per questo canale.')
        }
        payload = await portalJson(portal, 'import', {
            selection: activeSelection,
            preview: activePreview,
            options,
            mapping,
            downloaded_files: downloadedFiles,
            pst_session: isRecord(activeSelection.pst_session) ? activeSelection.pst_session : {},
            target_document: targetDocumentPayload,
          })
      }
      if (payload.ok === false) throw new Error(asText(payload.errore, 'Importazione non completata.'))
      setImportProgress((current) => ({
        ...current,
        active: false,
        phase: current.failures.length ? 'Importazione completata con avvisi' : 'Importazione completata',
        completed: current.failures.length && downloadedFiles.length
          ? Math.min(downloadedFiles.length, current.total || downloadedFiles.length)
          : current.total || downloadedFiles.length || activeFiles.length,
        total: current.total || downloadedFiles.length || activeFiles.length,
      }))
      setImportResult(payload)
      setFiles(activeFiles)
      setStep(7)
      const importRedirectHref = importResultRedirectHref(payload)
      if (downloadFailureMessages.length) {
        if (!downloadFailureRecorded && !pendingPstFailedDocumentsRef.current.length) {
          recordAcquisitionHistory('warning', 'Scarico completato con documenti da riprovare', downloadFailureMessages.join(' | '), [], 'documents')
        }
      }
      if (downloadFailureMessages.length) {
        setStep(4)
        setMessage('Importazione parziale registrata: riprendi soltanto i documenti non ricevuti dal PST prima di aprire il fascicolo.')
        return
      }
      if (importRedirectHref) {
        setMessage(downloadFailureMessages.length
          ? `Importazione completata con ${downloadFailureMessages.length} avviso. Apro il fascicolo importato.`
          : 'Importazione completata. Apro il fascicolo importato.')
        window.setTimeout(() => {
          window.location.assign(importRedirectHref)
        }, 250)
      } else {
        setMessage(downloadFailureMessages.length
          ? `Importazione completata con ${downloadFailureMessages.length} avviso da verificare sul portale ufficiale.`
          : "Importazione registrata, ma il collegamento al fascicolo non è stato restituito. Riapri l'elenco fascicoli.")
      }
    } catch (error: unknown) {
      if (portal === 'pst' && isPstSessionExpiredError(error)) clearPstSession()
      setImportProgress((current) => ({
        ...current,
        active: false,
        phase: current.phase || 'Importazione non completata',
        failures: current.failures.length ? current.failures : [asText(error instanceof Error ? error.message : error, 'Importazione non completata.')],
      }))
      const errorMessage = asText(error instanceof Error ? error.message : error, 'Importazione non disponibile.')
      setMessage(errorMessage)
      recordAcquisitionHistory('failed', 'Fascicolo non scaricato dal portale', errorMessage)
    } finally {
      setBusy('')
    }
  }

  const stopAssistantMonitor = () => {
    if (assistantTimerRef.current !== null) {
      window.clearInterval(assistantTimerRef.current)
      assistantTimerRef.current = null
    }
    setAssistantMonitoring(false)
  }

  const assistantJson = async (path: string, body?: JsonRecord, method: 'GET' | 'POST' = 'POST'): Promise<JsonRecord> => {
    const response = await fetch(`/api/portali/${encodeURIComponent(portal)}/assistant${path}`, {
      method,
      credentials: 'same-origin',
      headers: method === 'POST' ? { Accept: 'application/json', 'Content-Type': 'application/json' } : { Accept: 'application/json' },
      body: method === 'POST' ? JSON.stringify(body || {}) : undefined,
    })
    const payload = asRecord(await response.json().catch(() => ({ ok: false, errore: 'Risposta non valida.' })))
    if (!response.ok || payload.ok === false) {
      throw new Error(asText(payload.errore || payload.message, 'Sessione assistita non disponibile.'))
    }
    return payload
  }

  const rememberAssistantSession = (payload: JsonRecord): AssistantSession => {
    const session = {
      session_id: asText(payload.session_id),
      local_session_id: asText(payload.local_session_id || payload.localSessionId),
      portale: asText(payload.portale || portal),
      official_url: asText(payload.official_url),
      status: asText(payload.status),
      local_connector_available: Boolean(payload.local_connector_available),
      downloaded_files: asList(payload.downloaded_files).map(asRecord),
      message: asText(payload.message),
    }
    setAssistantSession(session)
    return session
  }

  const collectAssistantDownloads = async (silent = false, forcedSessionId = '', forcedLocalSessionId = '') => {
    const sessionId = forcedSessionId || assistantSession?.session_id
    if (!portalUsesOfficialAssistant || !sessionId) return
    let filesFromLocal: JsonRecord[] = []
    const localSessionId = forcedLocalSessionId || assistantSession?.local_session_id || ''
    if (localSessionId) {
      const localPayload = await localSignerJson(`/portal-assistant/session/${encodeURIComponent(localSessionId)}/collect`, {
        portale: portal,
      }, LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS)
      filesFromLocal = asList(localPayload.files).map(asRecord)
    }
    const payload = await assistantJson(`/${encodeURIComponent(sessionId)}/collect`, filesFromLocal.length ? { files: filesFromLocal } : {})
    const session = rememberAssistantSession(payload)
    const collected = assistantFilesToAcquisitionFiles(session.downloaded_files, options.scarica_originale_portale)
    if (!collected.length) {
      if (!silent) setMessage(session.message || 'Nessun file ufficiale raccolto dalla sessione assistita.')
      return
    }
    const merged = mergeAcquisitionFiles(files, collected)
    setFiles(merged)
    invalidateImportCheck()
    stopAssistantMonitor()
    if (portalUsesOfficialAssistant && !mapping.target_fascicolo_id) {
      setMessage(`${collected.length} file ufficiali raccolti. Seleziona il fascicolo interno e conferma l'importazione finale.`)
      setStep(5)
    } else {
      setMessage(`${collected.length} file ufficiali raccolti. Esegui la verifica prima dell'importazione finale.`)
      setStep(5)
    }
  }

  const startAssistantMonitor = async (session: AssistantSession) => {
    stopAssistantMonitor()
    if (session.local_session_id) {
      await localSignerJson(`/portal-assistant/session/${encodeURIComponent(session.local_session_id)}/watch-downloads`, {
        portale: portal,
      }, LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS)
    } else {
      await assistantJson(`/${encodeURIComponent(session.session_id)}/watch-downloads`)
    }
    setAssistantMonitoring(true)
    assistantTimerRef.current = window.setInterval(() => {
      collectAssistantDownloads(true, session.session_id, session.local_session_id).catch((error: unknown) => {
        setMessage(asText(error instanceof Error ? error.message : error, 'Monitor download non disponibile.'))
      })
    }, 5000)
  }

  const startAssistantSession = async () => {
    if (!portalUsesOfficialAssistant) return
    setBusy('assistant')
    try {
      const started = rememberAssistantSession(await assistantJson('/start', {
        fascicolo_id: mapping.target_fascicolo_id || acquisitionInitialFascicoloId(),
      }))
      const localStarted = await localSignerJson('/portal-assistant/session/start', {
        session_id: started.session_id,
        portale: portal,
        official_url: started.official_url || officialPortalHref(portal),
        fascicolo_id: mapping.target_fascicolo_id || acquisitionInitialFascicoloId(),
        purpose: 'acquisizione',
      }, LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS)
      const localSessionId = asText(localStarted.session_id || started.session_id)
      const localOpened = await localSignerJson(`/portal-assistant/session/${encodeURIComponent(localSessionId)}/open`, {
        official_url: started.official_url || officialPortalHref(portal),
      }, LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS)
      const opened = rememberAssistantSession({
        ...started,
        local_connector_available: true,
        local_session_id: localSessionId,
        status: asText(localOpened.status || localStarted.status, 'portale_ufficiale_assistito_aperto'),
        message: asText(localOpened.message || localStarted.message, 'Portale ufficiale aperto nella sessione assistita locale.'),
      })
      await startAssistantMonitor(opened)
      setMessage(opened.message || 'Sessione locale aperta. Resta in IUSENTRA: i file raccolti verranno importati nel fascicolo scelto.')
    } catch (error: unknown) {
      setMessage(asText(error instanceof Error ? error.message : error, 'Sessione assistita non avviata.'))
    } finally {
      setBusy('')
    }
  }

  const closeAssistantSession = async () => {
    const currentSession = assistantSession
    if (!currentSession?.session_id) return
    const sessionId = currentSession.session_id
    stopAssistantMonitor()
    setBusy('assistant')
    try {
      if (currentSession.local_session_id) {
        await localSignerJson(`/portal-assistant/session/${encodeURIComponent(currentSession.local_session_id)}/close`, {
          portale: portal,
        }, LOCAL_SIGNER_BROWSER_BRIDGE_TIMEOUT_MS).catch(() => ({}))
      }
      const closed = rememberAssistantSession(await assistantJson(`/${encodeURIComponent(sessionId)}/close`))
      setMessage(closed.message || 'Sessione assistita chiusa.')
    } catch (error: unknown) {
      setMessage(asText(error instanceof Error ? error.message : error, 'Chiusura sessione non riuscita.'))
    } finally {
      setBusy('')
    }
  }

  useEffect(() => () => {
    if (assistantTimerRef.current !== null) {
      window.clearInterval(assistantTimerRef.current)
      assistantTimerRef.current = null
    }
  }, [])

  if (!visible || !portal) return null

  const identity = previewIdentity(preview)
  const previewParties = previewPeople(preview)
  const previewTimeline = previewEvents(preview)
  const identityRows = previewIdentityRows(identity, selection)
  const blockers = issueRows(analysis, 'blockers')
  const warnings = issueRows(analysis, 'warnings')
  const oks = issueRows(analysis, 'ok')
  const summary = importSummary(importResult)
  const importResultHref = importResultRedirectHref(importResult)
  const documentReport = asRecord(summary.report_documentale)
  const reportValue = (primary: unknown, fallback: unknown, empty = '0') => asText(primary ?? fallback, empty)
  const documentReportCards = [
    ['Documenti reali', reportValue(documentReport.documenti_reali, summary.documenti_reali ?? summary.documenti)],
    ['Informazioni', reportValue(documentReport.documenti_informativi, summary.documenti_informativi)],
    ['Solo catalogo', reportValue(documentReport.documenti_catalogo, summary.documenti_catalogo)],
    ['Senza contenuto', reportValue(documentReport.documenti_senza_contenuto, summary.documenti_senza_contenuto)],
    ['Scartati', reportValue(documentReport.documenti_scartati, summary.documenti_scartati)],
  ]
  const missingImportNames = asList(documentReport.documenti_senza_contenuto_elenco || documentReport.documenti_mancanti_elenco)
    .map((item) => asText(item))
    .filter(Boolean)
  const isPatAcquisition = portal === 'pat'
  const patMappingModes: Array<[AcquisitionMapping['mode'], string, string]> = [
    ['update_existing', 'Usa fascicolo preparato', 'Collega ricevute, riepilogo e file ufficiali al fascicolo già lavorato in IUSENTRA.'],
    ['create_new', 'Crea fascicolo da ricevute', 'Usalo solo se la pratica non esiste ancora nel gestionale.'],
  ]
  const mappingModes = isPatAcquisition ? patMappingModes : acquisitionMappingModes
  const selectedLocalTargetId = acquisitionResultLocalTargetId(selection)
  const selectedLocalMatch = asRecord(selection?.raw.local_match)
  const selectedMappingMode = mappingModes.find(([value]) => value === mapping.mode)
  const selectedTargetTitle = mapping.target_fascicolo_id
    ? mappingTargetOptions.find((item) => item.id === mapping.target_fascicolo_id)?.title || mapping.target_fascicolo_id
    : ''
  const finalDestinationLabel = mapping.mode === 'create_new'
    ? isPatAcquisition ? 'Nuovo fascicolo IUSENTRA da creare' : 'Nuova pratica da creare'
    : selectedTargetTitle || 'Fascicolo interno non selezionato'
  const finalPayloadReady = Boolean(authorisedPayload(files))
  const finalPreviewReady = Boolean(selection && Object.keys(preview).length)
  const finalAssistantFilesReady = Boolean(
    portalUsesOfficialAssistant
    && (files.some((file) => !file.payload_json) || assistantSession?.downloaded_files?.length),
  )
  const finalSourceReady = finalPayloadReady || finalPreviewReady || finalAssistantFilesReady
  const finalDestinationReady = portalUsesOfficialAssistant
    ? Boolean(mapping.target_fascicolo_id)
    : mapping.mode === 'create_new' || Boolean(mapping.target_fascicolo_id)
  const finalAnalysisReady = Boolean(Object.keys(analysis).length && blockers.length === 0)
  const finalImportReady = finalSourceReady && finalDestinationReady && finalAnalysisReady
  const finalImportBlockReason = !finalSourceReady
    ? "Carica prima l'anteprima del fascicolo o i file autorizzati."
    : !finalDestinationReady
      ? 'Seleziona il fascicolo interno in cui registrare dati e documenti.'
      : !Object.keys(analysis).length
        ? "Esegui prima l'analisi dei conflitti e dei dati da importare."
        : blockers.length
          ? 'Risolvi i blocchi indicati nella verifica prima di importare.'
          : ''
  const finalDocumentLabel = options.importa_documenti
    ? `${selectedPreviewDocuments.length}/${previewDocuments.length} documenti selezionati`
    : 'Documenti esclusi'
  const finalDataLabel = [
    options.importa_eventi ? `${previewCount(preview, 'eventi')} eventi` : '',
    options.importa_parti ? 'parti del fascicolo' : '',
    options.importa_scadenze ? 'scadenziario' : '',
  ].filter(Boolean).join(', ') || 'Solo file selezionati'
  const finalDownloadLabel = portal === 'pst'
    ? downloadedPstDocumentCount
      ? `${downloadedPstDocumentCount} documenti PST già scaricati`
      : 'Documenti PST ancora da scaricare o già disponibili come dati'
    : isPatAcquisition
      ? files.length
        ? `${files.length} ricevute o file SIGA raccolti`
        : 'Ricevute e riepilogo SIGA ancora da raccogliere'
    : `${files.length} file raccolti`
  const official = officialPortalHref(portal)
  const steps = isPatAcquisition ? [
    { id: 1, label: 'Accesso SIGA', help: 'SPID, CIE o CNS' },
    { id: 2, label: 'Deposito', help: 'Nuovo deposito Formweb' },
    { id: 3, label: 'Rientro', help: 'Ricevute e riepilogo' },
    { id: 4, label: 'File ufficiali', help: 'Documenti da registrare' },
    { id: 5, label: 'Fascicolo', help: 'Collega in IUSENTRA' },
    { id: 6, label: 'Controlli', help: 'Esiti e allegati' },
    { id: 7, label: 'Registra', help: 'Stato deposito' },
  ] : [
    { id: 1, label: 'Accesso', help: 'Sorgente e connessione' },
    { id: 2, label: 'Ricerca', help: 'Trova il fascicolo' },
    { id: 3, label: 'Anteprima', help: 'Verifica dati trovati' },
    { id: 4, label: 'Scarico', help: 'Documenti e dati' },
    { id: 5, label: 'Destinazione', help: 'Fascicolo interno' },
    { id: 6, label: 'Verifica', help: 'Conflitti e semafori' },
    { id: 7, label: 'Registra', help: 'Import nel fascicolo' },
  ]
  const visibleSteps = verificaPst ? steps.slice(0, 3) : steps
  const currentStep = visibleSteps.find((item) => item.id === step) || visibleSteps[1]
  const riscontroPst = asRecord(preview.riscontro_pst)
  const procedimentoPst = asRecord(riscontroPst.procedimento)
  const rgRiscontratoPst = [asText(procedimentoPst.numero), asText(procedimentoPst.anno)].filter(Boolean).join('/')
  const riscontriPst = asList(riscontroPst.documenti).map(asRecord)
  const riscontroClientePst = asText(riscontroPst.cliente)
  const testoClientePst = riscontroClientePst === 'discordante' ? 'Identificativo fiscale della parte discordante'
    : riscontroClientePst === 'identificativo' ? 'Identificativo fiscale della parte coincidente'
      : riscontroClientePst === 'nominativo' ? 'Nominativo della parte coincidente'
        : 'Riscontro anagrafico non disponibile'
  const documentoPst = riscontriPst.length === 1 ? riscontriPst[0] : null
  const numeroDocumentoPst = asText(documentoPst?.numero_fascicolo || documentoPst?.numeroFascicolo).replace(/^0+(?=\d)/, '')
  const annoDocumentoPst = asText(documentoPst?.anno_fascicolo || documentoPst?.annoFascicolo)
  const metadatiPstDiscordanti = Boolean(
    riscontroPst.metadati_documento_discordanti === true
    || (numeroDocumentoPst && numeroDocumentoPst !== asText(identitaVerificaPst.numero).replace(/^0+(?=\d)/, ''))
    || (annoDocumentoPst && annoDocumentoPst !== asText(identitaVerificaPst.anno)),
  )
  const downloadArchivio = asText(riscontroPst.download_archivio)
  const confrontaPdfPst = async () => {
    if (!documentoPst || !selection || !downloadArchivio || metadatiPstDiscordanti || riscontroClientePst === 'discordante') return
    setBusy('confronto-pdf')
    setConfrontoPdfPst('Confronto dei PDF in corso…')
    try {
      const risultato = await confrontaOriginalePst(
        downloadArchivio,
        targetDocument.idDocumento,
        () => downloadPstDocumentsFromSigner([documentoPst], selection.raw, true),
        asText(riscontroPst.confronta_p7m),
      )
      const originale = risultato.p7m ? 'il PDF contenuto nella busta ministeriale P7M' : 'il PDF ministeriale'
      const esito = risultato.identici ? 'coincidono byte per byte' : 'hanno contenuti binari diversi'
      const firma = risultato.p7m ? {
        assente: ' La busta P7M esterna non contiene firmatari.',
        integrita_verificata: ' Integrità crittografica della firma della busta esterna verificata. Catena di fiducia non verificata.',
        non_confermata: ' Integrità della firma della busta esterna non confermata.',
      }[risultato.firmaBusta] : ''
      setConfrontoPdfPst(`Il PDF archiviato e ${originale} ${esito}.${firma}`)
    } catch (error: unknown) {
      setConfrontoPdfPst(asText(error instanceof Error ? error.message : error, 'Confronto dei PDF non completato.'))
    } finally {
      setImportProgress((current) => ({ ...current, active: false }))
      setBusy('')
    }
  }
  const retryEvents = localEvents.filter((item) => item.portal === portal).slice(0, 3)
  const previewRecovered = Boolean(Object.keys(preview).length || previewCount(preview, 'documenti') || previewCount(preview, 'eventi'))
  const visibleRetryEvents = previewRecovered || files.length || Object.keys(importResult).length ? [] : retryEvents
  const acquisitionEyebrow = isPatAcquisition ? 'PAT / SIGA · consegna ufficiale assistita' : `${portalLabel(portal)} · Acquisizione guidata`
  const acquisitionTitle = verificaPst ? 'Verifica PolisWeb in sola lettura' : isPatAcquisition ? 'Consegna finale PAT / SIGA e rientro ricevute' : `Importa pratica da ${portalLabel(portal)}`
  const acquisitionLead = verificaPst
    ? 'Consulta il fascicolo tramite Local Signer e controlla i riferimenti restituiti da PolisWeb.'
    : isPatAcquisition
    ? 'IUSENTRA prepara fascicolo, modulo, PDF dati, allegati e controlli nella pagina PAT. Qui si apre la sessione ufficiale SIGA solo per consegnare il deposito e riportare nel fascicolo ricevute, riepiloghi e comunicazioni.'
    : 'Ricerca, verifica e acquisizione guidata del fascicolo telematico. Credenziali, token e sessione restano sul portale ufficiale o sul Local Signer del PC.'
  const assistantOpenLabel = isPatAcquisition ? 'Apri SIGA per consegna finale' : 'Sessione IUSENTRA'
  const assistantCollectLabel = isPatAcquisition ? 'Importa ricevute SIGA' : 'Raccogli file nel software'
  const manualFilesTitle = isPatAcquisition ? 'Ricevute e file SIGA raccolti' : 'File già raccolti'
  const manualFilesHelp = isPatAcquisition
    ? 'Aggiungi ricevute, riepilogo deposito, modulo PDF, allegati firmati, comunicazioni di cortesia o file esportati dalla sessione ufficiale.'
    : 'Aggiungi ZIP, PDF, XML, EML o altri file ufficiali ottenuti dal portale.'
  const mappingSummaryLabel = mapping.mode === 'create_new'
    ? isPatAcquisition ? 'Crea nuovo fascicolo IUSENTRA' : 'Crea nuova pratica'
    : isPatAcquisition ? 'Collega a fascicolo IUSENTRA' : 'Usa pratica esistente'

  return (
    <section className="iu-tel-acquisition" id="wizard-acquisizione">
      <header className="iu-tel-acquisition__head">
        <div>
          <span><Download size={16}/> {acquisitionEyebrow}</span>
          <h2>{acquisitionTitle}</h2>
          <p>{acquisitionLead}</p>
        </div>
        <aside>
          <strong>Step {step}/7</strong>
          <span>{busy ? 'Operazione in corso...' : currentStep.help}</span>
          {portalUsesOfficialAssistant ? (
            <button type="button" disabled={busy === 'assistant'} onClick={startAssistantSession}>
              <ExternalLink size={14}/> {assistantOpenLabel}
            </button>
          ) : null}
          {official && !portalUsesOfficialAssistant ? <a href={official} target="_blank" rel="noreferrer"><ExternalLink size={14}/> Portale ufficiale</a> : null}
          <button
            type="button"
            className="iu-tel-acquisition__fullscreen-toggle"
            aria-controls="acquisition-workspace"
            aria-pressed={isAcquisitionFullscreen}
            onClick={() => setIsAcquisitionFullscreen((current) => !current)}
          >
            <MonitorCheck size={14}/>
            {isAcquisitionFullscreen ? 'Mostra riepilogo' : 'Schermo intero'}
          </button>
        </aside>
      </header>

      <div className="iu-tel-acquisition__steps" aria-label="Passaggi acquisizione">
        {visibleSteps.map((item) => (
          <button
            type="button"
            className={step === item.id ? 'is-active' : step > item.id ? 'is-done' : ''}
            onClick={() => setStep(item.id)}
            key={item.id}
            aria-current={step === item.id ? 'step' : undefined}
          >
            <span>{item.id}</span>
            <strong>{item.label}</strong>
            <small>{item.help}</small>
          </button>
        ))}
      </div>

      {message ? <div className="iu-tel-acquisition__message"><AlertTriangle size={17}/>{message}</div> : null}
      <AcquisitionProgressView progress={importProgress} />

      {targetDocument.singleDocument ? (
        <div className="iu-tel-acquisition__target">
          <FileText size={18}/>
          <div>
            <strong>{targetDocument.pecId ? "Acquisizione mirata da PEC dell’ufficio" : "Acquisizione mirata del documento"}</strong>
            <span>
              {targetDocument.pecId ? "La PEC ha indicato il provvedimento" : "Documento selezionato"}
              {targetDocument.documento ? <b> {targetDocument.documento}</b> : ' da notificare'}.
              Il portale è già compilato con ufficio, R.G. e fascicolo: procedi con l'avvocato allo scaricamento del solo documento e collegalo ai Documenti e atti.
            </span>
            <small>
              {targetDocument.pecId ? `PEC: ${targetDocument.pecId}. ` : ''}
              {targetDocument.hash ? `Hash comunicato: ${targetDocument.hash.slice(0, 12)}... ` : ''}
              {targetDocument.nonDuplicare ? 'IUSENTRA evita duplicati già presenti nel fascicolo.' : 'Controlla i documenti già presenti prima di importare.'}
            </small>
          </div>
        </div>
      ) : null}

      <div className={`iu-tel-acquisition__grid${isAcquisitionFullscreen ? ' is-fullscreen' : ''}`} id="acquisition-workspace">
        <div className="iu-tel-acquisition__main">
          {step === 1 ? (
            <Panel
              title={isPatAcquisition ? 'Step 1 - Accesso al Portale Avvocato / SIGA' : 'Step 1 - Accesso'}
              subtitle={isPatAcquisition ? 'Sessione ufficiale con SPID, CIE o CNS e controllo Local Signer del PC' : 'Stato tecnico del canale autorizzato'}
              icon={<MonitorCheck size={17}/>}
            >
              <div className="iu-tel-acq-status">
                <span><strong>Canale</strong>{portalLabel(portal)}</span>
                <span><strong>Stato</strong>{asText(status.status_text || status.label || status.mode, 'Da verificare')}</span>
                <span><strong>Local Signer</strong>{localSigner.unsupported ? 'Solo desktop' : localSigner.outdated ? 'Da aggiornare' : localSigner.ok ? 'Rilevato sul PC' : 'Da verificare dal PC'}</span>
                <button type="button" disabled={localSigner.checking || localSigner.unsupported} onClick={() => checkLocalSigner(false, { verifyPstDevice: true })}>
                  <RefreshCw size={15}/> {localSigner.checking ? 'Verifica...' : 'Verifica Local Signer'}
                </button>
              </div>
              <div className={`iu-tel-local-signer-card ${localSigner.outdated ? 'is-warning' : localSigner.ok ? 'is-ok' : 'is-missing'}`}>
                <ShieldCheck size={18}/>
                <div>
                  <strong>{localSigner.unsupported ? 'Disponibile solo su desktop' : localSigner.outdated ? 'Aggiornamento richiesto' : localSigner.ok ? 'Local Signer raggiungibile' : 'Controllo locale richiesto'}</strong>
                  <span>{localSigner.message}</span>
                  <small>
                    Servizio locale IUSENTRA sul PC in uso
                    {data.localSigner.latestVersion ? ` - ultima versione ${data.localSigner.latestVersion}` : ''}
                    {localSigner.version ? ` - rilevata ${localSigner.version}` : ''}
                    {localSigner.tokenLabel ? ` - token ${localSigner.tokenLabel}` : ''}
                  </small>
                </div>
              </div>
              <div className="iu-tel-acq-actions">
                <button type="button" disabled={localSigner.unsupported} onClick={() => checkLocalSigner(true, { verifyPstDevice: true })}><RefreshCw size={15}/> Avvia e verifica</button>
                {localSigner.unsupported ? null : <button type="button" disabled={localSigner.checking} onClick={updateLocalSignerAutomatically}><Download size={15}/> Aggiorna automaticamente</button>}
                {localSigner.unsupported ? null : <a href={localSignerInstallHref(data)}><Download size={15}/> Installa o aggiorna</a>}
                <button type="button" disabled={localSigner.unsupported} onClick={() => setStep(2)}><ArrowRight size={15}/> {isPatAcquisition ? 'Vai alla consegna SIGA' : 'Vai alla ricerca'}</button>
              </div>
              {portalUsesOfficialAssistant ? (
                <div className={`iu-tel-local-signer-card ${assistantSession?.local_connector_available ? 'is-ok' : 'is-missing'}`}>
                  <MonitorCheck size={18}/>
                  <div>
                    <strong>{assistantMonitoring ? 'Monitor download attivo' : assistantSession ? 'Sessione assistita pronta' : 'Sessione assistita portale'}</strong>
                    <span>{assistantSession?.message || (isPatAcquisition ? 'Il portale SIGA non viene incastrato in iframe: IUSENTRA apre una sessione ufficiale assistita dal Local Connector, poi raccoglie solo i file autorizzati dall’avvocato.' : 'IUSENTRA apre una sessione locale assistita, raccoglie i file ufficiali e li importa nel fascicolo interno scelto.')}</span>
                    <small>{assistantSession?.downloaded_files?.length ? `${assistantSession.downloaded_files.length} file raccolti` : isPatAcquisition ? 'Nessuna ricevuta SIGA ancora raccolta' : 'Nessun file ufficiale ancora raccolto'}</small>
                  </div>
                  <div className="iu-tel-acq-actions">
                    <button type="button" disabled={busy === 'assistant'} onClick={startAssistantSession}><ExternalLink size={15}/> {assistantOpenLabel}</button>
                    <button type="button" disabled={!assistantSession?.session_id || busy === 'assistant'} onClick={() => collectAssistantDownloads(false)}><Download size={15}/> {assistantCollectLabel}</button>
                    <button type="button" disabled={!assistantSession?.session_id || busy === 'assistant'} onClick={closeAssistantSession}><CheckCircle2 size={15}/> Chiudi sessione</button>
                  </div>
                </div>
              ) : null}
            </Panel>
          ) : null}

          {step === 2 ? (
            <Panel
              title={isPatAcquisition ? 'Step 2 - Deposito sul SIGA' : portalUsesOfficialAssistant ? 'Step 2 - Dati di riferimento' : 'Step 2 - Ricerca fascicolo'}
              subtitle={isPatAcquisition ? 'Usa Depositi, Nuovo deposito o Deposito telematico con modulo e allegati preparati in IUSENTRA' : portalUsesOfficialAssistant ? 'La ricerca resta nella sessione assistita IUSENTRA' : "Cerca l'ufficio mentre scrivi e usa i filtri del portale"}
              icon={<Search size={17}/>}
            >
              {portalUsesOfficialAssistant ? (
                <div className="iu-tel-local-signer-inline">
                  <MonitorCheck size={16}/>
                  <span>{isPatAcquisition ? 'Prima completa la procedura PAT dentro IUSENTRA. Nella sessione SIGA fai solo la consegna ufficiale e poi rientri con ricevute, riepilogo e comunicazioni.' : 'Per questo canale la consultazione avviene nella sessione locale assistita. Qui puoi completare i dati utili, poi importare file o dati autorizzati nel fascicolo interno.'}</span>
                  <button type="button" disabled={busy === 'assistant'} onClick={startAssistantSession}>{assistantOpenLabel}</button>
                </div>
              ) : null}
              {portalNeedsLocalSigner && !localSignerDesktopSupported ? (
                <div className="iu-tel-local-signer-inline">
                  <ShieldCheck size={16}/>
                  <span>Local Signer è disponibile solo da PC desktop Windows, macOS o Linux. Da mobile o tablet il controllo non viene eseguito.</span>
                </div>
              ) : requiresBrowserLocalSigner && localSigner.outdated ? (
                <div className="iu-tel-local-signer-inline">
                  <ShieldCheck size={16}/>
                  <span>È disponibile una nuova versione del Local Signer. IUSENTRA può aggiornarla automaticamente dal pacchetto ufficiale.</span>
                  <button type="button" disabled={localSigner.checking} onClick={updateLocalSignerAutomatically}>
                    {localSigner.checking ? 'Aggiornamento...' : 'Aggiorna automaticamente'}
                  </button>
                </div>
              ) : requiresBrowserLocalSigner && localSigner.checked && !localSigner.ok ? (
                <div className="iu-tel-local-signer-inline">
                  <ShieldCheck size={16}/>
                  <span>Local Signer non raggiungibile sul PC. Avvialo dal pacchetto installato e ripeti la ricerca.</span>
                  <button type="button" disabled={localSigner.checking} onClick={() => checkLocalSigner(true, { verifyPstDevice: true })}>
                    {localSigner.checking ? 'Verifica...' : 'Avvia e verifica'}
                  </button>
                </div>
              ) : portal === 'pst' && localSignerDesktopSupported ? (
                <div className="iu-tel-local-signer-inline" role="status">
                  <ShieldCheck size={16}/>
                  <span>{localSigner.message}</span>
                  <button type="button" disabled={localSigner.checking} onClick={() => checkLocalSigner(false, { verifyPstDevice: true })}>
                    {localSigner.checking ? 'Verifica...' : 'Verifica smart card'}
                  </button>
                </div>
              ) : null}
              <div className="iu-tel-acq-form">
                <label className="iu-tel-acq-form__wide">
                  <span>{isPatAcquisition ? 'Sede PAT / SIGA' : 'Ufficio giudiziario'}</span>
                  <div className="iu-tel-acq-office-search">
                    <input
                      value={query.ufficio}
                      onChange={(event) => {
                        const nextOffice = event.currentTarget.value
                        setQuery((current) => ({
                          ...current,
                          ufficio: nextOffice,
                          ufficioCodice: '',
                          ufficioNome: '',
                        }))
                      }}
                      placeholder={isPatAcquisition ? 'Es. TAR Lazio - Roma, Consiglio di Stato, CGARS' : 'Cerca mentre scrivi: es. Tribunale di Vibo Valentia'}
                      autoComplete="off"
                    />
                    <select value={officeTypeFilter} onChange={(event) => setOfficeTypeFilter(event.currentTarget.value)} aria-label="Filtra tipo ufficio">
                      {officeTypes.map((type) => <option key={type} value={type}>{type === 'tutti' ? 'Tutti gli uffici' : officeTypeLabel(type)}</option>)}
                    </select>
                  </div>
                  <div className="iu-tel-acq-office-results" aria-live="polite">
                    {query.ufficio.trim().length < 2 ? (
                      <span>Scrivi almeno 2 caratteri per cercare nel catalogo uffici importato.</span>
                    ) : officeMatches.length ? (
                      officeMatches.map((office) => (
                        <button type="button" key={office.id} onClick={() => selectOffice(office)} className={selectedOfficeMatches(office) ? 'is-selected' : ''}>
                          <strong>{office.nome}</strong>
                          <small>{officeSuggestionDetails(office)}</small>
                        </button>
                      ))
                    ) : portal === 'pst' && selectedPstOffices.length ? null : (
                      <span>Nessun ufficio trovato nel catalogo importato. Prova con comune, distretto, codice o tipo ufficio.</span>
                    )}
                  </div>
                  {portal === 'pst' && selectedPstOffices.length ? (
                    <div className="iu-tel-acq-selected-offices" aria-label="Uffici PST selezionati">
                      <strong>Uffici nella ricerca ({selectedPstOffices.length}/20)</strong>
                      <span>Le richieste sono eseguite una alla volta con il medesimo certificato PST.</span>
                      <div>
                        {selectedPstOffices.map((office) => (
                          <button type="button" key={office.codice} onClick={() => removePstOffice(office.codice)}>
                            {office.nome || office.codice} <span aria-hidden="true">×</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </label>
                <label><span>{portal === 'pst' ? 'Numero R.G.' : 'Numero'}</span><input value={query.numero} onChange={(event) => updateQuery('numero', event.currentTarget.value)} placeholder={portal === 'pst' ? 'Es. 466' : 'Es. 466'}/></label>
                <label><span>{portal === 'pst' ? 'Anno R.G.' : 'Anno'}</span><input value={query.anno} onChange={(event) => updateQuery('anno', event.currentTarget.value)} inputMode="numeric"/></label>
                {portal === 'pst' ? (
                  <label>
                    <span>Ruolo nel PolisWeb</span>
                    <select value={query.ruoloPolisweb} onChange={(event) => updateQuery('ruoloPolisweb', event.currentTarget.value)}>
                      {PST_ROLE_OPTIONS.map((role) => <option key={role.code} value={role.code}>{role.label}</option>)}
                    </select>
                  </label>
                ) : (
                  <label>
                  <span>{isPatAcquisition ? 'Tipologia deposito PAT' : 'Tabella ministeriale'}</span>
                  <select
                    value={ministerialSchemaFromQuery(query)}
                    onChange={(event) => {
                      const schema = event.currentTarget.value
                      applyMinisterialSchema(schema)
                    }}
                  >
                    {isPatAcquisition ? (
                      <>
                        <option value="">Da modulo preparato in IUSENTRA</option>
                        <option value="ricorso">Ricorso</option>
                        <option value="atto successivo">Atto successivo</option>
                        <option value="richiesta segreteria">Richiesta alla segreteria</option>
                        <option value="istanza ante causam">Istanza ante causam</option>
                        <option value="ausiliari">Ausiliari del giudice e parti non rituali</option>
                        <option value="rimborso contributo unificato">Rimborso contributo unificato</option>
                      </>
                    ) : (
                      <>
                        <option value="">Automatica</option>
                        <option value="civile">Civile ordinario</option>
                        <option value="lavoro">Lavoro e previdenza</option>
                        <option value="volontaria">Volontaria giurisdizione</option>
                        <option value="minori">Minorenni</option>
                        <option value="esecuzioni mobiliari">Esecuzioni mobiliari</option>
                        <option value="esecuzioni immobiliari">Esecuzioni immobiliari</option>
                        <option value="procedure concorsuali">Procedure concorsuali</option>
                        <option value="giudice di pace">Giudice di Pace</option>
                        <option value="cassazione civile">Cassazione civile</option>
                        <option value="cassazione penale">Cassazione penale</option>
                      </>
                    )}
                  </select>
                  </label>
                )}
                <label><span>Parte assistita</span><input value={query.assistito} onChange={(event) => updateQuery('assistito', event.currentTarget.value)} placeholder={isPatAcquisition ? 'Ricorrente, istante o richiedente' : 'Cliente, imputato, ricorrente...'}/></label>
                <label><span>Controparte</span><input value={query.controparte} onChange={(event) => updateQuery('controparte', event.currentTarget.value)} placeholder={isPatAcquisition ? 'Amministrazione resistente o controinteressato' : 'Controparte, resistente, parte offesa...'}/></label>
                <label><span>CF / P.IVA</span><input value={query.cf} onChange={(event) => updateQuery('cf', event.currentTarget.value)} placeholder="Codice fiscale o partita IVA"/></label>
                {portal !== 'pst' ? <label className="iu-tel-acq-form__wide"><span>Oggetto / materia</span><input value={query.oggetto} onChange={(event) => updateQuery('oggetto', event.currentTarget.value)} placeholder={isPatAcquisition ? 'Materia amministrativa, oggetto ricorso o istanza' : 'Oggetto, materia, reato, rito...'}/></label> : null}
              </div>
              <div className="iu-tel-acq-actions">
                <button type="button" disabled={busy === 'search' || portalUsesOfficialAssistant || (portalNeedsLocalSigner && !localSignerDesktopSupported) || (portal === 'pst' && pstSchemaHintPending)} onClick={runSearch}><Search size={15}/> {portalUsesOfficialAssistant ? 'Ricerca nella sessione assistita' : (pstHasYearSearch() ? 'Cerca fascicoli' : 'Cerca fascicolo')}</button>
                <button type="button" disabled={!selection || busy === 'preview' || portalUsesOfficialAssistant} onClick={() => runPreview()}><FileText size={15}/> Carica anteprima</button>
                {portalUsesOfficialAssistant ? <button type="button" onClick={() => setStep(isPatAcquisition ? 3 : 4)}><ArrowRight size={15}/> {isPatAcquisition ? 'Vai al rientro ricevute' : 'Vai ai file raccolti'}</button> : null}
              </div>
              <div className="iu-tel-acq-results">
                {results.map((result) => {
                  return (
                  <button type="button" className={selection?.id === result.id ? 'is-selected' : ''} onClick={() => {
                    setSelection(result)
                    applyAutomaticDestination(result)
                    setPreview({})
                    setFiles([])
                    setSelectedDocumentKeys([])
                    setDocumentDownloadModes({})
                    setSelectedPartyKeys([])
                    setPartyClassifications({})
                    setSelectedEventKeys([])
                    setEventClassifications({})
                    invalidateImportCheck()
                    if (portal === 'pst' && pstHasYearSearch()) void runPreview(result)
                  }} key={result.id}>
                    <strong>{result.title}</strong>
                    <span>{result.subtitle}</span>
                    <em>{acquisitionResultLocalTargetId(result)
                      ? 'Già presente - verrà aggiornato'
                      : `${result.badge}${result.meta ? ` - ${result.meta}` : ''}`}</em>
                  </button>
                  )
                })}
              </div>
            </Panel>
          ) : null}

          {step === 3 && isPatAcquisition ? (
            <Panel title="Step 3 - Rientro ricevute SIGA" subtitle="Raccogli deposito, ricevute e comunicazioni ufficiali dopo la consegna" icon={<FileCheck2 size={17}/>}>
              <div className="iu-tel-acq-step-brief">
                <FileCheck2 size={18}/>
                <div>
                  <strong>Il portale è la fase finale, non il punto di partenza</strong>
                  <span>Dopo l’invio nel SIGA, importa nel software il riepilogo deposito, le ricevute, il modulo usato, gli allegati firmati e le eventuali comunicazioni di cortesia.</span>
                </div>
              </div>
              <section className="iu-tel-acq-fieldset">
                <header>
                  <strong>File ufficiali attesi</strong>
                  <span>Questa lista deriva dal manuale del Portale Avvocato e dalla logica operativa PAT.</span>
                </header>
                <div className="iu-tel-acq-documents">
                  {[
                    'Riepilogo o ricevuta deposito SIGA',
                    'Modulo PDF di deposito compilato',
                    'Atto principale e allegati firmati quando richiesto',
                    'Comunicazioni di cortesia o stato deposito',
                    'Eventuali provvedimenti o file consultati dal fascicolo',
                  ].map((label) => (
                    <article key={label}>
                      <FileText size={15}/>
                      <div>
                        <strong>{label}</strong>
                        <small>Da collegare al fascicolo IUSENTRA prima della registrazione finale.</small>
                      </div>
                    </article>
                  ))}
                </div>
              </section>
              <div className="iu-tel-acq-actions">
                <button type="button" disabled={busy === 'assistant'} onClick={startAssistantSession}><ExternalLink size={15}/> {assistantOpenLabel}</button>
                <button type="button" disabled={!assistantSession?.session_id || busy === 'assistant'} onClick={() => collectAssistantDownloads(false)}><Download size={15}/> {assistantCollectLabel}</button>
                <button type="button" onClick={() => setStep(4)}><ArrowRight size={15}/> Vai ai file ufficiali</button>
              </div>
            </Panel>
          ) : null}

          {step === 3 && !isPatAcquisition ? (
            <Panel title="Step 3 - Anteprima" subtitle="Verifica i dati trovati prima della selezione" icon={<FileCheck2 size={17}/>}>
              {Object.keys(preview).length ? (
                <>
                  {verificaPst ? (
                    rgRiscontratoPst ? (
                      <div className="iu-tel-acq-note">
                        <p>{[
                          `R.G. ${rgRiscontratoPst}`,
                          asText(procedimentoPst.ufficio),
                          asText(procedimentoPst.codice_ufficio),
                          asText(procedimentoPst.registro),
                          asText(procedimentoPst.sub_procedimento) ? `Subprocedimento ${asText(procedimentoPst.sub_procedimento)}` : '',
                        ].filter(Boolean).join(' · ')}</p>
                        <p role="status">{testoClientePst}</p>
                      </div>
                    ) : <p className="iu-tel-acq-note" role="status">Identità del procedimento da riscontrare. Seleziona un risultato con ufficio e R.G. corrispondenti.</p>
                  ) : null}
                  {verificaPst && targetDocument.idDocumento ? (
                    <div className="iu-tel-acq-note">
                      <p>
                        {!riscontroClientePst ? 'Riscontro del catalogo non disponibile'
                          : riscontroClientePst === 'discordante' ? 'Riscontro della sentenza sospeso per discordanza anagrafica'
                            : riscontroPst.deposito_documento_discordante === true ? 'Identificativo trovato con dati di deposito discordanti'
                            : metadatiPstDiscordanti ? 'Identificativo trovato con riferimenti del procedimento discordanti'
                          : numeroDocumentoPst && annoDocumentoPst ? 'Identificativo, numero e anno R.G. coincidono nel catalogo'
                            : documentoPst ? 'Identificativo trovato nel catalogo PolisWeb'
                              : riscontriPst.length > 1 ? 'Identificativo presente in più voci'
                                : 'Identificativo assente nel catalogo restituito'} · {targetDocument.idDocumento}
                      </p>
                      {documentoPst && riscontroClientePst !== 'discordante' ? <p>{[
                        rawPreviewDocumentTitle(documentoPst),
                        asText(documentoPst.tipo_atto || documentoPst.tipo),
                        asText(documentoPst.data_deposito || documentoPst.dataDeposito),
                      ].filter(Boolean).join(' · ')}</p> : null}
                      <p role="status">{confrontoPdfPst || 'Confronto dei byte del PDF non eseguito.'}</p>
                      {downloadArchivio && documentoPst && !metadatiPstDiscordanti && riscontroClientePst !== 'discordante' ? (
                        <button type="button" disabled={Boolean(busy)} onClick={() => void confrontaPdfPst()}>
                          Confronta con il PDF ministeriale
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                  {!verificaPst ? <>
                  <div className="iu-tel-acq-preview">
                    <article><span>Procedimento</span><strong>{asText(identity.numero_rg || identity.rg || identity.numero || selection?.title, 'n.d.')}</strong><small>{asText(identity.ufficio_nome || identity.ufficio || identity.tribunale || identity.court, 'Ufficio non indicato')}</small></article>
                    <article><span>Parti</span><strong>{previewPartyMetric(preview, previewParties)}</strong><small>{previewPartyCountLabel(preview, previewParties)}</small></article>
                    <article><span>Documenti</span><strong>{previewCount(preview, 'documenti')}</strong><small>{previewCount(preview, 'depositi')} buste o gruppi</small></article>
                    <article><span>Eventi</span><strong>{previewCount(preview, 'eventi')}</strong><small>Cronologia importabile</small></article>
                    <article>
                      <span>Scadenziario</span>
                      <strong>{structuredHearingLabel ? 'Data ministeriale' : deadlineSourceDocuments.length ? `${deadlineSourceDocuments.length} fonte` : 'Non esposta'}</strong>
                      <small>{structuredHearingLabel || (deadlineSourceDocuments[0] ? previewDocumentTitle(deadlineSourceDocuments[0], 0) : 'Nessuna data strutturata')}</small>
                    </article>
                  </div>
                  <div className="iu-tel-acq-detail-grid">
                    <section>
                      <header><FileText size={16}/><strong>Dati fascicolo</strong></header>
                      <dl>
                        {identityRows.map(([label, value]) => (
                          <div key={label}>
                            <dt>{label}</dt>
                            <dd>{value}</dd>
                          </div>
                        ))}
                      </dl>
                    </section>
                    <section>
                      <header><BadgeCheck size={16}/><strong>Parti</strong></header>
                      <div className="iu-tel-acq-list">
                        {previewParties.length ? previewParties.map((name) => <span key={name}>{name}</span>) : <em>Nessuna parte indicata nell'anteprima.</em>}
                      </div>
                    </section>
                    <section className="iu-tel-acq-detail-grid__wide">
                      <header><Clock3 size={16}/><strong>Scadenziario</strong></header>
                      {structuredHearingLabel ? (
                        <p className="iu-tel-acq-note">Il portale espone una data strutturata: IUSENTRA userà {structuredHearingLabel} per udienza e scadenziario.</p>
                      ) : deadlineSourceDocuments.length ? (
                        <div className="iu-tel-acq-documents">
                          <p className="iu-tel-acq-note">Il portale non espone una prossima udienza strutturata. IUSENTRA userà questi documenti fonte dopo lo scarico, senza creare scadenze non verificate.</p>
                          {deadlineSourceDocuments.slice(0, 6).map((doc, index) => (
                            <article key={`${previewDocumentTitle(doc, index)}-deadline-${index}`}>
                              <Clock3 size={15}/>
                              <div>
                                <strong>{previewDocumentTitle(doc, index)}</strong>
                                <small>{[asText(doc.motivo), previewDocumentMeta(doc)].filter(Boolean).join(' - ') || 'Documento fonte per termine o udienza'}</small>
                              </div>
                              <Badge tone="warning">Fonte</Badge>
                            </article>
                          ))}
                        </div>
                      ) : (
                        <p className="iu-tel-acq-note">Il portale non espone una prossima udienza e il catalogo non indica documenti fonte riconoscibili per termini o udienze.</p>
                      )}
                    </section>
                    <section className="iu-tel-acq-detail-grid__wide">
                      <header><FileCheck2 size={16}/><strong>Documenti nel fascicolo · {previewCatalogDocuments.length}</strong></header>
                      <div className="iu-tel-acq-documents">
                        {previewCatalogDocuments.length ? previewCatalogDocuments.map((doc, index) => (
                          <article key={`${previewDocumentTitle(doc, index)}-${index}`}>
                            <FileText size={15}/>
                            <div>
                              <strong>{previewDocumentTitle(doc, index)}</strong>
                              <small>{previewDocumentMeta(doc) || 'Metadati documento non indicati'}</small>
                            </div>
                          </article>
                        )) : <em>Nessun documento disponibile nell'anteprima.</em>}
                      </div>
                    </section>
                    <section className="iu-tel-acq-detail-grid__wide">
                      <header><ClipboardCheck size={16}/><strong>Cronologia</strong></header>
                      <div className="iu-tel-acq-timeline">
                        {previewTimeline.length ? previewTimeline.slice(0, 10).map((event, index) => (
                          <article key={`${asText(event.id || event.evento_uid || event.label, 'evento')}-${index}`}>
                            <strong>{asText(event.label || event.tipo || event.tipo_atto || event.oggetto, 'Evento')}</strong>
                            <small>{italianDate(event.data || event.data_evento || event.data_udienza || event.data_deposito)}{asText(event.descrizione || event.stato) ? ` - ${asText(event.descrizione || event.stato)}` : ''}</small>
                          </article>
                        )) : <em>Nessun evento indicato nell'anteprima.</em>}
                      </div>
                    </section>
                  </div>
                  </> : null}
                </>
              ) : <p className="iu-empty">Carica l'anteprima dopo aver selezionato il fascicolo.</p>}
              {!verificaPst ? (
                <div className="iu-tel-acq-actions">
                  <button type="button" disabled={!Object.keys(preview).length} onClick={() => setStep(4)}><ArrowRight size={15}/> Scegli cosa scaricare</button>
                </div>
              ) : null}
            </Panel>
          ) : null}

          {!verificaPst && step === 4 ? (
            <Panel
              title={isPatAcquisition ? 'Step 4 - File ufficiali da registrare' : 'Step 4 - Cosa scaricare'}
              subtitle={isPatAcquisition ? 'Ricevute, riepilogo, modulo PDF e allegati raccolti dalla sessione SIGA' : 'Prepara i contenuti PST prima della destinazione'}
              icon={<ClipboardCheck size={17}/>}
            >
              <div className="iu-tel-acq-step-brief">
                <ClipboardCheck size={18}/>
                <div>
                  <strong>{isPatAcquisition ? 'Registrazione separata dalla consegna ufficiale' : "Scarico separato dall'importazione finale"}</strong>
                  <span>{isPatAcquisition ? 'La consegna avviene nel SIGA; IUSENTRA registra prove, ricevute e file ufficiali nel fascicolo interno dopo il rientro.' : 'Questo passaggio prepara documenti e dati. Il fascicolo interno si conferma nello Step 5, poi lo Step 7 registra tutto nel fascicolo.'}</span>
                </div>
              </div>
              <section className="iu-tel-acq-fieldset">
                <header>
                  <strong>{isPatAcquisition ? 'Dati PAT da collegare' : 'Dati da portare nel fascicolo'}</strong>
                  <span>{isPatAcquisition ? 'Seleziona cosa deve entrare nel fascicolo IUSENTRA dopo la consegna SIGA.' : 'Seleziona le famiglie di dati che verranno importate dopo la verifica.'}</span>
                </header>
                <div className="iu-tel-acq-switches">
                  <label><input type="checkbox" disabled={targetDocument.singleDocument} checked={options.importa_documenti} onChange={(event) => {
                    const checked = event.currentTarget.checked
                    updateOption('importa_documenti', checked)
                    if (checked && previewDocumentKeys.length && !selectedDocumentKeys.length) setSelectedDocumentKeys(previewDocumentKeys)
                    if (!checked) setSelectedDocumentKeys([])
                  }}/><span><strong>{isPatAcquisition ? 'Documenti PAT ufficiali' : 'Documenti del fascicolo'}</strong><small>{isPatAcquisition ? 'Registra ricevute, modulo, riepilogo e allegati come documenti del fascicolo.' : 'Scarica e registra i file selezionati come documenti e atti.'}</small></span></label>
                  <label><input type="checkbox" disabled={targetDocument.singleDocument} checked={options.importa_eventi} onChange={(event) => updateOption('importa_eventi', event.currentTarget.checked)}/><span><strong>{isPatAcquisition ? 'Stato deposito' : 'Eventi di cancelleria'}</strong><small>{targetDocument.singleDocument ? 'Esclusi: il presidio acquisisce soltanto il provvedimento originale.' : isPatAcquisition ? 'Annota deposito inviato, depositato, rifiutato o in elaborazione se esposto dal SIGA.' : 'Porta nel fascicolo la cronologia disponibile dal portale.'}</small></span></label>
                  <label><input type="checkbox" disabled={targetDocument.singleDocument} checked={options.importa_scadenze} onChange={(event) => updateOption('importa_scadenze', event.currentTarget.checked)}/><span><strong>Scadenziario</strong><small>{targetDocument.singleDocument ? 'Escluso: la scadenza esistente verrà collegata all’originale senza crearne una nuova.' : isPatAcquisition ? 'Crea scadenze solo da date ufficiali o documenti fonte verificati.' : 'Usa date ministeriali o documenti fonte senza creare scadenze non verificate.'}</small></span></label>
                  <label><input type="checkbox" disabled={targetDocument.singleDocument} checked={options.importa_parti} onChange={(event) => updateOption('importa_parti', event.currentTarget.checked)}/><span><strong>Parti</strong><small>{targetDocument.singleDocument ? 'Escluse: restano valide le parti già collegate al fascicolo.' : isPatAcquisition ? 'Collega ricorrenti, resistenti, controinteressati e difensori quando disponibili.' : 'Aggiorna assistito, controparti e dati di ruolo quando esposti.'}</small></span></label>
                </div>
              </section>
              <section className="iu-tel-acq-fieldset">
                <header>
                  <strong>{isPatAcquisition ? 'Conservazione documenti PAT' : 'Formato dei documenti PST'}</strong>
                  <span>{isPatAcquisition ? 'Imposta come archiviare ricevute, riepilogo e file ufficiali SIGA.' : 'Imposta come conservare i file scaricati dal portale.'}</span>
                </header>
                <div className="iu-tel-acq-switches iu-tel-acq-switches--compact">
                  <label><input type="checkbox" disabled={targetDocument.singleDocument} checked={options.scarica_originale_portale} onChange={(event) => updateOption('scarica_originale_portale', event.currentTarget.checked)}/><span><strong>{isPatAcquisition ? 'File ufficiale SIGA' : 'Duplicato informatico'}</strong><small>{targetDocument.singleDocument ? 'Viene acquisito il duplicato ministeriale nativo.' : isPatAcquisition ? 'Conserva il file prodotto dal portale quando rappresenta prova del deposito.' : 'Usalo soltanto quando serve il duplicato ministeriale originale.'}</small></span></label>
                  <label><input type="checkbox" disabled={targetDocument.singleDocument} checked={options.mantieni_albero_originale} onChange={(event) => updateOption('mantieni_albero_originale', event.currentTarget.checked)}/><span><strong>{isPatAcquisition ? 'Cartella PAT ordinata' : 'Struttura originale'}</strong><small>{targetDocument.singleDocument ? 'Esclusa: viene registrato soltanto il file ministeriale originale.' : isPatAcquisition ? 'Mantieni ricevute, moduli, allegati e comunicazioni in una struttura riconoscibile.' : 'Mantieni cartelle e gruppi del PST per buste, allegati e ricevute.'}</small></span></label>
                </div>
              </section>
              {!structuredHearingLabel && deadlineSourceDocuments.length && options.importa_scadenze ? (
                <p className="iu-tel-acq-note">Scadenziario: manca la data ministeriale, quindi verranno usati i documenti fonte selezionati per estrarre termine o udienza dopo lo scarico.</p>
              ) : null}
              {portal === 'pst' ? <p className="iu-tel-acq-note">Default PST: copia di consultazione con annotazioni ministeriali. Imposta la modalità su ogni documento: la scelta è salvata nel fascicolo accanto al file acquisito.</p> : null}
              {portal === 'pst' && previewPartyRows.length ? (
                <section className="iu-tel-acq-fieldset">
                  <header>
                    <strong>Parti da importare: {selectedPreviewParties.length}/{previewPartyRows.length}</strong>
                    <span>Ogni soggetto mantiene la propria tipologia; puoi correggerla prima della registrazione nel fascicolo.</span>
                  </header>
                  <div className="iu-tel-acq-documents iu-tel-acq-documents--selection">
                    {previewPartyRows.map((party, index) => {
                      const partyKey = pstPartySelectionKey(party, index)
                      const selected = options.importa_parti && selectedPartyKeySet.has(partyKey)
                      const classifications = uniquePstValues([
                        asText(partyClassifications[partyKey]),
                        asText(party.tipo || party.ruolo),
                        'Parte',
                        'Assistito',
                        'Controparte',
                        'Difensore',
                        'Terzo',
                      ])
                      const currentClassification = asText(partyClassifications[partyKey] || party.tipo || party.ruolo, 'Parte')
                      return (
                        <article className={selected ? 'is-selected' : 'is-excluded'} key={`${partyKey}-select`}>
                          <label className="iu-tel-acq-doc-check">
                            <input type="checkbox" checked={selected} onChange={(event) => togglePreviewParty(party, index, event.currentTarget.checked)} aria-label={`Seleziona ${previewPartyName(party)}`}/>
                            <BadgeCheck size={15}/>
                          </label>
                          <div>
                            <strong>{previewPartyName(party)}</strong>
                            <small>{asText(party.codice_fiscale || party.cf) || 'Codice fiscale non esposto dal PST'}</small>
                          </div>
                          <label className="iu-tel-acq-item-mode">
                            <span>Tipologia</span>
                            <select value={currentClassification} onChange={(event) => updatePreviewPartyClassification(party, index, event.currentTarget.value)} aria-label={`Tipologia di ${previewPartyName(party)}`}>
                              {classifications.map((classification) => <option value={classification} key={classification}>{classification}</option>)}
                            </select>
                          </label>
                          <Badge tone={selected ? 'success' : 'neutral'}>{selected ? 'Da importare' : 'Esclusa'}</Badge>
                        </article>
                      )
                    })}
                  </div>
                </section>
              ) : null}
              {portal === 'pst' && previewTimelineRows.length ? (
                <section className="iu-tel-acq-fieldset">
                  <header>
                    <strong>Eventi da importare: {previewTimelineRows.filter((row) => selectedEventKeySet.has(pstEventSelectionKey(row))).length}/{previewTimelineRows.length}</strong>
                    <span>Classifica ogni riga prima dell'importazione: udienze, termini e provvedimenti sono gestiti con regole diverse.</span>
                  </header>
                  <div className="iu-tel-acq-documents iu-tel-acq-documents--selection">
                    {previewTimelineRows.map((timelineEvent) => {
                      const eventKey = pstEventSelectionKey(timelineEvent)
                      const selected = options.importa_eventi && selectedEventKeySet.has(eventKey)
                      const classifications = uniquePstValues([
                        asText(eventClassifications[eventKey]),
                        asText(timelineEvent.classificazione_importazione || timelineEvent.tipo || timelineEvent.tipo_atto),
                        ...PST_EVENT_CLASSIFICATIONS,
                      ])
                      const currentClassification = asText(
                        eventClassifications[eventKey] || timelineEvent.classificazione_importazione || timelineEvent.tipo || timelineEvent.tipo_atto,
                        'Evento',
                      )
                      return (
                        <article className={selected ? 'is-selected' : 'is-excluded'} key={`${eventKey}-select`}>
                          <label className="iu-tel-acq-doc-check">
                            <input type="checkbox" checked={selected} onChange={(event) => togglePreviewEvent(timelineEvent, event.currentTarget.checked)} aria-label={`Seleziona ${asText(timelineEvent.label || timelineEvent.tipo || timelineEvent.oggetto, 'evento')}`}/>
                            <Clock3 size={15}/>
                          </label>
                          <div>
                            <strong>{asText(timelineEvent.label || timelineEvent.tipo || timelineEvent.tipo_atto || timelineEvent.oggetto, 'Evento PST')}</strong>
                            <small>{italianDate(timelineEvent.data || timelineEvent.data_evento || timelineEvent.data_udienza || timelineEvent.data_deposito)}</small>
                          </div>
                          <label className="iu-tel-acq-item-mode">
                            <span>Classificazione</span>
                            <select value={currentClassification} onChange={(event) => updatePreviewEventClassification(timelineEvent, event.currentTarget.value)} aria-label="Classificazione evento PST">
                              {classifications.map((classification) => <option value={classification} key={classification}>{classification}</option>)}
                            </select>
                          </label>
                          <Badge tone={selected ? 'success' : 'neutral'}>{selected ? 'Da importare' : 'Escluso'}</Badge>
                        </article>
                      )
                    })}
                  </div>
                </section>
              ) : null}
              {previewDocuments.length ? (
                <>
                  <div className="iu-tel-acq-selection-toolbar">
                    <strong>Documenti da scaricare: {selectedPreviewDocuments.length}/{previewDocuments.length}</strong>
                    <span>{downloadedPstDocumentCount ? `${downloadedPstDocumentCount} già scaricati in questa sessione` : 'Scarico non ancora avviato'}</span>
                    {!targetDocument.singleDocument ? <button type="button" onClick={selectAllPreviewDocuments}><CheckCircle2 size={14}/> Seleziona tutti</button> : null}
                    <button type="button" onClick={clearPreviewDocumentSelection}><ClipboardCheck size={14}/> Nessuno</button>
                    {portal === 'pst' ? (
                      <>
                        <button type="button" disabled={busy === 'download' || !options.importa_documenti || !selectedPreviewDocuments.length} onClick={() => downloadSelectedPstDocuments()}>
                          <Download size={14}/> Scarica selezionati
                        </button>
                        {!targetDocument.singleDocument ? (
                          <button type="button" disabled={busy === 'download'} onClick={() => {
                            selectAllPreviewDocuments()
                            void downloadSelectedPstDocuments(previewDocuments)
                          }}>
                            <Download size={14}/> Scarica tutti
                          </button>
                        ) : null}
                      </>
                    ) : null}
                  </div>
                  {isDocumentRetry ? (
                    <p className="iu-tel-acq-note">
                      {retryDocuments.length && retryPreviewDocumentKeys.length === retryDocuments.length
                        ? (retryPreviewDocumentKeys.length === 1
                          ? 'Ripresa mirata: è selezionato soltanto il documento che non è stato ricevuto dal PST.'
                          : `Ripresa mirata: sono selezionati soltanto i ${retryPreviewDocumentKeys.length} documenti non ricevuti dal PST.`)
                        : retryPreviewDocumentKeys.length
                          ? 'Ripresa parziale: sono selezionati soltanto i documenti identificati con certezza; nessun altro documento verrà sostituito automaticamente.'
                          : 'Ripresa mirata bloccata: manca l’identificativo ufficiale o il documento non è più presente nell’anteprima. Non verrà sostituito automaticamente.'}
                    </p>
                  ) : null}
                  <div className="iu-tel-acq-documents iu-tel-acq-documents--selection">
                    {previewDocuments.map((doc, index) => {
                      const documentKey = pstDocumentSelectionKey(doc, index)
                      const selected = options.importa_documenti && selectedDocumentKeySet.has(documentKey)
                      const downloaded = downloadedPstDocumentKeySet.has(documentKey)
                      return (
                        <article className={selected ? 'is-selected' : 'is-excluded'} key={`${previewDocumentTitle(doc, index)}-select-${index}`}>
                          <label className="iu-tel-acq-doc-check">
                            <input
                              type="checkbox"
                              checked={selected}
                              disabled={targetDocument.singleDocument && !!targetDocument.idDocumento && (targetedPreviewDocumentKeys.length !== 1 || !targetedPreviewDocumentKeys.includes(documentKey))}
                              onChange={(event) => togglePreviewDocument(doc, index, event.currentTarget.checked)}
                              aria-label={`Seleziona ${previewDocumentTitle(doc, index)}`}
                            />
                            <FileText size={15}/>
                          </label>
                          <div>
                            <strong>{previewDocumentTitle(doc, index)}</strong>
                            <small>{previewDocumentMeta(doc) || 'Pronto per lo scaricamento dal PST'}</small>
                          </div>
                          {portal === 'pst' ? (
                            <label className="iu-tel-acq-item-mode">
                              <span>Modalità</span>
                              <select
                                value={resolvedPstDocumentMode(documentDownloadModes, documentKey, options.scarica_originale_portale)}
                                disabled={targetDocument.singleDocument}
                                onChange={(event) => updatePreviewDocumentMode(doc, index, event.currentTarget.value as 'originale' | 'copia')}
                                aria-label={`Modalità di scarico per ${previewDocumentTitle(doc, index)}`}
                              >
                                <option value="copia">Copia informatica</option>
                                <option value="originale">Duplicato informatico</option>
                              </select>
                            </label>
                          ) : null}
                          <Badge tone={downloaded ? 'primary' : selected ? 'success' : 'neutral'}>
                            {downloaded ? 'Scaricato' : selected ? 'Da scaricare' : 'Escluso'}
                          </Badge>
                        </article>
                      )
                    })}
                  </div>
                </>
              ) : null}
              <section className="iu-tel-acq-fieldset">
                <header>
                  <strong>{manualFilesTitle}</strong>
                  <span>{manualFilesHelp}</span>
                </header>
                <label className="iu-tel-acq-file">
                  <span>{isPatAcquisition ? 'Ricevute, PDF, allegati, ZIP o dati autorizzati' : 'File, ZIP o dati autorizzati'}</span>
                  <input type="file" multiple accept={ESTENSIONI_FILE_PORTALE} onChange={onFiles}/>
                </label>
                <label className="iu-tel-acq-file">
                  <span>Oppure l’intera cartella già scaricata dal portale</span>
                  {/* webkitdirectory non è nei tipi di React: lo passa così al browser, che apre la scelta della cartella. */}
                  <input type="file" multiple {...{ webkitdirectory: '' }} onChange={onFiles}/>
                </label>
                <div className="iu-tel-acq-results iu-tel-acq-results--compact">
                  {files.map((file) => <span key={`${file.nome}-${file.contenuto_b64.length}`}>{file.nome}{file.payload_json ? ' - dati autorizzati' : ''}</span>)}
                </div>
              </section>
              <div className="iu-tel-acq-actions">
                <button type="button" onClick={() => setStep(5)}><ArrowRight size={15}/> Vai alla destinazione</button>
              </div>
            </Panel>
          ) : null}

          {!verificaPst && step === 5 ? (
            <Panel
              title={isPatAcquisition ? 'Step 5 - Fascicolo IUSENTRA' : 'Step 5 - Destinazione'}
              subtitle={isPatAcquisition ? 'Collega l’esito SIGA al fascicolo già preparato o crea il fascicolo solo se manca' : 'Crea una nuova pratica o usa un fascicolo locale'}
              icon={<FolderOpen size={17}/>}
            >
              <div className="iu-tel-acq-mapping-mode">
                {mappingModes.map(([value, label, help]) => (
                  <label key={value} className={mapping.mode === value ? 'is-selected' : ''}>
                    <input
                      type="radio"
                      checked={mapping.mode === value}
                      disabled={Boolean(selectedLocalTargetId) && value === 'create_new'}
                      onChange={() => updateMapping('mode', value)}
                    />
                    <strong>{label}</strong>
                    <span>{help}</span>
                  </label>
                ))}
              </div>
              {selectedLocalTargetId ? (
                <div className="iu-tel-local-signer-inline" role="status">
                  <CheckCircle2 size={16}/>
                  <span>
                    Fascicolo già presente: <strong>{asText(selectedLocalMatch.titolo || selectedLocalMatch.title || selection?.title)}</strong>.
                    {' '}I dati nuovi verranno aggiunti senza creare un duplicato.
                  </span>
                </div>
              ) : null}
              <div className="iu-tel-acq-form iu-tel-acq-form--mapping">
                <label><span>Fascicolo locale</span><select value={mapping.target_fascicolo_id} onChange={(event) => updateMapping('target_fascicolo_id', event.currentTarget.value)}>
                  <option value="">Seleziona se necessario</option>
                  {mappingTargetOptions.map((item) => <option value={item.id} key={item.id}>{item.title}</option>)}
                </select></label>
                <label><span>Procedimento</span><input value={mapping.procedimento} onChange={(event) => updateMapping('procedimento', event.currentTarget.value)}/></label>
                <label><span>Materia</span><input value={mapping.materia} onChange={(event) => updateMapping('materia', event.currentTarget.value)}/></label>
                <label><span>Grado</span><input value={mapping.grado} onChange={(event) => updateMapping('grado', event.currentTarget.value)}/></label>
              </div>
              <div className="iu-tel-acq-actions">
                <button type="button" disabled={busy === 'analysis'} onClick={runAnalysis}><ShieldCheck size={15}/> {portalUsesOfficialAssistant ? 'Verifica importazione' : 'Analizza conflitti'}</button>
              </div>
            </Panel>
          ) : null}

          {!verificaPst && step === 6 ? (
            <Panel
              title={isPatAcquisition ? 'Step 6 - Verifica ricevute e allegati' : 'Step 6 - Verifica'}
              subtitle={isPatAcquisition ? 'Controlla esito deposito, file obbligatori e coerenza col fascicolo' : "Blocchi, avvisi e semafori prima dell'import"}
              icon={<ShieldCheck size={17}/>}
            >
              {Object.keys(analysis).length ? (
                <div className="iu-tel-acq-analysis">
                  <article><span>Punteggio</span><strong>{asText(analysis.score || analysis.punteggio, 'n.d.')}</strong></article>
                  <article><span>Blocchi</span><strong>{blockers.length}</strong></article>
                  <article><span>Avvisi</span><strong>{warnings.length}</strong></article>
                  <article><span>OK</span><strong>{oks.length}</strong></article>
                </div>
              ) : <p className="iu-empty">Esegui l'analisi dalla mappatura per vedere conflitti, blocchi e avvisi.</p>}
              {[...blockers, ...warnings].slice(0, 8).map((issue, index) => {
                const issueDocuments = asList(issue.documenti).map(asRecord)
                return (
                  <div className="iu-tel-acq-issue" key={`${asText(issue.code || issue.label, 'issue')}-${index}`}>
                    <strong>{asText(issue.code || issue.label || issue.title || issue.categoria, 'Controllo')}</strong>
                    <span>{asText(issue.message || issue.human_message || issue.detail || issue.descrizione, 'Verifica richiesta')}</span>
                    {issueDocuments.length ? (
                      <div className="iu-tel-acq-issue__docs">
                        {issueDocuments.slice(0, 4).map((doc, docIndex) => (
                          <span key={`${previewDocumentTitle(doc, docIndex)}-${docIndex}`}>
                            {previewDocumentTitle(doc, docIndex)}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>
                )
              })}
              <div className="iu-tel-acq-actions">
                <button type="button" disabled={!Object.keys(analysis).length || blockers.length > 0} onClick={() => setStep(7)}><ArrowRight size={15}/> Vai all'importazione</button>
                <button type="button" disabled={busy === 'analysis'} onClick={runAnalysis}><ShieldCheck size={15}/> Rianalizza</button>
              </div>
            </Panel>
          ) : null}

          {!verificaPst && step === 7 ? (
            <Panel
              title={isPatAcquisition ? 'Step 7 - Registra esito PAT nel fascicolo' : 'Step 7 - Importa nel fascicolo'}
              subtitle={isPatAcquisition ? 'Registrazione controllata di deposito, ricevute e documenti ufficiali' : 'Registrazione controllata nella pratica interna'}
              icon={<UploadCloud size={17}/>}
            >
              <div className="iu-tel-acq-final-review" aria-label="Riepilogo importazione finale">
                <article>
                  <span>Destinazione</span>
                  <strong>{finalDestinationLabel}</strong>
                  <small>{selectedMappingMode?.[1] || 'Modalità non indicata'}</small>
                </article>
                <article>
                  <span>Documenti</span>
                  <strong>{finalDocumentLabel}</strong>
                  <small>{finalDownloadLabel}</small>
                </article>
                <article>
                  <span>Dati collegati</span>
                  <strong>{finalDataLabel}</strong>
                  <small>{selectedMappingMode?.[2] || 'Importazione controllata nel gestionale.'}</small>
                </article>
              </div>
              <p className="iu-tel-acq-note">{isPatAcquisition ? 'IUSENTRA registra nel fascicolo interno ricevute, riepilogo deposito, modulo PDF, allegati e stato SIGA selezionati. La consegna ufficiale resta documentata dai file riportati dal portale.' : portalUsesOfficialAssistant ? 'IUSENTRA registra nel fascicolo interno i file raccolti dalla sessione locale assistita e i dati autorizzati selezionati.' : "Questo comando registra nel fascicolo interno i documenti già scaricati, i file selezionati e i dati autorizzati. Non avvia uno scarico nascosto dal portale."}</p>
              {!finalImportReady ? <p className="iu-tel-acq-note" role="status">{finalImportBlockReason}</p> : null}
              <div className="iu-tel-acq-actions">
                <button type="button" disabled={busy === 'import' || !finalImportReady} onClick={() => runImport()}><UploadCloud size={15}/> {mapping.mode === 'create_new' ? isPatAcquisition ? 'Crea fascicolo e registra esito' : 'Crea pratica e importa' : isPatAcquisition ? 'Registra nel fascicolo selezionato' : 'Importa nel fascicolo selezionato'}</button>
                <button type="button" disabled={busy === 'import'} onClick={() => setStep(5)}><FolderOpen size={15}/> Correggi destinazione</button>
              </div>
              {Object.keys(documentReport).length ? (
                <div className="iu-tel-acq-document-report" aria-label="Report documenti importazione">
                  {documentReportCards.map(([label, value]) => (
                    <article key={label}>
                      <span>{label}</span>
                      <strong>{value}</strong>
                    </article>
                  ))}
                  {missingImportNames.length ? (
                    <div className="iu-tel-acq-document-report__notes">
                      <strong>Da verificare</strong>
                      {missingImportNames.slice(0, 4).map((name) => <span key={name}>{name}</span>)}
                    </div>
                  ) : null}
                </div>
              ) : null}
              {Object.keys(importResult).length ? (
                <div className="iu-tel-acq-import-result">
                  <strong>Fascicolo importato</strong>
                  <span>{asText(summary.numero_pratica || summary.fascicolo_id || summary.id_fascicolo || summary.message, 'Risultato registrato nel fascicolo.')}</span>
                  {importResultHref ? <a href={importResultHref}>Apri fascicolo</a> : null}
                </div>
              ) : null}
            </Panel>
          ) : null}
        </div>

        <aside className="iu-tel-acquisition__side" hidden={isAcquisitionFullscreen}>
          <Panel title="Riepilogo sempre visibile" icon={<BadgeCheck size={17}/>} count={selection ? '1' : '0'}>
            <div className="iu-tel-acq-summary">
              <span><strong>Portale</strong>{portalLabel(portal)}</span>
              <span><strong>Ufficio</strong>{query.ufficioNome || query.ufficio || 'Non indicato'}</span>
              <span><strong>{isPatAcquisition ? 'Esito SIGA' : 'Selezione'}</strong>{selection?.title || (isPatAcquisition ? 'In attesa di ricevute ufficiali' : 'Nessun fascicolo selezionato')}</span>
              <span><strong>File manuali</strong>{files.length}</span>
              <span><strong>Mappatura</strong>{mappingSummaryLabel}</span>
              <span><strong>Documenti</strong>{previewCount(preview, 'documenti')}</span>
              <span><strong>Eventi</strong>{previewCount(preview, 'eventi')}</span>
            </div>
          </Panel>
          {visibleRetryEvents.length ? (
            <Panel title="Riprova scarico" subtitle="Tentativi non completati" icon={<RefreshCw size={17}/>} count={visibleRetryEvents.length}>
              <div className="iu-tel-acq-retry-list">
                {visibleRetryEvents.map((item) => (
                  <a href={item.href} key={item.id}>
                    <Badge tone={item.tone}>{item.badge || 'Riprova'}</Badge>
                    <div>
                      <strong>{item.title}</strong>
                      <span>{userFacingTelematicoText(item.subtitle)}</span>
                      <small>{acquisitionEventTimestampLabel(item.timestamp)}</small>
                    </div>
                  </a>
                ))}
              </div>
            </Panel>
          ) : null}
        </aside>
      </div>
    </section>
  )
}

export function TelematicoSurfacePage() {
  const surfaceId = surfaceFromCurrentPath()
  const [data, setData] = useState<TelematicoSurfaceData>(() => initialSurfaceData(surfaceId))
  const [loading, setLoading] = useState(true)
  useBusyActivity(loading, 'Caricamento dei dati…')
  const [actionMessage, setActionMessage] = useState('')
  const [activeOperation, setActiveOperation] = useState<{ cardId:string; actionId:string } | null>(null)
  const [localAcquisitionEvents, setLocalAcquisitionEvents] = useState<AcquisitionHistoryEvent[]>(() => readAcquisitionHistory())
  const currentPortalForHistory = portalFromSurface(surfaceId, data)

  useEffect(() => {
    let active = true
    setActiveOperation(null)
    setLoading(true)
    setData(initialSurfaceData(surfaceId))
    getTelematicoSurfacePage(surfaceId)
      .then((payload) => {
        if (active) setData(payload.surface.id === surfaceId ? payload : initialSurfaceData(surfaceId))
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [surfaceId])

  useEffect(() => {
    const refresh = (event?: Event) => {
      const stored = readAcquisitionHistory(currentPortalForHistory)
      const detail = normaliseAcquisitionHistoryEvent((event as CustomEvent | undefined)?.detail)
      if (detail && (!currentPortalForHistory || detail.portal === currentPortalForHistory)) {
        setLocalAcquisitionEvents([
          detail,
          ...stored.filter((item) => item.id !== detail.id && item.href !== detail.href),
        ].slice(0, REACT_ACQUISITION_HISTORY_LIMIT))
        return
      }
      setLocalAcquisitionEvents(stored)
    }
    refresh()
    window.addEventListener('iusentra:portal-acquisition-history', refresh)
    return () => window.removeEventListener('iusentra:portal-acquisition-history', refresh)
  }, [currentPortalForHistory])

  useEffect(() => {
    if (loading || !window.location.hash) return
    const targetId = decodeURIComponent(window.location.hash.slice(1))
    window.requestAnimationFrame(() => scrollToSurfaceTarget(targetId))
  }, [data.surface.id, loading])

  useEffect(() => {
    if (!data.operationCards.length) return
    const hash = window.location.hash
    const card = hash
      ? data.operationCards.find((item) => item.actions.some((action) => action.href.includes(hash))) || data.operationCards[0]
      : data.operationCards[0]
    const action = card.actions.find((item) => hash && item.href.includes(hash)) || card.actions[0]
    if (card && action) {
      setActiveOperation((current) => current || { cardId: card.id, actionId: action.id })
    }
  }, [data.operationCards])

  const postAction = async (action: SurfaceAction) => {
    setActionMessage(`Esecuzione: ${action.label}...`)
    try {
      const response = await fetch(action.href, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: 'react_surface' }),
      })
      const payload = await response.json().catch(() => ({}))
      const message = typeof payload.messaggio === 'string'
        ? payload.messaggio
        : typeof payload.errore === 'string'
          ? payload.errore
          : response.ok ? 'Operazione completata.' : 'Operazione non completata.'
      setActionMessage(message)
    } catch {
      setActionMessage('Operazione non disponibile in questo momento.')
    }
  }

  const title = data.surface.title || surfaceFallbacks[surfaceId].title
  const tone = data.surface.tone || 'primary'
  const generatedAt = formatGeneratedAt(data.generatedAt)
  const acquisitionVisible = isAcquisitionPath(portalFromSurface(surfaceId, data))
  const selectedCard = data.operationCards.find((card) => card.id === activeOperation?.cardId) || data.operationCards[0]
  const selectedAction = selectedCard?.actions.find((action) => action.id === activeOperation?.actionId) || selectedCard?.actions[0]

  const openSurfaceLex = () => {
    window.dispatchEvent(new CustomEvent('iusentra:lex-context', {
      detail: {
        context: surfaceFallbacks[data.surface.id]?.context || surfaceFallbacks[surfaceId].context,
        title: `Lex AI - ${title}`,
        body: selectedCard?.body || 'Contesto telematico operativo',
        page_path: window.location.pathname,
        context_label: title,
      },
    }))
    window.dispatchEvent(new CustomEvent('iusentra:open-floating-lex'))
  }

  const navigateAction = (event: MouseEvent<HTMLAnchorElement>, card: SurfaceCard, action: SurfaceAction) => {
    if (!isSameSurfaceAction(surfaceId, action)) return
    event.preventDefault()
    setActiveOperation({ cardId: card.id, actionId: action.id })
    const url = sameOriginUrl(action.href)
    if (url) {
      const nextUrl = `${url.pathname}${url.search}${url.hash}`
      const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`
      if (nextUrl !== currentUrl) {
        window.history.pushState({ telematicoSurface: surfaceId, card: card.id, action: action.id }, '', nextUrl)
      }
    }
    window.requestAnimationFrame(() => scrollToSurfaceTarget('operazione-attiva'))
  }

  if (data.surface.id === 'pat' && !acquisitionVisible) {
    return (
      <main className="iu-content iu-tel-surface-page iu-tel-surface-page--pat iu-tel-surface-page--pat-operativa">
        <PatPagina residuale={<PatProcedureWorkspace data={data}/>}/>
        <FloatingLex
          context={surfaceFallbacks[data.surface.id]?.context || surfaceFallbacks[surfaceId].context}
          title={`Lex AI - ${title}`}
          body="Posso aiutarti a controllare dati, documenti, modulo ufficiale e ricevute PAT senza uscire dal flusso operativo."
          primaryHref="#lex"
          primaryLabel="Apri Lex"
          secondaryHref="/telematico"
          secondaryLabel="Centro telematico"
        />
      </main>
    )
  }

  return (
    <main className={`iu-content iu-tel-surface-page iu-tel-surface-page--${data.surface.id}`}>
      {data.surface.id === 'ptt' ? <PttPagina/> : null}
      <section className={`iu-tel-surface-hero iu-tel-surface-hero--${tone}`} hidden={data.surface.id === 'ptt'}>
        <div>
          <span className="iu-tel-surface-hero__eyebrow"><ShieldCheck size={16}/> {data.surface.eyebrow}</span>
          <h1>{title}</h1>
          <p>{data.surface.subtitle}</p>
          <div className="iu-tel-surface-hero__badges">
            <Badge tone="primary">Pagina operativa</Badge>
            <Badge tone="warning">Import autorizzato</Badge>
            <Badge tone="purple">Lex AI</Badge>
          </div>
        </div>
        <aside className="iu-tel-surface-hero__meta">
          <strong>{loading ? 'Sincronizzazione...' : 'Dati aggiornati'}</strong>
          <small>{generatedAt || 'Aggiornamento in corso'}</small>
          {data.surface.officialHref ? <a href={data.surface.officialHref} target="_blank" rel="noreferrer"><ExternalLink size={15}/> Portale ufficiale</a> : null}
        </aside>
      </section>

      {data.notices.length || actionMessage ? (
        <section className="iu-tel-surface-notices">
          {actionMessage ? <article><CheckCircle2 size={18}/><div><strong>Esito azione</strong><span>{actionMessage}</span></div></article> : null}
          {data.notices.map((notice) => (
            <article key={`${notice.title}-${notice.body}`}>
              <AlertTriangle size={18}/>
              <div><strong>{notice.title}</strong><span>{notice.body}</span></div>
            </article>
          ))}
        </section>
      ) : null}

      <section className="iu-tel-surface-stats">
        <Stat label={data.surface.id === 'tribunali' ? 'Uffici' : 'Pratiche'} value={data.summary.total} tone="primary" icon={<FolderOpen size={19}/>}/>
        <Stat label={data.surface.id === 'tribunali' ? 'PEC censite' : data.surface.portal ? 'Import completi' : 'Import incompleti'} value={data.summary.imports} tone="success" icon={<UploadCloud size={19}/>}/>
        <Stat label="Da presidiare" value={data.summary.attention} tone={data.summary.attention ? 'warning' : 'success'} icon={<BadgeCheck size={19}/>}/>
        <Stat label="Blocchi" value={data.summary.blocked} tone={data.summary.blocked ? 'danger' : 'neutral'} icon={<AlertTriangle size={19}/>}/>
        <Stat label="Avvisi" value={data.summary.warnings} tone={data.summary.warnings ? 'warning' : 'neutral'} icon={<FileCheck2 size={19}/>}/>
      </section>

      {!acquisitionVisible ? (
        <section id="acquisizione-portale" className="iu-tel-op-grid iu-tel-anchor-target">
          {data.operationCards.map((card) => (
            <OperationCard
              card={card}
              selected={selectedCard?.id === card.id}
              onPost={postAction}
              onNavigate={navigateAction}
              key={card.id}
            />
          ))}
        </section>
      ) : null}

      {!acquisitionVisible && selectedCard && selectedAction ? (
        <ActiveOperationPanel
          surfaceId={data.surface.id}
          title={title}
          card={selectedCard}
          action={selectedAction}
          onLex={openSurfaceLex}
        />
      ) : null}

      <AcquisitionWizard surfaceId={surfaceId} data={data} localEvents={localAcquisitionEvents}/>

      {data.surface.id === 'tribunali' ? (
        <section className="iu-tel-tribunali-workspace">
          <OfficeDirectory data={data}/>
          <aside className="iu-tel-tribunali-side">
            <SurfaceSidePanels data={data}/>
          </aside>
        </section>
      ) : (
        <section className="iu-tel-surface-grid">
          <div className="iu-tel-surface-main">
            <ChecklistPanel groups={data.checklistGroups} surfaceId={data.surface.id}/>
            <CasesPanel data={data}/>
          </div>
          <aside>
            <SurfaceSidePanels data={data}/>
          </aside>
        </section>
      )}

      <section className="iu-tel-surface-bottom">
        <EventsPanel data={data} localEvents={localAcquisitionEvents}/>
        <LexPanel data={data}/>
      </section>

      <FloatingLex
        context={surfaceFallbacks[data.surface.id]?.context || surfaceFallbacks[surfaceId].context}
        title={`Lex AI - ${title}`}
        body="Posso aiutarti a leggere stato canale, checklist, uffici, documenti, ricevute e prossima azione senza uscire dalla nuova UI."
        primaryHref="#lex"
        primaryLabel="Apri Lex"
        secondaryHref="/telematico"
        secondaryLabel="Centro telematico"
      />
    </main>
  )
}
