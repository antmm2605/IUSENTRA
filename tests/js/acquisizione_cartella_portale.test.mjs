// Acquisizione guidata dai portali: una cartella già scaricata entra con gli stessi file ammessi
// dalla scelta dei singoli file; i file di sistema del computer restano fuori (25/12/2026).
import './support/resolve_ts_extensionless.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

const src = (path) => new URL(`../../frontend/src/${path}`, import.meta.url).href
const { ESTENSIONI_FILE_PORTALE, fileDaImportare, separaFileCartella } = await import(src('components/telematico/fileCartellaPortale.ts'))

const file = (name, webkitRelativePath = '') => ({ name, webkitRelativePath })

test('la cartella accetta gli stessi formati della scelta dei file', () => {
  assert.equal(ESTENSIONI_FILE_PORTALE, '.zip,.pdf,.p7m,.eml,.msg,.xml,.json,.html,.htm,.txt')
  for (const nome of ['Sentenza.pdf', 'Memoria.PDF.P7M', 'busta.zip', 'Ricevuta.eml', 'DatiAtto.xml', 'Pagina.HTM']) {
    assert.equal(fileDaImportare(nome, `RG 1025-2024/${nome}`), true, nome)
  }
})

test('file di sistema e formati estranei restano fuori', () => {
  for (const [nome, percorso] of [
    ['Thumbs.db', 'RG/Thumbs.db'],
    ['desktop.ini', 'RG/desktop.ini'],
    ['.DS_Store', 'RG/.DS_Store'],
    ['._Sentenza.pdf', 'RG/._Sentenza.pdf'],
    ['Sentenza.pdf', 'RG/__MACOSX/Sentenza.pdf'],
    ['foto.jpg', 'RG/foto.jpg'],
    ['senza-estensione', 'RG/senza-estensione'],
  ]) {
    assert.equal(fileDaImportare(nome, percorso), false, percorso)
  }
})

test('separa i file della cartella e conta quelli esclusi', () => {
  const scelti = [
    file('Sentenza.pdf', 'RG/Sentenza.pdf'),
    file('Thumbs.db', 'RG/Thumbs.db'),
    file('Memoria.pdf.p7m', 'RG/Depositi/Memoria.pdf.p7m'),
    file('foto.jpg', 'RG/foto.jpg'),
  ]
  const { ammessi, esclusi } = separaFileCartella(scelti)
  assert.deepEqual(ammessi.map((item) => item.webkitRelativePath), ['RG/Sentenza.pdf', 'RG/Depositi/Memoria.pdf.p7m'])
  assert.equal(esclusi, 2)
})

test('i file scelti uno per uno restano tutti: li ha scelti l’avvocato', () => {
  const scelti = [file('foto.jpg'), file('Sentenza.pdf')]
  const { ammessi, esclusi } = separaFileCartella(scelti)
  assert.deepEqual(ammessi.map((item) => item.name), ['foto.jpg', 'Sentenza.pdf'])
  assert.equal(esclusi, 0)
})
