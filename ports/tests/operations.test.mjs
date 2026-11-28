import test from 'node:test'
import assert from 'node:assert/strict'
import { access, mkdir, mkdtemp, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createWorkerRuntime, defaultPython } from '../../runtime-worker.mjs'
import { createOperations, tools } from '../operations.mjs'

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), 'wiki-mcp-fixture-'))
  const db = join(root,'library.sqlite3')
  const inbox = join(root,'Inbox')
  await mkdir(inbox)
  const runtime = createWorkerRuntime({ python: process.env.DSH_RESEARCH_WIKI_PYTHON || defaultPython(), db })
  const operations = createOperations({runtime,importRoots:[inbox]})
  const call = (name,action,args={}) => operations(name,{action,args},AbortSignal.timeout(15000))
  t.after(async () => { await runtime.dispose(); await rm(root,{recursive:true,force:true,maxRetries:3}) })
  return {call,root,inbox,db}
}

test('title search finds pending current revisions without fabricating a passage match', async t => {
  const {call} = await fixture(t)
  const query = {query:'Case Test', include_raw:true}
  const empty = await call('wiki_query','search',{...query, include_titles:true})
  assert.deepEqual(empty.title_hits,[])
  const source = await call('wiki_ingest','import',{source_id:'draft',title:'ＣＡＳＥ    Test',kind:'note',content:'First text.'})
  const previous = await call('wiki_query','search',query)
  assert.equal(previous.title_hits,undefined)
  const hit = await call('wiki_query','search',{...query, include_titles:true})
  assert.deepEqual(hit.raw_hits,[])
  assert.deepEqual(hit.title_hits,[{source_id:'draft',title:'ＣＡＳＥ    Test',kind:'note',digest:source.digest,status:'pending'}])
  const updated = await call('wiki_ingest','import',{source_id:'draft',expected_digest:source.digest,title:'Revised title',kind:'note',content:'Second text.'})
  assert.deepEqual((await call('wiki_query','search',{...query,include_titles:true})).title_hits,[])
  const {title_hits:[current]} = await call('wiki_query','search',{query:'revised',include_titles:true})
  assert.equal(current.digest,updated.digest)
  assert.equal((await call('wiki_query','read',{source_id:current.source_id,digest:current.digest})).content,'Second text.')
})

test('manual extraction requires genuine coverage and only publishes unreviewed findings', async t => {
  const {call,db} = await fixture(t)
  assert.equal(tools.find(t=>t.name==='wiki_query').annotations.readOnlyHint,true)
  assert.equal((await call('wiki_query','status')).counts.ready,0)
  assert.equal((await call('wiki_index','build')).complete,true)
  assert.equal((await call('wiki_query','index_status')).total_sources,0)
  await assert.rejects(access(db), {code:'ENOENT'})
  const quote = 'The monitored test passed on the second attempt.'
  const data = await call('wiki_ingest','import',{source_id:'unit',title:'Fixture',kind:'paper',content:'🙂 '+quote})
  const ref={source_id:'unit',digest:data.digest}
  const part=await call('wiki_query','read',ref)
  assert.ok(part.receipt)
  const checkpoint={ ...ref, offset:part.offset, end:part.end_offset, receipt:part.receipt,
    summary:quote, entries:[{problem:'Recovery',claim:quote,evidence:quote,evidence_start:2}] }
  await assert.rejects(call('wiki_ingest','finalize',ref),/incomplete coverage/)
  await assert.rejects(call('wiki_ingest','checkpoint',{...checkpoint,receipt:'0'.repeat(64)}),/receipt/)
  await assert.rejects(call('wiki_ingest','checkpoint',{...checkpoint,assessments:[{status:'supported'}]}),/does not accept/)
  await assert.rejects(call('wiki_ingest','checkpoint',{...checkpoint,entries:[{...checkpoint.entries[0],reviewer:'model'}]}),/does not accept/)
  await call('wiki_ingest','checkpoint',checkpoint)
  await call('wiki_ingest','finalize',ref)
  const hit=(await call('wiki_query','search',{query:'Recovery'})).entries[0]
  assert.equal(hit.review_status,'unreviewed')
  assert.equal(hit.evidence,quote)
  assert.equal((await call('wiki_query','status')).counts.ready,1)
  const changed=await call('wiki_ingest','import',{source_id:'unit',expected_digest:data.digest,content:'The test is now inconclusive.'})
  assert.notEqual(changed.digest,data.digest)
  await assert.rejects(call('wiki_ingest','checkpoint',checkpoint),/digest|revision/)
})

