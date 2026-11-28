import { cp, mkdir, readFile, readdir, writeFile } from 'node:fs/promises'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const here = dirname(fileURLToPath(import.meta.url))
const core = dirname(here)
const output = resolve(process.argv[2] || join(core, 'dist', 'local-ports'))
const plugin = join(output, 'antigravity', 'research-wiki')
const storeModules = `auto_disagreements batch cancellation ccfa_audit ccfa_builtin embedding evidence experience extraction
files graph_search grounding hybrid_index hybrid_search keyword_index knowledge library ontology pdf_ast revisions
semantic trajectory vector_search wiki_compiler`.split(/\s+/)

await mkdir(dirname(output), { recursive: true })
await mkdir(output)
await mkdir(join(plugin, 'core', 'store'), { recursive: true })
await mkdir(join(plugin, 'skills', 'research-wiki'), { recursive: true })
for (const file of ['plugin.json', 'mcp_config.json', 'README.md']) {
  await cp(join(here, 'antigravity', file), join(plugin, file))
}
for (const file of ['worker.py', 'runtime-worker.mjs', 'graph.html']) {
  await cp(join(core, file), join(plugin, 'core', file))
}
for (const name of storeModules) {
  await cp(join(core, 'store', name + '.py'), join(plugin, 'core', 'store', name + '.py'))
}
await cp(join(here, 'operations.mjs'), join(plugin, 'operations.mjs'))
await cp(join(here, 'skills', 'research-wiki', 'SKILL.md'), join(plugin, 'skills', 'research-wiki', 'SKILL.md'))

const bundle = await build({
  absWorkingDir: here, entryPoints: ['server.mjs'], platform: 'node', format: 'esm',
  target: 'node22', bundle: true, write: false, legalComments: 'inline',
  external: ['./operations.mjs', './core/runtime-worker.mjs'],
})
await writeFile(join(plugin, 'server.mjs'), bundle.outputFiles[0].contents)

const licenses = []
for (const name of ['@modelcontextprotocol/server', '@modelcontextprotocol/core', 'zod']) {
  const directory = join(here, 'node_modules', name)
  const { version } = JSON.parse(await readFile(join(directory, 'package.json'), 'utf8'))
  const files = (await readdir(directory)).filter(file => /^(license|notice)(\.|$)/i.test(file))
  if (!files.length) throw new Error('Missing license for ' + name)
  for (const file of files) {
    licenses.push(name + ' ' + version + ' — ' + file + '\n\n' + await readFile(join(directory, file), 'utf8'))
  }
}
await writeFile(join(plugin, 'THIRD-PARTY-NOTICES.txt'), licenses.join('\n\n'))
