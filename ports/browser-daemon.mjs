import { createHmac, timingSafeEqual } from 'node:crypto'
import { watch } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { basename, dirname } from 'node:path'
import { createOperations } from './operations.mjs'
import { createWorkerRuntime, defaultPython } from './core/runtime-worker.mjs'
import { createZoteroLauncher } from './zotero-link.mjs'

const uiActions = new Set([
  'status', 'read', 'progress', 'sections', 'page', 'search', 'hybrid_search', 'discover',
  'graph', 'graph_hierarchy', 'graph_neighbors', 'graph_edge_evidence', 'paths', 'communities',
  'paper_lineage', 'paper_relations', 'paper_matrix',
  'compare', 'list_disagreements', 'read_disagreement',
  'discussion_notes', 'experience_list', 'experience_resolve', 'ccfa_project', 'ccfa_claim', 'ccfa_exemplar', 'index_status', 'job_status',
])

function json(response, status, result) {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' })
  response.end(JSON.stringify(result))
}

function authenticated(header, key) {
  const expected = Buffer.from('Bearer ' + key)
  const actual = Buffer.from(header || '')
  return actual.length === expected.length && timingSafeEqual(actual, expected)
}

async function start({ dbPath, port, key, keyPath, fingerprint }) {
  const htmlPath = new URL('./browser.html', import.meta.url)
  const html = await readFile(htmlPath)
  const origin = 'http://127.0.0.1:' + port
  const runtime = createWorkerRuntime({ db: dbPath, python: process.env.DSH_RESEARCH_WIKI_PYTHON || defaultPython(), idleMs: 60_000 })
  const run = createOperations({ runtime })
  const openZotero = createZoteroLauncher(runtime)
  const server = createServer({ requestTimeout: 15_000, headersTimeout: 10_000 }, async (req, res) => {
    res.setHeader('Cache-Control', 'no-store')
    res.setHeader('Referrer-Policy', 'no-referrer')
    res.setHeader('X-Content-Type-Options', 'nosniff')
    res.setHeader('Cross-Origin-Resource-Policy', 'same-origin')
    const fail = (status, error) => json(res, status, { ok: false, error })
    if (req.headers.host !== '127.0.0.1:' + port) return fail(403, 'Local host required.')
    if (req.method === 'GET' && req.url === '/') {
      res.writeHead(200, {
        'Content-Type': 'text/html; charset=utf-8',
        'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
      })
      return res.end(html)
    }
    const challenge = /^\/health\/([a-f0-9]{32})$/.exec(req.url)
    if (req.method === 'GET' && challenge) {
      res.writeHead(204, { 'X-Wiki-Proof': createHmac('sha256', key).update(fingerprint + challenge[1]).digest('hex') })
      return res.end()
    }
    const zoteroAction = req.url === '/api/open-zotero'
    if (req.method !== 'POST' || (!zoteroAction && req.url !== '/api/read')) return fail(404, 'Unknown browser request.')
    if (req.headers.origin !== origin ||
        (req.headers['sec-fetch-site'] && req.headers['sec-fetch-site'] !== 'same-origin') ||
        req.headers['x-wiki-view'] !== '1' || !authenticated(req.headers.authorization, key)) {
      return fail(403, '请从 Codex 重新打开研究经验库，以取得当前本机浏览链接。')
    }
    if (req.headers['content-type']?.split(';')[0].trim().toLowerCase() !== 'application/json') {
      return fail(415, 'Expected JSON.')
    }
    const abort = new AbortController()
    res.once('close', () => { if (!res.writableEnded) abort.abort() })
    try {
      const chunks = []
      let size = 0
      for await (const chunk of req) {
        size += chunk.length
        if (size > 32768) return fail(413, 'Browser request is too large.')
        chunks.push(chunk)
      }
      const input = JSON.parse(Buffer.concat(chunks).toString('utf8'))
      if (!zoteroAction && !uiActions.has(input?.action)) return fail(400, 'Unknown browser action.')
      const signal = AbortSignal.any([abort.signal, AbortSignal.timeout(zoteroAction ? 18_000 : 90_000)])
      const value = zoteroAction ? await openZotero(input, signal) : await run('wiki_query', input, signal)
      json(res, 200, { ok: true, value })
    } catch (error) {
      if (!res.destroyed && !res.headersSent) fail(400, String(error.message || error))
    }
  })
  server.maxHeadersCount = 32
  const bound = await new Promise((accept, reject) => {
    server.once('error', error => ['EADDRINUSE', 'EACCES'].includes(error.code) ? accept(false) : reject(error))
    server.listen(port, '127.0.0.1', () => accept(true))
  })
  if (!bound) return 'occupied'
  // End stale processes when the user revokes the link or the installed files are replaced.
  const watchers = []
  let closing = false
  const close = () => {
    if (closing) return
    closing = true
    for (const watcher of watchers) watcher.close()
    server.close()
    server.closeAllConnections()
    void runtime.dispose()
  }
  try {
    watchers.push(watch(dirname(keyPath), async (_, name) => {
      if (name && name !== basename(keyPath)) return
      const current = await readFile(keyPath, 'utf8').catch(() => null)
      if (current !== key) close()
    }))
    for (const asset of [htmlPath, new URL(import.meta.url)]) watchers.push(watch(asset, close))
    for (const watcher of watchers) watcher.on('error', close)
    process.once('SIGTERM', close)
    process.once('SIGINT', close)
  } catch (error) { close(); throw error }
  return 'ready'
}

process.once('message', async options => {
  let status
  try { status = await start(options) } catch { status = 'failed' }
  if (process.connected) process.send(status)
})
