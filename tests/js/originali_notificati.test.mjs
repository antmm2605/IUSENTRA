import './support/resolve_ts_extensionless.mjs'
import assert from 'node:assert/strict'
import {test} from 'node:test'
import {originaliUrl, parseOriginaliPagina, oraInvioIt, caricaOriginaliPagina} from '../../frontend/src/originaliNotificatiData.ts'

function fixture() {
  return {ok:true, fascicoloId:'case-1', paginationUnit:'snapshot_plan', offset:0,limit:25,nextOffset:1,hasMore:false,
    items:[{fascicoloId:'case-1',snapshotPlanId:'plan',snapshotAttachmentId:'attachment',
      displayName:'ricorso (originale notificato).pdf',filename:'ricorso.pdf',sha256:'a'.repeat(64),
      notificationId:'notification-1',presidioId:'presidio-1',evidenceType:'local_signer_smtp_ack',
      deliveryCertified:false,publicationPending:false,
      downloadPath:'/api/v1/ui/notifiche-legali/originali-notificati/plan/attachment?fascicolo_id=case-1',
      accompanyingPdfPath:'/api/v1/ui/notifiche-legali/originali-notificati/plan/attachment/scheda.pdf?fascicolo_id=case-1',
      sent:[{messageId:'<real@pec.test>',sentAt:'2026-12-08T11:22:33Z',senderPec:'studio@pec.test',
        recipientPec:'ente@pec.test',recipientName:'Ente',fiscalId:'12345678901',timestampSource:'local_signer_smtp_ack'}]}]}
}
test('originali notificati conserva destinatari data ora CF id e byte identificati',()=>{
  const page=parseOriginaliPagina(fixture(),'case-1')
  assert.equal(page.items[0].sha256,'a'.repeat(64))
  assert.equal(page.items[0].accompanyingPdfPath,fixture().items[0].accompanyingPdfPath)
  assert.equal(page.items[0].displayName,'ricorso (originale notificato).pdf')
  assert.equal(page.items[0].sent[0].fiscalId,'12345678901')
  assert.equal(page.items[0].sent[0].messageId,'<real@pec.test>')
  assert.match(oraInvioIt(page.items[0].sent[0].sentAt),/08\/12\/2026.*12:22:33/)
})
test('originali notificati distingue pagina vuota da servizio non disponibile',()=>{
  const empty={...fixture(),items:[],nextOffset:0}
  assert.deepEqual(parseOriginaliPagina(empty,'case-1').items,[])
  assert.throws(()=>parseOriginaliPagina({...empty,ok:false},'case-1'))
  assert.throws(()=>parseOriginaliPagina({ok:true},'case-1'))
})
test('originali notificati rifiuta fascicolo estraneo e download fuori ambito',()=>{
  for(const modify of [
    x=>{x.fascicoloId='other'},
    x=>{x.items[0].fascicoloId='other'},
    x=>{x.items[0].downloadPath='https://external.test/doc'},
    x=>{x.items[0].downloadPath='/api/v1/ui/notifiche-legali/originali-notificati/plan/attachment?fascicolo_id=other'},
    x=>{x.items[0].accompanyingPdfPath='https://external.test/scheda.pdf'},
    x=>{x.items[0].accompanyingPdfPath='/api/v1/ui/notifiche-legali/originali-notificati/plan/attachment/scheda.pdf?fascicolo_id=other'},
    x=>{delete x.items[0].accompanyingPdfPath},
    x=>{x.items[0].sha256='wrong'},
    x=>{x.items[0].sent[0].sentAt='2026-12-08T11:22:33'},
  ]){const payload=fixture();modify(payload);assert.throws(()=>parseOriginaliPagina(payload,'case-1'))}
})
test('originali notificati non converte riscontro di invio in consegna certificata',()=>{
  const payload=fixture();payload.items[0].deliveryCertified=true
  assert.throws(()=>parseOriginaliPagina(payload,'case-1'))
})
test('paginazione per piani ammette più allegati e richiede avanzamento effettivo',()=>{
  const payload=fixture();payload.items=Array.from({length:40},(_,i)=>({...payload.items[0],
    snapshotAttachmentId:'a'+i,downloadPath:'/api/v1/ui/notifiche-legali/originali-notificati/plan/a'+i+'?fascicolo_id=case-1',
    accompanyingPdfPath:'/api/v1/ui/notifiche-legali/originali-notificati/plan/a'+i+'/scheda.pdf?fascicolo_id=case-1'}))
  payload.hasMore=true;payload.nextOffset=25
  assert.equal(parseOriginaliPagina(payload,'case-1').items.length,40)
  payload.nextOffset=0
  assert.throws(()=>parseOriginaliPagina(payload,'case-1'))
  assert.throws(()=>parseOriginaliPagina(fixture(),'case-1',25))
})
test('URL consultazione mantiene paginazione e id codificato senza query estranea',()=>{
  const url=new URL(originaliUrl('a&b',25),'https://iusentra.test')
  assert.equal(url.pathname,'/api/v1/ui/notifiche-legali/originali-notificati')
  assert.equal(url.searchParams.get('fascicolo_id'),'a&b')
  assert.equal(url.searchParams.get('offset'),'25')
  assert.throws(()=>originaliUrl('case',-1))
})
test('consultazione invia credenziali native senza cache e propaga errore non come elenco vuoto',async()=>{
  const old=globalThis.fetch
  const controller=new AbortController()
  try{
    globalThis.fetch=async(url,options)=>{
      assert.equal(options.credentials,'same-origin');assert.equal(options.cache,'no-store')
      assert.equal(options.signal,controller.signal)
      return new Response(JSON.stringify(fixture()),{status:200})
    }
    assert.equal((await caricaOriginaliPagina('case-1',0,controller.signal)).items.length,1)
    globalThis.fetch=async()=>new Response('{}',{status:503})
    await assert.rejects(caricaOriginaliPagina('case-1',0,controller.signal),/non sono disponibili/)
    globalThis.fetch=async()=>new Response('{}',{status:403})
    await assert.rejects(caricaOriginaliPagina('case-1',0,controller.signal),/Non puoi consultare/)
  }finally{globalThis.fetch=old}
})
