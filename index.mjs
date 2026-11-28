import { createWorkerRuntime } from './runtime-worker.mjs'
import { lstat, realpath } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, dirname, extname, isAbsolute, join, relative, sep } from 'node:path'
import { processSource, analyzePaper, analyzeProblem } from './processor.mjs'
import { createJobs } from './jobs.mjs'

export const name = 'research-wiki'
const toolServices = ['tools', 'sandboxPolicy', 'approval', 'llm']

const text = description => ({ type: 'string', description })
// RC5 accepts integer schemas but rejects the JSON Schema minimum keyword.
// Keep the bounds with the local validator, outside the published schema.
const minimumBySchema = new WeakMap()
function integer(description, minimum = 1) {
  const schema = { type: 'integer', description }
  minimumBySchema.set(schema, minimum)
  return schema
}
const flag = description => ({ type: 'boolean', description })
const choice = (...values) => ({ type: 'string', enum: values })
const object = (properties, required = []) => ({
  type: 'object', properties, required, additionalProperties: false,
})

const sourceId = text('Exact source_id returned by the wiki.')
const offset = integer('Zero-based character offset or row offset.', 0)
const ordinal = integer('Zero-based published evidence ordinal.', 0)
const digest = text('Exact source revision digest.')
const limit = integer('Positive result limit. Omit for the default.')
const query = text('Keywords, research problem, method, or other topic to look up.')
const kind = { type: 'string', enum: ['paper', 'chat', 'note'] }
const entry = object({
  problem: text('Research problem or question addressed by this item.'),
  method: text('Method or approach used to address the problem.'),
  gap: text('Specified gap or limitation. Omit if the source does not establish one.'),
  claim: text('An attributed finding or observation supported by the evidence.'),
  condition: text('Relevant dataset, metric, baseline, budget, caveat, or test condition.'),
  evidence: text('An exact contiguous quote from the imported source. Do not translate, paraphrase, or splice it.'),
  evidence_start: integer('Absolute zero-based Unicode character offset of this exact quote.', 0),
  evidence_page: integer('Physical PDF page where the quote starts, when available.'),
  interpretation: text('Optional analysis. Mark it as interpretation rather than stating it as a source finding.'),
}, ['evidence'])

