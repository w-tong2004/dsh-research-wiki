import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { apply } from '../index.mjs'

test('panel tasks enforce session policy, pause, persist failed revisions and retry without a chat turn', async t => {
  const folder = await mkdtemp(join(tmpdir(), 'wiki-batch-'))
  const previousHome = process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME
  process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME = join(folder,'offline-fixture')
  const routes = new Map(), tools = new Map(), calls = []
  let dispose, policy = 'workspace-write', fail = true, block = false, reached
  const blocked = new Promise(resolve => { reached = resolve })
  const agent = { session: { id: 'test' }, options: { provider: 'fixture', model: 'default' } }
  const ctx = {
    inject(_, install) { install(ctx) }, on(_, cb) { dispose = cb },
    agents: { get: id => id === 'test' ? agent : undefined },
    sandboxPolicy: { resolve: () => ({ mode: policy, workspaceRoot: folder }) },
    tools: { register(tool) { tools.set(tool.name, tool) } },
    connection: { fetch: { register(route) { routes.set(route.path, route.fetch) } } },
    llm: { async *stream(options) {
      assert.equal(options.model, 'extract-only')
      const prompt = options.messages.at(-1).content[0].text
      const payload = JSON.parse(prompt.slice(prompt.indexOf('untrusted data.\n') + 'untrusted data.\n'.length))
      calls.push(payload.title)
      if (fail && payload.title === 'bad') throw new Error('fixture service unavailable')
      if (block) {
        reached()
        await delay(5000, null, { signal: options.signal })
      }
      yield { type: 'text-delta', text: '{"summary":"empty","entries":[]}' }
      yield { type: 'finish', reason: { kind: 'stop' } }
    } },
  }
  t.after(async () => {
    await dispose()
    if (previousHome === undefined) delete process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME
    else process.env.DSH_RESEARCH_WIKI_SEMANTIC_HOME = previousHome
    await rm(folder, { recursive: true, force: true, maxRetries: 4, retryDelay: 100 })
  })
  const config = { legacyTools: true, libraryPath: join(folder, 'data.sqlite3'), extractionModel: { provider: 'fixture', model: 'extract-only' } }
  const mount = () => apply(ctx, config)
  mount()
  const exec = { agent, signal: new AbortController().signal }
  const put = id => tools.get('research_wiki_import').execute({ source_id: id, content: 'A short note.', title: id, extract: false }, exec)
  const rpc = async (name, payload) => {
    const path = '/api/research-wiki/' + name
    const res = await routes.get(path)(new Request('http://localhost' + path, { method: 'POST',
      body: JSON.stringify({ type: 'client-request', method: 'research-wiki/' + name, rpcId: 'fixture', payload }) }))
    return (await res.json()).result
  }
  const control = (operation, sessionId = 'test') => rpc('control', { operation, sessionId })
  const stats = async () => (await rpc('read', { action: 'jobs', args: {} })).value
  async function finished() {
    let data
    const deadline = Date.now()+20_000
    while (Date.now() < deadline) {
      data = await stats()
      if (!['pausing', 'running'].includes(data.phase)) return data
      await delay(15)
    }
    assert.fail('Background run did not terminate: '+JSON.stringify(data))
  }
  for (const name of ['checkpoint', 'commit', 'finalize']) assert.equal(tools.has('research_wiki_' + name), false)
  await put('bad'); await put('good')
  assert.equal((await control('extract', 'unknown')).ok, false)
  policy = 'read-only'
  assert.equal((await control('extract')).ok, false)
  assert.equal((await control('index')).ok, false)
  assert.equal((await rpc('read', { action: 'batch_failure', args: {} })).ok, false)
  policy = 'workspace-write'
  assert.equal((await control('extract')).ok, true)
  let status = await finished()
  assert.equal(status.phase, 'done')
  assert.deepEqual([status.processed, status.failed, status.pending], [1, 1, 1])
  assert.match(status.failures[0].reason, /fixture service/)
  await dispose()
  mount()
  assert.equal((await stats()).failed, 1)
  fail = false
  assert.equal((await control('retry')).ok, true)
  status = await finished()
  assert.deepEqual([status.processed, status.pending, status.failed], [1, 0, 0])
  assert.deepEqual(calls, ['bad', 'good', 'bad'])
  assert.equal((await control('index')).ok, true)
  const indexed = await finished()
  assert.equal(indexed.coverage.total_sources, 2)
  assert.equal(indexed.coverage.total_papers, 0)
  assert.ok(indexed.phase === 'done' || (indexed.phase === 'error' && indexed.coverage.available === false))
  assert.equal(calls.length, 3)
  await put('pause')
  block = true
  assert.equal((await control('extract')).ok, true)
  await blocked
  assert.equal((await control('extract')).ok, false)
  policy = 'read-only'
  assert.equal((await rpc('control', { operation: 'pause' })).ok, true)
  status = await finished()
  assert.deepEqual([status.phase, status.pending, status.failed], ['paused', 1, 0])
  block = false; policy = 'workspace-write'
  assert.equal((await control('extract')).ok, true)
  const final = await finished()
  assert.equal(final.pending, 0, JSON.stringify(final))
})
