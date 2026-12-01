// Host-neutral schema and capability contract. Published DSH schemas use its JSON Schema subset.
const string = { type: 'string' }
const integer = { type: 'integer' }
const bool = { type: 'boolean' }
const choice = (...values) => ({ type: 'string', enum: values })
const ids = { type: 'array', items: string }
const op = (description, properties = {}, required = []) => ({
  description, schema: { type: 'object', properties, required, additionalProperties: false },
})
const dimensions = { type:'array', items:choice('task','dataset','metric','baseline','budget') }
const archiveKinds = {query:string,kind:choice('exemplars','aliases','project_state'),project_id:string,limit:integer,offset:integer}
const project_id = string
export const readCapabilities = {
  capabilities: op('Read the shared Research Wiki 1.0 capability contract.'),
  library_lineage: op('List all published papers with timeline year, month and date basis when known, and direct citation pairs. To verify a citation, provide both displayed paper IDs and digests. source_id cites target_id.', {source_id:string,digest:string,target_id:string,target_digest:string}),
  paper_lineage: op('Read anchored direct citations for exactly one selected paper or project. Pass the displayed digest for a paper.', {source_id:string,digest:string,project_id,limit:integer,offset:integer}),
  paper_relations: op('Read currently published citations and recorded comparisons. For citations of a specific or pending revision, use paper_lineage with its digest.', {source_id:string,limit:integer,offset:integer}, ['source_id']),
  list_aliases: op('Read the existing terminology aliases.',{label_type:choice('problem','method'),limit:integer,offset:integer}),
  search_v1: op('Search local sources, evidence, topics and successful experience. A result can be opened at its pinned source revision.', {
    query: string, scope: choice('all','paper','note','experience','topic'), mode: choice('hybrid','exact','keyword'),
    limit: integer, source_id: string, digest: string, topic_id: string,
  }, ['query']),
  index_status: op('Read the active index generation and coverage.'),
  task_status: op('Inspect background indexing and per-source extraction state.'),
  source_export: op('Export the complete original text of one explicitly selected source revision.',{source_id:string,digest:string,format:choice('markdown','csv')},['source_id','digest']),
  experience_export: op('Export a selected active successful procedure with its verification evidence.',{uri:string,format:choice('markdown','csv')},['uri']),
  archive_list: op('Read existing writing exemplars, aliases or prior project state.',archiveKinds,['kind']),
  archive_export: op('Export existing archive records as Markdown or CSV text.',{...archiveKinds,format:choice('markdown','csv')},['kind','format']),
  project_materials: op('List the source revisions selected for one research project.', { project_id }, ['project_id']),
  project_compare: op('Compare evidence and reported conditions for selected materials within one project.', {
    project_id, source_ids: ids, limit: integer, offset: integer, dimensions,
  }, ['project_id']),
  project_export: op('Return the selected project as Markdown or CSV text.', {
    project_id, format: choice('markdown','csv'), source_ids: ids, dimensions,
  }, ['project_id','format']),
}
export const writeCapabilities = {
  experience_update: op('Edit applicability boundaries or deactivate an active card against its current revision.',{exp_id:string,revision:string,failure_boundary:string,deactivate:bool},['exp_id','revision']),
  extraction_claim: op('Claim a selected source revision before starting manual extraction.',{source_id:string,digest:string},['source_id','digest']),
  extraction_renew: op('Renew a manual extraction claim. Use the token from this task.',{token:string},['token']),
  extraction_finish: op('Finish or release a manual extraction claim.',{token:string,state:choice('done','queued','blocked','error'),detail:string},['token','state']),
  project_link: op('Attach a source revision to a research project or remove that selection, guarded by the project revision.', {
    project_id, source_id: string, digest: string, revision: string, remove: bool,
  }, ['project_id','source_id','digest','revision']),
  rollback_index: op('Revert the local index to its previous generation.'),
  build_index: op('Build a bounded batch in the next search index generation. Repeat until complete.', { batch_size: integer, rebuild: bool }),
}
const removed = {
  graph:'library_lineage', graph_hierarchy:'paper_relations', graph_neighbors:'paper_relations',
  graph_edge_evidence:'paper_relations', paths:'paper_relations', communities:'paper_relations',
  paper_matrix:'project_compare', ontology_suggest:'list_aliases', ontology_rebuild:'list_aliases', ontology_align:'list_aliases',
  compile_wiki:'project_export', wiki_lint:'project_materials',
  scan_disagreements:'project_compare', scan_next:'project_compare', scan_commit:'project_compare', analyze:'project_compare',
  disagreement_candidates:'project_compare', disagreement_targets:'project_compare', disagreement_overview:'project_compare',
  disagreement_finish:'project_compare',
}
export function retirement(action) {
  if (!Object.hasOwn(removed, action)) return undefined
  return { retired: true, protocol_version:1, action, replacement: removed[action], message: action + ' 已在 1.0 退役；请使用 ' + removed[action] + '。' }
}
export const capabilityReport = {
  version:'1.2.1', protocol_version:1, schema_version:5, index_format:1, navigation: ['search','libraryLineage','projects','experience'],
  reads: [...Object.keys(readCapabilities),'read','sections','status','progress','discussion_notes','ccfa_project','ccfa_claim','experience_list','experience_resolve'],
  writes: [...Object.keys(writeCapabilities),'import','discussion_save','ccfa_project','ccfa_claim','experience_distill','experience_feedback'],
  compatibility: ['search','hybrid_search','discover'],
  retired: removed,
}

export function publicTaskStatus(status) {
  function publicFields(item) {
    if (!item) return item
    const { owner, token, ...fields } = item
    return fields
  }
  return { ...status, index:publicFields(status.index), extractions:(status.extractions||[]).map(publicFields) }
}