const extractNewSources = 'Set extract=false to register without model calls. Continue pending sources with process or the batch panel.'
const extractionOptions = {
  extract: flag('Process pending passages during this call (default true).'),
  verify: flag('Check file bytes even if the filesystem reports no change.'),
  analyze_on_publish: flag('Automatically check the published paper for cross-paper disagreements (default true).'),
}
const labelType = choice('problem', 'method')
const refs = object({ source_id: sourceId, digest, ordinal, direction: choice('positive', 'negative', 'neutral', 'unclear') }, ['source_id', 'digest', 'ordinal'])
const dimension = object({ assessment: choice('match','different','unknown','not_applicable'), detail: text('Explain using the two sources.') }, ['assessment', 'detail'])
const conditions = object({ dataset_or_task: dimension, metric: dimension, baseline: dimension, budget: dimension })
const tools = {
  import: {
    description: `Import one user-selected local paper, chat transcript, or note into the wiki. Supply a file path or the original text. Keep chat speaker labels when available. ${extractNewSources}`,
    args: object({
      source_id: text('Required for inline content. Use a stable ID that identifies the source across updates. Omit for a file to use its path-based ID.'),
      path: text('Absolute path to a selected local document. Provide either path or content.'),
      kind,
      title: text('Optional source title.'),
      content: text('Original text or selected transcript. Requires a stable source_id. Provide either content or path.'),
      ...extractionOptions,
    }),
    mutates: true,
  },
  sync: {
    description: `Import or refresh supported files in a selected local directory. Continue with next_cursor until null; use the cursor even if files move between calls. Files missing on disk are kept. Explicitly removed sources are skipped. ${extractNewSources}`,
    args: object({
      directory: text('Absolute path to the selected source directory.'),
      register_all: flag('Register the whole folder in one scan without model calls. Returns counts and errors; use Tasks to extract later. Omit cursor, limit and offset.'),
      cursor: text('Value of next_cursor from the preceding scan page.'),
      ...extractionOptions,
      offset,
      limit: integer('Number of files to process on this page. Default 40, maximum 200.'),
    }, ['directory']),
    mutates: true,
    timeoutMs: 600_000,
  },
  read: {
    description: 'Read a passage or verify a quote by source_id, optional version and character offset.',
    args: object({ source_id: sourceId, digest, offset, limit, natural: flag('Prefer a sentence/paragraph boundary.') }, ['source_id']),
  },
  process: {
    description: 'Resume extraction and evidence assessment for one source. After publication, check the new paper for cross-paper disagreements. Set analyze_on_publish=false to skip that check.',
    args: object({ source_id: sourceId, max_chunks: integer('Passages per call, 1–8 (default 3).'), analyze_on_publish: extractionOptions.analyze_on_publish }, ['source_id']),
    mutates: true, timeoutMs: 600_000,
  },
  progress: {
    description: 'Inspect a source revision, coverage, durable passage summaries, and where to resume.',
    args: object({ source_id: sourceId, limit, offset, include_entries: flag('Include saved candidate entries.') }, ['source_id']),
  },
  checkpoint: {
    description: 'Persist one read passage, its summary and grounded findings. Use the exact receipt, start, and exclusive end from read. Give no_findings_reason for a passage without entries. Checkpointed manual entries initially have unreviewed status.',
    args: object({ source_id: sourceId, digest, offset, end: integer('Exclusive end returned by read.'),
      receipt: text('Receipt returned by read.'), summary: text('Passage summary.'), entries: {type:'array',items:entry},
      no_findings_reason: text('Why no finding is justified.') }, ['source_id','digest','offset','end','receipt','summary','entries']),
    mutates: true,
  },
  finalize: {
    description: 'Publish the fully checkpointed revision atomically, assembling all saved findings and passage summaries.',
    args: object({ source_id: sourceId, digest, summary: text('Optional faithful synopsis.'), no_findings_reason: text('Explain a fully read source with no findings.') }, ['source_id','digest']),
    mutates: true,
  },
  commit: {
    description: 'Publish a completely checkpointed source revision, retaining grounded candidates. Prefer finalize for automatic aggregation.',
    args: object({
      source_id: sourceId,
      digest: text('Exact revision digest returned by the wiki.'),
      summary: text('Faithful summary of the source and its scope.'),
      entries: { type: 'array', items: entry },
      no_findings_reason: text('Explain an empty extraction.'),
    }, ['source_id', 'digest', 'summary', 'entries']),
    mutates: true,
  },
  search: {
    description: 'Find wiki findings with review status. Attribute unreviewed findings and inspect the cited version before drawing conclusions. On no knowledge hits try include_raw with a short exact phrase.',
    args: object({ query, limit, include_raw: flag('Also search for this exact text in saved source snapshots. Raw hits are not reviewed findings.') }, ['query']),
  },
  discover: {
    description: 'Find papers already imported into the local wiki by describing a research need in natural language, including Chinese questions about English papers. Returns ranked papers, matching passages, source revisions, and index coverage. Report keyword fallback or partial coverage. Use search for exact terms; discovery scores represent relevance only.',
    args: object({
      query: text('Describe the research problem or the kind of papers you need.'),
      limit: integer('Number of distinct papers to return, 1–50 (default 12).'),
      build: flag('Allow indexing the next batch of local passages (default true in a writable session).'),
    }, ['query']),
    timeoutMs: 240_000,
  },
  graph: {
    description: 'View typed wiki connections among source, research problem, method, and findings. Shared graph connections are associations. Only provide an output_path if the user requests an HTML export.',
    args: object({
      query,
      limit,
      output_path: text('Optional absolute path to a new .html file. Parent directory must exist.'),
    }),
  },
  remove: {
    description: 'Remove a wiki source and its extracted entries when the user requests it. The original file remains on disk. Harness asks the user for one-time approval before deletion.',
    args: object({ source_id: sourceId }, ['source_id']),
    mutates: true,
  },
  status: {
    description: 'Inspect the local wiki library and list sources, including pending extractions. Use pagination to inspect additional sources.',
    args: object({ offset, limit }),
  },
  compare: {
    description: 'Compare source-backed findings for one research problem and optional method. Preserve differences in data, budget, baselines, and metrics. For unsupported or incompatible comparisons, say what evidence would be needed.',
    args: object({ problem: text('Research problem to compare across sources.'), method: text('Optional method filter.'), limit }, ['problem']),
  },
  review: {
    description: 'Record a model assessment of a published claim and its exact evidence. First inspect its cited version in context; justify subject, comparison, conditions and numerical direction. This action never labels a model opinion as human review.',
    args: object({ source_id: sourceId, digest, ordinal, status: choice('supported','contradicted','insufficient'), reason: text('Ground the assessment in the cited passage.') }, ['source_id','digest','ordinal','status','reason']),
    mutates: true,
  },
  alias: {
    description: 'List aliases, explicitly map two names for the same problem or method, or undo a mapping. Use add only when equivalence is established. Existing topic pages, comparisons and graph share this mapping.',
    args: object({ operation: choice('list','add','remove'), label_type: labelType, alias: text('Alternate spelling or translation.'), canonical: text('Preferred label.'), limit, offset }, ['operation']),
  },
  analyze: {
    description: 'Use the active model to compare paper evidence for a problem and store warranted disagreements with their conditions and citations. An empty result means no candidate in the examined sample.',
    args: object({ problem: text('Research problem.'), method: text('Optional method filter.'), limit: integer('Maximum evidence entries to assess, 1–40 (default 16).') }, ['problem']),
    mutates: true, timeoutMs: 240_000,
  },
  scan_disagreements: {
    description: 'Start or resume a background scan of published local papers for disagreements across differently worded topics. The current writable session is used to review grounded result pairs. Check the Tasks panel for progress.',
    args: object({}),
    mutates: true,
  },
  disagreement: {
    description: 'List, read or explicitly save a persistent disagreement. Supply evidence references from compare. Revising a record needs its id. Stale records must be reassessed. Document each experimental condition before classifying results as comparable and opposite.',
    args: object({ operation: choice('list','read','save'), disagreement_id: text('Record ID.'),
      title: text('Research disagreement.'), reason: text('What differs, what is comparable, and what remains unknown.'),
      status: choice('candidate','different_conditions','comparable_opposite','insufficient_evidence'),
      entries: { type: 'array', items: refs }, conditions, query, limit, offset }, ['operation']),
  },
  page: {
    description: 'Open a Markdown wiki page backed by the library’s stored summaries and evidence. A source page uses its exact source_id. A topic page uses the shared label from extraction. If the label is unknown, search the wiki first. This reads the wiki without reopening or reprocessing source files. Follow next_offset to read more evidence.',
    args: object({
      page_type: { type: 'string', enum: ['source', 'problem', 'method', 'gap', 'claim'] },
      name: text('Exact source_id for a source page, or the shared topic label for other page types.'),
      limit,
      offset,
    }, ['page_type', 'name']),
  },
}