test('only registered read/write operations cross the boundary; index batches are explicit', async () => {
  const seen=[]
  const op=createOperations({runtime:{async run(action,args){seen.push([action,args]);return {}}}})
  for(const [name,action,args] of [
    ['wiki_query','remove',{source_id:'x'}], ['wiki_query','discover',{query:'x',build:true}],
    ['wiki_query','graph',{output_path:'out.html'}], ['wiki_query','ccfa_project',{project_id:'p',title:'w'}],
    ['wiki_query','ccfa_packet',{project_id:'p',output_path:'packet.json'}],
    ['wiki_ingest','import',{source_id:'x',content:'x',path:'x.txt'}], ['wiki_query','status',{db:'other'}],
    ['wiki_query','constructor',{}], ['constructor','help',{}], ['wiki_ccfa','ccfa_audit',{text:'x'}],
  ]) await assert.rejects(op(name,{action,args}))
  assert.deepEqual(seen,[])
  assert.ok((await op('wiki_ingest',{action:'help',args:{action:'checkpoint'}})).inputSchema.properties.receipt)
  await op('wiki_query',{action:'discover',args:{query:'x'}})
  await op('wiki_index',{action:'build'})
  assert.deepEqual(seen,[['discover',{query:'x',build:false}],['index_batch',{}]])
})

test('only explicitly scoped regular documents are imported',async t=>{
  const {call,root,inbox}=await fixture(t)
  const external=join(root,'not-shared')
  await mkdir(external)
  await writeFile(join(external,'private.md'),'private fixture')
  await writeFile(join(inbox,'sample.md'),'A selected document.')
  await writeFile(join(inbox,'credentials.env'),'fixture')
  assert.deepEqual((await call('wiki_query','import_scopes')).scopes,[{scope:1,name:'Inbox'}])
  const selected=await call('wiki_ingest','import_file',{scope:1,relative_path:'sample.md',kind:'note'})
  assert.equal(selected.change,'added')
  assert.equal(selected.path,undefined)
  assert.equal((await call('wiki_query','read',{source_id:selected.source_id})).content,'A selected document.')
  for(const [scope,relative_path] of [[1,'../not-shared/private.md'],[1,'C:foo.txt'],[1,join(inbox,'sample.md')],[1,'credentials.env'],[2,'sample.md']]) {
    await assert.rejects(call('wiki_ingest','import_file',{scope,relative_path}))
  }
  await symlink(external,join(inbox,'redirect'),process.platform==='win32'?'junction':'dir')
  await assert.rejects(call('wiki_ingest','import_file',{scope:1,relative_path:'redirect/private.md'}),/inside the import scope/)
  assert.equal((await call('wiki_query','status')).sources.length,1)
  assert.deepEqual(await call('wiki_remove','source',{source_id:selected.source_id,digest:selected.digest}),{removed:true})
  await access(join(inbox,'sample.md'))
})

