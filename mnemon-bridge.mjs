import { createHash, randomUUID } from 'node:crypto'
import { createRequire } from 'node:module'
import { isAbsolute, join } from 'node:path'
import { pathToFileURL } from 'node:url'

const sourceType = 'research-wiki'
const consistency = 'namespace-pinned-live-read'
const capabilities = ['project', 'read', 'search', 'write']
const routes = [
  { id: 'search', capability: 'search', description: 'Find grounded experience cards by title or trigger.',
    inputSchema: { type: 'object', properties: { query: { type: 'string' } }, required: ['query'] }, maxCalls: 5, maxResults: 12, maxCharacters: 3000 },
  { id: 'read', capability: 'read', description: 'Open a wiki://skill, lesson or problem URI at L1 or L2.',
    inputSchema: { type: 'object', properties: { uri: { type: 'string' }, level: { enum: ['L0','L1','L2'] } }, required: ['uri'] },
    maxCalls: 6, maxResults: 1, maxCharacters: 12000 },
]
const feedback = { id: 'feedback', capability: 'write', description: 'Record reuse outcome with an independently observed, imported result span.',
  inputSchema: { type: 'object', properties: { exp_id: { type: 'string' }, event_id: { type: 'string' },
    outcome: { enum: ['success', 'failure'] }, source_id: { type: 'string' }, digest: { type: 'string' },
    start: { type: 'integer' }, end: { type: 'integer' } },
  required: ['exp_id','event_id','outcome','source_id','digest','start','end'] } }