const browserViews = new Map([
  ['status', tools.status.args], ['page', tools.page.args], ['progress', tools.progress.args],
  ['discover', tools.discover.args], ['read', tools.read.args],
  ['search', tools.search.args], ['compare', tools.compare.args], ['graph', object({ query, limit })],
  ['list_disagreements', object({ query, limit, offset })],
  ['read_disagreement', object({ disagreement_id: text('Disagreement ID.') }, ['disagreement_id'])],
])

function installBrowserReader(ctx, runtime, jobs) {
  // Exact Fetch routes on /api are authenticated by the Host and restricted to the owner.
  ctx.connection.fetch.register({
    path: '/api/research-wiki/read', methods: ['POST'], requestBody: 'buffered',
    async fetch(request) {
      const message = await request.json().catch(() => null)
      if (message?.type !== 'client-request' || message.method !== 'research-wiki/read' ||
          typeof message.rpcId !== 'string') return new Response('Invalid request', { status: 400 })
      const envelope = result => Response.json({ type: 'server-response', rpcId: message.rpcId, result })
      try {
        const payload = message.payload
        const schema = payload?.action === 'jobs' ? object({}) : browserViews.get(payload?.action)
        if (!schema) throw new Error('未知的知识库浏览操作。')
        validate(payload.args, schema, payload.action)
        const args = payload.action === 'page' ? { ...payload.args, include_entries: true } :
          payload.action === 'discover' ? { ...payload.args, build: false } : payload.args
        const value = payload.action === 'jobs' ? await jobs.overview(request.signal) : await runtime.run(payload.action, args, request.signal)
        if (payload.action === 'read') delete value.receipt
        return envelope({ ok: true, value })
      } catch (error) {
        return envelope({ ok: false, error: { code: 'wiki/read', message: error.message, details: {} } })
      }
    },
  })
}

