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
  return {call,root,inbox,db,runtime}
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

test('linked discussion notes can be read from independently connected clients', async t => {
  const {call,db} = await fixture(t)
  const otherRuntime = createWorkerRuntime({python:process.env.DSH_RESEARCH_WIKI_PYTHON || defaultPython(),db})
  t.after(() => otherRuntime.dispose())
  const otherHost = createOperations({runtime:otherRuntime})
  const paper = await call('wiki_ingest','import',{source_id:'discussion-paper',title:'Paper',kind:'paper',content:'A fixed budget.'})
  const otherPaper = await call('wiki_ingest','import',{source_id:'another-paper',title:'Paper',kind:'paper',content:'A different study.'})
  const fields = {paper_id:paper.source_id,paper_digest:paper.digest,content:'待核对：预算改变时能否复用。'}
  const note = await call('wiki_ingest','discussion_save',fields)
  const listed = await otherHost('wiki_query',{action:'discussion_notes',args:{paper_id:paper.source_id}})
  assert.deepEqual(listed.notes.map(row=>row.source_id),[note.source_id])
  const read = await otherHost('wiki_query',{action:'read',args:{source_id:note.source_id,digest:note.digest}})
  assert.equal(read.content,fields.content)
  assert.deepEqual((await call('wiki_query','discussion_notes',{paper_id:otherPaper.source_id})).notes,[])
  await assert.rejects(call('wiki_ingest','import',{
    source_id:'failed-log',kind:'trajectory',content:'$ run-tests\n3 tests failed',
  }),/失败执行轨迹/)
  assert.equal((await call('wiki_query','status')).sources.some(source=>source.source_id==='failed-log'),false)
})

test('paper views are readable through the shared MCP operations without creating a database', async t => {
  const {call,db} = await fixture(t)
  assert.deepEqual((await call('wiki_query','paper_lineage')).papers,[])
  assert.equal((await call('wiki_query','paper_matrix')).total,0)
  await assert.rejects(access(db), {code:'ENOENT'})
  const paper = await call('wiki_ingest','import',{source_id:'survey-paper',title:'Graph memory',kind:'paper',content:'Year: 2025\nWe test a retrieval approach.'})
  const notes = await call('wiki_ingest','import',{source_id:'private-note',title:'Graph memory',kind:'note',content:'A note of the same title.'})
  const lineage = await call('wiki_query','paper_lineage',{source_id:paper.source_id})
  assert.deepEqual(lineage.papers.map(item=>item.source_id),[paper.source_id])
  assert.equal(lineage.papers[0].year,2025)
  const relations = await call('wiki_query','paper_relations',{source_id:paper.source_id})
  assert.equal(relations.paper.source_id,paper.source_id)
  const query = await call('wiki_query','paper_matrix',{query:'Graph memory'})
  assert.deepEqual(query.rows.map(item=>item.source_id),[paper.source_id])
  await assert.rejects(call('wiki_query','paper_relations',{source_id:notes.source_id}),/Paper not found/)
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
    ['wiki_query','scan_commit',{}], ['wiki_query','job_status',{db:'another'}],
  ]) await assert.rejects(op(name,{action,args}))
  assert.deepEqual(seen,[])
  assert.ok((await op('wiki_ingest',{action:'help',args:{action:'checkpoint'}})).inputSchema.properties.receipt)
  await op('wiki_query',{action:'discover',args:{query:'x'}})
  await op('wiki_index',{action:'build'})
  assert.deepEqual(seen,[['discover',{query:'x',build:false}],['index_batch',{}]])
})

test('the task overview reads shared progress without opening a new library or leaking failure details', async t => {
  const {call, db, runtime} = await fixture(t)
  const state = await call('wiki_query', 'job_status')
  assert.equal(state.pending, 0)
  assert.equal(state.failed, 0)
  assert.deepEqual(state.disagreement_scan, {total:0, remaining:0})
  assert.equal(state.index.total_sources, 0)
  await assert.rejects(access(db), {code:'ENOENT'})
  const pending = await call('wiki_ingest', 'import', {source_id:'fixture-pending', content:'Pending fixture.'})
  const failed = await call('wiki_ingest', 'import', {source_id:'fixture-failed', content:'Failed fixture.'})
  await runtime.run('batch_failure', {source_id:failed.source_id, digest:failed.digest, reason:'A fixture failure'})
  const updated = await call('wiki_query', 'job_status')
  assert.equal(updated.pending, 2)
  assert.equal(updated.failed, 1)
  assert.equal(updated.index.total_sources, 2)
  assert.equal(updated.failures, undefined)
  const normal = await call('wiki_query', 'extraction_targets', {limit:1})
  const retry = await call('wiki_query', 'extraction_targets', {limit:1, retry:true})
  assert.deepEqual(normal.map(row => row.source_id), [pending.source_id])
  assert.deepEqual(retry.map(row => row.source_id), [failed.source_id])
})

