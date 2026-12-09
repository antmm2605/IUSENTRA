import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const documentsSource = readFileSync(new URL('../../web/static/js/pct-lex-assistant-documents.js', import.meta.url), 'utf8')
const source = readFileSync(new URL('../../web/static/js/pct-lex-assistant.js', import.meta.url), 'utf8')
const context = {
  console,
  __IUSENTRA_LEX_TEST_HOOKS__: true,
  window: null,
  Blob,
  URL,
  TextDecoder,
  fetch: null,
  addEventListener() {},
  location: {
    assign() {},
  },
  document: {
    addEventListener() {},
    getElementById() { return null },
  },
}
context.window = context
context.globalThis = context
vm.createContext(context)
vm.runInContext(documentsSource, context, { filename: 'web/static/js/pct-lex-assistant-documents.js' })
vm.runInContext(source, context, { filename: 'web/static/js/pct-lex-assistant.js' })

const hooks = context.IusentraLexAssistantTestHooks
assert.ok(hooks, 'render hooks should be exposed in test mode')

hooks.setFreeWebEnabled(false, { silent: true })
const regularPayload = hooks.buildChatRequestPayload('cerca Cassazione')
assert.equal(regularPayload.free_web_enabled, undefined)
hooks.setFreeWebEnabled(true, { silent: true })
const freeWebPayload = hooks.buildChatRequestPayload('cerca Cassazione')
assert.equal(freeWebPayload.free_web_enabled, true)
assert.equal(freeWebPayload.force_free_web_search, true)
assert.equal(freeWebPayload.web_execution_requested, true)
assert.equal(freeWebPayload.public_web_forced, true)
assert.equal(freeWebPayload.source_mode, 'free_web')
hooks.setFreeWebEnabled(false, { silent: true })
hooks.setAttachmentsForTest([
  {
    id: 'doc-1',
    name: 'memoria.pdf',
    mime_type: 'application/pdf',
    text_excerpt: 'Il documento contiene una sintesi dei fatti e tre punti rilevanti.',
  },
])
const attachmentPayload = hooks.buildChatRequestPayload('spiegami i punti più importanti del documento')
assert.equal(attachmentPayload.attachment_request_mode, 'document_question')
assert.equal(attachmentPayload.attachment_question, 'spiegami i punti più importanti del documento')
assert.match(attachmentPayload.attachment_prompt_block, /DOCUMENTI CARICATI DALL'UTENTE/)
assert.match(attachmentPayload.attachment_prompt_block, /memoria\.pdf/)
hooks.setAttachmentsForTest([])

for (const prompt of ['Mostra altre PEC', 'Mostra altre notificazioni', 'Mostra altri appuntamenti',
  'Mostra altre scadenze', 'Mostra altri depositi', 'Mostra altre ricevute archiviate']) {
  hooks.setQueryContinuationForTest('controlled-signed-cursor')
  assert.equal(hooks.buildChatRequestPayload(prompt).query_continuation, 'controlled-signed-cursor',
    'il pulsante deve trasportare il cursore senza perdere i filtri: ' + prompt)
  assert.equal(hooks.buildChatRequestPayload('PEC ricevute oggi').query_continuation, undefined,
    'il cursore vale solo per il comando di continuazione selezionato')
}

const rendered = hooks.renderMarkdown(`# Sintesi operativa

Perch\u00e9 l'udienza \u00e8 gi\u00e0 fissata, Lex deve mantenere gli accenti: citt\u00e0, societ\u00e0, pi\u00f9, cos\u00ec.

1. Verifica **scadenza** e _documenti_.
2. Apri [fonte ufficiale](https://example.invalid/fonte).

- Punto con \`codice\u00e8\`.

| Voce | Stato |
| --- | --- |
| Societ\u00e0 | Pronta |

> Nota con accento: \u00e8 utile.`)

assert.match(rendered, /<div class="pct-ai-answer">/)
assert.match(rendered, /<h3 class="pct-ai-answer-heading">Sintesi operativa<\/h3>/)
assert.match(rendered, /Perch\u00e9 l&#39;udienza \u00e8 gi\u00e0 fissata/)
assert.match(rendered, /citt\u00e0, societ\u00e0, pi\u00f9, cos\u00ec/)
assert.match(rendered, /<ol class="pct-ai-answer-list">/)
assert.match(rendered, /<strong>scadenza<\/strong>/)
assert.match(rendered, /<em>documenti<\/em>/)
assert.match(rendered, /target="_blank" rel="noopener noreferrer"/)
assert.match(rendered, /<ul class="pct-ai-answer-list">/)
assert.match(rendered, /<code>codice\u00e8<\/code>/)
assert.match(rendered, /<table class="pct-ai-answer-table">/)
assert.match(rendered, /Societ\u00e0/)
assert.match(rendered, /<blockquote class="pct-ai-answer-quote">Nota con accento: \u00e8 utile.<\/blockquote>/)
assert.doesNotMatch(rendered, /<script/i)

const internalLinks = hooks.renderMarkdown('- [Appuntamento](/agenda/CONTROLLED%5FONE)\n- [PEC](/email/messaggio/controlled)\n- [Scadenza](/scadenziario/controlled)')
assert.match(internalLinks, /href="\/agenda\/CONTROLLED%5FONE"/)
assert.match(internalLinks, /href="\/email\/messaggio\/controlled"/)
assert.match(internalLinks, /href="\/scadenziario\/controlled"/)
assert.doesNotMatch(internalLinks, /\[Appuntamento\]/)
const nativeDocumentLink = hooks.renderInlineMarkdown('[Ricevuta](/fascicoli/CASE%5FONE/documenti/DOC%5FONE/visualizza)')
assert.match(nativeDocumentLink, /href="\/fascicoli\/CASE_ONE\/documenti\/DOC_ONE\/visualizza"/)
assert.doesNotMatch(nativeDocumentLink, /target="_blank"/)
for (const href of ['https://example.test/fascicoli/F1/documenti/D1/visualizza', '/fascicoli/F1/documenti/D1/scarica', '/fascicoli/F1/deposito']) {
  assert.match(hooks.renderInlineMarkdown('[Collegamento](' + href + ')'), /target="_blank"/)
}
const bracketSource = String.raw`- [CONSEGNA_Documento \[JQ95-L01\] \[Notifica_ID:abc\].eml](/fascicoli/controlled/documenti/receipt/visualizza)`
const bracketAnswer = hooks.buildAnswerHtml({ answer: hooks.sanitizeLexAnswer(bracketSource) }, { includeExports: false })
assert.match(bracketAnswer, /href="\/fascicoli\/controlled\/documenti\/receipt\/visualizza"/)
assert.ok(bracketAnswer.includes('>CONSEGNA_Documento [JQ95-L01] [Notifica_ID:abc].eml</a>'))
assert.doesNotMatch(bracketAnswer, /\]\(\/fascicoli/)
const historicalBracketLink = hooks.renderInlineMarkdown('[CONSEGNA_Documento [JQ95-L01] [Notifica_ID:abc].eml](/fascicoli/controlled/documenti/receipt/visualizza)')
assert.match(historicalBracketLink, /href="\/fascicoli\/controlled\/documenti\/receipt\/visualizza"/)
assert.ok(historicalBracketLink.includes('>CONSEGNA_Documento [JQ95-L01] [Notifica_ID:abc].eml</a>'))
const escapedPath = hooks.renderInlineMarkdown(String.raw`[Documento C:\\Cartella\\\[2\].pdf](/documenti/controlled)`)
assert.ok(escapedPath.includes(String.raw`>Documento C:\Cartella\[2].pdf</a>`))
const bracketHtml = hooks.renderInlineMarkdown(String.raw`[<img src=x onerror=alert(1)> \[2\]](https://example.test/a%281%29)`)
assert.match(bracketHtml, /href="https:\/\/example\.test\/a%281%29"/)
assert.doesNotMatch(bracketHtml, /<img/i)
assert.ok(bracketHtml.includes('&lt;img'))
for (const destination of ['javascript:alert%281%29', '//example.test', '/\\example.test', 'data:text/html,test']) {
  assert.doesNotMatch(hooks.renderInlineMarkdown(String.raw`[Documento \[2\]](` + destination + ')'), /<a\b/)
}
const unsafeLinks = hooks.renderMarkdown('[Esterno](//example.invalid) [Backslash](/\\example.invalid) [Script](javascript:alert%281%29) [Data](data:text/html,test)')
assert.doesNotMatch(unsafeLinks, /<a /)

const renderedOfficialSource = hooks.renderMarkdown(`Ho trovato una fonte ufficiale collegata alla richiesta.

### Allegato ufficiale
- Allegato: **Ordinanza di rimessione**.
- PDF ufficiale: [Apri PDF ufficiale](https://www.cortedicassazione.it/resources/cms/documents/Nota%5FUfficio%5FSpoglio%5FV%5FSez.%5Fpenale%5FRG%5F9966%5F2026%5F1.pdf).

### Punto da verificare
Attenzione: nella domanda compare R.G. 9926/2026, mentre nell'allegato acquisito risulta R.G. 9966/2026.`)
assert.match(renderedOfficialSource, /pct-ai-answer-heading">Allegato ufficiale<\/h4>/)
assert.match(renderedOfficialSource, /<strong>Ordinanza di rimessione<\/strong>/)
assert.match(renderedOfficialSource, /Apri PDF ufficiale/)
assert.match(renderedOfficialSource, /href="https:\/\/www\.cortedicassazione\.it\/resources\/cms\/documents\/Nota%5FUfficio%5FSpoglio%5FV%5FSez\.%5Fpenale%5FRG%5F9966%5F2026%5F1\.pdf"/)
assert.doesNotMatch(renderedOfficialSource, /https www\.cortedicassazione/)

const flatDraft = "Sintesi operativa BOZZA \u2014 DIFFIDA E MESSA IN MORA Studio Legale Montagnese Avv. Roberto Montagnese Via NINO BIXIO 4, Taurianova, RC C.F. MNTRRT64L01063H - P.IVA 01301790802 Tel. +393474940097 - Email r.montagnese@tiscali.it - PEC roberto.montagnese@coapalmi.legalmail.it 17/05/2026 Spett.le [Nome e Cognome / Ragione sociale della controparte] [Indirizzo, CAP, Citt\u00e0, Provincia] Oggetto: DIFFIDA E MESSA IN MORA \u2014 [descrizione del credito/obbligo inademputo] Con la presente, il sottoscritto/la sottoscritta Avv. Roberto Montagnese, in qualit\u00e0 di difensore di [Nome del cliente - da completare], si invita e diffida formalmente la S.V. / codesta Spettabile Societ\u00e0 ad adempiere. Fatto [Esporre in modo sintetico e cronologico i fatti rilevanti \u2014 DA COMPLETARE] Diritto Ai sensi dell'art. 1219 c.c., la presente lettera costituisce formale messa in mora. Richiesta formale Si diffida la S.V. a: 1. [Prima richiesta specifica \u2014 DA COMPLETARE] 2. [Eventuale seconda richiesta \u2014 DA COMPLETARE] Avvertenza in difetto si agir\u00e0. Con osservanza, Avv. Roberto Montagnese Dati da completare prima dell'invio: > - Nome e dati completi del cliente mittente > - Dati completi della controparte (CF/PI se societ\u00e0) > - Importo esatto Fonti consultate - Contesto fonte - dep Dato certo - irrilevante"
const normalizedDraft = hooks.sanitizeLexAnswer(flatDraft, { question: 'scrivi diffida' })
assert.ok(hooks.looksLikeLegalDraft(normalizedDraft))
assert.match(normalizedDraft, /\*\*BOZZA \u2014 DIFFIDA E MESSA IN MORA\*\*|BOZZA \u2014 DIFFIDA E MESSA IN MORA/)
assert.match(normalizedDraft, /\n\n---\n\n/)
assert.match(normalizedDraft, /\*\*Spett\.le\*\*\n/)
assert.match(normalizedDraft, /\[Indirizzo, CAP, Citt\u00e0, Provincia\]/)
assert.match(normalizedDraft, /\*\*Oggetto:\*\* DIFFIDA E MESSA IN MORA/)
assert.match(normalizedDraft, /\*\*Fatto\*\*/)
assert.match(normalizedDraft, /\*\*Diritto\*\*/)
assert.match(normalizedDraft, /\*\*Richiesta formale\*\*/)
assert.match(normalizedDraft, /\n1\. \[Prima richiesta specifica/)
assert.match(normalizedDraft, /\n2\. \[Eventuale seconda richiesta/)
assert.match(normalizedDraft, /\*\*Dati da completare prima dell'invio\*\*/)
assert.match(normalizedDraft, /\n- Nome e dati completi del cliente mittente/)
assert.doesNotMatch(normalizedDraft, /\n> - /)
assert.doesNotMatch(normalizedDraft, /Fonti consultate/)
assert.doesNotMatch(normalizedDraft, /Contesto fonte/)

const renderedDraft = hooks.renderMarkdown(normalizedDraft)
assert.match(renderedDraft, /pct-ai-answer--document/)
assert.match(renderedDraft, /pct-ai-answer-rule/)
assert.match(renderedDraft, /pct-ai-answer-subheading">Fatto<\/h4>/)
assert.match(renderedDraft, /<ol class="pct-ai-answer-list">/)
assert.match(renderedDraft, /<ul class="pct-ai-answer-list">/)
assert.doesNotMatch(renderedDraft, /pct-ai-answer-quote/)
assert.doesNotMatch(renderedDraft, /Fonti consultate/)

const docs = context.PctLexDocuments
assert.ok(docs, 'document helpers should be available')
const actionHtml = docs.buildGeneratedDocumentActions({
  title: 'BOZZA \u2014 DIFFIDA E MESSA IN MORA',
  answer: normalizedDraft,
  editorImportUrl: '/api/v1/ui/fascicoli/FAS-1/editor-ai/importa-bozza',
})
assert.match(actionHtml, /data-generated-open-editor="true"/)
assert.match(actionHtml, /Apri con editor/)
assert.doesNotMatch(actionHtml, /Scarica Markdown/)
assert.doesNotMatch(actionHtml, /data-generated-download="docx"/)

const actionHtmlWithoutEditor = docs.buildGeneratedDocumentActions({
  title: 'BOZZA \u2014 DIFFIDA E MESSA IN MORA',
  answer: normalizedDraft,
})
assert.match(actionHtmlWithoutEditor, /data-generated-download="docx"/)
assert.match(actionHtmlWithoutEditor, /Scarica Word/)
assert.doesNotMatch(actionHtmlWithoutEditor, /Scarica Markdown/)

const pecDraftAnswer = "Riferimento: PEC e firma digitale\nBOZZA \u2014 PEC FORMALE**********\nA: [nome@pec.destinatario.it]\nOggetto: [Oggetto della PEC]"
const pecDraftTitle = docs.suggestGeneratedTitle({ answer: pecDraftAnswer })
assert.equal(pecDraftTitle, 'BOZZA \u2014 PEC FORMALE')
const pecActionHtml = docs.buildGeneratedDocumentActions({
  answer: pecDraftAnswer,
  editorImportUrl: '/api/v1/ui/fascicoli/FAS-1/editor-ai/importa-bozza',
})
assert.match(pecActionHtml, /BOZZA \u2014 PEC FORMALE/)
assert.match(pecActionHtml, /data-generated-open-editor="true"/)

let assignedEditorUrl = ''
let postedImport = null
context.location.assign = (value) => {
  assignedEditorUrl = value
}
context.fetch = async (url, options) => {
  postedImport = { url, options }
  return {
    ok: true,
    async json() {
      return { open_url: '/fascicoli/FAS-1/documenti/DOC-1/editor' }
    },
  }
}
await docs.openGeneratedInEditor({
  title: 'BOZZA \u2014 DIFFIDA E MESSA IN MORA',
  answer: normalizedDraft,
  editorImportUrl: '/api/v1/ui/fascicoli/FAS-1/editor-ai/importa-bozza',
})
assert.equal(postedImport.url, '/api/v1/ui/fascicoli/FAS-1/editor-ai/importa-bozza')
assert.equal(JSON.parse(postedImport.options.body).title, 'BOZZA \u2014 DIFFIDA E MESSA IN MORA')
assert.equal(assignedEditorUrl, '/fascicoli/FAS-1/documenti/DOC-1/editor')

assert.equal(hooks.formatReflectionDuration(70_000), '1 minuto e 10 secondi')
assert.equal(hooks.formatReflectionDuration(120_000), '2 minuti')
assert.equal(hooks.formatReflectionDuration(1_200), '1,2 secondi')

const officialFocus = hooks.resolveConversationFocus('Questione Penale Pendente del ricorso R.G. 9926/2026', [
  { role: 'user', content: "Come mi supporta Lex nell'editor professionale per una bozza?" },
  { role: 'assistant', content: 'Editor Lex: supporto alla redazione.' },
])
assert.equal(officialFocus.topic, 'sentenze_web')
assert.equal(officialFocus.focusLabel, 'fonti ufficiali')
assert.equal(officialFocus.isFollowUp, false)

const thinkingHtml = hooks.buildThinkingBubbleHtml('scrivi diffida per il cliente marco moscato', 3, 70_000)
assert.match(thinkingHtml, /Sto pensando - 1 minuto e 10 secondi/)
assert.match(thinkingHtml, /pct-ai-thinking-steps/)
assert.match(thinkingHtml, /Recupero dati studio, cliente e fascicolo autorizzati/)
assert.match(thinkingHtml, /Impagino la bozza con grassetto, elenchi e separatori leggibili/)

const pecLookupThinkingHtml = hooks.buildThinkingBubbleHtml('ultima pec ricevuta', 2, 3_000)
assert.doesNotMatch(pecLookupThinkingHtml, /Impagino la bozza/)
assert.match(pecLookupThinkingHtml, /Cerco dati interni autorizzati e fonti utili/)

const agendaLookupThinkingHtml = hooks.buildThinkingBubbleHtml('cosa ho in agenda oggi', 2, 3_000)
assert.match(agendaLookupThinkingHtml, /Incrocio agenda, udienze e scadenze/)
assert.doesNotMatch(agendaLookupThinkingHtml, /fonti ufficiali/)

const publicProgressHtml = hooks.buildThinkingBubbleHtml(
  'Leggi le pagine pubbliche', 3, 70_000, 'Confronto i passaggi letti <fonte>.'
)
assert.match(publicProgressHtml, /In elaborazione - 1 minuto e 10 secondi/)
assert.match(publicProgressHtml, /Confronto i passaggi letti &lt;fonte&gt;/)
assert.equal((publicProgressHtml.match(/class="pct-ai-status-pill__dot"/g) || []).length, 1)
assert.doesNotMatch(publicProgressHtml, /Recupero dati studio|pct-ai-thinking-steps/)
assert.ok(publicProgressHtml.indexOf('pct-ai-thinking-copy') < publicProgressHtml.indexOf('pct-ai-status-pill--inline'))
const publicSourceHtml = hooks.buildAnswerHtml({
  answer: 'Il confronto usa il passaggio letto.', citations: ['Fonte pubblica controllata'],
  sources: [{ title: 'Fonte pubblica controllata', url: 'https://example.org/norma',
    source_type: 'web_libero', source_access_label: 'Web libero', selection: { complete_context: false } }]
}, { includeExports: false })
assert.match(publicSourceHtml, /href="https:\/\/example\.org\/norma"/)
assert.match(publicSourceHtml, /Estratti selezionati/)
assert.equal((publicSourceHtml.match(/Fonte pubblica controllata/g) || []).length, 1)
const unsafeSourceHtml = hooks.buildAnswerHtml({ answer: 'Fonte', sources: [{ title: 'Titolo', url: 'javascript:alert(1)' }] })
assert.doesNotMatch(unsafeSourceHtml, /href="javascript:/)

const invoicePreview = (href) => hooks.buildAnswerHtml({
  answer: 'PDF del documento',
  lex_unified_chat: { renderer_blocks: [{ type: 'fatturazione_pdf', href, title: 'PDF fattura' }] },
})
assert.match(invoicePreview('/fatturazione/ABC-123/pdf?viewer=mobile'), /<iframe[^>]+title="PDF fattura"/)
for (const href of ['//example.org/file', '/fatturazione/ABC/pdf?viewer=mobile&redirect=x', '/fatturazione/ABC/xml']) {
  assert.doesNotMatch(invoicePreview(href), /<iframe/)
}

const preventiviPreview = (href) => hooks.buildAnswerHtml({
  answer: 'PDF del documento',
  lex_unified_chat: { renderer_blocks: [{ type: 'preventivi_pdf', href, title: 'PDF preventivi' }] },
})
assert.match(preventiviPreview('/preventivi/p/ABC-123/pdf?viewer=mobile'), /<iframe[^>]+title="PDF preventivi"/)
assert.match(preventiviPreview('/preventivi/conferimento/DEF-123/pdf?viewer=mobile'), /<iframe[^>]+title="PDF preventivi"/)
for (const href of ['//example.org/file', '/preventivi/p/ABC/pdf?download=1', '/preventivi/p/ABC%2FDEF/pdf?viewer=mobile']) {
  assert.doesNotMatch(preventiviPreview(href), /<iframe/)
}

async function publicStreamCase({ incomplete = false, atBottom = false, publicMode = true, networkFailure = false,
  doneMarker = false, tokenOnly = false, serverError = false, question = 'Leggi la pagina pubblica',
  publicResult = publicMode, networkMessage = 'Errore di rete controllato', malformed = false,
  trailingToken = false } = {}) {
  const scroller = { scrollHeight: 1500, clientHeight: 400 }
  let position = atBottom ? 1100 : 400
  Object.defineProperty(scroller, 'scrollTop', {
    get: () => position,
    set: value => { position = Math.max(0, Math.min(Number(value), scroller.scrollHeight - scroller.clientHeight)) },
  })
  const bubble = {
    set innerHTML(value) { this.html = value; scroller.scrollHeight = 2200 },
    get innerHTML() { return this.html || '' },
  }
  const status = { textContent: '', classList: { remove() {}, toggle() {}, contains() { return false } } }
  hooks.setRequestElementsForTest({ widget: { dataset: { chatUrl: '/controlled/chat', pagePath: '/' } },
    messages: scroller, bubble, status })
  hooks.setFreeWebEnabled(publicMode, { silent: true })
  const frames = serverError ? [{ errore: 'Errore del servizio controllato' }]
    : tokenOnly ? [{ token: 'Risposta ordinaria ricevuta.' }] : [{ progress: 'Leggo la pagina pubblica.', source_mode: publicResult ? 'free_web' : undefined }]
  if (!incomplete && !tokenOnly && !serverError) frames.push({ payload: {
    answer: 'Il passaggio è disponibile [1].', disable_exports: true,
    reference_label: publicResult ? '' : 'ricerca normativa locale',
    confidence: 0.22, confidence_label: 'bassa', confidence_reason: 'Edizione acquisita da verificare.',
    sources: [{ title: 'Fonte conservata', url: 'https://example.org/norma', source_type: 'web_libero',
      selection: { complete_context: false }, sha256: 'a'.repeat(64) }],
    citations: ['Fonte conservata'], warnings: ['Estratto pubblico controllato.'],
    structured_context: { private: 'NON-CONSERVARE-CONTESTO' },
    public_web_synthesis: publicResult ? { status: 'ok' } : undefined,
  } })
  const packets = frames.map(frame => ({ done: false,
    value: new TextEncoder().encode('data: ' + JSON.stringify(frame) + '\n\n') }))
  if (malformed) packets[0] = { done: false, value: new TextEncoder().encode('data: invalid-json\n\n') }
  if (trailingToken) packets.at(-1).value = new TextEncoder().encode(
    'data: ' + JSON.stringify(frames.at(-1)) + '\n\ndata: {"token":"NON-SOVRASCRIVERE"}\n\n')
  if (doneMarker) packets.push({ done: false, value: new TextEncoder().encode('data: [DONE]\n\n') })
  context.fetch = async () => {
    if (networkFailure) throw new Error(networkMessage)
    return { ok: true, body: { getReader: () => ({ read: async () => packets.shift() || { done: true } }) } }
  }
  await hooks.sendLocalForTest(question)
  return { position, html: bubble.innerHTML, status: status.textContent, entry: hooks.historyForTest().at(-1) }
}
const preservedReading = await publicStreamCase()
assert.equal(preservedReading.position, 400, 'the completed public reply preserves an older reading position')
const finalizedReply = await publicStreamCase({ trailingToken: true })
assert.match(finalizedReply.html, /Il passaggio è disponibile/)
assert.doesNotMatch(finalizedReply.html, /NON-SOVRASCRIVERE/)
const followingReply = await publicStreamCase({ atBottom: true })
assert.equal(followingReply.position, 1800, 'a reader at the bottom follows the completed reply')
const interruptedPublic = await publicStreamCase({ incomplete: true })
assert.match(interruptedPublic.html, /interrotta prima/)
assert.match(interruptedPublic.status, /non completata/)
assert.doesNotMatch(interruptedPublic.html, /Scarica Word/)
assert.equal(interruptedPublic.position, 400)
const failedPublic = await publicStreamCase({ networkFailure: true })
assert.equal(failedPublic.position, 400, 'a transport failure also preserves the public reading position')
assert.match(failedPublic.status, /non completata/)
assert.match(failedPublic.html, /Errore di rete controllato/)
assert.doesNotMatch(failedPublic.html, /Scarica Word/)
const browserNetworkFailure = await publicStreamCase({ networkFailure: true, networkMessage: 'Failed to fetch' })
assert.match(browserNetworkFailure.html, /Connessione al servizio non riuscita/)
assert.doesNotMatch(browserNetworkFailure.html, /Failed to fetch|Scarica Word/)
const restoredNetworkFailure = hooks.conversationEntryPayload(JSON.parse(JSON.stringify(browserNetworkFailure.entry)))
assert.equal(restoredNetworkFailure.disable_exports, true)
assert.match(restoredNetworkFailure.answer, /Connessione al servizio non riuscita/)
assert.ok(restoredNetworkFailure.warnings.length)
assert.doesNotMatch(hooks.buildAnswerHtml(restoredNetworkFailure), /Scarica Word/)
const malformedReply = await publicStreamCase({ publicMode: false, malformed: true })
assert.match(malformedReply.html, /Risposta non leggibile/)
assert.match(malformedReply.status, /non completata/)
assert.doesNotMatch(malformedReply.html, /Scarica Word/)
const interruptedDone = await publicStreamCase({ incomplete: true, doneMarker: true })
assert.match(interruptedDone.status, /non completata/)
assert.doesNotMatch(interruptedDone.html, /Scarica Word/)
const interruptedOrdinary = await publicStreamCase({ incomplete: true, publicMode: false, doneMarker: true })
assert.match(interruptedOrdinary.html, /interrotta prima/)
assert.match(interruptedOrdinary.status, /non completata/)
assert.doesNotMatch(interruptedOrdinary.html, /Scarica Word/)
const ordinaryTokens = await publicStreamCase({ publicMode: false, tokenOnly: true, doneMarker: true })
assert.match(ordinaryTokens.html, /Risposta ordinaria ricevuta/)
assert.equal(ordinaryTokens.position, 400, 'ordinary tokens preserve an older reading position')
assert.doesNotMatch(ordinaryTokens.html, /interrotta prima/)
const partialOrdinary = await publicStreamCase({ publicMode: false, tokenOnly: true })
assert.match(partialOrdinary.html, /Risposta ordinaria ricevuta/)
assert.match(partialOrdinary.html, /interrotta prima/)
assert.match(partialOrdinary.status, /non completata/)
assert.doesNotMatch(partialOrdinary.html, /Scarica Word/)
const serviceFailure = await publicStreamCase({ serverError: true, doneMarker: true })
assert.match(serviceFailure.html, /Errore del servizio controllato/)
assert.match(serviceFailure.status, /non completata/)
const automaticQuestion = 'Leggi queste pagine pubbliche https://example.org . Non usare dati dello studio.'
const mixedOrdinary = await publicStreamCase({ publicMode: false, publicResult: false,
  question: automaticQuestion + ' Per il cliente Mario Rossi.', tokenOnly: true, doneMarker: true })
assert.match(mixedOrdinary.html, /Risposta ordinaria ricevuta/)
assert.doesNotMatch(mixedOrdinary.html, /interrotta prima/)
const automaticPublic = await publicStreamCase({ publicMode: false, publicResult: true, question: automaticQuestion })
assert.equal(automaticPublic.position, 400)
const automaticInterrupted = await publicStreamCase({ publicMode: false, publicResult: true,
  question: automaticQuestion, incomplete: true, doneMarker: true })
assert.match(automaticInterrupted.html, /interrotta prima/)
assert.equal(automaticInterrupted.position, 400)
assert.equal(hooks.publicPageRequestHint(automaticQuestion), true)
assert.equal(hooks.buildChatRequestPayload(automaticQuestion).free_web_enabled, undefined,
  'the presentation hint does not force server permissions or source classification')
const legacyLocalReply = await publicStreamCase({ publicMode: false })
assert.equal(legacyLocalReply.position, 400, 'governed local completion preserves an older reading position')
const followingLocalReply = await publicStreamCase({ publicMode: false, atBottom: true })
assert.equal(followingLocalReply.position, 1800, 'a local reader at the bottom still follows the reply')
assert.equal('publicAnswer' in legacyLocalReply.entry.meta, false)
const restoredLocal = hooks.conversationEntryPayload(JSON.parse(JSON.stringify(legacyLocalReply.entry)))
assert.equal(restoredLocal.referenceLabel, 'ricerca normativa locale')
assert.equal(restoredLocal.confidence, 0.22)
assert.equal(restoredLocal.confidence_label, 'bassa')
assert.equal(restoredLocal.confidence_reason, 'Edizione acquisita da verificare.')
assert.equal(restoredLocal.disable_exports, true)
assert.equal(restoredLocal.warnings[0], 'Estratto pubblico controllato.')
assert.equal(restoredLocal.sources[0].url, 'https://example.org/norma')
assert.doesNotMatch(JSON.stringify(legacyLocalReply.entry), /NON-CONSERVARE-CONTESTO/)
const persistedPublic = JSON.parse(JSON.stringify(preservedReading.entry))
assert.equal(persistedPublic.meta.publicAnswer.sources[0].sha256, 'a'.repeat(64))
assert.doesNotMatch(JSON.stringify(persistedPublic), /NON-CONSERVARE-CONTESTO/)
const restoredPublicHtml = hooks.buildAnswerHtml(hooks.conversationEntryPayload(persistedPublic), { includeExports: false })
assert.match(restoredPublicHtml, /href="https:\/\/example\.org\/norma"/)
assert.match(restoredPublicHtml, /Estratti selezionati/)
assert.match(restoredPublicHtml, /Estratto pubblico controllato/)
assert.match(restoredPublicHtml, /Avvisi/)
assert.doesNotMatch(restoredPublicHtml, /Scarica Word/)
assert.equal(hooks.publicAnswerMemory({ answer: 'Risposta dello studio', structured_context: { private: true } }), null)
const restoredInterrupted = hooks.conversationEntryPayload(JSON.parse(JSON.stringify(interruptedPublic.entry)))
assert.equal(restoredInterrupted.disable_exports, true)
assert.equal(restoredInterrupted.public_web_synthesis.status, 'stream_incomplete')
console.log('lex_assistant_render.test.mjs OK')

// La sostituzione della fase di attesa non sposta chi sta leggendo messaggi precedenti.
let progressTop = 400
const progressScroller = { scrollHeight: 2200, clientHeight: 400, get scrollTop() { return progressTop }, set scrollTop(v) { progressTop = v } }
const progressBubble = { set innerHTML(v) { progressTop += 824 }, querySelector() { return null } }
hooks.setRequestElementsForTest({ widget: { dataset: {} }, messages: progressScroller, bubble: progressBubble, status: null })
hooks.renderThinkingForTest()
assert.equal(progressTop, 400)

// Le scelte dei modelli devono sopravvivere al ciclo JSON di ricaricamento della chat.
const modelChoicePayload = { lex_unified_chat: { engine: 'Lex Template Atti', renderer_blocks: [
  { type: 'actions', title: 'Scegli il modello da produrre', items: [
    { label: 'Procura alle liti', href: '/template-atti/compila/CIV_PROC_001', secret: 'NON-CONSERVARE' },
    { label: 'Procura generale', href: '/template-atti/compila/CIV_PROC_002' },
    { label: 'Non eseguire', href: 'javascript:alert(1)', kind: 'mutation' },
    { label: 'Non esporre', href: 'https://example.org/privato' },
  ] },
  { type: 'actions', title: 'Azioni operative', items: [{ label: 'Scrivi', href: '/documenti/crea', kind: 'mutation' }] },
], private_context: 'NON-CONSERVARE' } };
const modelChoiceMemory = hooks.answerStateMemory(modelChoicePayload);
assert.equal(modelChoiceMemory.model_choices.length, 2);
assert.doesNotMatch(JSON.stringify(modelChoiceMemory), /NON-CONSERVARE|javascript:|documenti\/crea|example.org/);
const restoredModelChoice = hooks.conversationEntryPayload(JSON.parse(JSON.stringify({
  content: 'Scegli il modello', meta: { answerState: modelChoiceMemory },
})));
const restoredModelChoiceHtml = hooks.buildAnswerHtml(restoredModelChoice, { includeExports: false });
assert.match(restoredModelChoiceHtml, /Scegli il modello da produrre/);
assert.match(restoredModelChoiceHtml, /href="\/template-atti\/compila\/CIV_PROC_001"/);
assert.match(restoredModelChoiceHtml, /Procura generale/);
assert.doesNotMatch(restoredModelChoiceHtml, /javascript:|Non eseguire|Non esporre/);

const procuraRtf = hooks.buildAnswerHtml({
  answer: 'Bozza della procura',
  lex_unified_chat: { renderer_blocks: [{ type: 'actions', items: [{
    label: 'Scarica bozza RTF della procura',
    kind: 'download',
    href: '/template-atti/compila/CIV_PROC_001/bozza-rtf?id_cliente=CL1',
  }] }] },
})
assert.match(procuraRtf, /download href="\/template-atti\/compila\/CIV_PROC_001\/bozza-rtf[?]id_cliente=CL1"/)

const versionPath = '/fascicoli/F1/documenti/D1/versioni/1/scarica?impronta=' + 'a'.repeat(64)
const renderVersionDownload = href => hooks.buildAnswerHtml({
  answer: 'Storico del documento',
  lex_unified_chat: { renderer_blocks: [{ type: 'actions', items: [{
    label: 'Scarica la versione',
    kind: 'download',
    href,
  }] }] },
})
assert.ok(renderVersionDownload(versionPath).includes('download href="' + versionPath + '"'))
assert.doesNotMatch(renderVersionDownload(versionPath + '&altro=1'), /download href=/)
assert.doesNotMatch(renderVersionDownload('https://example.com' + versionPath), /download href=/)

const mailDownload = '/email-ordinaria/messaggio/posta-1/allegato/0?download=1'
assert.ok(renderVersionDownload(mailDownload).includes('download href="' + mailDownload + '"'))
assert.doesNotMatch(renderVersionDownload(mailDownload.replace('/posta-1/', '/%2e%2e/')), /download href=/)
assert.doesNotMatch(renderVersionDownload(mailDownload + '&extra=1'), /download href=/)

const documentAction = { kind: 'document_tool', href: '/strumenti-legali/?tool=confronta_testi', label: 'Confronta testi' }
const documentToolPayload = {
  answer: 'Scegli le due versioni.',
  disable_exports: true,
  lex_unified_chat: { renderer_blocks: [{ type: 'actions', title: 'Strumento documentale', items: [
    { ...documentAction, href: 'https://example.invalid/' }, documentAction,
  ] }] },
}
const documentToolHtml = hooks.buildAnswerHtml(documentToolPayload)
assert.match(documentToolHtml, /href="\/strumenti-legali\/\?tool=confronta_testi">/)
assert.doesNotMatch(documentToolHtml, /example\.invalid|Scarica Word/)
const restoredDocumentTool = hooks.conversationEntryPayload({
  content: documentToolPayload.answer,
  meta: { answerState: hooks.answerStateMemory(documentToolPayload) },
})
assert.match(hooks.buildAnswerHtml(restoredDocumentTool), /href="\/strumenti-legali\/\?tool=confronta_testi">/)

const trascrizione = hooks.buildAnswerHtml({
  answer: 'Testo estratto dal documento archiviato.',
  lex_unified_chat: { renderer_blocks: [
    { type: 'document_text', title: 'Allegato.txt', subtitle: 'Pagina 1 di 1', text: 'Prima riga\n<script>Nuova riga</script>' },
  ] },
})
assert.match(trascrizione, /<pre>Prima riga\n&lt;script&gt;Nuova riga&lt;\/script&gt;<\/pre>/)
assert.doesNotMatch(trascrizione, /<script>/)

for (const href of [
  '/admin/database/export',
  '/api/v1/ui/import/quickorganizer/' + 'a'.repeat(32) + '/pacchetto',
  '/api/v1/ui/import/quickorganizer/' + 'a'.repeat(32) + '/originale/0',
  '/api/v1/ui/import/quickorganizer/preparazione/' + 'a'.repeat(32) + '/avviatore.cmd?lex=' + 'b'.repeat(24),
]) {
  const html = hooks.buildAnswerHtml({ answer: 'Scaricabile', lex_unified_chat: {
    renderer_blocks: [{ type: 'actions', items: [{ label: 'Scarica', kind: 'download', href }] }],
  } })
  assert.ok(html.includes('download href="' + href + '"'))
}

// Risposta pronta su uno strumento non certo: le alternative (placement «top») stanno sopra la risposta, le fonti sotto.
{
  const domanda = 'Possiamo impugnare la sentenza? (strumento: ricorso per cassazione civile)'
  const html = hooks.buildAnswerHtml({ answer: '**Ho preparato la risposta per: appello civile**', lex_unified_chat: {
    engine: 'Lex — harness passo per passo',
    renderer_blocks: [
      { type: 'actions', placement: 'top', title: 'Se invece il caso è…',
        items: [{ kind: 'lex_strumento', label: 'ricorso per cassazione civile', prompt: domanda }] },
      { type: 'source_card', title: 'Fonti', items: [{ title: 'Normattiva — art. 325 c.p.c.', url: 'https://www.normattiva.it/x' }] },
    ],
  } }, { includeExports: false })
  const pulsante = html.indexOf('data-lex-action="' + domanda + '"')
  const risposta = html.indexOf('Ho preparato la risposta per')
  const fonti = html.indexOf('Normattiva — art. 325 c.p.c.')
  assert.ok(pulsante >= 0 && risposta >= 0 && fonti >= 0)
  assert.ok(html.indexOf('Se invece il caso è…') < risposta, 'le alternative stanno sopra la risposta')
  assert.ok(pulsante < risposta && risposta < fonti, 'pulsante sopra, fonti sotto')
  assert.equal(html.split('data-lex-action=').length - 1, 1)
}

// Collaudo chat 07/12/2026: «(/strumenti-legali/?tool=garanzia_vizi_vendita)» diventava «tool=garanziavizivendita»
// perché i trattini bassi dell'indirizzo erano letti come corsivo.
const calcolatore = hooks.renderInlineMarkdown('compilarli in Strumenti legali (/strumenti-legali/?tool=garanzia_vizi_vendita).')
assert.match(calcolatore, /href="\/strumenti-legali\/\?tool=garanzia_vizi_vendita"/)
assert.doesNotMatch(calcolatore, /<em>/)
assert.match(hooks.renderInlineMarkdown('una parola _in corsivo_ resta corsiva'), /<em>in corsivo<\/em>/)
assert.doesNotMatch(hooks.renderInlineMarkdown('codice cau_reclamo_cautelare nel testo'), /<em>/)
