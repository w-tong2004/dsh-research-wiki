import { cp, mkdir, readFile, writeFile, stat, readdir } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import project from '../package.json' with { type: 'json' }
import { buildBrowserHtml } from './browser/build.mjs'
import { bundleNotices } from '../scripts/bundle-notices.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const core = dirname(here)
const output = resolve(process.argv[2] || join(core, 'dist', 'local-ports'))
const hosts = ['codex', 'antigravity']
// Include every Python implementation module, including nested packages. Never copy user data or caches.
async function copyPython(source, target) {
  await mkdir(target, { recursive:true })
  for (const entry of await readdir(source, { withFileTypes:true })) {
    if (entry.isFile() && entry.name.endsWith('.py')) await cp(join(source,entry.name),join(target,entry.name))
    if (entry.isDirectory() && !entry.name.startsWith('.') && entry.name !== '__pycache__') {
      await copyPython(join(source,entry.name),join(target,entry.name))
    }
  }
}
async function buildServer(host) {
  return build({
    absWorkingDir: core,
    entryPoints: [join(here,'server.mjs')], bundle: true, write: false, platform: 'node',
    target: 'node22', format: 'esm', metafile: true,
    external: ['./operations.mjs','./core/runtime-worker.mjs','./browser-tool.mjs','./zotero-link.mjs'],
    define: { __WIKI_HOST__: JSON.stringify(host), __WIKI_VERSION__: JSON.stringify(project.version) }, legalComments: 'inline',
  })
}
for (const host of hosts) {
  const manifest = JSON.parse(await readFile(join(here, host, 'plugin.json'), 'utf8'))
  if (manifest.version !== project.version) {
    throw new Error(`${host}/plugin.json has version ${manifest.version}, expected ${project.version}`)
  }
}
await mkdir(dirname(output), {recursive:true})
await mkdir(output)
const browserInputs = new Set()
const browserHtml = await buildBrowserHtml({ inputs: browserInputs })
for (const host of hosts) {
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
    for (const filename of ['local-browser.mjs','browser-daemon.mjs']) {
      await cp(join(here,filename),join(plugin,filename))
    }
  }
  await cp(join(here,'browser-tool.mjs'),join(plugin,'browser-tool.mjs'))
  await cp(join(core,'zotero-link.mjs'),join(plugin,'zotero-link.mjs'))
  await writeFile(join(plugin,'browser.html'),browserHtml)
  await mkdir(join(plugin,'core','store'),{recursive:true})
  for (const filename of ['worker.py','runtime-worker.mjs','background-index.mjs']) await cp(join(core,filename),join(plugin,'core',filename))
  await copyPython(join(core,'store'),join(plugin,'core','store'))
  await cp(join(core,'capabilities.mjs'),join(plugin,'capabilities.mjs'))
  const sdk = await buildServer(host)
  await writeFile(join(plugin,'server.mjs'),sdk.outputFiles[0].contents)
  await cp(join(here,'operations.mjs'),join(plugin,'operations.mjs'))
  await mkdir(join(plugin,'skills','research-wiki'),{recursive:true})
  let instructions = await readFile(join(here,'skills','research-wiki','SKILL.md'),'utf8')
  if (host === 'codex') instructions += '\n用户想打开面板、浏览资料或直接看原文列表时，调用无参数的 `wiki_browse`。如果宿主只返回链接且提供 `open_in_codex`，用该链接打开当前对话的浏览器面板；其他情况下可让用户点击本机链接。\n'
  else instructions += '\n用户想检索论文、整理课题或查找成功经验时，调用无参数的 `wiki_browse`。也可以从 Antigravity 桌面版左侧 Plugins 中的「研究经验库」直接打开全页。\n'
  await writeFile(join(plugin,'skills','research-wiki','SKILL.md'),instructions)
  const inputs = new Set([...browserInputs, ...Object.keys(sdk.metafile.inputs)])
  await writeFile(join(plugin,'THIRD-PARTY-NOTICES.txt'),await bundleNotices(inputs, core))
  console.log(host+' package: '+plugin)
}
