import { test } from 'node:test'
import assert from 'node:assert/strict'
import { compactGraph, layoutGraph } from '../client/graph.mjs'

test('overview edges count the distinct evidence entries shared by both endpoints', () => {
  const nodes = Object.entries({
    s: 'source', p: 'problem', m: 'method', other: 'method', r: 'problem',
    one: 'entry', two: 'entry', three: 'entry', claim: 'claim', gap: 'gap',
  }).map(([id, type]) => ({ id, type }))
  const edges = [
    ['s', 'one'], ['one', 'p'], ['one', 'm'], ['one', 'm'], ['one', 'claim'],
    ['s', 'two'], ['two', 'p'], ['two', 'm'], ['two', 'gap'],
    ['s', 'three'], ['three', 'r'], ['three', 'other'],
  ].map(([source, target]) => ({ source, target }))
  const graph = compactGraph({ nodes, edges })
  assert.deepEqual(graph.nodes.map(n => n.id), ['s', 'p', 'm', 'other', 'r'])
  const support = (a, b) => graph.edges.find(edge => [a,b].includes(edge.source) && [a,b].includes(edge.target))?.entryIds
  assert.deepEqual(support('p', 'm'), ['one', 'two'])
  assert.deepEqual(support('s', 'p'), ['one', 'two'])
  assert.deepEqual(support('s', 'other'), ['three'])
  assert.equal(support('p', 'other'), undefined)
})

test('graph layout keeps isolated sources available and excludes dangling associations', () => {
  const nodes = [{id:'p', type:'problem'}, {id:'s', type:'source'}, {id:'island', type:'source'}]
  const edges = [{source:'p', target:'s'}, {source:'missing', target:'s'}, {source:'s', target:'s'}]
  const layout = layoutGraph(nodes, edges)
  assert.equal(layout.links.length, 1)
  assert.equal(layout.byId.size, 3)
  assert.equal(layout.neighbors.get('island').size, 0)
  assert.deepEqual([...layout.neighbors.get('s')], ['p'])
  const {left, top, width, height} = layout.bounds
  for (const point of layout.points) {
    assert.ok(point.x >= left && point.x <= left + width)
    assert.ok(point.y >= top && point.y <= top + height)
  }
  assert.deepEqual(layoutGraph(nodes, edges).points, layout.points)
})

test('expanding a community preserves existing positions and keeps parallel relations distinct', () => {
  const domain = { id:'d', type:'domain' }
  const community = { id:'c', type:'community' }
  const parent = { id:'hierarchy', source:'c', target:'d', type:'subtopic_of' }
  const before = layoutGraph([domain, community], [parent])
  const concept = { id:'p', type:'problem' }
  const membership = { id:'membership', source:'p', target:'c', type:'member_of' }
  const related = { id:'related', source:'c', target:'p', type:'subtopic_of' }
  const after = layoutGraph([domain, community, concept], [parent, membership, related], before.byId)
  for (const { id } of [domain, community]) {
    assert.equal(after.byId.get(id).x, before.byId.get(id).x)
    assert.equal(after.byId.get(id).y, before.byId.get(id).y)
  }
  const links = new Map(after.links.map(link => [link.key, link]))
  assert.notEqual(links.get('membership').lane, -links.get('related').lane)
  assert.equal(after.byId.size, 3)
})
