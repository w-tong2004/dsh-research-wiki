import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import project from '../../package.json' with { type: 'json' }
import { wikiStyles } from '../../client/style.mjs'
import { readerStyles } from '../../client/reader.mjs'
import { graphStyles } from '../../client/graph.mjs'
import { paperStyles } from '../../client/papers.mjs'

export async function buildBrowserHtml({ inputs } = {}) {
  const bundle = await build({
    absWorkingDir: fileURLToPath(new URL('../../', import.meta.url)),
    entryPoints: [fileURLToPath(new URL('./main.mjs', import.meta.url))],
    bundle: true, minify: true, platform: 'browser', format: 'iife', target: 'es2022',
    define: { 'process.env.NODE_ENV': '"production"', __WIKI_VERSION__: JSON.stringify(project.version) },
    legalComments: 'inline', metafile: Boolean(inputs), write: false,
  })
  if (inputs) for (const file of Object.keys(bundle.metafile.inputs)) inputs.add(file)
  const script = bundle.outputFiles[0].text.replace(/<\/script/gi, '<\\/script')
  const css = [wikiStyles, readerStyles, graphStyles, paperStyles, await readFile(new URL('./style.css', import.meta.url), 'utf8')].join('\n')
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>研究经验库</title><style>${css}</style></head>
<body><div id="root"></div><script>${script}</script></body></html>`
}
