import { basename, dirname, extname, isAbsolute, join, relative, sep, win32 } from 'node:path'
import { realpath, stat } from 'node:fs/promises'

const text = (maxLength = 8000) => ({ type: 'string', minLength: 1, maxLength })
const choice = (...values) => ({ type: 'string', enum: values })
const integer = (minimum, maximum = Number.MAX_SAFE_INTEGER) => ({ type: 'integer', minimum, maximum })
const list = (items, maxItems) => ({ type: 'array', items, maxItems })
const object = (properties, required = []) => ({ type: 'object', properties, required, additionalProperties: false })
const bool = { type: 'boolean' }
const number = { type: 'number' }
const id = text(2000)
const digest = { ...text(64), pattern: '^[0-9a-f]{64}$' }
const offset = integer(0)
const limit = integer(1, 100)
const query = text(2000)
const kind = choice('paper', 'note', 'chat', 'trajectory', 'exemplar')
const label_type = choice('problem', 'method')
const location = { source_id: id, digest, start: offset, end: offset }
const reference = object({ ...location, ordinal: offset, receipt: digest }, ['source_id', 'digest'])
const outcome = choice('success', 'failure')
const entry = object({
  problem: text(), method: text(), gap: text(), claim: text(), condition: text(), interpretation: text(),
  evidence: text(120000), evidence_start: offset, evidence_page: integer(1),
}, ['evidence'])
const numericCheck = object({
  baseline: number, value: number, reported: number, mode: choice('difference', 'percentage_points', 'relative_percent'),
  direction: choice('higher', 'lower'), scale: choice('percent', 'fraction'),
}, ['baseline', 'value', 'reported', 'mode'])
const op = (description, properties = {}, required = []) => ({ description, schema: object(properties, required) })
const project = { project_id: id }
const rows = { limit, offset }
const revision = { source_id: id, digest }
const scanCondition = object({
  assessment: choice('match', 'different', 'unknown', 'not_applicable'),
  detail: text(1900),
}, ['assessment', 'detail'])
const scanConditions = ['dataset_or_task', 'metric', 'baseline', 'budget']
const scanDirection = choice('positive', 'negative', 'neutral', 'unclear')
const scanFinding = object({
  title: text(400),
  status: choice('candidate', 'different_conditions', 'comparable_opposite', 'insufficient_evidence'),
  left_direction: scanDirection,
  right_direction: scanDirection,
  conditions: object(Object.fromEntries(scanConditions.map(key => [key, scanCondition])), scanConditions),
}, ['title', 'status', 'left_direction', 'right_direction', 'conditions'])
const scanReview = object({
  pair: integer(0, 11),
  reason: text(9500),
  finding: scanFinding,
}, ['pair', 'reason'])
const descriptions = {
  wiki_query: 'Read the local research library, original evidence, projects and task progress. Use help for the arguments to an action.',
  wiki_ingest: 'Save selected sources or discussion takeaways linked to a paper. For source extraction, read and checkpoint every passage before finalizing.',
  wiki_curate: 'Create a grounded experience card or record evidence of a separate reuse.',
  wiki_ccfa: 'Write research projects, claims and writing exemplars. Read existing records and audit a draft with wiki_query.',
  wiki_index: 'Build one bounded batch of the local search index. Inspect coverage using wiki_query.index_status.',
  wiki_jobs: 'Continue a user-requested cross-paper disagreement scan in this conversation. Read and evaluate the grounded evidence for each candidate pair before committing that paper. Progress is shared with DSH.',
  wiki_remove: 'Delete one selected source and its dependent wiki records from the shared library. First read the current source digest. Original files remain on disk.',
}
const actions = {
  wiki_query: {
    status: op('List documents and extraction counts with optional kind, state and sort.', {
      ...rows, kind, state: choice('ready','pending','pending_update','needs_review'), sort: choice('recent','title','evidence'),
    }),
    job_status: op('Read shared extraction, indexing and disagreement scan progress. Live task state belongs to the host running it.'),
    extraction_targets: op('List pending sources for manual extraction. Set retry=true to select saved failures instead.', {
      retry: bool, limit: integer(1, 16),
    }),
    search: op('Keyword search. include_raw matches exact text and include_titles matches current titles, including pending sources.', { query, limit, include_raw: bool, include_titles: bool }, ['query']),
    hybrid_search: op('Rank sources, evidence and experience cards with available local models and graph signals.', { query, limit: integer(1,50), source_id: id, rerank: bool }, ['query']),
    discover: op('Find imported papers. Uses the existing index and keyword fallback.', { query, limit: integer(1,50) }, ['query']),
    read: op('Read a versioned passage. For extraction, copy offset, end_offset and receipt from this result.', { ...revision, offset, limit: integer(1,120000), natural: bool }, ['source_id']),
    progress: op('Inspect a source and its first uncovered character offset.', { source_id: id, ...rows, include_entries: bool }, ['source_id']),
    sections: op('Read the document outline and bibliography.', revision, ['source_id']),
    page: op('Open an evidence-backed page.', { page_type: choice('source','problem','method','gap','claim'), name: id, ...rows, include_entries: bool }, ['page_type','name']),
    discussion_notes: op('List notes linked to one selected paper. Read a returned note to include it in the conversation.', { paper_id: id, ...rows }, ['paper_id']),
    paper_lineage: op('Read the local paper-only citation backbone or focus on a paper or project.', {
      query, source_id: id, project_id: id, limit: integer(1, 40),
    }),
    paper_relations: op('Read upstream citations, downstream papers and comparisons for one paper.',
      { source_id: id, limit: integer(1, 50), offset }, ['source_id']),
    paper_matrix: op('Browse papers by theme, benchmark and reported condition with links to original evidence.', {
      query, theme: id, benchmark: id, condition: query, project_id: id, ...rows,
    }),
    graph: op('Return evidence graph nodes and edges. Set overview=true for a compact index of published sources and their evidence links.', { query, limit, overview: bool }),
    graph_hierarchy: op('Browse domains, communities and ungrouped graph nodes.', rows),
    graph_neighbors: op('Expand the one- or two-hop neighborhood of a stable node or wiki page.', {
      node_id: text(4096), node_type: choice('source','problem','method','gap','claim'), name: id, depth: integer(1, 2), ...rows,
    }),
    graph_edge_evidence: op('Read exact, revision-pinned evidence supporting a graph relation.', {
      edge_id: text(69), limit: integer(1, 30), offset,
    }, ['edge_id']),
    paths: op('Find paths from a research question to its evidence.', { query, limit }, ['query']),
    communities: op('List communities or members of a community.', { label_type, community: id, ...rows }),
    compare: op('Compare findings and conditions for a research problem.', { problem: query, method: query, limit, papers_only: bool }, ['problem']),
    list_disagreements: op('List recorded disagreements.', { query, ...rows }),
    read_disagreement: op('Inspect a recorded disagreement and evidence.', { disagreement_id: id }, ['disagreement_id']),
    ontology_suggest: op('Find canonical term candidates.', { label_type, label: query, limit }, ['label_type','label']),
    experience_list: op('Find locally recorded skills and lessons.', { query, limit }),
    experience_resolve: op('Read a card title, procedure or original receipt.', { uri: id, level: choice('L0','L1','L2') }, ['uri']),
    ccfa_project: op('List projects, or open one project.', project),
    ccfa_claim: op('List a project’s claims and their evidence states.', project, ['project_id']),
    ccfa_exemplar: op('Search writing exemplars.', { venue: id, query, limit }),
    ccfa_audit: op('Check selected manuscript text, citations and reported calculations.', {
      text: text(2_000_000), bibtex: text(2_000_000), results: text(2_000_000), calculations: list(numericCheck, 1000),
      citations: {type: 'object', additionalProperties: id},
    }, ['text']),
    ccfa_gap: op('Retrieve evidence-backed gaps and comparison conditions.', { problem: query }, ['problem']),
    ccfa_packet: op('Return the writing packet as JSON in this conversation.', { ...project, problem: query }, ['project_id']),
    ccfa_novelty: op('Inspect public search terms and local comparators.', { ...project, query }, ['project_id']),
    index_status: op('Read current index coverage without loading an encoder.'),
    import_scopes: op('List IDs and names of locally configured document import folders.'),
  },
  wiki_ingest: {
    discussion_save: op('Save only the takeaways the user explicitly selected from their discussion of one paper, up to 6000 characters. Separate verified paper evidence, discussion judgments, and open questions. Read the paper to get its current digest. An edit requires the note source_id and expected_digest.', {
      paper_id: id, paper_digest: digest, content: text(12000), source_id: id, expected_digest: digest,
    }, ['paper_id','paper_digest','content']),
    import: op('Register selected inline text under a stable ID. Changing its content, title or kind requires expected_digest from wiki_query.read. An identical retry succeeds.', { source_id: id, expected_digest: digest, title: text(), kind, content: text(2_000_000) }, ['source_id','content']),
    import_file: op('Import a selected PDF, Markdown or TXT under a configured root. scope is a 1-based ID from wiki_query.import_scopes.', { scope: integer(1), relative_path: text(4096), source_id: id, title: text(), kind, verify: bool }, ['scope','relative_path']),
    checkpoint: op('Save one current read range. Copy end_offset into end. Each finding needs an exact quote and a claim, gap, problem or method. Give no_findings_reason when entries is empty.', {
      ...revision, offset, end: offset, receipt: digest, summary: text(120000), entries: list(entry,100), no_findings_reason: text(),
    }, ['source_id','digest','offset','end','receipt','summary','entries']),
    finalize: op('Publish the revision only after every passage is covered. The store assembles the saved checkpoints.', revision, ['source_id','digest']),
  },
  wiki_curate: {
    experience_distill: op('Derive an experience card from a selected recorded execution.', {
      ...location, title: text(200), trigger: text(500), steps: list(text(),12), outcome,
    }, ['source_id']),
    experience_feedback: op('Record success or failure with an independent observed execution span and a stable event ID.', {
      ...location, exp_id: id, event_id: id, outcome,
    }, ['exp_id','event_id','outcome','source_id','digest','start','end']),
  },
  wiki_ccfa: {
    ccfa_project: op('Create or update a project with its title and optional public/private search terms.', {
      ...project, title: text(300), public_terms: list(text(2000),64), private_terms: list(text(2000),64), revision: id,
    }, ['project_id','title']),
    ccfa_claim: op('Save a project claim. A verified claim needs an exact current quote or independently supported evidence.', {
      ...project, claim_id: id, text: text(8000), state: choice('proposed','executed','verified'),
      section_target: text(300), refs: list(reference,32), revision: id,
    }, ['project_id','text']),
    ccfa_exemplar: op('Create or update a writing exemplar anchored to a source.', {
      ...revision, venue: id, story_pattern: text(), moves: list(object({move: text(), start: offset, end: offset}, ['move','start','end']),32),
      reusable_techniques: text(), do_not_copy_boundary: text(),
    }, ['source_id']),
  },
  wiki_index: { build: op('Build the next bounded batch, then return the committed coverage and any model setup detail.') },
  wiki_jobs: {
    scan_next: op('Read the exact evidence and permitted pair indexes for the next unscanned published paper. A null source means no work remains.'),
    scan_commit: op('Save a reviewed paper from scan_next. Give a reason for every pair, and add a finding to at most three pairs. Omit finding if the pair should be discarded. Paste the revision and receipt unchanged. An empty review list is only valid if the returned shortlist is empty.', {
      ...revision, receipt: digest, reviews: list(scanReview, 12),
    }, ['source_id', 'digest', 'receipt', 'reviews']),
  },
  wiki_remove: { source: op('Remove this source only if its current content digest matches the revision you read.', revision, ['source_id','digest']) },
}
const help = op('Describe available actions, or get one argument schema.', { action: id })

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value) &&
    (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null)
}

