import { wikiStyles } from './style.mjs'
import { compactGraph } from './graph.mjs'

const TYPES = { paper: '论文', note: '笔记', trajectory: '执行轨迹', exemplar: '范例', chat: '问答', source: '来源', problem: '研究问题', method: '方法', claim: '发现', gap: '研究空白', entry: '证据', disagreement: '分歧' }
const STATE = { ready: '已发布', pending: '待提炼', pending_update: '新版待提炼', unreviewed: '尚未复核', supported: '引文支持', contradicted: '引文反驳', insufficient: '证据不足', candidate: '候选分歧', different_conditions: '条件不同', comparable_opposite: '可比且方向相反', insufficient_evidence: '证据不足', needs_review: '需要复核' }
const PRIMARY = { sources: '资料', discover: '找相关论文', differences: '研究分歧', graph: '关系图', hub: '课题与审计', cards: '范例与 Agent 经验', jobs: '任务' }
const SIZE = 18
const PASSAGE_SIZE = 1800
const nf = new Intl.NumberFormat('zh-CN')
const initial = { screen: 'sources', offset: 0 }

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
    case 'communities': return ['communities', { label_type: type || 'problem', ...(name && { community: name }), limit: SIZE, offset }]
    case 'paths': return ['paths', { query, limit: 12 }]
    case 'hybrid': return ['hybrid_search', { query, limit: 18 }]
    case 'jobs': return browseOnly ? ['job_status', {}] : null
    case 'sources': return ['status', { limit: SIZE, offset }]
    case 'page': return ['page', { page_type: type, name, limit: SIZE, offset }]
    case 'progress': return ['progress', { source_id: name, limit: SIZE, offset }]
    case 'search': return ['search', { query, limit: 24, include_raw: true, ...(browseOnly && { include_titles: true }) }]
    case 'discover': return query ? ['discover', { query, limit: 12 }] : null
    case 'passage': return ['read', { source_id: name, digest: route.digest, offset, limit: PASSAGE_SIZE }]
    case 'compare': return ['compare', { problem: name, limit: 40 }]
    case 'differences': return ['list_disagreements', { limit: SIZE, offset }]
    case 'difference': return ['read_disagreement', { disagreement_id: name }]
    case 'graph': return ['graph', { limit: 40, ...(query ? { query } : {}) }]
    default: throw new Error('未知 Wiki 页面')
  }
}

