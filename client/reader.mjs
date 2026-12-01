const READER_CHARS = 9000
const readerNumber = new Intl.NumberFormat('zh-CN')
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

  function HumanReview({save}) {
    const [status,setStatus]=useState('supported'),[reason,setReason]=useState(''),[message,setMessage]=useState('')
    const [saving,setSaving]=useState(false)
    const submit=async()=>{setSaving(true);try {await save({status,reason:reason.trim()});setReason('');setMessage('已保存人工审核')}
      catch(e){setMessage(e.message)}finally{setSaving(false)}}
    return h('details',null,h('summary',null,'人工复核'),h('select',{'aria-label':'审核结论',value:status,onChange:e=>setStatus(e.target.value)},
      [['supported','引文支持'],['contradicted','引文反驳'],['insufficient','证据不足']].map(([k,v])=>h('option',{key:k,value:k},v))),
      h('textarea',{'aria-label':'审核理由',value:reason,placeholder:'记录关键条件和理由',onChange:e=>setReason(e.target.value)}),
      button('保存人工审核',submit,'rw-btn',{disabled:saving||!reason.trim()}),message&&h('p',{role:'status'},message))
  }

  function Reader({ route, navigate, related, zotero, review }) {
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
          setDoc({ digest: result.digest, total: result.total_length, snapshot: result.snapshot, title: result.title || label || name, kind:result.kind || route.kind, discussion_origin:result.discussion_origin })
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
        doc.kind==='paper' && button('论文脉络', () => navigate({screen:'lineage',source_id:name,digest:doc.digest,
          label:'论文脉络',contextTitle:doc.title}), 'rw-chip'),
        button('提炼进度', () => navigate({ screen: 'progress', name, label: doc.title }), 'rw-chip'),
        ['published','historical'].includes(doc.snapshot) && button('阅读最新原文', () => navigate({ screen: 'passage', name, label: doc.title }), 'rw-chip'),
        zotero,
        share && excerpt && button('附加或复制选中原文', () => addExcerpt(), 'rw-btn', { onMouseDown: e => e.preventDefault() }),
        feedback && h('span', { className: 'rw-meta', role: 'status' }, feedback)),
      ['published','historical'].includes(doc.snapshot) && h('p', { className: 'rw-index-note' }, '正在阅读保存的旧版原文。'),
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
          related?.(doc, excerpt || (Number.isInteger(route.hitStart) && route.hitText ?
            {start:route.hitStart,end:route.hitStart+Array.from(route.hitText).length,text:route.hitText} : null)),
          h('h3', null, physical ? '本页证据' : '本段证据'),
          nearby?.length ? nearby.map(item => h('article', { key: item.ordinal, className: 'rw-reader-citation' },
            badge(item.review_status),
            item.reviewer && h('small',null,'审核人 · '+item.reviewer),
            item.review_reason && h('p',null,'审核理由 · '+item.review_reason),
            item.condition && h('p',null,'报告条件 · '+item.condition),
            review && doc.snapshot==='current' && h(HumanReview,{save:async fields=>{
              const updated=await review({source_id:name,digest:doc.digest,ordinal:item.ordinal,...fields})
              setEvidence(prev=>prev.map(v=>v.ordinal===item.ordinal?{...v,...updated}:v))
            }}),
            item.interpretation && h('p',null,'模型整理 · '+item.interpretation),
            h('button', { type: 'button', className: 'rw-link', onClick: () => goTo(item.evidence_start, item.evidence) }, item.claim || '定位引文'),
            item.evidence && h('blockquote', null, item.evidence),
            share && item.evidence && button('附加或复制引文', () => addExcerpt(item), 'rw-link'))) :
            h('p', { className: 'rw-meta' }, evidence ? '这里没有已保存的证据。' : '正在读取证据…'),
          excerptsOffset != null && button('加载更多证据', () => loadEvidence({ revision: doc.digest, signal: lifetime.current.signal, offset: excerptsOffset }), 'rw-link', { disabled: evidenceLoading }))))
  }

  return { Reader }
}

export const readerStyles = `
.rw-reader { container-type:inline-size; container-name:rw-reader; min-width:0; }
.rw-reader-tools,.rw-reader-pagebar,.rw-reader-foot { display:flex; align-items:center; flex-wrap:wrap; gap:8px 12px; }
.rw-reader-tools { margin-bottom:12px; }
.rw-reader-tools .rw-reader-toggle { display:none; }
.rw-reader-layout { display:grid; grid-template-columns:minmax(130px,176px) minmax(0,1fr) minmax(155px,200px); gap:12px; align-items:start; }
.rw-reader-side,.rw-reader-center { min-width:0; border:1px solid var(--rw-line); border-radius:12px; background:var(--rw-paper); }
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
@container rw-reader (max-width:760px) {
  .rw-reader-tools .rw-reader-toggle { display:inline-flex; }
  .rw-reader-layout { grid-template-columns:minmax(0,1fr); }
  .rw-reader-side { display:none; max-height:180px; }
  .rw-reader[data-side="outline"] .rw-reader-outline,.rw-reader[data-side="evidence"] .rw-reader-evidence { display:grid; order:-1; }
}
`
