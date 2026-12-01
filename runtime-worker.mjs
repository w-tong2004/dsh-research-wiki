import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createBackgroundIndex } from './background-index.mjs'

const defaultScript = fileURLToPath(new URL('./worker.py', import.meta.url))
const maxFrameBytes = 16 * 1024 * 1024
const maxQueuedBytes = 32 * 1024 * 1024

export function defaultPython() {
  const root = join(process.env.DSH_HOME || homedir() + '/.dsh', 'dsh-runtimes', 'dsh-primary-runtime', 'dependencies', 'python')
  const candidates = process.platform === 'win32' ? [join(root, 'python.exe')] : [join(root, 'bin', 'python3')]
  return candidates.find(path => existsSync(path)) ?? (process.platform === 'win32' ? 'python' : 'python3')
}

const readActions = new Set([
  'capabilities', 'read', 'progress', 'status', 'page', 'discussion_notes', 'compare',
  'search_v1', 'search', 'discover', 'hybrid_search', 'paper_relations', 'paper_lineage', 'library_lineage', 'sections',
  'batch_overview', 'batch_targets', 'job_status', 'index_status', 'list_aliases',
  'list_disagreements', 'read_disagreement', 'vocabulary', 'prepare_candidates',
  'experience_list', 'experience_resolve', 'experience_export', 'source_export', 'archive_list', 'archive_export',
  'project_materials', 'project_compare', 'project_export', 'task_status',
])

export function createWorkerRuntime(options) {
  const readerCount = Math.max(2, options?.readers ?? 2)
  const writer = createLane(options)
  const readers = Array.from({ length: readerCount }, () => createLane(options))
  const indexer = createLane(options)
  const leases = createLane(options)
  function dispatch(action, args, signal) {
    if (action === 'index_task_batch') return indexer.run(action,args,signal)
    if (action.startsWith('task_') || ['extraction_claim','extraction_renew','extraction_finish'].includes(action)) {
      return leases.run(action,args,signal)
    }
    const lane = readActions.has(action) && !args?.output_path
      ? readers.reduce((a,b) => a.load() <= b.load() ? a : b) : writer
    return lane.run(action,args,signal)
  }
  const background = createBackgroundIndex(dispatch)
  return {
    resumeIndex: background.resume,
    async run(action, args, signal) {
      if (action === 'build_index' || action === 'index_batch') return background.batch(args,signal)
      const result = await dispatch(action,args,signal)
      // Registration is already committed. A scheduling diagnostic must never turn
      // a successful user write into an ambiguous failed write that would be replayed.
      try { await background.after(action,args,result) } catch (error) {
        if (result && typeof result === 'object' && !Array.isArray(result)) {
          result.index_schedule_warning = String(error.message || error)
        }
      }
      return result
    },
    async dispose() {
      await background.dispose()
      await Promise.all([writer,indexer,leases,...readers].map(lane => lane.dispose()))
    },
  }
}

