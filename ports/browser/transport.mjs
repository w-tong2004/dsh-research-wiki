import { App } from '@modelcontextprotocol/ext-apps'

function requireValue(value) {
  if (value == null) throw new Error('这条记录已经移除，请返回列表并刷新。')
  return value
}

export function createReader() {
  const loopback = location.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
  const key = loopback && new URLSearchParams(location.hash.slice(1)).get('key')
  if (key || window.parent === window) {
    return async function read(action, input, signal) {
      if (!key) throw new Error('请在 Codex 对话中重新打开研究经验库，使用新生成的本机链接。')
      const args = action === 'page' ? { ...input, include_entries: true } : input
      const response = await fetch('/api/read', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store', signal,
        headers: { 'Content-Type': 'application/json', 'X-Wiki-View': '1', Authorization: 'Bearer ' + key },
        body: JSON.stringify({ action, args }),
      })
      const result = await response.json()
      if (!response.ok || !result.ok) throw new Error(result.error?.message || result.error || '暂时无法读取本机经验库。')
      return requireValue(result.value)
    }
  }

  document.documentElement.dataset.embedded = 'true'
  const app = new App({ name: 'research-wiki', version: __WIKI_VERSION__ }, { availableDisplayModes: ['inline', 'fullscreen'] })
  function applyContext(context) {
    if (context?.theme) document.documentElement.style.colorScheme = context.theme
    if (context?.displayMode) document.documentElement.dataset.mode = context.displayMode
  }
  app.addEventListener('hostcontextchanged', applyContext)
  let connection
  return async function read(action, input, signal) {
    connection ??= app.connect(undefined, { timeout: 12000 })
      .then(() => applyContext(app.getHostContext())).catch(error => {
        connection = undefined
        throw new Error('无法连接到内嵌浏览器。请打开对话中提供的本机链接。' + ' ' + error.message)
      })
    await connection
    signal?.throwIfAborted()
    const args = action === 'page' ? { ...input, include_entries: true } : input
    const result = await app.callServerTool({ name: 'wiki_query', arguments: { action, args } }, { signal, timeout: 120000 })
    const text = result.content?.find(item => item.type === 'text')?.text
    if (result.isError) throw new Error(text || '经验库读取失败。')
    return requireValue(result.structuredContent ?? (text ? JSON.parse(text) : null))
  }
}