export function defineWikiMemory(sdk, call) {
  const manifest = { apiVersion: 'dsh-mnemon/v1', kind: 'source', typeId: sourceType, role: sourceType,
    packageName: 'dsh-research-wiki', capabilities, consistency, routes, actions: [feedback] }
  return sdk.defineMemorySource({ manifest, create({sourceInstanceKey}) {
    async function catalogue() {
      const {items, total} = await call('experience_list', {limit: 8})
      return { items, revision: createHash('sha256').update(JSON.stringify([items, total])).digest('hex') }
    }
    return {
      async facts() {
        const { revision } = await catalogue()
        return { sourceInstanceKey, sourceTypeId: sourceType, role: sourceType, availability: 'ready',
          revision, capabilities, routeIds: ['search','read'], actionIds: ['feedback'] }
      },
      async project(request) {
        const { items, revision } = await catalogue()
        const text = items.map(card => card.uri + ' ' + card.title.slice(0,60)).join('\n').slice(0,request.maxCharacters)
        return { fragments: request.includeProjection && text ? [{ id: 'wiki-catalog', sourceInstanceKey,
          mode: request.mode, revision, text }] : [],
          readGrant: { id: sourceInstanceKey + '/library', schema: 'research-wiki/v1', sourceInstanceKey, revision,
            consistency, value: { scope: 'library' } } }
      },
      async query({view, route, grant, input, signal}) {
        signal?.throwIfAborted()
        if (grant.sourceInstanceKey !== sourceInstanceKey || grant.value?.scope !== 'library') throw Error('Invalid wiki read grant')
        const limit = Math.max(0, Math.min(route.maxResults ?? 12, 12))
        let items = []
        let truncated = false
        if (route.sourceRouteId === 'search') {
          if (typeof input?.query !== 'string') throw Error('A search query is required')
          const results = await call('experience_list', {query: input.query, limit: Math.max(1,limit)})
          truncated = results.total > limit
          items = results.items.slice(0,limit).map(card => ({ id: card.uri, text: card.title+' · '+card.trigger,
            provenance: { uri: card.uri, level: 'L0' } }))
        } else if (route.sourceRouteId === 'read') {
          const uri = input?.uri
          const level = input?.level ?? 'L1'
          if (typeof uri !== 'string' || !['L0','L1','L2'].includes(level)) throw Error('Invalid wiki URI or level')
          const problem = /^wiki:\/\/problem\/([^/?#]+)$/u.exec(uri)
          if (problem) {
            const page = await call('page', {page_type:'problem', name:decodeURIComponent(problem[1]),limit:level==='L2'?6:1})
            if (page.entry_count) items = [{id:uri, text:level==='L0'?decodeURIComponent(problem[1]):page.markdown, provenance:{uri,level}}]
          } else {
            const card = await call('experience_resolve', {uri,level})
            const text = level === 'L2' ? (card.trace?.length ? card.trace.map(ref => ref.quote).join('\n') : card.source.quote) : level === 'L1'
              ? [card.title,card.trigger,...card.steps,card.result].join('\n') : card.title
            items = [{id:uri, text, provenance:{uri,level,...(card.source ? {source_id:card.source.source_id,
              digest:card.source.digest,start:card.source.start,end:card.source.end,receipt:card.source.receipt,
              trace:(card.trace ?? []).map(ref=>({source_id:ref.source_id,digest:ref.digest,start:ref.start,end:ref.end,receipt:ref.receipt}))} : {})}}]
          }
        } else throw Error('Unknown wiki route')
        let remaining = Math.max(0,route.maxCharacters ?? 3000)
        const bounded = []
        for (const item of items.slice(0,limit)) {
          const part = item.text.slice(0, remaining)
          truncated ||= part.length < item.text.length
          if (part) bounded.push({...item,text:part})
          remaining -= part.length
        }
        return {id:randomUUID(),viewId:view.id,routeId:route.id,sourceInstanceKey,observedAt:new Date().toISOString(),
          items:bounded,truncated:truncated || items.length>limit}
      },
      async mutate({view,offer,input,signal}) {
        signal?.throwIfAborted()
        const granted = view.actionOffers?.some(candidate => candidate.id === offer.id &&
          candidate.sourceActionId === 'feedback' && candidate.capability === 'write' &&
          candidate.sourceInstanceKey === sourceInstanceKey)
        if (!granted || offer.sourceInstanceKey !== sourceInstanceKey || offer.sourceActionId !== 'feedback' ||
            offer.capability !== 'write') throw Error('Wiki feedback requires a write offer for this source and view')
        const result = await call('experience_feedback', input, view.scope)
        return sdk.createMemoryMutationReceipt(view.id,offer.id,sourceInstanceKey,undefined,result,'committed')
      },
    }
  } })
}

export async function createMnemonBridge(ctx, call) {
  const profile = ctx.get?.('profileContext', false)
  const anchors = []
  if (typeof profile?.dir === 'string' && isAbsolute(profile.dir)) anchors.push(join(profile.dir, 'package.json'))
  anchors.push(import.meta.url)
  let file
  for (const anchor of anchors) {
    try { file = createRequire(anchor).resolve('dsh-mnemon/extension-sdk'); break }
    catch (error) {
      if (!['MODULE_NOT_FOUND','ERR_PACKAGE_PATH_NOT_EXPORTED'].includes(error.code)) throw error
    }
  }
  if (!file) return false
  let sdk
  try { sdk = await import(pathToFileURL(file).href) }
  catch (error) {
    ctx.logger?.warn?.('Research Wiki memory bridge unavailable: %s', error.code ?? error.name)
    return false
  }
  if (typeof sdk.defineMemorySource !== 'function' || typeof sdk.installMemory !== 'function' ||
      typeof sdk.createMemoryMutationReceipt !== 'function') return false
  const invoke = (action, args, scope) => {
    if (action === 'experience_feedback') {
      const agent = scope?.sessionId && ctx.get('agents', false)?.get(scope.sessionId)
      const policy = agent?.session && ctx.get('sandboxPolicy', false)?.resolve({ session: agent.session })
      if (!['workspace-write','danger-full-access'].includes(policy?.mode)) throw Error('Wiki feedback requires a writable Harness session')
    }
    return call(action,args)
  }
  sdk.installMemory(ctx, {sources:[defineWikiMemory(sdk,invoke)]}, {instanceId:'dsh-research-wiki'})
  return true
}
