import './support/resolve_ts_extensionless.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  executeLegalPecAttempt, legalPecScope, pendingLegalPec, readLegalPecLocalReply,
} from '../../frontend/src/localLegalPecSend.ts'

let sequence = 0
function fixture(overrides = {}) {
  const stored = new Map()
  const scope = legalPecScope('case-' + (++sequence), {user: {id: 'lawyer'}, tenant: {slug: 'studio'}})
  const storage = {getItem: k => stored.get(k) || null, setItem: (k,v) => stored.set(k,v), removeItem:k => stored.delete(k)}
  const plan = {fascicoloId: 'case-' + sequence, snapshotPlanId:'plan', snapshotPlanSha256:'a'.repeat(64), notificationId:'notification',localMessageId:'local-message'}
  const result = {
    localMessageId:plan.localMessageId, messageId:'<real@synthetic.test>', sentAt:'2026-12-08T10:30:00+00:00',
    sendEvidence:{schemaVersion:1,planId:plan.snapshotPlanId,planSha256:plan.snapshotPlanSha256,
      localMessageId:plan.localMessageId,notificationId:plan.notificationId,messageId:'<real@synthetic.test>',
      senderPec:'sender@pec.test',recipientPecs:['recipient@pec.test'],observedAt:'2026-12-08T10:30:00+00:00',
      timestampSource:'local_signer_smtp_ack', attachments:[{filename:'atto.pdf',sha256:'b'.repeat(64),sizeBytes:4,mimeType:'application/pdf'}]},
  }
  const calls = {prepare:0,send:0,confirm:0}
  const callbacks = {
    prepare:async()=>{calls.prepare++;return plan},
    send:async()=>{calls.send++;return result},
    confirm:async pending=>{calls.confirm++;assert.equal(pending.results[0].messageId,result.messageId);return {ok:true}},
    ...overrides,
  }
  return {scope,storage,stored,plan,result,calls,callbacks, run(){return executeLegalPecAttempt(scope,callbacks,storage)}}
}

