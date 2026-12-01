import { randomUUID } from 'node:crypto'

const owner = process.pid + '/' + randomUUID()

/** Hold the same fenced source/job token while slow model work is running. */
export async function withTaskLease(run, spec, signal, operation) {
  signal?.throwIfAborted()
  const claim = await run('task_claim', { ...spec, owner }, signal)
  if (!claim.acquired) return claim
  const lost = new AbortController()
  const scoped = signal ? AbortSignal.any([signal, lost.signal]) : lost.signal
  let pending, timer, stopped = false
  const renew = () => {
    timer = setTimeout(() => {
      pending = run('task_renew', { token: claim.token }, scoped).catch(error => {
        if (!scoped.aborted) lost.abort(error)
      }).finally(() => { if (!stopped && !scoped.aborted) renew() })
    }, claim.renew_after_ms)
    timer.unref()
  }
  renew()
  let state = 'queued', detail = '', value
  try {
    const result = await operation(claim.token, scoped)
    scoped.throwIfAborted()
    state = result.state
    detail = result.detail || ''
    value = result.value
  } catch (error) {
    if (lost.signal.aborted || /lease expired|current extraction lease/i.test(String(error?.message))) {
      error.code = 'WIKI_LEASE_LOST'
    }
    if (!scoped.aborted) { state = 'error'; detail = String(error.message || error) }
    throw error
  } finally {
    stopped = true
    clearTimeout(timer)
    if (pending) await pending
    // A dead/expired owner cannot clear its successor's lease. During host shutdown
    // the worker may already be gone; expiry allows another client to resume.
    try {
      const receipt = await run('task_finish', { token: claim.token, state, detail })
      state = receipt.state
    } catch (error) {
      if (!scoped.aborted) {
        if (/lease expired/i.test(String(error?.message))) error.code = 'WIKI_LEASE_LOST'
        throw error
      }
    }
  }
  return { acquired: true, state, value }
}

const mutations = new Set([
  'import','import_if_absent','sync','discussion_save','review','remove','experience_distill',
  'experience_feedback','experience_update','checkpoint','finalize','commit',
])

export function createBackgroundIndex(run, { delayMs = 300 } = {}) {
  const lifecycle = new AbortController()
  const foreground = new Set()
  let timer, running, recovery, pending = false, disposed = false
  function schedule(delay = delayMs) {
    if (disposed) return
    pending = true
    if (running) return
    clearTimeout(timer)
    timer = setTimeout(() => {
      timer = undefined
      pending = false
      let retry = false, retryMs = delayMs
      running = withTaskLease(run, { kind:'index' }, lifecycle.signal, async (token, signal) => {
        let value
        do {
          value = await run('index_task_batch', { token, batch_size:32 }, signal)
          if (value.available === false) return { state:'blocked', detail:value.detail || 'Local encoder unavailable', value }
          if (!value.complete && !value.indexed_this_call && value.interrupted) return { state:'queued', value }
        } while (!value.complete)
        return { state:'done', value }
      }).then(result => {
        if (result.reason === 'busy') {
          retry = true
          retryMs = Math.min(30_000, Math.max(500, result.retry_after_ms || 1000))
        } else if (result.state === 'queued') retry = true
      }).catch(() => {
        // withTaskLease persists diagnostics. A subsequent write or explicit run retries.
      }).finally(() => {
        running = undefined
        if (pending || retry) schedule(pending ? delayMs : retryMs)
      })
    }, delay)
    timer.unref()
  }
  return {
    resume() {
      if (!disposed && !recovery) {
        // The host opts in after establishing write permission. Probe without
        // creating a library or enqueueing work in an idle or blocked library.
        recovery = run('task_status', {}, lifecycle.signal).then(({index}) => {
          if (disposed || pending || running) return
          if (index.state === 'queued') schedule()
          if (index.state === 'running') schedule(Math.max(delayMs, index.expires_at - Date.now()))
        }).catch(() => { recovery = undefined })
      }
      return recovery
    },
    async after(action, args, result) {
      const catchUp = action === 'rollback_index' && result?.requires_catch_up
      if (disposed || !(mutations.has(action) || (action === 'ccfa_exemplar' && args?.source_id) || catchUp)) return
      const job = await run('task_enqueue_index', catchUp ? {force:true} : {})
      if (job.state === 'queued' || job.state === 'running') schedule()
    },
    async batch(args, signal) {
      const request = signal ? AbortSignal.any([lifecycle.signal, signal]) : lifecycle.signal
      const job = withTaskLease(run, {kind:'index',force:true}, request, async (token, scope) => {
        const value = await run('index_task_batch', { ...args, token }, scope)
        const state = value.available === false ? 'blocked' : value.complete ? 'done' : 'queued'
        return {state, value, detail:value.detail}
      })
      foreground.add(job)
      try {
        const result = await job
        if (result.acquired) return result.value
        const status = await run('index_status', {}, request)
        return { ...status, busy:result.reason === 'busy', indexed_this_call:0,
                 retry_after_ms:result.retry_after_ms || 0 }
      } finally {
        foreground.delete(job)
      }
    },
    async dispose() {
      disposed = true
      clearTimeout(timer)
      lifecycle.abort()
      await Promise.allSettled([recovery, running, ...foreground])
    },
  }
}
