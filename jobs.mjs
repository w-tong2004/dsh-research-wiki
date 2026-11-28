import { analyzePaper, processSource } from './processor.mjs'

// One background run per mounted library. Only completed passages and failed revisions
// are durable; a new host process waits for an explicit start before calling a model.
export function createJobs(runtime, extractionRoute, auditRoute) {
  let controller
  let state = { phase: 'idle', operation: null, processed: 0, errors: 0 }

  async function overview(signal) {
    // Capture the phase before reading counters: a terminal phase must reflect committed writes.
    const snapshot = { ...state }
    const totals = await runtime.run('batch_overview', {}, signal)
    const disagreement_scan = await runtime.run('disagreement_overview', {}, signal)
    const index = await runtime.run('index_status', {}, signal)
    return { ...totals, ...snapshot, index, disagreement_scan }
  }

  async function work(operation, authorize, signal) {
    const run = (action, args, requestSignal = signal) => {
      signal.throwIfAborted()
      authorize()
      return runtime.run(action, args, requestSignal)
    }
    if (operation === 'index') {
      do {
        state.coverage = await run('index_batch', {})
        if (!state.coverage.complete && state.coverage.available === false) throw new Error(state.coverage.detail || '请先安装本地检索模型。')
      } while (!state.coverage.complete)
      return
    }
    const { agent, llm } = authorize()
    async function compare(source) {
      const deadline = AbortSignal.any([signal, AbortSignal.timeout(240_000)])
      const scopedRun = (action, args) => run(action, args, deadline)
      const result = await analyzePaper(scopedRun, llm, agent, deadline, source)
      state.compared_pairs = (state.compared_pairs ?? 0) + result.compared_pairs
      state.new_disagreements = (state.new_disagreements ?? 0) + result.records.filter(record => record.changed).length
      return result.completed
    }
    if (operation === 'scan') {
      for (;;) {
        const sources = await run('disagreement_targets', {})
        if (!sources.length) return
        for (const source of sources) {
          state.current = source.title
          if (await compare(source)) state.processed++
        }
      }
    }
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
            const step = async (action, args) => {
              const result = await run(action, args, deadline)
              if (action === 'progress' && result.digest !== source.digest) {
                throw new Error('来源已更新，新版可在下一次任务中处理。')
              }
              return result
            }
            progress = await processSource(step, llm, agent, deadline, source.source_id, 3, fixedRoute, auditRoute)
          } while (progress.status !== 'ready')
          state.processed++
        } catch (error) {
          signal.throwIfAborted()
          await run('batch_failure', { source_id: source.source_id, digest: source.digest, reason: String(error.message || error) })
          state.errors++
          continue
        }
        if (progress.published_now) {
          try {
            await compare(source)
          } catch (error) {
            signal.throwIfAborted()
            // A comparison failure leaves publication intact and the paper eligible for the scan.
            state.comparison_message = String(error.message || error)
          }
        }
      }
    }
  }

  function start(operation, authorize) {
    if (!['extract', 'retry', 'index', 'scan'].includes(operation)) throw new Error('未知任务。')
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