function validate(value, schema, path) {
  const fail = reason => { throw new Error(path + ' ' + reason) }
  if (schema.type === 'object') {
    if (!isObject(value)) fail('must be an object')
    for (const key of schema.required ?? []) {
      if (!Object.hasOwn(value,key)) fail('requires ' + key)
    }
    for (const [key,child] of Object.entries(value)) {
      const rule = Object.hasOwn(schema.properties ?? {},key) ? schema.properties[key] : schema.additionalProperties
      if (!rule || ['__proto__','prototype','constructor'].includes(key)) fail('does not accept ' + key)
      validate(child,rule,path + '.' + key)
    }
  } else if (schema.type === 'array') {
    if (!Array.isArray(value) || value.length > schema.maxItems) fail('must be a list of at most ' + schema.maxItems + ' items')
    value.forEach((item,i) => validate(item,schema.items,path+'['+i+']'))
  } else if (schema.type === 'string') {
    if (typeof value !== 'string' || !value.trim() || value.includes('\0')) fail('must be non-empty text')
    if (schema.maxLength && value.length > schema.maxLength) fail('is too long')
    if (schema.enum && !schema.enum.includes(value)) fail('does not accept this value')
    if (schema.pattern && !new RegExp(schema.pattern).test(value)) fail('has an invalid format')
  } else if (schema.type === 'integer') {
    if (!Number.isSafeInteger(value) || value < schema.minimum || value > schema.maximum) fail('is outside the allowed integer range')
  } else if (schema.type === 'number') {
    if (!Number.isFinite(value)) fail('must be a finite number')
  } else if (schema.type === 'boolean' && typeof value !== 'boolean') fail('must be a boolean')
}

