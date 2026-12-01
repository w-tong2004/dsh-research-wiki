import { test } from 'node:test'
import assert from 'node:assert/strict'
import { processSource } from '../processor.mjs'

function fixture(replies) {
  let saved, published = false
  const requests = []
  const llm = { async *stream(request) {
    requests.push(request)
    const reply = replies.shift()
    if (!reply) assert.fail('unexpected model call')
    yield { type: 'text-delta', text: typeof reply.body === 'string' ? reply.body : JSON.stringify(reply.body) }
    yield { type: 'finish', reason: { kind: reply.finish || 'stop' } }
  } }
  const run = async (op, args) => {
    switch (op) {
      case 'task_claim': return {acquired:true,token:'test-token',renew_after_ms:10000}
      case 'task_finish': return {state:args.state}
      case 'progress': return { digest: 'same', status: published ? 'ready' : 'pending', complete: !!saved, next_read_offset: 0 }
      case 'read': return { title: 'Example', kind: 'paper', content: 'A. B.', offset: 0, end_offset: 5, page_ranges: [], receipt: 'range' }
      case 'vocabulary': return []
      case 'prepare_candidates': return { entries: args.entries, notes: [] }
      case 'checkpoint': saved = args; break
      case 'finalize': published = true; break
      default: assert.fail('unexpected operation ' + op)
    }
  }
  const route = { provider: 'chosenProvider', model: 'chosenModel' }
  const execute = () => processSource(run, llm, {}, new AbortController().signal, 'paper', 1, route)
  return { execute, requests, checkpoint: () => saved }
}

test('truncation retries at most once; an empty passage never publishes an unaudited summary', async () => {
  const f = fixture([{ body: '{', finish: 'length' }, { body: { summary: 'unreviewed number 99%', entries: [] } }])
  await f.execute()
  assert.deepEqual(f.requests.map(r => r.maxTokens), [4096, 8192])
  assert.ok(f.requests.every(r => r.model === 'chosenModel' && r.provider === 'chosenProvider'))
  assert.ok(!f.checkpoint().summary.includes('99%'))
  assert.ok(f.checkpoint().no_findings_reason)
})

test('two malformed JSON responses leave the same passage pending', async () => {
  const f = fixture([{ body: '{' }, { body: 'bad' }])
  await assert.rejects(f.execute(), /JSON/)
  assert.equal(f.requests.length, 2)
  assert.equal(f.checkpoint(), undefined)
})

test('summaries with mixed review results retain only accepted findings', async () => {
  const f = fixture([{ body: { entries: ['A.', 'B.'].map(claim => ({ claim, evidence: claim })) } },
    { body: { summary: 'A. B.', assessments: [
      { status: 'supported', reason: 'Exact.' }, { status: 'insufficient', reason: 'Incorrect method.' },
    ] } }])
  await f.execute()
  assert.equal(f.checkpoint().summary, 'A.')
  assert.equal(f.checkpoint().entries.length, 1)
  assert.match(f.checkpoint().notes[0], /Incorrect method/)
})
