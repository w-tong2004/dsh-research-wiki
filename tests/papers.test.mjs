import test from 'node:test'
import assert from 'node:assert/strict'
import { routeForHit } from '../client/view.mjs'
test('search hit navigation preserves version, original quote and Unicode offset', () => {
  const source = {kind:'paper',source_id:'s',digest:'abc',title:'标题',evidence_start:0,evidence_quote:'🙂证据'}
  assert.deepEqual(routeForHit(source),{screen:'passage',name:'s',digest:'abc',label:'标题',kind:'paper',hitStart:0,hitText:'🙂证据'})
  assert.equal(routeForHit({kind:'topic',project_id:'p'}).id,'p')
  assert.equal(routeForHit({kind:'experience',uri:'wiki://skill/s'}).uri,'wiki://skill/s')
})
