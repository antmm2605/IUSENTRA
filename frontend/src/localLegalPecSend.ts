/** Registro locale del tentativo PEC: un retry conferma, non ritrasmette. */
export type LegalPecPlan = {
  fascicoloId: string
  snapshotPlanId: string
  snapshotPlanSha256: string
  notificationId: string
  localMessageId: string
}
export type LegalPecSent = {
  localMessageId: string
  messageId: string
  sentAt: string
  sendEvidence: Record<string, unknown>
  partial?: boolean
  refusedRecipients?: string[]
}
export type LegalPecPending = LegalPecPlan & { results?: LegalPecSent[] }
type JournalStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
const active = new Set<string>()
const memory = new Map<string, LegalPecPending>()
const prefix = 'iusentra-legal-pec-pending:v1:'

export function legalPecScope(fascicoloId: string, bootstrap?: unknown): string {
  if (!fascicoloId) throw new Error('Seleziona prima la pratica della notifica.')
  const raw = bootstrap ?? JSON.parse(document.getElementById('iusentra-react-bootstrap')?.textContent || '{}')
  const root = raw as { user?: { id?: string; username?: string }; tenant?: { slug?: string } }
  const actor = String(root.user?.id || root.user?.username || '').trim()
  if (!actor) throw new Error('Sessione utente non disponibile: ricarica la pagina prima dell’invio.')
  return JSON.stringify([String(root.tenant?.slug || 'single-studio'), actor, fascicoloId])
}

function key(scope: string): string { return prefix + scope }

export function pendingLegalPec(scope: string, storage: JournalStorage = sessionStorage): LegalPecPending | null {
  const cached = memory.get(key(scope))
  if (cached) return cached
  const raw = storage.getItem(key(scope))
  if (!raw) return null
  const parsed = JSON.parse(raw) as LegalPecPending
  if (!parsed.snapshotPlanId || !parsed.snapshotPlanSha256 || !parsed.notificationId || !parsed.fascicoloId) {
    throw new Error('Il precedente tentativo PEC richiede una verifica: registro locale incompleto.')
  }
  return parsed
}

function save(scope: string, pending: LegalPecPending, storage: JournalStorage): void {
  // Conserva solo identificatori e la prova di invio. Mai PIN, password, allegati o payload della PEC.
  storage.setItem(key(scope), JSON.stringify(pending))
  memory.set(key(scope), pending)
}

function sentForPlan(plan: LegalPecPlan, sent: LegalPecSent): LegalPecSent {
  const evidence = sent.sendEvidence
  if (!sent.messageId || sent.localMessageId !== plan.localMessageId
      || !sent.sentAt || !/(?:Z|[+-]\d{2}:\d{2})$/.test(sent.sentAt)
      || !Number.isFinite(Date.parse(sent.sentAt))
      || !evidence || evidence.planId !== plan.snapshotPlanId
      || evidence.planSha256 !== plan.snapshotPlanSha256
      || evidence.localMessageId !== plan.localMessageId
      || evidence.notificationId !== plan.notificationId
      || evidence.messageId !== sent.messageId
      || evidence.observedAt !== sent.sentAt) {
    throw new Error('Il PC ha restituito un esito PEC non associabile al piano. Verifica invio e ricevute prima di ripetere: nessuna ritrasmissione automatica.')
  }
  const allowed = ['schemaVersion', 'planId', 'planSha256', 'localMessageId', 'notificationId',
    'messageId', 'senderPec', 'recipientPecs', 'observedAt', 'timestampSource']
  const cleanEvidence: Record<string, unknown> = {}
  for (const field of allowed) cleanEvidence[field] = evidence[field]
  cleanEvidence.attachments = Array.isArray(evidence.attachments)
    ? evidence.attachments.map((item) => {
      const row = item as Record<string, unknown>
      return { filename: row.filename, sha256: row.sha256, sizeBytes: row.sizeBytes, mimeType: row.mimeType }
    }) : []
  return {
    localMessageId: sent.localMessageId, messageId: sent.messageId,
    sentAt: sent.sentAt, sendEvidence: cleanEvidence,
    partial: sent.partial === true,
    refusedRecipients: Array.isArray(sent.refusedRecipients) ? sent.refusedRecipients.map(String) : [],
  }
}

export async function executeLegalPecAttempt<T extends { ok: boolean }>(
  scope: string,
  callbacks: {
    prepare: () => Promise<LegalPecPlan>
    send: (plan: LegalPecPlan) => Promise<LegalPecSent>
    confirm: (pending: LegalPecPending) => Promise<T>
  },
  storage: JournalStorage = sessionStorage,
): Promise<T> {
  if (active.has(scope)) throw new Error('Questo tentativo PEC è già in corso.')
  active.add(scope)
  try {
    let pending = pendingLegalPec(scope, storage)
    if (!pending) {
      const supplied = await callbacks.prepare()
      const plan: LegalPecPlan = {
        fascicoloId: supplied.fascicoloId, snapshotPlanId: supplied.snapshotPlanId,
        snapshotPlanSha256: supplied.snapshotPlanSha256, notificationId: supplied.notificationId,
        localMessageId: supplied.localMessageId,
      }
      if (!plan.snapshotPlanId || !/^[a-f0-9]{64}$/.test(plan.snapshotPlanSha256)
          || !plan.notificationId || !plan.localMessageId || !plan.fascicoloId) {
        throw new Error('Piano PEC immutabile non disponibile. Nessun invio effettuato.')
      }
      // Il salvataggio deve riuscire prima di contattare SMTP.
      save(scope, plan, storage)
      let result: LegalPecSent
      try {
        result = sentForPlan(plan, await callbacks.send(plan))
      } catch (error) {
        if (error && typeof error === 'object' && 'submissionStarted' in error
            && error.submissionStarted === false) {
          storage.removeItem(key(scope))
          memory.delete(key(scope))
        }
        throw error
      }
      pending = { ...plan, results: [result] }
      // Se il browser non può scrivere, mantieni comunque la conferma nella sessione corrente.
      memory.set(key(scope), pending)
      try { save(scope, pending, storage) } catch {
        throw new Error('PEC inviata: il browser non ha salvato la conferma. Mantieni questa pagina aperta e premi Completa registrazione; nessun nuovo invio verrà eseguito.')
      }
    }
    if (!pending.results?.length) {
      throw new Error('Un precedente tentativo PEC ha esito ancora incerto. Verifica invio e ricevute; nessuna ritrasmissione automatica è autorizzata.')
    }
    const result = await callbacks.confirm(pending)
    if (result.ok) {
      storage.removeItem(key(scope))
      memory.delete(key(scope))
    }
    return result
  } finally {
    active.delete(scope)
  }
}


export async function readLegalPecLocalReply(response: Response): Promise<Record<string, unknown>> {
  const raw = await response.json().catch(() => null) as unknown
  const payload = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw as Record<string, unknown> : {}
  const proof = payload.send_evidence
  const acceptedPartial = payload.partial === true && payload.submission_started === true
    && Boolean(payload.message_id || payload.messageId)
    && Boolean(proof && typeof proof === 'object' && !Array.isArray(proof))
  if ((!response.ok || payload.ok !== true) && !acceptedPartial) {
    const message = String(payload.messaggio || payload.message || payload.errore || payload.error
      || 'Local Signer non ha confermato l’invio PEC. Verifica l’esito prima di ripetere.')
    const error = new Error(message)
    Object.assign(error, { submissionStarted: payload.submission_started })
    throw error
  }
  return payload
}
