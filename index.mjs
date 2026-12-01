import { createMnemonBridge } from './mnemon-bridge.mjs'
import { defaultPython, createWorkerRuntime } from './runtime-worker.mjs'
import { randomUUID } from 'node:crypto'
import { lstat, realpath, open, link, unlink } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, dirname, extname, isAbsolute, join, relative, sep } from 'node:path'
import { processSource, analyzePaper, analyzeProblem } from './processor.mjs'
import { createJobs } from './jobs.mjs'
import { createZoteroLauncher } from './zotero-link.mjs'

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
const graphArgs = { query, limit, overview: flag('Return the compact overview of published sources and evidence links.') }
const kind = { type: 'string', enum: ['paper', 'chat', 'note', 'trajectory', 'exemplar'] }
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
      expected_digest: text('For an inline update, require the current source digest to match the version you read.'),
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
      ...graphArgs,
      output_path: text('Optional absolute path to a new .html file. Parent directory must exist.'),
    }),
  },
  graph_hierarchy: {
    description: 'Browse domains, communities and ungrouped graph nodes.',
    args: object({ limit, offset }),
  },
  graph_neighbors: {
    description: 'Expand the one- or two-hop neighborhood of a stable node or wiki page.',
    args: object({ node_id: text('Stable graph node ID.'), node_type: choice('source','problem','method','gap','claim'),
      name: text('Source ID or concept label.'), depth: integer('One or two hops.'), limit, offset }),
  },
  graph_edge_evidence: {
    description: 'Read exact, revision-pinned evidence supporting a graph relation.',
    args: object({ edge_id: text('Stable relation ID from a graph view.'), limit, offset }, ['edge_id']),
  },
  remove: {
    description: 'Remove a wiki source and its extracted entries when the user requests it. The original file remains on disk. Harness asks the user for one-time approval before deletion.',
    args: object({ source_id: sourceId, expected_digest: digest }, ['source_id']),
    mutates: true,
  },
  status: {
    description: 'Inspect the local wiki library and list sources, including pending extractions. Use pagination to inspect additional sources.',
    args: object({ offset, limit, kind,
      state: choice('ready', 'pending', 'pending_update', 'needs_review'), sort: choice('recent', 'title', 'evidence') }),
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

const legacyActions = new Set(Object.keys(tools))
const strings = { type: 'array', items: text('Text') }
const evidenceRef = object({ source_id: sourceId, digest, ordinal, start: offset, end: offset }, ['source_id', 'digest'])
const calculation = object({
  baseline: { type:'number' }, value: { type:'number' }, reported: { type:'number' },
  mode: choice('difference','percentage_points','relative_percent'), direction: choice('higher','lower'), scale: choice('fraction','percent'),
}, ['baseline','value','reported','mode'])
const comparator = object({ ...evidenceRef.properties, role: choice('closest_comparator','mechanism_inspiration','counterexample') }, ['role','source_id','digest'])
const array = items => ({ type: 'array', items })
const freeObject = { type: 'object', properties: {}, additionalProperties: true, required: [] }
const id = text('Stable identifier')
const note = text('User-supplied text')
const inputs = (description, properties = {}, required = [], mutates = false) =>
  ({ description, args: object(properties, required), mutates })
Object.assign(tools, {
  discussion_notes: inputs('List discussion takeaways linked to a selected paper. Read a returned note to include it in the conversation.',
    { paper_id: sourceId, limit, offset }, ['paper_id']),
  paper_lineage: inputs('Read the paper-only local citation backbone, or focus on a paper or research project.',
    { query, source_id: sourceId, project_id: text('Research project ID.'), limit }),
  paper_relations: inputs('Read direct upstream citations, downstream papers, and recorded comparisons for one paper.',
    { source_id: sourceId, limit, offset }, ['source_id']),
  paper_matrix: inputs('Browse papers by readable theme, benchmark, and reported condition; entries link to their original evidence.',
    { query, theme: text('Theme returned by the survey matrix.'), benchmark: text('Benchmark returned by the survey matrix.'),
      condition: text('Reported experimental condition to match.'), project_id: text('Research project ID.'), limit, offset }),
  discussion_save: inputs('Save only the takeaways the user explicitly selected from their discussion of one paper. Separate verified paper evidence, discussion judgments, and open questions. Read the paper for its current digest. To edit a linked note, pass its source_id and expected_digest.',
    { paper_id: sourceId, paper_digest: digest, content: text('Only the selected takeaways, at most 6000 characters. Keep failed execution logs outside the library.'), source_id: sourceId, expected_digest: digest },
    ['paper_id', 'paper_digest', 'content'], true),
  hybrid_search: inputs('Search sources, evidence and cards locally. Reports active retrieval channels.', { query, limit }, ['query']),
  sections: inputs('Read a revision’s section tree and page offsets.', { source_id: sourceId, digest }, ['source_id']),
  paths: inputs('Trace evidence paths from matching graph nodes.', { query, limit }, ['query']),
  communities: inputs('Browse concept communities, or page through the selected group’s members.', { label_type: labelType, community: note, limit, offset }),
  ontology_suggest: inputs('Find candidate canonical terms for a label.', { label_type: labelType, label: note, limit }, ['label_type','label']),
  ontology_rebuild: inputs('Group related terms for review.', { label_type: labelType, limit }, [], true),
  ontology_align: inputs('Record a reviewed term relationship.', { label_type: labelType, label: note, canonical: note,
    decision: choice('auto', 'equivalent', 'subtopic_of', 'distinct') }, ['label_type','label'], true),
  compile_wiki: inputs('Compile local linked Markdown pages beside the library.', {}, [], true),
  wiki_lint: inputs('Check evidence links and missing pages.', { limit }),
  experience_list: inputs('List or search experience cards.', { query, limit }),
  experience_resolve: inputs('Open the summary, procedure or original evidence for a card.',
    { uri: text('wiki://skill/… or wiki://lesson/…'), level: choice('L0','L1','L2') }, ['uri']),
  experience_distill: inputs('Derive an experience card from a selected local record.',
    { source_id: sourceId, digest, start: offset, end: offset, title: note, trigger: note, steps: strings,
      outcome: choice('success','failure'), supersedes: id }, ['source_id'], true),
  experience_feedback: inputs('Record an observed outcome with its original source offsets.',
    { exp_id: id, event_id: id, outcome: choice('success','failure'), source_id: sourceId, digest, start: offset, end: offset },
    ['exp_id','event_id','outcome','source_id','digest','start','end'], true),
  ccfa_sync: inputs('Export the project status, or import provided YAML and task state.', { project_id: id, ccfa_yaml: note, task_state: note, revision: note }, ['project_id']),
  ccfa_project: inputs('List projects, or save a project and its public search terms.', { project_id: id, title: note,
    public_terms: strings, private_terms: strings, yaml_text: note, revision: note }),
  ccfa_claim: inputs('List project claims, or record a claim and its evidence.',
    { project_id: id, claim_id: id, text: note, state: choice('proposed','executed','verified'), section_target: note, refs: array(evidenceRef) }, ['project_id']),
  ccfa_audit: inputs('Check a draft’s citation keys, evidence and explicitly specified calculations.',
    { text: note, bibtex: note, results: note, citations: freeObject, calculations: array(calculation) }, ['text']),
  ccfa_exemplar: inputs('List writing exemplars or derive one from a source.', { source_id: sourceId, digest, venue: note, story_pattern: note, moves: array(object({ move: note, start: offset, end: offset }, ['move','start','end'])), reusable_techniques: note, do_not_copy_boundary: note, query, limit }),
  ccfa_novelty: inputs('Prepare public-safe search terms and inspect local comparators.',
    { project_id: id, query, comparators: array(comparator) }, ['project_id']),
  ccfa_monitor: inputs('Compare explicit comparator evidence against a stored snapshot.',
    { project_id: id, query, comparators: array(comparator) }, ['project_id']),
  ccfa_gap: inputs('Collect grounded gaps, disagreements and baseline conditions.', { problem: note }, ['problem']),
  ccfa_packet: inputs('Collect project claims and evidence into a writing packet. Optionally export to a new JSON file.',
    { project_id: id, problem: note, output_path: text('Absolute path to a new JSON file.') }, ['project_id']),
  job_status: inputs('Review batch job status.'),
  job_start: inputs('Run or resume a local library task.', { operation: choice('index','extract','retry','scan') }, ['operation'], true),
  job_pause: inputs('Pause the current batch at a checkpoint.', {}, [], true),
})

const groups = {
  wiki_query: ['hybrid_search','search','discover','read','sections','progress','status','page','discussion_notes','paper_lineage','paper_relations','paper_matrix','graph','graph_hierarchy','graph_neighbors','graph_edge_evidence','paths','communities','compare','disagreement','ontology_suggest','experience_list','experience_resolve'],
  wiki_ingest: ['import','discussion_save','sync','process','experience_distill','checkpoint','finalize','commit'],
  wiki_curate: ['review','alias','analyze','ontology_align','ontology_rebuild','compile_wiki','wiki_lint','experience_feedback','remove'],
  wiki_ccfa: ['ccfa_project','ccfa_sync','ccfa_claim','ccfa_audit','ccfa_exemplar','ccfa_novelty','ccfa_monitor','ccfa_gap','ccfa_packet'],
  wiki_jobs: ['job_status','job_start','job_pause','scan_disagreements'],
}

const browserViews = new Map([
  ...['graph_hierarchy', 'graph_neighbors', 'graph_edge_evidence', 'hybrid_search', 'paths', 'communities', 'sections', 'discussion_notes', 'paper_lineage', 'paper_relations', 'paper_matrix', 'wiki_lint', 'experience_list', 'experience_resolve'].map(k => [k, tools[k].args]),
  ['ccfa_project', object({})], ['ccfa_claim', object({ project_id: id }, ['project_id'])],
  ['ccfa_exemplar', object({ query, limit })],
  ['status', tools.status.args], ['page', tools.page.args], ['progress', tools.progress.args],
  ['discover', tools.discover.args], ['read', tools.read.args],
  ['search', object({ ...tools.search.args.properties, include_titles: flag('Include exact paper title matches.') }, ['query'])],
  ['compare', tools.compare.args], ['graph', object(graphArgs)],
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

function installZoteroLink(ctx, runtime) {
  const openZotero = createZoteroLauncher(runtime)
  // Like the browse routes, this exact /api route is authenticated and owner-only.
  ctx.connection.fetch.register({
    path: '/api/research-wiki/open-zotero', methods: ['POST'], requestBody: 'buffered',
    async fetch(request) {
      const message = await request.json().catch(() => null)
      if (message?.type !== 'client-request' || message.method !== 'research-wiki/open-zotero' ||
          typeof message.rpcId !== 'string') return new Response('Invalid request', { status: 400 })
      let result
      try {
        result = { ok: true, value: await openZotero(message.payload, request.signal) }
      } catch (error) {
        result = { ok: false, error: { code: 'wiki/open-zotero', message: error.message } }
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
        if (schema.additionalProperties && !Object.hasOwn(schema.properties, key)) continue
        if (!Object.hasOwn(schema.properties, key)) throw new Error(`${label}.${key} is not supported.`)
        validate(child, schema.properties[key], `${label}.${key}`)
      }
      break
    case 'array':
      if (!Array.isArray(value)) throw new Error(`${label} must be an array.`)
      value.forEach((item, index) => validate(item, schema.items, `${label}[${index}]`))
      break
    case 'number':
      if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(label + ' must be a finite number.')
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

async function resolveOutputPath(file, policy, extension) {
  if (extname(file).toLowerCase() !== extension) throw new Error('output_path must end with ' + extension)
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
    if (!withinWritableRoot) throw new Error('Wiki export must stay within a Harness writable root.')
  }
  return join(directory, basename(file))
}

function writes(action, args) {
  return Boolean((action === 'ccfa_project' && ['title','public_terms','private_terms','yaml_text'].some(k => Object.hasOwn(args,k))) ||
    (action === 'ccfa_sync' && (args.ccfa_yaml || args.task_state)) || (action === 'ccfa_claim' && args.text) || (action === 'ccfa_exemplar' && args.source_id) ||
    (action === 'ccfa_monitor' && Object.hasOwn(args, 'comparators')) || tools[action].mutates || args.output_path ||
    (action === 'alias' && args.operation !== 'list') ||
    (action === 'disagreement' && args.operation === 'save'))
}

async function executeWiki(action, args, run, llm, exec, extractionRoute, auditRoute) {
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
      state = await processSource(trackedRun, llm, exec.agent, exec.signal, sourceId, budget, extractionRoute, auditRoute)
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
  const python = config.python ?? process.env.DSH_RESEARCH_WIKI_PYTHON ?? defaultPython()
  if (typeof python !== 'string' || python.trim() === '' || python.includes('\0')) {
    throw new Error('python must be a Python executable name or an absolute path.')
  }
  if (/[\\/]/u.test(python)) absolutePath(python, 'python')

  const runtime = createWorkerRuntime({ python, db })
  const extractionRoute = config.extractionModel
  if (extractionRoute !== undefined) validate(extractionRoute,
    object({ provider: text('Provider'), model: text('Model') }, ['provider', 'model']), 'extractionModel')
  const auditRoute = config.auditModel
  if (auditRoute !== undefined) validate(auditRoute,
    object({ provider: text('Provider'), model: text('Model') }, ['provider', 'model']), 'auditModel')
  const jobs = createJobs(runtime, extractionRoute, auditRoute)
  ctx.on?.('dispose', () => { jobs.pause(); return runtime.dispose() })
  if (config.mnemonBridge !== false) ctx.inject(['mnemonMemory'], scope =>
    createMnemonBridge(scope, (action, args) => runtime.run(action, args)))
  ctx.inject(['connection'], web => {
    installBrowserReader(web, runtime, jobs)
    installZoteroLink(web, runtime)
  })
  ctx.inject(['connection', 'agents', 'sandboxPolicy', 'llm'], scope => installControls(scope, jobs, runtime))
  ctx.inject(toolServices, scope => installTools(scope, runtime, jobs, extractionRoute, auditRoute, config))
}

function installTools(ctx, runtime, jobs, extractionRoute, auditRoute, config) {
  const manualTools = config.manualTools === true
  const enabled = action => manualTools || !['checkpoint', 'finalize', 'commit'].includes(action)
  const output = { schema: {}, render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }] }
  const safe = (action, args) => action === 'discover' ? args?.build === false : !writes(action, args ?? {})
  for (const [name, actions] of Object.entries(groups)) {
    const allowed = actions.filter(enabled)
    ctx.tools.register({
      name, parameters: object({ action: choice('help', ...allowed), args: freeObject }, ['action']),
      description: 'Local research wiki. Call action="help" to see operations and their argument schemas. Actions: ' + allowed.join(', '),
      output, timeoutMs: 600_000,
      isConcurrencySafe: input => input?.action === 'help' || (allowed.includes(input?.action) && safe(input.action, input.args)),
      execute(input, exec) {
        if (input?.action === 'help') return Object.fromEntries(allowed.map(k => [k, { description: tools[k].description, args: tools[k].args }]))
        if (!allowed.includes(input?.action)) throw new Error('Unknown operation for ' + name)
        return execute(input.action, input.args ?? {}, exec, name)
      },
    })
  }
  if (config.legacyTools === true) for (const [action, tool] of Object.entries(tools)) {
    if (!enabled(action) || !legacyActions.has(action)) continue
    const name = 'research_wiki_' + action
    ctx.tools.register({ name, description: tool.description, parameters: tool.args, output,
      timeoutMs: tool.timeoutMs ?? (action === 'import' ? 600_000 : 120_000),
      isConcurrencySafe: args => safe(action, args), execute: (args, exec) => execute(action, args, exec, name) })
  }

  async function execute(action, input, exec, toolName) {
    validate(input, tools[action].args, toolName + '.' + action)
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
    const writable = ['workspace-write', 'danger-full-access'].includes(policy.mode)
    if (action === 'discover' && !writable) args.build = false
    if (writes(action, args) && !writable) {
      throw new Error('This wiki operation writes data and requires a writable Harness session.')
    }
    if (action === 'job_status') return jobs.overview(exec.signal)
    if (action === 'job_pause') return jobs.pause()
    if (action === 'scan_disagreements' || action === 'job_start') {
      return jobs.start(action === 'job_start' ? args.operation : 'scan', () => {
        const policy = ctx.sandboxPolicy.resolve({ session: exec.agent.session })
        if (!['workspace-write', 'danger-full-access'].includes(policy.mode)) {
          throw new Error('当前会话只读，无法扫描论文分歧。')
        }
        return { agent: exec.agent, llm: ctx.llm }
      })
    }
    if (args.output_path) args.output_path = await resolveOutputPath(args.output_path, policy, action === 'ccfa_packet' ? '.json' : '.html')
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
    if (action === 'ccfa_packet' && args.output_path) {
      const target = args.output_path
      delete args.output_path
      const packet = await run(action, args)
      const temporary = join(dirname(target), '.research-wiki-' + randomUUID() + '.tmp')
      const file = await open(temporary, 'wx', 0o600)
      try {
        try { await file.writeFile(JSON.stringify(packet, null, 2) + '\n') } finally { await file.close() }
        exec.signal.throwIfAborted()
        await link(temporary, target)
      } finally { await unlink(temporary) }
      return { output_path: target }
    }
    const result = await executeWiki(action, args, run, ctx.llm, exec, extractionRoute, auditRoute)
    if (action === 'read' && !manualTools) delete result.receipt
    return result
  }
}
