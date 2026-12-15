import {chromium} from 'playwright'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'

const web = name=>readFileSync(new URL('../../web/'+name,import.meta.url),'utf8')
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
try {
  for (const role of ['studio','cliente','negato','scaduto']) {
    const page = await browser.newPage({viewport:{width:375,height:720}})
    page.setDefaultTimeout(4000)
    const portal = role==='cliente' || role==='scaduto'
    const account = {user:{username:'utente'},tenant:{slug:'studio'},permissions:role==='negato'?[]:['agenda.leggi']}
    const context = portal ? '<div id="portale-token-react-root" data-token="test"></div>' :
      '<script type="application/json" id="iusentra-react-bootstrap">'+JSON.stringify(account)+'</script>'
    const selectedCase = role==='studio' ? '<div class="iu-ruolo-scheda__piede"><a href="/fascicoli/case-fixture">Apri il fascicolo</a></div>' : ''
    const html = '<meta name="viewport" content="width=device-width"><style>'+web('static/lex-colloquio.css')+'</style>'+context+selectedCase+web('templates/_lex_colloquio.html')
    let revoked = role==='scaduto'
    await page.route('**/*',async route=>{
      const url = new URL(route.request().url())
      if (url.pathname==='/' || url.pathname==='/agenda/collaudo') return route.fulfill({contentType:'text/html',body:html})
      if (url.pathname==='/static/js/lex-colloquio.js') return route.fulfill({contentType:'text/javascript',body:web('static/js/lex-colloquio.js')})
      assert.equal(route.request().method(),portal?'GET':'POST')
      assert.equal(url.pathname,portal?'/api/v1/pubblico/portale/test':'/api/dashboard/lex-colloquio')
      if (!portal && route.request().postDataJSON().question === 'Qual è lo stato della pratica che sto consultando?') {
        assert.equal(route.request().postDataJSON().opened,'case-fixture')
      }
      if (!portal && route.request().postDataJSON().question === 'Controlla la pratica') {
        await new Promise(resolve=>setTimeout(resolve,1900))
      }
      if (revoked) return route.fulfill({status:portal?410:403,body:'{}'})
      return route.fulfill({json:portal?
        {ok:true,sezione:'home',permessi:{vedi_fascicoli:true},fascicoli:[{titolo:'Caso A',stato:'aperto'}],scadenze:[{titolo:'Riservato'}]}:
        {ok:true,text:/^(Che udienze ci sono oggi[?]|udienze|udienze di oggi)$/i.test(route.request().postDataJSON().question)
            ? 'Udienza A' : 'Posso solo leggere il riepilogo'}})
    })
    await page.addInitScript(()=>{
      window.SpeechRecognition=class {
        static async available(){return 'available'}
        processLocally=false
        start(){if(!this.processLocally)throw Error();window.mic=this}
        abort(){window.mic=null}
      }
      Object.defineProperty(window,'speechSynthesis',{value:{
        getVoices:()=>[{lang:'it-IT',localService:true}],
        speak:s=>{window.spoken=s.text;setTimeout(()=>s.onend(),50)},cancel:()=>{}
      }})
      window.SpeechSynthesisUtterance=class {constructor(text){this.text=text}}
    })
    await page.goto(role==='studio'?'https://lex.test/agenda/collaudo':'https://lex.test/')
    await page.waitForLoadState('networkidle')
    const open=page.locator('.lex-apri')
    if (role==='negato'||revoked) {
      assert.equal(await open.isVisible(),false)
      await page.close()
      continue
    }
    await open.click()
    const panel = page.locator('[data-calibrazione]')
    assert.equal(await panel.isVisible(), !portal)
    if (!portal) {
      await panel.locator('summary').click()
      const upload = async pairs=>{
        const ready = page.waitForEvent('filechooser')
        await panel.locator('[data-importa]').click()
        await (await ready).setFiles({name:'lessico.json',mimeType:'application/json',
          buffer:Buffer.from(JSON.stringify({version:1,pairs}))})
      }
      const suggest = ()=>page.evaluate(()=>window.lexSuggerimentoLocale('Quali sono le udienxe di oggi?'))
      assert.equal(await suggest(),'')
      await upload([['udienxe','udienze']])
      await panel.getByText(/Varianti aggiunte.*1/).waitFor()
      assert.equal(await suggest(),'Quali sono le udienze di oggi?')
      await page.locator('input').fill('Quali sono le udienxe di oggi?')
      await page.locator('form button').click()
      assert.equal(await page.locator('input').inputValue(),'Quali sono le udienze di oggi?')
      await upload([['udienze','riunioni']])
      await panel.getByText(/File non valido/).waitFor()
      assert.equal(await suggest(),'')
      await panel.locator('[data-reset]').click()
      await panel.locator('summary').click()
    }
    await page.locator('input').fill('Scadenze')
    await page.getByRole('button', {name:'Chiedi',exact:true}).click()
    await page.getByText(/Posso solo leggere/).waitFor()
    assert.doesNotMatch(await page.locator('dialog').innerText(),/Riservato/)
    if (role==='studio') {
      await page.locator('input').fill('Qual è lo stato della pratica che sto consultando?')
      await page.getByRole('button', {name:'Chiedi',exact:true}).click()
      await page.getByText(/Posso solo leggere/).waitFor()
      await page.locator('.iu-ruolo-scheda__piede').evaluate(el=>{
        el.className='iu-ag-focus__actions'
        el.querySelector('a').href='/fascicoli/seconda-scheda?tab=atti'
      })
      for (const [path,expected] of [['/agenda','seconda-scheda'],['/','']]) {
        await page.evaluate(url=>history.replaceState(null,'',url),path)
        const reply = page.waitForResponse('**/api/dashboard/lex-colloquio')
        await page.locator('input').fill('Quali documenti ci sono nella pratica che sto consultando?')
        await page.getByRole('button', {name:'Chiedi',exact:true}).click()
        assert.equal((await reply).request().postDataJSON().opened,expected)
        await page.getByText(/Posso solo leggere/).waitFor()
      }
    }
    const outsideScope = portal ? ['Quali fascicoli ho oggi?'] : [
      'Qual è la prossima udienza?', 'Che udienze ho lunedì?', 'Che udienze ho il 18 gennaio?',
      'È stata consegnata la PEC per l’udienza?', 'Quali udienze ho domani?', 'Udienze e scadenze',
    ]
    for (const q of outsideScope) {
      await page.locator('input').fill(q)
      await page.getByRole('button', {name:'Chiedi',exact:true}).click()
      await page.getByText(/Posso solo leggere/).waitFor()
      assert.doesNotMatch(await page.locator('[data-risposta]').innerText(),/Udienza A|Caso A/)
    }
    if (!portal) {
      await page.locator('input').fill('Che udienze ci sono oggi?')
      await page.getByRole('button', {name:'Chiedi',exact:true}).click()
      await page.getByText(/Udienza A/).waitFor()
    }
    await page.getByText('Avvia voce').click()
    await page.waitForFunction(()=>window.mic)
    if (!portal) {
      await page.evaluate(()=>window.mic.onresult({results:[[{transcript:'Controlla la pratica'}]]}))
      await page.waitForFunction(()=>window.spoken?.includes('consulto la pratica'))
      assert.equal(await page.evaluate(()=>window.mic),null)
      await page.waitForFunction(()=>window.spoken?.includes('Posso solo leggere') && window.mic)
      await page.evaluate(()=>window.mic.onresult({results:[[{transcript:'Controlla la pratica'}]]}))
      await page.getByText('Interrompi',{exact:true}).click()
      await page.waitForTimeout(1500)
      assert.equal(await page.evaluate(()=>window.mic),null)
      assert.doesNotMatch(await page.locator('[role=status]').innerText(),/consulto/)
      await page.getByText('Avvia voce').click()
      await page.waitForFunction(()=>window.mic)
    }
    const speak=()=>page.evaluate(transcript=>window.mic.onresult({results:[[{transcript}]]}),portal?'fascicolo':'udienze')
    if (!portal) {
      await page.evaluate(()=>window.mic.onresult({results:[[{transcript:'Qual è la prossima udienza?'}]]}))
      await page.waitForFunction(()=>window.spoken?.includes('Posso solo leggere') && window.mic)
      assert.doesNotMatch(await page.locator('[data-risposta]').innerText(),/Udienza A/)
    }
    await speak()
    await page.waitForFunction(text=>window.spoken?.includes(text)&&window.mic,portal?'Caso A':'Udienza A')
    revoked=true
    await speak()
    await page.getByText(/Verifica accesso/).waitFor()
    assert.equal(await page.locator('[data-risposta]').innerText(),'')
    assert.equal(await page.evaluate(()=>window.mic),null)
    await page.getByText('Termina colloquio').click()
    assert.equal(await open.isVisible(),false)
    await page.close()
  }
  console.log('OK studio, cliente, permessi, scadenza, revoca, voce simulata e arresto')
} finally { await browser.close() }
