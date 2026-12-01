import { wikiStyles } from './style.mjs'
import { createGraphViews, graphStyles } from './graph.mjs'
import { createPaperViews, paperStyles } from './papers.mjs'
import { createReaderViews, readerStyles } from './reader.mjs'
import { createWorkbench } from './workbench.mjs'

const TYPES = { paper: '论文', note: '笔记', trajectory: '执行轨迹', exemplar: '范例', chat: '问答', source: '来源', problem: '研究问题', method: '方法', claim: '发现', gap: '研究空白', entry: '证据', disagreement: '分歧' }
const STATE = { ready: '已发布', pending: '待提炼', pending_update: '新版待提炼', unreviewed: '尚未复核', supported: '引文支持', contradicted: '引文反驳', insufficient: '证据不足', candidate: '候选分歧', different_conditions: '条件不同', comparable_opposite: '可比且方向相反', insufficient_evidence: '证据不足', needs_review: '需要复核' }
const SCREENS = { sources: '资料', differences: '研究分歧', lineage: '文献脉络', matrix: '综述矩阵', hub: '课题与审计', cards: '范例与 Agent 经验', jobs: '任务' }
const PRIMARY = ['sources', 'differences', 'lineage']
const SECONDARY = ['hub', 'cards']
const SEARCH_MODES = [['search', '关键词'], ['discover', '语义找论文'], ['hybrid', '混合检索']]
const SIZE = 18
const nf = new Intl.NumberFormat('zh-CN')
const initial = { screen: 'sources', offset: 0 }
const masterScreens = new Set(['sources', 'search', 'differences', 'discover', 'hybrid'])
const inspectorScreens = new Set(['page', 'progress', 'difference', 'sections'])
const allStyles = [wikiStyles, graphStyles, paperStyles, readerStyles].join('\n')

function zoteroItemLink(sourceId) {
  if (typeof sourceId !== 'string' || sourceId.length !== 20) return null
  const key = /^zotero-user-([A-Z0-9]{8})$/.exec(sourceId)?.[1]
  return key ? 'zotero://select/library/items/' + key : null
}

function payload(route, browseOnly) {
  const { screen, name, offset = 0, type, query } = route
  switch (screen) {
    case 'hub': return ['ccfa_project', {}]
    case 'ledger': return ['ccfa_claim', { project_id: name }]
    case 'lint': return ['wiki_lint', { limit: 40 }]
    case 'cards': return ['experience_list', { limit: 40 }]
    case 'examples': return ['ccfa_exemplar', { limit: 40 }]
    case 'card': return ['experience_resolve', { uri: name, level: 'L2' }]
    case 'sections': return ['sections', { source_id: name, digest: route.digest }]
    case 'paths': return ['paths', { query, limit: 12 }]
    case 'hybrid': return ['hybrid_search', { query, limit: 18 }]
    case 'jobs': return browseOnly ? ['job_status', {}] : null
    case 'sources': return ['status', { limit: SIZE, offset, ...(route.kind && { kind: route.kind }),
      ...(route.state && { state: route.state }), ...(route.sort && route.sort !== 'recent' && { sort: route.sort }) }]
    case 'page': return ['page', { page_type: type, name, limit: SIZE, offset }]
    case 'progress': return ['progress', { source_id: name, limit: SIZE, offset }]
    case 'search': return ['search', { query, limit: 24, include_raw: true, include_titles: true }]
    case 'discover': return query ? ['discover', { query, limit: 12 }] : null
    case 'passage': return null
    case 'compare': return ['compare', { problem: name, limit: 40 }]
    case 'differences': return ['list_disagreements', { limit: SIZE, offset }]
    case 'difference': return ['read_disagreement', { disagreement_id: name }]
    case 'lineage': return ['paper_lineage', { limit: 32, ...(query && { query }),
      ...(route.source_id && { source_id: route.source_id }), ...(route.project_id && { project_id: route.project_id }) }]
    case 'matrix': return ['paper_matrix', { limit: 24, offset, ...(query && { query }),
      ...(route.theme && { theme: route.theme }), ...(route.benchmark && { benchmark: route.benchmark }),
      ...(route.condition && { condition: route.condition }), ...(route.project_id && { project_id: route.project_id }) }]
    default: throw new Error('未知 Wiki 页面')
  }
}

