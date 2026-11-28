import { readFile } from 'node:fs/promises'
import { ensureLocalBrowser } from './local-browser.mjs'

const uri = 'ui://research-wiki/library-v2.html'
const mimeType = 'text/html;profile=mcp-app'
const display = {
  ui: { csp: { connectDomains: [], resourceDomains: [] }, prefersBorder: false },
  'openai/ui': { preferredDisplayMode: 'fullscreen', availableDisplayModes: ['inline', 'fullscreen'] },
}
const resource = { uri, name: 'research-library', title: '研究经验库', mimeType, _meta: display }
export const descriptor = {
  name: 'wiki_browse',
  title: '研究经验库',
  description: 'Open the interactive local research library to browse sources, read original passages, search, or explore the evidence graph. When the user asks to see the library, call this tool and show the returned local link.',
  inputSchema: { type: 'object', properties: {}, additionalProperties: false },
  annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
  _meta: {
    ui: { resourceUri: uri, visibility: ['model', 'app'] },
    'openai/outputTemplate': uri,
    'openai/ui': { entrypoints: [{ type: 'global' }, { type: 'thread' }] },
  },
}

export function registerResources(server, unknownResource) {
  server.setRequestHandler('resources/list', async () => ({ resources: [resource] }))
  server.setRequestHandler('resources/templates/list', async () => ({ resourceTemplates: [] }))
  server.setRequestHandler('resources/read', async ({params}) => {
    if (params.uri !== uri) throw unknownResource()
    const text = await readFile(new URL('./browser.html', import.meta.url), 'utf8')
    return { contents: [{ uri, mimeType, text, _meta: display }] }
  })
}

export async function openLibrary(dbPath) {
  // Hosts can render the resource directly even when loopback services are unavailable.
  let text = '已打开研究经验库浏览面板。'
  try {
    const url = await ensureLocalBrowser({dbPath})
    text = '研究经验库浏览页面：' + url
  } catch (error) {
    process.stderr.write('Research Wiki local browser: ' + error.message + '\n')
    text = '请在会话中的研究经验库面板浏览。当前无法启动独立的本机浏览链接。'
  }
  return { content: [{ type: 'text', text }], _meta: { 'openai/outputTemplate': uri } }
}
