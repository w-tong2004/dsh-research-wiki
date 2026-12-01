export const lineageStyles = `
.rw-lineage {display:grid;gap:12px;min-width:0}
.rw-lineage header,.rw-lineage-actions {display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:4px 12px}
.rw-lineage-legend {color:var(--rw-muted);font-size:13px}
.rw-lineage-scroll {max-width:100%;min-width:0;max-height:60vh;overflow:auto;border:1px solid var(--rw-line);border-radius:8px;overscroll-behavior:contain}
.rw-lineage-board {position:relative;isolation:isolate;display:grid;width:max-content;min-width:100%;grid-auto-columns:minmax(152px,205px);gap:8px 48px;padding:8px 26px 15px 10px;align-items:center;justify-content:space-around;background:var(--rw-wash)}
.rw-lineage-axis {grid-row:1;align-self:stretch;color:var(--rw-muted);font-size:12px;border-bottom:1px solid var(--rw-line);padding-bottom:5px}
.rw-lineage-card {z-index:2;position:relative;width:100%;min-height:54px;text-align:start;background:var(--rw-paper);border:1px solid var(--rw-line);border-radius:6px;padding:8px 10px;line-height:1.35}
.rw-lineage-card strong {font-size:13px}
.rw-lineage-card small {display:block;color:var(--rw-muted);margin-top:3px;font-size:11px}
.rw-lineage-card[data-focus=true],.rw-lineage-card[aria-pressed=true] {border-color:var(--rw-accent);background:var(--rw-tint)}
.rw-lineage-board svg {position:absolute;inset:0;z-index:1;pointer-events:none}
.rw-lineage-board g[role=button] {cursor:pointer}
.rw-lineage-line {fill:none;stroke:var(--rw-accent);stroke-width:1.6px}
.rw-lineage-hit {fill:none;stroke:transparent;stroke-width:15px;pointer-events:stroke}
.rw-lineage-board g:is(:focus-visible,:hover,[aria-pressed=true]) .rw-lineage-line {stroke-width:3px}
.rw-lineage-info {padding:10px 12px;border-inline-start:3px solid var(--rw-accent);background:var(--rw-tint);display:grid;gap:6px}
.rw-lineage-info .rw-lineage-actions {justify-content:start}
.rw-lineage details li {margin:4px 0}
@container (max-width:550px){.rw-lineage-board{grid-auto-columns:145px;column-gap:30px}}
`

// The displayed page has at most 32 edges. Mutually citing papers share a column.
function projectColumns(papers, edges) {
  const upstream = new Map(papers.map(p => [p.source_id, []]))
  for (const edge of edges) upstream.get(edge.source_id).push(edge.target_id)
  function ancestors(id, seen = new Set()) {
    if (!seen.has(id)) {
      seen.add(id)
      for (const other of upstream.get(id)) ancestors(other, seen)
    }
    return seen
  }
  const reach = new Map(papers.map(p => [p.source_id, ancestors(p.source_id)]))
  const depth = new Map()
  function layer(id) {
    if (!depth.has(id)) {
      const earlier = [...reach.get(id)].filter(other => !reach.get(other).has(id))
      depth.set(id, 1 + Math.max(-1, ...earlier.map(layer)))
    }
    return depth.get(id)
  }
  return papers.map(paper => ({ paper, group:layer(paper.source_id) }))
}

function layout(papers, citations, focus) {
  let groups
  if (focus) {
    const upstream = new Set(citations.filter(e => e.source_id === focus).map(e => e.target_id))
    groups = papers.map(paper => ({ paper, group:paper.source_id === focus ? 1 : upstream.has(paper.source_id) ? 0 : 2 }))
  } else groups = projectColumns(papers, citations)
  const keys = [...new Set(groups.map(r => r.group))].sort((a, b) => a - b)
  const columns = keys.map((key, index) => ({
    key, label:focus ? ['本文引用','当前论文','引用本文'][key] : '引用层级 ' + (index + 1),
    papers:groups.filter(r => r.group === key).map(r => r.paper).sort((a,b) =>
      (a.year ?? Infinity) - (b.year ?? Infinity) || a.title.localeCompare(b.title)),
  }))
  const height = Math.max(1, ...columns.map(c => c.papers.length))
  const nodes = columns.flatMap((column, i) => column.papers.map((paper, j) =>
    ({ paper, column:i + 1, row:2 + 2*j + height - column.papers.length })))
  return { columns, nodes }
}

