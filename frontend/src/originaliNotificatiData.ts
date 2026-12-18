export type OriginaleInvio = {
  messageId: string
  sentAt: string
  senderPec: string
  recipientPec: string
  fiscalId: string
  recipientName: string
}
export type OriginaleNotificato = {
  id: string
  snapshotPlanId: string
  snapshotAttachmentId: string
  displayName: string
  filename: string
  sha256: string
  notificationId: string
  presidioId: string
  publicationPending: boolean
  downloadPath: string
  accompanyingPdfPath: string
  sent: OriginaleInvio[]
}
export type OriginaliPagina = {
  items: OriginaleNotificato[]
  hasMore: boolean
  nextOffset: number
  offset: number
  limit: number
}
type Json = Record<string, unknown>
const record = (value: unknown): Json => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Elenco degli originali notificati non disponibile.')
  return value as Json
}
const text = (value: unknown) => typeof value === 'string' ? value.trim() : ''
const positiveOffset = (value: unknown): number => {
  if (!Number.isInteger(value) || Number(value) < 0) throw new Error('Pagina degli originali notificati non valida.')
  return Number(value)
}
const instant = (value: unknown) => {
  const raw = text(value)
  if (!raw || !/(Z|[+-]\d{2}:\d{2})$/.test(raw) || Number.isNaN(Date.parse(raw))) {
    throw new Error('La data di invio salvata non è valida.')
  }
  return raw
}

export function originaliUrl(fascicoloId: string, offset = 0): string {
  if (!fascicoloId.trim()) throw new Error('Fascicolo non disponibile.')
  return '/api/v1/ui/notifiche-legali/originali-notificati?' + new URLSearchParams({
    fascicolo_id: fascicoloId, limit: '25', offset: String(positiveOffset(offset)),
  })
}

export function parseOriginaliPagina(value: unknown, fascicoloId: string, expectedOffset = 0): OriginaliPagina {
  const page = record(value)
  if (page.ok !== true || page.fascicoloId !== fascicoloId || !Array.isArray(page.items)
      || page.paginationUnit !== 'snapshot_plan' || typeof page.hasMore !== 'boolean') {
    throw new Error('Elenco degli originali notificati non disponibile.')
  }
  const offset = positiveOffset(page.offset), limit = positiveOffset(page.limit)
  const nextOffset = positiveOffset(page.nextOffset)
  if (offset !== expectedOffset || limit !== 25 || nextOffset < offset || nextOffset > offset + limit
      || (page.hasMore && nextOffset === offset)) throw new Error('Pagina degli originali notificati non valida.')
  const items = page.items.map((value): OriginaleNotificato => {
    const item = record(value)
    const plan = text(item.snapshotPlanId), attachment = text(item.snapshotAttachmentId)
    const expectedRoot = '/api/v1/ui/notifiche-legali/originali-notificati/'
      + encodeURIComponent(plan) + '/' + encodeURIComponent(attachment)
    const expectedPath = expectedRoot + '?fascicolo_id=' + encodeURIComponent(fascicoloId)
    const expectedPdfPath = expectedRoot + '/scheda.pdf?fascicolo_id=' + encodeURIComponent(fascicoloId)
    if (!plan || !attachment || item.fascicoloId !== fascicoloId
        || !/^[0-9a-f]{64}$/i.test(text(item.sha256)) || item.downloadPath !== expectedPath
        || item.accompanyingPdfPath !== expectedPdfPath
        || item.evidenceType !== 'local_signer_smtp_ack' || item.deliveryCertified !== false
        || !Array.isArray(item.sent) || !item.sent.length) {
      throw new Error('Riferimenti degli originali notificati incompleti.')
    }
    const sent = item.sent.map((value): OriginaleInvio => {
      const row = record(value)
      if (!text(row.messageId) || !text(row.recipientPec) || !text(row.senderPec)
          || row.timestampSource !== 'local_signer_smtp_ack') throw new Error('Riferimenti dell’invio incompleti.')
      return {messageId: text(row.messageId), sentAt: instant(row.sentAt || row.observedAt),
        senderPec: text(row.senderPec), recipientPec: text(row.recipientPec),
        fiscalId: text(row.fiscalId), recipientName: text(row.recipientName)}
    })
    return {id: plan + ':' + attachment, snapshotPlanId: plan, snapshotAttachmentId: attachment,
      displayName: text(item.displayName) || text(item.filename), filename: text(item.filename),
      sha256: text(item.sha256), notificationId: text(item.notificationId), presidioId: text(item.presidioId),
      publicationPending: item.publicationPending === true, downloadPath: expectedPath,
      accompanyingPdfPath: expectedPdfPath, sent}
  })
  return {items, hasMore: page.hasMore, nextOffset, offset, limit}
}

export function oraInvioIt(value: string): string {
  return new Intl.DateTimeFormat('it-IT', {
    timeZone: 'Europe/Rome', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).format(new Date(instant(value)))
}

export async function caricaOriginaliPagina(fascicoloId: string, offset: number, signal: AbortSignal): Promise<OriginaliPagina> {
  const response = await fetch(originaliUrl(fascicoloId, offset), {credentials: 'same-origin', cache: 'no-store', signal})
  if (!response.ok) {
    throw new Error(response.status === 403 ? 'Non puoi consultare gli originali di questo fascicolo.'
      : 'Gli originali notificati non sono disponibili. Riprova la consultazione.')
  }
  return parseOriginaliPagina(await response.json(), fascicoloId, offset)
}
