import test from 'node:test'
import assert from 'node:assert/strict'
import { citationLayout } from '../client/papers.mjs'

test('citation lanes assign unique cells and keep unknown years separate from dates', () => {
  const items = [
    {source_id:'answer',depth:6,year:2025,theme_id:'retrieval',theme:'检索'},
    {source_id:'method',depth:2,year:2022,theme_id:'retrieval',theme:'检索'},
    {source_id:'memory',depth:2,year:2022,theme_id:'retrieval',theme:'检索'},
    {source_id:'baseline',depth:4,year:null,theme_id:'evaluation',theme:'评测'},
    {source_id:'benchmark',depth:6,year:2025,theme_id:'evaluation',theme:'评测'},
  ]
  const chart = citationLayout(items)
  assert.deepEqual(chart.columns.map(column=>column.label),['2022','第 2 层','2025'])
  assert.deepEqual(chart.lanes.map(lane=>[lane.label,lane.start,lane.span]),[['检索',2,2],['评测',4,1]])
  assert.equal(new Set(chart.nodes.map(node=>String(node.row)+'/'+node.column)).size,items.length)
  const point = id => chart.nodes.find(node=>node.paper.source_id===id)
  assert.ok(point('method').column < point('answer').column)
  assert.equal(point('baseline').row,point('benchmark').row)
})
