import type { ReactNode } from 'react'
import { formatDateIt, formatDateTimeIt } from './formatting'

export type SearchType =
  | 'all'
  | 'fascicoli'
  | 'clienti'
  | 'scadenze'
  | 'agenda'
  | 'documenti'
  | 'comunicazioni'
  | 'economia'
  | 'telematico'

export type StudioSearchResult = {
  id: string
  type: Exclude<SearchType, 'all'>
  entityType: string
  entityId: string
  title: string
  subtitle: string
  meta: string
  status?: string
  updatedAt: string
  tags: string[]
  description: string
  href: string
  fascicoloId?: string
  fascicoloHref?: string
}

export type StudioSearchStats = {
  total: number
  perType: Record<string, number>
  ftsEnabled: boolean
  lastIndexedAt: string
}

export type StudioSearchPayload = {
  ok: boolean
  query: string
  tookMs: number
  total: number
  results: StudioSearchResult[]
  stats: StudioSearchStats | null
  indexingRequired: boolean
  error?: string
}

export type StudioSearchFilter = {
  key: SearchType
  label: string
  icon: ReactNode
}

export const emptyStudioSearchPayload: StudioSearchPayload = {
  ok: true,
  query: '',
  tookMs: 0,
  total: 0,
  results: [],
  stats: null,
  indexingRequired: false,
}

