import assert from 'node:assert/strict'
import test from 'node:test'

import { voceMenuAttiva } from '../../frontend/src/lib/menuAttivo.ts'

const MENU = ['/agenda', '/agenda/nuovo', '/agenda/note', '/fascicoli', '/fascicoli/nuovo', '/scadenziario']
const attive = (path) => MENU.filter((href) => voceMenuAttiva(href, path, MENU))

test('su «Le mie note» si accende solo «Le mie note», non anche «Calendario»', () => {
  assert.deepEqual(attive('/agenda/note'), ['/agenda/note'])
  assert.deepEqual(attive('/agenda/note/42'), ['/agenda/note'])
})

test('su «Nuovo Appuntamento» si accende solo quella voce', () => {
  assert.deepEqual(attive('/agenda/nuovo'), ['/agenda/nuovo'])
})

test('«Calendario» resta attiva sul calendario e sulle sue pagine senza voce propria', () => {
  assert.deepEqual(attive('/agenda'), ['/agenda'])
  assert.deepEqual(attive('/agenda/abc123/modifica'), ['/agenda'])
  assert.deepEqual(attive('/fascicoli/9B9DF2A1'), ['/fascicoli'])
})

test('un indirizzo che inizia allo stesso modo ma non è figlio non accende la voce', () => {
  assert.deepEqual(attive('/agenda-condivisa'), [])
  assert.deepEqual(attive('/agenda/notevoli'), ['/agenda'])
})
