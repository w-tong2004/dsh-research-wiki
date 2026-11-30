import { createGraph3D, graph3DStyles } from './graph-3d.mjs'

// Project each evidence entry independently. Two labels used in different
// entries from the same paper do not imply a relationship with each other.
export function compactGraph(data) {
  const visible = new Set(['source', 'problem', 'method'])
  const byId = new Map(data.nodes.map(node => [node.id, node]))
  const members = new Map()
  for (const { source, target } of data.edges) {
    const from = byId.get(source), to = byId.get(target)
    if (!from || !to) continue
    const [entry, node] = from.type === 'entry' ? [from, to] : [to, from]
    if (entry.type !== 'entry' || !visible.has(node.type)) continue
    if (!members.has(entry.id)) members.set(entry.id, new Set())
    members.get(entry.id).add(node.id)
  }
  const edges = new Map()
  for (const [entry, neighbors] of members) {
    const nodes = [...neighbors].sort()
    for (let i = 0; i < nodes.length; i++) {
      for (const target of nodes.slice(i + 1)) {
        const source = nodes[i]
        if (byId.get(source).type === byId.get(target).type) continue
        const key = JSON.stringify([source, target])
        if (!edges.has(key)) edges.set(key, { source, target, entryIds: [] })
        edges.get(key).entryIds.push(entry)
      }
    }
  }
  return { nodes: data.nodes.filter(n => visible.has(n.type)), edges: [...edges.values()] }
}

const graphTypes = {
  source: '来源', entry: '证据', problem: '研究问题', method: '方法', claim: '发现',
  gap: '研究空白', disagreement: '分歧', community: '社区', domain: '领域', experience: '经验', exemplar: '范例',
}
const graphColors = {
  source: ['#265d9a', '#8ebefd'], entry: ['#566b76', '#a6c0cb'], problem: ['#215f59', '#68cdbc'],
  method: ['#704aa1', '#c5a2f3'], claim: ['#965322', '#e4a26c'], gap: ['#a24455', '#f0a2b0'],
  disagreement: ['#a64f1e', '#ffad78'], community: ['#64528f', '#baa1ec'], domain: ['#5d6b32', '#bad47c'],
}
const graphStates = {
  supported:'引文支持', unreviewed:'待复核', contradicted:'引文相反', insufficient:'证据不足',
  candidate:'待核对', different_conditions:'实验条件不同', comparable_opposite:'可比且方向相反',
  insufficient_evidence:'证据不足', needs_review:'来源已变，需要复核',
}
const graphRelations = {
  has_entry:'包含证据', studies:'研究问题', uses:'采用方法', finding:'发现', supports:'支持', gap:'研究空白',
  identifies_gap:'研究空白', finds:'发现', reports:'发现', raises_gap:'研究空白', cites:'引用', co_cited:'共同被引',
  disagreement:'研究分歧', disagrees:'研究分歧', compares:'对照', belongs_to:'归属', groups:'包含子社区',
  member_of:'所在社区', subtopic_of:'上层概念', grounded_in:'来源',
}
const evidenceDirections = { positive:'正向', negative:'负向', neutral:'中性', unclear:'方向不明' }
const graphGoldenAngle = Math.PI * (3 - Math.sqrt(5))
const graphNumber = new Intl.NumberFormat('zh-CN')
const clampGraph = (value, min, max) => Math.max(min, Math.min(max, value))

function graphEdgeKey(edge) {
  return edge.id ?? JSON.stringify([edge.source, edge.target, edge.type ?? 'associated'])
}

function graphSelection(data, addition) {
  const nodes = new Map(data.nodes.map(node => [node.id, node]))
  const edges = new Map(data.edges.map(edge => [graphEdgeKey(edge), edge]))
  for (const node of addition.nodes) nodes.set(node.id, { ...nodes.get(node.id), ...node })
  for (const edge of addition.edges) edges.set(graphEdgeKey(edge), edge)
  return { ...data, ...addition, nodes: [...nodes.values()], edges: [...edges.values()] }
}

function graphSegmentDistance(x, y, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay
  const length = dx * dx + dy * dy
  const t = length === 0 ? 0 : clampGraph(((x - ax) * dx + (y - ay) * dy) / length, 0, 1)
  return Math.hypot(x - (ax + t * dx), y - (ay + t * dy))
}

function graphNeighbors(nodes, edges) {
  const neighbors = new Map(nodes.map(node => [node.id, new Set()]))
  for (const { source, target } of edges) {
    if (source === target || !neighbors.has(source) || !neighbors.has(target)) continue
    neighbors.get(source).add(target)
    neighbors.get(target).add(source)
  }
  return neighbors
}

function graphDistances(neighbors, from, hops) {
  const steps = new Map()
  if (!from) return steps
  steps.set(from, 0)
  for (const [id, distance] of steps) {
    if (distance >= hops) continue
    for (const next of neighbors.get(id) ?? []) {
      if (!steps.has(next)) steps.set(next, distance + 1)
    }
  }
  return steps
}

function graphBounds(points) {
  if (!points.length) return { left: -1, top: -1, width: 2, height: 2 }
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity
  for (const { x, y } of points) {
    left = Math.min(left, x - 18)
    top = Math.min(top, y - 18)
    right = Math.max(right, x + 18)
    bottom = Math.max(bottom, y + 18)
  }
  return { left, top, width: right - left, height: bottom - top }
}

