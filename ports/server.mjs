import { homedir } from 'node:os'
import { isAbsolute, join } from 'node:path'
import { Server, ProtocolError, ProtocolErrorCode } from '@modelcontextprotocol/server'
import { serveStdio } from '@modelcontextprotocol/server/stdio'
import { createWorkerRuntime, defaultPython } from './core/runtime-worker.mjs'
import { tools, createOperations } from './operations.mjs'
import { createBrowserTool } from './browser-tool.mjs'
import { createZoteroLauncher, zoteroOpenInput } from './zotero-link.mjs'

function libraryPath() {
  if (process.env.DSH_RESEARCH_WIKI_DB) {
    if (!isAbsolute(process.env.DSH_RESEARCH_WIKI_DB)) throw Error('DSH_RESEARCH_WIKI_DB must be an absolute file path.')
    return process.env.DSH_RESEARCH_WIKI_DB
  }
  const base = process.platform === 'win32' ? process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
    : process.platform === 'darwin' ? join(homedir(), 'Library', 'Application Support')
    : process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share')
  return join(base, 'DeepSeekHarness', 'research-wiki', 'library.sqlite3')
}

function importRoots() {
  const roots = JSON.parse(process.env.RESEARCH_WIKI_IMPORT_ROOTS_JSON || '[]')
  if (!Array.isArray(roots) || !roots.every(r => typeof r === 'string' && isAbsolute(r))) {
    throw Error('RESEARCH_WIKI_IMPORT_ROOTS_JSON must contain a JSON array of absolute directory paths.')
  }
  return roots
}

const dbPath = libraryPath()
const runtime = createWorkerRuntime({ db: dbPath, python: process.env.DSH_RESEARCH_WIKI_PYTHON || defaultPython() })
const run = createOperations({ runtime, importRoots: importRoots() })
const browser = createBrowserTool(__WIKI_HOST__)
const openZotero = createZoteroLauncher(runtime)
const zoteroTool = {
  name: 'wiki_open_zotero',
  title: 'Open in Zotero',
  description: 'Open a Zotero-imported paper in the local Zotero desktop app after the user clicks its button.',
  inputSchema: zoteroOpenInput,
  annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: false },
  _meta: { ui: { visibility: ['app'] } },
}
const readOnly = process.env.RESEARCH_WIKI_READ_ONLY === '1'
const operations = readOnly ? tools.filter(t => t.name === 'wiki_query') : tools
const published = [...operations.map(tool => ({
  ...tool,
  _meta: { ...tool._meta, ui: { visibility: tool.name === 'wiki_query' ? ['model', 'app'] : ['model'] } },
})), browser.descriptor, zoteroTool]
const available = new Set(published.map(t => t.name))
const transport = serveStdio(() => {
  if (!readOnly) runtime.resumeIndex()
  const server = new Server({ name: 'research-wiki', version: __WIKI_VERSION__ }, {
    capabilities: { tools: {}, resources: {} },
    instructions: 'Use this local research library to find evidence, then read its source at the returned revision and offset. Use write tools only for material the user selects.',
  })
  browser.registerResources(server, () => new ProtocolError(ProtocolErrorCode.InvalidParams, 'Unknown library UI resource.'))
  server.setRequestHandler('tools/list', async () => ({ tools: published }))
  server.setRequestHandler('tools/call', async ({ params }, ctx) => {
    if (!available.has(params.name)) throw new ProtocolError(ProtocolErrorCode.InvalidParams, 'Unavailable tool: ' + params.name)
    try {
      if (params.name === browser.descriptor.name) return await browser.openLibrary(dbPath)
      const result = params.name === zoteroTool.name
        ? await openZotero(params.arguments, ctx.mcpReq.signal)
        : await run(params.name, params.arguments || {}, ctx.mcpReq.signal)
      return { content: [{ type: 'text', text: JSON.stringify(result) }] }
    } catch (error) {
      return { isError: true, content: [{ type: 'text', text: String(error.message || error) }] }
    }
  })
  return server
}, { onerror: error => process.stderr.write('Research Wiki MCP: ' + error.message + '\n') })

let closing
function close() {
  closing ??= Promise.allSettled([transport.close(), runtime.dispose()])
  return closing
}
process.stdin.once('end', close)
process.once('SIGTERM', close)
process.once('SIGINT', close)
