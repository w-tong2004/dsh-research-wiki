// The same request budget is used by navigation, previews, and original-text loading.
export function createWorkbench(React, request) {
  const { createElement: h, memo, useEffect, useRef, useState } = React
  const records = new Map()
  const queued = []
  const freshFor = 1800
  const maxRecords = 56
  let active = 0

  function ordered(value) {
    if (Array.isArray(value)) return value.map(ordered)
    if (!value || typeof value !== 'object') return value
    return Object.fromEntries(Object.keys(value).sort().filter(k => value[k] !== undefined).map(k => [k, ordered(value[k])]))
  }

  function requestKey(task) {
    return task ? JSON.stringify(ordered(task)) : ''
  }

  function recycle() {
    for (const [key, record] of records) {
      if (records.size <= maxRecords) break
      if (!record.promise) records.delete(key)
    }
  }

  function pump() {
    while (active < 3 && queued.length) {
      const item = queued.shift()
      active++
      Promise.resolve().then(() => request(...item.task)).then(value => {
        item.record.data = value
        item.record.error = ''
        item.record.updated = Date.now()
        item.resolve(value)
      }, error => {
        item.record.error = error?.message || String(error)
        item.reject(error)
      }).finally(() => {
        active--
        item.record.promise = null
        recycle()
        pump()
      })
    }
  }

  function load(task, { priority = 'normal', force = false } = {}) {
    const key = requestKey(task)
    const record = records.get(key) || { data: undefined, updated: 0, error: '', promise: null }
    records.delete(key)
    records.set(key, record)
    if (record.promise) {
      if (priority === 'normal') {
        const i = queued.findIndex(item => item.record === record)
        if (i > 0) queued.unshift(queued.splice(i, 1)[0])
      }
      return record.promise
    }
    if (!force && Date.now() - record.updated < freshFor) return Promise.resolve(record.data)
    if (priority === 'preview' && queued.length > 2) return Promise.resolve(record.data)
    record.error = ''
    record.promise = new Promise((resolve, reject) => {
      const job = { task, record, resolve, reject }
      if (priority === 'normal') queued.unshift(job)
      else queued.push(job)
    })
    pump()
    return record.promise
  }

  function useRequest(task, refresh) {
    const key = requestKey(task)
    const previous = useRef()
    const [, render] = useState(0)
    useEffect(() => {
      if (!key) return
      let live = true
      const force = previous.current?.key === key && previous.current.refresh !== refresh
      previous.current = { key, refresh }
      const finish = () => { if (live) render(n => n + 1) }
      load(task, { force }).then(finish, finish)
      return () => { live = false }
    }, [key, refresh])
    const value = records.get(key)
    return { data: value?.data, error: value?.error, pending: !!key && value?.data === undefined && !value?.error }
  }

  function read(action, args, signal) {
    if (signal?.aborted) return Promise.reject(signal.reason)
    const result = load([action, args])
    if (!signal) return result
    return new Promise((resolve, reject) => {
      const abort = () => reject(signal.reason)
      signal.addEventListener('abort', abort, { once: true })
      result.then(resolve, reject).finally(() => signal.removeEventListener('abort', abort))
    })
  }

  function useHoverPreview() {
    const timer = useRef()
    const cancel = () => clearTimeout(timer.current)
    useEffect(() => cancel, [])
    return task => {
      if (!task) return {}
      const warm = () => {
        cancel()
        timer.current = setTimeout(() => load(task, { priority: 'preview' }).catch(() => {}), 150)
      }
      return { onPointerEnter: warm, onPointerLeave: cancel, onFocus: warm, onBlur: cancel }
    }
  }

  const TopSearch = memo(function TopSearch({ formEvents, onSearch, inputRef, query }) {
    const [draft, setDraft] = useState('')
    useEffect(() => { if (query != null) setDraft(query) }, [query])
    const send = event => {
      event.preventDefault()
      const q = draft.trim()
      if (q) onSearch(q)
    }
    return h('div', { className: 'rw-toolbar-search' },
      h('form', { className: 'rw-search', role: 'search', ...formEvents(send) },
        h('input', { ref: inputRef, type: 'search', 'aria-label': '搜索经验库', placeholder: '搜索标题、证据或原文', value: draft,
          onChange: event => setDraft(event.target.value) }),
        h('button', { className: 'rw-btn', type: 'submit', disabled: !draft.trim() }, '搜索')),
      h('button', { className: 'rw-shortcut', type: 'button', onClick: () => inputRef.current?.focus(),
        'aria-label': '聚焦搜索（Ctrl 或 Command 加 K）' },
        h('kbd', null, 'Ctrl K')))
  })

  const directions = {
    sources: 'M4 4h6v7H4zm10 0h6v7h-6zM4 15h6v5H4zm10 0h6v5h-6z',
    differences: 'M5 6h14m-7 0v13m-7-7 3-6 3 6m2 0 3-6 3 6M8 19h8',
    lineage: 'M6 6l12 4M6 6l2 12m10-8L8 18M4 6h4m6 4h6M6 18h4',
    hub: 'M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
    cards: 'M4 9h13v11H4zm3-4h13v11M8 13h5',
    jobs: 'M7 5H4v15h16V5h-3M9 4h6v4H9zm-1 8 2 2 5-4m-7 7h8',
    more: 'M5 12h.01M12 12h.01M19 12h.01',
  }
  function Icon({ name }) {
    return h('svg', { className:'rw-nav-icon', viewBox:'0 0 24 24', width:18, height:18,
      fill:'none', stroke:'currentColor', strokeWidth:1.6, strokeLinecap:'round', strokeLinejoin:'round', 'aria-hidden':true },
    h('path', { d:directions[name] }))
  }

  function Skeleton({ route }) {
    return h('div', { className: 'rw-skeleton', 'data-shape': route.screen, role: 'status' },
      h('span', { className: 'rw-sr-only' }, '正在读取本地经验库…'),
      ...[0, 1, 2, 3].map(i => h('div', { key: i, 'aria-hidden': true }, h('span'), h('span'))))
  }

  return { requestKey, useRequest, read, useHoverPreview, TopSearch, Icon, Skeleton }
}