// Seed clusters around actual source nodes, then relax springs and local repulsion.
// The grid avoids an all-pairs force pass when hundreds of findings are displayed.
export function layoutGraph(nodes, edges, previous) {
  if (!nodes.length) return { points: [], byId: new Map(), links: [], neighbors: new Map(), bounds: graphBounds([]) }
  const neighbors = graphNeighbors(nodes, edges)
  const tiers = nodes.filter(node => node.type === 'domain' || node.type === 'community')
  const roots = tiers.length ? tiers : nodes.filter(node => node.type === 'source')
  const anchor = new Map(roots.map(node => [node.id, node.id]))
  for (const [id, source] of anchor) {
    for (const next of neighbors.get(id) ?? []) {
      if (!anchor.has(next)) anchor.set(next, source)
    }
  }
  const groups = new Map(roots.map(node => [node.id, []]))
  for (const node of nodes) {
    const key = anchor.get(node.id) ?? ''
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(node)
  }
  const width = Math.ceil(Math.sqrt(groups.size))
  const spacing = Math.max(116, 53 + 19 * Math.sqrt(Math.max(1, ...[...groups.values()].map(items => items.length))))
  const points = []
  let group = 0
  for (const [source, items] of groups) {
    const x0 = (group % width - (width - 1) / 2) * spacing
    const y0 = (Math.floor(group / width) - (width - 1) / 2) * spacing
    group++
    let index = 0
    for (const node of items) {
      if (node.id === source) {
        points.push({ node, x: x0, y: y0, x0, y0 })
        continue
      }
      const position = ++index
      const angle = position * graphGoldenAngle
      const radius = 15 + Math.sqrt(position) * 10
      points.push({ node, x: x0 + Math.cos(angle) * radius, y: y0 + Math.sin(angle) * radius, x0, y0 })
    }
  }
  const byId = new Map(points.map(point => [point.node.id, point]))
  for (const [index, point] of points.entries()) {
    const old = previous?.get(point.node.id)
    if (old) {
      Object.assign(point, { x:old.x, y:old.y, x0:old.x, y0:old.y, fixed:true })
      continue
    }
    const parent = [...neighbors.get(point.node.id)].map(id => previous?.get(id)).find(Boolean)
    if (!parent) continue
    const angle = index * graphGoldenAngle
    Object.assign(point, { x:parent.x + Math.cos(angle) * 42, y:parent.y + Math.sin(angle) * 42, x0:parent.x, y0:parent.y })
  }
  const tracks = new Map()
  const links = edges.flatMap(edge => {
    const from = byId.get(edge.source), to = byId.get(edge.target)
    if (!from || !to || from === to) return []
    const link = { from, to, edge, key:graphEdgeKey(edge), lane:0 }
    const pair = JSON.stringify([edge.source, edge.target].sort())
    if (!tracks.has(pair)) tracks.set(pair, [])
    tracks.get(pair).push(link)
    return [link]
  })
  for (const track of tracks.values()) track.forEach((link, index) => {
    link.lane = (index - (track.length - 1) / 2) * (link.edge.source < link.edge.target ? 1 : -1)
  })
  const cellSize = 37
  for (let pass = 0; pass < 24; pass++) {
    const grid = new Map()
    for (const point of points) {
      point.cx = Math.floor(point.x / cellSize)
      point.cy = Math.floor(point.y / cellSize)
      const key = point.cx + ':' + point.cy
      if (!grid.has(key)) grid.set(key, [])
      grid.get(key).push(point)
      point.fx = (point.x0 - point.x) * .045
      point.fy = (point.y0 - point.y) * .045
    }
    for (const point of points) {
      for (let row = -1; row <= 1; row++) for (let col = -1; col <= 1; col++) {
        for (const other of grid.get((point.cx + col) + ':' + (point.cy + row)) ?? []) {
          if (point === other) continue
          const dx = point.x - other.x, dy = point.y - other.y
          const distance = Math.hypot(dx, dy)
          if (distance < .01 || distance >= cellSize) continue
          const push = (cellSize - distance) * .12 / distance
          point.fx += dx * push
          point.fy += dy * push
        }
      }
    }
    for (const { from, to } of links) {
      const dx = to.x - from.x, dy = to.y - from.y
      const distance = Math.hypot(dx, dy)
      if (distance < .01) continue
      const pull = clampGraph((distance - 43) * .034, -3, 3) / distance
      from.fx += dx * pull
      from.fy += dy * pull
      to.fx -= dx * pull
      to.fy -= dy * pull
    }
    for (const point of points) {
      if (point.fixed) continue
      point.x += clampGraph(point.fx, -9, 9)
      point.y += clampGraph(point.fy, -9, 9)
    }
  }
  return { points, byId, links, neighbors, bounds: graphBounds(points) }
}

export const graphStyles = `
.rw-network {display:grid;gap:14px}
.rw-network-tools {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.rw-network-mode {display:inline-flex;gap:4px}
.rw-network-tools form {display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-width:0}
.rw-network-tools input {min-width:0;width:min(100%, 14rem);padding:6px 9px;border:1px solid var(--rw-line);background:var(--rw-paper);border-radius:6px}
.rw-network-tools .rw-chip[aria-pressed=true] {background:var(--rw-accent);color:var(--rw-paper);border-color:var(--rw-accent)}
.rw-network-options > summary {width:max-content;cursor:pointer;color:var(--rw-muted)}
.rw-network-options[open] > .rw-network-tools {margin-top:8px}
.rw-network-main {display:grid;grid-template-columns:minmax(0,1fr) minmax(210px, 29%);gap:12px;align-items:start}
.rw-network-stage {position:relative;height:clamp(320px, 53vh, 530px);overflow:hidden;border:1px solid var(--rw-line);border-radius:10px;background:radial-gradient(circle,var(--rw-line) 1px,transparent 1.5px) 0 0/18px 18px,var(--rw-paper)}
.rw-network-canvas {display:block;width:100%;height:100%;cursor:grab;touch-action:none;outline-offset:-2px}
.rw-network-canvas:active {cursor:grabbing}
.rw-network-canvas[data-target] {cursor:pointer}
.rw-network-canvas:focus-visible {outline:2px solid var(--rw-accent)}
.rw-network-minimap {position:absolute;bottom:10px;right:10px;display:block;width:126px;height:84px;padding:0;background:var(--rw-paper);border:1px solid var(--rw-line);border-radius:6px;overflow:hidden}
.rw-network-minimap canvas {width:100%;height:100%;display:block}
.rw-network-nav {position:absolute;left:10px;bottom:10px;display:flex;align-items:center;gap:4px;background:var(--rw-paper);padding:4px;border:1px solid var(--rw-line);border-radius:7px;white-space:nowrap}
.rw-network-nav .rw-btn {padding:2px 7px;min-width:26px}
.rw-network-inspector {display:grid;gap:10px;padding:13px;min-width:0;max-height:clamp(320px,53vh,530px);overflow:auto;border:1px solid var(--rw-line);border-radius:10px;background:var(--rw-wash)}
.rw-network-inspector h3 {font-size:15px;line-height:1.35}
.rw-network-inspector blockquote {font-size:13px;line-height:1.55;border-inline-start:2px solid var(--rw-accent);padding-inline-start:9px;white-space:pre-wrap}
.rw-network-near,.rw-network-results,.rw-network-legend {display:flex;flex-wrap:wrap;gap:5px}
.rw-network-near .rw-chip,.rw-network-results .rw-chip {max-width:100%;text-align:left;white-space:normal;line-height:1.35;overflow-wrap:anywhere}
.rw-network-near .rw-chip {font-size:12px}
.rw-network-legend {gap:11px;color:var(--rw-muted);font-size:12px}
.rw-network-legend .rw-chip[aria-pressed=true] .rw-network-tag {color:inherit}
.rw-network-legend .rw-chip[aria-pressed=false] {opacity:.65}
.rw-network-tag {display:inline-flex;align-items:center;gap:5px;color:var(--rw-muted);font-size:12px}
.rw-network-dot {width:8px;height:8px;border-radius:50%;background:light-dark(var(--graph-light),var(--graph-dark));flex:none}
.rw-network-relations {display:grid;gap:5px}
.rw-network-relations .rw-btn {overflow-wrap:anywhere;text-align:left}
.rw-network-relations .rw-btn[aria-pressed=true] {border-color:var(--rw-accent);background:var(--rw-paper)}
.rw-graph-evidence {min-width:0;margin-block-start:4px;padding-block-start:10px;border-block-start:1px solid var(--rw-line)}
.rw-graph-evidence h4,.rw-graph-evidence p {margin:0 0 5px}
.rw-graph-evidence h4,.rw-network-inspector h3 {overflow-wrap:anywhere}
.rw-graph-evidence blockquote {margin:8px 0}
.rw-graph-local {container-type:inline-size;min-width:0;margin:0 0 16px;padding:12px;border:1px solid var(--rw-line);border-radius:9px}
.rw-graph-local summary {cursor:pointer;font-weight:600}
.rw-graph-local-inner {display:grid;gap:8px;margin-top:10px}
.rw-graph-local .rw-network-main {grid-template-columns:minmax(0,1fr) minmax(165px,35%)}
.rw-graph-local .rw-network-stage {height:284px}
.rw-graph-local .rw-network-inspector {max-height:284px}
.rw-network-table {overflow:auto;max-height:490px;border:1px solid var(--rw-line);border-radius:8px}
.rw-network-table table {width:100%;border-collapse:collapse;text-align:start;font-size:13px}
.rw-network-table th,.rw-network-table td {padding:7px;border-block-end:1px solid var(--rw-line)}
.rw-network-table th {position:sticky;top:0;background:var(--rw-wash)}
.rw-network-table tr[aria-selected=true] {background:var(--rw-tint)}
.rw-path-graph {display:flex;align-items:center;gap:0;overflow:auto;list-style:none;margin:0;padding:12px;background:var(--rw-wash);border:1px solid var(--rw-line);border-radius:9px}
.rw-path-graph li {display:flex;align-items:center;flex:none}
.rw-path-card {display:grid;gap:7px;min-height:83px;width:174px;padding:8px 11px;border:1px solid var(--rw-line);border-radius:8px;background:var(--rw-paper);text-align:left;overflow-wrap:anywhere;font:inherit;color:inherit}
.rw-path-card[aria-pressed=true] {border:2px solid var(--rw-accent);padding:7px 10px}
.rw-path-card b {display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-height:1.42}
.rw-path-connector {position:relative;width:68px;min-width:68px;text-align:center;color:var(--rw-muted);font-size:10px}
.rw-path-connector::after {content:'⟶';display:block;color:var(--rw-accent);font-size:20px}
@container (max-width: 740px) {
  .rw-network-main,.rw-graph-local .rw-network-main {grid-template-columns:minmax(0,1fr)}
  .rw-network-inspector,.rw-graph-local .rw-network-inspector {max-height:none}
}
@container (max-width: 420px) {
  .rw-network-stage {height:350px}
  .rw-network-minimap {width:90px;height:64px}
  .rw-network-tools form {width:100%}
  .rw-network-tools input {flex:1;width:0}
}
@container (max-width: 355px) {
  .rw-network-minimap {display:none}
  .rw-network-nav .rw-network-tag {display:none}
}
${graph3DStyles}
`

