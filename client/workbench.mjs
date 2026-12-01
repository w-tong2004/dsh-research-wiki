// The same request budget is used by navigation, previews, and original-text loading.
export function createWorkbench(React, request) {
  const { useEffect, useRef, useState } = React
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

  return { useRequest, read }
}
