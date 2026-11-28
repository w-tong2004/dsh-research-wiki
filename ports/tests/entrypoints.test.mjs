import assert from 'node:assert/strict'
import test from 'node:test'
import { createBrowserTool } from '../browser-tool.mjs'

test('each host advertises its native sidebar launcher and the matching app resource', async () => {
  const codex = createBrowserTool('codex').descriptor
  const google = createBrowserTool('antigravity')
  assert.deepEqual(codex._meta['openai/ui'].entrypoints.map(entry => entry.type), ['global', 'thread'])
  assert.equal(codex._meta['com.google.antigravity/ui'], undefined)
  assert.equal(google.descriptor._meta['openai/ui'], undefined)
  assert.deepEqual(google.descriptor._meta['com.google.antigravity/ui'].entrypoints, [
    { type: 'global', title: '研究经验库' }, { type: 'aux_pane', title: '研究经验库' },
  ])

  const handlers = new Map()
  google.registerResources({setRequestHandler: (name, fn) => handlers.set(name, fn)}, () => Error('Unknown resource'))
  const {resources: [resource]} = await handlers.get('resources/list')()
  assert.equal(resource.uri, google.descriptor._meta.ui.resourceUri)
  assert.equal(resource.mimeType, 'text/html;profile=mcp-app')
  assert.deepEqual(resource._meta.ui.csp.connectDomains, [])
  assert.match((await google.openLibrary()).content[0].text, /Plugins/)
})
