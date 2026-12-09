// UI reale su dati temporanei; nessuna risposta API sostituita.
import assert from 'node:assert/strict'
import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { createRequire } from 'node:module'

const require = createRequire(new URL('../../frontend/package.json', import.meta.url))
const { chromium } = require('playwright')
const fixture = JSON.parse(await readFile(process.argv[2], 'utf8'))
const base = new URL(fixture.base_url)
assert.equal(base.protocol, 'http:')
assert.equal(base.hostname, '127.0.0.1')
await mkdir(fixture.output_dir, { recursive: true })
const receipt = { phase: fixture.phase, synthetic_only: true, passed: false, cases: [] }
const browser = await chromium.launch({ headless: true })
receipt.browser_version = browser.version()
const views = { desktop: { width: 1440, height: 1000 }, mobile: { width: 390, height: 844 } }
const query = 'ricercasintetica'

async function save(page, name, emit = false) {
  const png = await page.screenshot({
    path: join(fixture.output_dir, name + '.png'), type: 'png', fullPage: false,
    animations: 'disabled', scale: 'css',
  })
  await writeFile(join(fixture.output_dir, name + '.html'), await page.content())
  if (emit) {
    assert.ok(png.length <= 500000, 'Screenshot oltre il limite richiesto')
    console.log('SEARCH_SCREENSHOT_NAME=' + name + '.png')
    console.log('SEARCH_SCREENSHOT_BASE64=' + png.toString('base64'))
  }
}

