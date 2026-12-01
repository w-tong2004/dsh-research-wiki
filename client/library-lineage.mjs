import { layoutLibrary, nodeRadius } from './library-layout.mjs'

const portfolio=['var(--rw-accent)','light-dark(#466a9d,#9fbded)','light-dark(#866337,#d7b884)','light-dark(#795e89,#c6abd5)']
const compare=(a,b)=>a.paper.title.localeCompare(b.paper.title) || a.id.localeCompare(b.id)
const limit=(n,low,high)=>Math.max(low,Math.min(high,n))
const opposite=(edge,n)=>edge.source===n?edge.target:edge.source

function pickLabels(chart, focus, edge, scale, compact, zoom, bounds) {
  const candidates=edge ? [edge.target,edge.source] : focus ? [focus,...chart.ranked.filter(n=>focus.peers.has(n))] : chart.ranked
  const occupied=[], labels=[]
  const maxCount=(compact?3:7)*Math.min(3,zoom), fontSize=11/scale
  for (const n of candidates) {
    if (labels.length>=maxCount) break
    if (n.x<bounds.left || n.x>bounds.right || n.y<bounds.top || n.y>bounds.bottom) continue
    const maxLetters=compact?17:28, title=Array.from(n.paper.title)
    const label=title.length>maxLetters?title.slice(0,maxLetters-1).join('')+'…':n.paper.title
    const width=Array.from(label).reduce((w,c)=>w+(c.codePointAt(0)>255?1:.59),0)*fontSize
    const left=n.x>(bounds.left+bounds.right)/2, x=n.x+(left?-1:1)*(nodeRadius(n)+3/scale)
    const x0=left?x-width:x, x1=left?x:x+width
    for (const delta of [0,-1.2,1.2]) {
      const y=n.y+delta*fontSize
      if (occupied.some(b=>x0<b.x1+fontSize && x1>b.x0-fontSize && Math.abs(y-b.y)<fontSize*1.4)) continue
      labels.push({n,label,x,y,left})
      occupied.push({x0,x1,y})
      break
    }
  }
  return labels
}

