export const paperStyles = `
.rw-paper-workspace {display:grid;gap:13px;min-width:0}
.rw-paper-controls {display:flex;flex-wrap:wrap;gap:8px 14px;align-items:end}
.rw-paper-controls label {display:grid;gap:3px;font-size:12px;color:var(--rw-muted)}
.rw-paper-controls input,.rw-paper-controls select {color:var(--rw-ink);max-width:100%;min-height:34px}
.rw-paper-query {display:flex;align-items:end;gap:6px;flex:1 1 265px}
.rw-paper-query label {flex:1}
.rw-paper-summary {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 12px}
.rw-paper-focus {display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;border-inline-start:3px solid var(--rw-accent);padding:8px 11px;background:var(--rw-tint)}
.rw-paper-focus strong {flex:1 1 200px}
.rw-paper-legend {display:flex;flex-wrap:wrap;gap:5px 14px;font-size:12px;color:var(--rw-muted)}
.rw-paper-legend span {display:inline-flex;align-items:center;gap:5px}
.rw-paper-legend i {width:21px;border-top:1.5px solid var(--rw-cite)}
.rw-paper-legend .rw-paper-flag {border-top:1.5px dashed var(--rw-flag)}
.rw-paper-workspace,.rw-paper-relations {--rw-cite:light-dark(#5f6978,#9da9b7);--rw-flag:light-dark(#a83448,#ff8b9e)}
.rw-paper-scroll {overflow:auto;max-width:100%;border:1px solid var(--rw-line);border-radius:8px;background:var(--rw-paper);overscroll-behavior-inline:contain}
.rw-paper-scroll:focus-visible {outline:2px solid var(--rw-accent);outline-offset:-2px}
.rw-paper-diagram {display:grid;gap:10px;align-items:start;min-width:0;container-type:inline-size}
.rw-paper-plot {display:grid;gap:10px;align-items:start;min-width:0}
.rw-paper-plot-chart {display:grid;gap:8px;min-width:0}
.rw-paper-plot[data-inspecting=true] {grid-template-columns:minmax(0,1fr) minmax(230px,31%)}
.rw-paper-plot .rw-paper-scroll {max-height:min(70vh,44rem)}
.rw-paper-plot > aside {position:sticky;top:0;min-width:0;max-height:min(70vh,44rem);overflow:auto}
@container (max-width: 730px) {
  .rw-paper-plot[data-inspecting=true] {grid-template-columns:minmax(0,1fr)}
  .rw-paper-plot > aside {grid-row:1;position:relative;max-height:min(45vh,24rem)}
}
.rw-paper-chart {position:relative;display:grid;width:max-content;min-width:100%;column-gap:32px;row-gap:12px;padding:0 30px 14px 0;align-items:stretch;isolation:isolate}
.rw-paper-axis {grid-row:1;font-size:12px;color:var(--rw-muted);background:var(--rw-paper);border-bottom:1px solid var(--rw-line);padding:9px 0 6px;z-index:2}
.rw-paper-axis-first,.rw-paper-lane {position:sticky;left:0;padding:9px 10px;border-inline-end:1px solid var(--rw-line);background:var(--rw-wash);z-index:3}
.rw-paper-lane {border-radius:0 5px 5px 0;align-self:stretch;font-weight:620;font-size:12px}
.rw-paper-band {background:color-mix(in srgb,var(--rw-wash) 63%,var(--rw-paper));border-block:1px solid var(--rw-line);pointer-events:none}
.rw-paper-card {position:relative;z-index:2;min-width:0;min-height:58px;background:var(--rw-paper);border:1px solid var(--rw-line);border-radius:7px;padding:8px 9px;text-align:start;font-weight:610;line-height:1.4}
.rw-paper-card:hover,.rw-paper-card[aria-pressed=true] {background:var(--rw-tint);border-color:var(--rw-accent)}
.rw-paper-card small {display:block;margin-top:4px;font-weight:400}
.rw-paper-edges {position:absolute;inset:0;z-index:1;pointer-events:none;overflow:visible}
.rw-paper-edge {cursor:pointer}
.rw-paper-edge path {fill:none}
.rw-paper-edge .rw-paper-hit {stroke:transparent;stroke-width:13px;pointer-events:stroke}
.rw-paper-edge .rw-paper-link {stroke:var(--rw-cite);stroke-width:1.35px}
.rw-paper-edge[data-relation-kind=disagreement] .rw-paper-link {stroke:var(--rw-flag);stroke-dasharray:4 4}
.rw-paper-edge:is(:hover,:focus-visible,[aria-pressed=true]) .rw-paper-link {stroke-width:3px}
.rw-paper-edge:focus-visible {outline:none}
.rw-paper-evidence {display:grid;gap:5px;border:1px solid var(--rw-line);border-radius:8px;padding:12px;min-width:0}
.rw-paper-evidence header {display:flex;align-items:start;justify-content:space-between;gap:12px}
.rw-paper-evidence blockquote {margin:5px 0}
.rw-paper-primary-evidence {border-top:1px solid var(--rw-line);padding-top:6px;margin-top:4px}
.rw-relation-access summary {cursor:pointer;font-size:12px;color:var(--rw-muted)}
.rw-relation-access ul {margin:5px 0;padding-inline-start:20px}
.rw-paper-conditions {display:grid;gap:4px;margin:5px 0}
.rw-paper-conditions div {display:grid;grid-template-columns:minmax(5em,7em) minmax(0,1fr);gap:6px;font-size:12px}
.rw-paper-conditions dt {color:var(--rw-muted)}
.rw-matrix-table {width:100%;min-width:680px;border-collapse:collapse;font-size:13px;line-height:1.4}
.rw-matrix-table :is(th,td) {padding:8px 9px;border-bottom:1px solid var(--rw-line);vertical-align:top;text-align:start}
.rw-matrix-table thead {background:var(--rw-wash)}
.rw-matrix-table th[scope=col]:nth-child(n+4) {white-space:nowrap}
.rw-matrix-table th[scope=row] {min-width:200px;width:35%;font-weight:590}
.rw-matrix-theme th {background:var(--rw-tint);border-top:1px solid var(--rw-line);font-size:12px}
.rw-matrix-theme button {display:inline-flex;align-items:baseline;gap:7px;min-width:0}
.rw-matrix-tags {display:flex;flex-wrap:wrap;gap:4px}
.rw-matrix-tags button[aria-pressed=true] {color:var(--rw-accent);border-color:var(--rw-accent)}
.rw-matrix-evidence > td {background:var(--rw-wash)}
.rw-matrix-evidence .rw-paper-evidence {background:var(--rw-paper)}
.rw-matrix-count {font-variant-numeric:tabular-nums;white-space:nowrap}
.rw-paper-relations {margin:15px 0;min-width:0;container-type:inline-size}
.rw-paper-relations > header {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 12px;margin-bottom:7px}
.rw-paper-relations > header h3,.rw-relation-column h4 {font-size:15px}
.rw-relation-columns {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.rw-relation-column {padding:9px 10px;border:1px solid var(--rw-line);border-radius:7px;list-style:none;min-width:0}
.rw-relation-column:last-child {border-top-color:var(--rw-flag)}
.rw-relation-column ul {margin:0;padding:0;list-style:none}
.rw-relation-column li {display:grid;gap:3px;padding:8px 0;border-top:1px solid var(--rw-line)}
.rw-relation-column li:first-child {margin-top:5px}
.rw-relation-column .rw-paper-reference {display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;font-size:12px;padding:3px 8px;margin:2px 0}
.rw-paper-relations > .rw-btn {margin-top:8px}
@container (max-width: 630px) {.rw-relation-columns {grid-template-columns:minmax(0,1fr)}}
`

