import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const context = {
  console,
  __IUSENTRA_LEX_TEST_HOOKS__: true,
  window: null,
  Blob,
  URL,
  TextDecoder,
  fetch: null,
  addEventListener() {},
  location: { assign() {} },
  document: { addEventListener() {}, getElementById() { return null } },
}
context.window = context
context.globalThis = context
vm.createContext(context)
for (const filename of ['pct-lex-assistant-documents.js', 'pct-lex-assistant.js']) {
  const source = readFileSync(new URL('../../web/static/js/' + filename, import.meta.url), 'utf8')
  vm.runInContext(source, context, { filename })
}
const hooks = context.IusentraLexAssistantTestHooks
assert.ok(hooks, 'Il test usa il renderer del composer esistente.')

const unavailableSearch = {
  answer: 'Ricerca Studio non è disponibile in questo momento.',
  disable_exports: true,
  warnings: ['Non è stato possibile consultare l’indice dello studio. Riprova tra poco.'],
  lex_unified_chat: { engine: 'Ricerca Studio IUSENTRA', renderer_blocks: [
    { type: 'warning', title: 'Ricerca non disponibile',
      items: ['Non è stato possibile consultare l’indice dello studio. Riprova tra poco.'] },
    { type: 'actions', title: 'Fonte', items: [
      { label: 'Apri Cerca nello studio', href: '/global-search?q=Campione' },
    ] },
  ] },
}
const unavailableSearchHtml = hooks.buildAnswerHtml(unavailableSearch)
assert.match(unavailableSearchHtml, /Ricerca Studio non è disponibile/)
assert.match(unavailableSearchHtml, /pct-ai-unified-warning/)
assert.match(unavailableSearchHtml, /Riprova tra poco/)
assert.match(unavailableSearchHtml, /href="\/global-search\?q=Campione"/)
assert.doesNotMatch(unavailableSearchHtml, /Non ho trovato risultati|Scarica Word/)
const restoredUnavailableSearch = hooks.conversationEntryPayload({
  content: unavailableSearch.answer,
  meta: { answerState: hooks.answerStateMemory(unavailableSearch) },
})
const restoredUnavailableSearchHtml = hooks.buildAnswerHtml(restoredUnavailableSearch)
assert.match(restoredUnavailableSearchHtml, /Ricerca Studio non è disponibile/)
assert.match(restoredUnavailableSearchHtml, /Riprova tra poco/)
assert.doesNotMatch(restoredUnavailableSearchHtml, /Non ho trovato risultati|Scarica Word/)