function parameterSchema(group) {
  // Advertise the available fields even to clients that omit unconstrained object members.
  // Each call is checked against its exact action schema below.
  const fields = {}
  for (const def of [help,...Object.values(group)]) for (const [field, schema] of Object.entries(def.schema.properties)) {
    if (!fields[field]) fields[field] = schema
    else if (fields[field].type === 'integer') {
      fields[field] = integer(Math.min(fields[field].minimum,schema.minimum), Math.max(fields[field].maximum,schema.maximum))
    } else if (schema.type === 'string' && schema.maxLength && fields[field].maxLength) {
      fields[field] = { ...fields[field], maxLength: Math.max(fields[field].maxLength, schema.maxLength) }
    }
  }
  return object({ action: choice('help', ...Object.keys(group)), args: object(fields) }, ['action'])
}

export const tools = Object.entries(actions).map(([name,group]) => ({
  name, description: descriptions[name], inputSchema: parameterSchema(group),
  annotations: { readOnlyHint: name === 'wiki_query', destructiveHint: !['wiki_query','wiki_index','wiki_jobs'].includes(name), openWorldHint:false },
}))

function within(base, target) {
  const delta = relative(base,target)
  return delta && !isAbsolute(delta) && delta !== '..' && !delta.startsWith('..'+sep)
}

