const compareTitle = (a,b) => a.paper.title.localeCompare(b.paper.title) || a.id.localeCompare(b.id)
const byDegree = (a,b) => b.links.length-a.links.length || compareTitle(a,b)
const turn = Math.PI * (3-Math.sqrt(5))
export const nodeRadius=n=>3.1+Math.min(5,Math.sqrt(n.links.length)*.55)

function separateNodes(nodes, width, height) {
  // Strongly connected hubs can converge onto the same point. Reserve space
  // around each circle so that even a short citation has a visible arrow.
  const grid=new Map(), cellSize=28, gap=8
  let left=0, top=0, right=width, bottom=height
  for (const n of [...nodes].sort(byDegree)) {
    const radius=nodeRadius(n)
    for (let i=0; ; i++) {
      const step=3.5*Math.sqrt(i), x=n.x+step*Math.cos(i*turn), y=n.y+step*Math.sin(i*turn)
      const col=Math.floor(x/cellSize), row=Math.floor(y/cellSize)
      let free=true
      for (let k=col-1; k<=col+1 && free; k++) for (let j=row-1; j<=row+1 && free; j++) {
        free=!(grid.get(k+','+j) || []).some(m=>Math.hypot(x-m.x,y-m.y)<radius+nodeRadius(m)+gap)
      }
      if (!free) continue
      n.x=x; n.y=y
      const key=col+','+row
      if (!grid.has(key)) grid.set(key,[])
      grid.get(key).push(n)
      left=Math.min(left,x-radius-4); right=Math.max(right,x+radius+4)
      top=Math.min(top,y-radius-4); bottom=Math.max(bottom,y+radius+4)
      break
    }
  }
  for (const n of nodes) {n.x-=left; n.y-=top}
  return {nodes,width:right-left,height:bottom-top}
}

function connectedLayout(nodes, links) {
  const width = Math.max(80, Math.sqrt(nodes.length)*44)
  const height = Math.max(65, width*.74)
  // Nearby graph neighbors start near one another. A fixed number of relaxation
  // steps keeps the map still between visits and costs nothing during navigation.
  const ordered = [nodes[0]], seen = new Set(ordered)
  for (let i=0; i<ordered.length; i++) {
    for (const peer of ordered[i].peers) {
      if (!seen.has(peer)) { seen.add(peer); ordered.push(peer) }
    }
  }
  ordered.forEach((n,i) => {
    const radius = 16*Math.sqrt(i)
    n.x=radius*Math.cos(turn*i); n.y=radius*Math.sin(turn*i); n.vx=0; n.vy=0
  })
  const cellSize = 55
  for (let step=0; step<85; step++) {
    const grid = new Map()
    for (const n of nodes) {
      const col=Math.floor(n.x/cellSize), row=Math.floor(n.y/cellSize)
      for (let dx=-1; dx<=1; dx++) for (let dy=-1; dy<=1; dy++) {
        for (const m of grid.get((col+dx)+','+(row+dy)) || []) {
          const x=n.x-m.x, y=n.y-m.y, dist=Math.max(1,Math.hypot(x,y))
          const push=Math.max(0,1-dist/cellSize)*2.5/dist
          n.vx+=x*push; n.vy+=y*push; m.vx-=x*push; m.vy-=y*push
        }
      }
      const key=col+','+row
      if (!grid.has(key)) grid.set(key,[])
      grid.get(key).push(n)
    }
    for (const {source,target} of links) {
      const x=target.x-source.x, y=target.y-source.y
      const dist=Math.max(1,Math.hypot(x,y)), pull=(dist-35)*.026/dist
      source.vx+=x*pull; source.vy+=y*pull; target.vx-=x*pull; target.vy-=y*pull
    }
    for (const n of nodes) {
      n.x+=(n.vx=(n.vx-n.x*.001)*.64)
      n.y+=(n.vy=(n.vy-n.y*.001)*.64)
    }
  }
  let minX=Infinity, maxX=-Infinity, minY=Infinity, maxY=-Infinity
  for (const n of nodes) {
    minX=Math.min(minX,n.x); maxX=Math.max(maxX,n.x)
    minY=Math.min(minY,n.y); maxY=Math.max(maxY,n.y)
  }
  for (const n of nodes) {
    n.x=maxX>minX ? 15+(n.x-minX)/(maxX-minX)*(width-30) : width/2
    n.y=maxY>minY ? 15+(n.y-minY)/(maxY-minY)*(height-30) : height/2
  }
  return separateNodes(nodes,width,height)
}

function pack(tiles, rowWidth) {
  let x=0, y=0, rowHeight=0, right=0
  const origins=[]
  for (const tile of tiles) {
    if (x && x+tile.width>rowWidth+1) { x=0; y+=rowHeight+16; rowHeight=0 }
    origins.push({x,y})
    right=Math.max(right,x+tile.width)
    rowHeight=Math.max(rowHeight,tile.height)
    x+=tile.width+16
  }
  const width=right+24, height=y+rowHeight+24
  return {width,height,origins, area:Math.max(width/1.65,height)**2}
}

export function layoutLibrary(model) {
  const nodes=model.papers.map(paper=>({paper,id:paper.source_id,peers:new Set(),links:[]}))
  const byId=new Map(nodes.map(n=>[n.id,n]))
  const links=model.citations.map(edge=>{
    const source=byId.get(edge.source_id), target=byId.get(edge.target_id)
    const link={source,target}
    source.links.push(link); target.links.push(link)
    source.peers.add(target); target.peers.add(source)
    return link
  })
  const ranked=[...nodes].sort(byDegree), visited=new Set(), groups=[], isolates=[]
  for (const n of ranked) {
    if (!n.links.length) { isolates.push(n); continue }
    if (visited.has(n)) continue
    const group=[n], edges=new Set()
    visited.add(n)
    for (let i=0; i<group.length; i++) {
      const member=group[i]
      for (const link of member.links) edges.add(link)
      for (const peer of member.peers) if (!visited.has(peer)) { visited.add(peer); group.push(peer) }
    }
    groups.push(connectedLayout(group,edges))
  }
  groups.sort((a,b)=>b.nodes.length-a.nodes.length || compareTitle(a.nodes[0],b.nodes[0]))
  const tiles=[...groups]
  if (isolates.length) {
    const columns=Math.ceil(Math.sqrt(isolates.length*1.6))
    isolates.forEach((n,i)=>{n.x=15+18*(i%columns); n.y=24+18*Math.floor(i/columns)})
    tiles.push({nodes:isolates,width:Math.max(55,12+18*columns),height:21+18*Math.ceil(isolates.length/columns)})
  }
  const widest=Math.max(1,...tiles.map(t=>t.width))
  const typical=Math.sqrt(tiles.reduce((n,t)=>n+(t.width+16)*(t.height+16),0)*1.65)
  const choices=[widest,typical,typical*1.25,typical*1.5].map(w=>pack(tiles,Math.max(widest,w)))
  const packed=choices.reduce((best,v)=>v.area<best.area?v:best)
  let isolatedBox=null
  tiles.forEach((tile,i)=>{
    const {x,y}=packed.origins[i]
    for (const node of tile.nodes) { node.x+=x+12; node.y+=y+12; node.group=i }
    if (tile.nodes===isolates) isolatedBox={x:x+12,y:y+12,width:tile.width,height:tile.height}
  })
  return {nodes,links,byId,ranked,alphabetical:[...nodes].sort(compareTitle),isolates,isolatedBox,
    width:packed.width,height:packed.height}
}
