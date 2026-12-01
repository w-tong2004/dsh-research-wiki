import { processSource } from './processor.mjs'
import {setTimeout as delay} from 'node:timers/promises'

// One background run per mounted library. Only completed passages and failed revisions
// are durable; a new host process waits for an explicit start before calling a model.
export function createJobs(runtime, extractionRoute, auditRoute) {
  let controller
  let state = { phase: 'idle', operation: null, processed: 0, errors: 0 }

  async function overview(signal) {
    // Capture the phase before reading counters: a terminal phase must reflect committed writes.
    const snapshot = { ...state }
    const totals = await runtime.run('batch_overview', {}, signal)
    const index = await runtime.run('index_status', {}, signal)
    const background_tasks = await runtime.run('task_status', {}, signal)
    return { ...totals, ...snapshot, index, background_tasks }
  }

  async function work(operation, authorize, signal) {
    const run = (action, args, requestSignal = signal) => {
      signal.throwIfAborted()
      authorize()
      return runtime.run(action, args, requestSignal)
    }
    if (operation === 'index') {
      do {
        state.coverage = await run('build_index', {})
        if (state.coverage.busy) await delay(500, undefined, {signal})
        if (!state.coverage.complete && state.coverage.available === false) throw new Error(state.coverage.detail || '请先安装本地检索模型。')
      } while (!state.coverage.complete)
      return
    }
    const { agent, llm } = authorize()
    const selection = agent.session?.requestHeader?.()?.config
    const route = extractionRoute || (selection?.provider && selection.model ? selection : agent.options)
    if (!route?.model || !route?.provider) throw new Error('请先在当前会话中选择提炼模型。')
    const fixedRoute = { provider: route.provider, model: route.model }
    let cursor = ''
    while (true) {
      const sources = await run('batch_targets', { cursor, retry: operation === 'retry' })
      if (!sources.length) return
      for (const source of sources) {
        cursor = source.source_id
        state.current = source.title
        let progress
        try {
          do {
            const deadline = AbortSignal.any([signal, AbortSignal.timeout(300_000)])
            const step = async (action, args, scoped) => {
              if (action === 'task_finish') return runtime.run(action,args)
              const result = await run(action, args, scoped || deadline)
              if (action === 'progress' && result.digest !== source.digest) {
                throw new Error('来源已更新，新版可在下一次任务中处理。')
              }
              return result
            }
            progress = await processSource(step, llm, agent, deadline, source.source_id, 3, fixedRoute, auditRoute)
            if (progress.leased_elsewhere) break
          } while (progress.status !== 'ready')
          if (!progress.leased_elsewhere) state.processed++
        } catch (error) {
          signal.throwIfAborted()
          if (error.code === 'WIKI_LEASE_LOST') continue
          await run('batch_failure', { source_id: source.source_id, digest: source.digest, reason: String(error.message || error) })
          state.errors++
          continue
        }
      }
    }
  }

  function start(operation, authorize) {
    if (!['extract', 'retry', 'index'].includes(operation)) throw new Error('未知任务。')
    if (controller) throw new Error('已有任务在运行，请先暂停。')
    authorize()
    controller = new AbortController()
    const signal = controller.signal
    state = { phase: 'running', operation, processed: 0, errors: 0 }
    work(operation, authorize, signal).then(() => { state.phase = 'done' }, error => {
      state.phase = signal.aborted ? 'paused' : 'error'
      if (!signal.aborted) state.message = String(error.message || error)
    }).finally(() => { delete state.current; controller = undefined })
    return { ...state }
  }

  function pause() {
    if (controller) { state.phase = 'pausing'; controller.abort() }
    return { ...state }
  }
  return { overview, start, pause }
}