async function importPath(roots, scope, selected) {
  if (scope > roots.length) throw new Error('Unknown import scope. Check wiki_query.import_scopes.')
  if (isAbsolute(selected) || win32.parse(selected).root || selected.includes(':') || selected.split(/[\\/]/).includes('..')) {
    throw new Error('relative_path must stay inside the selected import folder')
  }
  const supported = new Set(['.pdf','.md','.markdown','.txt'])
  if (!supported.has(extname(selected).toLowerCase())) throw new Error('Choose a PDF, Markdown or TXT file')
  const root = await realpath(roots[scope-1])
  if (!(await stat(root)).isDirectory()) throw new Error('The configured import scope is not a directory')
  const target = await realpath(join(root, selected))
  if (!within(root,target) || !supported.has(extname(target).toLowerCase()) || !(await stat(target)).isFile()) {
    throw new Error('Choose a regular supported document inside the import scope')
  }
  return target
}

export function createOperations({ runtime, importRoots = [] }) {
  if (!Array.isArray(importRoots) || importRoots.some(r => typeof r !== 'string' || !isAbsolute(r))) {
    throw new Error('Import roots must be absolute directories')
  }
  const roots = [...importRoots]
  return async (name, input, signal) => {
    signal?.throwIfAborted()
    if (!Object.hasOwn(actions,name) || !isObject(input) || !Object.hasOwn(input,'action') ||
        Object.keys(input).some(k => k !== 'action' && k !== 'args')) throw new Error('Invalid wiki tool or input envelope')
    const group = actions[name]
    const { action, args = {} } = input
    if (typeof action !== 'string') throw new Error('Missing wiki action')
    if (action === 'help') {
      validate(args,help.schema,'args')
      if (!args.action) return {actions: Object.fromEntries(Object.entries(group).map(([key,def])=>[key,def.description]))}
      if (!Object.hasOwn(group,args.action)) throw new Error('Unknown wiki action')
      return { action:args.action, description:group[args.action].description, inputSchema:group[args.action].schema }
    }
    if (!Object.hasOwn(group,action)) throw new Error('Unknown wiki action for ' + name)
    validate(args,group[action].schema,'args')
    if (action === 'import_scopes') return {scopes:roots.map((r,i)=>({scope:i+1,name:basename(r)||dirname(r)}))}
    let operation = action, payload = args
    if (action === 'import_file') {
      const {scope, relative_path, ...options} = args
      payload = { ...options, path: await importPath(roots,scope,relative_path) }
      operation = 'import'
    } else if (action === 'import' && !Object.hasOwn(args, 'expected_digest')) {
      operation = 'import_if_absent'
    } else if (name === 'wiki_index') {
      operation = 'index_batch'
    } else if (action === 'extraction_targets') {
      operation = 'batch_targets'
      payload = { limit: 8, ...args }
    } else if (name === 'wiki_remove') {
      operation = 'remove'
      payload = { source_id: args.source_id, expected_digest: args.digest }
    } else if (action === 'discover') {
      payload = { ...args, build:false }
    }
    signal?.throwIfAborted()
    const result = await runtime.run(operation,payload,signal)
    if (action === 'read' || action === 'import_file' || action === 'status') {
      const { path, library_path, ...publicResult } = result
      return publicResult
    }
    return result
  }
}