function edgePath(start, end, fromShift, toShift) {
  const a = (start.top + start.bottom) / 2 + fromShift, b = (end.top + end.bottom) / 2 + toShift
  if (Math.abs(start.left - end.left) < 1) {
    const x = Math.max(start.right, end.right) + 20 + fromShift / 2
    return `M ${start.right} ${a} C ${x} ${a} ${x} ${b} ${end.right} ${b}`
  }
  const forward = start.left < end.left
  const x = forward ? start.right : start.left, y = forward ? end.left : end.right
  const mid = (x + y) / 2
  return `M ${x} ${a} C ${mid} ${a} ${mid} ${b} ${y} ${b}`
}

function portOffset(edge, endpoint, edges, boxes) {
  const other = endpoint==='source_id' ? 'target_id' : 'source_id'
  const group = edges.filter(e=>e[endpoint]===edge[endpoint]).sort((a,b)=>boxes.get(a[other]).top-boxes.get(b[other]).top)
  return (group.indexOf(edge) - (group.length-1)/2) * Math.min(8, 28 / group.length)
}

export function createLineage(React, { useRequest, Result, button, openPaper }) {
  const { createElement:h, useRef, useState, useId, useLayoutEffect, useMemo, Fragment } = React
  function Diagram({ model, selected, select }) {
    const chart = useMemo(() => layout(model.papers, model.citations, model.source_id), [model])
    const papers = new Map(model.papers.map(paper => [paper.source_id, paper]))
    const board = useRef(null), scroll = useRef(null)
    const [geometry, setGeometry] = useState(null)
    const marker = 'rw-arrow-' + useId().replace(/[^a-zA-Z0-9-]/g, '')
    useLayoutEffect(() => {
      const root = board.current, container = scroll.current
      const cards = [...root.querySelectorAll('[data-paper]')]
      function measure() {
        const origin = root.getBoundingClientRect(), boxes = new Map()
        for (const card of cards) {
          const {left, right, top, bottom} = card.getBoundingClientRect()
          boxes.set(card.dataset.paper, {left:left-origin.left,right:right-origin.left,top:top-origin.top,bottom:bottom-origin.top})
        }
        setGeometry({ chart, width:root.clientWidth, height:root.clientHeight, boxes })
      }
      const focus = cards.find(el => el.dataset.paper === model.source_id)
      if (focus) container.scrollLeft = Math.max(0, focus.offsetLeft + focus.offsetWidth / 2 - container.clientWidth / 2)
      measure()
      const observer = new ResizeObserver(measure)
      for (const el of [root,...cards]) observer.observe(el)
      return () => observer.disconnect()
    }, [chart, model])
    const label = e => papers.get(e.source_id).title + ' 引用 ' + papers.get(e.target_id).title
    return h(Fragment,null,
      h('div',{ref:scroll,className:'rw-lineage-scroll',role:'region',tabIndex:0,'aria-label':'论文引用脉络图，可滚动'},
        h('div',{ref:board,className:'rw-lineage-board'},
          chart.columns.map((c,i) => h('strong',{className:'rw-lineage-axis',key:c.key,style:{gridColumn:i+1}},c.label)),
          chart.nodes.map(({paper,column,row}) => button(h(Fragment,null,h('strong',null,paper.title),
            paper.year && h('small',null,paper.year+' 年')),() => select(paper),'rw-lineage-card',{
              key:paper.source_id,'data-paper':paper.source_id,'data-focus':paper.source_id===model.source_id,
              'aria-pressed':selected===paper,style:{gridColumn:column,gridRow:row+' / span 2'}})),
          geometry?.chart===chart && h('svg',{width:geometry.width,height:geometry.height,role:'group','aria-label':'引用连线'},
            h('defs',null,h('marker',{id:marker,viewBox:'0 0 8 8',refX:8,refY:4,markerWidth:6,markerHeight:6,orient:'auto'},
              h('path',{d:'M0 0 L8 4 L0 8 Z',fill:'var(--rw-accent)'}))),
            model.citations.map(edge => {
              // A cites B in the bibliography. The lineage arrow runs from B into A.
              const from=geometry.boxes.get(edge.target_id), to=geometry.boxes.get(edge.source_id)
              if (!from || !to) return null
              const reciprocal=model.citations.some(e=>e.source_id===edge.target_id && e.target_id===edge.source_id)
              const shift=reciprocal ? (edge.source_id<edge.target_id ? 7 : -7) : 0
              const d=edgePath(from,to,shift+portOffset(edge,'target_id',model.citations,geometry.boxes),
                shift+portOffset(edge,'source_id',model.citations,geometry.boxes))
              return h('g',{role:'button',tabIndex:0,key:JSON.stringify([edge.source_id,edge.target_id]),'aria-label':label(edge),
                'data-from':edge.target_id,'data-to':edge.source_id,'aria-pressed':selected===edge,onClick:()=>select(edge),
                onKeyDown:event=>{if(['Enter',' '].includes(event.key)){event.preventDefault();select(edge)}}},
                h('path',{d,className:'rw-lineage-line',markerEnd:'url(#'+marker+')'}),h('path',{d,className:'rw-lineage-hit'}))
            })))),
      model.citations.length>0 && h('details',null,h('summary',null,'按列表选择引用关系'),h('ul',null,
        model.citations.map((e,i)=>h('li',{key:i},button(label(e),()=>select(e),'rw-link'))))))
  }
  return function Lineage({ route, go, version }) {
    const [offset,setOffset]=useState(0), [selected,setSelected]=useState(null)
    const task={source_id:route.source_id,digest:route.digest,project_id:route.project_id,offset,limit:8}
    const state=useRequest(['paper_lineage',task],version)
    const page=n=>{setSelected(null);setOffset(n)}
    return h(Result,{state},model=>{
      const paperById=new Map(model.papers.map(p=>[p.source_id,p]))
      const edge=model.citations.includes(selected) ? selected : null
      const node=model.papers.includes(selected) ? selected : null
      return h('section',{className:'rw-lineage','aria-label':'论文脉络'},
        h('header',null,h('h3',null,route.contextTitle),h('span',{className:'rw-meta'},
          model.total_papers+' 篇论文 · '+model.total_citations+' 条直接引用')),
        model.unavailable_papers>0 && h('p',null,model.unavailable_papers+' 篇课题论文的指定版本无法读取。'),
        model.citations.length>0 && h('p',{className:'rw-lineage-legend'},'箭头从被引论文指向引用它的论文。点连线可核对参考文献。'),
        (edge || node) && h('aside',{'aria-label':edge?'引用依据':'所选论文',className:'rw-lineage-info'},
          h('header',null,h('strong',null,edge?'直接引用':node.title),button('关闭详情',()=>setSelected(null),'rw-link')),
          edge ? h(Fragment,null,h('p',null,paperById.get(edge.source_id).title+' 引用 '+paperById.get(edge.target_id).title),
            h('blockquote',null,edge.quote),h('div',{className:'rw-lineage-actions'},button('定位参考文献原文',
              ()=>openPaper(go,{...edge,title:paperById.get(edge.source_id).title,kind:'paper'}),'rw-link'),
              edge.page!=null && h('small',null,'PDF 第 '+edge.page+' 页'))) :
            h('div',{className:'rw-lineage-actions'},button('打开论文原文',()=>openPaper(go,node),'rw-link'),
              node.source_id!==route.source_id && button('以此论文展开脉络',()=>go({screen:'lineage',source_id:node.source_id,
                digest:node.digest,label:'论文脉络',contextTitle:node.title}),'rw-link'))),
        !model.total_citations && h('p',{className:'rw-empty'},route.project_id?'课题所选论文之间尚未找到可核对的参考文献。':'这篇论文尚未找到可核对的库内引用。'),
        model.papers.length>0 && h(Diagram,{model,selected,select:setSelected}),
        (offset>0||model.next_offset!=null) && h('footer',{className:'rw-lineage-actions'},
          offset>0 && button('上一组连线',()=>page(Math.max(0,offset-8))),
          h('span',null,model.citations.length?'显示第 '+(offset+1)+'–'+(offset+model.citations.length)+' 条，共 '+model.total_citations+' 条':'此页暂无引用。'),
          model.next_offset!=null && button('下一组连线',()=>page(model.next_offset))))
    })
  }
}
