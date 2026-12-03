import type { AvailableCollaborator, ClientCollaborator, CollaboratorRole } from './clientiCollaboratoriData'

export function leggiPropostaCollaboratore(
  ambito: string,
  dati: {
    permissions: { canManage: boolean }
    availableUsers: AvailableCollaborator[]
    collaborators: ClientCollaborator[]
    roleOptions: CollaboratorRole[]
  },
) {
  const params = new URLSearchParams(window.location.search)
  const utente = params.get('lex_collaboratore')
  if (!dati.permissions.canManage || !utente || params.get('lex_ambito') !== ambito) return null

  if (params.has('lex_revoca')) {
    const revisione = params.get('lex_revoca')
    const revocabile = dati.collaborators.some((voce) => voce.idUser === utente && voce.sharedAt === revisione)
    return revocabile ? { tipo: 'revoca' as const, utente } : null
  }

  const ruolo = params.get('lex_accesso')
  if (!ruolo || !dati.roleOptions.some((voce) => voce.value === ruolo)) return null
  if (!dati.availableUsers.some((voce) => voce.id === utente)) return null
  const scadenza = params.get('lex_scadenza') || ''
  return { tipo: 'condivisione' as const, utente, ruolo, scadenza }
}
