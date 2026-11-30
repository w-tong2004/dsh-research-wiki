// The small, read-only view uses the MCP Apps postMessage wire protocol directly.
const versions = ['2026-01-26', '2025-11-21']
const emptyCapabilities = Object.freeze({ message: false, context: false })
const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value)
const hasText = capability => capability === true || (isRecord(capability) &&
  (Object.keys(capability).length === 0 || Object.hasOwn(capability, 'text')))

export function createMcpView(appVersion, updateContext) {
  const parent = window.parent
  const outstanding = new Map()
  const subscribers = new Set()
  let nextId = 0
  let origin
  let connecting
  let initialized = false
  let capabilities = emptyCapabilities
  let sizeObserver
  let lastSize = ''

  const post = message => parent.postMessage({ jsonrpc: '2.0', ...message }, origin && origin !== 'null' ? origin : '*')
  const notify = (method, params) => post({ method, params })

  function reportSize() {
    if (!initialized) return
    const root = document.documentElement
    const width = root.clientWidth
    const height = Math.ceil(Math.max(document.getElementById('root')?.getBoundingClientRect().height ?? 0,
      document.body?.scrollHeight ?? 0))
    const key = width + ':' + height
    if (key === lastSize || !height) return
    lastSize = key
    notify('ui/notifications/size-changed', { width, height })
  }

  function receive(event) {
    if (event.source !== parent || (origin !== undefined && origin !== event.origin)) return
    const frame = event.data
    if (!isRecord(frame) || frame.jsonrpc !== '2.0') return
    if (typeof frame.method === 'string') {
      if (!initialized) return
      if (frame.method === 'ui/notifications/host-context-changed' && isRecord(frame.params)) updateContext(frame.params)
      if (!Object.hasOwn(frame, 'id')) return
      switch (frame.method) {
        case 'ping':
          post({ id: frame.id, result: {} })
          break
        case 'ui/resource-teardown':
          post({ id: frame.id, result: {} })
          close()
          break
        default:
          post({ id: frame.id, error: { code: -32601, message: 'Method not available in this view' } })
      }
      return
    }
    const request = outstanding.get(frame.id)
    if (!request || Object.hasOwn(frame, 'result') === Object.hasOwn(frame, 'error')) return
    if (Object.hasOwn(frame, 'error')) request.reject(new Error(
      typeof frame.error?.message === 'string' ? frame.error.message : '宿主未能完成请求。'))
    else {
      if (request.method === 'ui/initialize') origin = event.origin
      request.resolve(frame.result)
    }
  }

  function close() {
    sizeObserver?.disconnect()
    window.removeEventListener('message', receive)
    for (const request of outstanding.values()) request.reject(new Error('资料页已经关闭。'))
    initialized = false
  }

  function rpc(method, params, { signal, timeout = 120_000 } = {}) {
    signal?.throwIfAborted()
    const id = ++nextId
    return new Promise((resolve, reject) => {
      const cleanup = () => {
        outstanding.delete(id)
        signal?.removeEventListener('abort', abort)
        clearTimeout(timer)
      }
      const fail = error => { cleanup(); reject(error) }
      const cancel = error => {
        if (method !== 'ui/initialize') notify('notifications/cancelled', { requestId: id })
        fail(error)
      }
      const abort = () => cancel(signal.reason ?? new DOMException('Cancelled', 'AbortError'))
      const timer = setTimeout(() => cancel(new Error('资料库请求超时，请重试。')), timeout)
      outstanding.set(id, { method, resolve: result => { cleanup(); resolve(result) }, reject: fail })
      signal?.addEventListener('abort', abort, { once: true })
      try { post({ id, method, params }) } catch (error) { fail(error) }
    })
  }

  function connect() {
    connecting ??= rpc('ui/initialize', {
      appInfo: { name: 'research-wiki', version: appVersion },
      appCapabilities: { availableDisplayModes: ['inline', 'fullscreen'] },
      protocolVersion: versions[0],
    }, { timeout: 12_000 }).then(result => {
      if (!isRecord(result) || !versions.includes(result.protocolVersion) || !isRecord(result.hostCapabilities)) {
        throw new Error('宿主返回了不兼容的 MCP Apps 握手。')
      }
      capabilities = Object.freeze({
        message: hasText(result.hostCapabilities.message),
        context: hasText(result.hostCapabilities.updateModelContext),
      })
      if (isRecord(result.hostContext)) updateContext(result.hostContext)
      initialized = true
      notify('ui/notifications/initialized', {})
      sizeObserver = new ResizeObserver(reportSize)
      sizeObserver.observe(document.getElementById('root'))
      sizeObserver.observe(document.documentElement)
      reportSize()
      for (const listener of subscribers) listener()
    }).catch(error => {
      connecting = undefined
      throw error
    })
    return connecting
  }

  async function share(method, capability, text) {
    await connect()
    if (!capabilities[capability]) throw new Error('当前宿主未提供这一对话操作，请复制后使用。')
    if (typeof text !== 'string' || !text.trim() || text.length > 16000) throw new Error('请选择一段较短的内容。')
    const content = [{ type: 'text', text }]
    const result = await rpc(method, capability === 'message' ? { role: 'user', content } : { content })
    if (result?.isError) throw new Error('宿主未接受此操作，请复制后使用。')
  }

  window.addEventListener('message', receive)
  window.addEventListener('pagehide', event => { if (!event.persisted) close() })
  return {
    async read(action, args, signal) {
      await connect()
      return rpc('tools/call', { name: 'wiki_query', arguments: { action, args } }, { signal })
    },
    collaboration: {
      getCapabilities: () => capabilities,
      subscribe(listener) {
        subscribers.add(listener)
        void connect().catch(() => {})
        return () => subscribers.delete(listener)
      },
      sendMessage: text => share('ui/message', 'message', text),
      addContext: text => share('ui/update-model-context', 'context', text),
      async openZotero(sourceId) {
        await connect()
        const result = await rpc('tools/call', {
          name: 'wiki_open_zotero', arguments: { source_id: sourceId },
        }, { timeout: 18_000 })
        const text = result.content?.find(item => item.type === 'text')?.text
        if (result.isError) throw new Error(text || '未能打开 Zotero。')
        if ((result.structuredContent ?? (text ? JSON.parse(text) : null))?.dispatched !== true) {
          throw new Error('未能打开 Zotero。')
        }
      },
    },
  }
}
