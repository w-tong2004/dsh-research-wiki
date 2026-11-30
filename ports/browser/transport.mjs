import { createMcpView } from './mcp-view.mjs'

const color = /^--color-(?:background|text|border|ring|icon|fill|stroke|shadow)-[a-z0-9-]+$/
const typography = /^--(?:font-(?:sans|mono|weight-[a-z-]+)|font-size-[a-z-]+|border-radius-[a-z-]+)$/
function applyHostStyleVariables(variables) {
  if (!variables || typeof variables !== 'object') return
  const root = document.documentElement
  for (const [name, value] of Object.entries(variables)) {
    if (!color.test(name) && !typography.test(name)) continue
    if (value == null) root.style.removeProperty(name)
    else if (typeof value === 'string' && value.length <= 400 && !/url\s*\(|@/i.test(value)) {
      root.style.setProperty(name, value)
    }
  }
}

function applyDocumentTheme(theme) {
  if (theme !== 'dark' && theme !== 'light') return
  document.documentElement.style.colorScheme = theme
  document.documentElement.dataset.theme = theme
}

function requireValue(value) {
  if (value == null) throw new Error('这条记录已经移除，请返回列表并刷新。')
  return value
}

export function createReader() {
  const loopback = location.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
  const key = loopback && new URLSearchParams(location.hash.slice(1)).get('key')
  if (key || window.parent === window) {
    async function local(path, input, signal) {
      if (!key) throw new Error('请在 Codex 对话中重新打开研究经验库，使用新生成的本机链接。')
      const response = await fetch(path, {
        method: 'POST', credentials: 'same-origin', cache: 'no-store', signal,
        headers: { 'Content-Type': 'application/json', 'X-Wiki-View': '1', Authorization: 'Bearer ' + key },
        body: JSON.stringify(input),
      })
      const result = await response.json()
      if (!response.ok || !result.ok) throw new Error(result.error?.message || result.error || '暂时无法读取本机经验库。')
      return requireValue(result.value)
    }
    return {
      read(action, input, signal) {
        const args = action === 'page' ? { ...input, include_entries: true } : input
        return local('/api/read', { action, args }, signal)
      },
      collaboration: {
        openZotero(sourceId) { return local('/api/open-zotero', { source_id: sourceId }, AbortSignal.timeout(18_000)) },
      },
    }
  }

  document.documentElement.dataset.embedded = 'true'
  function applyContext(context) {
    applyDocumentTheme(context.theme)
    applyHostStyleVariables(context.styles?.variables)
    if (['inline', 'fullscreen', 'pip'].includes(context.displayMode)) document.documentElement.dataset.mode = context.displayMode
  }
  const app = createMcpView(__WIKI_VERSION__, applyContext)
  return { collaboration: app.collaboration, async read(action, input, signal) {
    const args = action === 'page' ? { ...input, include_entries: true } : input
    const result = await app.read(action, args, signal)
    const text = result.content?.find(item => item.type === 'text')?.text
    if (result.isError) throw new Error(text || '经验库读取失败。')
    return requireValue(result.structuredContent ?? (text ? JSON.parse(text) : null))
  } }
}
