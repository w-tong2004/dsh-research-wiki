import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { createWorkerRuntime } from '../runtime-worker.mjs'

const python = process.platform === 'win32' ? 'python' : 'python3'
const fixture = `
import json, os, sys, time
for line in sys.stdin.buffer:
    request = json.loads(line)
    if "cancel" in request: continue
    action = request["action"]
    if action == "record-and-exit":
        with open(request["db"], "a") as dest:
            dest.write("committed\\n")
        sys.exit(7)
    if action == "slow":
        time.sleep(0.2)
    if action == "broken":
        print("bad frame", flush=True)
        continue
    if action == "excessive":
        sys.stdout.buffer.write(b"x" * (16 * 1024 * 1024 + 1))
        sys.stdout.buffer.flush()
        continue
    print(json.dumps({"id": request["id"], "ok": True, "result": [os.getpid(), request["args"]]}), flush=True)
`

async function setup(t, idleMs = 5_000) {
  const dir = await mkdtemp(join(tmpdir(), 'wiki-worker-'))
  const db = join(dir, 'writes.txt'), script = join(dir, 'fixture.py')
  await writeFile(script, fixture)
  const runtime = createWorkerRuntime({ python, db, script, idleMs })
  t.after(async () => {
    await runtime.dispose()
    await rm(dir, { recursive: true, force: true, maxRetries: 5 })
  })
  return { runtime, db }
}

test('worker reuses the interpreter, queues independent requests, and retires on idle', async t => {
  const { runtime } = await setup(t, 40)
  const [[pid, first], [next, second]] = await Promise.all([
    runtime.run('echo', { text: 'a\n甲' }), runtime.run('echo', { text: 'b\n乙' }),
  ])
  assert.equal(pid, next)
  assert.equal(first.text, 'a\n甲')
  assert.equal(second.text, 'b\n乙')
  await delay(120)
  assert.notEqual((await runtime.run('echo', {}))[0], pid)
})

test('a lost write response is rejected once; pending work uses a fresh worker', async t => {
  const { runtime, db } = await setup(t)
  const [pid] = await runtime.run('echo', {})
  const lost = assert.rejects(runtime.run('record-and-exit', {}), /worker stopped/i)
  const queued = runtime.run('echo', {})
  await lost
  assert.notEqual((await queued)[0], pid)
  assert.equal(await readFile(db, 'utf8').then(s => s.trim()), 'committed')
  for (const [action, error] of [['broken', /invalid response/], ['excessive', /output limit/]]) {
    await assert.rejects(runtime.run(action, {}), error)
    assert.ok((await runtime.run('echo', {}))[0])
  }
  await assert.rejects(runtime.run('echo', { text: 'x'.repeat(16 * 1024 * 1024) }), /request limit/)
})

test('cancelling queued vs active work does not replay it or discard other callers', async t => {
  const { runtime } = await setup(t)
  const [pid] = await runtime.run('echo', {})
  const slow = runtime.run('slow', {})
  const pending = new AbortController()
  const cancelled = assert.rejects(runtime.run('echo', {}, pending.signal), { name: 'AbortError' })
  pending.abort()
  await cancelled
  assert.equal((await slow)[0], pid)
  const current = new AbortController()
  const stopped = assert.rejects(runtime.run('slow', {}, current.signal), { name: 'AbortError' })
  const survivor = runtime.run('echo', {})
  current.abort()
  await stopped
  assert.equal((await survivor)[0], pid)
  const active = assert.rejects(runtime.run('slow', {}), /disposed/)
  const queued = assert.rejects(runtime.run('echo', {}), /disposed/)
  runtime.dispose()
  await Promise.all([active, queued])
  await assert.rejects(runtime.run('echo', {}), /disposed/)
})

test('real worker returns Unicode data and recovers from application errors in the same library', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'wiki-worker-real-'))
  const runtime = createWorkerRuntime({ python, db: join(dir, 'library.sqlite3') })
  t.after(async () => {
    await runtime.dispose()
    await rm(dir, { recursive: true, force: true, maxRetries: 5 })
  })
  await assert.rejects(runtime.run('nonexistent', {}), /Unknown research wiki action/)
  await runtime.run('import', { source_id: '甲', content: '提问\n原文', kind: 'chat' })
  assert.equal((await runtime.run('read', { source_id: '甲' })).content, '提问\n原文')
})