const typeMap: Record<string, Exclude<SearchType, 'all'>> = {
  fascicolo: 'fascicoli',
  pratica: 'fascicoli',
  cliente: 'clienti',
  soggetto: 'clienti',
  parte: 'clienti',
  appuntamento: 'agenda',
  udienza: 'agenda',
  agenda: 'agenda',
  scadenza: 'scadenze',
  termine: 'scadenze',
  documento: 'documenti',
  atto: 'documenti',
  comunicazione: 'comunicazioni',
  email: 'comunicazioni',
  pec: 'comunicazioni',
  messaggio: 'comunicazioni',
  preventivo: 'economia',
  conferimento: 'economia',
  fattura: 'economia',
  parcella: 'economia',
  pagamento: 'economia',
  deposito: 'telematico',
  telematico: 'telematico',
  portale: 'telematico',
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function asString(value: unknown): string {
  return typeof value === 'string' ? value : value == null ? '' : String(value)
}

function asNumber(value: unknown): number {
  const parsed = Number(value ?? 0)
  return Number.isFinite(parsed) ? parsed : 0
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.map(asString).filter(Boolean)
}

function visibleSearchText(value: unknown): string {
  return asString(value).replace(
    /(?<![\w/])\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?(?![\w/])/g,
    date => date.includes('T') ? formatDateTimeIt(date, date) : formatDateIt(date, date),
  )
}

function normalizeType(entityType: string): Exclude<SearchType, 'all'> {
  return typeMap[entityType] || 'documenti'
}

function formatDateLabel(value: string): string {
  if (!value) return ''
  // Le sorgenti dell'indice possono avere già una data italiana: Date la
  // interpreterebbe come mese/giorno, inventando anche un orario a mezzanotte.
  if (/^\d{2}\/\d{2}\/\d{4}(?:[ ,]+\d{2}:\d{2})?$/.test(value)) {
    return value.replace(/,\s*/, ' ')
  }
  return formatDateTimeIt(value, 'Data non disponibile')
}

export function formatLastIndexed(value: string): string {
  if (!value) return 'Indice non ancora popolato'
  return `Ultimo indice: ${formatDateLabel(value)}`
}

function resultStatus(entityType: string, metadata: Record<string, unknown>): string | undefined {
  const raw = asString(metadata.stato || metadata.status || metadata.priorita || metadata.priority)
  if (raw) return raw.toLowerCase()
  if (entityType === 'scadenza') return 'aperto'
  return undefined
}

function resultTags(entityType: string, metadata: Record<string, unknown>): string[] {
  const badges = asStringArray(metadata.badges)
  const tags = asStringArray(metadata.tags)
  const source = asString(metadata.source || metadata.fonte || metadata.categoria)
  return Array.from(new Set([entityType, source, ...badges, ...tags].filter(Boolean))).slice(0, 5)
}

function mapResult(item: unknown): StudioSearchResult {
  const row = asRecord(item)
  const metadata = asRecord(row.metadata)
  const entityType = asString(row.entity_type || row.type || row.tipo || 'documento')
  const entityId = asString(row.entity_id || row.id)
  const href = asString(row.source_url || row.url || '#') || '#'
  const date = asString(row.date || metadata.date || metadata.updated_at || metadata.data)
  const snippet = asString(row.snippet_text ?? row.description ?? row.body ?? '')
  const subtitle = asString(row.subtitle || row.sottotitolo || metadata.subtitle || metadata.sottotitolo)
  return {
    id: `${entityType}-${entityId || asString(row.id)}`,
    type: normalizeType(entityType),
    entityType,
    entityId,
    title: asString(row.title || row.titolo || 'Risultato indicizzato'),
    subtitle,
    meta: asString(metadata.meta || metadata.riferimento || date || row.source_module || entityType),
    status: resultStatus(entityType, metadata),
    updatedAt: date ? formatDateLabel(date) : 'Indice studio',
    tags: resultTags(entityType, metadata),
    description: visibleSearchText(snippet || subtitle || 'Elemento indicizzato nella Ricerca Studio.'),
    href,
    fascicoloId: asString(row.fascicolo_id) || undefined,
    fascicoloHref: asString(row.fascicolo_id) ? `/fascicoli/${asString(row.fascicolo_id)}` : href,
  }
}

function mapStats(value: unknown): StudioSearchStats {
  const stats = asRecord(value)
  const rawPerType = asRecord(stats.per_type)
  const perType = Object.fromEntries(Object.entries(rawPerType).map(([key, count]) => [key, asNumber(count)]))
  return {
    total: asNumber(stats.total),
    perType,
    ftsEnabled: Boolean(stats.fts_enabled),
    lastIndexedAt: asString(stats.last_indexed_at),
  }
}

export function mapStudioSearchPayload(value: unknown): StudioSearchPayload {
  const payload = asRecord(value)
  const results = Array.isArray(payload.results) ? payload.results.map(mapResult) : []
  return {
    ok: payload.ok !== false,
    query: asString(payload.query),
    tookMs: asNumber(payload.took_ms),
    total: asNumber(payload.total ?? results.length),
    results,
    stats: payload.stats ? mapStats(payload.stats) : null,
    indexingRequired: payload.indexing_required === true,
    error: asString(payload.error),
  }
}

export async function searchStudio(query: string, type: string, limit = 40, fascicoloId = ""): Promise<StudioSearchPayload> {
  const params = new URLSearchParams({ q: query, limit: String(limit) })
  if (type !== 'all') params.set('type', type)
  if (fascicoloId) params.set('fascicolo', fascicoloId)
  const response = await fetch(`/api/global-search?${params.toString()}`, {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) {
    return { ...emptyStudioSearchPayload, ok: false, query, error: 'Ricerca non disponibile.' }
  }
  return mapStudioSearchPayload(await response.json())
}

export async function loadStudioSearchStats(): Promise<StudioSearchStats | null> {
  const response = await fetch('/api/global-search/stats', {
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) return null
  const payload = asRecord(await response.json())
  return payload.ok !== false && payload.stats ? mapStats(payload.stats) : null
}

export class ReindexNonEseguito extends Error {}

export async function reindexStudioSearch(): Promise<StudioSearchStats> {
  const response = await fetch('/api/global-search/reindex', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  })
  const payload = asRecord(await response.json().catch(() => ({})))
  if (!response.ok || payload.ok === false) {
    const message = asString(payload.message || payload.error)
      || 'Aggiornamento della ricerca non riuscito: riprova tra qualche istante.'
    throw new ReindexNonEseguito(message)
  }
  return mapStats(payload.stats)
}

const RECENTI_KEY = 'iusentra.ricerca.recenti'
const RECENTI_MAX = 8

export function ricercheRecenti(): string[] {
  try {
    const raw = JSON.parse(window.localStorage.getItem(RECENTI_KEY) || '[]')
    return Array.isArray(raw) ? raw.filter((item): item is string => typeof item === 'string').slice(0, RECENTI_MAX) : []
  } catch {
    return []
  }
}

export function ricordaRicerca(query: string): string[] {
  const value = query.trim()
  if (value.length < 2) return ricercheRecenti()
  const next = [value, ...ricercheRecenti().filter((item) => item.toLowerCase() !== value.toLowerCase())].slice(0, RECENTI_MAX)
  try {
    window.localStorage.setItem(RECENTI_KEY, JSON.stringify(next))
  } catch {
    // Archivio del browser non disponibile: le ricerche recenti restano solo in questa pagina.
  }
  return next
}