export function createWikiView(React, request, control, { browseOnly = false, stylesInHead = false, collaboration } = {}) {
  const tabs = browseOnly ? { ...SCREENS, hub: '研究课题' } : SCREENS
  const { createElement: h, useState, useRef, useEffect, useLayoutEffect, useDeferredValue, useId } = React
  const box = (className, ...children) => h('div', { className }, ...children)
  const button = (label, onClick, className = 'rw-btn', extra = {}) =>
    h('button', { type: 'button', className, onClick, ...extra }, label)
  const badge = code => code ? h('span', { className: 'rw-badge', 'data-state': code }, STATE[code] || code) : null
  const empty = (title, detail) => box('rw-empty', h('h3', null, title), detail && h('p', null, detail))
  const section = (title, count) => h('h3', { className: 'rw-section-title' }, title, count != null && h('small', null, nf.format(count)))
  const { requestKey, useRequest, read, useHoverPreview, TopSearch, Icon, Skeleton } = createWorkbench(React, request)
  const { Paths } = createGraphViews(React)
  const { PaperLineage, PaperMatrix, PaperRelations } = createPaperViews(React)
  const listeners = new Set()
  function inform(update) { listeners.forEach(listener => listener(update)) }
  const available = () => collaboration?.getCapabilities?.() || {}

  function PaperDiscussions({ paperId, initialNotes, more, refresh, openNote }) {
    const [offset, setOffset] = useState(0)
    const headingId = useId()
    const pageSize = 20
    const seeded = offset === 0 && Array.isArray(initialNotes)
    const { data, error, pending } = useRequest(seeded ? null : ['discussion_notes', { paper_id:paperId, offset, limit:pageSize }], refresh)
    const notes = seeded ? initialNotes : data?.notes
    const next = seeded ? (more ? notes.length : null) : data?.next_offset
    return h('section', { className:'rw-discussions', 'aria-labelledby':headingId },
      h('h3', { id:headingId }, '讨论要点'),
      pending && h('p', { role:'status', className:'rw-meta' }, '正在读取讨论要点…'),
      error && h('p', { role:'status', className:'rw-meta' }, '暂时无法读取讨论要点。'),
      notes?.length === 0 && h('p', { className:'rw-meta' }, '暂无讨论要点。可在对话中保存你选中的要点。'),
      notes?.length > 0 && h('ul', null, ...notes.map(note => h('li', { key:note.source_id },
        button(note.title || '打开讨论要点', () => openNote(note), 'rw-link'),
        note.preview && h('p', { className:'rw-discussion-preview rw-meta' }, note.preview),
        note.paper_changed && h('small', null, '论文已更新，引用的是旧版本')))),
      (offset > 0 || next != null) && box('rw-discussion-pages',
        offset > 0 && button('上一页讨论要点', () => setOffset(Math.max(0, offset - pageSize)), 'rw-link'),
        next != null && button('下一页讨论要点', () => setOffset(next), 'rw-link')))
  }

  async function copyText(text, toast = '已复制') {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable')
      await navigator.clipboard.writeText(text)
      inform({ toast })
    } catch {
      inform({ copy: text })
    }
    return true
  }

  async function share(text, kind) {
    if (typeof text !== 'string' || !text.trim()) throw new Error('当前没有可附加的内容。')
    const { message, context } = available()
    if (kind === 'message' && message) {
      await collaboration.sendMessage(text)
      inform({ toast: '已发送到对话' })
      return true
    }
    if (kind === 'context' && context) {
      await collaboration.addContext(text)
      inform({ toast: '已附加到对话上下文' })
      return true
    }
    return copyText(text)
  }

  function ZoteroActions({ sourceId, withCopy = false }) {
    const [pending, setPending] = useState(false)
    const [failed, setFailed] = useState(false)
    const link = zoteroItemLink(sourceId)
    if (!link) return null
    async function openZotero() {
      setPending(true)
      setFailed(false)
      try { await collaboration.openZotero(sourceId) }
      catch {
        setFailed(true)
        inform({ toast: '无法打开 Zotero，可复制链接后使用。' })
      } finally { setPending(false) }
    }
    const canOpen = typeof collaboration?.openZotero === 'function'
    return h(React.Fragment, null,
      canOpen ? button(pending ? '正在打开 Zotero…' : '在 Zotero 中打开', openZotero, 'rw-link rw-zotero-action', { disabled:pending }) :
        h('a', { className:'rw-link rw-zotero-action', href:link, rel:'noreferrer', target:'_blank' }, '在 Zotero 中打开'),
      (withCopy || failed || !canOpen) && button('复制 Zotero 链接', () => copyText(link, '已复制 Zotero 链接'), 'rw-link rw-zotero-action'))
  }

  function linkedSearchRow(source, row) {
    if (source.kind !== 'paper' || !zoteroItemLink(source.source_id)) return row
    return h('div', { className:'rw-zotero-row', key:row.key }, row,
      box('rw-evidence-actions', h(ZoteroActions, { sourceId:source.source_id })))
  }

  const { Reader, Difference, Compare } = createReaderViews(React, { request: read, share, button, badge })

  function ShareAction({ text, kind = 'context' }) {
    const [capabilities, setCapabilities] = useState(available)
    const [busy, setBusy] = useState(false)
    useEffect(() => collaboration?.subscribe?.(() => setCapabilities(available())), [])
    const title = kind === 'message' ? (capabilities.message ? '发送到对话执行' : '复制指令') :
      (capabilities.context ? '附加到对话上下文' : '复制证据')
    async function act() {
      setBusy(true)
      try { await share(text, kind) }
      catch (error) { inform({ toast: error?.message || '当前对话无法接收内容。' }) }
      finally { setBusy(false) }
    }
    return button(title, act, 'rw-btn', { disabled:busy })
  }

  function CopyDialog({ text, close }) {
    const content = useRef()
    useEffect(() => {
      const previous = document.activeElement
      content.current?.focus()
      content.current?.select()
      return () => { if (previous?.isConnected) previous.focus() }
    }, [text])
    return h('div', { className:'rw-overlay', onClick: e => { if (e.target === e.currentTarget) close() } },
      h('section', { role:'dialog', 'aria-modal':true, 'aria-label':'复制内容', className:'rw-palette',
        onKeyDown: e => { if (e.key === 'Escape') close() } },
      h('header', null, h('h3', null, '复制内容'), button('关闭', close, 'rw-link')),
      h('p', null, '宿主限制了自动复制。内容已选中，按 Ctrl/Cmd + C 复制。'),
      h('textarea', { ref:content, value:text, readOnly:true, 'aria-label':'待复制的内容' })))
  }

  function formEvents(onSubmit) {
    if (!browseOnly) return { onSubmit }
    // Script-only MCP iframes allow button and keyboard events, but block native form submission.
    return { onSubmit,
      onClick: event => {
        if (event.target.closest('button[type="submit"]:enabled')) onSubmit(event)
      },
      onKeyDown: event => {
        if (event.key === 'Enter' && event.target.tagName === 'INPUT' && !event.nativeEvent.isComposing &&
            event.nativeEvent.keyCode !== 229 && event.currentTarget.querySelector('button[type="submit"]:enabled')) onSubmit(event)
      },
    }
  }

  function Discovery({ data, busy, error, retry, openJobs, openPaper }) {
    const coverage = data?.coverage
    const partial = data?.semantic_available && coverage && !coverage.complete
    return h(React.Fragment, null,
      busy && h('p', { role: 'status', className: 'rw-notice' }, '正在检索本地论文…'),
      error && box('rw-empty', h('h3', { role: 'alert' }, '检索失败'), h('p', null, error), button('重试', retry)),
      data && h(React.Fragment, null,
        coverage && coverage.total_papers > 0 && !data.semantic_available &&
          h('aside', { className: 'rw-index-note', role: 'status' },
            h('strong', null, '当前仅显示关键词匹配'), h('p', null, data.detail || '请按插件说明配置本地语义模型。')),
        partial && h('aside', { className: 'rw-index-note', role: 'status' },
          h('p', null, '语义索引已完成 ' + nf.format(coverage.indexed_papers) + ' / ' + nf.format(coverage.total_papers) +
            ' 篇，已索引 ' + nf.format(coverage.indexed_passages) + ' 个片段。继续索引可以检索更多原文。'),
          openJobs && button('前往任务建立索引', openJobs, 'rw-link')),
        coverage?.total_papers === 0 ? empty('还没有可检索的论文', '将资料以论文类型导入经验库后，可以在这里查找。') :
        data.papers.length ? h(React.Fragment, null, section('相关论文', data.papers.length),
          ...data.papers.map(paper => {
            const bodyMatch = paper.evidence_start != null
            const matches = paper.match.map(type => ({ semantic: '语义匹配', keyword: '关键词匹配' })[type]).filter(Boolean)
            const location = !bodyMatch ? '论文标题' : paper.evidence_page != null ?
              'PDF 第 ' + paper.evidence_page + ' 页' + (paper.evidence_page_verified === false ? '（待核）' : '') :
              '原文字符 ' + nf.format(paper.evidence_start)
            return h('article', { className: 'rw-evidence', key: paper.source_id },
              h('h4', null, paper.title), h('small', null, [...matches, location].join(' · ')),
              bodyMatch && h('blockquote', null, paper.passage),
              box('rw-evidence-actions',
                button(bodyMatch ? '查看命中原文' : '阅读论文原文', () => openPaper(paper), 'rw-link'),
                h(ZoteroActions, { sourceId:paper.source_id })))
          })) : empty('当前未找到匹配论文', partial ? '可以继续索引，或换一种描述。' : '可以试试另一种描述，或输入论文里的方法名称。')))
  }

  function AnalyzeButton({ problem, onResult }) {
    const [busy, setBusy] = useState(false)
    const [message, setMessage] = useState('')
    const analyze = async () => {
      setBusy(true); setMessage('')
      try {
        const result = await control('analyze', { problem })
        if (result.records.length) onResult()
        else setMessage('本次核对的证据中未发现新的分歧线索。')
      } catch (err) { setMessage(err.message) }
      finally { setBusy(false) }
    }
    return h('div', null, button(busy ? '正在核对…' : '用模型分析分歧', analyze, 'rw-link', { disabled: busy }),
      message && h('p', { role: 'status' }, message))
  }

  function BatchPanel({ openDifferences, updateFailureCount }) {
    const [data, setData] = useState(null)
    const [error, setError] = useState('')
    const [sending, setSending] = useState(false)
    const [refresh, setRefresh] = useState(0)
    useEffect(() => {
      const controller = new AbortController()
      let timer
      const poll = async () => {
        try {
          const next = await request('jobs', {}, controller.signal)
          if (controller.signal.aborted) return
          setData(next)
          updateFailureCount(next.failed)
          if (next.phase === 'running' || next.phase === 'pausing') timer = setTimeout(poll, 1400)
        } catch (err) { if (!controller.signal.aborted) setError(err.message) }
      }
      poll()
      return () => { clearTimeout(timer); controller.abort() }
    }, [refresh])
    const act = async operation => {
      if (sending) return
      setSending(true); setError('')
      try { await control(operation) }
      catch (err) { setError(err.message) }
      finally { setSending(false); setRefresh(n => n + 1) }
    }
    const active = data?.phase === 'running' || data?.phase === 'pausing'
    const phase = { running: '运行中', pausing: '正在暂停', paused: '已暂停', done: '已结束', error: '已中断' }[data?.phase]
    const operation = { extract: '提炼资料', retry: '重试失败项', index: '本地资料索引', scan: '论文分歧扫描' }[data?.operation]
    const scan = data?.disagreement_scan
    return h(React.Fragment, null,
      data && box('rw-counts', h('span', null, '待提炼 ', h('b', null, data.pending)),
        h('span', null, '其中失败 ', h('b', null, data.failed))),
      box('rw-evidence', h('h3', null, '批量提炼'), h('p', null, '使用配置的提炼模型或当前会话模型处理已导入的资料。关闭面板后会继续运行。'),
        button('续跑待提炼资料', () => act('extract'), 'rw-btn', { disabled: !data || active || sending || data.pending <= data.failed }),
        ' ', button('重试失败项', () => act('retry'), 'rw-btn', { disabled: !data?.failed || active || sending })),
      box('rw-evidence', h('h3', null, '本地资料索引'), h('p', null, '为已导入的资料、证据和经验卡建立索引。首次处理大库需要较长时间，可在完成部分索引后检索。'),
        data?.index && h('p', { className:'rw-meta' }, '已完成 ' + data.index.indexed_sources + ' / ' + data.index.total_sources +
          ' 份资料 · ' + data.index.indexed_passages + ' 个索引块'),
        button('仅建立索引', () => act('index'), 'rw-btn', { disabled: !data || active || sending })),
      box('rw-evidence', h('h3', null, '论文分歧扫描'),
        scan && h('p', null, '已扫描 ' + (scan.total - scan.remaining) + ' / ' + scan.total + ' 篇已发布论文。'),
        button('扫描待检索论文', () => act('scan'), 'rw-btn', { disabled: !scan?.remaining || active || sending }),
        ' ', button('查看分歧记录', openDifferences, 'rw-link')),
      phase && h('p', { role: 'status' }, operation + ' · ' + phase,
        data.current && ' · ' + data.current,
        data.operation === 'scan' ? ' · 已核对 ' + (data.compared_pairs ?? 0) + ' 对证据，新增 ' + (data.new_disagreements ?? 0) + ' 条' :
          data.operation !== 'index' && ' · 完成 ' + data.processed + '，失败 ' + data.errors,
        data.coverage && ' · 已建索引 ' + data.coverage.indexed_sources + '/' + data.coverage.total_sources + ' 份资料，' + data.coverage.indexed_passages + ' 个索引块'),
      active && button('暂停任务', () => act('pause'), 'rw-btn', { disabled: sending || data.phase === 'pausing' }),
      (error || data?.message) && h('p', { role: 'alert' }, error || data.message),
      data?.comparison_message && h('p', { role: 'status' }, '部分论文的分歧核对待续，可在这里扫描。' + data.comparison_message),
      button('刷新任务状态', () => { setError(''); setRefresh(n => n + 1) }, 'rw-link'),
      data?.failed > 0 && box('rw-evidence', h('h3', null, '失败的资料'),
        ...data.failures.map(row => h('p', { key: row.source_id }, h('strong', null, row.title), ' · ' + row.reason)),
        data.failed > data.failures.length && h('small', null, '显示前 ' + data.failures.length + ' 项。')))
  }

  function ChatTaskPrompt({ label, text }) {
    return box('rw-chat-action',
      h(ShareAction, { text, kind:'message' }),
      h('details', null, h('summary', null, label), h('p', null, text)))
  }

  function SharedTaskPanel({ data, openDifferences }) {
    const { pending, failed, index, disagreement_scan: scan } = data
    return h(React.Fragment, null,
      h('p', { className: 'rw-meta' }, '这里显示共用资料库已保存的进度。要继续处理，把下面的请求发到对话中。'),
      box('rw-evidence', h('h3', null, '批量提炼'),
        h('p', null, '待提炼 ' + nf.format(pending) + ' 份，其中失败 ' + nf.format(failed) + ' 份。'),
        pending > failed && h(ChatTaskPrompt, { label: '继续提炼的对话指令',
          text: '使用研究经验库，按已有进度继续提炼一份待提炼资料。只使用可定位的原文证据，保存后告诉我进度。' }),
        failed > 0 && h(ChatTaskPrompt, { label: '重试提炼的对话指令',
          text: '使用研究经验库查看失败的待提炼资料，核对已保存的提炼进度，重试一份并报告结果。' })),
      box('rw-evidence', h('h3', null, '本地资料索引'),
        h('p', null, '已完成 ' + nf.format(index.indexed_sources) + ' / ' + nf.format(index.total_sources) +
          ' 份资料 · ' + nf.format(index.indexed_passages) + ' 个索引块'),
        index.indexed_sources < index.total_sources && h(ChatTaskPrompt, { label: '继续建立索引的对话指令',
          text: '使用研究经验库的本地索引工具建立下一批索引，然后报告索引覆盖进度。' })),
      box('rw-evidence', h('h3', null, '论文分歧扫描'),
        h('p', null, '已扫描 ' + nf.format(scan.total - scan.remaining) + ' / ' + nf.format(scan.total) + ' 篇已发布论文。'),
        scan.remaining > 0 && h(ChatTaskPrompt, { label: '继续扫描的对话指令',
          text: '使用研究经验库，从未扫描的已发布论文继续核对分歧。核对证据和实验条件，逐篇保存扫描进度，并报告还剩多少篇。' }),
        button('查看分歧记录', openDifferences, 'rw-link')))
  }

  function WikiBrowser() {
    const [route, setRoute] = useState(initial)
    const [trail, setTrail] = useState([])
    const [refresh, setRefresh] = useState(0)
    const [collapsed, setCollapsed] = useState(false)
    const [showMore, setShowMore] = useState(false)
    const [nativeTaskFailures, setNativeTaskFailures] = useState(null)
    const [width, setWidth] = useState(58)
    const [copy, setCopy] = useState('')
    const [toast, setToast] = useState('')
    const [localDraft, setLocalDraft] = useState('')
    const localFilter = useDeferredValue(localDraft.trim().toLocaleLowerCase())
    const mainScroll = useRef(null)
    const masterScroll = useRef(null)
    const layout = useRef(null)
    const searchInput = useRef(null)
    const moreId = useId()
    const scrollPositions = useRef(new Map())
    const primaryRoutes = useRef(new Map())
    const toastTimer = useRef()
    const hover = useHoverPreview()
    const key = requestKey(route)
    const task = payload(route, browseOnly)
    const { data, error, pending: busy } = useRequest(task, refresh)
    const { data:taskStatus } = useRequest([browseOnly ? 'job_status' : 'jobs', {}], refresh)
    const paperWorkspace = route.screen === 'lineage' || route.screen === 'matrix'
    const { data:projectData } = useRequest(paperWorkspace ? ['ccfa_project', {}] : null, refresh)
    useEffect(() => {
      if (!browseOnly && taskStatus) setNativeTaskFailures(taskStatus.failed)
    }, [taskStatus])
    const masterIndex = inspectorScreens.has(route.screen) ? trail.findLastIndex(r => masterScreens.has(r.screen)) : -1
    const master = trail[masterIndex]
    const masterKey = master ? requestKey(master) : ''
    const { data: masterData, error: masterError } = useRequest(master && payload(master, browseOnly), refresh)
    const hasMain = !!data || !task
    const hasMaster = !!masterData || master?.screen === 'discover'
    useEffect(() => {
      const handleKey = e => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && !e.isComposing) {
          e.preventDefault()
          searchInput.current?.focus()
        }
      }
      const handleShare = notice => {
        if (notice.copy) setCopy(notice.copy)
        if (notice.toast) {
          setToast(notice.toast)
          clearTimeout(toastTimer.current)
          toastTimer.current = setTimeout(() => setToast(''), 2600)
        }
      }
      document.addEventListener('keydown', handleKey)
      listeners.add(handleShare)
      return () => { document.removeEventListener('keydown', handleKey); listeners.delete(handleShare); clearTimeout(toastTimer.current) }
    }, [])
    useLayoutEffect(() => {
      if (hasMain && mainScroll.current) mainScroll.current.scrollTop = scrollPositions.current.get(key) || 0
      if (SCREENS[route.screen]) primaryRoutes.current.set(route.screen,route)
    }, [key, hasMain])
    useLayoutEffect(() => {
      if (hasMaster && masterScroll.current) masterScroll.current.scrollTop = scrollPositions.current.get(masterKey) || 0
    }, [masterKey, hasMaster])
    function remember(id, event) {
      if (!id) return
      const positions = scrollPositions.current
      positions.set(id, event.currentTarget.scrollTop)
      if (positions.size > 90) positions.delete(positions.keys().next().value)
    }
    const pageDigest = data?.entries?.[0]?.digest || route.digest || data?.digest
    const navigate = (next, tab = false) => {
      if (tab) {
        setTrail([])
        next = primaryRoutes.current.get(next.screen) || next
      } else if (requestKey(next) !== key) setTrail(prev => [...prev.slice(-17), route])
      setRoute(next)
    }
    const previous = () => { setRoute(trail.at(-1) || initial); setTrail(trail.slice(0, -1)) }
    const searchRoute = [route, ...[...trail].reverse()].find(item => item.query && SEARCH_MODES.some(([mode]) => mode === item.screen))
    const search = (query, screen = searchRoute?.screen || 'search') => {
      const next = { screen, query }
      if (requestKey(next) === key) setRefresh(n => n + 1)
      else navigate(next)
    }
    const sourceRoute = row => {
      const pending = row.status === 'pending' && !row.published_digest && !row.pending_update
      const screen = pending ? (browseOnly ? 'passage' : 'progress') : 'page'
      return { screen, type: 'source', name: row.source_id, label: row.title || row.source_id, kind:row.kind,
        ...(browseOnly && { digest: screen === 'page' ? row.published_digest || row.digest : row.digest }) }
    }
    const source = row => navigate(sourceRoute(row))
    const topic = item => navigate({ screen: 'page', type: item.page_type, name: item.name, label: item.label })
    const differenceRoute = row => ({ screen:'difference', name:row.disagreement_id, label:row.title })
    const title = tabs[route.screen] || ({ search: '搜索结果', discover: '搜索结果', passage: route.label, page: data?.title || route.label || route.name, progress: route.label || route.name,
      compare: route.name, difference: route.label || '分歧记录', ledger: route.label, lint: '证据与页面巡检', card: route.label,
      examples: '写作范例', hybrid: '搜索结果', sections: '来源目录', paths: '多跳证据路径' })[route.screen]
    const listRow = (id, category, label, meta, state, click, target, selected = false) => h('button', {
      type: 'button', className: 'rw-row', key: id, onClick: click, 'aria-current': selected ? 'true' : undefined,
      ...hover(target && payload(target, browseOnly)),
    },
      h('span', { className: 'rw-type' }, category), h('span', { className: 'rw-row-title' }, label, meta && h('small', null, meta)),
      badge(state), h('span', { className: 'rw-arrow', 'aria-hidden': true }, '›'))
    const pageButtons = (focus, rows, update) => {
      const offset = focus.offset || 0
      if (!offset && rows.next_offset == null) return null
      return h('nav', { className: 'rw-pages', 'aria-label': '分页' },
        button('上一页', () => update({ ...focus, offset: Math.max(0, offset - SIZE) }), 'rw-btn', { disabled: offset === 0 }),
        h('span', { className: 'rw-meta' }, '第 ' + (Math.floor(offset / SIZE) + 1) + ' 页'),
        button('下一页', () => update({ ...focus, offset: rows.next_offset }), 'rw-btn', { disabled: rows.next_offset == null }))
    }
    const pages = () => pageButtons(route, data, setRoute)
    const diffRows = (records, open = navigate) => records.map(row => {
      const to = differenceRoute(row)
      return listRow(row.disagreement_id, '分歧', row.title,
        row.reference_count != null ? row.reference_count + ' 条证据' : '', row.effective_status, () => open(to), to, route.name === to.name)
    })
    function evidenceCard(e) {
      const inSource = route.screen === 'page' && route.type === 'source'
      const location = []
      if (e.evidence_page != null) location.push('PDF 第 ' + e.evidence_page + ' 页' + (e.evidence_page_verified === false ? '（待核）' : ''))
      if (e.evidence_start != null) location.push('字符 ' + nf.format(e.evidence_start))
      const topics = ['problem', 'method', 'gap'].filter(type => e[type] && type !== route.type)
      return h('article', { className: 'rw-evidence', key: JSON.stringify([e.source_id, e.ordinal]) },
        box('rw-article-head', inSource ? h('small', null, '证据 ' + (e.ordinal + 1)) : button(e.title || e.source_id, () => source(e), 'rw-link'),
          badge(e.review_status), e.pending_update && badge('pending_update')),
        e.claim && h('h4', null, e.claim),
        topics.length > 0 && box('rw-chips', ...topics.map(type => button(TYPES[type] + ' · ' + e[type],
          () => topic({ page_type: type, name: e[type], label: e[type] }), 'rw-chip', { key: type }))),
        e.condition && h('p', null, '实验条件　' + e.condition),
        e.evidence && h('blockquote', null, e.evidence),
        location.length > 0 && h('small', null, location.join(' · ')),
        box('rw-evidence-actions',
          e.source_id && e.evidence_start != null && button('查看引文原文', () => openAnchor(e), 'rw-link'),
          route.screen === 'search' && e.kind === 'paper' && h(ZoteroActions, { sourceId:e.source_id }),
          e.evidence && h(ShareAction, { text: [
            e.title || (inSource ? data?.title : '') || e.source_id,
            location.join(' · '),
            e.claim,
            '原文：' + e.evidence,
          ].filter(Boolean).join('\n') })),
        (e.evidence_truncated || e.evidence_length > [...(e.evidence || '')].length) && h('small', null, '当前展示引文节选。'),
        e.interpretation && h('p', null, '解读　' + e.interpretation),
        e.review_reason && h('details', null, h('summary', null, (({ model: '模型', human: '人工' })[e.reviewer] || '') + '复核依据'), h('p', null, e.review_reason)))
    }
    const openAnchor = e => navigate({ screen: 'passage', name: e.source_id, label: e.title || e.source_id,
      digest: e.digest, offset: Math.max(0, (e.evidence_start ?? e.start ?? 0) - 90),
      hitStart: e.evidence_start ?? e.start, hitText: e.evidence_quote || e.evidence || e.quote, kind: e.kind })
    const openDiscussion = note => navigate({ screen:'passage', name:note.source_id, label:note.title || '讨论要点',
      digest:note.digest, kind:'note' })
    const discussionNotes = (paperId, initialNotes, more) => h(PaperDiscussions, {
      key:paperId, paperId, initialNotes, more, refresh, openNote:openDiscussion,
    })
    const paperProps = { data, route, navigate, request:read, open:openAnchor, openPaper:source, projects:projectData?.items ?? [] }
    const relatedPapers = paperId => h(PaperRelations, {
      key:paperId, sourceId:paperId, request:read, refresh, openPaper:source, navigate, open:openAnchor,
    })

    const choices = (entries, value, change, label) => h('div', { className: 'rw-filter-group', role: 'group', 'aria-label': label },
      ...entries.map(([id, caption]) => button(caption, () => change(id), 'rw-chip', { key:id, 'aria-pressed':value === id })))
    function sourceFilters(focus, setFocus, rows) {
      const change = (field, value) => setFocus({ ...focus, [field]:value || undefined, offset:0 })
      return box('rw-filters',
        choices([['','全部类型'], ...['paper','note','chat','trajectory','exemplar'].map(k => [k,TYPES[k]])],
          focus.kind || '', value => change('kind', value), '资料类型'),
        choices([['','全部状态'], ...['ready','pending','pending_update','needs_review'].map(k => [k,STATE[k]])],
          focus.state || '', value => change('state', value), '资料状态'),
        box('rw-filter-head',
          h('input', { type:'search', value:localDraft, 'aria-label':'筛选本页资料', placeholder:'筛选本页标题',
            onChange:e => setLocalDraft(e.target.value) }),
          h('select', { 'aria-label':'资料排序', value:focus.sort || 'recent', onChange:e => change('sort', e.target.value) },
            h('option',{value:'recent'},'最近更新'), h('option',{value:'title'},'按标题'), h('option',{value:'evidence'},'按证据数')),
          rows?.matching_count != null && h('small', null, nf.format(rows.matching_count) + ' 份匹配')))
    }
    function sourcesList(rows, open) {
      const matching = rows.filter(row => !localFilter || row.title?.toLocaleLowerCase().includes(localFilter))
      return matching.length ? box('rw-list', ...matching.map(row => {
        const to = sourceRoute(row)
        return listRow(row.source_id, TYPES[row.kind], row.title, nf.format(row.entry_count || 0) + ' 条证据',
          row.pending_update ? 'pending_update' : row.status, () => open(to), to, route.name === to.name)
      })) : empty(rows.length ? '本页没有匹配标题' : '没有符合筛选条件的资料')
    }
    const openFromMaster = next => {
      if (inspectorScreens.has(next.screen)) {
        setTrail(trail.slice(0, masterIndex + 1))
        setRoute(next)
      } else navigate(next)
    }
    const updateMaster = next => setTrail(prev => prev.map((item,i) => i === masterIndex ? next : item))
    function masterContent() {
      if (!masterData) return masterError ? empty('资料列表暂不可用', masterError) : h(Skeleton, { route:master })
      if (master.screen === 'sources') return h(React.Fragment, null,
        sourceFilters(master, updateMaster, masterData), sourcesList(masterData.sources, openFromMaster),
        pageButtons(master, masterData, updateMaster))
      if (master.screen === 'differences') return h(React.Fragment, null,
        box('rw-list', ...diffRows(masterData.disagreements, openFromMaster)), pageButtons(master, masterData, updateMaster))
      const entries = masterData.papers || masterData.hits ||
        (masterData.summaries || []).concat(masterData.title_hits || [])
      const unique = new Map(entries.map(e => [e.source_id,e]))
      if (!unique.size) return empty('此列表没有可预览的资料')
      return box('rw-list', ...Array.from(unique.values(), row => {
        const to = sourceRoute(row)
        return listRow(row.source_id, TYPES[row.kind] || '论文', row.title, row.passage || row.summary, row.status,
          () => openFromMaster(to), to, route.name === to.name)
      }))
    }
    function content() {
      switch (route.screen) {
        case 'jobs': return h(SharedTaskPanel, { data, openDifferences: () => navigate({ screen: 'differences', offset: 0 }) })
        case 'hub': return h(React.Fragment, null, !browseOnly && button('运行证据与页面巡检', () => navigate({ screen: 'lint' })),
          section('研究课题', data.items.length), ...data.items.map(p => listRow(p.project_id, '课题', p.title, p.public_terms.join(' · '), '',
            () => navigate({ screen: 'ledger', name: p.project_id, label: p.title }))),
          !data.items.length && empty('尚未建立课题', '在可写会话中说“在研究经验库里建立一个课题”，并给出课题名称。'))
        case 'ledger': return h(React.Fragment, null,
          button('按课题看文献脉络', () => navigate({screen:'lineage', project_id:route.name})),
          section('主张与证据', data.items.length), ...data.items.map(c =>
          h('article', { className: 'rw-evidence', key: c.claim_id }, h('h3', null, c.text),
            h('small', null, ({ verified:'已核验', executed:'已执行', proposed:'待验证', needs_review:'需要复核' })[c.effective_state]),
            ...c.refs.map((r,i) => r.start != null ? button('证据 ' + (i+1), () => openAnchor(r), 'rw-link', { key:i })
              : button('来源 ' + (i+1), () => source(r), 'rw-link', { key:i })))) ,
          !data.items.length && empty('课题中还没有主张'))
        case 'lint': return h(React.Fragment, null, section('巡检结果'), ...Object.entries(data.counts).map(([k,v]) => h('p',{key:k},k+' · '+v)),
          ...data.issues.map((item,i) => h('article',{key:i,className:'rw-evidence'}, h('strong',null,item.kind || item.type || '需检查'), h('small',null,item.source_id || item.page || item.detail))),
          !data.issues.length && empty('本次巡检没有发现问题'))
        case 'cards': return h(React.Fragment, null, button('查看写作范例', () => navigate({ screen:'examples' })), section('Agent 经验',data.items.length),
          ...data.items.map(c => listRow(c.exp_id,c.kind==='lesson'?'失败教训':'成功做法',c.title,c.trigger,'',() => navigate({screen:'card',name:c.uri,label:c.title}))),
          !data.items.length && empty('还没有经验卡', '在对话中保存已经验证有效的做法和它的适用条件。'))
        case 'card': return h(React.Fragment,null,h('p',null,data.trigger),h('ol',null,...(data.steps || []).map((s,i)=>h('li',{key:i},s))),
          h('p',null,data.result),h('blockquote',null,data.source.quote),button('查看原始记录',()=>openAnchor(data.source)))
        case 'examples': return h(React.Fragment,null,...data.items.map(e => h('article',{key:e.exemplar_id,className:'rw-evidence'},
          h('h3',null,e.title),h('p',null,e.story_pattern),h('p',null,e.reusable_techniques),h('small',null,e.do_not_copy_boundary),
          button('查看来源',()=>openAnchor(e),'rw-link'))),!data.items.length && empty('尚未收录写作范例'))
        case 'sections': return h(React.Fragment,null,...data.sections.map(s=>listRow(s.ordinal,'章节',s.title,s.start_page?'第 '+s.start_page+' 页':'', '',
          ()=>openAnchor({source_id:data.source_id,digest:data.digest,title:s.title,start:s.start}))), !data.sections.length && empty('没有可用目录'))
        case 'paths': return h(Paths,{key, data,open:openAnchor})
        case 'hybrid': return h(React.Fragment,null,h('p',{className:'rw-meta'},data.channels.join(' · ')),data.detail && h('p',null,data.detail),
          ...data.hits.map((r,i)=>linkedSearchRow(r,listRow(i,TYPES[r.kind],r.title,r.passage?.slice(0,320),'',
            () => r.evidence_start!=null?openAnchor(r):source(r)))),!data.hits.length && empty('没有找到匹配证据'))
        case 'sources': return h(React.Fragment, null,
          box('rw-counts', h('span', null, '已发布 ', h('b', null, nf.format(data.counts.ready))),
            h('span', null, '待提炼 ', h('b', null, nf.format(data.counts.pending)))),
          (data.counts.ready || data.counts.pending || route.kind || route.state) ? sourcesList(data.sources, navigate) :
            empty('经验库里还没有资料', '在对话中导入论文，或保存一段问答，再刷新本页。'), pages())
        case 'progress': return h(React.Fragment, null,
          box('rw-article-head', badge(data.status), h('span', { className: 'rw-meta' }, nf.format(data.covered_chars) + ' / ' + nf.format(data.total_length) + ' 个字符已提炼')),
          h('progress', { value: data.covered_chars, max: Math.max(1, data.total_length), 'aria-label': '提炼进度' }),
          data.status === 'ready' && button('打开已发布页面', () => source({ ...data, status: 'ready' })),
          (data.kind || route.kind) === 'paper' && discussionNotes(route.name),
          data.checkpoints?.length ? h(React.Fragment, null, section('已保存片段'), ...data.checkpoints.map(item => h('article', { key: item.start, className: 'rw-evidence' },
            h('small', null, '字符 ' + nf.format(item.start) + ' – ' + nf.format(item.end)), h('p', null, item.summary),
            item.notes?.length > 0 && h('details', null, h('summary', null, '提炼记录'), ...item.notes.map((note, i) => h('p', { key: i }, note)))))) : empty('等待提炼', browseOnly ? '可在对话中让研究经验库提炼这份资料。' : '可以在任务页继续处理已有资料。'), pages())
        case 'page': return h(React.Fragment, null,
          box('rw-article-head', h('span', { className: 'rw-meta' }, TYPES[route.type] + ' · ' + data.entry_count + ' 条证据'),
            data.pending_update && badge('pending_update'),
            route.type === 'problem' && button('对照各来源证据', () => navigate({ screen: 'compare', name: route.name }), 'rw-link')),
          !browseOnly && route.type === 'problem' && h(AnalyzeButton, { key: route.name, problem: route.name, onResult: () => setRefresh(n => n + 1) }),
          route.type === 'source' && box('rw-evidence-actions',
            (!data.pending_update || pageDigest) && button(data.pending_update ? '阅读已发布原文' : '阅读来源原文', () => navigate({screen:'passage', name:route.name, digest:pageDigest, label:data.title || route.name})),
            data.pending_update && button('阅读最新原文', () => navigate({screen:'passage', name:route.name, label:data.title || route.name}), 'rw-link'),
            button('打开来源目录', () => navigate({ screen:'sections', name:route.name, digest:pageDigest, label:data.title || route.label }), 'rw-link'),
            h(ZoteroActions, { key:route.name, sourceId:route.name, withCopy:true })),
          data.summary && h(React.Fragment, null, section('摘要'), h('p', { className: 'rw-reason' }, data.summary)),
          route.type === 'source' && (Array.isArray(data.discussions) || (data.kind || route.kind) === 'paper') &&
            discussionNotes(route.name, data.discussions, data.discussions_more),
          route.type === 'source' && (Array.isArray(data.discussions) || (data.kind || route.kind) === 'paper') && relatedPapers(route.name),
          route.type !== 'source' && button('追踪多跳证据', () => navigate({screen:'paths', query:route.name}), 'rw-link'),
          section('证据', data.entry_count),
          data.entries.length ? data.entries.map(evidenceCard) : empty('暂无证据条目', data.no_findings_reason),
          data.related_pages.length > 0 && h(React.Fragment, null, section('关联页面'),
            box('rw-chips', ...data.related_pages.map(r => button(TYPES[r.page_type] + ' · ' + r.label, () => topic(r), 'rw-chip', { key: r.page_type + r.name })))),
          data.disagreements?.length > 0 && h(React.Fragment, null, section('关联分歧'), box('rw-list', ...diffRows(data.disagreements))), pages())
        case 'compare': return h(Compare, { data, route, openAnchor, evidenceCard, source })
        case 'search': {
          const titles = data.title_hits || []
          const found = titles.length + data.entries.length + data.summaries.length + (data.raw_hits?.length || 0)
          return h(React.Fragment, null,
            !found && empty('没有搜到匹配的资料', '可以尝试较短的原文短语，或使用问题和方法的名称。'),
            titles.length > 0 && h(React.Fragment, null, section('资料标题', titles.length),
              box('rw-list', ...titles.map(r => linkedSearchRow(r, listRow(r.source_id, TYPES[r.kind], r.title, '', r.status,
                () => navigate({ screen: 'passage', name: r.source_id, label: r.title, digest: r.digest, kind:r.kind })))))),
            data.summaries.length > 0 && h(React.Fragment, null, section('来源摘要', data.summaries.length),
              box('rw-list', ...data.summaries.map(r => linkedSearchRow(r, listRow(r.source_id, TYPES[r.kind], r.title,
                r.summary, r.pending_update ? 'pending_update' : '', () => source(r), sourceRoute(r)))))),
            data.entries.length > 0 && h(React.Fragment, null, section('证据', data.entries.length), ...data.entries.map(evidenceCard)),
            data.raw_hits?.length > 0 && h(React.Fragment, null, section('原文命中', data.raw_hits.length),
              box('rw-list', ...data.raw_hits.map(r => linkedSearchRow(r, listRow(r.source_id, TYPES[r.kind], r.title, r.passage, r.status,
                () => browseOnly ? openAnchor({ ...r, start: r.match_offset, quote: route.query }) : source(r))))))) }
        case 'differences': return h(React.Fragment, null,
          button('打开论文分歧扫描任务', () => navigate({ screen: 'jobs' }), 'rw-link'),
          data.disagreements.length ? box('rw-list', ...diffRows(data.disagreements))
            : empty('还没有分歧记录', '扫描已发布论文，找出值得对照的结果。'), pages())
        case 'difference': return h(Difference, { data, route, openAnchor, evidenceCard, source })
        case 'lineage': return h(PaperLineage, paperProps)
        case 'matrix': return h(PaperMatrix, paperProps)
      }
    }
    const active = [route, ...[...trail].reverse()].map(item => item.screen === 'matrix' ? 'lineage' :
      item.screen === 'difference' ? 'differences' : item.screen).find(screen => SCREENS[screen]) || 'sources'
    const refreshData = () => setRefresh(n => n + 1)
    const crumbs = trail.slice(-3)
    const labels = { search:'搜索结果', discover:'语义找论文', hybrid:'混合检索', sections:'来源目录', paths:'多跳证据路径' }
    const routeLabel = target => tabs[target.screen] || target.label || labels[target.screen] || target.name
    const split = !!master
    const navButton = screen => button(h(React.Fragment, null, h(Icon,{name:screen}), h('span',null,tabs[screen])),
      () => navigate({ screen, offset:0 }, true), 'rw-tab', {
        key:screen, 'aria-label':tabs[screen], title:tabs[screen], 'aria-current':active === screen ? 'page' : undefined,
      })
    const taskFailures = nativeTaskFailures ?? taskStatus?.failed ?? 0
    function resize(event) {
      if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
      const bounds = layout.current.getBoundingClientRect()
      if (bounds.width) setWidth(Math.round(Math.max(38,Math.min(74,(bounds.right-event.clientX)/bounds.width*100))))
    }
    const separator = h('div', {
      className:'rw-resize', role:'separator', tabIndex:0, 'aria-orientation':'vertical', 'aria-label':'调整详情宽度',
      'aria-valuemin':38,'aria-valuemax':74,'aria-valuenow':width,
      onPointerDown:e => { e.preventDefault(); e.currentTarget.focus(); e.currentTarget.setPointerCapture(e.pointerId) },
      onPointerMove:resize,
      onKeyDown:e => {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
        e.preventDefault()
        setWidth(n => Math.max(38,Math.min(74,n+(e.key === 'ArrowLeft'? 3 : -3))))
      },
    })
    let main
    if (route.screen === 'passage') {
      main = h(Reader, { key, route, navigate, related: doc => doc.kind === 'paper' && discussionNotes(route.name),
        zotero: h(ZoteroActions, { sourceId:route.name, withCopy:true }) })
    } else if (route.screen === 'jobs' && !browseOnly) {
      main = h(BatchPanel, { updateFailureCount:setNativeTaskFailures, openDifferences:() => navigate({ screen:'differences', offset:0 }) })
    } else if (route.screen === 'discover') {
      main = h(Discovery, { data, busy, error,
        openJobs:() => navigate({screen:'jobs'}),
        retry:refreshData,
        openPaper:paper => navigate({ screen:'passage', name:paper.source_id, label:paper.title, digest:paper.digest,
          offset:Math.max(0,(paper.evidence_start ?? 0)-180), hitStart:paper.evidence_start, hitText:paper.passage, kind:'paper' }),
      })
    } else if (busy) {
      main = h(Skeleton, { route })
    } else if (error && !data) {
      main = box('rw-empty', h('h3', { role:'alert' }, '读取失败'), h('p', null, error), button('重试', refreshData))
    } else if (data) {
      main = h(React.Fragment, null, error && h('p', { className:'rw-index-note', role:'status' }, '刷新失败，仍显示上次读取的内容。'),
        content())
    }
    return h('section', { className:'rw-view', 'aria-label':'研究经验库', 'data-collapsed':collapsed },
      !stylesInHead && h('style', null, allStyles),
      h('header', { className:'rw-header' },
        box('rw-brand', button(collapsed ? '展开导航' : '折叠导航', () => setCollapsed(v => !v), 'rw-nav-toggle', {
          'aria-label':collapsed ? '展开导航' : '折叠导航', 'aria-expanded':!collapsed }),
        h('span', { className:'rw-mark','aria-hidden':true }), h('h1', null, '研究经验库')),
        box('rw-header-actions',
          h(TopSearch, { formEvents, onSearch:search, inputRef:searchInput, query:searchRoute?.query }),
          button(h(React.Fragment, null, h(Icon, { name:'jobs' }), '任务',
            taskFailures > 0 && h('span', { className:'rw-task-failures' }, nf.format(taskFailures))),
          () => navigate({ screen:'jobs' }, true), 'rw-btn rw-header-task', {
            'aria-label':taskFailures > 0 ? '任务，' + nf.format(taskFailures) + ' 项失败' : '任务',
            'aria-current':active === 'jobs' ? 'page' : undefined,
          }))),
      h('div', { className:'rw-workspace' },
        h('nav', { className:'rw-tabs', 'aria-label':'经验库导航' },
          ...PRIMARY.map(navButton),
          button(h(React.Fragment, null, h(Icon, { name:'more' }), h('span', null, '更多')),
            () => setShowMore(open => !open), 'rw-tab', {
              'aria-label':'更多', title:'更多', 'aria-expanded':showMore, 'aria-controls':moreId,
              'data-active':SECONDARY.includes(active),
            }),
          h('div', { id:moreId, className:'rw-nav-extra', hidden:!showMore }, ...SECONDARY.map(navButton))),
        h('div', { className:'rw-content', ref:layout, 'data-split':split, style:{'--rw-inspector-width':width + '%'} },
          split && h('aside', { className:'rw-pane rw-master', 'aria-label':'保留列表', ref:masterScroll,
            onScroll:e => remember(masterKey,e) },
            h('div', {className:'rw-main'}, h('h2',{className:'rw-master-title'},routeLabel(master)), masterContent())),
          split && separator,
          h('main', { className:split ? 'rw-pane rw-inspector' : 'rw-pane', 'aria-busy':busy, ref:mainScroll,
            onScroll:e => remember(key,e) },
            h('div', { className:'rw-main', 'data-screen':route.screen },
              trail.length > 0 && h('nav',{ className:'rw-crumbs', 'aria-label':'页面路径' },
                button('‹ 返回', previous, 'rw-link rw-back'),
                ...crumbs.map((item,i) => h('span',{ key:requestKey(item)+i },
                  h('span',{'aria-hidden':true},' / '),
                  button(routeLabel(item), () => {
                    const absolute = trail.length - crumbs.length + i
                    setRoute(item); setTrail(trail.slice(0,absolute))
                  }, 'rw-link'))),
                h('span',{ 'aria-current':'page' },' / ' + (title || '原文'))),
              box('rw-heading', h('h2',null,title || '原文'), !!task && route.screen !== 'discover' && button('刷新',refreshData,'rw-link')),
              paperWorkspace && box('rw-search-results-tools',
                choices([['lineage','引文脉络'], ['matrix','综述矩阵']], route.screen, screen => {
                  if (screen !== route.screen) navigate({screen, query:route.query, project_id:route.project_id})
                }, '文献关系视图'),
                route.query && button('追踪多跳证据', () => navigate({screen:'paths', query:route.query}), 'rw-link')),
              route.screen === 'sources' && sourceFilters(route, setRoute, data),
              route === searchRoute && box('rw-search-results-tools',
                choices(SEARCH_MODES, route.screen, mode => search(route.query, mode), '检索方式'),
                button('追踪多跳证据', () => navigate({ screen:'paths', query:route.query }), 'rw-link')),
              main)))),
      copy && h(CopyDialog,{text:copy,close:() => setCopy('')}),
      toast && h('div',{ className:'rw-toast', role:'status' },toast))
  }
  return WikiBrowser
}
