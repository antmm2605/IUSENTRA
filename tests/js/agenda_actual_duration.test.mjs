import './support/resolve_ts_extensionless.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildAgendaPageData, normalizeAgendaEvent, moveEventToDateTime } from '../../frontend/src/agendaData.ts'

test('durate brevi persistite e spostamenti mantengono i minuti effettivi', () => {
  for (const minutes of [1, 5, 10, 15, 60]) {
    const event = normalizeAgendaEvent({ id: 'controllato', title: 'Collaudo', start: '2026-10-19T09:00:00', durata_minuti: minutes })
    assert.ok(event)
    assert.equal((Date.parse(event.end) - Date.parse(event.start)) / 60000, minutes)
    assert.equal(event.durationLabel, minutes < 60 ? `${minutes} min` : '1 h')
    const moved = moveEventToDateTime(event, '2026-10-20', '10:00')
    assert.equal(Date.parse(moved.end) - Date.parse(moved.start), minutes * 60000)
    assert.equal(moved.durationLabel, event.durationLabel)
  }
})

test('durate non valide usano un intervallo finito e il termine esplicito prevale', () => {
  for (const duration of ['', 'non valido', -5, 0, Infinity]) {
    const event = normalizeAgendaEvent({ start: '2026-10-19T09:00:00', duration })
    assert.equal(Date.parse(event.end) - Date.parse(event.start), 60 * 60000)
  }
  const event = normalizeAgendaEvent({ start: '2026-10-19T09:00:00', end: '2026-10-19T09:05:00', duration: 60 })
  assert.equal(event.durationLabel, '5 min')
})

test('elenco Agenda: un periodo su due mesi contiene i soli giorni con eventi compresi', () => {
  const events = ['2027-01-29', '2027-01-30', '2027-02-02', '2027-02-03'].map(date =>
    normalizeAgendaEvent({ id: date, title: date, start: date + 'T09:00:00' }))
  const anchor = new Date(2027, 0, 30)
  const periodo = { from: anchor, to: new Date(2027, 1, 2) }
  const elenco = buildAgendaPageData(events, anchor, 'test', 'timeline', periodo)
  assert.deepEqual(elenco.days.map(day => day.iso), ['2027-01-30', '2027-02-02'])
  assert.deepEqual(elenco.days.flatMap(day => day.events.map(event => event.id)), ['2027-01-30', '2027-02-02'])
  assert.equal(elenco.summary.week, 2)
  assert.equal(buildAgendaPageData(events, anchor, 'test', 'timeline').days.length, 31)
})
