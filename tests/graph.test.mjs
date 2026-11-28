import { test } from 'node:test'
import assert from 'node:assert/strict'
import { compactGraph } from '../client/graph.mjs'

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
