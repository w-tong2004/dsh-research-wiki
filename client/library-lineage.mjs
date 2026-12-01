import { layoutLibrary, nodeRadius, cardHeight } from './library-layout.mjs'

const compare=(a,b)=>a.paper.title.localeCompare(b.paper.title) || a.id.localeCompare(b.id)
const limit=(n,low,high)=>Math.max(low,Math.min(high,n))
const opposite=(edge,n)=>edge.source===n?edge.target:edge.source
const yearName=year=>year===null?'年份待核':String(year)
const dateBasis={paper:'论文标注',arxiv:'arXiv 版本',arxiv_id:'arXiv 首次提交',proceedings:'会议论文集年份',zotero:'Zotero 书目',zotero_backup:'Zotero 书目备份',bibliography:'引用书目'}
function dateOf(paper) {
  if (!Number.isInteger(paper.year)) return '年份待核'
  return paper.year+' 年'+(paper.month?' '+paper.month+' 月':'')
}

// A two-line excerpt of the real title. The complete title is on hover,
// in the year list, and in the selected paper's details.
function titleLines(title,budget) {
  const prefix=title.match(/^(.{2,28}?)[：:]\s+\S/u)?.[1]
  const short=prefix && prefix.split(/\s+/).length<=4 ? prefix : title.trim()
  const glyph=c=>c.codePointAt(0)>255?1:/[ilI.,!:;'|]/.test(c)?.28:/[MW@]/.test(c)?.91:/[A-Z]/.test(c)?.68:.51
  const width=s=>Array.from(s).reduce((sum,c)=>sum+glyph(c),0)
  const words=short.split(/\s+/u),lines=[]
  const ellipsize=value=>{
    const chars=Array.from(value)
    while(chars.length && width(chars.join('')+'…')>budget)chars.pop()
    return chars.join('').trimEnd()+'…'
  }
  for(let i=0;i<words.length && lines.length<2;) {
    let line=words[i++]
    if(width(line)>budget && /[\u3400-\u9fff]/u.test(line)) {
      const chars=Array.from(line)
      line=''
      while(chars.length && width(line+chars[0])<=budget)line+=chars.shift()
      if(chars.length)words.splice(i,0,chars.join(''))
    }
    while(i<words.length && width(line+' '+words[i])<=budget)line+=' '+words[i++]
    if(width(line)>budget || (lines.length===1 && i<words.length))line=ellipsize(line)
    lines.push(line)
  }
  return lines
}

function side(n,right) {
  return n.featured ? n.cardLeft+(right?n.cardWidth:0) : n.x+(right?1:-1)*(nodeRadius(n)+1)
}

function curve({source,target},cards) {
  const dx=source.x-target.x, same=Math.abs(dx)<16
  if (same) {
    const right=target.y<=source.y, a=side(target,right), b=side(source,right)
    const bend=(right?Math.max(a,b):Math.min(a,b))+(right?1:-1)*(14+Math.min(20,Math.abs(target.y-source.y)*.13))
    return 'M '+a+' '+target.y+' C '+bend+' '+target.y+' '+bend+' '+source.y+' '+b+' '+source.y
  }
  const forward=dx>0, a=side(target,forward), b=side(source,!forward)
  if (source.featured && target.featured && source.y===target.y &&
      cards.some(n=>n!==source && n!==target && n.y===source.y && n.cardLeft<Math.max(a,b) && n.cardLeft+n.cardWidth>Math.min(a,b))) {
    // Crossing under an intervening card would make it look like an endpoint.
    // Use the open lane above this row, touching only the two actual papers.
    const start=target.cardLeft+target.cardWidth/2,end=source.cardLeft+source.cardWidth/2
    const y=source.y-cardHeight/2,lane=y-(source.y===76?34:17)
    return 'M '+start+' '+y+' C '+start+' '+lane+' '+end+' '+lane+' '+end+' '+y
  }
  const t=(b-a)*.46
  return 'M '+a+' '+target.y+' C '+(a+t)+' '+target.y+' '+(b-t)+' '+source.y+' '+b+' '+source.y
}

export function createLibraryLineage(React,{useRequest,Result,button}) {
  const {createElement:h, Fragment, memo, useEffect, useId, useLayoutEffect, useMemo, useRef, useState}=React
  const Drawing=memo(function Drawing({chart,focus,edge,scale,all,marker}) {
    const selected=edge?new Set([edge.source,edge.target]):focus?new Set([focus,...focus.peers]):null
    const paths={normal:[],active:[]}
    for(const link of chart.links) {
      const {source,target}=link
      const active=edge?link===edge:focus && (source===focus || target===focus)
      const style=active?(edge?'selected':source===focus?'out':'in'):selected?'dim':link.overview || (all?'normal':'hidden')
      paths[active?'active':'normal'].push(h('g',{key:JSON.stringify([source.id,target.id]),role:'button',tabIndex:-1,
        'aria-label':source.paper.title+' 引用 '+target.paper.title,'data-from':target.id,'data-to':source.id,'data-style':style},
        h('title',null,source.paper.title+' 引用 '+target.paper.title),
        h('path',{className:'rw-atlas-line',d:link.path,markerEnd:'url(#'+marker+style+')'}),
        h('path',{className:'rw-atlas-hit',d:link.path})))
    }
    return h(Fragment,null,h('defs',null,['normal','dim','out','in','selected','context','chain'].map(key=>h('marker',{
      key,id:marker+key,viewBox:'0 0 8 8',refX:7.8,refY:4,markerWidth:5,markerHeight:5,orient:'auto','data-style':key
    },h('path',{d:'M0 0 L8 4 L0 8 Z',className:'rw-atlas-arrow'})))),
    paths.normal,paths.active,
    chart.nodes.map(n=>{
      const fontSize=Math.min(19,Math.max(10,11.8/scale))
      const lines=n.featured?titleLines(n.paper.title,(n.cardWidth-12)/fontSize):[]
      const x=n.cardLeft-n.x
      return h('g',{key:n.id,'data-paper':n.id,'data-year':n.band.key,'data-month':n.paper.month||'unknown',
        'data-focus':n===focus||n===edge?.source||n===edge?.target,'data-muted':!!selected&&!selected.has(n),
        role:'button',tabIndex:n===focus?0:-1,'aria-label':n.paper.title,'aria-pressed':n===focus,
        transform:'translate('+n.x+' '+n.y+')',style:{'--rw-node':n.links.length?'var(--rw-accent)':'var(--rw-muted)'}},
        h('title',null,n.paper.title+' · '+dateOf(n.paper)+' · '+n.links.length+' 条直接引用'),
        n.featured?h(Fragment,null,h('rect',{x,y:-cardHeight/2,width:n.cardWidth,height:cardHeight,rx:5,className:'rw-timeline-card'}),
          h('text',{x:x+6,className:'rw-timeline-title',style:{fontSize},textAnchor:'start'},
            lines.map((line,i)=>h('tspan',{key:i,x:x+6,y:(i-(lines.length-1)/2)*fontSize*1.05+fontSize*.33},line)))):
          h(Fragment,null,h('circle',{r:Math.max(nodeRadius(n)+1,Math.min(6,4/scale)),fill:'transparent'}),
            h('circle',{className:'rw-atlas-node',r:nodeRadius(n)})))
    }))
  })

  function Axis({chart,tx,scale,width,height,chooseYear}) {
    return h('g',{className:'rw-timeline-axis'},
      h('rect',{width,height:43,className:'rw-timeline-axis-bg'}),
      chart.bands.map(b=>{
        const left=tx+b.left*scale,center=tx+b.x*scale,w=b.width*scale
        const yearSize=Math.min(16,Math.max(7,(w-5)/(b.year===null?4:2.7)))
        return h('g',{key:b.key,'data-year-group':b.key,role:'button',tabIndex:0,'aria-label':yearName(b.year)+'，'+b.members.length+' 篇',
          onClick:()=>chooseYear(b),onKeyDown:e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();e.stopPropagation();chooseYear(b)}}},
          h('title',null,yearName(b.year)+' · '+b.members.length+' 篇。点开查看该年论文。'),
          h('rect',{x:left,y:0,width:w,height:43,fill:'transparent'}),
          h('line',{x1:left+2,x2:left+w-2,y1:22,y2:22,className:'rw-timeline-rule'}),
          h('text',{x:center,y:17,fontSize:yearSize,textAnchor:'middle',className:'rw-timeline-year'},yearName(b.year)),
          b.monthly?b.slots.map(s=>{
            const label=s.month===null?'月份待核':s.month+'月'
            const size=Math.min(10,Math.max(4,s.width*scale/(s.month===null?4:2.5)))
            return h('text',{key:s.month??'unspecified',x:tx+s.x*scale,y:37,fontSize:size,textAnchor:'middle',
              'data-month-group':b.key+'-'+(s.month===null?'unknown':String(s.month).padStart(2,'0'))},label)
          }):h('text',{x:center,y:36,fontSize:Math.min(10,Math.max(6,w/5)),textAnchor:'middle'},b.members.length+' 篇'))
      }))
  }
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

  function SidePanel({chart,band,focus,edge,choose,showEdge,clearEdge,openPaper,version}) {
    if (edge) return h('aside',{className:'rw-atlas-panel','aria-label':'引用依据'},
      h('header',null,h('h3',null,'引用依据'),button('关闭详情',clearEdge,'rw-link')),
      h('p',null,button(edge.source.paper.title,()=>choose(edge.source),'rw-link'),' 引用 ',
        button(edge.target.paper.title,()=>choose(edge.target),'rw-link')),
      h(Evidence,{edge,openPaper,version}))
    if (!focus) {
      const list=band?[...band.members].sort((a,b)=>(a.paper.month||13)-(b.paper.month||13)||compare(a,b)):
        chart.chain.length?chart.chain:chart.bands.flatMap(b=>b.featured)
      return h('aside',{className:'rw-atlas-panel','aria-label':'论文导航'},
        h('h3',null,band?yearName(band.year)+' · '+band.members.length+' 篇论文':chart.chain.length?'跨年引用链':'各年论文'),
        !band&&chart.chain.length>0&&h('p',{className:'rw-meta'},'下列每篇都直接引用了前一篇。'),
        h('ol',{className:'rw-timeline-index'},list.map(n=>h('li',{key:n.id},
          h('small',null,dateOf(n.paper)),button(n.paper.title,()=>choose(n),'rw-link')))))
    }    const outgoing=focus.links.filter(e=>e.source===focus), incoming=focus.links.filter(e=>e.target===focus)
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
      h('h3',null,focus.paper.title),h('small',null,dateOf(focus.paper)+(dateBasis[focus.paper.year_basis]?' · '+dateBasis[focus.paper.year_basis]:'')),
      button('打开论文原文',()=>openPaper({...focus.paper,kind:'paper'}),'rw-link'),
      !focus.links.length&&h('p',null,'这篇论文尚无可核对的库内引用。'),
      neighbors('本文引用',outgoing),neighbors('引用本文',incoming))
  }

  function MapView({model,route,update,version,openPaper}) {
    const chart=useMemo(()=>{const map=layoutLibrary(model);const cards=map.bands.flatMap(b=>b.featured);for(const link of map.links) link.path=curve(link,cards);return map},[model])
    const band=chart.bands.find(b=>b.key===route.yearKey)
    const focus=chart.byId.get(route.paperId)
    const edge=route.citation && chart.byId.get(route.citation[0])?.links.find(e=>e.source.id===route.citation[0] && e.target.id===route.citation[1])
    const canvas=useRef(null), dragging=useRef(null), ignoreClick=useRef(false)
    const [size,setSize]=useState({width:600,height:400}), [drag,setDrag]=useState(null)
    const marker='rw-atlas-'+useId().replace(/[^a-zA-Z0-9-]/g,'')+'-'
    const fit=Math.max(.01,Math.min((size.width-12)/chart.width,(size.height-45)/chart.height))
    // On a narrow screen open at the earliest year, with titles large enough
    // to read. The year picker jumps directly across a long time span.
    const initialZoom=size.width<540 ? limit(.89/fit,1,20) : 1
    const zoom=route.camera?.zoom||initialZoom,scale=fit*zoom
    const cx=route.camera?.x??Math.min(chart.width/2,(size.width-12)/(2*scale))
    const cy=route.camera?.y??Math.min(chart.height/2,(size.height-4)/(2*scale))
    const tx=size.width/2-cx*scale+(drag?.x||0),ty=size.height/2-cy*scale+(drag?.y||0)
    useLayoutEffect(()=>{
      const el=canvas.current
      if (!el) return
      const measure=()=>{const {width,height}=el.getBoundingClientRect();if(width&&height)setSize(s=>s.width===width&&s.height===height?s:{width,height})}
      measure(); const observer=new ResizeObserver(measure);observer.observe(el)
      return ()=>observer.disconnect()
    },[chart.nodes.length>0])
    const change=fields=>update(old=>({...old,...fields}))
    const setCamera=(nextZoom,x=cx,y=cy)=>change({camera:{zoom:limit(nextZoom,1,24),x:limit(x,0,chart.width),y:limit(y,0,chart.height)}})
    useEffect(()=>{
      const el=canvas.current
      if (!el) return
      function wheel(e) {
        if (!e.ctrlKey && !e.metaKey) return
        e.preventDefault()
        const rect=el.getBoundingClientRect(), unit=e.deltaMode===1?16:e.deltaMode===2?rect.height:1
        const next=limit(zoom*Math.exp(-limit(e.deltaY*unit,-140,140)*.007),1,24)
        if (next===zoom) return
        // Keep the paper beneath the pointer at the same position while zooming.
        const offset=1/scale-1/(fit*next)
        setCamera(next,cx+(e.clientX-rect.left-rect.width/2)*offset,cy+(e.clientY-rect.top-rect.height/2)*offset)
      }
      el.addEventListener('wheel',wheel,{passive:false})
      return ()=>el.removeEventListener('wheel',wheel)
    },[chart,zoom,cx,cy,fit,scale,update])
    const reset=()=>change({paperId:undefined,citation:undefined,yearKey:undefined,camera:{zoom:1,x:chart.width/2,y:chart.height/2}})
    function chooseYear(b) {
      const localZoom=limit(Math.min((size.width-24)/b.width,1.30)/fit,1,24)
      change({yearKey:b.key,paperId:undefined,citation:undefined,camera:{x:b.x,y:chart.height/2,zoom:localZoom}})
    }
    function choose(node,recenter=true) {
      change({paperId:node.id,citation:undefined,yearKey:node.band.key,...(recenter?{camera:{x:node.x,y:node.y,zoom:limit(Math.max(zoom,1.1/fit),1,24)}}:{})})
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
        h('select',{'aria-label':'定位年份',value:band?.key||'',onChange:e=>{const found=chart.bands.find(b=>b.key===e.target.value);if(found)chooseYear(found);else reset()}},
          h('option',{value:''},'定位年份'),chart.bands.map(b=>h('option',{key:b.key,value:b.key},yearName(b.year)+' · '+b.members.length+' 篇'))),
        h('label',{className:'rw-timeline-all'},h('input',{type:'checkbox',checked:!!route.allLines,onChange:e=>change({allLines:e.target.checked})}),'全部连线'),
        h('div',{className:'rw-atlas-zoom'},button('缩小',()=>setCamera(zoom/1.5),'rw-chip',{disabled:zoom<=1}),
          button('放大',()=>setCamera(zoom*1.5),'rw-chip',{disabled:zoom>=24}),
          button('全图',reset,'rw-chip'))),
      h('div',{className:'rw-atlas-columns','data-overview':!focus&&!edge&&!band},h('div',{className:'rw-atlas-board'},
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
          h('g',{className:'rw-timeline-guides','aria-hidden':true},
            chart.bands.map((b,i)=>h('g',{key:b.key},
              h('rect',{x:b.left,y:2,width:b.width,height:chart.height-5,className:b.year===null?'rw-timeline-undated':i%2?'rw-timeline-stripe':'rw-timeline-plain'}),
              b.slots.map(slot=>h('line',{key:slot.left,x1:slot.x,x2:slot.x,y1:2,y2:chart.height-5}))))),
          h(Drawing,{chart,focus,edge,scale,all:route.allLines,marker})),
        h(Axis,{chart,tx,scale,width:size.width,height:size.height,chooseYear})),
        h('p',{className:'rw-atlas-legend'},h('strong',null,'早 → 晚'),' · 箭头由被引论文指向引用它的论文。',
          focus&&!edge?'棕线为本文引用，绿线为引用本文。':'点论文展开它的全部引用。','点年份可浏览整栏。')),
        h(SidePanel,{chart,band,focus,edge,choose,showEdge,clearEdge:()=>change({citation:undefined}),openPaper,version})))
  }

  return function LibraryLineage(props) {
    const state=useRequest(['library_lineage',{}],props.version)
    return h(Result,{state},model=>h(MapView,{...props,model}))
  }
}
