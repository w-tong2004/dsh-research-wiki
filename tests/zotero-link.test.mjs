import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createZoteroLauncher } from '../zotero-link.mjs'

test('only an exact registered Zotero paper can dispatch a fixed personal-library URI', async () => {
  const sourceId = 'zotero-user-ABCD2345'
  const calls = []
  const runtime = { async run(action, args) {
    calls.push({ action, args })
    if (args.source_id === sourceId) return { source_id: sourceId, kind: 'paper' }
    if (args.source_id === 'zotero-user-EFGH6789') return { source_id: args.source_id, kind: 'note' }
    return null
  } }
  const dispatched = []
  const open = createZoteroLauncher(runtime, async uri => { dispatched.push(uri) })

  for (const input of [
    { source_id: 'https://example.invalid/' },
    { source_id: sourceId + '?command=invalid' },
    { source_id: sourceId, url: 'https://example.invalid/' },
  ]) await assert.rejects(open(input), /请选择/)
  assert.equal(calls.length, 0)

  await assert.rejects(open({ source_id: 'zotero-user-QRST2345' }), /没有对应/)
  await assert.rejects(open({ source_id: 'zotero-user-EFGH6789' }), /没有对应/)
  assert.deepEqual(dispatched, [])
  assert.deepEqual(await open({ source_id: sourceId }), { dispatched: true })
  assert.deepEqual(calls.at(-1), { action: 'read', args: { source_id: sourceId, offset: 0, limit: 1 } })
  assert.deepEqual(dispatched, ['zotero://select/library/items/ABCD2345'])
})