test('independent clients share changes and atomically reject stale updates and deletes', async t => {
  const {call,db} = await fixture(t)
  const peerRuntime = createWorkerRuntime({python: process.env.DSH_RESEARCH_WIKI_PYTHON || defaultPython(), db})
  const peer = createOperations({runtime:peerRuntime})
  t.after(() => peerRuntime.dispose())
  const other = (tool,action,args) => peer(tool,{action,args},AbortSignal.timeout(15000))
  assert.equal(tools.find(t=>t.name==='wiki_remove').annotations.destructiveHint,true)
  const source_id = 'shared'
  await assert.rejects(call('wiki_ingest','import',{source_id,content:'missing',expected_digest:'0'.repeat(64)}),/missing|digest/)
  const first = await call('wiki_ingest','import',{source_id,content:'first version'})
  const retry = await other('wiki_ingest','import',{source_id,content:'first version'})
  assert.equal(retry.change,'unchanged')
  await assert.rejects(other('wiki_ingest','import',{source_id,content:'unconditional edit'}),/expected_digest/)
  await assert.rejects(other('wiki_ingest','import',{source_id,content:'first version',title:'new title'}),/expected_digest/)
  await assert.rejects(other('wiki_ingest','import',{source_id,content:'first version',kind:'paper'}),/expected_digest/)
  const renamed = await other('wiki_ingest','import',{source_id,content:'first version',title:'new title',expected_digest:first.digest})
  assert.equal(renamed.change,'updated')
  assert.equal((await call('wiki_query','read',{source_id})).title,'new title')
  const original = await other('wiki_query','read',{source_id})
  assert.equal(original.digest,first.digest)
  const updates = await Promise.allSettled([call,other].map((client,i) =>
    client('wiki_ingest','import',{source_id,expected_digest:original.digest,content:'new content '+i})))
  const accepted = updates.filter(r=>r.status==='fulfilled')
  const refused = updates.filter(r=>r.status==='rejected')
  assert.equal(accepted.length,1)
  assert.equal(refused.length,1)
  assert.match(refused[0].reason.message,/digest has changed/)
  await assert.rejects(other('wiki_remove','source',{source_id,digest:first.digest}),/digest has changed/)
  const current = await call('wiki_query','read',{source_id})
  assert.equal(current.digest,accepted[0].value.digest)
  await assert.rejects(other('wiki_remove','source',{source_id}),/requires digest/)
  assert.deepEqual(await other('wiki_remove','source',{source_id,digest:current.digest}),{removed:true})
  assert.equal((await call('wiki_query','status')).sources.length,0)
  await assert.rejects(call('wiki_remove','source',{source_id,digest:current.digest}),/missing/)
  const competingCreates = await Promise.allSettled([call,other].map((client,i) =>
    client('wiki_ingest','import',{source_id:'competing',content:'first writer '+i})))
  assert.equal(competingCreates.filter(r=>r.status==='fulfilled').length,1)
  assert.match(competingCreates.find(r=>r.status==='rejected').reason.message,/expected_digest/)
})

test('projects, numeric audits, cards and feedback use the same temporary database',async t=>{
  const {call}=await fixture(t)
  await call('wiki_ccfa','ccfa_project',{project_id:'example',title:'Fixture'})
  const draft=await call('wiki_ccfa','ccfa_claim',{project_id:'example',text:'An unverified proposal'})
  assert.equal(draft.state,'proposed')
  const ledger=await call('wiki_query','ccfa_claim',{project_id:'example'})
  assert.equal(ledger.items[0].effective_state,'proposed')
  const audit=await call('wiki_query','ccfa_audit',{text:'A test.',calculations:[{mode:'percentage_points',baseline:70,value:75,reported:4}]})
  assert.equal(audit.calculations[0].status,'numeric_mismatch')
  const trace='First attempt: test failed.\n$ run-tests\n4 passed'
  const base=await call('wiki_ingest','import',{source_id:'run-1',kind:'trajectory',content:trace})
  const card=await call('wiki_curate','experience_distill',{source_id:'run-1',digest:base.digest})
  const listed=await call('wiki_query','experience_list',{})
  assert.equal(listed.items[0].exp_id,card.exp_id)
  const full=await call('wiki_query','experience_resolve',{uri:listed.items[0].uri,level:'L2'})
  assert.ok(full.source.quote)
  const feedback=await call('wiki_ingest','import',{source_id:'run-2',kind:'trajectory',content:'$ run-tests\n7 passed'})
  const event={exp_id:card.exp_id,event_id:'run-2',source_id:'run-2',digest:feedback.digest,start:0,end:20,outcome:'success'}
  await call('wiki_curate','experience_feedback',event)
  await call('wiki_curate','experience_feedback',event)
  assert.equal((await call('wiki_query','experience_list')).items[0].outcomes,1)
})
