import { cp, mkdir, readFile, readdir, writeFile, stat } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { buildBrowserHtml } from './browser/build.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const core = dirname(here)
const output = resolve(process.argv[2] || join(core, 'dist', 'local-ports'))
const storeModules = `auto_disagreements batch cancellation ccfa_audit ccfa_builtin embedding evidence experience extraction
files graph_search grounding hybrid_index hybrid_search keyword_index knowledge library ontology pdf_ast revisions
semantic trajectory vector_search wiki_compiler`.split(/\s+/)
async function buildServer(codex) {
  return build({
    absWorkingDir: core,
    entryPoints: [join(here,'server.mjs')], bundle: true, write: false, platform: 'node',
    target: 'node22', format: 'esm', external: ['./operations.mjs','./core/runtime-worker.mjs','./browser-tool.mjs'],
    define: { __CODEX_BROWSER__: String(codex) }, legalComments: 'inline',
  })
}
await mkdir(dirname(output), {recursive:true})
await mkdir(output)
for (const host of ['codex','antigravity']) {
  const root = join(output,host)
  const plugin = host === 'codex' ? join(root,'plugins','research-wiki') : join(root,'research-wiki')
  await mkdir(plugin,{recursive:true})
  for (const filename of ['plugin.json','mcp.json','.codex-plugin/plugin.json','.mcp.json','mcp_config.json','README.md','.antigravity-plugin/plugin.json']) {
    const source = join(here, host, filename)
    if (await stat(source).then(s=>s.isFile(),()=>false)) {
      await mkdir(dirname(join(plugin,filename)),{recursive:true})
      await cp(source,join(plugin,filename))
    }
  }
  if (host === 'codex') {
    await mkdir(join(root,'.agents','plugins'),{recursive:true})
    await cp(join(here,'codex-catalog','.agents','plugins','marketplace.json'),join(root,'.agents','plugins','marketplace.json'))
    await writeFile(join(plugin,'browser.html'),await buildBrowserHtml())
    for (const filename of ['browser-tool.mjs','local-browser.mjs','browser-daemon.mjs']) {
      await cp(join(here,filename),join(plugin,filename))
    }
  }
  await mkdir(join(plugin,'core','store'),{recursive:true})
  for (const filename of ['worker.py','runtime-worker.mjs','graph.html']) await cp(join(core,filename),join(plugin,'core',filename))
  for (const stem of storeModules) await cp(join(core,'store',stem+'.py'),join(plugin,'core','store',stem+'.py'))
  const sdk = await buildServer(host === 'codex')
  await writeFile(join(plugin,'server.mjs'),sdk.outputFiles[0].contents)
  await cp(join(here,'operations.mjs'),join(plugin,'operations.mjs'))
  await mkdir(join(plugin,'skills','research-wiki'),{recursive:true})
  let instructions = await readFile(join(here,'skills','research-wiki','SKILL.md'),'utf8')
  if (host === 'codex') instructions += '\n用户想打开面板、浏览资料或直接看原文列表时，调用无参数的 `wiki_browse`。如果宿主只返回链接且提供 `open_in_codex`，用该链接打开当前对话的浏览器面板；其他情况下可让用户点击本机链接。\n'
  await writeFile(join(plugin,'skills','research-wiki','SKILL.md'),instructions)
  const licenses = []
  const dependencies = ['@modelcontextprotocol/server','@modelcontextprotocol/core','zod']
  if (host === 'codex') dependencies.push('react','react-dom','scheduler','@modelcontextprotocol/ext-apps','@modelcontextprotocol/client','pkce-challenge')
  for (const name of dependencies) {
    const pkg = join(here,'node_modules',name)
    const {version} = JSON.parse(await readFile(join(pkg,'package.json'),'utf8'))
    const files = (await readdir(pkg)).filter(n=>/^(license|notice)(\.|$)/i.test(n))
    if (!files.length) throw Error('Missing license for '+name)
    for(const file of files) licenses.push(name+' '+version+' — '+file+'\n\n'+await readFile(join(pkg,file),'utf8'))
  }
  await writeFile(join(plugin,'THIRD-PARTY-NOTICES.txt'),licenses.join('\n\n'))
  console.log(host+' package: '+plugin)
}