function installControls(ctx, jobs, runtime) {
  ctx.connection.fetch.register({
    path: '/api/research-wiki/control', methods: ['POST'], requestBody: 'buffered',
    async fetch(request) {
      const message = await request.json().catch(() => null)
      if (message?.type !== 'client-request' || message.method !== 'research-wiki/control' ||
          typeof message.rpcId !== 'string') return new Response('Invalid request', { status: 400 })
      let result
      try {
        const fields = message.payload
        validate(fields, object({ operation: choice('extract', 'retry', 'pause', 'index', 'analyze', 'scan'), sessionId: text('Current session'), problem: text('Research problem') },
          ['operation']), 'control')
        const authorize = () => {
          const agent = ctx.agents.get(fields.sessionId)
          if (!agent?.session) throw new Error('请先打开一个可写的 Harness 会话。')
          const policy = ctx.sandboxPolicy.resolve({ session: agent.session })
          if (!['workspace-write', 'danger-full-access'].includes(policy.mode)) throw new Error('当前会话只读，无法执行批量任务。')
          return { agent, llm: ctx.llm }
        }
        let value
        if (fields.operation === 'pause') {
          value = jobs.pause()
        } else if (fields.operation === 'analyze') {
          const { agent, llm } = authorize()
          if (!fields.problem?.trim() || fields.problem.length > 500) throw new Error('请选择要比较的研究问题。')
          const signal = AbortSignal.any([request.signal, AbortSignal.timeout(240_000)])
          const run = (action, args) => { authorize(); return runtime.run(action, args, signal) }
          value = await analyzeProblem(run, llm, agent, signal, { problem: fields.problem, limit: 24 })
        } else {
          value = jobs.start(fields.operation, authorize)
        }
        result = { ok: true, value }
      } catch (error) {
        result = { ok: false, error: { code: 'wiki/control', message: error.message } }
      }
      return Response.json({ type: 'server-response', rpcId: message.rpcId, result })
    },
  })
}

function validate(value, schema, label) {
  switch (schema.type) {
    case 'object':
      if (typeof value !== 'object' || value === null || Array.isArray(value)) {
        throw new Error(`${label} must be an object.`)
      }
      for (const key of schema.required) {
        if (!Object.hasOwn(value, key)) throw new Error(`${label}.${key} is required.`)
      }
      for (const [key, child] of Object.entries(value)) {
        if (!Object.hasOwn(schema.properties, key)) throw new Error(`${label}.${key} is not supported.`)
        validate(child, schema.properties[key], `${label}.${key}`)
      }
      break
    case 'array':
      if (!Array.isArray(value)) throw new Error(`${label} must be an array.`)
      value.forEach((item, index) => validate(item, schema.items, `${label}[${index}]`))
      break
    case 'integer':
      if (!Number.isSafeInteger(value) || value < (minimumBySchema.get(schema) ?? 0)) {
        throw new Error(`${label} must be an integer in the supported range.`)
      }
      break
    case 'boolean':
      if (typeof value !== 'boolean') throw new Error(`${label} must be a boolean.`)
      break
    case 'string':
      if (typeof value !== 'string' || value.trim() === '') throw new Error(`${label} must be non-empty text.`)
      if (schema.enum && !schema.enum.includes(value)) throw new Error(`${label} must be one of ${schema.enum.join(', ')}.`)
      break
  }
}

function absolutePath(value, label) {
  if (typeof value !== 'string' || value.includes('\0') || !isAbsolute(value)) {
    throw new Error(`${label} must be a fully qualified local path.`)
  }
  const fullyQualifiedWindows = /^(?:[A-Za-z]:[\\/]|[\\/]{2}[^\\/]+[\\/][^\\/]+)/u
  const windows = process.platform === 'win32'
  const devicePath = windows && /^[\\/]{2}[?.][\\/]/u.test(value)
  const alternateStream = windows && value.slice(/^[A-Za-z]:/u.test(value) ? 2 : 0).includes(':')
  if ((windows && !fullyQualifiedWindows.test(value)) || devicePath || alternateStream) {
    throw new Error(`${label} must be a fully qualified local path.`)
  }
  return value
}

