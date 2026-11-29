import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createWorkbench } from '../client/workbench.mjs'

test('reader and page previews share a three-request budget and deduplicate equivalent arguments', async () => {
  const calls = []
  let pending = 0
  let peak = 0
  const { read } = createWorkbench({ memo: component => component }, (action, args) => {
    pending++
    peak = Math.max(peak, pending)
    return new Promise(resolve => calls.push({
      action, args,
      finish() { pending--; resolve(args.id) },
    }))
  })
  const settle = () => new Promise(resolve => setImmediate(resolve))
  const controller = new AbortController()
  const requests = [
    read('read', { id: 1, digest: 'fixture' }),
    read('read', { digest: 'fixture', id: 1 }, controller.signal),
    read('read', { id: 2 }),
    read('sections', { id: 3 }),
    read('page', { id: 4 }),
  ]
  const canceled = assert.rejects(requests[1], { name: 'AbortError' })
  controller.abort()
  await canceled
  await settle()
  assert.equal(calls.length, 3)
  calls[0].finish()
  await settle()
  assert.equal(calls.length, 4)
  const before = calls.length
  assert.equal(await read('read', { id: 1, digest: 'fixture' }), 1)
  assert.equal(calls.length, before, 'reopening a recent route should reuse its cached value')
  for (const call of calls.slice(1)) call.finish()
  assert.deepEqual(await Promise.all([requests[0], ...requests.slice(2)]), [1, 2, 3, 4])
  assert.equal(peak, 3)
})