test('legal PEC stores attempt before SMTP and removes it only after native confirmation', async()=>{
  const f=fixture()
  f.callbacks.send=async()=>{f.calls.send++;assert.equal(pendingLegalPec(f.scope,f.storage).snapshotPlanId,'plan');return f.result}
  assert.equal((await f.run()).ok,true)
  assert.deepEqual(f.calls,{prepare:1,send:1,confirm:1})
  assert.equal(f.stored.size,0)
})
test('failed confirmation retries only confirmation even if the form or credentials changed', async()=>{
  const f=fixture()
  f.callbacks.confirm=async()=>{f.calls.confirm++;return {ok:f.calls.confirm>1}}
  assert.equal((await f.run()).ok,false)
  f.callbacks.prepare=async()=>{throw Error('must not sign or read again')}
  f.callbacks.send=async()=>{throw Error('must not send again')}
  assert.equal((await f.run()).ok,true)
  assert.deepEqual(f.calls,{prepare:1,send:1,confirm:2})
})
test('network loss after confirmed SMTP preserves Message-ID and retries registration', async()=>{
  const f=fixture()
  f.callbacks.confirm=async()=>{f.calls.confirm++;if(f.calls.confirm===1)throw TypeError('offline');return {ok:true}}
  await assert.rejects(f.run(),/offline/)
  assert.equal((await f.run()).ok,true)
  assert.equal(f.calls.send,1)
})
test('unknown SMTP outcome blocks any automatic repeat',async()=>{
  const f=fixture()
  f.callbacks.send=async()=>{f.calls.send++;throw TypeError('connection lost')}
  await assert.rejects(f.run(),/connection lost/)
  await assert.rejects(f.run(),/esito ancora incerto/)
  assert.equal(f.calls.send,1)
  assert.equal(f.calls.prepare,1)
})
test('only an explicit pre-submission refusal allows a new attempt',async()=>{
  const f=fixture()
  f.callbacks.send=async()=>{throw Object.assign(Error('password missing'),{submissionStarted:false})}
  await assert.rejects(f.run(),/password missing/)
  assert.equal(pendingLegalPec(f.scope,f.storage),null)
  f.callbacks.send=async()=>f.result
  assert.equal((await f.run()).ok,true)
})
test('partial SMTP acceptance is registered and never automatically resent',async()=>{
  const f=fixture()
  f.result.partial=true
  f.result.refusedRecipients=['refused@pec.test']
  f.callbacks.confirm=async pending=>{
    assert.equal(pending.results[0].partial,true)
    assert.deepEqual(pending.results[0].sendEvidence.recipientPecs,['recipient@pec.test'])
    return {ok:true}
  }
  assert.equal((await f.run()).ok,true)
  assert.equal(f.calls.send,1)
})
test('a mismatched plan or missing observed timestamp remains uncertain',async()=>{
  for(const change of [
    result=>{result.sendEvidence.planSha256='c'.repeat(64)},
    result=>{result.sentAt=''},
    result=>{result.sendEvidence.messageId='<other@synthetic.test>'},
  ]){
    const f=fixture();change(f.result)
    await assert.rejects(f.run(),/non associabile/)
    await assert.rejects(f.run(),/esito ancora incerto/)
    assert.equal(f.calls.send,1);assert.equal(f.calls.confirm,0)
  }
})
test('browser journal never persists credentials, payload or attachment bytes',async()=>{
  const f=fixture()
  Object.assign(f.plan,{password:'SECRET',pin:'PIN',payload:{attachment:'BYTES'}})
  Object.assign(f.result,{password:'SECRET',payload:{attachment:'BYTES'}})
  Object.assign(f.result.sendEvidence,{password:'SECRET',untrusted:{pin:'PIN'}})
  Object.assign(f.result.sendEvidence.attachments[0],{content_base64:'BYTES'})
  f.callbacks.confirm=async()=>({ok:false})
  await f.run()
  const raw=[...f.stored.values()].join()
  for(const value of ['SECRET','PIN','BYTES','content_base64','password','payload'])assert.equal(raw.includes(value),false,value)
})
test('storage failure prevents SMTP; failure after SMTP retains in-memory recovery',async()=>{
  const f=fixture()
  f.storage.setItem=()=>{throw Error('quota')}
  await assert.rejects(f.run(),/quota/)
  assert.equal(f.calls.send,0)
  const g=fixture();let writes=0
  const real=g.storage.setItem
  g.storage.setItem=(k,v)=>{if(++writes===2)throw Error('quota');real(k,v)}
  await assert.rejects(g.run(),/PEC inviata/)
  assert.equal((await g.run()).ok,true)
  assert.equal(g.calls.send,1)
})
test('concurrent clicks share one attempt; tenant and actor journals remain isolated',async()=>{
  const f=fixture();let release
  f.callbacks.send=()=>{f.calls.send++;return new Promise(resolve=>{release=()=>resolve(f.result)})}
  const first=f.run()
  await new Promise(resolve=>setImmediate(resolve))
  await assert.rejects(f.run(),/già in corso/)
  release();await first;assert.equal(f.calls.send,1)
  const a=legalPecScope('same',{user:{id:'a'},tenant:{slug:'one'}})
  const b=legalPecScope('same',{user:{id:'a'},tenant:{slug:'two'}})
  const c=legalPecScope('same',{user:{id:'b'},tenant:{slug:'one'}})
  assert.notEqual(a,b);assert.notEqual(a,c)
  assert.throws(()=>legalPecScope('same',{}),/Sessione utente/)
})
test('actual bridge parser accepts partial evidence even with an HTTP failure and retains no-attempt evidence',async()=>{
  const f=fixture()
  const value=await readLegalPecLocalReply(Response.json({
    ok:false,partial:true,submission_started:true,message_id:f.result.messageId,send_evidence:f.result.sendEvidence,
  },{status:422}))
  assert.equal(value.partial,true)
  await assert.rejects(readLegalPecLocalReply(Response.json({ok:false,submission_started:false,message:'not started'},{status:400})),
    error=>error.submissionStarted===false)
  await assert.rejects(readLegalPecLocalReply(Response.json({ok:false,partial:true,submission_started:true},{status:422})))
})