test('a scan commits only a complete review of matching evidence and resumes through the shared checkpoint', async t => {
  const {call, db, runtime} = await fixture(t)
  const supported = async (source_id, content) => {
    const {digest} = await call('wiki_ingest', 'import', {source_id, content, kind:'paper'})
    const ref = {source_id, digest}
    const part = await call('wiki_query', 'read', ref)
    await call('wiki_ingest', 'checkpoint', {
      ...ref, offset:part.offset, end:part.end_offset, receipt:part.receipt, summary:content,
      entries:[{problem:'Failure recovery', method:'Dynamic retrieval', claim:content,
        condition:'Evaluation on the same control task.', evidence:content}],
    })
    await call('wiki_ingest', 'finalize', ref)
    await runtime.run('review', {...ref, ordinal:0, status:'supported', reason:'Evidence in the fixture.'})
    return ref
  }

  assert.deepEqual(await call('wiki_jobs', 'scan_next'), {source:null})
  const first = await supported('paper-a', 'Dynamic retrieval improved failure recovery.')
  const second = await supported('paper-b', 'Dynamic retrieval did not improve failure recovery.')
  await supported('paper-c', 'Dynamic retrieval had mixed effects on failure recovery.')
  const map = await call('wiki_query', 'graph', { overview:true, limit:1 })
  assert.equal(map.source_count, 3)
  assert.equal(map.truncated, false)
  assert.equal(map.nodes.filter(node => node.type === 'source').length, 3)
  const offered = await call('wiki_jobs', 'scan_next')
  assert.equal(offered.source.source_id, first.source_id)
  assert.equal(offered.pairs.length, 2)
  assert.equal(offered.entries.length, 3)
  assert.deepEqual((await call('wiki_query', 'job_status')).disagreement_scan, {total:3, remaining:3})
  const commit = { ...first, receipt:offered.receipt }
  const conditions = Object.fromEntries(['dataset_or_task', 'metric', 'baseline', 'budget'].map(key =>
    [key, {assessment:'unknown', detail:'The fixture does not establish this condition.'}]))
  const finding = { title:'Different findings on failure recovery', status:'comparable_opposite',
    left_direction:'positive', right_direction:'negative', conditions }
  const reviews = offered.pairs.map(({pair}) => ({pair, reason:'The example shows claims that require cautious comparison.'}))
  const selected = offered.pairs.find(({right}) => offered.entries[right].source_id === second.source_id)
  reviews[selected.pair].finding = finding

  await assert.rejects(call('wiki_jobs', 'scan_commit', {...commit, reviews:[]}), /each offered pair/)
  await assert.rejects(call('wiki_jobs', 'scan_commit', {...commit, reviews:[reviews[0], reviews[0]]}), /each offered pair/)
  await assert.rejects(call('wiki_jobs', 'scan_commit', {...commit, receipt:'0'.repeat(64), reviews}), /shortlist changed/)
  await assert.rejects(call('wiki_jobs', 'scan_commit', {...commit, ...second, reviews}), /different revision/)
  assert.deepEqual((await call('wiki_query', 'job_status')).disagreement_scan, {total:3, remaining:3})
  assert.deepEqual((await call('wiki_query', 'list_disagreements')).disagreements, [])

  const anotherRuntime = createWorkerRuntime({ db })
  t.after(() => anotherRuntime.dispose())
  const another = createOperations({runtime:anotherRuntime})
  const commits = await Promise.all([
    call('wiki_jobs', 'scan_commit', {...commit, reviews}),
    another('wiki_jobs', {action:'scan_commit', args:{...commit, reviews}}, AbortSignal.timeout(15000)),
  ])
  assert.deepEqual(commits.map(result => result.already_completed).sort(), [false, true])
  const inserted = commits.find(result => !result.already_completed)
  assert.equal(inserted.records[0].effective_status, 'candidate')
  const disagreement = await call('wiki_query', 'read_disagreement', {disagreement_id:inserted.records[0].disagreement_id})
  assert.deepEqual(disagreement.entries.map(ref => ref.source_id), [first.source_id, second.source_id])
  assert.deepEqual((await call('wiki_query', 'job_status')).disagreement_scan, {total:3, remaining:2})
  assert.equal((await call('wiki_jobs', 'scan_next')).source.source_id, second.source_id)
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
