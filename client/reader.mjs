const READER_CHARS = 9000
const readerNumber = new Intl.NumberFormat('zh-CN')
const readerDirections = { positive: '正向', negative: '反向', neutral: '中性', unclear: '方向待定' }
const readerReferenceIssues = { source_updated: '来源已有更新', evidence_review_downgraded: '证据需重新评估', entry_missing: '原条目已不可用', entry_changed: '原条目已变化' }
const readerConditions = { dataset_or_task: '数据或任务', metric: '指标', baseline: '基线', budget: '预算' }
const readerAssessments = { match: '可比', different: '不同', unknown: '未知', not_applicable: '不适用' }
const readerReviewStates = { supported: '引文支持', unreviewed: '尚未复核', contradicted: '引文反驳', insufficient: '证据不足' }
const readerIndex = offset => Math.floor(Math.max(0, offset) / READER_CHARS)
const readerRange = (a, b) => readerNumber.format(a) + ' – ' + readerNumber.format(b)

// SQLite offsets are Unicode code points. DOM offsets must be converted before looking up excerpts.
function readerParts(chunk, hit) {
  const points = Array.from(chunk.content)
  const textEnd = chunk.offset + points.length
  const proposed = (chunk.page_ranges || []).map(range => range.start).filter(offset => offset > chunk.offset && offset < textEnd)
  const cuts = [...new Set([chunk.offset, ...proposed, textEnd])].sort((a, b) => a - b)
  const quote = hit?.text ? Array.from(hit.text) : []
  const groups = []
  for (let i = 0; i + 1 < cuts.length; i++) {
    const [start, end] = [cuts[i], cuts[i + 1]]
    const slice = (a, b) => points.slice(a - chunk.offset, b - chunk.offset).join('')
    const page = (chunk.page_ranges || []).find(range => range.start <= start && start < range.end)
    const overlapStart = Math.max(start, hit?.start ?? Infinity)
    const overlapEnd = Math.min(end, (hit?.start ?? Infinity) + quote.length)
    const exact = overlapStart < overlapEnd && slice(overlapStart, overlapEnd) ===
      quote.slice(overlapStart - hit.start, overlapEnd - hit.start).join('')
    if (exact) {
      groups.push({ start, page, before: slice(start, overlapStart), mark: slice(overlapStart, overlapEnd),
        after: slice(overlapEnd, end), anchor: hit.start >= start && hit.start < end })
    } else if (hit?.start >= start && hit.start < end) {
      groups.push({ start, page, before: slice(start, hit.start), after: slice(hit.start, end), anchor: true })
    } else {
      groups.push({ start, page, before: slice(start, end) })
    }
  }
  return groups
}

function readerSelection(viewport, windows, total, revision, selection = viewport?.ownerDocument.getSelection()) {
  if (!selection || selection.isCollapsed || !selection.rangeCount) return null
  const selected = selection.getRangeAt(0)
  function locate(container, offset) {
    const raw = (container.nodeType === 1 ? container : container.parentElement)?.closest('[data-reader-offset]')
    if (!raw || !viewport.contains(raw)) return null
    const prefix = viewport.ownerDocument.createRange()
    prefix.selectNodeContents(raw)
    prefix.setEnd(container, offset)
    return Number(raw.dataset.readerOffset) + Array.from(prefix.toString()).length
  }
  const start = locate(selected.startContainer, selected.startOffset)
  const end = locate(selected.endContainer, selected.endOffset)
  if (start == null || end == null || start >= end || end > total || end - start > 12000) return null
  const excerpts = []
  for (let index = readerIndex(start); index <= readerIndex(end - 1); index++) {
    const chunk = windows.get(index)
    if (!chunk || chunk.digest !== revision) return null
    const from = Math.max(0, start - chunk.offset)
    const to = Math.min(chunk.end_offset, end) - chunk.offset
    excerpts.push(Array.from(chunk.content).slice(from, to).join(''))
  }
  const text = excerpts.join('')
  return text.trim() ? { start, end, text } : null
}

