const compareTitle = (a,b) => a.paper.title.localeCompare(b.paper.title) || a.id.localeCompare(b.id)
const byDegree = (a,b) => b.links.length-a.links.length || compareTitle(a,b)
export const nodeRadius = n => 2.9+Math.min(3,Math.sqrt(n.links.length)*.36)
export const cardWidth = 124
export const cardHeight = 38

// Follow only bibliographic edges with a strictly later year. A long, verified
// chain gives the overview a readable starting point; all other edges remain inspectable.
function chronologicalChain(nodes) {
  let last=null
  for (const n of nodes) {
    n.depth=1
    n.weight=Math.log1p(n.links.length)
    for (const {source,target} of n.links) {
      if (source!==n || target.year===null || target.year>=n.year) continue
      const depth=target.depth+1, weight=target.weight+Math.log1p(n.links.length)
      if (depth>n.depth || (depth===n.depth && weight>n.weight)) {
        n.previous=target; n.depth=depth; n.weight=weight
      }
    }
    if (!last || n.depth>last.depth || (n.depth===last.depth && n.weight>last.weight)) last=n
  }
  const chain=[]
  if (last?.depth>1) for (let node=last;node;node=node.previous) chain.unshift(node)
  return chain
}

export function layoutLibrary(model) {
  const nodes=model.papers.map(paper=>({paper,id:paper.source_id,year:Number.isInteger(paper.year)?paper.year:null,peers:new Set(),links:[]}))
  const byId=new Map(nodes.map(n=>[n.id,n]))
  const links=model.citations.map(({source_id,target_id})=>{
    const source=byId.get(source_id), target=byId.get(target_id), link={source,target}
    source.links.push(link); target.links.push(link)
    source.peers.add(target); target.peers.add(source)
    return link
  })
  const groups=new Map()
  for (const n of nodes) {
    if (!groups.has(n.year)) groups.set(n.year,[])
    groups.get(n.year).push(n)
  }
  const years=[...groups.keys()].filter(year=>year!==null).sort((a,b)=>a-b)
  const ordered=years.flatMap(year=>groups.get(year).sort(byDegree))
  const chain=chronologicalChain(ordered)
  if (groups.has(null)) years.push(null)
  const bands=[], gridCols=10, pitch=13
  let left=8, height=255
  for (const year of years) {
    const members=groups.get(year).sort(byDegree)
    if (year===null && bands.length) left+=28
    const byMonth=new Map()
    for (const node of members) {
      const month=node.paper.month
      const key=Number.isInteger(month) && month>=1 && month<=12 ? month : null
      if (!byMonth.has(key)) byMonth.set(key,[])
      byMonth.get(key).push(node)
    }
    const months=[...byMonth.keys()].filter(m=>m!==null).sort((a,b)=>a-b)
    const monthly=year!==null && members.length>=36 && months.length>=2
    if (byMonth.has(null)) months.push(null)
    const band={year,key:String(year??'unknown'),left,members,monthly,slots:[],featured:[]}
    const slots=monthly ? months.map(month=>({month,members:byMonth.get(month)})) : [{month:null,members}]
    const primary=chain.find(n=>n.year===year)
    let next=left
    for (const slot of slots) {
      slot.columns=monthly ? Math.ceil(Math.sqrt(slot.members.length*.7)) : members.length<=28 ? 1 : gridCols
      slot.width=monthly ? Math.max(slot.month===null?46:29,slot.columns*pitch+10) :
        Math.max(members.length===1?118:144,slot.columns*pitch+16)
      slot.left=next;slot.x=next+slot.width/2;next+=slot.width
    }
    band.width=next-left;band.x=left+band.width/2;band.slots=slots
    // The large latest year has many dated papers. Each month occupies its own
    // horizontal space; a missing month gets a separate slot outside that sequence.
    const occupied=[[],[],[]]
    const first=slots.find(slot=>slot.members.includes(primary))
    for (const slot of first?[first,...slots.filter(s=>s!==first)]:slots) {
      const top=slot.members.includes(primary) ? [primary,...slot.members.filter(n=>n!==primary)] : slot.members
      const candidates=top.slice(0,monthly?1:3)
      for (const n of candidates) {
        const width=monthly?105:Math.min(cardWidth,band.width-21)
        const cardX=Math.max(left+width/2+5,Math.min(next-width/2-5,slot.x))
        const row=occupied.findIndex(xs=>xs.every(v=>Math.abs(v-cardX)>width+5))
        if (row<0) continue
        occupied[row].push(cardX)
        n.featured=true;n.cardLeft=cardX-width/2;n.cardWidth=width;n.x=slot.x;n.y=76+row*55
        band.featured.push(n)
      }
      const others=slot.members.filter(n=>!n.featured)
      const cols=Math.min(slot.columns,others.length)
      others.forEach((n,i)=>{
        n.x=slot.x+(i%cols-(cols-1)/2)*pitch
        n.y=233+Math.floor(i/cols)*pitch
      })
    }
    for (const n of members){n.band=band;height=Math.max(height,n.y+20)}
    bands.push(band);left=next
  }
  // Prefer nearby connections for the two secondary cards. A single edge per
  // card keeps the timeline legible and its directions come from real citations.
  for (const n of nodes.filter(n=>n.featured)) {
    const candidates=n.links.filter(e=>e.source===n && e.target.featured && e.target.year!==null && n.year!==null && e.target.year<=n.year)
    const previous=candidates.find(e=>e.target===n.previous && chain.includes(n))
    const nearest=candidates.sort((a,b)=>Number(a.target.year===n.year)-Number(b.target.year===n.year) || b.target.year-a.target.year || byDegree(a.target,b.target))[0]
    if (previous) previous.overview='chain'
    else if (nearest) nearest.overview='context'
  }
  return {nodes,links,byId,bands,chain,ranked:[...nodes].sort(byDegree),alphabetical:[...nodes].sort(compareTitle),
    isolates:nodes.filter(n=>!n.links.length),width:Math.max(1,left+8),height}
}
