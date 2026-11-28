import test from 'node:test'
import assert from 'node:assert/strict'
import { createMnemonBridge } from '../mnemon-bridge.mjs'

test('installed optional Mnemon SDK mounts, applies L0 budgets and gates receipt feedback',async t => {
  const profileDir=process.env.DSH_RESEARCH_WIKI_TEST_MNEMON_PROFILE
  let installed
  const ctx = {
    get(key) {
      if(key === 'profileContext' && profileDir) return {dir:profileDir}
      if(key === 'agents') return {get: id => id === 'editor' ? {session:{id}} : null}
      if(key === 'sandboxPolicy') return {resolve: () => ({mode:'workspace-write'})}
    },
    effect(callback) {callback()},
    mnemonMemory:{installContributions(contributions) {installed=contributions.sources[0]}},
  }
  const items=[{exp_id:'fixture',uri:'wiki://lesson/fixture',title:'Check the output',trigger:'Missing version'}]
  const writes = []
  const traces = [{source_id:'s',digest:'d',start:0,end:4,quote:'test',receipt:'first'},
    {source_id:'s',digest:'d',start:8,end:12,quote:'pass',receipt:'last'}]
  if (!await createMnemonBridge(ctx,async(action,input)=>{
    if(action === 'experience_feedback') {writes.push(input); return {recorded:true}}
    if(action === 'experience_resolve') return {trace:traces,source:traces[1]}
    return {items,total:1}
  })) {
    if (profileDir) assert.fail('Configured test profile did not expose the Mnemon SDK')
    t.skip('Optional dsh-mnemon SDK is absent')
    return
  }
  const runtime=installed.create({sourceInstanceKey:'source:fixture'})
  const facts=await runtime.facts()
  assert.equal(facts.sourceTypeId,'research-wiki')
  const projection=await runtime.project({includeProjection:true,maxCharacters:12,mode:'eager'})
  assert.ok(projection.fragments[0].text.length<=12)
  const evidence=await runtime.query({view:{id:'v'},grant:projection.readGrant,
    route:{id:'route',sourceRouteId:'search',maxResults:1,maxCharacters:9},input:{query:'version'}})
  assert.equal(evidence.items.length,1)
  assert.equal(evidence.items[0].text.length,9)
  assert.ok(evidence.truncated)
  const offer = {id:'o',sourceInstanceKey:'source:fixture',sourceActionId:'feedback',capability:'write'}
  await assert.rejects(runtime.mutate({view:{id:'v',actionOffers:[],scope:{}},offer,input:{}}), /write offer/)
  await assert.rejects(runtime.mutate({view:{id:'v',actionOffers:[offer],scope:{}},offer,input:{}}),
    /writable Harness session/)
  assert.equal(writes.length, 0)
  await runtime.mutate({view:{id:'v',actionOffers:[offer],scope:{sessionId:'editor'}},offer,input:{event_id:'run'}})
  assert.equal(writes.length, 1)
  const deep = await runtime.query({view:{id:'v'},grant:projection.readGrant,
    route:{id:'read',sourceRouteId:'read',maxResults:1,maxCharacters:30},input:{uri:'wiki://lesson/fixture',level:'L2'}})
  assert.equal(deep.items[0].text,'test\npass')
  assert.deepEqual(deep.items[0].provenance.trace.map(ref => ref.receipt), ['first','last'])
})