export function createReaderViews(React, { request, share, button, badge }) {
  const { createElement: h, useEffect, useLayoutEffect, useMemo, useRef, useState } = React

  function Reader({ route, navigate, related, zotero }) {
    const { name, digest: routeDigest, label } = route
    const origin = Math.max(0, route.hitStart ?? route.offset ?? 0)
    const first = readerIndex(origin)
    const [doc, setDoc] = useState(null)
    const [windows, setWindows] = useState(new Map())
    const [heights, setHeights] = useState({})
    const [measure, setMeasure] = useState(0)
    const [frame, setFrame] = useState({ top: 0, height: 620 })
    const [epoch, setEpoch] = useState(0)
    const [outline, setOutline] = useState(null)
    const [evidence, setEvidence] = useState(null)
    const [excerptsOffset, setExcerptsOffset] = useState(null)
    const [evidenceLoading, setEvidenceLoading] = useState(false)
    const [errors, setErrors] = useState({})
    const [side, setSide] = useState('')
    const [hit, setHit] = useState({ start: origin, text: route.hitText })
    const [excerpt, setExcerpt] = useState(null)
    const [feedback, setFeedback] = useState('')
    const [page, setPage] = useState(null)
    const activeJump = useRef(origin)
    const viewport = useRef(null)
    const wanted = useRef(new Set())
    const lifetime = useRef(null)
    const animation = useRef(0)
    const batch = useRef(new Set())

    const onScroll = event => {
      const el = event.currentTarget
      if (animation.current) return
      animation.current = requestAnimationFrame(() => {
        animation.current = 0
        setFrame({ top: el.scrollTop, height: el.clientHeight || 620 })
        const point = el.getBoundingClientRect().top + 82
        const marker = [...el.querySelectorAll('[data-reader-page]')].reverse().find(item => item.getBoundingClientRect().top <= point)
        setPage(marker ? Number(marker.dataset.readerPage) : null)
      })
    }

    useEffect(() => {
      const controller = new AbortController()
      lifetime.current = controller
      batch.current = new Set()
      activeJump.current = origin
      setDoc(null)
      setWindows(new Map())
      setHeights({})
      setOutline(null)
      setEvidence(null)
      setExcerptsOffset(null)
      setEvidenceLoading(false)
      setErrors({})
      setExcerpt(null)
      setPage(null)
      const offset = first * READER_CHARS
      request('read', { source_id: name, ...(routeDigest ? { digest: routeDigest } : {}), offset, limit: READER_CHARS }, controller.signal)
        .then(result => {
          if (controller.signal.aborted) return
          if (!result?.digest || result.offset !== offset || (routeDigest && result.digest !== routeDigest)) throw new Error('原文版本或位置已变化，请重新打开资料。')
          setDoc({ digest: result.digest, total: result.total_length, snapshot: result.snapshot, title: result.title || label || name, kind:result.kind || route.kind })
          setWindows(new Map([[first, result]]))
          setFrame({ top: first * 1900, height: 620 })
          const readOutline = request('sections', { source_id: name, digest: result.digest }, controller.signal)
          readOutline.then(value => {
            if (!controller.signal.aborted) setOutline(value.sections || [])
          }).catch(() => { if (!controller.signal.aborted) setOutline([]) })
          loadEvidence({ revision: result.digest, signal: controller.signal, offset: 0 })
        }).catch(error => { if (!controller.signal.aborted) setErrors({ initial: String(error.message || error) }) })
      return () => { controller.abort(); cancelAnimationFrame(animation.current); animation.current = 0 }
    }, [name, routeDigest, origin, epoch])

    function loadEvidence({ revision, signal, offset }) {
      setEvidenceLoading(true)
      request('page', { page_type: 'source', name, limit: 60, offset }, signal)
        .then(result => {
          if (signal.aborted) return
          const entries = (result.entries || []).filter(item => !item.digest || item.digest === revision)
          setEvidence(previous => offset ? [...(previous || []), ...entries] : entries)
          setExcerptsOffset(result.next_offset ?? null)
        }).catch(() => {
          if (!signal.aborted && offset === 0) setEvidence([])
        }).finally(() => { if (!signal.aborted) setEvidenceLoading(false) })
    }

    const count = doc ? Math.max(1, Math.ceil(doc.total / READER_CHARS)) : 0
    const layout = useMemo(() => {
      const positions = [0]
      for (let index = 0; index < count; index++) {
        const expected = index + 1 === count ? Math.max(180, 1900 * (doc.total - index * READER_CHARS) / READER_CHARS) : 1900
        positions.push(positions[index] + (heights[index] || expected))
      }
      return positions
    }, [count, doc?.total, heights])
    const findWindow = offset => {
      const i = layout.findIndex(position => position > offset)
      return i < 0 ? Math.max(0, count - 1) : Math.max(0, i - 1)
    }
    const anchorWindow = activeJump.current == null ? null : Math.min(count - 1, readerIndex(activeJump.current))
    const visible = anchorWindow ?? findWindow(frame.top + 34)
    const endVisible = anchorWindow ?? findWindow(frame.top + Math.max(50, frame.height - 35))
    const startWindow = Math.max(0, visible - 1)
    const endWindow = Math.min(count - 1, Math.max(visible, endVisible) + 1, visible + 4)
    const indexes = doc ? Array.from({ length: endWindow - startWindow + 1 }, (_, i) => startWindow + i) : []
    wanted.current = new Set(indexes)

    useEffect(() => {
      if (!doc) return
      for (const index of [visible, ...indexes.filter(index => index !== visible)]) {
        if (windows.has(index) || errors[index] || batch.current.has(index)) continue
        batch.current.add(index)
        const signal = lifetime.current.signal
        const pending = batch.current
        const offset = index * READER_CHARS
        request('read', { source_id: name, digest: doc.digest, offset, limit: READER_CHARS }, signal).then(result => {
          if (signal.aborted) return
          if (result?.digest !== doc.digest || result.offset !== offset) throw new Error('旧版原文已不可用。')
          if (result.snapshot === 'published') setDoc(previous => previous.snapshot === 'published' ?
            previous : { ...previous, snapshot: 'published' })
          setWindows(previous => {
            const next = new Map(previous)
            next.set(index, result)
            if (next.size > 12) {
              for (const key of next.keys()) {
                if (!wanted.current.has(key)) next.delete(key)
                if (next.size <= 12) break
              }
            }
            return next
          })
        }).catch(error => {
          if (!signal.aborted) setErrors(previous => ({ ...previous, [index]: String(error.message || error) }))
        }).finally(() => pending.delete(index))
      }
    }, [doc, visible, startWindow, endWindow, errors, windows])

    useLayoutEffect(() => {
      const el = viewport.current
      if (!el) return
      const measured = {}
      let adjustment = 0
      for (const chunk of el.querySelectorAll('[data-reader-window][data-loaded]')) {
        const index = Number(chunk.dataset.readerWindow)
        const height = Math.max(1, chunk.getBoundingClientRect().height)
        const delta = height - (layout[index + 1] - layout[index])
        if (Math.abs(delta) <= 1) continue
        measured[index] = height
        if (index < visible) adjustment += delta
      }
      if (Object.keys(measured).length) setHeights(previous => ({ ...previous, ...measured }))
      if (activeJump.current == null) {
        if (adjustment) {
          el.scrollTop = Math.max(0, el.scrollTop + adjustment)
          setFrame({ top: el.scrollTop, height: el.clientHeight || 620 })
        }
        return
      }
      const index = Math.min(count - 1, readerIndex(activeJump.current))
      if (!windows.has(index)) {
        if (layout[index] != null) el.scrollTop = layout[index]
        return
      }
      const chunk = el.querySelector('[data-reader-window="' + index + '"]')
      const target = chunk?.querySelector('[data-reader-anchor]') || chunk
      if (!target) return
      const position = target.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop
      const smooth = el.scrollTop > 0 && Math.abs(position - el.scrollTop) < el.clientHeight * 1.5 &&
        !globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      activeJump.current = null
      if (smooth) el.scrollTo({ top: Math.max(0, position - 18), behavior: 'smooth' })
      else { el.scrollTop = Math.max(0, position - 18); setFrame({ top: el.scrollTop, height: el.clientHeight || 620 }) }
    }, [count, layout, hit, windows, startWindow, endWindow, measure])

    useEffect(() => {
      const el = viewport.current
      if (!el || typeof ResizeObserver !== 'function') return
      const observer = new ResizeObserver(() => setMeasure(value => value + 1))
      for (const item of el.querySelectorAll('[data-reader-window][data-loaded]')) observer.observe(item)
      return () => observer.disconnect()
    }, [startWindow, endWindow, windows])

    useEffect(() => {
      const owner = viewport.current?.ownerDocument
      if (!owner || !doc) return
      const detect = () => setExcerpt(readerSelection(viewport.current, windows, doc.total, doc.digest))
      owner.addEventListener('selectionchange', detect)
      return () => owner.removeEventListener('selectionchange', detect)
    }, [doc, windows])

    function goTo(offset, text) {
      const exact = Math.max(0, Math.min(doc.total - 1, offset))
      activeJump.current = exact
      setHit({ start: exact, text })
      setPage(null)
      setFrame({ top: layout[readerIndex(exact)] || 0, height: viewport.current?.clientHeight || 620 })
      setSide('')
    }

    async function addExcerpt(item) {
      const marked = item?.evidence ? {
        start: item.evidence_start, end: item.evidence_start + Array.from(item.evidence).length, text: item.evidence,
      } : excerpt
      if (!marked) return
      try {
        await share?.('《' + doc.title + '》\n原文字符 ' + readerRange(marked.start, marked.end) + '（版本 ' + doc.digest.slice(0, 12) + '）\n\n' + marked.text, 'context')
        setFeedback('已处理所选原文')
      } catch (error) { setFeedback(String(error.message || error)) }
    }

    if (!doc) return errors.initial ? h('div', { className: 'rw-empty' },
      h('p', { role: 'alert' }, errors.initial), button('重试', () => setEpoch(value => value + 1))) :
      h('div', { className: 'rw-reader-skeleton', role: 'status', 'aria-label': '正在读取原文' },
        ...[0, 1, 2, 3].map(key => h('i', { key })))
    const shown = windows.get(visible)
    const physical = shown?.page_ranges?.find(range => range.page === page) || shown?.page_ranges?.[0]
    const range = physical || (shown ? { start: shown.offset, end: shown.end_offset } : { start: 0, end: 0 })
    const nearby = evidence?.filter(item => item.evidence_start >= range.start && item.evidence_start < range.end)
    const contents = (outline || []).filter(item => item.start != null)
    const currentSection = [...contents].reverse().find(item => item.start <= range.start) || contents[0]

    return h('section', { className: 'rw-reader', 'data-side': side, 'aria-label': '原文阅读器' },
      h('div', { className: 'rw-reader-tools' },
        button('来源目录', () => setSide(value => value === 'outline' ? '' : 'outline'), 'rw-chip rw-reader-toggle', { 'aria-pressed': side === 'outline' }),
        button('关联证据', () => setSide(value => value === 'evidence' ? '' : 'evidence'), 'rw-chip rw-reader-toggle', { 'aria-pressed': side === 'evidence' }),
        button('提炼进度', () => navigate({ screen: 'progress', name, label: doc.title }), 'rw-chip'),
        doc.snapshot === 'published' && button('阅读最新原文', () => navigate({ screen: 'passage', name, label: doc.title }), 'rw-chip'),
        zotero,
        share && excerpt && button('附加或复制选中原文', () => addExcerpt(), 'rw-btn', { onMouseDown: e => e.preventDefault() }),
        feedback && h('span', { className: 'rw-meta', role: 'status' }, feedback)),
      doc.snapshot === 'published' && h('p', { className: 'rw-index-note' }, '正在阅读已发布的旧版原文。'),
      h('div', { className: 'rw-reader-layout' },
        h('aside', { className: 'rw-reader-side rw-reader-outline', 'aria-label': '来源目录' },
          h('h3', null, '来源目录'),
          contents.length ? contents.map(item => h('button', {
            type: 'button', key: item.ordinal, className: 'rw-reader-section',
            style: { '--rw-depth': Math.min(4, Math.max(0, (item.level || 1) - 1)) },
            'aria-current': currentSection?.ordinal === item.ordinal ? 'location' : undefined,
            onClick: () => goTo(item.start),
          }, h('span', null, item.title), item.start_page && h('small', null, '第 ' + item.start_page + ' 页'))) :
            h('p', { className: 'rw-meta' }, outline ? '这份资料没有可用目录。' : '正在读取目录…')),
        h('div', { className: 'rw-reader-center' },
          h('div', { className: 'rw-reader-pagebar' },
            h('span', { className: 'rw-meta' }, shown ? '原文字符 ' + readerRange(shown.offset, shown.end_offset) : '正在加载原文…'),
            h('span', { className: 'rw-meta' }, physical ? 'PDF 第 ' + physical.page + ' 页' : '共 ' + readerNumber.format(doc.total) + ' 个字符')),
          h('div', { className: 'rw-reader-scroll', tabIndex: 0, 'aria-label': '连续原文', ref: viewport, onScroll },
            h('div', { style: { height: layout[startWindow] } }),
            ...indexes.map(index => {
              const chunk = windows.get(index)
              const slots = { key: index, 'data-reader-window': index }
              if (!chunk) return h('div', { ...slots, className: 'rw-reader-placeholder', style: { height: layout[index + 1] - layout[index] } },
                errors[index] ? h(React.Fragment, null, h('p', { role: 'alert' }, errors[index]), button('重试这一段', () => setErrors(previous => {
                  const next = { ...previous }; delete next[index]; return next
                }))) : h('i', { 'aria-label': '正在读取片段' }))
              return h('div', { ...slots, 'data-loaded': '', className: 'rw-reader-window' },
                h('div', { 'data-reader-offset': chunk.offset, className: 'rw-reader-raw' },
                  ...readerParts(chunk, hit).map(part => h('span', {
                    key: part.start, 'data-reader-page': part.page?.page, className: 'rw-reader-part',
                  }, part.before, (part.anchor || part.mark) && h(part.mark ? 'mark' : 'span',
                    { 'data-reader-anchor': part.anchor ? '' : undefined, className: part.mark ? 'rw-reader-highlight' : 'rw-reader-anchor' }, part.mark), part.after))))
            }),
            h('div', { style: { height: layout[count] - layout[endWindow + 1] + (count > 1 ? Math.max(0, frame.height - 32) : 0) } })),
          h('nav', { className: 'rw-reader-foot', 'aria-label': '原文位置' },
            button('上一段', () => goTo((visible - 1) * READER_CHARS), 'rw-btn', { disabled: visible === 0 }),
            h('span', { className: 'rw-meta' }, (visible + 1) + ' / ' + count),
            button('下一段', () => goTo((visible + 1) * READER_CHARS), 'rw-btn', { disabled: visible + 1 >= count }))),
        h('aside', { className: 'rw-reader-side rw-reader-evidence', 'aria-label': '关联证据' },
          related?.(doc),
          h('h3', null, physical ? '本页证据' : '本段证据'),
          nearby?.length ? nearby.map(item => h('article', { key: item.ordinal, className: 'rw-reader-citation' },
            badge(item.review_status),
            h('button', { type: 'button', className: 'rw-link', onClick: () => goTo(item.evidence_start, item.evidence) }, item.claim || '定位引文'),
            item.evidence && h('blockquote', null, item.evidence),
            share && item.evidence && button('附加或复制引文', () => addExcerpt(item), 'rw-link'))) :
            h('p', { className: 'rw-meta' }, evidence ? '这里没有已保存的证据。' : '正在读取证据…'),
          excerptsOffset != null && button('加载更多证据', () => loadEvidence({ revision: doc.digest, signal: lifetime.current.signal, offset: excerptsOffset }), 'rw-link', { disabled: evidenceLoading }))))
  }

  function Difference({ data, openAnchor, evidenceCard }) {
    const [feedback, setFeedback] = useState('')
    const refs = [...(data.entries || [])].sort((left, right) => {
      const order = { positive: 0, negative: 1, neutral: 2, unclear: 3 }
      return (order[left.direction] ?? 4) - (order[right.direction] ?? 4)
    })
    async function shareDifference() {
      try {
        const lines = [data.title, data.reason, ...Object.entries(data.conditions || {}).map(([k, v]) =>
          readerConditions[k] + ' · ' + readerAssessments[v.assessment] + ' · ' + v.detail)]
        for (const { entry, direction } of refs) if (entry) {
          lines.push([readerDirections[direction], entry.title, entry.evidence_page != null ? 'PDF 第 ' + entry.evidence_page + ' 页' : '', entry.evidence].filter(Boolean).join(' · '))
        }
        await share?.(lines.filter(Boolean).join('\n\n'), 'context')
        setFeedback('已处理分歧记录')
      } catch (error) { setFeedback(String(error.message || error)) }
    }
    return h('section', { className: 'rw-reader-data-pane', 'aria-label': '论文分歧对照' },
      h('div', { className: 'rw-article-head' }, badge(data.effective_status || data.status),
        data.stale && h('span', { className: 'rw-meta' }, '引用已变化，需重新核对'),
        share && button('附加或复制分歧记录', shareDifference, 'rw-link'),
        feedback && h('span', { role: 'status', className: 'rw-meta' }, feedback)),
      h('p', { className: 'rw-reason rw-diff-reason' }, data.reason),
      h('h3', { className: 'rw-section-title' }, '实验条件对照'),
      h('dl', { className: 'rw-condition-matrix' }, ...Object.entries(readerConditions).map(([key, label]) => {
        const cell = data.conditions?.[key]
        return h('div', { key }, h('dt', null, label),
          h('dd', null, h('span', { className: 'rw-condition-color', 'data-condition': cell?.assessment || 'unknown' },
            readerAssessments[cell?.assessment] || '未知'), cell?.detail && h('p', null, cell.detail)))
      })),
      h('h3', { className: 'rw-section-title' }, '双方证据'),
      h('div', { className: 'rw-diff-columns' }, ...refs.map(ref => h('section', {
        key: JSON.stringify([ref.source_id, ref.digest, ref.ordinal]), className: 'rw-diff-side', 'data-direction': ref.direction,
      }, h('h4', null, readerDirections[ref.direction] || '方向待定'),
      ref.issue && h('p', { className: 'rw-meta' }, readerReferenceIssues[ref.issue] || ref.issue),
      ref.entry ? h(React.Fragment, null, evidenceCard(ref.entry),
        ref.entry.evidence_start != null && button('定位这一侧原文', () => openAnchor(ref.entry), 'rw-btn')) :
        h('p', { className: 'rw-meta' }, '原证据不可用 · 版本 ' + (ref.digest || '').slice(0, 12))))))
  }

  function Compare({ data, openAnchor, evidenceCard }) {
    const [status, setStatus] = useState('')
    const [group, setGroup] = useState(false)
    const [sort, setSort] = useState({ column: 'title', direction: 1 })
    const [active, setActive] = useState(null)
    const cols = [['title','来源'], ['method','方法'], ['claim','核心发现'], ['condition','实验条件'],
      ['review_status','复核状态'], ['evidence_page','页码']]
    const shown = (data.entries || []).filter(row => !status || (row.review_status || 'unreviewed') === status)
    const key = row => JSON.stringify([row.source_id, row.digest, row.ordinal])
    const selected = shown.find(row => key(row) === active)
    const compare = new Intl.Collator('zh-CN', { numeric: true })
    shown.sort((left, right) => (group ? compare.compare(left.method || '', right.method || '') : 0) ||
      sort.direction * compare.compare(String(left[sort.column] ?? ''), String(right[sort.column] ?? '')))
    function changeSort(column) {
      setSort(previous => ({ column, direction: previous.column === column ? -previous.direction : 1 }))
    }
    const segments = []
    let previousGroup = null
    for (const row of shown) {
      const method = row.method || '未标注方法'
      if (!segments.length || (group && previousGroup !== method)) {
        segments.push({ method, rows: [] })
        previousGroup = method
      }
      segments.at(-1).rows.push(h('tr', { key: key(row), 'data-selected': key(row) === active ? '' : undefined, onClick: () => setActive(key(row)) },
        h('td', null, button(row.title || row.source_id, () => setActive(key(row)), 'rw-link', { 'aria-pressed': key(row) === active })),
        h('td', null, row.method || '—'), h('td', null, row.claim || '—'), h('td', null, row.condition || '—'),
        h('td', null, badge(row.review_status || 'unreviewed')), h('td', null, row.evidence_page ?? '—')))
    }
    return h('section', { className: 'rw-reader-data-pane', 'aria-label': '多来源对照' },
      h('div', { className: 'rw-compare-controls' },
        h('p', { className: 'rw-meta' }, '关联 ' + data.source_count + ' 个来源 · 当前显示 ' + shown.length + ' 条证据' + (data.truncated ? '（部分结果）' : '')),
        h('label', null, '复核状态 ', h('select', { value: status, onChange: e => setStatus(e.target.value) },
          h('option', { value: '' }, '全部'), ...Object.entries(readerReviewStates).map(([value, label]) => h('option', { key: value, value }, label)))),
        h('label', null, h('input', { type: 'checkbox', checked: group, onChange: e => setGroup(e.target.checked) }), ' 按方法分组')),
      h('div', { className: 'rw-compare-layout', 'data-inspector': selected ? '' : undefined },
        shown.length ? h('div', { className: 'rw-compare-scroll', role: 'region', 'aria-label': '多来源对照表', tabIndex: 0 },
          h('table', { className: 'rw-compare-table' }, h('thead', null, h('tr', null, ...cols.map(([key, label]) =>
            h('th', { key, scope: 'col', 'aria-sort': sort.column === key ? (sort.direction === 1 ? 'ascending' : 'descending') : undefined },
              button(label, () => changeSort(key), 'rw-link'), sort.column === key && h('span', { 'aria-hidden': true }, sort.direction === 1 ? ' ↑' : ' ↓'))))),
          ...segments.map(({ method, rows }, index) => h('tbody', { key: method + index },
            group && h('tr', { className: 'rw-compare-group' }, h('th', { colSpan: cols.length, scope: 'rowgroup' }, method)), ...rows)))) :
          h('p', { className: 'rw-empty' }, '没有符合筛选条件的证据。'),
        selected && h('aside', { className: 'rw-compare-inspector', 'aria-label': '选中证据' },
          h('div', { className: 'rw-article-head' }, h('h3', null, '选中证据'), button('关闭证据', () => setActive(null), 'rw-link')),
          evidenceCard(selected), selected.evidence_start != null && button('定位原文', () => openAnchor(selected), 'rw-btn'))))
  }
  return { Reader, Difference, Compare }
}

