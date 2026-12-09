// Flusso nativo: lista Letture -> decisione professionale -> campo della scheda.
import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'

export async function runQualification(browser, fixture, viewportName, viewport) {
  const data = fixture.qualification
  const current = data.cases[viewportName]
  const base = new URL(fixture.base_url)
  const context = await browser.newContext({ viewport, locale: 'it-IT', timezoneId: 'Europe/Rome' })
  context.setDefaultTimeout(18000)
  const page = await context.newPage()
  const result = { viewport: viewportName, passed: false, business_api_mocked: false, checks: [] }
  const errors = [], consoles = [], external = [], failed = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => { if (message.type() === 'error') consoles.push(message.text()) })
  page.on('response', response => {
    if (response.status() >= 400 && new URL(response.url()).pathname.startsWith('/api/')) {
      failed.push({ url: response.url(), status: response.status() })
    }
  })
  await context.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === base.origin || ['data:', 'blob:'].includes(url.protocol)) await route.continue()
    else { external.push(url.origin); await route.abort('blockedbyclient') }
  })
  const path = '/api/v1/ui/fascicoli/' + current.id + '/letture'
  const preview = new URL('/api/v1/ui/redazione-atti/anteprima/MON_011', base)
  preview.searchParams.set('id_fascicolo', current.id)
  const panel = page.locator('section[aria-label="Decorrenze delle notifiche"]')
  const row = panel.locator('[data-fatto-id="' + current.fatto_id + '"]')
  async function screenshot(stage) {
    const name = 'decorrenza-' + stage + '-' + viewportName
    await page.screenshot({ path: join(fixture.output_dir, name + '.png'),
      fullPage: true, animations: 'disabled', scale: 'css' })
    if (await panel.isVisible()) await panel.screenshot({
      path: join(fixture.output_dir, name + '-panel.png'), animations: 'disabled', scale: 'css',
    })
    await writeFile(join(fixture.output_dir, name + '.html'), await page.content())
    if (stage === 'da-qualificare' || stage === 'qualificata') {
      await row.locator('dl').evaluate(element =>
        element.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' }))
      await page.screenshot({
        path: join(fixture.output_dir, 'decorrenza-visibile-' + stage + '-' + viewportName + '.png'),
        fullPage: false, animations: 'disabled', scale: 'css',
      })
    }
  }
  async function field() {
    const response = await context.request.get(preview.href)
    assert.equal(response.status(), 200)
    const payload = await response.json()
    assert.equal(payload.ok, true, JSON.stringify(payload))
    return payload.compilazione.campi.find(item => item.campo === 'scadenza_opposizione')
  }
  try {
    const login = await context.request.post(new URL('/login', base).href, {
      form: { username: data.user, password: data.password }, maxRedirects: 0,
    })
    assert.equal(login.status(), 302)
    const initial = await field()
    assert.equal(initial.valore, undefined)
    assert.ok(initial.motivi_decorrenza.includes('qualificazione_professionale_mancante'))
    const waiting = page.waitForResponse(response => new URL(response.url()).pathname === path)
    await page.goto(new URL('/fascicoli/' + current.id + '#lettura-fascicolo', base).href,
      { waitUntil: 'domcontentloaded' })
    const listResponse = await waiting
    assert.equal(listResponse.status(), 200)
    const list = await listResponse.json()
    assert.equal(list.ok, true)
    const selected = list.letture.archivio.decorrenze_notifica.items.find(item => item.id === current.fatto_id)
    assert.equal(selected.stato, 'da_qualificare')
    assert.equal(selected.destinatario_pec, current.destinatario_pec)
    await row.getByText(current.destinatario_pec, { exact: true }).waitFor()
    await row.getByText('Da qualificare se pertinente', { exact: true }).waitFor()
    await panel.scrollIntoViewIfNeeded()
    let geometry = await page.evaluate(() => ({
      width: innerWidth, scroll: document.documentElement.scrollWidth,
    }))
    assert.ok(geometry.scroll <= geometry.width + 1, JSON.stringify(geometry))
    await screenshot('da-qualificare')
    const deciding = page.waitForResponse(response =>
      new URL(response.url()).pathname === path + '/fatti/' + current.fatto_id
        && response.request().method() === 'POST')
    await row.getByRole('button', { name: 'Confermo la decorrenza', exact: true }).click()
    const decision = await deciding
    assert.equal(decision.status(), 200)
    assert.equal((await decision.json()).ok, true)
    assert.deepEqual(decision.request().postDataJSON(), {
      esito: 'confermata', valore: '', qualificazione: { revisione: selected.revisione },
    })
    await row.getByText('Decorrenza qualificata', { exact: true }).waitFor()
    const resolved = await field()
    assert.equal(resolved.valore, '01/06/2026')
    assert.equal(resolved.data_base, '2026-04-20')
    assert.equal(resolved.fonti_decorrenza[0].fatto_id, current.fatto_id)
    assert.equal(resolved.fonti_decorrenza[0].atto_documento_id, current.atto_id)
    assert.equal(resolved.fonti_decorrenza[0].destinatario_pec, current.destinatario_pec)
    await page.reload({ waitUntil: 'domcontentloaded' })
    await row.getByText('Decorrenza qualificata', { exact: true }).waitFor()
    geometry = await page.evaluate(() => ({ width: innerWidth, scroll: document.documentElement.scrollWidth }))
    assert.ok(geometry.scroll <= geometry.width + 1, JSON.stringify(geometry))
    await screenshot('qualificata')
    assert.deepEqual(errors, [])
    assert.deepEqual(consoles, [])
    assert.deepEqual(external, [])
    assert.deepEqual(failed, [])
    result.checks.push('native-list-professional-qualification-required', 'browser-post-current-revision',
      'native-compilation-same-act-recipient-proof', 'persisted-after-reload', 'no-js-error-no-overflow')
    Object.assign(result, { passed: true, geometry, fact_id: current.fatto_id,
      proof_sql_revision: resolved.fonti_decorrenza[0].revisione_sql })
  } catch (error) {
    result.error = error.stack || String(error)
    await screenshot('failure').catch(() => {})
  } finally {
    Object.assign(result, { jsErrors: errors, consoleErrors: consoles, external, failed })
    await context.close()
  }
  return result
}