async function check(role, viewportName, viewport) {
  const context = await browser.newContext({ viewport, locale: 'it-IT', timezoneId: 'Europe/Rome' })
  context.setDefaultTimeout(15000)
  const errors = [], consoles = [], assets = [], external = [], statsRequests = []
  await context.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === base.origin || ['data:', 'blob:'].includes(url.protocol)) await route.continue()
    else { external.push(url.origin); await route.abort('blockedbyclient') }
  })
  const page = await context.newPage()
  const name = fixture.phase + '-' + role + '-' + viewportName
  const result = { role, viewport: viewportName, passed: false }
  const emit = fixture.phase === 'populated' &&
    ((role === 'reader' && viewportName === 'mobile') || (role === 'admin' && viewportName === 'desktop'))
  let emitted = false
  receipt.cases.push(result)
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() !== 'error') return
    consoles.push({ message: message.text(), url: message.location().url || '' })
  })
  page.on('response', response => {
    if (new URL(response.url()).pathname === '/api/global-search/stats') statsRequests.push(response.status())
    if (response.url().includes('/static/react/') && response.status() >= 400) {
      assets.push({ status: response.status(), path: new URL(response.url()).pathname })
    }
  })
  try {
    const login = await context.request.post(base.href + 'login', {
      form: { username: fixture.users[role], password: fixture.password }, maxRedirects: 0,
    })
    assert.equal(login.status(), 302, 'Accesso reale non riuscito')
    const location = login.headers().location || '/'
    assert.equal(new URL(location, base).origin, base.origin, 'Redirect fuori dal server isolato')
    const searchWait = page.waitForResponse(r => new URL(r.url()).pathname === '/api/global-search')
    const statsWait = role === 'admin'
      ? page.waitForResponse(r => new URL(r.url()).pathname === '/api/global-search/stats')
      : Promise.resolve(null)
    const [, search, stats] = await Promise.all([
      page.goto(base.href + 'global-search?q=' + query, { waitUntil: 'domcontentloaded' }),
      searchWait, statsWait,
    ])
    assert.equal(search.status(), 200)
    const payload = await search.json()
    assert.equal(payload.ok, true)
    if (stats) assert.equal(stats.status(), 200)
    else assert.equal(role, 'reader')
    const main = page.locator('main.iu-search-page')
    await main.waitFor({ state: 'visible' })
    if (fixture.phase === 'populated') {
      assert.ok(payload.results.length > 0)
      assert.equal(Boolean(payload.indexing_required), false)
      await main.locator('.iu-search-result').first().waitFor({ state: 'visible' })
      assert.equal(await main.locator('.iu-search-result').count(), payload.results.length)
      if (role === 'reader') {
        assert.deepEqual(payload.results.map(row => row.entity_id).sort(), [...fixture.allowed].sort())
        assert.equal('stats' in payload, false)
      }
    } else {
      assert.equal(payload.indexing_required, true)
      assert.equal(payload.results.length, 0)
      await main.getByRole('heading', { name: 'Indice di ricerca da preparare' }).waitFor()
    }
    if (role === 'admin') {
      await main.getByRole('button', { name: 'Aggiorna ricerca', exact: true }).waitFor()
      assert.equal(typeof payload.stats.total, 'number')
      assert.match(await main.locator('.iu-search-hero').innerText(), /voci nell’indice/)
    } else {
      assert.equal(await main.getByRole('button', { name: 'Aggiorna ricerca', exact: true }).count(), 0)
      const hero = await main.locator('.iu-search-hero').innerText()
      assert.match(hero, /Risultati consultabili con il tuo profilo/)
      assert.doesNotMatch(hero, /0 elementi|0 voci|Indice non ancora popolato/)
    }
    await page.evaluate(() => document.fonts.ready.then(() => true))
    const size = await page.evaluate(() => ({
      viewport: innerWidth, document: document.documentElement.scrollWidth, body: document.body.scrollWidth,
    }))
    assert.ok(Math.max(size.document, size.body) <= size.viewport + 1, 'Overflow orizzontale')
    Object.assign(result, { results: payload.results.length, stats_visible: role === 'admin',
      indexing_required: Boolean(payload.indexing_required), widths: size })
    await writeFile(join(fixture.output_dir, name + '-api.json'), JSON.stringify(payload, null, 2))
    await save(page, name, emit)
    emitted = emit

    await page.getByRole('button', { name: 'Apri ricerca globale', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Ricerca globale', exact: true })
    await dialog.waitFor()
    const rapidWait = page.waitForResponse(r => new URL(r.url()).pathname === '/api/search/global')
    await dialog.getByPlaceholder('Cerca fascicolo, cliente, udienza, documento...', { exact: true }).fill(query)
    const rapidResponse = await rapidWait
    assert.equal(rapidResponse.status(), 200)
    const rapid = await rapidResponse.json()
    assert.equal(rapid.ok, true)
    if (fixture.phase === 'populated') {
      await dialog.getByRole('option').first().waitFor()
      assert.equal(await dialog.getByRole('option').count(), rapid.results.length)
      assert.ok(rapid.results.length > 0)
      if (role === 'reader') assert.ok(rapid.results.every(row => fixture.allowed.includes(row.id)))
    } else {
      assert.equal(rapid.indexing_required, true)
      assert.equal(rapid.results.length, 0)
      await dialog.getByText('Indice di ricerca da preparare', { exact: true }).waitFor()
    }
    result.topbar_results = rapid.results.length
    const rapidSize = await page.evaluate(() => ({
      viewport: innerWidth, document: document.documentElement.scrollWidth, body: document.body.scrollWidth,
    }))
    assert.ok(Math.max(rapidSize.document, rapidSize.body) <= rapidSize.viewport + 1, 'Overflow ricerca globale')
    result.topbar_widths = rapidSize
    await writeFile(join(fixture.output_dir, name + '-topbar-api.json'), JSON.stringify(rapid, null, 2))
    await save(page, name + '-topbar')
    if (fixture.phase === 'populated') {
      const unmatched = 'assenzasinteticaverificata'
      const noRapidWait = page.waitForResponse(r => new URL(r.url()).pathname === '/api/search/global')
      await dialog.getByPlaceholder('Cerca fascicolo, cliente, udienza, documento...', { exact: true }).fill(unmatched)
      const noRapid = await (await noRapidWait).json()
      assert.equal(noRapid.ok, true)
      assert.equal(Boolean(noRapid.indexing_required), false)
      assert.equal(noRapid.results.length, 0)
      await dialog.getByText('Nessun risultato trovato.', { exact: true }).waitFor()
      const noSearchWait = page.waitForResponse(r => new URL(r.url()).pathname === '/api/global-search')
      await page.goto(base.href + 'global-search?q=' + unmatched, { waitUntil: 'domcontentloaded' })
      const noSearch = await (await noSearchWait).json()
      assert.equal(noSearch.ok, true)
      assert.equal(Boolean(noSearch.indexing_required), false)
      assert.equal(noSearch.results.length, 0)
      await main.getByRole('heading', { name: 'Nessun risultato trovato', exact: true }).waitFor()
      result.no_match_distinct_from_missing_index = true
      await save(page, name + '-no-match')
    }
    if (role === 'reader') assert.deepEqual(statsRequests, [], 'Statistiche richieste senza permesso amministrativo')
    assert.deepEqual(errors, [], 'Eccezioni JavaScript')
    assert.deepEqual(consoles, [], 'Errori inattesi nella console')
    assert.deepEqual(assets, [], 'Asset React non disponibili')
    assert.deepEqual(external, [], 'Richieste fuori dal server isolato')
    result.passed = true
  } catch (error) {
    result.error = String(error)
    await save(page, name + '-failure', emit && !emitted).catch(() => {})
  } finally {
    Object.assign(result, { javascript_errors: errors, console_errors: consoles,
      asset_errors: assets, blocked_external_origins: [...new Set(external)] })
    await context.close()
  }
}

try {
  for (const [name, viewport] of Object.entries(views)) {
    for (const role of ['reader', 'admin']) await check(role, name, viewport)
  }
  receipt.passed = receipt.cases.length === 4 && receipt.cases.every(item => item.passed)
} catch (error) {
  receipt.error = String(error)
} finally {
  await browser.close()
  await writeFile(join(fixture.output_dir, fixture.phase + '-browser.json'), JSON.stringify(receipt, null, 2))
  console.log('SEARCH_BROWSER_PHASE=' + JSON.stringify(receipt))
}
process.exitCode = receipt.passed ? 0 : 1
