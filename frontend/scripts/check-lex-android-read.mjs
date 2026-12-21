import {chromium, devices} from 'playwright'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'

const web = name=>readFileSync(new URL('../../web/'+name,import.meta.url),'utf8')
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH})
try {
  for (const [portal, enabled, echo] of [[false,false,false],[false,true,false],[true,true,false],[false,true,true]]) {
    const page = await browser.newPage({...devices['Pixel 7']})
    page.setDefaultTimeout(5000)
    const account = {user:{username:'utente'},tenant:{slug:'studio'},permissions:['agenda.leggi']}
    const context = portal ? '<div id="portale-token-react-root" data-token="test"></div>' :
      '<script type="application/json" id="iusentra-react-bootstrap">'+JSON.stringify(account)+'</script>'
    const template = web('templates/_lex_colloquio.html').replace(/data-server-audio="[^"]+"/,
      'data-server-audio="'+(enabled?'enabled':'disabled')+'"')
    const html = '<meta name="csrf-token" content="synthetic-csrf">'+context+template
    const audioPath = portal ? '/api/v1/pubblico/portale/test/lex-audio' : '/api/dashboard/lex-audio'
    const summaryPath = portal ? '/api/v1/pubblico/portale/test' : '/api/dashboard/lex-colloquio'
    const questions = portal ? ['Quali fascicoli ho oggi?', 'Fascicoli'] : ['Qual è la prossima udienza?', 'Udienze di oggi']
    const expected = portal ? 'Caso A' : 'Udienza A'
    let denied = false
    const requests = []
    let aperture = 0
    const spoken = []
    const samples = []
    const dialogue = []
    await page.route('https://lex.test/**',async route=>{
      const req = route.request()
      const path = new URL(req.url()).pathname
      if (path === '/') return route.fulfill({contentType:'text/html; charset=utf-8',body:html})
      if (path === '/static/js/lex-colloquio.js') return route.fulfill({
        contentType:'text/javascript',body:web('static/js/lex-colloquio.js'),
      })
      if (path === '/favicon.ico') return route.fulfill({status:404})
      if (path === summaryPath) {
        assert.equal(req.method(),portal?'GET':'POST')
        // Apertura della chiamata (saluto della segretaria, 18/12/2026): qui il server non saluta e la
        // chiamata deve passare subito all'ascolto, come prevede lex-colloquio.js; i turni restano quelli del collaudo.
        if (!portal && req.postDataJSON().apertura) { aperture++; return route.fulfill({json:{ok:false}}) }
        if (!portal) dialogue.push(req.postDataJSON())
        return route.fulfill({json:portal
          ? {ok:true,sezione:'home',permessi:{vedi_fascicoli:true},fascicoli:[{titolo:expected,stato:'aperto'}]}
          : {ok:true,text:/^(Che udienze ci sono oggi[?]|udienze|udienze di oggi)$/i.test(req.postDataJSON().question)
            ? 'Udienza A' : 'Posso solo leggere il riepilogo'}})
      }
      assert.equal(path,audioPath)
      assert.equal(req.method(),'POST')
      assert.equal(req.headers()['x-csrf-token'],'synthetic-csrf')
      const media = req.headers()['content-type']
      if (media === 'audio/wav') {
        const wav = req.postDataBuffer()
        assert.equal(wav.toString('ascii',0,4),'RIFF')
        assert.equal(wav.toString('ascii',8,12),'WAVE')
        assert.equal(wav.readUInt32LE(24),16000)
        assert.equal(wav.readUInt16LE(22),1)
        assert.equal(wav.readUInt16LE(34),16)
        assert.equal(wav.readUInt32LE(40),wav.length-44)
        samples.push(wav)
        requests.push(media)
        if (denied) return route.fulfill({status:portal?410:403,body:''})
        return route.fulfill({json:{text:questions.shift()}})
      }
      assert.equal(media,'text/plain')
      spoken.push(req.postData())
      return route.fulfill({contentType:'audio/wav',body:Buffer.from('synthetic')})
    })
    await page.addInitScript(echo=>{
      Object.defineProperty(window,'SpeechRecognition',{value:undefined})
      Object.defineProperty(window,'webkitSpeechRecognition',{value:undefined})
      window.audioCaptures = window.audioReleases = window.audioPlays = 0
      window.denyMic = true
      Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async()=>{
        if(window.denyMic) throw new DOMException('Denied','NotAllowedError')
        window.audioCaptures++
        return {getTracks:()=>[{getSettings:echo ? ()=>({echoCancellation:true}) : undefined,stop:()=>window.audioReleases++}]}
      }})
      window.AudioContext = class {
        sampleRate=16000
        state='running'
        audioWorklet={addModule:async url=>{
          if (!url.startsWith('/static/js/lex-microfono.js')) throw Error('audio worklet mancante')
        }}
        createMediaStreamSource(){return {connect(){},disconnect(){}}}
        decodeAudioData(data){return Promise.resolve(data)}
        close(){this.state='closed';return Promise.resolve()}
        createBufferSource(){return {connect(){},start(){
          window.audioPlays++
          this.timer=setTimeout(()=>this.onended(),30)
        },stop(){clearTimeout(this.timer)}}}
      }
      window.AudioWorkletNode=class {
        port={close(){}}
        connect(){window.sampleTap=this.port}
        disconnect(){window.sampleTap=null}
      }
    },echo)
    await page.goto('https://lex.test/')
    await page.getByRole('button',{name:'Parla con Lex · riepilogo',exact:true}).click()
    // Nello studio aprire la chiamata avvia da solo saluto e ascolto; nel portale si tocca «Avvia voce».
    if (portal) await page.getByRole('button',{name:'Avvia voce',exact:true}).click()
    if (!enabled) {
      await page.getByText(/Riconoscimento italiano locale non disponibile/).waitFor()
      assert.equal(await page.evaluate(()=>window.audioCaptures),0)
      assert.equal(requests.length,0)
      await page.close()
      continue
    }
    await page.getByText('Microfono negato.',{exact:false}).waitFor()
    assert.equal(requests.length,0)
    await page.evaluate(()=>window.denyMic=false)
    await page.getByRole('button',{name:'Avvia voce',exact:true}).click()
    const turn = async n=>{
      await page.waitForFunction(count=>window.sampleTap?.onmessage && window.audioCaptures===count,n)
      if (echo) await page.getByText(/^In ascolto/).waitFor()
      await page.evaluate(()=>{
        const tap=window.sampleTap.onmessage
        for(let i=0;i<6;i++) tap({data:new Float32Array(640).fill(.04)})
        for(let i=0;i<23;i++) tap({data:new Float32Array(640)})
      })
    }
    await turn(1)
    await page.waitForFunction(()=>window.audioPlays===1)
    assert.match(spoken[0],/Posso solo leggere il riepilogo/)
    assert.doesNotMatch(spoken[0],new RegExp(expected))
    await turn(2)
    await page.waitForFunction(()=>window.audioPlays===2)
    assert.match(spoken[1],new RegExp(expected))
    denied=true
    await turn(3)
    await page.getByText(/Accesso scaduto o permessi modificati/).waitFor()
    assert.equal(requests.length,3)
    assert.equal(aperture,portal?0:1)
    assert.equal(spoken.length,2)
    assert.equal(await page.evaluate(()=>window.audioReleases),3)
    await page.getByRole('button',{name:'Termina colloquio'}).click()
    assert.equal(await page.getByRole('dialog').isVisible(),false)
    if (echo && !portal) {
      denied=false
      questions.push('Consulta la pratica', 'No, intendevo l’udienza')
      // Tenere in sospeso solo il primo turno sintetico. Il secondo deve
      // arrivare anche se il primo non ha ancora ricevuto risposta.
      await page.evaluate(()=>{
        const request=window.fetch.bind(window)
        window.fetch=(url,opts)=>{
          if (url.endsWith('/lex-colloquio') && JSON.parse(opts.body).question==='Consulta la pratica') {
            return new Promise(resolve=>{
              opts.signal.addEventListener('abort',()=>{
                window.firstAborted=true
                resolve(new Response(JSON.stringify({ok:true,text:'Risposta superata'})))
              })
            })
          }
          return request(url,opts)
        }
      })
      await page.getByRole('button',{name:'Parla con Lex · riepilogo',exact:true}).click()
      await turn(4)
      await page.getByText(/Un attimo, avvocato, consulto la pratica/).waitFor()
      await page.waitForFunction(()=>window.sampleTap?.onmessage && window.audioCaptures===5)
      await page.evaluate(()=>{
        const tap=window.sampleTap.onmessage
        for(let i=0;i<8;i++) tap({data:new Float32Array(640).fill(.055)})
        for(let i=0;i<25;i++) tap({data:new Float32Array(640)})
      })
      await page.getByText(/Tu: No, intendevo l’udienza/).waitFor()
      await page.getByText(/^In ascolto/).waitFor()
      assert.equal(await page.evaluate(()=>window.firstAborted),true)
      assert.equal(dialogue.at(-1).interrupted,'Consulta la pratica')
      assert.equal(dialogue.at(-1).context,'')
      assert.equal(dialogue.at(-1).opened,'')
      assert.equal(requests.length,5)
      assert.ok(!spoken.some(text=>text.includes('Risposta superata')))
      await page.getByRole('button',{name:'Termina colloquio'}).click()
      assert.equal(await page.evaluate(()=>window.audioReleases),6)
      console.log('OK rettifica durante attesa, risposta superata annullata e microfono rilasciato')
      questions.push('Consulta la pratica', 'No, intendevo la prossima udienza del fascicolo RG 73/2096')
      await page.getByRole('button',{name:'Parla con Lex · riepilogo',exact:true}).click()
      await turn(7)
      await page.getByText(/Un attimo, avvocato, consulto la pratica/).waitFor()
      await page.waitForFunction(()=>window.sampleTap?.onmessage && window.audioCaptures===8)
      await page.evaluate(()=>{
        const tap=window.sampleTap.onmessage
        for(const [n,level] of [[16,.055],[33,0],[32,.075],[40,0]]){
          for(let i=0;i<n;i++) tap({data:new Float32Array(640).fill(level)})
        }
      })
      await page.getByText(/Tu: No, intendevo la prossima udienza del fascicolo RG/).waitFor()
      await page.getByText(/^In ascolto/).waitFor()
      assert.equal(requests.length,7)
      const correction=samples.at(-1)
      assert.equal(correction.length,44+640*2*(16+33+32+5))
      assert.equal(correction.readInt16LE(44+640*2*24),0)
      assert.ok(correction.readInt16LE(44+640*2*49)>2300)
      assert.equal(dialogue.at(-1).interrupted,'Consulta la pratica')
      assert.ok(!spoken.some(text=>text.includes('Risposta superata')))
      await page.getByRole('button',{name:'Termina colloquio'}).click()
      assert.equal(await page.evaluate(()=>window.audioReleases),9)
      console.log('OK audio sintetico completo dopo pausa di 1320 ms nella rettifica')
    }
    await page.close()
  }
  console.log('OK Chrome Android simulato: studio e portale, audio nei due sensi, ripresa, revoca e arresto')
} finally { await browser.close() }
