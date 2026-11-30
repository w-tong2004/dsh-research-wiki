// The browser build wraps this factory in the Harness client module loader.
export function createResearchWikiClient(React, createWikiView) {
  const panelId = 'research-wiki'

  function WikiIcon({ size = 18 }) {
    return React.createElement('svg', {
      width: size, height: size, viewBox: '0 0 24 24', fill: 'none',
      stroke: 'currentColor', strokeWidth: 1.7, strokeLinecap: 'round',
      strokeLinejoin: 'round', 'aria-hidden': true,
    },
      React.createElement('path', { d: 'M12 6.4C9 4.6 5.7 4.1 2.7 4.6v14c3.4-.5 6.6.1 9.3 1.8 2.7-1.7 5.9-2.3 9.3-1.8v-14c-3-.5-6.3 0-9.3 1.8Zm0 0v14' }),
    )
  }

  function apply(ctx) {
    async function request(action, args = {}, signal) {
      const response = await ctx.connection.rpc.call('/api', 'research-wiki/read', { action, args }, signal)
      if (!response.ok) throw new Error(response.error?.message || '研究经验库暂时无法读取。')
      return response.value
    }

    async function control(operation, fields = {}) {
      const sessionId = ctx.uiSession.adapter.current.getSnapshot().key
      if (!sessionId && operation !== 'pause') throw new Error('请先打开一个可写的 Harness 会话。')
      const response = await ctx.connection.rpc.call('/api', 'research-wiki/control', { operation, ...(sessionId ? { sessionId } : {}), ...fields })
      if (!response.ok) throw new Error(response.error?.message || '任务操作失败。')
      return response.value
    }
    async function openZotero(sourceId) {
      const response = await ctx.connection.rpc.call('/api', 'research-wiki/open-zotero', { source_id: sourceId })
      if (!response.ok) throw new Error(response.error?.message || '未能打开 Zotero。')
      return response.value
    }
    const WikiView = createWikiView(React, request, control, { collaboration: { openZotero } })
    ctx.slots.inject('main', () =>
      ctx.slots.register({ name: 'main', key: panelId }, WikiView))
    ctx.slots.inject('sidebar.panellist', () =>
      ctx.slots.register({ name: 'sidebar.panellist', id: panelId, order: 25, label: () => '研究经验库' }, WikiIcon))
  }

  return { inject: ['slots', 'connection', 'uiSession'], apply }
}