export const readerStyles = `
.rw-reader { container-type:inline-size; container-name:rw-reader; min-width:0; }
.rw-reader-data-pane { container-type:inline-size; container-name:rw-reader-data; min-width:0; }
.rw-reader-tools,.rw-reader-pagebar,.rw-reader-foot,.rw-compare-controls { display:flex; align-items:center; flex-wrap:wrap; gap:8px 12px; }
.rw-reader-tools { margin-bottom:12px; }
.rw-reader-tools .rw-reader-toggle { display:none; }
.rw-reader-layout { display:grid; grid-template-columns:minmax(130px,176px) minmax(0,1fr) minmax(155px,200px); gap:12px; align-items:start; }
.rw-reader-side,.rw-reader-center,.rw-compare-inspector { min-width:0; border:1px solid var(--rw-line); border-radius:12px; background:var(--rw-paper); }
.rw-reader-side { display:grid; gap:9px; padding:12px; max-height:min(68vh,780px); overflow-y:auto; }
.rw-reader-side h3 { font-size:13px; }
.rw-reader-section { display:block; border:0; border-radius:7px; padding:6px 7px; padding-inline-start:calc(7px + var(--rw-depth) * 9px); background:transparent; text-align:start; width:100%; line-height:1.4; overflow-wrap:anywhere; }
.rw-reader-section:hover,.rw-reader-section[aria-current] { background:var(--rw-wash); color:var(--rw-accent); }
.rw-reader-section small { display:block; color:var(--rw-muted); margin-top:2px; }
.rw-reader-pagebar,.rw-reader-foot { justify-content:space-between; padding:8px 12px; }
.rw-reader-pagebar { border-bottom:1px solid var(--rw-line); }
.rw-reader-foot { border-top:1px solid var(--rw-line); }
.rw-reader-scroll { height:clamp(240px,62vh,710px); overflow:auto; overflow-anchor:none; overscroll-behavior:contain; scroll-padding:20px; }
.rw-reader-window { padding:0 clamp(13px,4cqw,42px); }
.rw-reader-window:first-of-type { padding-top:12px; }
.rw-reader-raw { font:16px/1.83 "Crimson Text","STIX Two Text",Georgia,"Noto Serif CJK SC","Songti SC",serif; overflow-wrap:anywhere; white-space:pre-wrap; }
.rw-reader-part { display:inline; }
.rw-reader-highlight { color:var(--rw-ink); background:light-dark(#ffe29a,#766023); border-radius:3px; animation:rw-reader-flash .8s ease-out 1; }
.rw-reader-anchor { display:inline-block; width:0; height:1em; vertical-align:baseline; }
@keyframes rw-reader-flash { from { box-shadow:0 0 0 4px color-mix(in srgb,currentColor 35%,transparent); } to { box-shadow:0 0 0 0 transparent; } }
@media (prefers-reduced-motion:reduce) { .rw-reader-highlight { animation:none; } }
.rw-reader-citation { display:grid; gap:6px; border-top:1px solid var(--rw-line); padding-block:8px; }
.rw-reader-citation .rw-link { text-align:start; }
.rw-reader-citation blockquote { color:var(--rw-muted); font-size:12px; border-inline-start:2px solid var(--rw-line); padding-inline-start:8px; display:-webkit-box; -webkit-line-clamp:5; -webkit-box-orient:vertical; overflow:hidden; }
.rw-reader-placeholder { padding:12px; }
.rw-reader-skeleton { display:grid; gap:11px; min-height:132px; padding:14px; }
.rw-reader-placeholder i,.rw-reader-skeleton i { display:block; height:12px; border-radius:6px; background:var(--rw-wash); }
.rw-reader-skeleton i:nth-child(even) { width:76%; }
.rw-condition-matrix { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; }
.rw-condition-matrix > div { border:1px solid var(--rw-line); border-radius:9px; padding:10px; }
.rw-condition-matrix dt { font-size:12px; color:var(--rw-muted); margin-bottom:5px; }
.rw-condition-matrix dd p { margin-block-start:4px; }
.rw-condition-color { display:inline-flex; padding:1px 6px; border-radius:5px; font-size:12px; background:var(--rw-wash); font-weight:600; }
[data-condition="match"] { color:light-dark(#155948,#99e8cc); background:light-dark(#e0f5ed,#19372f); }
[data-condition="different"] { color:light-dark(#89482a,#ffc0a0); background:light-dark(#feece1,#432e26); }
.rw-diff-reason { margin-block:8px 15px !important; }
.rw-diff-columns { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; align-items:start; }
.rw-diff-side { min-width:0; border:1px solid var(--rw-line); border-inline-start:3px solid var(--rw-line); border-radius:9px; padding:10px; }
.rw-diff-side[data-direction="positive"] { border-inline-start-color:light-dark(#2e7867,#83cbb7); }
.rw-diff-side[data-direction="negative"] { border-inline-start-color:light-dark(#a8522f,#ed9c78); }
.rw-diff-side .rw-evidence,.rw-compare-inspector .rw-evidence { padding-inline:0; margin-block:5px; min-width:0; }
.rw-compare-controls { margin-bottom:10px; }
.rw-compare-controls label { white-space:nowrap; }
.rw-compare-controls select { max-width:100%; color:var(--rw-ink); background:var(--rw-paper); border:1px solid var(--rw-line); border-radius:6px; padding:3px; }
.rw-compare-layout { display:grid; gap:10px; }
.rw-compare-layout[data-inspector] { grid-template-columns:minmax(0,1fr) minmax(160px,30%); }
.rw-compare-scroll { overflow:auto; border:1px solid var(--rw-line); border-radius:10px; max-height:61vh; }
.rw-compare-table { border-collapse:collapse; width:100%; min-width:550px; text-align:start; font-size:13px; }
.rw-compare-table th,.rw-compare-table td { padding:8px 10px; text-align:start; vertical-align:top; border-bottom:1px solid var(--rw-line); }
.rw-compare-table thead { position:sticky; top:0; background:var(--rw-paper); }
.rw-compare-table tbody tr:not(.rw-compare-group) { cursor:pointer; }
.rw-compare-table tbody tr:nth-child(even),.rw-compare-group,.rw-compare-table tbody tr:hover,.rw-compare-table tr[data-selected] { background:var(--rw-wash); }
.rw-compare-table td:last-child { white-space:nowrap; }
.rw-compare-inspector { padding:10px; align-self:start; max-height:61vh; overflow-y:auto; }
@container rw-reader (max-width:760px) {
  .rw-reader-tools .rw-reader-toggle { display:inline-flex; }
  .rw-reader-layout { grid-template-columns:minmax(0,1fr); }
  .rw-reader-side { display:none; max-height:180px; }
  .rw-reader[data-side="outline"] .rw-reader-outline,.rw-reader[data-side="evidence"] .rw-reader-evidence { display:grid; order:-1; }
}
@container rw-reader-data (max-width:640px) {
  .rw-condition-matrix { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .rw-diff-columns,.rw-compare-layout[data-inspector] { grid-template-columns:minmax(0,1fr); }
  .rw-compare-inspector { order:-1; }
}
`
