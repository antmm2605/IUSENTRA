import { csrfHeader } from '../api/csrf'

type OriginalePst = {
  original_documento_portale?: boolean
  id_documento_portale?: string
  contenuto_b64: string
}

type ScaricoPst = {
  files: OriginalePst[]
  failures: unknown[]
}

function verificaFormatoPdf(bytes: Uint8Array) {
  if (new TextDecoder().decode(bytes.subarray(0, 5)) !== '%PDF-') {
    throw new Error('Per il confronto servono due PDF. Un eventuale originale firmato in formato P7M richiede una verifica distinta.')
  }
}

function verificaRispostaArchivio(risposta: Response) {
  if (risposta.status === 409) throw new Error('Il PDF archiviato è cambiato. Riapri la verifica da Lex.')
  if (!risposta.ok) throw new Error('Il documento archiviato non è disponibile.')
}

export async function confrontaOriginalePst(
  downloadArchivio: string,
  idDocumento: string,
  scaricaOriginale: () => Promise<ScaricoPst>,
  confrontaP7m?: string,
): Promise<
  { identici: boolean; p7m: false } |
  { identici: boolean; p7m: true; firmaBusta: 'assente' | 'integrita_verificata' | 'non_confermata' }
> {
  const risposta = await fetch(downloadArchivio, { credentials: 'same-origin', cache: 'no-store', redirect: 'error' })
  verificaRispostaArchivio(risposta)
  const archivio = new Uint8Array(await risposta.arrayBuffer())
  verificaFormatoPdf(archivio)

  const risultato = await scaricaOriginale()
  const file = risultato.files[0]
  if (risultato.failures.length || risultato.files.length !== 1 || !file.original_documento_portale
      || file.id_documento_portale !== idDocumento) {
    throw new Error('Il Local Signer non ha restituito un solo originale con l’identificativo richiesto.')
  }
  const ministero = Uint8Array.from(atob(file.contenuto_b64), (carattere) => carattere.charCodeAt(0))
  const intestazione = new TextDecoder().decode(ministero.subarray(0, 5))
  if (intestazione === '%PDF-') {
    const attuale = await fetch(downloadArchivio, {
      method: 'HEAD', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
    })
    verificaRispostaArchivio(attuale)
    return { identici: archivio.length === ministero.length && archivio.every((byte, indice) => byte === ministero[indice]), p7m: false }
  }
  if (!confrontaP7m) throw new Error("Per l’originale P7M serve il confronto del PDF contenuto nella busta.")
  const confronto = await fetch(confrontaP7m, {
    method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error',
    headers: { 'Content-Type': 'application/pkcs7-mime', ...csrfHeader() },
    body: ministero,
  })
  if (confronto.status === 409) throw new Error('Il PDF archiviato è cambiato. Riapri la verifica da Lex.')
  if (!confronto.ok) throw new Error('Il documento ministeriale non contiene un PDF estraibile dalla busta P7M.')
  const esito = await confronto.json()
  if (esito.ok !== true || typeof esito.identici !== 'boolean') throw new Error('Riscontro del P7M non disponibile.')
  const firmaBusta = esito.firma_busta
  if (firmaBusta !== 'assente' && firmaBusta !== 'integrita_verificata' && firmaBusta !== 'non_confermata') {
    throw new Error('Esito della verifica della busta P7M non disponibile.')
  }
  return { identici: esito.identici, p7m: true, firmaBusta }
}
