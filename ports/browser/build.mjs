import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import project from '../../package.json' with { type: 'json' }
import { wikiStyles } from '../../client/style.mjs'
import { readerStyles } from '../../client/reader.mjs'
import { graphStyles } from '../../client/graph.mjs'

export async function buildBrowserHtml() {
  const bundle = await build({
    entryPoints: [fileURLToPath(new URL('./main.mjs', import.meta.url))],
    bundle: true, minify: true, platform: 'browser', format: 'iife', target: 'es2022',
    define: { 'process.env.NODE_ENV': '"production"', __WIKI_VERSION__: JSON.stringify(project.version) }, legalComments: 'inline', write: false,
  })
  const script = bundle.outputFiles[0].text.replace(/<\/script/gi, '<\\/script')
  const css = [wikiStyles, readerStyles, graphStyles, await readFile(new URL('./style.css', import.meta.url), 'utf8')].join('\n')
  return `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>研究经验库</title><style>${css}</style></head>
<body><div id="root"></div><script>${script}</script></body></html>`
}
