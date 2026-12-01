import assert from 'node:assert/strict'
import test from 'node:test'
import { layoutLibrary } from '../client/library-layout.mjs'

const paper=(id,year)=>({source_id:id,title:id,year,year_basis:year===null?null:'paper'})

test('dated isolates retain their position in history and missing years stay outside the dated axis',()=>{
  const papers=[paper('early isolate',2009),paper('recent',2024),paper('recent peer',2024),
    paper('older',2018),paper('unknown linked',null),paper('unknown isolate',null)]
  const citations=[{source_id:'older',target_id:'recent'},{source_id:'recent',target_id:'recent peer'},
    {source_id:'recent',target_id:'unknown linked'}]
  const {nodes,links}=layoutLibrary({papers,citations})
  const byId=new Map(nodes.map(n=>[n.id,n]))
  assert.equal(nodes.length,papers.length)
  assert.equal(links.length,citations.length)
  assert.ok(nodes.every(n=>Number.isFinite(n.x) && Number.isFinite(n.y)))
  assert.ok(byId.get('early isolate').x<byId.get('older').x)
  const recent=['recent','recent peer'].map(id=>byId.get(id).x)
  assert.ok(byId.get('older').x<Math.min(...recent))
  for (const id of ['unknown linked','unknown isolate']) {
    assert.equal(byId.get(id).paper.year,null)
    assert.ok(byId.get(id).x<byId.get('early isolate').x || byId.get(id).x>Math.max(...recent))
  }
  const pairs=links.map(edge=>[edge.source.id,edge.target.id])
  assert.deepEqual(pairs,citations.map(c=>[c.source_id,c.target_id]))
})

test('empty, entirely undated and single-year libraries keep every node at a finite position',()=>{
  for (const years of [[],[null,null],[2026,2026,2026]]) {
    const papers=years.map((y,i)=>paper('p'+i,y))
    const {nodes}=layoutLibrary({papers,citations:[]})
    assert.equal(nodes.length,papers.length)
    assert.ok(nodes.every(n=>Number.isFinite(n.x) && Number.isFinite(n.y)))
    assert.equal(new Set(nodes.map(n=>[n.x,n.y].join(','))).size,nodes.length)
    assert.deepEqual(nodes.map(n=>n.paper.year),years)
  }
})

test('the overview chain follows real citations across strictly increasing years',()=>{
  const papers=[paper('fourth',2021),paper('first',1999),paper('unknown',null),
    paper('contemporary',2016),paper('third',2016),paper('second',2007)]
  // The last three references remain in the complete graph and cannot extend a chronological chain.
  const citations=[['second','first'],['third','second'],['fourth','third'],
    ['contemporary','third'],['first','fourth'],['unknown','fourth']].map(([source_id,target_id])=>({source_id,target_id}))
  const model=layoutLibrary({papers,citations})
  assert.deepEqual(model.chain.map(n=>n.id),['first','second','third','fourth'])
  assert.equal(model.links.length,citations.length)
  for (let i=1; i<model.chain.length; i++) {
    assert.ok(model.links.some(e=>e.source===model.chain[i] && e.target===model.chain[i-1] && e.overview==='chain'))
  }
})