const format = new Intl.NumberFormat('zh-CN')
const noPapers = []
const statuses = {candidate:'候选分歧',different_conditions:'实验条件不同',comparable_opposite:'可比条件下结论相反',insufficient_evidence:'证据不足',needs_review:'证据有更新，待复核'}
const conditionLabels = {dataset_or_task:'数据或任务',metric:'指标',baseline:'对照基线',budget:'实验预算'}
const assessments = {match:'相同',different:'不同',unknown:'待核对',not_applicable:'不适用'}
const navKey = (from, to, kind) => JSON.stringify([from, to, kind || ''])
const citeKey = c => navKey(c.source_id, c.target_id, 'citation')
const differenceKey = d => navKey(d.source_id, d.target_id, d.disagreement_id)
const rowsGroupedBy = (rows, keyFor) => {
  const groups = new Map()
  for (const row of rows) {
    const key = keyFor(row)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(row)
  }
  return groups
}
const depthOf = row => Number.isInteger(row.depth) && row.depth >= 0 ? row.depth : 0
const themeKey = row => row.theme_id || row.theme || 'unclassified'
const themeName = row => row.theme_label || row.theme || '未分类'

export function citationLayout(papers) {
  const depths = [...rowsGroupedBy(papers, depthOf)].sort(([left], [right]) => left - right)
  const columns = depths.map(([depth, rows], index) => {
    const years = rows.map(row => row.year).filter(Number.isInteger)
    const first = Math.min(...years), last = Math.max(...years)
    const label = !years.length ? '第 ' + (index + 1) + ' 层' : first === last ? String(first) : first + '–' + last
    return {depth,label,position:index+2}
  })
  const columnPositions = new Map(columns.map(column => [column.depth, column.position]))
  const lanes = [], nodes = []
  let rowIndex = 2
  for (const [id, rows] of rowsGroupedBy(papers, themeKey)) {
    const byDepth = rowsGroupedBy(rows, depthOf)
    const laneSpan = Math.max(...[...byDepth.values()].map(items => items.length))
    lanes.push({id,label:themeName(rows[0]),start:rowIndex,span:laneSpan})
    for (const [depth, items] of [...byDepth].sort(([left], [right]) => left - right)) {
      items.forEach((paper, index) => nodes.push({paper,row:rowIndex + index,column:columnPositions.get(depth)}))
    }
    rowIndex += laneSpan
  }
  return {columns,lanes,nodes}
}

