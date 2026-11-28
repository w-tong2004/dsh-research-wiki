import { homedir } from 'node:os'
import { isAbsolute, join } from 'node:path'
import { Server, ProtocolError, ProtocolErrorCode } from '@modelcontextprotocol/server'
import { serveStdio } from '@modelcontextprotocol/server/stdio'
import { createWorkerRuntime, defaultPython } from './core/runtime-worker.mjs'
import { tools, createOperations } from './operations.mjs'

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

const runtime = createWorkerRuntime({ db: libraryPath(), python: process.env.DSH_RESEARCH_WIKI_PYTHON || defaultPython() })
const run = createOperations({ runtime, importRoots: importRoots() })
const published = process.env.RESEARCH_WIKI_READ_ONLY === '1' ? tools.filter(t => t.name === 'wiki_query') : tools
const available = new Set(published.map(t => t.name))
const transport = serveStdio(() => {
  const server = new Server({ name: 'research-wiki', version: '0.1.0' }, {
    capabilities: { tools: {} },
    instructions: 'Use this local research library to find evidence, then read its source at the returned revision and offset. Use write tools only for material the user selects.',
  })
  server.setRequestHandler('tools/list', async () => ({ tools: published }))
  server.setRequestHandler('tools/call', async ({ params }, ctx) => {
    if (!available.has(params.name)) throw new ProtocolError(ProtocolErrorCode.InvalidParams, 'Unavailable tool: ' + params.name)
    try {
      const result = await run(params.name, params.arguments || {}, ctx.mcpReq.signal)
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