export function createLibraryLineage(React,{useRequest,Result,button}) {
  const {createElement:h, Fragment, memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState}=React
  const Drawing=memo(function Drawing({chart,focus,edge,scale,zoom,compact,marker,bounds}) {
    const selected=edge?new Set([edge.source,edge.target]):focus?new Set([focus,...focus.peers]):null
    const labels=pickLabels(chart,focus,edge,scale,compact,zoom,bounds)
    const paths={normal:[],active:[]}
    for (const link of chart.links) {
      const {source,target}=link
      const active=edge ? link===edge : focus && (source===focus || target===focus)
      const x=source.x-target.x, y=source.y-target.y, len=Math.max(1,Math.hypot(x,y))
      const dx=x/len, dy=y/len, r0=nodeRadius(target)+1, r1=nodeRadius(source)+1
      // Reciprocal citations bend to opposite sides when the direction reverses.
      const bend=Math.min(5,len*.10)
      const d='M '+(target.x+r0*dx)+' '+(target.y+r0*dy)+' Q '+((target.x+source.x)/2-dy*bend)+' '+((target.y+source.y)/2+dx*bend)+' '+(source.x-r1*dx)+' '+(source.y-r1*dy)
      const style=active ? (edge?'selected':source===focus?'out':'in') : selected?'dim':'normal'
      paths[active?'active':'normal'].push(h('g',{key:JSON.stringify([source.id,target.id]),role:'button',tabIndex:-1,
        'aria-label':source.paper.title+' 引用 '+target.paper.title,'data-from':target.id,'data-to':source.id,'data-style':style},
        h('title',null,source.paper.title+' 引用 '+target.paper.title),
        h('path',{className:'rw-atlas-line',d,markerEnd:'url(#'+marker+style+')'}),
        h('path',{className:'rw-atlas-hit',d})))
    }
    const box=chart.isolatedBox
    return h(Fragment,null,h('defs',null,['normal','dim','out','in','selected'].map(key=>h('marker',{
      key,id:marker+key,viewBox:'0 0 8 8',refX:7.8,refY:4,markerWidth:5,markerHeight:5,orient:'auto','data-style':key
    },h('path',{d:'M0 0 L8 4 L0 8 Z',className:'rw-atlas-arrow'})))),
    box&&h('g',{className:'rw-atlas-isolates','aria-hidden':true},
      h('rect',{...box,rx:7}), box.width>64 && h('text',{x:box.x+8,y:box.y+10,fontSize:6.5},'暂无库内引用')),
    paths.normal,paths.active,
    chart.nodes.map(n=>h('g',{key:n.id,'data-paper':n.id,'data-focus':n===focus || n===edge?.source || n===edge?.target,
      'data-muted':!!selected && !selected.has(n),role:'button',tabIndex:n===focus?0:-1,
      'aria-label':n.paper.title,'aria-pressed':n===focus,
      transform:'translate('+n.x+' '+n.y+')',style:{'--rw-node':n.links.length?portfolio[n.group%portfolio.length]:'var(--rw-muted)'}},
      h('title',null,n.paper.title+' · '+n.links.length+' 条直接引用'),
      h('circle',{r:Math.max(nodeRadius(n)+2,5/scale),fill:'transparent'}),
      h('circle',{className:'rw-atlas-node',r:nodeRadius(n)}))),
    labels.map(({n,label,x,y,left})=>h('text',{key:n.id,x,y,dy:'.33em',className:'rw-atlas-label',
      style:{fontSize:11/scale,strokeWidth:3/scale},textAnchor:left?'end':'start'},label)))
  })

  function PaperSearch({chart,choose}) {
    const [term,setTerm]=useState(''), [show,setShow]=useState(false)
    const matches=useMemo(()=>{
      const parts=term.trim().toLocaleLowerCase().split(/\s+/)
      return chart.alphabetical.filter(n=>parts.every(s=>n.paper.title.toLocaleLowerCase().includes(s)))
    },[chart,term])
    function pick(node) { setTerm(''); setShow(false); choose(node) }
    return h('div',{className:'rw-atlas-search',onBlur:e=>{if(!e.currentTarget.contains(e.relatedTarget))setShow(false)},
      onKeyDown:e=>{if(e.key==='Escape'){e.stopPropagation();setShow(false)}}},
      h('input',{type:'search','aria-label':'在图中查找论文',placeholder:'输入题名，定位到图中',value:term,
        onFocus:()=>setShow(true),onClick:()=>setShow(true),onChange:e=>{setTerm(e.target.value);setShow(true)},onKeyDown:e=>{
          if (e.nativeEvent?.isComposing || e.keyCode===229) return
          if (e.key==='Enter' && show && matches[0]) { e.preventDefault();pick(matches[0]) }
          if (e.key==='ArrowDown') { e.preventDefault();setShow(true);e.currentTarget.parentElement.querySelector('button')?.focus() }
        }}),
      show&&h('div',{className:'rw-atlas-matches','aria-label':'匹配的论文'},
        matches.length?matches.map(n=>button(n.paper.title,()=>pick(n),'rw-link',{key:n.id})):
          h('span',{role:'status'},'没有匹配的论文')))
  }

  function Evidence({edge,version,openPaper}) {
    const {source,target}=edge
    const state=useRequest(['library_lineage',{source_id:source.id,target_id:target.id,
      digest:source.paper.digest,target_digest:target.paper.digest}],version)
    return h(Result,{state},({citation})=>h(Fragment,null,
      h('blockquote',null,citation.quote),
      citation.page!=null && h('small',null,'PDF 第 '+citation.page+' 页'),
      button('定位参考文献原文',()=>openPaper({...citation,kind:'paper',title:source.paper.title}),'rw-link')))
  }

  function SidePanel({chart,focus,edge,choose,showEdge,clearEdge,openPaper,version}) {
    if (edge) return h('aside',{className:'rw-atlas-panel','aria-label':'引用依据'},
      h('header',null,h('h3',null,'引用依据'),button('关闭详情',clearEdge,'rw-link')),
      h('p',null,button(edge.source.paper.title,()=>choose(edge.source),'rw-link'),' 引用 ',
        button(edge.target.paper.title,()=>choose(edge.target),'rw-link')),
      h(Evidence,{edge,openPaper,version}))
    if (!focus) {
      return h('aside',{className:'rw-atlas-panel','aria-label':'论文导航'},h('h3',null,chart.links.length?'连接较多的论文':'库内论文'),
        h('ul',null,chart.ranked.slice(0,6).map(n=>h('li',{key:n.id},
          button(n.paper.title,()=>choose(n),'rw-link'),h('small',null,n.links.length+' 条直接引用')))))
    }
    const outgoing=focus.links.filter(e=>e.source===focus), incoming=focus.links.filter(e=>e.target===focus)
    function neighbors(title,items) {
      if (!items.length) return null
      return h('section',null,h('h4',null,title+'（'+items.length+'）'),
        h('ul',null,items.sort((a,b)=>compare(opposite(a,focus),opposite(b,focus))).map(e=>{
          const peer=opposite(e,focus)
          return h('li',{key:peer.id},button(peer.paper.title,()=>choose(peer),'rw-link'),
            button('查看引用依据',()=>showEdge(e),'rw-link rw-atlas-evidence'))
        })))
    }
    return h('aside',{className:'rw-atlas-panel','aria-label':'所选论文'},
      h('h3',null,focus.paper.title),focus.paper.year && h('small',null,
        (focus.paper.year_basis==='arxiv'?'arXiv 版本 · ':'')+focus.paper.year+' 年'),
      button('打开论文原文',()=>openPaper({...focus.paper,kind:'paper'}),'rw-link'),
      !focus.links.length&&h('p',null,'这篇论文尚无可核对的库内引用。'),
      neighbors('本文引用',outgoing),neighbors('引用本文',incoming))
  }

  function MapView({model,route,update,version,openPaper}) {
    const chart=useMemo(()=>layoutLibrary(model),[model])
    const focus=chart.byId.get(route.paperId)
    const edge=route.citation && chart.byId.get(route.citation[0])?.links.find(e=>e.source.id===route.citation[0] && e.target.id===route.citation[1])
    const canvas=useRef(null), dragging=useRef(null), ignoreClick=useRef(false)
    const [size,setSize]=useState({width:600,height:400}), [drag,setDrag]=useState(null)
    const marker='rw-atlas-'+useId().replace(/[^a-zA-Z0-9-]/g,'')+'-'
    const zoom=route.camera?.zoom || 1
    const cx=route.camera?.x ?? chart.width/2, cy=route.camera?.y ?? chart.height/2
    const fit=Math.max(.01,Math.min((size.width-12)/chart.width,(size.height-12)/chart.height)), scale=fit*zoom
    const bounds=useMemo(()=>({left:cx-size.width/(2*scale),right:cx+size.width/(2*scale),
      top:cy-size.height/(2*scale),bottom:cy+size.height/(2*scale)}),[cx,cy,size,scale])
    const tx=size.width/2-cx*scale+(drag?.x||0), ty=size.height/2-cy*scale+(drag?.y||0)
    useLayoutEffect(()=>{
      const el=canvas.current
      if (!el) return
      const measure=()=>{const {width,height}=el.getBoundingClientRect();if(width&&height)setSize(s=>s.width===width&&s.height===height?s:{width,height})}
      measure(); const observer=new ResizeObserver(measure);observer.observe(el)
      return ()=>observer.disconnect()
    },[chart.nodes.length>0])
    const change=fields=>update(old=>({...old,...fields}))
    const setCamera=(nextZoom,x=cx,y=cy)=>change({camera:{zoom:limit(nextZoom,1,8),x:limit(x,0,chart.width),y:limit(y,0,chart.height)}})
    useEffect(()=>{
      const el=canvas.current
      if (!el) return
      function wheel(e) {
        if (!e.ctrlKey && !e.metaKey) return
        e.preventDefault()
        const rect=el.getBoundingClientRect(), unit=e.deltaMode===1?16:e.deltaMode===2?rect.height:1
        const next=limit(zoom*Math.exp(-limit(e.deltaY*unit,-140,140)*.007),1,8)
        if (next===zoom) return
        // Keep the paper beneath the pointer at the same position while zooming.
        const offset=1/scale-1/(fit*next)
        setCamera(next,cx+(e.clientX-rect.left-rect.width/2)*offset,cy+(e.clientY-rect.top-rect.height/2)*offset)
      }
      el.addEventListener('wheel',wheel,{passive:false})
      return ()=>el.removeEventListener('wheel',wheel)
    },[chart,zoom,cx,cy,fit,scale,update])
    const reset=()=>change({paperId:undefined,citation:undefined,camera:undefined})
    function choose(node,recenter=true) {
      change({paperId:node.id,citation:undefined,...(recenter?{camera:{x:node.x,y:node.y,zoom:Math.max(zoom,1.7)}}:{})})
    }
    function showEdge(link) {
      change({paperId:focus && [link.source,link.target].includes(focus)?focus.id:undefined,citation:[link.source.id,link.target.id]})
    }
    function pickShape(target) {
      const item=target.closest('[data-paper],[data-from]')
      if (!item) return false
      if (item.hasAttribute('data-paper')) choose(chart.byId.get(item.dataset.paper),false)
      else {
        const source=chart.byId.get(item.dataset.to), link=source.links.find(e=>e.source===source && e.target.id===item.dataset.from)
        if (link) showEdge(link)
      }
      return true
    }
    if (!chart.nodes.length) return h('p',{className:'rw-empty'},'库里还没有已发布的论文。')
    return h('section',{className:'rw-atlas','aria-label':'全库论文脉络'},
      h('p',{className:'rw-atlas-count'},chart.nodes.length+' 篇论文 · '+chart.links.length+' 条直接引用 · '+chart.isolates.length+' 篇暂无库内连线'),
      h('div',{className:'rw-atlas-toolbar'},
        h(PaperSearch,{chart,choose}),
        h('div',{className:'rw-atlas-zoom'},button('缩小',()=>setCamera(zoom/1.5),'rw-chip',{disabled:zoom<=1}),
          button('放大',()=>setCamera(zoom*1.5),'rw-chip',{disabled:zoom>=8}),
          button('全图',reset,'rw-chip'))),
      h('div',{className:'rw-atlas-columns'},h('div',{className:'rw-atlas-board'},
        h('svg',{ref:canvas,className:'rw-atlas-canvas',role:'group',tabIndex:0,'aria-label':'全库论文引用图',
          'aria-description':'方向键或拖动可平移，加减键或按住 Ctrl 或 ⌘ 滚动可缩放，Home 键返回全图。',
          onPointerDown:e=>{if(e.button===0 && e.isPrimary!==false){ignoreClick.current=false;dragging.current={id:e.pointerId,x:e.clientX,y:e.clientY}}},
          onPointerMove:e=>{
            const p=dragging.current
            if (!p || p.id!==e.pointerId || !(e.buttons&1)) return
            const x=e.clientX-p.x,y=e.clientY-p.y
            if (!ignoreClick.current && Math.hypot(x,y)<5) return
            ignoreClick.current=true;e.currentTarget.setPointerCapture(e.pointerId);setDrag({x,y})
          },
          onPointerUp:e=>{
            const p=dragging.current
            if (!p || p.id!==e.pointerId) return
            if (ignoreClick.current) setCamera(zoom,cx-(e.clientX-p.x)/scale,cy-(e.clientY-p.y)/scale)
            dragging.current=null;setDrag(null)
          },
          onPointerCancel:()=>{dragging.current=null;setDrag(null)},
          onClick:e=>{if(!ignoreClick.current)pickShape(e.target)},
          onKeyDown:e=>{
            const delta=75/scale
            if (e.key==='+' || e.key==='=') setCamera(zoom*1.5)
            else if (e.key==='-') setCamera(zoom/1.5)
            else if (e.key==='Home' || e.key==='Escape') reset()
            else if (e.key==='ArrowLeft') setCamera(zoom,cx-delta,cy)
            else if (e.key==='ArrowRight') setCamera(zoom,cx+delta,cy)
            else if (e.key==='ArrowUp') setCamera(zoom,cx,cy-delta)
            else if (e.key==='ArrowDown') setCamera(zoom,cx,cy+delta)
            else if (![' ','Enter'].includes(e.key) || !pickShape(e.target)) return
            e.preventDefault()
          }},
        h('g',{transform:'translate('+tx+' '+ty+') scale('+scale+')'},
          h(Drawing,{chart,focus,edge,scale,zoom,compact:size.width<440,marker,bounds}))),
        h('p',{className:'rw-atlas-legend'},'箭头从被引论文指向引用它的论文。',
          focus && !edge?'棕线连到本文引用的论文，绿线连到引用本文的论文。':'点越大，库内直接引用越多。',
          '点连线查原文，拖动可平移。')),
        h(SidePanel,{chart,focus,edge,choose,showEdge,clearEdge:()=>change({citation:undefined}),openPaper,version})))
  }

  return function LibraryLineage(props) {
    const state=useRequest(['library_lineage',{}],props.version)
    return h(Result,{state},model=>h(MapView,{...props,model}))
  }
}