export function createWikiView(React, request, control, { browseOnly = false } = {}) {
  const tabs = browseOnly ? { ...PRIMARY, hub: '研究课题' } : PRIMARY
  const { createElement: h, useState, useRef, useEffect } = React
  const box = (className, ...children) => h('div', { className }, ...children)
  const button = (label, onClick, className = 'rw-btn', extra = {}) =>
    h('button', { type: 'button', className, onClick, ...extra }, label)
  const badge = code => code ? h('span', { className: 'rw-badge', 'data-state': code }, STATE[code] || code) : null
  const empty = (title, detail) => box('rw-empty', h('h3', null, title), detail && h('p', null, detail))
  const section = (title, count) => h('h3', { className: 'rw-section-title' }, title, count != null && h('small', null, nf.format(count)))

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

  function Discovery({ query, submit, data, busy, error, retry, openJobs, openPaper }) {
    const [draft, setDraft] = useState(query || '')
    useEffect(() => setDraft(query || ''), [query])
    const submitDraft = event => {
      event.preventDefault()
      const question = draft.trim()
      if (question) submit(question)
    }
    const coverage = data?.coverage
    const partial = data?.semantic_available && coverage && !coverage.complete
    return h(React.Fragment, null,
      h('form', { role: 'search', 'aria-label': '用自然语言找论文', className: 'rw-discovery-form', ...formEvents(submitDraft) },
        h('label', null, '你想找哪方面的论文？',
          h('input', { type: 'search', value: draft, onChange: e => setDraft(e.target.value),
            placeholder: '例如：智能体犯错后，怎样借助以前的经验恢复？' })),
        h('button', { className: 'rw-btn', type: 'submit', disabled: !draft.trim() || (busy && query === draft.trim()) }, '查找论文')),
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
              button(bodyMatch ? '查看命中原文' : '阅读论文原文', () => openPaper(paper), 'rw-link'))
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

  function BatchPanel({ openDifferences }) {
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
    return h('details', null, h('summary', null, label), h('p', null, text))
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

  function originalPassage(data, route) {
    const location = data.page_ranges?.map(range => range.page) || []
    const text = Array.from(data.content)
    const start = route.hitStart == null ? -1 : route.hitStart - data.offset
    const hit = start >= 0 && route.hitText && text.slice(start, start + Array.from(route.hitText).length).join('') === route.hitText
    const end = hit ? start + Array.from(route.hitText).length : start
    return h(React.Fragment, null,
      data.snapshot === 'published' && h('p', { className: 'rw-index-note', role: 'status' },
        '这篇论文已有更新。这里显示检索时命中的旧版原文，重新搜索可查看新版。'),
      h('p', { className: 'rw-meta' },
      '原文字符 ' + nf.format(data.offset) + ' – ' + nf.format(data.end_offset) +
      (location.length ? ' · PDF 第 ' + location.join('、') + ' 页' : '')),
      h('blockquote', null, hit ? h(React.Fragment, null, text.slice(0, start).join(''),
        h('mark', null, route.hitText), text.slice(end).join('')) : data.content))
  }

  function Graph({ data, navigate, route }) {
    const [selected, select] = useState(null)
    const [query, setQuery] = useState(route.query || '')
    const [more, setMore] = useState(false)
    const [compact, setCompact] = useState(true)
    const [supportId, setSupportId] = useState(null)
    const { nodes, edges } = compact ? compactGraph(data) : data
    const byId = new Map(data.nodes.map(n => [n.id, n]))
    const current = nodes.find(n => n.id === selected) || nodes.find(n => n.type === 'problem') || nodes[0]
    const entryNodes = data.nodes.filter(n => n.type === 'entry')
    const adjacent = new Map()
    for (const edge of edges) {
      if (edge.source === current?.id) adjacent.set(edge.target, edge)
      if (edge.target === current?.id) adjacent.set(edge.source, edge)
    }
    const neighbors = [...adjacent.keys()].map(id => byId.get(id)).filter(Boolean)
    if (compact) neighbors.sort((a, b) => adjacent.get(b.id).entryIds.length - adjacent.get(a.id).entryIds.length || a.label.localeCompare(b.label))
    const displayed = neighbors.slice(0, more ? undefined : 10)
    const evidenceIds = compact && adjacent.get(supportId)?.entryIds
    const choose = id => { select(id); setMore(false); setSupportId(null) }
    const changeMode = mode => { setCompact(mode); setMore(false); setSupportId(null) }
    const open = node => {
      if (node.type === 'disagreement') navigate({ screen: 'difference', name: node.disagreement_id, label: node.label })
      else if (node.type === 'entry' || node.type === 'source') navigate({ screen: 'page', type: 'source', name: node.source_id, label: node.type === 'source' ? node.label : byId.get('source:' + node.source_id)?.label })
      else navigate({ screen: 'page', type: node.type, name: node.label, label: node.label })
    }
    const nodeCaption = node => {
      if (node.type !== 'entry') return node.label
      const source = byId.get('source:' + node.source_id)?.label || node.source_id
      return source + ' · ' + node.label
    }
    return h(React.Fragment, null,
      h('form', { className: 'rw-inline-form', ...formEvents(e => { e.preventDefault(); navigate({ screen: 'graph', query: query.trim() }) }) },
        h('input', { value: query, onChange: e => setQuery(e.target.value), 'aria-label': '筛选关系图', placeholder: '按研究问题、方法或来源筛选' }),
        h('button', { className: 'rw-btn', type: 'submit' }, '筛选关系图')),
      box('rw-chips', ...['problem','method'].map(type => button(TYPES[type] + '社区', () => navigate({ screen:'communities', type }), 'rw-chip', { key:type }))),
      route.query && button('查看匹配概念的多跳证据路径', () => navigate({ screen:'paths', query:route.query }), 'rw-link'),
      h('div', { className: 'rw-graph-mode', role: 'group', 'aria-label': '图谱显示方式' },
        button('核心关系', () => changeMode(true), 'rw-chip', { 'aria-pressed': compact }),
        button('完整证据图', () => changeMode(false), 'rw-chip', { 'aria-pressed': !compact })),
      current ? h(React.Fragment, null,
        h('label', { className: 'rw-node-select' }, '查看节点', h('select', { value: current.id, onChange: e => choose(e.target.value) },
          nodes.map(n => h('option', { key: n.id, value: n.id }, TYPES[n.type] + ' · ' + nodeCaption(n))))),
        box(compact ? 'rw-compact-graph' : 'rw-graph',
          box('rw-origin', h('span', { className: 'rw-kicker' }, TYPES[current.type]), h('h3', null, nodeCaption(current)),
            button(current.type === 'entry' ? '查看来源' : '打开详情', () => open(current), 'rw-link')),
          compact && displayed.length > 0 && h('svg', { className: 'rw-branches', viewBox: '0 0 100 ' + displayed.length * 64,
            preserveAspectRatio: 'none', 'aria-hidden': true, focusable: false }, displayed.map((node, i) => {
              const start = displayed.length * 32, end = i * 64 + 32
              return h('path', { key: node.id, d: 'M0 ' + start + ' C45 ' + start + ' 55 ' + end + ' 100 ' + end,
                strokeWidth: Math.min(4, 1 + Math.log2(adjacent.get(node.id).entryIds.length)), vectorEffect: 'non-scaling-stroke' })
            })),
          box(compact ? 'rw-compact-neighbors' : 'rw-neighbors', ...displayed.map(n =>
            h('div', { key: n.id, className: compact ? 'rw-compact-node' : undefined },
              h('button', { className: 'rw-neighbor', onClick: () => choose(n.id), type: 'button', title: nodeCaption(n) },
                h('span', { className: 'rw-type' }, TYPES[n.type]), h('span', null, nodeCaption(n)), h('span', { 'aria-hidden': true }, '›')),
              compact && button(adjacent.get(n.id).entryIds.length + ' 条证据', () => setSupportId(supportId === n.id ? null : n.id), 'rw-count-link', {
                'aria-label': '查看与' + nodeCaption(n) + '的关联证据', 'aria-expanded': supportId === n.id,
              }))), compact && !displayed.length && h('small', null, '该节点暂无问题或方法关联。'))),
        neighbors.length > 10 && button(more ? '收起' : '显示其余 ' + (neighbors.length - 10) + ' 项', () => setMore(!more), 'rw-link'),
        evidenceIds && h('section', { 'aria-label': '关联证据' }, section('关联证据', evidenceIds.length), ...evidenceIds.map(id => {
          const entry = byId.get(id)
          return h('article', { className: 'rw-evidence', key: id }, h('h4', null, nodeCaption(entry)),
            entry.evidence_page != null && h('small', null, 'PDF 第 ' + entry.evidence_page + ' 页' + (entry.evidence_page_verified === false ? '（待核）' : '')),
            h('blockquote', null, entry.evidence), button('在完整证据图中查看', () => { changeMode(false); choose(id) }, 'rw-link'))
        })),
        current.type === 'entry' && box('rw-evidence', badge(current.review_status),
          current.evidence_page != null && h('small', null, 'PDF 第 ' + current.evidence_page + ' 页' + (current.evidence_page_verified === false ? '（待核）' : '')),
          current.evidence && h('blockquote', null, current.evidence),
          current.evidence_truncated && h('small', null, '此处为引文节选。'),
          current.condition && h('p', null, '实验条件　' + current.condition)),
        h('p', { className: 'rw-meta' }, '本图含 ' + entryNodes.length + ' 条证据' + (data.truncated ? '，仅显示部分结果，可缩小筛选范围。' : '。'))
      ) : empty('没有匹配的关系', '有已发布的证据后，可以在这里查看来源、问题和方法之间的联系。'))
  }

  function Paths({ data, open }) {
    const [selected, setSelected] = useState(0)
    const entry = data.entries[selected]
    if (!entry) return empty('没有找到能回到原文的路径')
    const nodes = new Map(data.nodes.map(n => [n.id, n]))
    const community = entry.path.map(id => nodes.get(id)).find(n => ['community','domain'].includes(n?.type))
    return h(React.Fragment, null,
      box('rw-chips', ...data.entries.map((e, i) => button('路径 ' + (i + 1), () => setSelected(i), 'rw-chip',
        { key: e.source_id + '/' + e.ordinal, 'aria-pressed': i === selected }))),
      community && h('p', { className: 'rw-meta' }, '概念社区 · ' + community.label),
      h('ol', { className: 'rw-path' }, entry.path.map((id, i) => {
        const link = i > 0 && data.edges.find(e => (e.source === entry.path[i-1] && e.target === id) || (e.target === entry.path[i-1] && e.source === id))
        return h('li', { key: id }, link && h('small', null, link.type + ' · '), nodes.get(id)?.label ?? id)
      })),
      h('blockquote', null, entry.evidence), button('查看原文', () => open(entry)))
  }

  function WikiBrowser() {
    const [route, setRoute] = useState(initial)
    const [trail, setTrail] = useState([])
    const [query, setQuery] = useState('')
    const [refresh, setRefresh] = useState(0)
    const [response, setResponse] = useState(null)
    const scroll = useRef(null)
    const key = JSON.stringify([route, refresh])
    useEffect(() => {
      let live = true
      const controller = new AbortController()
      const task = payload(route, browseOnly)
      if (!task) return
      const [action, params] = task
      Promise.resolve().then(() => request(action, params, controller.signal)).then(
        data => { if (live) setResponse({ key, data }) },
        err => { if (live) setResponse({ key, error: err?.message || String(err) }) },
      )
      if (scroll.current) scroll.current.scrollTop = 0
      return () => { live = false; controller.abort() }
    }, [key])
    const idle = (route.screen === 'jobs' && !browseOnly) || (route.screen === 'discover' && !route.query)
    const busy = !idle && response?.key !== key
    const data = response?.key === key && response?.data
    const pageDigest = data?.entries?.[0]?.digest || route.digest || data?.digest
    const navigate = (next, tab = false) => {
      if (tab) { setTrail([]); setQuery('') }
      else if (JSON.stringify(next) !== JSON.stringify(route)) setTrail(prev => [...prev, route])
      setRoute(next)
    }
    const previous = () => { setRoute(trail.at(-1) || initial); setTrail(trail.slice(0, -1)) }
    const source = row => {
      const pending = row.status === 'pending' && !row.published_digest && !row.pending_update
      const screen = pending ? (browseOnly ? 'passage' : 'progress') : 'page'
      navigate({ screen, type: 'source', name: row.source_id, label: row.title || row.source_id,
        ...(browseOnly && { digest: screen === 'page' ? row.published_digest || row.digest : row.digest }) })
    }
    const topic = item => navigate({ screen: 'page', type: item.page_type, name: item.name, label: item.label })
    const difference = row => navigate({ screen: 'difference', name: row.disagreement_id, label: row.title })
    const title = tabs[route.screen] || ({ search: '搜索结果', passage: route.label, page: data?.title || route.label || route.name, progress: route.label || route.name,
      compare: route.name, difference: route.label || '分歧记录', ledger: route.label, lint: '证据与页面巡检', card: route.label,
      examples: '写作范例', hybrid: '混合检索', sections: '来源目录', paths: '多跳证据路径', communities: route.name || '概念社区' })[route.screen]
    const listRow = (id, category, label, meta, state, click) => h('button', { type: 'button', className: 'rw-row', key: id, onClick: click },
      h('span', { className: 'rw-type' }, category), h('span', { className: 'rw-row-title' }, label, meta && h('small', null, meta)),
      badge(state), h('span', { className: 'rw-arrow', 'aria-hidden': true }, '›'))
    const pages = () => {
      const offset = route.offset || 0
      if (!offset && data.next_offset == null) return null
      return h('nav', { className: 'rw-pages', 'aria-label': '分页' },
        button('上一页', () => setRoute({ ...route, offset: Math.max(0, offset - SIZE) }), 'rw-btn', { disabled: offset === 0 }),
        h('span', { className: 'rw-meta' }, '第 ' + (Math.floor(offset / SIZE) + 1) + ' 页'),
        button('下一页', () => setRoute({ ...route, offset: data.next_offset }), 'rw-btn', { disabled: data.next_offset == null }))
    }
    const diffRows = records => records.map(row => listRow(row.disagreement_id, '分歧', row.title,
      row.reference_count != null ? row.reference_count + ' 条证据' : '', row.effective_status, () => difference(row)))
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
        browseOnly && e.source_id && e.evidence_start != null && button('查看引文原文', () => openAnchor(e), 'rw-link'),
        (e.evidence_truncated || e.evidence_length > [...(e.evidence || '')].length) && h('small', null, '当前展示引文节选。'),
        e.interpretation && h('p', null, '解读　' + e.interpretation),
        e.review_reason && h('details', null, h('summary', null, (({ model: '模型', human: '人工' })[e.reviewer] || '') + '复核依据'), h('p', null, e.review_reason)))
    }
    const openAnchor = e => navigate({ screen: 'passage', name: e.source_id, label: e.title || e.source_id,
      digest: e.digest, offset: Math.max(0, (e.evidence_start ?? e.start ?? 0) - 90),
      hitStart: e.evidence_start ?? e.start, hitText: e.evidence_quote || e.evidence || e.quote })
    function content() {
      switch (route.screen) {
        case 'jobs': return h(SharedTaskPanel, { data, openDifferences: () => navigate({ screen: 'differences', offset: 0 }) })
        case 'hub': return h(React.Fragment, null, !browseOnly && button('运行证据与页面巡检', () => navigate({ screen: 'lint' })),
          section('研究课题', data.items.length), ...data.items.map(p => listRow(p.project_id, '课题', p.title, p.public_terms.join(' · '), '',
            () => navigate({ screen: 'ledger', name: p.project_id, label: p.title }))),
          !data.items.length && empty('尚未建立课题', '在可写会话中说“在研究经验库里建立一个课题”，并给出课题名称。'))
        case 'ledger': return h(React.Fragment, null, section('主张与证据', data.items.length), ...data.items.map(c =>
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
          !data.items.length && empty('还没有经验卡', '先导入选定的执行记录，再让会话把其中一次成功或失败整理成卡片。'))
        case 'card': return h(React.Fragment,null,h('p',null,data.trigger),h('ol',null,...(data.steps || []).map((s,i)=>h('li',{key:i},s))),
          h('p',null,data.result),h('blockquote',null,data.source.quote),button('查看原始记录',()=>openAnchor(data.source)))
        case 'examples': return h(React.Fragment,null,...data.items.map(e => h('article',{key:e.exemplar_id,className:'rw-evidence'},
          h('h3',null,e.title),h('p',null,e.story_pattern),h('p',null,e.reusable_techniques),h('small',null,e.do_not_copy_boundary),
          button('查看来源',()=>openAnchor(e),'rw-link'))),!data.items.length && empty('尚未收录写作范例'))
        case 'sections': return h(React.Fragment,null,...data.sections.map(s=>listRow(s.ordinal,'章节',s.title,s.start_page?'第 '+s.start_page+' 页':'', '',
          ()=>openAnchor({source_id:data.source_id,digest:data.digest,title:s.title,start:s.start}))), !data.sections.length && empty('没有可用目录'))
        case 'communities': return h(React.Fragment,null,...data.items.map((c,i) => listRow(i,route.name?'成员':'社区',
          c.canonical || c.community, route.name ? c.finding_count+' 条证据' : c.label_count+' 个概念 · '+c.domain,'',
          () => navigate(route.name ? {screen:'paths',query:c.canonical} : {screen:'communities',type:route.type,name:c.community}))),
          !data.items.length && empty('尚未建立概念社区','在可写会话中让研究经验库为研究问题或方法建立概念社区。'), pages())
        case 'paths': return h(Paths,{key, data,open:openAnchor})
        case 'hybrid': return h(React.Fragment,null,h('p',{className:'rw-meta'},data.channels.join(' · ')),data.detail && h('p',null,data.detail),
          ...data.hits.map((r,i)=>listRow(i,TYPES[r.kind],r.title,r.passage?.slice(0,320),'',()=>r.evidence_start!=null?openAnchor(r):source(r))),!data.hits.length && empty('没有找到匹配证据'))
        case 'passage': {
          if (!browseOnly) return originalPassage(data, route)
          const slice = offset => setRoute({ ...route, digest: data.digest, offset })
          return h(React.Fragment, null,
            box('rw-chips', button('来源目录', () => navigate({ screen: 'sections', name: route.name, digest: data.digest }), 'rw-chip'),
              button('提炼进度', () => navigate({ screen: 'progress', name: route.name, label: route.label }), 'rw-chip'),
              data.snapshot === 'published' && button('阅读最新原文', () => navigate({screen:'passage', name:route.name, label:data.title || route.label}), 'rw-chip')),
            originalPassage(data, route),
            h('nav', { className: 'rw-pages', 'aria-label': '原文分页' },
              button('上一段', () => slice(Math.max(0, data.offset - PASSAGE_SIZE)), 'rw-btn', { disabled: data.offset === 0 }),
              h('span', { className: 'rw-meta' }, '共 ' + nf.format(data.total_length) + ' 个字符'),
              button('下一段', () => slice(data.next_offset), 'rw-btn', { disabled: data.next_offset == null })))
        }
        case 'sources': return h(React.Fragment, null,
          box('rw-counts', h('span', null, '已发布 ', h('b', null, nf.format(data.counts.ready))),
            h('span', null, '待提炼 ', h('b', null, nf.format(data.counts.pending)))),
          data.sources.length ? box('rw-list', ...data.sources.map(row => listRow(row.source_id, TYPES[row.kind], row.title,
            nf.format(row.entry_count) + ' 条证据', row.pending_update ? 'pending_update' : row.status, () => source(row))))
            : empty('经验库里还没有资料', browseOnly ? '在对话中让研究经验库保存一份资料，再刷新本页。' : '在 Harness 对话中导入论文文件夹，或保存一段问答，再刷新本页。'), pages())
        case 'progress': return h(React.Fragment, null,
          box('rw-article-head', badge(data.status), h('span', { className: 'rw-meta' }, nf.format(data.covered_chars) + ' / ' + nf.format(data.total_length) + ' 个字符已提炼')),
          h('progress', { value: data.covered_chars, max: Math.max(1, data.total_length), 'aria-label': '提炼进度' }),
          data.status === 'ready' && button('打开已发布页面', () => source({ ...data, status: 'ready' })),
          data.checkpoints?.length ? h(React.Fragment, null, section('已保存片段'), ...data.checkpoints.map(item => h('article', { key: item.start, className: 'rw-evidence' },
            h('small', null, '字符 ' + nf.format(item.start) + ' – ' + nf.format(item.end)), h('p', null, item.summary),
            item.notes?.length > 0 && h('details', null, h('summary', null, '提炼记录'), ...item.notes.map((note, i) => h('p', { key: i }, note)))))) : empty('等待提炼', browseOnly ? '可在对话中让研究经验库提炼这份资料。' : '可以在任务页继续处理已有资料。'), pages())
        case 'page': return h(React.Fragment, null,
          box('rw-article-head', h('span', { className: 'rw-meta' }, TYPES[route.type] + ' · ' + data.entry_count + ' 条证据'),
            data.pending_update && badge('pending_update'),
            route.type === 'problem' && button('对照各来源证据', () => navigate({ screen: 'compare', name: route.name }), 'rw-link')),
          !browseOnly && route.type === 'problem' && h(AnalyzeButton, { key: route.name, problem: route.name, onResult: () => setRefresh(n => n + 1) }),
          browseOnly && route.type === 'source' && (!data.pending_update || pageDigest) && button(data.pending_update ? '阅读已发布原文' : '阅读来源原文', () => navigate({screen:'passage', name:route.name, digest:pageDigest, label:data.title || route.name}), 'rw-link'),
          browseOnly && route.type === 'source' && data.pending_update && button('阅读最新原文', () => navigate({screen:'passage', name:route.name, label:data.title || route.name}), 'rw-link'),
          route.type === 'source' && button('打开来源目录', () => navigate({ screen:'sections', name:route.name, digest:browseOnly ? pageDigest : data.digest }), 'rw-link'),
          data.summary && h(React.Fragment, null, section('摘要'), h('p', { className: 'rw-reason' }, data.summary)),
          section('证据', data.entry_count),
          data.entries.length ? data.entries.map(evidenceCard) : empty('暂无证据条目', data.no_findings_reason),
          data.related_pages.length > 0 && h(React.Fragment, null, section('关联页面'),
            box('rw-chips', ...data.related_pages.map(r => button(TYPES[r.page_type] + ' · ' + r.label, () => topic(r), 'rw-chip', { key: r.page_type + r.name })))),
          data.disagreements?.length > 0 && h(React.Fragment, null, section('关联分歧'), box('rw-list', ...diffRows(data.disagreements))), pages())
        case 'compare': return h(React.Fragment, null,
          h('p', { className: 'rw-meta' }, '关联 ' + data.source_count + ' 个来源 · 此页列出 ' + data.entries.length + ' 条证据' + (data.truncated ? '（部分结果）' : '')),
          data.entries.length ? data.entries.map(evidenceCard) : empty('暂无可对照的证据'))
        case 'search': {
          const titles = data.title_hits || []
          const found = titles.length + data.entries.length + data.summaries.length + (data.raw_hits?.length || 0)
          return h(React.Fragment, null, h('p', { className: 'rw-meta' }, '查询“' + route.query + '”'),
            box('rw-chips', button('混合检索',()=>navigate({screen:'hybrid',query:route.query}),'rw-chip'),
              button('追踪多跳证据',()=>navigate({screen:'paths',query:route.query}),'rw-chip')),
            !found && empty('没有搜到匹配的资料', '可以尝试较短的原文短语，或使用问题和方法的名称。'),
            titles.length > 0 && h(React.Fragment, null, section('资料标题', titles.length),
              box('rw-list', ...titles.map(r => listRow(r.source_id, TYPES[r.kind], r.title, '', r.status, () =>
                navigate({ screen: 'passage', name: r.source_id, label: r.title, digest: r.digest }))))),
            data.summaries.length > 0 && h(React.Fragment, null, section('来源摘要', data.summaries.length),
              box('rw-list', ...data.summaries.map(r => listRow(r.source_id, TYPES[r.kind], r.title, r.summary, r.pending_update ? 'pending_update' : '', () => source(r))))),
            data.entries.length > 0 && h(React.Fragment, null, section('证据', data.entries.length), ...data.entries.map(evidenceCard)),
            data.raw_hits?.length > 0 && h(React.Fragment, null, section('原文命中', data.raw_hits.length),
              box('rw-list', ...data.raw_hits.map(r => listRow(r.source_id, TYPES[r.kind], r.title, r.passage, r.status, () =>
                browseOnly ? openAnchor({ ...r, start: r.match_offset, quote: route.query }) : source(r)))))) }
        case 'differences': return h(React.Fragment, null,
          button('打开论文分歧扫描任务', () => navigate({ screen: 'jobs' }), 'rw-link'),
          data.disagreements.length ? box('rw-list', ...diffRows(data.disagreements))
            : empty('还没有分歧记录', '扫描已发布论文，找出值得对照的结果。'), pages())
        case 'difference': return h(React.Fragment, null,
          box('rw-article-head', badge(data.effective_status), data.stale && h('span', { className: 'rw-meta' }, '原判定为' + STATE[data.status])),
          h('p', { className: 'rw-reason' }, data.reason),
          Object.keys(data.conditions || {}).length > 0 && h(React.Fragment, null, section('可比条件'), h('dl', { className: 'rw-conditions' },
            Object.entries(data.conditions).map(([k, v]) => h('div', { key: k },
              h('dt', null, ({ dataset_or_task: '数据或任务', metric: '指标', baseline: '基线', budget: '预算' })[k]),
              h('dd', null, ({ match: '可比', different: '不同', unknown: '未知', not_applicable: '不适用' })[v.assessment] + ' · ' + v.detail))))),
          section('双方证据', data.entries.length), ...data.entries.map(ref => h('div', { key: JSON.stringify([ref.source_id, ref.ordinal]), className: 'rw-reference' },
            h('small', { className: 'rw-meta' }, ({ positive: '正向', negative: '反向', neutral: '中性', unclear: '方向待定' })[ref.direction] +
              (ref.issue ? ' · ' + ({ source_updated: '来源已有更新', evidence_review_downgraded: '证据需重新评估', entry_missing: '原条目已不可用', entry_changed: '原条目已变化' })[ref.issue] : '')),
            ref.entry ? evidenceCard(ref.entry) : h('p', null, ref.source_id + ' · 引用版本 ' + ref.digest.slice(0, 12)))))
        case 'graph': return h(Graph, { key, data, navigate, route })
      }
    }
    const active = PRIMARY[route.screen] ? route.screen : route.screen === 'difference' ? 'differences' :
      [...trail].reverse().find(r => PRIMARY[r.screen])?.screen || 'sources'
    return h('section', { className: 'rw-view', 'aria-label': '研究经验库', ref: scroll },
      h('style', null, wikiStyles),
      box('rw-wrap', h('header', { className: 'rw-header' },
        box('rw-brand', h('span', { className: 'rw-mark', 'aria-hidden': true }), h('h1', null, '研究经验库')),
        route.screen !== 'discover' && h('form', { className: 'rw-search', role: 'search', ...formEvents(e => { e.preventDefault(); if (query.trim()) navigate({ screen: 'search', query: query.trim() }) }) },
          h('input', { type: 'search', 'aria-label': '搜索经验库', placeholder: '搜索问题、方法或原文', value: query, onChange: e => setQuery(e.target.value) }),
          h('button', { className: 'rw-btn', type: 'submit', disabled: !query.trim() }, '搜索'))),
      h('nav', { className: 'rw-tabs', 'aria-label': '经验库导航' }, Object.entries(tabs).map(([id, label]) =>
        button(label, () => navigate({ screen: id, offset: 0 }, true), 'rw-tab', { key: id, 'aria-current': active === id ? 'page' : undefined }))),
      h('main', { className: 'rw-main', 'aria-busy': busy },
        trail.length > 0 && button('‹ 返回', previous, 'rw-link rw-back'),
        box('rw-heading', h('h2', null, title), !idle && route.screen !== 'discover' && button('刷新', () => setRefresh(prev => prev + 1), 'rw-link')),
        route.screen === 'jobs' && !browseOnly ? h(BatchPanel, { openDifferences: () => navigate({ screen: 'differences', offset: 0 }) }) : route.screen === 'discover' ? h(Discovery, { query: route.query, data, busy, error: !idle && !busy && response?.error,
          openJobs: () => navigate({ screen: 'jobs' }),
          submit: question => question === route.query ? setRefresh(prev => prev + 1) : navigate({ screen: 'discover', query: question }),
          retry: () => setRefresh(prev => prev + 1),
          openPaper: paper => navigate({ screen: 'passage', name: paper.source_id, label: paper.title, digest: paper.digest,
            offset: Math.max(0, (paper.evidence_start ?? 0) - 180), hitStart: paper.evidence_start, hitText: paper.passage }) }) :
        busy ? h('p', { role: 'status', className: 'rw-notice' }, '正在读取本地经验库…') :
        response?.error ? box('rw-empty', h('h3', { role: 'alert' }, '读取失败'), h('p', null, response.error),
          route.screen === 'passage' && h('p', null, '如果论文已更新或移除，请返回并重新检索。'),
          button('重试', () => setRefresh(prev => prev + 1))) : data && content())))
  }
  return WikiBrowser
}
