import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, rm, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { tmpdir } from 'node:os'
import { apply } from '../index.mjs'
import { processSource } from '../processor.mjs'

test('the five public tools validate actions, preserve read-only access and export explicitly', async t => {
  const folder = await mkdtemp(join(tmpdir(), 'wiki-workbench-'))
  let mode = 'workspace-write', dispose
  const registered = new Map()
  const ctx = {
    on(_, fn) { dispose = fn },
    inject(keys, fn) { if (keys.includes('tools')) fn(ctx) },
    tools: { register(tool) { registered.set(tool.name,tool) } },
    sandboxPolicy: { resolve() { return { mode, workspaceRoot: folder } } },
  }
  apply(ctx, { libraryPath: join(folder,'wiki.sqlite3') })
  t.after(async () => { await dispose(); await rm(folder,{recursive:true,force:true}) })
  const exec = { agent:{session:{}}, signal:AbortSignal.timeout(30000) }
  const call = (name, action, args={}) => registered.get(name).execute({action,args},exec)
  assert.equal(registered.size,5)
  assert.ok((await call('wiki_ccfa','help')).ccfa_claim.args)
  await call('wiki_ccfa','ccfa_project',{project_id:'test',title:'Fixture'})
  await call('wiki_ingest','import',{source_id:'run',kind:'trajectory',content:'An example',extract:false})
  const output_path = join(folder,'packet.json')
  await call('wiki_ccfa','ccfa_packet',{project_id:'test',output_path})
  assert.equal(JSON.parse(await readFile(output_path,'utf8')).project.title,'Fixture')
  await assert.rejects(call('wiki_ccfa','ccfa_packet',{project_id:'test',output_path}), /exist/i)
  mode='read-only'
  assert.equal((await call('wiki_ccfa','ccfa_project',{project_id:'test'})).title,'Fixture')
  await assert.rejects(call('wiki_ccfa','ccfa_project',{project_id:'test',private_terms:['local']}),/writable/)
  await assert.rejects(call('wiki_query','hybrid_search',{query:'some',path:'extra'}),/not supported/)
})

test('two adjacent passages share one schema-backed audit on a separate route', async () => {
  const audits=[], saved=[], requests=[]
  const parts=['First statement.','Second statement.']
  const run=async (op,args) => {
    if(op==='progress') return {digest:'revision',status:saved.length===2?'ready':'pending',next_read_offset:0}
    if(op==='read') {
      const i=args.offset===0?0:1
      return {content:parts[i],offset:args.offset,end_offset:args.offset+parts[i].length,
        next_offset:i===0?parts[0].length:null,kind:'note',receipt:'receipt',page_ranges:[]}
    }
    if(op==='vocabulary') return {model:'lexical'}
    if(op==='prepare_candidates') return {entries:args.entries,notes:[]}
    if(op==='checkpoint') {saved.push(args);return}
    throw Error(op)
  }
  const llm={async *stream(request) {
    requests.push(request)
    const payload=JSON.parse(request.messages[0].content[0].text.split('untrusted data.\n')[1])
    let body
    if(payload.passages) {
      audits.push(request.model)
      body={reviews:payload.passages.map(({passage_id,passage})=>({passage_id,summary:passage,assessments:[{status:'supported',reason:'Exact quote.'}]}))}
    } else {
      body={entries:[{claim:payload.passage,evidence:payload.passage}]}
    }
    yield {type:'block-end',block:{type:'tool-call',name:'submit_result',arguments:JSON.stringify(body)}}
    yield {type:'finish',reason:{kind:'tool-calls'}}
  }}
  await processSource(run,llm,{},AbortSignal.timeout(10000),'paper',2,{provider:'test',model:'extract'},{provider:'test',model:'audit'})
  assert.deepEqual(audits,['audit'])
  assert.deepEqual(saved.map(r=>r.entries[0].evidence),parts)
  assert.ok(requests.every(r=>r.tools[0].parameters.type==='object'))
})