function getDefaultDataDirectory() {
  if (process.platform === 'win32') {
    return process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
  }
  if (process.platform === 'darwin') return join(homedir(), 'Library', 'Application Support')
  return process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share')
}

async function resolveOutputPath(file, policy) {
  if (extname(file).toLowerCase() !== '.html') throw new Error('output_path must end with .html.')
  const directory = await realpath(dirname(file))
  if (policy.mode === 'workspace-write') {
    const roots = []
    const workspace = await realpath(policy.workspaceRoot).catch(() => undefined)
    if (workspace !== undefined) roots.push(workspace)
    for (const root of policy.additionalWritableRoots ?? []) {
      const metadata = await lstat(root).catch(() => undefined)
      if (!metadata?.isDirectory()) continue
      const base = await realpath(root).catch(() => undefined)
      if (base !== undefined) roots.push(base)
    }
    let withinWritableRoot = false
    for (const base of roots) {
      const fromRoot = relative(base, directory)
      if (!isAbsolute(fromRoot) && fromRoot !== '..' && !fromRoot.startsWith(`..${sep}`)) {
        withinWritableRoot = true
        break
      }
    }
    if (!withinWritableRoot) throw new Error('Wiki HTML export must stay within a Harness writable root.')
  }
  return join(directory, basename(file))
}

function writes(action, args) {
  return Boolean(tools[action].mutates || args.output_path ||
    (action === 'alias' && args.operation !== 'list') ||
    (action === 'disagreement' && args.operation === 'save'))
}

async function executeWiki(action, args, run, llm, exec, extractionRoute) {
  if (action === 'alias' || action === 'disagreement') {
    const { operation, ...fields } = args
    const prefix = action === 'alias' && operation === 'list' ? 'list_aliases' :
      action === 'disagreement' && operation === 'list' ? 'list_disagreements' : operation + '_' + action
    return run(prefix, fields)
  }
  if (action === 'review') return run(action, { ...args, reviewer: 'model' })
  if (action === 'analyze') {
    if ((args.limit ?? 16) > 40) throw new Error('analyze.limit must be at most 40.')
    return analyzeProblem(run, llm, exec.agent, exec.signal, { limit: 16, ...args })
  }
  const process = async (sourceId, budget, withAnalysis) => {
    let revision, state
    const trackedRun = async (operation, fields) => {
      const result = await run(operation, fields)
      if (operation === 'progress') revision ??= result.digest
      return result
    }
    try {
      state = await processSource(trackedRun, llm, exec.agent, exec.signal, sourceId, budget, extractionRoute)
    } catch (error) {
      exec.signal.throwIfAborted()
      if (revision) await run('batch_failure', { source_id: sourceId, digest: revision, reason: error.message })
      throw error
    }
    if (state.published_now && withAnalysis) {
      try {
        state.comparison = await analyzePaper(run, llm, exec.agent, exec.signal, state)
      } catch (error) {
        exec.signal.throwIfAborted()
        state.comparison_error = error.message
      }
    }
    return state
  }
  if (action === 'process') {
    const budget = args.max_chunks ?? 3
    if (budget > 8) throw new Error('max_chunks must be at most 8.')
    return process(args.source_id, budget, args.analyze_on_publish !== false)
  }
  if (action !== 'import' && action !== 'sync') return run(action, args)
  const { extract = true, analyze_on_publish = true, ...input } = args
  if (input.register_all && args.extract === true) throw new Error('register_all only registers sources. Use the Tasks panel to extract them.')
  const result = await run(action, input)
  if (!extract || input.register_all) return result
  let budget = 3
  for (const item of (action === 'import' ? [result] : result.items)) {
    if (!item.needs_extraction || budget < 1) continue
    try {
      const state = await process(item.source_id, budget, analyze_on_publish)
      item.processing = state
      item.status = state.status
      item.needs_extraction = state.status !== 'ready'
      budget -= Math.max(1, state.chunks_processed)
    } catch (error) {
      exec.signal.throwIfAborted()
      item.processing_error = error.message
      // The snapshot and previously accepted passages are already durable.
      break
    }
  }
  return result
}

