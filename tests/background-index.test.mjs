import {test} from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp, rm, stat} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {setTimeout as sleep} from 'node:timers/promises'
import {createWorkerRuntime} from '../runtime-worker.mjs'
import {withTaskLease} from '../background-index.mjs'
import {processSource} from '../processor.mjs'

const waitFor = async (read, accept, timeout=20_000) => {
  const deadline = Date.now() + timeout
  do {
    const result = await read()
    if (accept(result)) return result
    await sleep(100)
  } while (Date.now() < deadline)
  assert.fail('Background operation did not reach its expected state')
}

test('read-only host creates nothing, a committed import schedules a shared local index and exposes offline diagnostics', async t => {
  const dir = await mkdtemp(join(tmpdir(),'wiki-index-task-'))
  const db = join(dir,'library.sqlite3')
  const previous = process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME
  process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME = join(dir,'no-model-here')
  const first = createWorkerRuntime({db}), peer = createWorkerRuntime({db})
  t.after(async () => {
    await Promise.all([first.dispose(),peer.dispose()])
    if (previous === undefined) delete process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME
    else process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME = previous
    await rm(dir,{recursive:true,force:true,maxRetries:5})
  })
  await peer.run('search_v1',{query:'none'})
  assert.equal((await peer.run('task_status',{})).index.state,'idle')
  await assert.rejects(stat(db),{code:'ENOENT'})
  const source = await first.run('import',{source_id:'source',kind:'note',title:'Title',content:'An observed result.'})
  const state = await waitFor(() => peer.run('task_status',{}), status => status.index.state === 'blocked')
  assert.ok(state.index.detail)
  const normal = await peer.run('search_v1',{query:'observed',mode:'exact'})
  assert.equal(normal.hits[0].source_id,'source')
  assert.equal((await peer.run('task_status',{})).index.state,'blocked')
  const held = await first.run('extraction_claim',{source_id:'source',digest:source.digest})
  assert.ok(held.acquired)
  const llm = {stream() { assert.fail('Another client already holds this source revision') }}
  const skipped = await processSource(peer.run.bind(peer),llm,{},new AbortController().signal,'source')
  assert.equal(skipped.leased_elsewhere,true)
  assert.equal(skipped.chunks_processed,0)
  await first.run('extraction_finish',{token:held.token,state:'queued'})
})

test('long model operation renews repeatedly and attaches the same fenced token until release', async () => {
  let renewals = 0, terminal = null
  const run = async (action,args) => {
    if (action === 'task_claim') return {acquired:true,token:'fixture',renew_after_ms:5}
    assert.equal(args.token,'fixture')
    if (action === 'task_renew') { renewals++; return {renewed:true} }
    if (action === 'task_finish') { terminal = args.state; return {state:args.state} }
    assert.fail('unexpected '+action)
  }
  const leased = await withTaskLease(run,{kind:'extract'},new AbortController().signal, async (token,signal) => {
    assert.equal(token,'fixture')
    await waitFor(() => Promise.resolve(renewals),n => n >= 2,1000)
    signal.throwIfAborted()
    return {state:'done',value:1}
  })
  assert.equal(leased.value,1)
  assert.equal(terminal,'done')
})

test('automatic indexing reaches a published generation with the offline encoder on an isolated source', {
  skip:process.env.DSH_WIKI_TEST_EMBEDDINGS !== '1',timeout:90_000,
}, async t => {
  const dir = await mkdtemp(join(tmpdir(),'wiki-index-local-bge-'))
  const db = join(dir,'library.sqlite3')
  const writer = createWorkerRuntime({db}), reader = createWorkerRuntime({db})
  t.after(async () => {
    await Promise.all([writer.dispose(),reader.dispose()])
    await rm(dir,{recursive:true,force:true,maxRetries:5})
  })
  await writer.run('import',{source_id:'sample',kind:'paper',content:'Sodium cathodes store electricity.'})
  await waitFor(() => reader.run('task_status',{}),status => status.index.state==='done',70_000)
  assert.equal((await reader.run('index_status',{})).indexed_sources,1)
  const result = await reader.run('search_v1',{query:'哪种电池储存电能？'})
  assert.ok(result.semantic_available)
  assert.equal(result.hits[0].source_id,'sample')
})
