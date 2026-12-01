import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { cp, mkdir, mkdtemp, readdir, rm, writeFile } from 'node:fs/promises'
import { get } from 'node:http'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import test from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { promisify } from 'node:util'
import { createWorkerRuntime } from '../../runtime-worker.mjs'

const ports = fileURLToPath(new URL('..', import.meta.url))
const execute = promisify(execFile)

async function running(origin) {
  try { return (await fetch(origin, { signal: AbortSignal.timeout(500) })).ok } catch { return false }
}

async function waitForStop(origin) {
  for (let i = 0; i < 40 && await running(origin); i++) await delay(100)
  assert.equal(await running(origin), false, 'daemon should stop after its key or install is removed')
}

test('standalone view survives its caller, shares the selected library and serves authenticated reads only', async t => {
  const root = await mkdtemp(join(tmpdir(), 'wiki-browser-'))
  const plugin = join(root, 'plugin')
  const dbPath = join(root, 'test.sqlite3')
  const stateDir = join(root, 'state')
  const runtime = createWorkerRuntime({ db: dbPath })
  const origins = new Set()
  t.after(async () => {
    await runtime.dispose()
    for (const key of await readdir(stateDir).catch(() => [])) await rm(join(stateDir, key))
    await Promise.all([...origins].map(waitForStop))
    await rm(root, { recursive: true, force: true, maxRetries: 4 })
  })
  await mkdir(join(plugin, 'core'), { recursive: true })
  for (const file of ['local-browser.mjs', 'browser-daemon.mjs', 'operations.mjs']) {
    await cp(join(ports, file), join(plugin, file))
  }
  await cp(join(dirname(ports), 'capabilities.mjs'), join(plugin,'capabilities.mjs'))
  await cp(join(dirname(ports), 'zotero-link.mjs'), join(plugin, 'zotero-link.mjs'))
  for (const file of ['runtime-worker.mjs', 'background-index.mjs', 'worker.py', 'store']) {
    await cp(join(dirname(ports), file), join(plugin, 'core', file), { recursive: true })
  }
  await writeFile(join(plugin, 'browser.html'), '<!doctype html><title>Fixture viewer</title>')
  await runtime.run('import_if_absent', { source_id: 'fixture', title: 'Fixture note', content: 'Shared source text' })
  const entry = pathToFileURL(join(plugin, 'local-browser.mjs')).href
  const start = async db => {
    const script = 'const {ensureLocalBrowser} = await import(process.argv[1]);' +
      'console.log(await ensureLocalBrowser({dbPath:process.argv[2],stateDir:process.argv[3]}))'
    const { stdout } = await execute(process.execPath, ['--input-type=module', '-e', script, entry, db, stateDir], { windowsHide: true, timeout: 25000 })
    const address = new URL(stdout.trim())
    origins.add(address.origin)
    return address
  }
  const [first, second] = await Promise.all([start(dbPath), start(dbPath)])
  assert.ok(first.href === second.href, 'concurrent openings must reuse a single authenticated endpoint')
  const header = {
    'Content-Type': 'application/json', 'X-Wiki-View': '1', Origin: first.origin,
    Authorization: 'Bearer ' + new URLSearchParams(first.hash.slice(1)).get('key'),
  }
  const post = (body, headers = header) => fetch(first.origin + '/api/read', {
    method: 'POST', headers, body: JSON.stringify(body),
  })
  assert.match(await (await fetch(first)).text(), /Fixture viewer/)
  const status = await (await post({ action: 'status' })).json()
  assert.equal(status.value.counts.pending, 1)
  const tasks = await (await post({ action: 'job_status' })).json()
  assert.equal((await (await post({action:'capabilities'})).json()).value.version, '1.1.0')
  assert.equal(tasks.value.pending, 1)
  assert.equal((await (await post({ action: 'read', args: { source_id: 'fixture' } })).json()).value.content, 'Shared source text')
  for (const change of [{ Origin: 'https://other.example' }, { 'Sec-Fetch-Site': 'cross-site' },
    { Authorization: 'Bearer unknown' }, { 'X-Wiki-View': '' }]) {
    assert.equal((await post({ action: 'status' }, { ...header, ...change })).status, 403, Object.keys(change)[0])
  }
  assert.equal(await new Promise((accept, reject) =>
    get(first.origin, { headers: { Host: 'other.example' } }, res => { res.resume(); accept(res.statusCode) }).on('error', reject)
  ), 403)
  for (const input of [
    { action: 'remove', args: { source_id: 'fixture' } }, { action: 'status', db: '/other' },
    { action: 'scan_commit', args: { source_id: 'fixture' } },
    { action: 'ccfa_project', args: { project_id: 'bad', title: 'Blocked' } },
    { action: 'graph', args: { output_path: join(root, 'bad.html') } },
  ]) assert.equal((await post(input)).status, 400)
  const launch = (input, headers = header) => fetch(first.origin + '/api/open-zotero', {
    method: 'POST', headers, body: JSON.stringify(input),
  })
  assert.equal((await launch({ source_id:'zotero-user-ABCD2345' }, { ...header, Origin:'https://other.example' })).status, 403)
  assert.equal((await launch({ source_id:'zotero-user-ABCD2345' })).status, 400)
  assert.equal((await launch({ url:'https://other.example' })).status, 400)
  // A new source in the same DB becomes visible to the running view without a restart.
  await runtime.run('import_if_absent', { source_id: 'another', content: 'Different note' })
  assert.equal((await (await post({ action: 'status' })).json()).value.counts.pending, 2)
  const other = await start(join(root, 'empty.sqlite3'))
  assert.notEqual(other.origin, first.origin)
  const isolated = await fetch(other.origin + '/api/read', {
    method: 'POST', headers: { ...header, Origin: other.origin, Authorization: 'Bearer ' + new URLSearchParams(other.hash.slice(1)).get('key') },
    body: JSON.stringify({ action: 'status' }),
  })
  assert.equal((await isolated.json()).value.counts.pending, 0)
  await writeFile(join(plugin, 'browser.html'), '<!doctype html><title>Updated viewer</title>')
  await Promise.all([...origins].map(waitForStop))
  const reopened = await start(dbPath)
  assert.ok(first.href === reopened.href, 'a new daemon should restore the bookmarked URL')
  assert.match(await (await fetch(reopened)).text(), /Updated viewer/)
})