function graphFit(layout, width, height) {
  const box = layout.bounds
  const zoom = clampGraph(Math.min((width - 38) / box.width, (height - 36) / box.height), .08, 2.6)
  return { zoom, x: width / 2 - (box.left + box.width / 2) * zoom, y: height / 2 - (box.top + box.height / 2) * zoom }
}

export function createGraphViews(React) {
  const { createElement: h, useState, useEffect, useMemo, useRef } = React
  const Graph3D = createGraph3D(React)
  const btn = (label, onClick, attrs = {}) => h('button', { className: 'rw-btn', type: 'button', onClick, ...attrs }, label)
  const tag = node => {
    const [light, dark] = graphColors[node.type] ?? graphColors.entry
    return h('span', { className: 'rw-network-tag' }, h('i', { className: 'rw-network-dot', style: { '--graph-light': light, '--graph-dark': dark }, 'aria-hidden': true }), graphTypes[node.type] ?? node.type)
  }
  const caption = (node, byId) => node.type === 'entry' && node.source_id
    ? [byId.get('source:' + node.source_id)?.label, node.label].filter(Boolean).join(' · ')
    : node.label
  const nodeLabel = (id, byId) => byId.has(id) ? caption(byId.get(id), byId) : id
  const relationName = edge => graphRelations[edge.type] || '关联'
  const relationLabel = (edge, byId) =>
    [nodeLabel(edge.source, byId), relationName(edge), nodeLabel(edge.target, byId)].join(' · ')
  const pageError = error => error?.message || '请重新加载。'

  function GraphCanvas({ layout, chosen, choose, selectedEdge, chooseEdge, expand, focus, clear, hops }) {
    const canvasRef = useRef(), mapRef = useRef(), stageRef = useRef(), pointer = useRef(), nextFrame = useRef()
    const [size, setSize] = useState({ width: 1, height: 1 })
    const [camera, move] = useState({ x: 0, y: 0, zoom: 1 })
    const [hover, setHover] = useState(null)
    const fittedSize = useRef(null)
    const hoveredNode = hover?.kind === 'node' ? hover.id : null
    const hoveredEdge = hover?.kind === 'edge' ? hover.id : null
    const spotlight = hoveredNode ?? chosen
    const distances = useMemo(() => graphDistances(layout.neighbors, spotlight, hoveredNode ? 1 : hops), [layout, spotlight, hops, hoveredNode])
    const fit = () => move(graphFit(layout, size.width, size.height))
    const center = (at, zoom = camera.zoom) => move({ zoom, x: size.width / 2 - at.x * zoom, y: size.height / 2 - at.y * zoom })
    const importance = point => point.node.paper_count ?? layout.neighbors.get(point.node.id)?.size ?? 0
    const radiusFor = (point, active = false) => clampGraph(3.7 + Math.sqrt(importance(point)) * .92, 4, 13) + (active ? 2 : 0)
    function segment(link) {
      const { from, to, lane } = link
      const { zoom, x, y } = camera
      const dx = to.x - from.x, dy = to.y - from.y
      const length = Math.hypot(dx, dy) || 1
      const sx = -dy / length * lane * 9, sy = dx / length * lane * 9
      return [from.x * zoom + x + sx, from.y * zoom + y + sy, to.x * zoom + x + sx, to.y * zoom + y + sy]
    }
    useEffect(() => {
      const inner = stageRef.current
      if (!inner) return
      const observer = new ResizeObserver(([entry]) => {
        const { width, height } = entry.contentRect
        if (width > 1 && height > 1) setSize({ width, height })
      })
      observer.observe(inner)
      return () => observer.disconnect()
    }, [])
    useEffect(() => {
      if (size.width < 2 || size.height < 2 || !layout.points.length) return
      const previousSize = fittedSize.current
      fittedSize.current = size
      if (!previousSize) {
        fit()
      } else if (size.width !== previousSize.width || size.height !== previousSize.height) {
        move(old => ({ ...old, x:old.x + (size.width - previousSize.width) / 2,
          y:old.y + (size.height - previousSize.height) / 2 }))
      }
    }, [layout, size])
    useEffect(() => {
      const point = focus && layout.byId.get(focus.id)
      if (point && size.width > 1 && size.height > 1) center(point, Math.max(camera.zoom, .82))
    }, [focus, size.width > 1 && size.height > 1])
    const zoomAt = (factor, x = size.width / 2, y = size.height / 2) => move(old => {
      const zoom = clampGraph(old.zoom * factor, .08, 5)
      const scale = zoom / old.zoom
      return { zoom, x: x - (x - old.x) * scale, y: y - (y - old.y) * scale }
    })
    useEffect(() => {
      const el = canvasRef.current
      if (!el) return
      const wheel = event => {
        event.preventDefault()
        const box = el.getBoundingClientRect()
        zoomAt(Math.exp(clampGraph(-event.deltaY, -190, 190) * .0035), event.clientX - box.left, event.clientY - box.top)
      }
      el.addEventListener('wheel', wheel, { passive: false })
      return () => el.removeEventListener('wheel', wheel)
    }, [size])
    useEffect(() => {
      const stage = stageRef.current
      const draw = () => {
        const screen = canvasRef.current, overview = mapRef.current
        if (!screen || !overview || !stage) return
        const ratio = Math.min(2, globalThis.devicePixelRatio || 1)
        const skin = getComputedStyle(stage)
        const ink = skin.color || '#172b35'
        const bg = skin.backgroundColor || '#fff'
        const variant = skin.colorScheme.includes('dark') && !skin.colorScheme.includes('light') ||
          (skin.colorScheme !== 'light' && globalThis.matchMedia?.('(prefers-color-scheme: dark)').matches) ? 1 : 0
        const color = node => (graphColors[node.type] ?? graphColors.entry)[variant]
        const visible = (x, y) => x >= -160 && x <= size.width + 160 && y >= -25 && y <= size.height + 25
        const setup = (target, width, height) => {
          const pixelWidth = Math.max(1, Math.round(width * ratio)), pixelHeight = Math.max(1, Math.round(height * ratio))
          if (target.width !== pixelWidth) target.width = pixelWidth
          if (target.height !== pixelHeight) target.height = pixelHeight
          const ctx = target.getContext('2d')
          ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
          ctx.clearRect(0, 0, width, height)
          return ctx
        }
        const ctx = setup(screen, size.width, size.height)
        const { x, y, zoom } = camera
        for (const link of layout.links) {
          const { from, to, edge, key } = link
          const [ax, ay, bx, by] = segment(link)
          if (!visible(ax, ay) && !visible(bx, by)) continue
          const emphasis = key === selectedEdge || key === hoveredEdge
          const opposite = edge.status === 'comparable_opposite'
          const different = edge.status === 'different_conditions'
          ctx.strokeStyle = opposite ? (variant ? '#ff7e92' : '#ad1834') : different
            ? (variant ? '#f2ad5f' : '#915719') : ink
          ctx.lineWidth = emphasis ? 2.7 : opposite ? 1.55 : 1
          ctx.setLineDash(opposite ? [6, 4] : [])
          ctx.globalAlpha = emphasis ? 1 : !spotlight ? .37 : distances.has(from.node.id) && distances.has(to.node.id) ? .76 : .12
          ctx.beginPath()
          ctx.moveTo(ax, ay)
          ctx.lineTo(bx, by)
          ctx.stroke()
          if (edge.directed && (emphasis || zoom >= .78)) {
            const angle = Math.atan2(by - ay, bx - ax), radius = radiusFor(to) + 1
            const px = bx - Math.cos(angle) * radius, py = by - Math.sin(angle) * radius
            ctx.setLineDash([])
            ctx.beginPath()
            ctx.moveTo(px - Math.cos(angle - .55) * 7, py - Math.sin(angle - .55) * 7)
            ctx.lineTo(px, py)
            ctx.lineTo(px - Math.cos(angle + .55) * 7, py - Math.sin(angle + .55) * 7)
            ctx.stroke()
          }
        }
        ctx.setLineDash([])
        ctx.font = '12px ' + (skin.fontFamily || 'system-ui')
        const labels = []
        const activeLink = selectedEdge && layout.links.find(link => link.key === selectedEdge)
        for (const point of layout.points) {
          const { node } = point
          const px = point.x * zoom + x, py = point.y * zoom + y
          if (!visible(px, py)) continue
          const active = [chosen, hoveredNode].includes(node.id)
          const connectedToSelection = activeLink &&
            (activeLink.from.node.id === node.id || activeLink.to.node.id === node.id)
          const close = distances.has(node.id)
          const radius = radiusFor(point, active)
          ctx.globalAlpha = !spotlight || active || close || connectedToSelection ? 1 : .14
          ctx.fillStyle = color(node)
          ctx.beginPath()
          ctx.arc(px, py, radius, 0, 2 * Math.PI)
          ctx.fill()
          if (active) {
            ctx.strokeStyle = color(node)
            ctx.lineWidth = 1.5
            ctx.beginPath()
            ctx.arc(px, py, radius + 4, 0, 2 * Math.PI)
            ctx.stroke()
          }
          if (active || connectedToSelection || (!spotlight || close) && node.type !== 'entry') {
            labels.push({ point, x:px + radius + 5, y:py + 4, active:active || connectedToSelection,
              priority:node.type === 'domain' || node.type === 'community' ? 10 : 0 })
          }
        }
        const occupied = []
        const cap = zoom > 1.3 ? 85 : zoom > .64 ? 34 : 11
        labels.sort((a,b) => Number(!!b.active) - Number(!!a.active) ||
          b.priority - a.priority || importance(b.point) - importance(a.point))
        for (const label of labels.slice(0, cap)) {
          const headline = Array.from(label.point.node.label ?? '')
          const maxLength = label.active ? 54 : zoom > 1 ? 38 : 24
          const text = headline.length > maxLength ? headline.slice(0, maxLength - 1).join('') + '…' : headline.join('')
          const box = { x:label.x, top:label.y - 13, width:ctx.measureText(text).width, bottom:label.y + 3 }
          if (!label.active && occupied.some(b => b.x < box.x + box.width + 4 && box.x < b.x + b.width + 4 &&
            b.top < box.bottom && box.top < b.bottom)) continue
          occupied.push(box)
          ctx.globalAlpha = 1
          ctx.lineWidth = 3
          ctx.strokeStyle = bg
          ctx.strokeText(text, label.x, label.y)
          ctx.fillStyle = ink
          ctx.fillText(text, label.x, label.y)
        }
        if (!overview.clientWidth) return
        const mw = overview.clientWidth, mh = overview.clientHeight
        const mini = setup(overview, mw, mh)
        const scale = Math.min((mw - 10) / layout.bounds.width, (mh - 10) / layout.bounds.height)
        const mx = (mw - layout.bounds.width * scale) / 2 - layout.bounds.left * scale
        const my = (mh - layout.bounds.height * scale) / 2 - layout.bounds.top * scale
        for (const point of layout.points) {
          mini.fillStyle = color(point.node)
          mini.globalAlpha = point.node.id === chosen ? 1 : .52
          mini.fillRect(mx + point.x * scale - 1, my + point.y * scale - 1, 2, 2)
        }
        mini.globalAlpha = 1
        mini.strokeStyle = graphColors.problem[variant]
        mini.lineWidth = 1
        mini.strokeRect(mx - x * scale / zoom, my - y * scale / zoom, size.width * scale / zoom, size.height * scale / zoom)
      }
      nextFrame.current = requestAnimationFrame(draw)
      return () => cancelAnimationFrame(nextFrame.current)
    }, [layout, size, camera, distances, chosen, hoveredNode, hoveredEdge, selectedEdge, spotlight])
    const locate = event => {
      const box = event.currentTarget.getBoundingClientRect()
      const x = event.clientX - box.left, y = event.clientY - box.top
      let best = null, distance = Infinity
      for (const point of layout.points) {
        const delta = Math.hypot(x - (point.x * camera.zoom + camera.x), y - (point.y * camera.zoom + camera.y))
        if (delta <= radiusFor(point, chosen === point.node.id) + 4 && delta < distance) {
          distance = delta
          best = {kind:'node',id:point.node.id}
        }
      }
      if (best || !chooseEdge) return best
      distance = 6
      for (const link of layout.links) {
        const delta = graphSegmentDistance(x, y, ...segment(link))
        if (delta < distance) {
          distance = delta
          best = {kind:'edge',id:link.key}
        }
      }
      return best
    }
    return h('div', { className: 'rw-network-stage', ref: stageRef },
      h('canvas', {
        ref: canvasRef, className: 'rw-network-canvas', tabIndex: 0, role: 'img',
        'aria-label': '关系图画布。可点节点或连线，缩放、拖拽平移，也可用节点搜索定位。',
        'data-target': hover?.kind,
        onPointerDown: event => {
          if (event.button !== 0) return
          event.currentTarget.setPointerCapture(event.pointerId)
          pointer.current = { x: event.clientX, y: event.clientY, startX: event.clientX, startY: event.clientY }
        },
        onPointerMove: event => {
          const at = pointer.current
          if (!at) {
            const found = locate(event)
            return setHover(value => value?.id === found?.id && value?.kind === found?.kind ? value : found)
          }
          const x = event.clientX, y = event.clientY
          const dx = x - at.x, dy = y - at.y
          pointer.current = { ...at, x, y }
          if (dx || dy) move(old => ({ ...old, x: old.x + dx, y: old.y + dy }))
        },
        onPointerUp: event => {
          const at = pointer.current
          pointer.current = null
          if (at && Math.hypot(event.clientX - at.startX, event.clientY - at.startY) < 5) {
            const found = locate(event)
            if (found?.kind === 'node') choose(found.id)
            else if (found?.kind === 'edge') chooseEdge(found.id)
            else clear()
          }
        },
        onDoubleClick: event => {
          const found = locate(event)
          if (expand && found?.kind === 'node') expand(found.id)
        },
        onPointerCancel: () => { pointer.current = null },
        onPointerLeave: () => setHover(null),
        onKeyDown: event => {
          const direction = { ArrowLeft: [30, 0], ArrowRight: [-30, 0], ArrowUp: [0, 30], ArrowDown: [0, -30] }[event.key]
          if (direction) {
            event.preventDefault()
            move(old => ({ ...old, x: old.x + direction[0], y: old.y + direction[1] }))
          }
          if (event.key === '+' || event.key === '=') zoomAt(1.25)
          if (event.key === '-') zoomAt(.8)
          if (event.key === 'Home') { event.preventDefault(); fit() }
          if (event.key === 'Escape') clear()
        },
      }),
      h('div', { className: 'rw-network-nav', role: 'group', 'aria-label': '画布缩放与定位' },
        btn('−', () => zoomAt(.8), { 'aria-label': '缩小' }),
        btn('+', () => zoomAt(1.25), { 'aria-label': '放大' }),
        btn('适应画布', fit),
        h('span', { className: 'rw-network-tag' }, Math.round(camera.zoom * 100) + '%')),
      h('button', { type: 'button', className: 'rw-network-minimap', 'aria-label': '图谱小地图，点击居中',
        onClick: event => {
          const box = event.currentTarget.getBoundingClientRect()
          const scale = Math.min((box.width - 12) / layout.bounds.width, (box.height - 12) / layout.bounds.height)
          const mx = (box.width - layout.bounds.width * scale) / 2 - layout.bounds.left * scale
          const my = (box.height - layout.bounds.height * scale) / 2 - layout.bounds.top * scale
          const keyboard = event.detail === 0
          center(keyboard ? { x: layout.bounds.left + layout.bounds.width / 2, y: layout.bounds.top + layout.bounds.height / 2 } :
            { x: (event.clientX - box.left - mx) / scale, y: (event.clientY - box.top - my) / scale })
        } }, h('canvas', { ref: mapRef, 'aria-hidden': true })))
  }

  function useGraphRead(request, action, options) {
    const key = options ? JSON.stringify(options) : ''
    const [result, setResult] = useState(null)
    useEffect(() => {
      if (!request || !key) return
      const controller = new AbortController()
      request(action, JSON.parse(key), controller.signal).then(
        data => { if (!controller.signal.aborted) setResult({ key, data }) },
        error => { if (!controller.signal.aborted) setResult({ key, error }) })
      return () => controller.abort()
    }, [request, action, key])
    const current = result?.key === key ? result : null
    return { data:current?.data, error:current?.error, pending:!!request && !!key && !current }
  }

  function relationEvidence(item, dataMap) {
    return { ...item, title:item.title || dataMap.get('source:' + item.source_id)?.label }
  }

  function openGraphEvidence(navigate, open, item) {
    if (open) return open(item)
    return navigate({ screen:'passage', name:item.source_id, digest:item.digest,
      offset:Math.max(0, item.evidence_start - 80), label:item.title,
      hitStart:item.evidence_start, hitText:item.evidence })
  }

  function graphNodeRoute(node, dataMap) {
    if (!node) return null
    if (node.type === 'disagreement' && node.disagreement_id) {
      return { screen:'difference', name:node.disagreement_id, label:node.label }
    }
    if ((node.type === 'source' || node.type === 'entry') && node.source_id) {
      return { screen:'page', type:'source', name:node.source_id,
        label:node.type === 'source' ? node.label : dataMap.get('source:' + node.source_id)?.label }
    }
    if (['problem', 'method', 'gap', 'claim'].includes(node.type)) {
      return { screen:'page', type:node.type, name:node.label, label:node.label }
    }
    if (node.type === 'community' && node.label_type) {
      return { screen:'communities', type:node.label_type, name:node.label, label:node.label }
    }
    return null
  }

  function Relations({ layout, dataMap, selectedNode, selectedEdge, chooseEdge }) {
    const choices = selectedNode ? layout.links.filter(({edge}) =>
      edge.source === selectedNode || edge.target === selectedNode) : layout.links
    const [limit, setLimit] = useState(10)
    if (!choices.length) return null
    return h('div', { className:'rw-network-relations', 'aria-label':'关系边' },
      h('p', { className:'rw-meta' }, '关系边 · ' + graphNumber.format(choices.length)),
      choices.slice(0, limit).map(({edge, key}) => btn(relationLabel(edge, dataMap), () => chooseEdge(key),
        { key, 'data-graph-edge':key, 'aria-pressed':key === selectedEdge })),
      choices.length > limit && btn('显示更多关系', () => setLimit(limit + 10)))
  }

  function EdgeInspector({ edge, dataMap, request, openEvidence, openDifference, clear }) {
    const [offset, setOffset] = useState(0)
    const limit = 12
    const { data, error, pending } = useGraphRead(request, 'graph_edge_evidence',
      edge.id ? { edge_id:edge.id, limit, offset } : null)
    const legacy = [...new Set([...(edge.entryIds ?? []), edge.source, edge.target])]
      .map(id => dataMap.get(id)).filter(node => node?.type === 'entry' && node.evidence)
    const items = edge.id ? data?.items ?? [] : legacy.slice(offset, offset + limit)
    const total = data?.total ?? legacy.length
    const next = edge.id ? data?.next_offset : offset + limit < total ? offset + limit : null
    const latest = data?.edge ?? edge
    const status = graphStates[latest.status]
    return h('aside', { className:'rw-network-inspector', 'aria-label':'关系证据' },
      h('h3', null, relationLabel(edge, dataMap)),
      latest.title && h('p', null, latest.title),
      status && h('p', { className:'rw-meta' }, status),
      latest.disagreement_id && openDifference && btn('查看分歧记录',
        () => openDifference({ screen:'difference', name:latest.disagreement_id, label:latest.title })),
      btn('返回节点详情', clear),
      pending && h('p', { className:'rw-meta', role:'status' }, '正在加载关系证据…'),
      error && h('p', { className:'rw-meta', role:'alert' }, pageError(error)),
      data?.unavailable && h('p', { className:'rw-meta' }, '此关系已更新，请返回图谱重新选择。'),
      !pending && !error && !data?.unavailable && h('p', { className:'rw-meta' }, total
        ? '共 ' + graphNumber.format(total) + ' 条证据' : '此关系没有附带原文摘录。'),
      items.map((item, index) => {
        const evidence = relationEvidence(item, dataMap)
        const state = evidence.evidence_state ?? (edge.id ? 'unavailable' : 'current')
        const canOpen = ['current', 'archived'].includes(state) && evidence.source_id && evidence.digest && evidence.evidence &&
          Number.isInteger(evidence.evidence_start) && evidence.evidence_start >= 0
        return h('article', { className:'rw-graph-evidence', key:offset + index },
          h('h4', null, evidence.title || '来源'),
          evidence.cited_title && h('p', { className:'rw-meta' }, '参考文献 · ' + evidence.cited_title),
          evidenceDirections[evidence.direction] && h('p', { className:'rw-meta' }, evidenceDirections[evidence.direction]),
          evidence.evidence_page != null && h('p', { className:'rw-meta' }, 'PDF 第 ' + evidence.evidence_page + ' 页' +
            (evidence.evidence_page_verified === false ? '（待核）' : '')),
          state === 'archived' && h('p', { className:'rw-meta' }, '证据来自历史版本'),
          state === 'stale' && h('p', { className:'rw-meta' }, '来源已更新，尚未核对原文'),
          state === 'unavailable' && h('p', { className:'rw-meta' }, '当前无法定位原文'),
          evidence.evidence && h('blockquote', null, evidence.evidence),
          evidence.evidence_truncated && h('p', { className:'rw-meta' }, '摘录已节选'),
          canOpen && btn('查看这段原文', () => openEvidence(evidence)))
      }),
      (offset > 0 || next != null) && h('div', { className:'rw-network-tools' },
        offset > 0 && btn('上一页证据', () => setOffset(Math.max(0, offset - limit)), { disabled:pending }),
        next != null && btn('下一页证据', () => setOffset(next), { disabled:pending })))
  }

  function Inspector({ selected, dataMap, layout, fullLayout, pick, openNode, openEvidence, traceEvidence, expansion, hops, children }) {
    if (!selected) return h('aside', { className: 'rw-network-inspector', 'aria-label': '图谱详情' },
      h('p', { className: 'rw-meta' }, '选中节点查看关联，点击连线查看原文证据。'), children)
    const local = graphDistances(layout.neighbors, selected.id, hops)
    const detailed = graphDistances(fullLayout.neighbors, selected.id, 2)
    const entries = new Set([...detailed].filter(([id]) => dataMap.get(id)?.type === 'entry').map(([id]) => id))
    for (const { edge } of layout.links) {
      if (edge.source === selected.id || edge.target === selected.id) {
        for (const id of edge.entryIds ?? []) entries.add(id)
      }
    }
    entries.delete(selected.id)
    const adjacent = [...local].filter(([id]) => id !== selected.id)
    const nodeRoute = graphNodeRoute(selected, dataMap)
    return h('aside', { className: 'rw-network-inspector', 'aria-label': '图谱详情', 'aria-live': 'polite' },
      tag(selected), h('h3', null, caption(selected, dataMap)),
      (nodeRoute || expansion || traceEvidence) && h('div', { className: 'rw-network-tools' },
        nodeRoute && btn(selected.type === 'entry' ? '查看来源' : '打开详情', () => openNode(nodeRoute)),
        expansion, traceEvidence && btn('查看关联证据', () => traceEvidence(selected))),
      graphStates[selected.effective_status || selected.review_status] && h('p', { className: 'rw-meta' }, graphStates[selected.effective_status || selected.review_status]),
      selected.pending_update && h('p', { className: 'rw-meta' }, '当前显示已发布版本。'),
      selected.entry_count != null && h('p', { className: 'rw-meta' }, graphNumber.format(selected.entry_count) + ' 条证据'),
      selected.evidence_page != null && h('p', { className: 'rw-meta' }, 'PDF 第 ' + selected.evidence_page + ' 页' + (selected.evidence_page_verified === false ? '（待核）' : '')),
      (selected.reason || selected.condition) && h('p', null, selected.reason || selected.condition),
      selected.evidence && h('blockquote', null, selected.evidence),
      selected.type === 'entry' && selected.digest && Number.isInteger(selected.evidence_start) &&
        btn('定位原文', () => openEvidence(relationEvidence(selected, dataMap))),
      selected.paper_count != null && h('p', { className:'rw-meta' }, graphNumber.format(selected.paper_count) + ' 份关联来源'),
      adjacent.length > 0 && h('div', null, h('p', { className: 'rw-meta' }, '关联节点 ' + adjacent.length),
        h('div', { className: 'rw-network-near' }, adjacent.slice(0, 16).map(([id, distance]) =>
          btn(caption(dataMap.get(id), dataMap), () => pick(id), { key: id, className: 'rw-chip', title: distance + ' 跳' })))),
      entries.size > 0 && h('div', null, h('p', { className: 'rw-meta' }, '关联证据 ' + entries.size),
        h('div', { className: 'rw-network-near' }, [...entries].slice(0, 12).map(id =>
          btn(caption(dataMap.get(id), dataMap), () => pick(id, true), { key: id, className: 'rw-chip' })))),
      children)
  }

  function useGraphAppend(request) {
    const controller = useRef(null)
    const [pages, setPages] = useState(new Map())
    const [status, setStatus] = useState(null)
    useEffect(() => () => controller.current?.abort(), [request])
    const load = (key, action, args) => {
      if (!request || controller.current) return
      const current = new AbortController()
      controller.current = current
      setStatus({ key, pending:true })
      request(action, args, current.signal).then(data => {
        if (!current.signal.aborted) {
          setPages(old => new Map(old).set(key, graphSelection(old.get(key) ?? { nodes:[], edges:[] }, data)))
          setStatus(null)
        }
      }, error => {
        if (!current.signal.aborted) setStatus({ key, error })
      }).finally(() => {
        if (controller.current === current) controller.current = null
      })
    }
    return { pages, status, load }
  }

  function useGrowingLayout(shown) {
    const last = useRef()
    const layout = useMemo(() => layoutGraph(shown.nodes, shown.edges, last.current), [shown])
    useEffect(() => { last.current = layout.byId }, [layout])
    return layout
  }

  function GraphTable({ nodes, byId, chosen, pick }) {
    return h('div', { className:'rw-network-table' },
      h('table', { 'aria-label':'图中的节点' },
        h('thead', null, h('tr', null, ['节点', '类型', '关联来源'].map(value => h('th', { key:value, scope:'col' }, value)))),
        h('tbody', null, nodes.map(node =>
          h('tr', { key:node.id, 'aria-selected':node.id === chosen },
            h('td', null, btn(caption(node, byId), () => pick(node.id))), h('td', null, tag(node)),
            h('td', null, node.paper_count == null ? '—' : graphNumber.format(node.paper_count)))))))
  }

  function LocalNeighborhood({ anchor, hops, request, navigate, open }) {
    const [chosen, choose] = useState(null)
    const [selectedEdge, chooseEdge] = useState(null)
    const [focus, focusOn] = useState(null)
    const options = anchor.type === 'source' ? { node_id:'source:' + anchor.sourceId } :
      { node_type:anchor.type, name:anchor.label }
    const { data, error, pending } = useGraphRead(request, 'graph_neighbors', { ...options, depth:hops, limit:30 })
    const { pages, status, load } = useGraphAppend(request)
    const added = pages.get('local')
    const shown = useMemo(() => added && data ? graphSelection(data, added) : data ?? { nodes:[], edges:[] }, [data, added])
    const layout = useGrowingLayout(shown)
    const byId = useMemo(() => new Map(shown.nodes.map(node => [node.id, node])), [shown])
    const edge = layout.links.find(link => link.key === selectedEdge)?.edge
    const openEvidence = item => openGraphEvidence(navigate, open, item)
    const chooseNode = id => { choose(id); chooseEdge(null) }
    const pick = id => { chooseNode(id); focusOn({ id }) }
    const clear = () => { choose(null); chooseEdge(null) }
    if (pending) return h('p', { className:'rw-meta', role:'status' }, '正在加载局部关系…')
    if (error) return h('p', { className:'rw-meta', role:'alert' }, pageError(error))
    if (!shown.edges.length) return h('p', { className:'rw-meta' }, '当前没有可显示的邻接关系。')
    const next = (added ?? data).next_offset
    return h(React.Fragment, null,
      h('p', { className:'rw-meta' }, graphNumber.format(data.total_neighbors ?? shown.nodes.length - 1) + ' 个相邻节点' +
        (next == null ? '' : ' · 已加载 ' + graphNumber.format(shown.nodes.length - 1) + ' 个')),
      h('div', { className:'rw-network-main' },
        h(GraphCanvas, { layout, chosen:chosen ?? data.root_id, choose:chooseNode, selectedEdge, chooseEdge, focus, clear, hops,
          expand:id => { const route = graphNodeRoute(byId.get(id), byId); if (route) navigate(route) } }),
        edge ? h(EdgeInspector, { key:selectedEdge, edge, dataMap:byId, request, openEvidence, openDifference:navigate,
          clear:() => chooseEdge(null) }) :
          h(Inspector, { selected:byId.get(chosen), dataMap:byId, layout, fullLayout:layout, pick, openNode:navigate, openEvidence, hops },
            h(Relations, { key:chosen, layout, dataMap:byId, selectedNode:chosen, selectedEdge, chooseEdge }))),
      status?.error && h('p', { className:'rw-meta', role:'alert' }, pageError(status.error)),
      next != null && btn(status?.pending ? '正在加载…' : '加载更多邻居',
        () => load('local', 'graph_neighbors', { ...options, depth:hops, limit:30, offset:next }), { disabled:status?.pending }))
  }

  function LocalGraph({ anchor, request, navigate, open }) {
    const [hops, setHops] = useState(1)
    return h('div', { className:'rw-graph-local-inner', 'aria-label':'局部关系图' },
      h('div', { className:'rw-network-tools', role:'group', 'aria-label':'局部关系范围' },
        btn('一跳', () => setHops(1), { 'aria-pressed':hops === 1, className:'rw-chip' }),
        btn('两跳', () => setHops(2), { 'aria-pressed':hops === 2, className:'rw-chip' })),
      h(LocalNeighborhood, { key:JSON.stringify([anchor.type, anchor.sourceId, anchor.label, hops]), anchor, hops, request, navigate, open }))
  }

  function Graph({ data, navigate, route, open, request, formEvents }) {
    const [find, setFind] = useState(''), [filter, setFilter] = useState(route?.query ?? '')
    const [compact, setCompact] = useState(true), [chosen, choose] = useState(null)
    const [focus, focusOn] = useState(null), [hops, setHops] = useState(1)
    const [selectedEdge, chooseEdge] = useState(null)
    const [hidden, setHidden] = useState(new Set())
    const [table, setTable] = useState(false)
    const [renderer, setRenderer] = useState('2d')
    const [unavailable3D, setUnavailable3D] = useState(null)
    const { pages, status, load } = useGraphAppend(request)
    const overview = data.overview === true
    const hierarchy = data.hierarchical === true
    const canSwitchRenderer = overview && hierarchy
    const Canvas = canSwitchRenderer && renderer === '3d' ? Graph3D : GraphCanvas
    const showRenderer = value => {
      if (value === '3d') setUnavailable3D(null)
      setRenderer(value)
      setTable(false)
    }
    const fallbackRenderer = (reason = 'webgl') => {
      setUnavailable3D(reason)
      setRenderer('2d')
    }
    const full = useMemo(() => [...pages.values()].reduce(graphSelection, data), [data, pages])
    const fullModel = useMemo(() => ({
      neighbors: graphNeighbors(full.nodes, full.edges),
      byId: new Map(full.nodes.map(node => [node.id, node])),
    }), [full])
    const projection = useMemo(() => !overview && compact ? graphSelection(compactGraph(data),
      [...pages.values()].reduce(graphSelection, { nodes:[], edges:[] })) : full, [data, full, pages, compact, overview])
    const types = [...new Set(projection.nodes.map(node => node.type))]
    const shown = useMemo(() => {
      if (!hidden.size) return projection
      const nodes = projection.nodes.filter(node => !hidden.has(node.type))
      const ids = new Set(nodes.map(node => node.id))
      return { nodes, edges:projection.edges.filter(edge => ids.has(edge.source) && ids.has(edge.target)) }
    }, [projection, hidden])
    const layout = useGrowingLayout(shown)
    const count = full.nodes.filter(node => node.type === 'entry').length
    const chooseNode = id => { choose(id); chooseEdge(null) }
    const active = layout.byId.get(chosen)?.node
    const edge = layout.links.find(link => link.key === selectedEdge)?.edge
    const pick = (id, detailOnly = false) => {
      const type = fullModel.byId.get(id)?.type
      if (detailOnly) setCompact(false)
      if (hidden.has(type)) setHidden(new Set([...hidden].filter(value => value !== type)))
      chooseNode(id)
      focusOn({ id })
    }
    const openEvidence = item => openGraphEvidence(navigate, open, item)
    const expand = id => {
      const node = fullModel.byId.get(id)
      const key = JSON.stringify([id, hops])
      const page = pages.get(key)
      if (!hierarchy || node?.expandable === false || (page && page.next_offset == null)) return
      load(key, 'graph_neighbors', { node_id:id, depth:hops, limit:24, offset:page?.next_offset ?? 0 })
    }
    const activePage = pages.get(JSON.stringify([chosen, hops]))
    const expansion = hierarchy && active && active.expandable !== false && (!activePage || activePage.next_offset != null) &&
      btn(status?.pending ? '正在加载…' : activePage ? '加载更多邻居' : active.type === 'domain' ? '展开子社区' : '展开相邻关系',
        () => expand(active.id), { disabled:status?.pending })
    const hierarchyNext = (pages.get('hierarchy') ?? data).next_offset
    const locate = find.trim().toLocaleLowerCase()
    const matches = locate ? full.nodes.filter(node => caption(node, fullModel.byId)?.toLocaleLowerCase().includes(locate)).slice(0, 8) : []
    const searchNode = node => pick(node.id, !projection.nodes.some(item => item.id === node.id))
    const trace = filter.trim() || (active && (active.type === 'entry' ? fullModel.byId.get('source:' + active.source_id)?.label : active.label)) || ''
    const submit = (event, action) => { event.preventDefault(); action() }
    const mode = value => { setCompact(value); if (value && !['source', 'problem', 'method'].includes(active?.type)) chooseNode(null) }
    const queryGraph = query => navigate({ screen: 'graph', query, mode: 'evidence' })
    return h('section', { className: 'rw-network', 'aria-label': '探索图谱' },
      h('div', { className: 'rw-network-tools' },
        !overview && btn('全库概览', () => navigate({ screen: 'graph', mode: 'overview' }), { className: 'rw-chip' }),
        h('form', { ...formEvents(event => submit(event, () => { if (matches.length) searchNode(matches[0]) })) },
          h('input', { value: find, onChange: event => setFind(event.target.value), 'aria-label': '搜索图中节点', placeholder: '图内找节点' }),
          h('button', { className: 'rw-btn', type: 'submit', disabled: !matches.length }, '定位')),
        canSwitchRenderer && h('div', { className: 'rw-network-mode', role: 'group', 'aria-label': '全库概览图模式' },
          btn('2D', () => showRenderer('2d'), { 'aria-pressed': !table && renderer === '2d', className: 'rw-chip' }),
          btn('3D', () => showRenderer('3d'), { 'aria-pressed': !table && renderer === '3d', className: 'rw-chip', disabled: unavailable3D === 'webgl' })),
        active && !edge && h('div', { className: 'rw-network-mode', role: 'group', 'aria-label': '邻域范围' },
          btn('一跳', () => setHops(1), { 'aria-pressed': hops === 1, className: 'rw-chip' }),
          btn('两跳', () => setHops(2), { 'aria-pressed': hops === 2, className: 'rw-chip' }))),
      h('details', { className: 'rw-network-options' },
        h('summary', null, '更多图谱选项'),
        h('div', { className: 'rw-network-tools' },
          h('form', { ...formEvents(event => submit(event, () => queryGraph(filter.trim()))) },
            h('input', { value: filter, onChange: event => setFilter(event.target.value), 'aria-label': '搜索全库关系', placeholder:'搜索全库关系' }),
            h('button', { className: 'rw-btn', type: 'submit' }, '筛选关系图')),
          btn('证据路径图', () => navigate({ screen: 'paths', query: trace }), { disabled: !trace, title: trace || '先输入概念或选择节点' }),
          ...['problem', 'method'].map(type => btn(graphTypes[type] + '社区', () => navigate({ screen: 'communities', type }), { key: type, className: 'rw-chip' })),
          overview ? btn('证据详情图', () => queryGraph(trace), { className: 'rw-chip' }) :
            h(React.Fragment, null,
              btn('核心关系', () => mode(true), { 'aria-pressed': compact, className: 'rw-chip' }),
              btn('完整证据图', () => mode(false), { 'aria-pressed': !compact, className: 'rw-chip' })),
          btn(table ? '画布视图' : '表格视图', () => setTable(!table), { className:'rw-chip' })),
        types.length > 0 && h('div', { className:'rw-network-tools rw-network-legend', role:'group', 'aria-label':'按节点类型筛选' },
          types.map(type => btn(tag({ type }), () => setHidden(old => {
            const next = new Set(old)
            if (next.has(type)) next.delete(type)
            else next.add(type)
            return next
          }), { key:type, 'aria-pressed':!hidden.has(type), className:'rw-chip' })))),
      canSwitchRenderer && unavailable3D && h('p', { className: 'rw-meta', role: 'status' }, unavailable3D === 'large'
        ? '当前可见节点或关系边超出 3D 显示上限，已切换到 2D。筛选节点后可再试。'
        : '当前环境无法使用 3D 图，已切换到 2D。'),
      locate && h('div', { className: 'rw-network-results', 'aria-label': '图内节点搜索结果' }, matches.length
        ? matches.map(node => btn(caption(node, fullModel.byId), () => searchNode(node), { key: node.id, className: 'rw-chip' }))
        : h('p', { className: 'rw-meta' }, '当前图中没有匹配节点。可在更多图谱选项中搜索全库关系。')),
      shown.nodes.length ?
        h('div', { className: 'rw-network-main' },
          table ? h(GraphTable, { nodes:shown.nodes, byId:fullModel.byId, chosen, pick }) :
            h(Canvas, { layout, chosen, choose:chooseNode, selectedEdge, chooseEdge, expand:hierarchy ? expand : null,
              focus, clear:() => chooseNode(null), hops, colors:graphColors, onUnavailable:fallbackRenderer,
              describeEdge: relation => relationLabel(relation, fullModel.byId) }),
          edge ? h(EdgeInspector, { key:selectedEdge, edge, dataMap:fullModel.byId, request, openEvidence, openDifference:navigate,
            clear:() => chooseEdge(null) }) :
            h(Inspector, { selected:active, dataMap:fullModel.byId, layout, fullLayout:fullModel, pick, openNode:navigate, openEvidence,
              expansion, hops, traceEvidence:overview && active && !['community', 'domain'].includes(active.type) ? node => queryGraph(node.label) : null },
              h(Relations, { key:active?.id, layout, dataMap:fullModel.byId, selectedNode:active?.id, selectedEdge, chooseEdge })))
        : h('p', { className:'rw-meta' }, hidden.size ? '在更多图谱选项中打开节点类型即可恢复显示。' : '没有匹配的关系。'),
      overview && hierarchyNext != null && btn(status?.pending ? '正在加载…' : '加载更多社区',
        () => load('hierarchy', 'graph_hierarchy', { limit:60, offset:hierarchyNext }), { disabled:status?.pending }),
      status?.error && h('p', { className:'rw-meta', role:'alert' }, pageError(status.error)),
      h('p', { className:'rw-meta' }, graphNumber.format(shown.nodes.length) + ' 个可见节点 · ' + (overview
        ? '库内 ' + graphNumber.format(data.total_sources ?? data.source_count ?? 0) + ' 份来源 · 可逐层展开'
        : graphNumber.format(count) + ' 条证据' + (data.truncated ? ' · 当前结果为节选' : ''))))
  }

  const linkNames = {
    has_entry: '包含证据', studies: '研究问题', uses: '使用方法', member_of: '所在社区',
    subtopic_of: '上层概念', cites: '引用', co_cited: '共同被引', compares: '对照', grounded_in: '来源',
  }

  function Paths({ data, open, navigate, route }) {
    const [selected, setSelected] = useState(0), [focus, setFocus] = useState(null)
    const entry = data.entries[selected] ?? data.entries[0]
    const nodes = useMemo(() => new Map(data.nodes.map(node => [node.id, node])), [data])
    if (!entry) return h('p', { className: 'rw-meta' }, '没有找到能回到原文的路径。')
    const source = 'source:' + entry.source_id
    const ending = entry.path.at(-1)
    const attached = nodes.has(source) && !entry.path.includes(source) &&
      data.edges.some(edge => (edge.source === source && edge.target === ending) || (edge.target === source && edge.source === ending))
    const path = attached ? [...entry.path, source] : entry.path
    const focused = nodes.get(focus && path.includes(focus) ? focus : ending)
    const transition = (a, b) => data.edges.find(edge => (edge.source === a && edge.target === b) || (edge.target === a && edge.source === b))
    return h('section', { className: 'rw-network', 'aria-label': '证据路径图' },
      h('div', { className: 'rw-network-tools' },
        navigate && btn('返回探索图谱', () => navigate({ screen: 'graph', query: route?.query ?? '' })),
        ...data.entries.map((item, i) => btn('路径 ' + (i + 1), () => { setSelected(i); setFocus(null) },
          { key: item.source_id + '/' + item.ordinal, className: 'rw-chip', 'aria-pressed': i === selected }))),
      h('ol', { className: 'rw-path-graph', 'aria-label': '按实际关联展开的证据路径' }, path.map((id, i) => {
        const node = nodes.get(id) ?? { type: '', label: id }
        const link = i && transition(path[i - 1], id)
        return h('li', { key: id }, i > 0 && h('span', { className: 'rw-path-connector' }, linkNames[link?.type] || link?.type || '关联'),
          h('button', { type: 'button', className: 'rw-path-card', title: node.label, 'aria-pressed': focused?.id === id, onClick: () => setFocus(id) },
            tag(node), h('b', null, node.label)))
      })),
      h('div', { className: 'rw-network-inspector' },
        focused && h('h3', null, focused.label),
        entry.evidence_page != null && h('p', { className: 'rw-meta' }, 'PDF 第 ' + entry.evidence_page + ' 页'),
        h('blockquote', null, entry.evidence),
        h('div', { className: 'rw-network-tools' }, btn('查看原文', () => open(entry)))))
  }

  return { Graph, Paths, LocalGraph }
}
