import { readFile } from 'node:fs/promises'

const uri = 'ui://research-wiki/library-v1-0.html'
const mimeType = 'text/html;profile=mcp-app'
const title = '研究经验库'
const description = 'Open the interactive local research library to browse sources, read original passages, search, compare project materials, or inspect verified successful procedures.'

export function createBrowserTool(host) {
  const codex = host === 'codex'
  const ui = { resourceUri: uri, visibility: ['model', 'app'] }
  const display = { ui: { csp: { connectDomains: [], resourceDomains: [] }, prefersBorder: false } }
  if (codex) display['openai/ui'] = { preferredDisplayMode: 'fullscreen', availableDisplayModes: ['inline', 'fullscreen'] }
  const resource = { uri, name: 'research-library', title, mimeType, _meta: display }
  const descriptor = {
    name: 'wiki_browse', title,
    description: codex ? description + ' When the user asks to see the library, call this tool and show the returned local link.' : description,
    inputSchema: { type: 'object', properties: {}, additionalProperties: false },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    _meta: codex ? {
      ui, 'openai/outputTemplate': uri, 'openai/ui': { entrypoints: [{ type: 'global' }, { type: 'thread' }] },
    } : {
      ui, 'com.google.antigravity/ui': { entrypoints: [{ type: 'global', title }, { type: 'aux_pane', title }] },
    },
  }
  function registerResources(server, unknownResource) {
    server.setRequestHandler('resources/list', async () => ({ resources: [resource] }))
    server.setRequestHandler('resources/templates/list', async () => ({ resourceTemplates: [] }))
    server.setRequestHandler('resources/read', async ({params}) => {
      if (params.uri !== uri) throw unknownResource()
      const text = await readFile(new URL('./browser.html', import.meta.url), 'utf8')
      return { contents: [{ uri, mimeType, text, _meta: display }] }
    })
  }
  const openLibrary = codex ? openCodexLibrary : () => ({
    content: [{ type: 'text', text: '在 Antigravity 桌面版左侧的 Plugins 中点击「研究经验库」即可浏览。' }],
  })
  return { descriptor, registerResources, openLibrary }
}

async function openCodexLibrary(dbPath) {
  // Hosts can render the resource directly even when loopback services are unavailable.
  let text = '已打开研究经验库浏览面板。'
  try {
    const { ensureLocalBrowser } = await import('./local-browser.mjs')
    const url = await ensureLocalBrowser({dbPath})
    text = '研究经验库浏览页面：' + url
  } catch (error) {
    process.stderr.write('Research Wiki local browser: ' + error.message + '\n')
    text = '请在会话中的研究经验库面板浏览。当前无法启动独立的本机浏览链接。'
  }
  return { content: [{ type: 'text', text }], _meta: { 'openai/outputTemplate': uri } }
}
