// File ammessi nell'acquisizione guidata dai portali (PST, PAT, PTT): gli stessi per i file scelti
// uno per uno e per una cartella già scaricata dal portale ufficiale (25/12/2026).
// Gli ZIP si aprono sul server con le stesse esclusioni (web/services/fascicoli_runtime.py).

export const ESTENSIONI_FILE_PORTALE = '.zip,.pdf,.p7m,.eml,.msg,.xml,.json,.html,.htm,.txt'

const ESTENSIONI = ESTENSIONI_FILE_PORTALE.split(',')
const FILE_DI_SISTEMA = new Set(['thumbs.db', 'desktop.ini', '.ds_store'])

type FileScelto = { name: string; webkitRelativePath?: string }

/** Vero se il file di una cartella è un atto o un dato del portale, non un file del computer. */
export function fileDaImportare(nome: string, percorso = ''): boolean {
  const minuscolo = nome.toLowerCase()
  if (!minuscolo || minuscolo.startsWith('.') || FILE_DI_SISTEMA.has(minuscolo)) return false
  if (percorso.split('/').includes('__MACOSX')) return false
  return ESTENSIONI.some((estensione) => minuscolo.endsWith(estensione))
}

/** Tiene i file utili di una cartella; i file scelti uno per uno restano tutti. */
export function separaFileCartella<T extends FileScelto>(files: readonly T[]): { ammessi: T[]; esclusi: number } {
  const ammessi = files.filter((file) => !file.webkitRelativePath || fileDaImportare(file.name, file.webkitRelativePath))
  return { ammessi, esclusi: files.length - ammessi.length }
}