function createLane({ python = defaultPython(), db, script = defaultScript, idleMs = 900_000 }) {
  let child = null
  let stopping = false
  let disposed = false
  let nextId = 0
  let active = null
  let idleTimer
  let queuedBytes = 0
  const queue = []

  function settle(request, error, result) {
    request.signal?.removeEventListener('abort', request.cancel)
    if (error) request.reject(error)
    else request.resolve(result)
  }

  function stop(error) {
    stopping = true
    clearTimeout(idleTimer)
    if (active) {
      settle(active, error)
      active = null
    }
    child?.kill()
    // The close handler restarts the queue only after this process has exited.
  }

  function keepAlive(needed) {
    const method = needed ? 'ref' : 'unref'
    for (const handle of [child, child.stdin, child.stdout, child.stderr]) handle[method]?.()
  }

  function launch() {
    const proc = spawn(python, ['-B', '-X', 'utf8', script, '--stdio'], {
      cwd: dirname(script), windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
    })
    child = proc
    let stderr = Buffer.alloc(0)
    let parts = []
    let received = 0
    proc.stderr.on('data', chunk => {
      stderr = Buffer.concat([stderr, chunk.subarray(-2048)]).subarray(-2048)
    })
    function fail(error) {
      if (proc === child) stop(error)
    }
    proc.on('error', error => {
      const message = error.code === 'ENOENT'
        ? new Error('Cannot start the wiki Python worker. Set DSH_RESEARCH_WIKI_PYTHON to an installed Python executable.')
        : error
      fail(message)
    })
    proc.stdin.on('error', fail)
    proc.stdout.on('error', fail)
    proc.stderr.on('error', fail)
    proc.stdout.on('data', chunk => {
      if (proc !== child || stopping) return
      if (!active) return stop(new Error('Wiki worker sent an unexpected response.'))
      const newline = chunk.indexOf(10)
      const data = newline === -1 ? chunk : chunk.subarray(0, newline)
      received += data.length
      if (received > maxFrameBytes) return stop(new Error('Wiki response exceeds the worker output limit. Try a smaller page.'))
      parts.push(data)
      if (newline === -1) return
      let response
      try {
        if (newline !== chunk.length - 1) throw new Error()
        response = JSON.parse(Buffer.concat(parts, received).toString('utf8'))
        if (response?.id !== active.id || !(
          (response.ok === true && Object.hasOwn(response, 'result')) ||
          (response.ok === false && typeof response.error === 'string')
        )) throw new Error()
      } catch {
        return stop(new Error('Wiki worker returned an invalid response.'))
      }
      parts = []
      received = 0
      const done = active
      active = null
      settle(done, response.ok ? null : new Error(response.error), response.result)
      pump()
    })
    proc.on('close', (code, signal) => {
      clearTimeout(idleTimer)
      if (active) {
        const details = stderr.toString('utf8').trim()
        settle(active, new Error(`Wiki worker stopped (${code ?? signal}).${details ? ' ' + details : ''}`))
        active = null
      }
      child = null
      stopping = false
      // A request whose result was lost may already have committed. Never replay it.
      pump()
    })
  }

  function pump() {
    if (disposed || stopping || active) return
    clearTimeout(idleTimer)
    if (!queue.length) {
      if (child) {
        idleTimer = setTimeout(() => stop(), idleMs)
        idleTimer.unref()
        keepAlive(false)
      }
      return
    }
    active = queue.shift()
    queuedBytes -= active.frame.length
    try {
      if (!child) launch()
      keepAlive(true)
      child.stdin.write(active.frame)
    } catch (error) {
      if (child) return stop(error)
      settle(active, error)
      active = null
      queueMicrotask(pump)
    }
  }

  async function run(action, args, signal) {
    signal?.throwIfAborted()
    if (disposed) throw new Error('Wiki worker is disposed.')
    const id = ++nextId
    const frame = Buffer.from(JSON.stringify({ id, db, action, args }) + '\n')
    if (frame.length - 1 > maxFrameBytes) throw new Error('Wiki input exceeds the worker request limit.')
    if (queue.length >= 64 || queuedBytes + frame.length > maxQueuedBytes) throw new Error('Wiki worker queue is full. Retry after current work finishes.')
    return new Promise((resolve, reject) => {
      const request = { id, frame, signal, resolve, reject, cancel() {
        const error = signal.reason || new Error('Wiki operation was cancelled.')
        if (active === request) {
          // Retain the slot until Python acknowledges the original request.
          settle(request, error)
          child.stdin.write(JSON.stringify({ cancel: id }) + '\n')
          return
        }
        const index = queue.indexOf(request)
        if (index >= 0) {
          queue.splice(index, 1)
          queuedBytes -= frame.length
          settle(request, error)
        }
      } }
      signal?.addEventListener('abort', request.cancel, { once: true })
      queue.push(request)
      queuedBytes += frame.length
      if (stopping && child) keepAlive(true)
      pump()
    })
  }

  function dispose() {
    disposed = true
    const error = new Error('Wiki worker is disposed.')
    for (const request of queue.splice(0)) settle(request, error)
    queuedBytes = 0
    if (!child) return
    keepAlive(true)
    const closed = new Promise(resolve => child.once('close', () => resolve()))
    stop(error)
    return closed
  }

  return { run, dispose, load: () => queue.length + Number(active !== null) }
}