export function apply(ctx, config = {}) {
  const defaultLibrary = join(getDefaultDataDirectory(), 'DeepSeekHarness', 'research-wiki', 'library.sqlite3')
  const db = absolutePath(config.libraryPath ?? process.env.DSH_RESEARCH_WIKI_DB ?? defaultLibrary, 'libraryPath')
  const python = config.python ?? process.env.DSH_RESEARCH_WIKI_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3')
  if (typeof python !== 'string' || python.trim() === '' || python.includes('\0')) {
    throw new Error('python must be a Python executable name or an absolute path.')
  }
  if (/[\\/]/u.test(python)) absolutePath(python, 'python')

  const runtime = createWorkerRuntime({ python, db })
  const extractionRoute = config.extractionModel
  if (extractionRoute !== undefined) validate(extractionRoute,
    object({ provider: text('Provider'), model: text('Model') }, ['provider', 'model']), 'extractionModel')
  const jobs = createJobs(runtime, extractionRoute)
  ctx.on?.('dispose', () => { jobs.pause(); runtime.dispose() })
  ctx.inject(['connection'], web => installBrowserReader(web, runtime, jobs))
  ctx.inject(['connection', 'agents', 'sandboxPolicy', 'llm'], scope => installControls(scope, jobs, runtime))
  ctx.inject(toolServices, scope => installTools(scope, runtime, jobs, extractionRoute, config.manualTools === true))
}

function installTools(ctx, runtime, jobs, extractionRoute, manualTools) {
  for (const [action, tool] of Object.entries(tools)) {
    if (!manualTools && ['checkpoint', 'finalize', 'commit'].includes(action)) continue
    const toolName = `research_wiki_${action}`
    ctx.tools.register({
      name: toolName,
      description: tool.description,
      parameters: tool.args,
      output: {
        schema: {},
        render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
      },
      timeoutMs: tool.timeoutMs ?? (action === 'import' ? 600_000 : 120_000),
      isConcurrencySafe: args => action === 'discover' ? args?.build === false : !writes(action, args ?? {}),
      async execute(input, exec) {
        validate(input, tool.args, toolName)
        const args = { ...input }
        if (action === 'import' && Boolean(args.path) === Boolean(args.content)) {
          throw new Error('Provide exactly one of path and content.')
        }
        if (action === 'import' && args.content && args.source_id === undefined) {
          throw new Error('Inline content requires a stable source_id.')
        }
        for (const key of ['path', 'directory', 'output_path']) {
          if (args[key] !== undefined) absolutePath(args[key], key)
        }
        const policy = ctx.sandboxPolicy.resolve({ session: exec.agent.session })
        if (action === 'discover' && policy.mode === 'read-only') args.build = false
        if (writes(action, args) && policy.mode === 'read-only') {
          throw new Error('This wiki operation writes data and requires a writable Harness session.')
        }
        if (action === 'scan_disagreements') {
          return jobs.start('scan', () => {
            const policy = ctx.sandboxPolicy.resolve({ session: exec.agent.session })
            if (!['workspace-write', 'danger-full-access'].includes(policy.mode)) {
              throw new Error('当前会话只读，无法扫描论文分歧。')
            }
            return { agent: exec.agent, llm: ctx.llm }
          })
        }
        if (args.output_path) args.output_path = await resolveOutputPath(args.output_path, policy)
        if (action === 'remove') {
          const outcome = await ctx.approval.request({
            agent: exec.agent,
            toolName,
            callId: exec.callId,
            reason: `Remove ${JSON.stringify(args.source_id)} and its extracted entries from the research wiki.`,
            signal: exec.signal,
          })
          if (outcome !== 'allowed-once') throw new Error(`Wiki removal did not receive approval (${outcome}).`)
        }
        const run = (operation, fields) => runtime.run(operation, fields, exec.signal)
        const result = await executeWiki(action, args, run, ctx.llm, exec, extractionRoute)
        if (action === 'read' && !manualTools) delete result.receipt
        return result
      },
    })
  }
}
