// Browser tecnico sul bundle reale; database sintetici e nessuna API business sostituita.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { createInterface } from 'node:readline'
import { runQualification } from './reading_qualification_browser.mjs'

const require = createRequire(new URL('../../frontend/package.json', import.meta.url))
const { chromium } = require('playwright')
const fixture = JSON.parse(await readFile(process.argv[2], 'utf8'))
const base = new URL(fixture.base_url)
assert.equal(base.href, 'http://127.0.0.1:8080/')
await mkdir(fixture.output_dir, { recursive: true })
const report = { ok: false, passed: false, synthetic_only: true, business_api_mocked: false, cases: [] }
const pending = new Map()
const input = createInterface({ input: process.stdin })
let sequence = 0
input.on('line', line => {
  const result = JSON.parse(line)
  const waiter = pending.get(result.id)
  if (waiter) {
    pending.delete(result.id)
    clearTimeout(waiter.timer)
    result.ok ? waiter.resolve() : waiter.reject(new Error('Mutazione fixture rifiutata'))
  }
})
async function fixtureAction(action) {
  const id = ++sequence
  const promise = new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('Timeout fixture: ' + action)) }, 15000)
    pending.set(id, { resolve, reject, timer })
  })
  process.stdout.write('FIXTURE_ACTION=' + JSON.stringify({ id, action }) + '\n')
  return promise
}

const endpoint = '/api/v1/ui/notifiche-legali/originali-notificati'
const panelSelector = 'section[aria-label="Originali notificati"]'
const expected = new Map(fixture.expected.map(item =>
  [item.snapshotPlanId + ':' + item.snapshotAttachmentId, item]))
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex')
const browser = await chromium.launch({ headless: true })
report.browser_version = browser.version()

function waitOriginals(page, fid, offset = 0) {
  return page.waitForResponse(response => {
    const url = new URL(response.url())
    return url.pathname === endpoint && url.searchParams.get('fascicolo_id') === fid
      && Number(url.searchParams.get('offset') || 0) === offset
  })
}
async function readPage(response, fid, offset) {
  assert.equal(response.status(), 200, await response.text())
  assert.equal(response.headers()['cache-control'], 'private, no-store')
  const payload = await response.json()
  assert.equal(payload.ok, true)
  assert.equal(payload.fascicoloId, fid)
  assert.equal(payload.paginationUnit, 'snapshot_plan')
  assert.equal(payload.offset, offset)
  assert.equal(payload.limit, 25)
  return payload
}
async function assertGeometry(page, panel) {
  await panel.scrollIntoViewIfNeeded()
  const dimensions = await page.evaluate(() => ({
    width: innerWidth, scroll: document.documentElement.scrollWidth,
  }))
  assert.ok(dimensions.scroll <= dimensions.width + 1, JSON.stringify(dimensions))
  const box = await panel.boundingBox()
  assert.ok(box && box.x >= -1 && box.x + box.width <= dimensions.width + 1, 'Pannello fuori viewport')
  return dimensions
}
async function capture(page, name) {
  await page.screenshot({ path: join(fixture.output_dir, name + '.png'),
    fullPage: true, animations: 'disabled', scale: 'css' })
  const panel = page.locator(panelSelector)
  if (await panel.isVisible()) await panel.screenshot({
    path: join(fixture.output_dir, name + '-panel.png'), animations: 'disabled', scale: 'css',
  })
  await writeFile(join(fixture.output_dir, name + '.html'), await page.content())
}