function edgePath(start, end, variant) {
  const a = (start.top + start.bottom) / 2, b = (end.top + end.bottom) / 2
  if (Math.abs(start.left - end.left) < 1) {
    const endX = Math.max(start.right, end.right) + 20 + variant
    return 'M ' + start.right + ' ' + a + ' C ' + endX + ' ' + a + ' ' + endX + ' ' + b + ' ' + end.right + ' ' + b
  }
  const forward = start.left < end.left
  const ax = forward ? start.right : start.left, bx = forward ? end.left : end.right
  const bend = (ax + bx) / 2 + variant
  return 'M ' + ax + ' ' + a + ' C ' + bend + ' ' + a + ' ' + bend + ' ' + b + ' ' + bx + ' ' + b
}

export function createPaperViews(React) {
  const {createElement:h,useEffect,useId,useLayoutEffect,useMemo,useRef,useState} = React
  const button = (label, action, options={}) => h('button', {type:'button',onClick:action,className:'rw-btn',...options}, label)
  const link = (label, action, options={}) => button(label, action, {className:'rw-link',...options})
  const openSource = (paper, openPaper) => openPaper({...paper,kind:'paper'})
  const openDifference = (difference, navigate) => navigate({screen:'difference',name:difference.disagreement_id,label:difference.title})
  const statusLabel = difference => statuses[difference.effective_status || difference.status]
  const titleOf = paper => paper?.title || paper?.source_id || ''
  const fullCount = count => Number.isFinite(count) ? format.format(count) : '—'
  const canOpen = anchor => anchor?.source_id && anchor.digest && Number.isInteger(anchor.start ?? anchor.evidence_start)
  const openCitation = (citation, open) => open({...citation,kind:'paper',evidence_quote:citation.quote})
  const paperYear = paper => Number.isInteger(paper.year) ? String(paper.year) : '年份未识别'
  const yearBasis = paper => ({bibliography:'年份来自库内参考文献',arxiv:'arXiv 预印本年份'})[paper.year_basis] || paperYear(paper)

  function Query({value, submit, label}) {
    const [draft,setDraft] = useState(value || '')
    useEffect(() => setDraft(value || ''), [value])
    const apply = () => submit(draft.trim())
    return h('div',{className:'rw-paper-query',role:'search','aria-label':label},
      h('label',null,label,h('input',{type:'search',value:draft,
        onChange:event=>setDraft(event.target.value),
        onKeyDown:event=>{
          if (event.key === 'Enter' && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229) {
            event.preventDefault()
            apply()
          }
        }})),
      button('筛选',apply))
  }

  function Select({label, current, options, change}) {
    return h('label',null,label,h('select',{value:current || '',onChange:event=>change(event.target.value)},
      h('option',{value:''},'全部'),
      ...options.map(item=>h('option',{key:item.id,value:item.id},item.label))))
  }

  const projectOptions = projects => (projects || []).map(project => ({id:project.project_id,label:project.title || project.project_id}))

  function Conditions({conditions}) {
    const known = Object.entries(conditions || {}).filter(([key,value])=>conditionLabels[key] && (value?.detail || value?.assessment))
    if (!known.length) return null
    return h('dl',{className:'rw-paper-conditions'},...known.map(([key,value])=>h('div',{key},
      h('dt',null,conditionLabels[key]),
      h('dd',null,[assessments[value.assessment],value.detail].filter(Boolean).join(' · ')))))
  }

  function DisagreementExcerpts({id,request,open}) {
    const [data,setData] = useState(null)
    useEffect(()=>{
      if (!request) return
      const controller = new AbortController()
      Promise.resolve().then(()=>request('read_disagreement',{disagreement_id:id},controller.signal)).then(result=>{
        if (!controller.signal.aborted) setData(result)
      },()=>{})
      return ()=>controller.abort()
    },[id,request])
    const byPaper = new Map()
    for (const ref of data?.entries || []) {
      if (!byPaper.has(ref.source_id) && ref.entry?.evidence) byPaper.set(ref.source_id,ref.entry)
    }
    return h(React.Fragment,null,...Array.from(byPaper.values(),entry=>h('section',{
      className:'rw-paper-primary-evidence',key:entry.source_id,
    },h('strong',null,titleOf(entry)),h('blockquote',null,entry.evidence),
    canOpen(entry) && link('定位这篇论文的证据',()=>open({...entry,kind:'paper'})))))
  }

  function RelationInspect({selected,papers,navigate,open,clear,request}) {
    const {relation,type} = selected
    const source = papers.get(relation.source_id)
    const target = papers.get(relation.target_id)
    return h('article',{className:'rw-paper-evidence','aria-label':'关系证据'},
      h('header',null,h('h3',null,type === 'citation' ? '直接引用' : '实验对照与分歧'),link('关闭关系证据',clear)),
      h('p',null,type === 'citation' ? titleOf(source) + ' 引用 ' + titleOf(target)
        : [titleOf(source),titleOf(target)].filter(Boolean).join(' ↔ ')),
      type === 'citation' ? h(React.Fragment,null,
        relation.quote && h('blockquote',null,relation.quote),
        relation.page != null && h('small',null,'参考文献 · PDF 第 ' + format.format(relation.page) + ' 页'),
        canOpen(relation) && link('查看参考文献原文',()=>openCitation(relation,open)))
      : h(React.Fragment,null,
        h('h4',null,relation.title),
        statusLabel(relation) && h('p',{className:'rw-meta'},statusLabel(relation)),
        h(Conditions,{conditions:relation.conditions}),
        h(DisagreementExcerpts,{key:relation.disagreement_id,id:relation.disagreement_id,request,open}),
        link('查看双方原文与实验条件',()=>openDifference(relation,navigate))))
  }

  function Chart({papers,citations,disagreements,focus,focusPaper,selected,select}) {
    const chart = useMemo(()=>citationLayout(papers),[papers])
    const paperById = useMemo(()=>new Map(papers.map(paper=>[paper.source_id,paper])),[papers])
    const board = useRef(null)
    const cards = useRef(new Map())
    const [geometry,setGeometry] = useState(null)
    const arrowId = 'rw-citation-arrow-' + useId().replace(/[^a-z0-9-]/gi,'')
    useLayoutEffect(()=>{
      const root = board.current
      if (!root) return
      function measure() {
        const bounds = root.getBoundingClientRect()
        const boxes = new Map([...cards.current].map(([id,node])=>{
          const rect=node.getBoundingClientRect()
          return [id,{left:rect.left-bounds.left,right:rect.right-bounds.left,top:rect.top-bounds.top,bottom:rect.bottom-bounds.top}]
        }))
        setGeometry({chart,width:root.clientWidth,height:root.clientHeight,boxes})
      }
      measure()
      if (typeof ResizeObserver === 'function') {
        const observer = new ResizeObserver(measure)
        observer.observe(root)
        for (const node of cards.current.values()) observer.observe(node)
        return ()=>observer.disconnect()
      }
      window.addEventListener('resize',measure)
      return ()=>window.removeEventListener('resize',measure)
    },[chart])
    const edges = [
      ...citations.map(relation=>({relation,type:'citation',key:citeKey(relation)})),
      ...disagreements.map(relation=>({relation,type:'disagreement',key:differenceKey(relation)})),
    ].filter(({relation})=>paperById.has(relation.source_id) && paperById.has(relation.target_id))
    const names = (relation,type) => {
      const a=titleOf(paperById.get(relation.source_id)), b=titleOf(paperById.get(relation.target_id))
      return type === 'citation' ? a + ' 引用 ' + b : (relation.title || '研究分歧') + ' · ' + a + ' 与 ' + b
    }
    const lines = geometry?.chart === chart && geometry.width > 0 && h('svg',
      {className:'rw-paper-edges',width:geometry.width,height:geometry.height,role:'group','aria-label':'引文与分歧连线'},
      h('defs',null,h('marker',{id:arrowId,viewBox:'0 0 8 8',refX:8,refY:4,markerWidth:6,markerHeight:6,orient:'auto-start-reverse'},
        h('path',{d:'M 0 0 L 8 4 L 0 8 Z',fill:'var(--rw-cite)'}))),
      ...edges.map((edge,index)=>{
        const {relation,type,key} = edge
        // Citation data names the citing paper first. The timeline arrow follows the cited work into the citing work.
        const from = geometry.boxes.get(relation.target_id), to = geometry.boxes.get(relation.source_id)
        if (!from || !to) return null
        const path = edgePath(from,to,type === 'citation' ? index % 3 - 1 : 12)
        const selectThis = ()=>select(edge)
        return h('g',{key,className:'rw-paper-edge','data-relation-kind':type,role:'button',tabIndex:0,
          'aria-label':names(relation,type),'aria-pressed':key===selected?.key,onClick:selectThis,
          onKeyDown:event=>{
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              selectThis()
            }
          }},
          h('path',{d:path,className:'rw-paper-link',markerEnd:type==='citation'?'url(#'+arrowId+')':undefined}),
          h('path',{d:path,className:'rw-paper-hit'}))
      }))
    return h(React.Fragment,null,
      h('div',{className:'rw-paper-scroll',tabIndex:0,role:'region','aria-label':'论文引用时间轴'},
        h('div',{className:'rw-paper-chart',ref:board,style:{gridTemplateColumns:'110px repeat('+chart.columns.length+', 205px)'}},
          ...chart.lanes.map(lane=>h('div',{key:'back-'+lane.id,className:'rw-paper-band',
            style:{gridColumn:'1 / -1',gridRow:lane.start+' / span '+lane.span}})),
          h('div',{className:'rw-paper-axis rw-paper-axis-first',style:{gridColumn:1}},'主题方向'),
          ...chart.columns.map(column=>h('div',{key:column.depth,className:'rw-paper-axis',style:{gridColumn:column.position}},column.label)),
          ...chart.lanes.map(lane=>h('div',{key:lane.id,className:'rw-paper-lane',
            style:{gridColumn:1,gridRow:lane.start+' / span '+lane.span}},lane.label)),
          ...chart.nodes.map(({paper,row,column})=>button(h(React.Fragment,null,titleOf(paper),
            h('small',{title:yearBasis(paper)},paperYear(paper)+' · 库内被引 '+fullCount(paper.cited_by_count))),
            ()=>focusPaper(paper),{key:paper.source_id,className:'rw-paper-card',style:{gridRow:row,gridColumn:column},
              ref:node=>{if(node) cards.current.set(paper.source_id,node);else cards.current.delete(paper.source_id)},
              'data-paper':paper.source_id,'aria-pressed':paper.source_id===focus,
              'aria-label':'聚焦论文 '+titleOf(paper)})),
          lines)),
      edges.length > 0 && h('details',{className:'rw-relation-access'},h('summary',null,'按列表选关系（'+format.format(edges.length)+'）'),
        h('ul',null,...edges.map(edge=>h('li',{key:edge.key},link(names(edge.relation,edge.type),()=>select(edge)))))))
  }

  function PaperLineage({data,route,navigate,open,openPaper,projects,request}) {
    const papers = data.papers || noPapers
    const citations = data.citations || noPapers
    const disagreements = data.disagreements || noPapers
    const [selection,setSelection] = useState(null)
    useEffect(()=>setSelection(null),[data])
    const paperById = useMemo(()=>new Map(papers.map(paper=>[paper.source_id,paper])),[papers])
    const focus = data.focus_source_id || route.source_id
    const focused = paperById.get(focus)
    const project = route.project_id
    const selected = selection && (selection.type==='citation'?citations:disagreements).includes(selection.relation) ? selection : null
    const hasScope = Boolean(route.query || project || focus)
    const nextScope = extra => navigate({screen:'lineage',project_id:project,...extra})
    return h('div',{className:'rw-paper-workspace','aria-label':'引文脉络'},
      h('div',{className:'rw-paper-controls'},
        h(Query,{value:route.query,label:'按论文标题筛选',submit:query=>nextScope({query:query||undefined})}),
        projects?.length > 0 && h(Select,{label:'研究课题',current:project,options:projectOptions(projects),
          change:project_id=>nextScope({project_id:project_id||undefined})}),
        hasScope && button('返回全库主干',()=>navigate({screen:'lineage'}))),
      focused && h('div',{className:'rw-paper-focus'},
        h('strong',null,'围绕 '+titleOf(focused)),link('打开论文详情',()=>openSource(focused,openPaper))),
      papers.length===0 ? h('p',{className:'rw-notice',role:'status'},'当前范围没有可展示的论文。') :
        h(React.Fragment,null,
          h('div',{className:'rw-paper-summary'},
            h('p',{className:'rw-meta'},
              '显示 '+format.format(papers.length)+(Number.isFinite(data.total_papers)?' / '+format.format(data.total_papers):'')+' 篇论文',
              data.omitted_citations > 0 ? ' · 收拢 '+format.format(data.omitted_citations)+' 条可由主脉络到达的直接引用' : '',
              data.cyclic_citations > 0 ? ' · '+format.format(data.cyclic_citations)+' 条互引连线' : ''),
            h('div',{className:'rw-paper-legend','aria-label':'图例'},
              h('span',null,h('i',{'aria-hidden':true}),'引用脉络（被引 → 引用）'),
              h('span',null,h('i',{className:'rw-paper-flag','aria-hidden':true}),'实验分歧'))),
          h('div',{className:'rw-paper-diagram'},h('div',{className:'rw-paper-plot','data-inspecting':Boolean(selected)},
            h('div',{className:'rw-paper-plot-chart'},h(Chart,{papers,citations,disagreements,focus,selected,select:setSelection,
              focusPaper:paper=>nextScope({source_id:paper.source_id,label:titleOf(paper)})})),
            selected && h('aside',null,h(RelationInspect,{selected,papers:paperById,navigate,open,request,clear:()=>setSelection(null)})))),
          !citations.length && !disagreements.length && h('p',{className:'rw-meta'},'当前论文尚无可显示的库内引用或研究分歧。')))
  }

  function EvidenceCell({row,selected,choose,group}) {
    const tags = row[group] || []
    if (!tags.length) return h('span',{className:'rw-meta'},'未记录')
    return h('div',{className:'rw-matrix-tags'},...tags.map(tag=>{
      const key=navKey(row.source_id,group,tag.id)
      return button(tag.label,()=>choose(selected?.key === key ? null : {key,row,tag,group}),
        {key,className:'rw-chip','aria-pressed':selected?.key===key,title:tag.basis==='bibliography'?'参考文献提及':'查看保存的证据'})
    }))
  }

  function MatrixEvidence({selection,open,filter,clear}) {
    const {group,tag}=selection
    return h('article',{className:'rw-paper-evidence','aria-label':'矩阵证据'},
      h('header',null,h('h3',null,tag.label),link('关闭矩阵证据',clear)),
      h('div',{className:'rw-chips'},
        tag.basis==='bibliography' && h('span',{className:'rw-meta'},'参考文献提及'),
        group==='benchmarks' && link('按此基准筛选',()=>filter('benchmark',tag.id)),
        group==='conditions' && link('按此实验设置筛选',()=>filter('condition',tag.id))),
      ...(tag.evidence || []).map((anchor,index)=>h('div',{key:index},
        h('blockquote',null,anchor.evidence),
        anchor.evidence_page != null && h('small',null,'PDF 第 '+format.format(anchor.evidence_page)+' 页'),
        canOpen(anchor) && link('查看证据原文',()=>open({...anchor,kind:'paper'})))))
  }

  function PaperMatrix({data,route,navigate,open,openPaper,projects}) {
    const [collapsed,setCollapsed] = useState(new Set())
    const [selected,setSelected] = useState(null)
    useEffect(()=>setSelected(null),[data])
    const rows=data.rows || noPapers
    const groups=rowsGroupedBy(rows,row=>row.theme || 'unclassified')
    const headingById=new Map((data.themes || noPapers).map(facet=>[facet.id,facet]))
    const filter=(key,value)=>navigate({...route,screen:'matrix',offset:0,[key]:value||undefined})
    const offset = data.offset ?? route.offset ?? 0
    const limit = data.limit || rows.length || 1
    return h('div',{className:'rw-paper-workspace','aria-label':'综述矩阵'},
      h('div',{className:'rw-paper-controls'},
        h(Query,{value:route.query,label:'筛选论文',submit:query=>filter('query',query)}),
        h(Select,{label:'主题方向',current:route.theme,options:data.themes || noPapers,change:theme=>filter('theme',theme)}),
        h(Select,{label:'评测基准',current:route.benchmark,options:data.benchmarks || noPapers,change:benchmark=>filter('benchmark',benchmark)}),
        (data.conditions?.length > 0 || route.condition) && h(Select,{label:'实验设置',current:route.condition,
          options:data.conditions || noPapers,change:condition=>filter('condition',condition)}),
        projects?.length > 0 && h(Select,{label:'研究课题',current:route.project_id,
          options:projectOptions(projects),change:project_id=>filter('project_id',project_id)})),
      h('p',{className:'rw-meta'},fullCount(data.total)+' 篇论文 · 基准和设置为原文中的提及，点击可核对证据'),
      rows.length===0 ? h('p',{className:'rw-notice',role:'status'},'当前筛选下没有论文。') :
        h('div',{className:'rw-paper-scroll',role:'region',tabIndex:0,'aria-label':'论文综述矩阵'},
          h('table',{className:'rw-matrix-table'},
            h('caption',{className:'rw-sr-only'},'论文、评测基准、核心机制、库内被引、分歧和课题'),
            h('thead',null,h('tr',null,...['论文','评测基准','核心机制','库内被引','研究分歧','课题台账']
              .map(label=>h('th',{key:label,scope:'col'},label)))),
            ...[...groups].map(([theme,items])=>{
              const group=headingById.get(theme)
              const hidden=collapsed.has(theme)
              const toggle=()=>setCollapsed(old=>{
                const next=new Set(old)
                if (next.has(theme)) next.delete(theme)
                else next.add(theme)
                return next
              })
              return h('tbody',{key:theme},
                h('tr',{className:'rw-matrix-theme'},h('th',{colSpan:6,scope:'rowgroup'},
                  link(h(React.Fragment,null,(hidden?'▸ ':'▾ ')+(group?.label || themeName(items[0])),
                    h('small',null,fullCount(group?.count ?? items.length)+' 篇')),toggle,{'aria-expanded':!hidden}))),
                !hidden && items.map(row=>h(React.Fragment,{key:row.source_id},
                  h('tr',null,
                    h('th',{scope:'row'},link(titleOf(row),()=>openSource(row,openPaper))),
                    h('td',null,h(EvidenceCell,{row,selected,choose:setSelected,group:'benchmarks'})),
                    h('td',null,h(EvidenceCell,{row,selected,choose:setSelected,group:'mechanisms'}),
                      row.conditions?.length > 0 && h('details',null,h('summary',null,'实验设置'),
                        h(EvidenceCell,{row,selected,choose:setSelected,group:'conditions'}))),
                    h('td',{className:'rw-matrix-count'},fullCount(row.cited_by_count)),
                    h('td',{className:'rw-matrix-count'},fullCount(row.disagreement_count)),
                    h('td',{className:'rw-matrix-count'},row.project_ids?.length ? fullCount(row.project_ids.length)+' 个' : '—')),
                  selected?.row===row && h('tr',{className:'rw-matrix-evidence'},
                    h('td',{colSpan:6},h(MatrixEvidence,{selection:selected,open,filter,clear:()=>setSelected(null)}))))))
            }))),
      (offset>0 || data.next_offset!=null) && h('nav',{className:'rw-pages','aria-label':'矩阵分页'},
        button('上一页',()=>navigate({...route,offset:Math.max(0,offset-limit)}),{disabled:offset===0}),
        h('span',{className:'rw-meta'},'第 '+format.format(Math.floor(offset/limit)+1)+' 页'),
        button('下一页',()=>navigate({...route,offset:data.next_offset}),{disabled:data.next_offset==null})))
  }

  const relationColumns = [
    ['upstream','上游参考','暂未匹配到库内参考论文。'],
    ['downstream','下游跟进','暂未匹配到库内引用这篇论文的研究。'],
    ['disagreements','实验对照与分歧','暂未登记与这篇论文相关的对照。'],
  ]

  function PaperRelations({sourceId,request,refresh,openPaper,navigate,open}) {
    const limit=8
    const [data,setData] = useState(null)
    const [loading,setLoading] = useState(true)
    const [error,setError] = useState('')
    const controller = useRef(null)
    function load(offset=0) {
      if (!sourceId) return
      controller.current?.abort()
      const active=new AbortController()
      controller.current=active
      setLoading(true)
      setError('')
      Promise.resolve().then(()=>request('paper_relations',{source_id:sourceId,limit,offset},active.signal)).then(result=>{
        if (active.signal.aborted) return
        setData(old=>offset>0 && old?.paper?.source_id===sourceId
          ? {...result,...Object.fromEntries(relationColumns.map(([key])=>[key,[...old[key],...result[key]]]))}
          : result)
        setLoading(false)
      },()=>{
        if (active.signal.aborted) return
        setError('暂时无法读取关联论文。')
        setLoading(false)
      })
    }
    useEffect(()=>{
      setData(null)
      load()
      return ()=>controller.current?.abort()
    },[sourceId,request,refresh])
    const visible = data?.paper?.source_id===sourceId ? data : null
    return h('section',{className:'rw-paper-relations','aria-label':'关联论文'},
      h('header',null,h('h3',null,'关联论文'),
        visible && link('在引文脉络中查看',()=>navigate({screen:'lineage',source_id:sourceId,label:titleOf(visible.paper)}))),
      loading && !visible && h('p',{className:'rw-meta',role:'status'},'正在读取关联论文…'),
      error && h('p',{className:'rw-meta',role:'status'},error,' ',link('重试',()=>load(visible?.next_offset || 0))),
      visible && h('div',{className:'rw-relation-columns'},
        ...relationColumns.map(([key,label,empty])=>h('section',{className:'rw-relation-column',key},
          h('h4',null,label,' ',h('small',null,fullCount(visible.counts?.[key]))),
          !visible[key]?.length ? h('p',{className:'rw-meta'},empty) : h('ul',null,...visible[key].map(row=>
            h('li',{key:key==='disagreements'?differenceKey(row)+row.paper.source_id:row.paper.source_id},
              ...(key==='disagreements' ? row.papers || [row.paper] : [row.paper]).map(paper=>
                link(titleOf(paper),()=>openSource(paper,openPaper),{key:paper.source_id})),
              key==='disagreements' ? h(React.Fragment,null,
                h('small',null,statusLabel(row)),
                h(Conditions,{conditions:row.conditions}),
                link('查看对照与原文',()=>openDifference(row,navigate)))
              : h(React.Fragment,null,
                row.citation?.quote && h('blockquote',{className:'rw-paper-reference'},row.citation.quote),
                canOpen(row.citation) && link('查看参考文献原文',()=>openCitation(row.citation,open))))))))),
      visible?.next_offset!=null && button(loading?'正在读取…':'加载更多关联论文',()=>load(visible.next_offset),{disabled:loading}))
  }

  return {PaperLineage,PaperMatrix,PaperRelations}
}
