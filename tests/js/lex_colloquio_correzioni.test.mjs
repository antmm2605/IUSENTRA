import {readFileSync} from 'node:fs'
import {runInNewContext} from 'node:vm'
import assert from 'node:assert/strict'
import test from 'node:test'

const code = readFileSync(new URL('../../web/static/js/lex-colloquio.js', import.meta.url),'utf8')
test('Correzioni vocali limitate alla sessione e al lessico consentito',()=>{
  const {remember,proposed,learned} = runInNewContext(
    code.slice(code.indexOf('const learned ='),code.indexOf('correct.onclick')) +
    '\n;({remember,proposed,learned})')
  remember('le udienxe','le udienze')
  assert.equal(proposed('UDIENXE?'),'udienze?')
  assert.equal(proposed('udienxe1'),'')
  remember('termine','termini')
  remember('100','101')
  remember('udienxa','udienze')
  remember('udienze','udienxe')
  assert.equal(learned.size,1)
  learned.clear()
  assert.equal(proposed('udienxe'),'')
})