async function run(viewportName, viewport) {
  const result = { viewport: viewportName, passed: false, checks: [] }
  report.cases.push(result)
  const context = await browser.newContext({ viewport, locale: 'it-IT', timezoneId: 'Europe/Rome',
    acceptDownloads: true })
  context.setDefaultTimeout(18000)
  const jsErrors = [], consoleErrors = [], badAssets = [], external = [], apiFailures = [], originalRequests = []
  const expectedFailures = []
  await context.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === base.origin || ['data:', 'blob:'].includes(url.protocol)) await route.continue()
    else { external.push(url.origin); await route.abort('blockedbyclient') }
  })
  const page = await context.newPage()
  page.on('pageerror', error => jsErrors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error') consoleErrors.push({ message: message.text(), url: message.location().url })
  })
  page.on('request', request => {
    if (new URL(request.url()).pathname === endpoint) originalRequests.push(request.url())
  })
  page.on('response', response => {
    const url = new URL(response.url())
    if (response.status() >= 400 && url.pathname.startsWith('/static/')) badAssets.push(response.url())
    if (response.status() >= 400 && url.pathname.startsWith('/api/')) {
      apiFailures.push({ url: response.url(), status: response.status() })
    }
  })
  try {
    const login = await context.request.post(new URL('/login', base).href, {
      form: { username: fixture.user, password: fixture.password }, maxRedirects: 0,
    })
    assert.equal(login.status(), 302)
    assert.equal(new URL(login.headers().location || '/', base).origin, base.origin)
    const populated = fixture.cases.populated
    let first
    if (viewportName === 'desktop') {
      await page.goto(new URL('/fascicoli/' + populated + '#profilo', base).href,
        { waitUntil: 'domcontentloaded' })
      await page.locator('#documenti > summary').waitFor({ state: 'visible' })
      await page.waitForTimeout(300)
      assert.equal(originalRequests.length, 0, 'Originali caricati prima di aprire Documenti')
      const waiting = waitOriginals(page, populated)
      await page.locator('#documenti > summary').click()
      first = await readPage(await waiting, populated, 0)
      result.checks.push('lazy-no-get-before-open')
    } else {
      const waiting = waitOriginals(page, populated)
      await page.goto(new URL('/fascicoli/' + populated + '#documenti', base).href,
        { waitUntil: 'domcontentloaded' })
      first = await readPage(await waiting, populated, 0)
    }
    const panel = page.locator(panelSelector)
    await panel.locator('article').first().waitFor({ state: 'visible' })
    assert.equal(new Set(first.items.map(item => item.snapshotPlanId)).size, 25)
    assert.equal(first.hasMore, true)
    assert.equal(first.nextOffset, 25)
    assert.equal(await panel.locator('article').count(), first.items.length)
    const nextResponse = waitOriginals(page, populated, 25)
    await panel.getByRole('button', { name: 'Carica altri originali notificati', exact: true }).click()
    const next = await readPage(await nextResponse, populated, 25)
    assert.equal(next.hasMore, false)
    assert.equal(next.nextOffset, fixture.plan_count)
    const items = [...first.items, ...next.items]
    assert.equal(new Set(items.map(item => item.snapshotPlanId)).size, fixture.plan_count)
    assert.equal(items.length, fixture.expected.length)
    assert.equal(new Set(items.map(item => item.snapshotPlanId + ':' + item.snapshotAttachmentId)).size, items.length)
    await panel.locator('article').nth(items.length - 1).waitFor({ state: 'attached' })
    assert.equal(await panel.locator('article').count(), items.length)
    assert.equal(await panel.getByRole('button', { name: 'Carica altri originali notificati', exact: true }).count(), 0)
    for (const item of items) {
      const stored = expected.get(item.snapshotPlanId + ':' + item.snapshotAttachmentId)
      assert.ok(stored, 'Piano di un fascicolo estraneo nella risposta')
      assert.equal(item.sha256, stored.sha256)
      assert.equal(item.evidenceType, 'local_signer_smtp_ack')
      assert.equal(item.deliveryCertified, false)
      assert.equal(item.sent[0].senderPec, 'studio@example.test')
      assert.equal(item.sent[0].recipientPec, 'parte@example.test')
      assert.equal(item.sent[0].fiscalId, 'CODICEFISCALE01')
    }
    const text = await panel.innerText()
    assert.match(text, /originale notificato/)
    assert.match(text, /studio@example\.test/)
    assert.match(text, /parte@example\.test/)
    assert.match(text, /CODICEFISCALE01/)
    assert.match(text, /10:30:00/)
    result.geometry = await assertGeometry(page, panel)
    await capture(page, 'populated-' + viewportName)
    result.checks.push('native-plans-pagination-28', 'original-metadata-visible')
    const link = panel.getByRole('link', { name: 'Scarica originale', exact: true }).first()
    const downloadPath = await link.getAttribute('href')
    const source = items.find(item => item.downloadPath === downloadPath)
    assert.ok(source)
    const downloading = page.waitForEvent('download')
    await link.click()
    const download = await downloading
    assert.equal(await download.failure(), null)
    const data = await readFile(await download.path())
    assert.equal(sha256(data), source.sha256)
    const direct = await context.request.get(new URL(downloadPath, base).href)
    assert.equal(direct.status(), 200)
    assert.equal(direct.headers()['cache-control'], 'private, no-store')
    assert.equal(sha256(await direct.body()), source.sha256)
    result.download = { sha256: sha256(data), bytes: data.length, filename: download.suggestedFilename() }
    result.checks.push('ui-download-frozen-bytes-after-source-replaced')

    const sheetLink = panel.getByRole('link', { name: 'Scheda dell’invio', exact: true }).first()
    assert.equal(await sheetLink.getAttribute('href'), source.accompanyingPdfPath)
    const gettingSheet = page.waitForEvent('download')
    await sheetLink.click()
    const sheetDownload = await gettingSheet
    assert.equal(await sheetDownload.failure(), null)
    const sheetData = await readFile(await sheetDownload.path())
    assert.equal(sheetData.subarray(0, 5).toString('ascii'), '%PDF-')
    assert.match(sheetDownload.suggestedFilename(), /\(originale notificato\).*scheda invio\.pdf$/)
    const sheetText = execFileSync('python', ['-c',
      'import io, sys; from pypdf import PdfReader; print("\\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(sys.stdin.buffer.read())).pages))'],
      { input: sheetData, encoding: 'utf8', maxBuffer: 2 * 1024 * 1024 })
    for (const value of ['(originale notificato)', source.sha256, source.notificationId,
      source.snapshotPlanId, '10:30:00', 'Europe/Rome', 'UTC+01:00',
      'non è una ricevuta RAC o RdAC', 'non attesta la consegna',
      ...source.sent.flatMap(sent => [sent.senderPec, sent.recipientPec, sent.fiscalId, sent.messageId])]) {
      assert.ok(sheetText.includes(value), 'Metadato assente dalla scheda PDF: ' + value)
    }
    const sheetDirect = await context.request.get(new URL(source.accompanyingPdfPath, base).href)
    assert.equal(sheetDirect.status(), 200)
    assert.equal(sheetDirect.headers()['cache-control'], 'private, no-store')
    assert.match(sheetDirect.headers()['content-type'], /^application\/pdf/)
    const originalAgain = await context.request.get(new URL(source.downloadPath, base).href)
    assert.equal(sha256(await originalAgain.body()), source.sha256)
    await writeFile(join(fixture.output_dir, 'scheda-invio-' + viewportName + '.pdf'), sheetData)
    const sheetPng = execFileSync('python', ['-c', 'import sys, pymupdf; doc=pymupdf.open(stream=sys.stdin.buffer.read(), filetype="pdf"); sys.stdout.buffer.write(doc[0].get_pixmap(matrix=pymupdf.Matrix(1.5,1.5), alpha=False).tobytes("png"))'], { input: sheetData, maxBuffer: 8 * 1024 * 1024 })
    await writeFile(join(fixture.output_dir, 'scheda-invio-' + viewportName + '-pagina1.png'), sheetPng)
    result.sheet_download = { first_page_png_sha256: sha256(sheetPng), sha256: sha256(sheetData), bytes: sheetData.length,
      filename: sheetDownload.suggestedFilename(), frozen_metadata_verified: true }
    result.checks.push('ui-download-separate-submission-sheet-native-pdf', 'sheet-preserves-original-sha')

    const emptyWait = waitOriginals(page, fixture.cases.empty)
    await page.goto(new URL('/fascicoli/' + fixture.cases.empty + '#documenti', base).href,
      { waitUntil: 'domcontentloaded' })
    const empty = await readPage(await emptyWait, fixture.cases.empty, 0)
    assert.deepEqual(empty.items, [])
    await page.locator(panelSelector).getByText(
      'Non sono presenti originali notificati registrati con i riferimenti di invio.', { exact: true }).waitFor()
    assert.equal(await page.locator(panelSelector).locator('article').count(), 0)
    await assertGeometry(page, page.locator(panelSelector))
    await capture(page, 'empty-' + viewportName)
    const prepared = await context.request.get(new URL(fixture.prepared_only[0].downloadPath, base).href)
    assert.equal(prepared.status(), 404, 'La sola preparazione non costituisce un originale notificato')
    const preparedSheet = new URL(fixture.prepared_only[0].downloadPath, base)
    preparedSheet.pathname += '/scheda.pdf'
    assert.equal((await context.request.get(preparedSheet.href)).status(), 404)
    result.checks.push('empty-and-prepared-only-unpublished')

    const denied = await context.request.get(new URL(
      endpoint + '?fascicolo_id=' + fixture.cases.denied + '&limit=25&offset=0', base).href)
    assert.equal(denied.status(), 403)
    const deniedText = await denied.text()
    assert.ok(!deniedText.includes(fixture.hidden[0].snapshotPlanId))
    assert.equal((await denied.json()).ok, false)
    const deniedDownload = await context.request.get(new URL(fixture.hidden[0].downloadPath, base).href)
    assert.equal(deniedDownload.status(), 403)
    const deniedSheet = new URL(fixture.hidden[0].downloadPath, base)
    deniedSheet.pathname += '/scheda.pdf'
    assert.equal((await context.request.get(deniedSheet.href)).status(), 403)
    const foreignPlan = new URL(fixture.hidden[0].downloadPath, base)
    foreignPlan.searchParams.set('fascicolo_id', populated)
    assert.equal((await context.request.get(foreignPlan.href)).status(), 404)
    foreignPlan.pathname += '/scheda.pdf'
    assert.equal((await context.request.get(foreignPlan.href)).status(), 404)
    result.checks.push('native-other-case-list-download-denied')

    if (viewportName === 'desktop') {
      let response = waitOriginals(page, fixture.cases.revocable)
      await page.goto(new URL('/fascicoli/' + fixture.cases.revocable + '#documenti', base).href,
        { waitUntil: 'domcontentloaded' })
      await readPage(await response, fixture.cases.revocable, 0)
      await page.locator(panelSelector).getByText(
        'Non sono presenti originali notificati registrati con i riferimenti di invio.', { exact: true }).waitFor()
      await fixtureAction('revoke')
      try {
        response = waitOriginals(page, fixture.cases.revocable)
        await page.locator(panelSelector).getByRole('button', { name: 'Aggiorna originali notificati' }).click()
        const failed = await response
        assert.equal(failed.status(), 403)
        expectedFailures.push({ url: failed.url(), status: 403 })
        await page.locator(panelSelector).getByRole('alert').getByText(
          'Non puoi consultare gli originali di questo fascicolo.', { exact: true }).waitFor()
        assert.equal(await page.locator(panelSelector).locator('article').count(), 0)
        await assertGeometry(page, page.locator(panelSelector))
        await capture(page, 'permission-revoked-desktop')
      } finally {
        await fixtureAction('restore')
      }
      result.checks.push('real-share-revocation-panel-403')
      response = waitOriginals(page, fixture.cases.revocable)
      await page.locator(panelSelector).getByRole('button', { name: 'Riprova consultazione', exact: true }).click()
      await readPage(await response, fixture.cases.revocable, 0)
      await page.locator(panelSelector).getByRole('alert').waitFor({ state: 'detached' })
      await fixtureAction('schema-unavailable')
      try {
        response = waitOriginals(page, fixture.cases.revocable)
        await page.locator(panelSelector).getByRole('button', { name: 'Aggiorna originali notificati' }).click()
        const failed = await response
        assert.equal(failed.status(), 503)
        expectedFailures.push({ url: failed.url(), status: 503 })
        await page.locator(panelSelector).getByRole('alert').getByText(
          'Gli originali notificati non sono disponibili. Riprova la consultazione.', { exact: true }).waitFor()
        await assertGeometry(page, page.locator(panelSelector))
        await capture(page, 'schema-error-desktop')
      } finally {
        await fixtureAction('schema-restore')
      }
      response = waitOriginals(page, fixture.cases.revocable)
      await page.locator(panelSelector).getByRole('button', { name: 'Riprova consultazione', exact: true }).click()
      await readPage(await response, fixture.cases.revocable, 0)
      await page.locator(panelSelector).getByRole('alert').waitFor({ state: 'detached' })
      result.checks.push('real-schema-error-503-and-recovery')
    }
    await page.waitForTimeout(250)
    const unexpectedFailures = apiFailures.filter(failure =>
      !expectedFailures.some(expected => expected.url === failure.url && expected.status === failure.status))
    const unexpectedConsoles = consoleErrors.filter(error =>
      !(error.message.startsWith('Failed to load resource:') && expectedFailures.some(expected =>
        expected.url === error.url && error.message.includes(String(expected.status)))))
    Object.assign(result, { jsErrors, consoleErrors, expected_http_errors: expectedFailures,
      unexpected_http_errors: unexpectedFailures, unexpected_console_errors: unexpectedConsoles,
      badAssets, external })
    assert.deepEqual(jsErrors, [])
    assert.deepEqual(unexpectedConsoles, [])
    assert.deepEqual(unexpectedFailures, [])
    assert.deepEqual(badAssets, [])
    assert.deepEqual(external, [])
    result.passed = true
  } catch (error) {
    result.error = error.stack || String(error)
    result.jsErrors = jsErrors
    result.consoleErrors = consoleErrors
    result.apiFailures = apiFailures
    await capture(page, 'failure-' + viewportName).catch(() => {})
    throw error
  } finally {
    await context.close()
  }
}

try {
  for (const [name, viewport] of Object.entries({
    desktop: { width: 1440, height: 1000 },
    tablet: { width: 1024, height: 900 },
    mobile: { width: 390, height: 844 },
  })) await run(name, viewport)
  report.qualifications = []
  for (const [name, viewport] of Object.entries({
    desktop: { width: 1440, height: 1000 }, tablet: { width: 1024, height: 900 }, mobile: { width: 390, height: 844 },
  })) report.qualifications.push(await runQualification(browser, fixture, name, viewport))
  report.ok = report.passed = report.cases.length === 3 && report.cases.every(item => item.passed)
    && report.qualifications.length === 3 && report.qualifications.every(item => item.passed)
} catch (error) {
  report.error = error.stack || String(error)
} finally {
  await browser.close()
  input.close()
  await writeFile(join(fixture.output_dir, 'browser.json'), JSON.stringify(report, null, 2))
  console.log('READING_BROWSER_JSON=' + JSON.stringify(report))
}
process.exitCode = report.ok ? 0 : 1
