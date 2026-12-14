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

test('La voce prepara il seguito durante la lettura e si ferma dopo una interruzione',async()=>{
  const text = 'Parola '.repeat(12)+'fine. '+'Testo '.repeat(95)
  const chunks = [], players = []
  const ctx = {state:'running',decodeAudioData:data=>data,createBufferSource(){
    const player = {connect(){},start(){players.push(this)},stop(){this.stopped=true}}
    return player
  }}
  const {readOnServer} = runInNewContext(
    code.slice(code.indexOf('function speechChunk'),code.indexOf('const checkVoice ='))+
    '\n;({readOnServer})',{serverAudio:true,audioContext:()=>ctx,status:{},timer:null,
    setTimeout:()=>0,clearTimeout(){},stop:assert.fail,
    audioRequest:async s=>{chunks.push(s);return {arrayBuffer:()=>s}}})
  const signal = new AbortController()
  await readOnServer(signal.signal,text,assert.fail)
  assert.equal(players.length,1)
  assert.equal(chunks.length,2)
  assert.ok(chunks[0].endsWith('fine.'))
  assert.ok(chunks.every(s=>s.length<=300))
  signal.abort()
  players[0].onended()
  assert.equal(players.length,1)
  assert.ok(players[0].stopped)
})
