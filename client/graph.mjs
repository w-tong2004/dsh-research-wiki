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
const graphGoldenAngle = Math.PI * (3 - Math.sqrt(5))
const graphNumber = new Intl.NumberFormat('zh-CN')
const clampGraph = (value, min, max) => Math.max(min, Math.min(max, value))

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
export function layoutGraph(nodes, edges) {
  const neighbors = graphNeighbors(nodes, edges)
  const roots = nodes.filter(node => node.type === 'source')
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
  const links = edges.flatMap(edge => {
    const from = byId.get(edge.source), to = byId.get(edge.target)
    return from && to && from !== to ? [{ from, to, edge }] : []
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
      point.x += clampGraph(point.fx, -9, 9)
      point.y += clampGraph(point.fy, -9, 9)
    }
  }
  return { points, byId, links, neighbors, bounds: graphBounds(points) }
}

export const graphStyles = `
.rw-network {display:grid;gap:14px}
.rw-network-tools {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.rw-network-tools form {display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-width:0}
.rw-network-tools input {min-width:0;width:min(100%, 14rem);padding:6px 9px;border:1px solid var(--rw-line);background:var(--rw-paper);border-radius:6px}
.rw-network-tools .rw-chip[aria-pressed=true] {background:var(--rw-accent);color:var(--rw-paper);border-color:var(--rw-accent)}
.rw-network-main {display:grid;grid-template-columns:minmax(0,1fr) minmax(210px, 29%);gap:12px;align-items:start}
.rw-network-stage {position:relative;height:clamp(320px, 53vh, 530px);overflow:hidden;border:1px solid var(--rw-line);border-radius:10px;background:radial-gradient(circle,var(--rw-line) 1px,transparent 1.5px) 0 0/18px 18px,var(--rw-paper)}
.rw-network-canvas {display:block;width:100%;height:100%;cursor:grab;touch-action:none;outline-offset:-2px}
.rw-network-canvas:active {cursor:grabbing}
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
.rw-network-tag {display:inline-flex;align-items:center;gap:5px;color:var(--rw-muted);font-size:12px}
.rw-network-dot {width:8px;height:8px;border-radius:50%;background:light-dark(var(--graph-light),var(--graph-dark));flex:none}
.rw-path-graph {display:flex;align-items:center;gap:0;overflow:auto;list-style:none;margin:0;padding:12px;background:var(--rw-wash);border:1px solid var(--rw-line);border-radius:9px}
.rw-path-graph li {display:flex;align-items:center;flex:none}
.rw-path-card {display:grid;gap:7px;min-height:83px;width:174px;padding:8px 11px;border:1px solid var(--rw-line);border-radius:8px;background:var(--rw-paper);text-align:left;overflow-wrap:anywhere;font:inherit;color:inherit}
.rw-path-card[aria-pressed=true] {border:2px solid var(--rw-accent);padding:7px 10px}
.rw-path-card b {display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-height:1.42}
.rw-path-connector {position:relative;width:68px;min-width:68px;text-align:center;color:var(--rw-muted);font-size:10px}
.rw-path-connector::after {content:'⟶';display:block;color:var(--rw-accent);font-size:20px}
@container (max-width: 740px) {
  .rw-network-main {grid-template-columns:minmax(0,1fr)}
  .rw-network-inspector {max-height:none}
}
@container (max-width: 420px) {
  .rw-network-stage {height:350px}
  .rw-network-minimap {width:90px;height:64px}
  .rw-network-tools form {width:100%}
  .rw-network-tools input {flex:1;width:0}
}
`

function graphFit(layout, width, height) {
  const box = layout.bounds
  const zoom = clampGraph(Math.min((width - 38) / box.width, (height - 36) / box.height), .08, 2.6)
  return { zoom, x: width / 2 - (box.left + box.width / 2) * zoom, y: height / 2 - (box.top + box.height / 2) * zoom }
}

export function createGraphViews(React) {
  const { createElement: h, useState, useEffect, useMemo, useRef } = React
  const btn = (label, onClick, attrs = {}) => h('button', { className: 'rw-btn', type: 'button', onClick, ...attrs }, label)
  const tag = node => {
    const [light, dark] = graphColors[node.type] ?? graphColors.entry
    return h('span', { className: 'rw-network-tag' }, h('i', { className: 'rw-network-dot', style: { '--graph-light': light, '--graph-dark': dark }, 'aria-hidden': true }), graphTypes[node.type] ?? node.type)
  }
  const caption = (node, byId) => node.type === 'entry' && node.source_id
    ? [byId.get('source:' + node.source_id)?.label, node.label].filter(Boolean).join(' · ')
    : node.label

  function GraphCanvas({ layout, chosen, choose, focus, clear, hops }) {
    const canvasRef = useRef(), mapRef = useRef(), stageRef = useRef(), pointer = useRef(), nextFrame = useRef()
    const [size, setSize] = useState({ width: 1, height: 1 })
    const [camera, move] = useState({ x: 0, y: 0, zoom: 1 })
    const [hover, setHover] = useState(null)
    const distances = useMemo(() => graphDistances(layout.neighbors, chosen, hops), [layout, chosen, hops])
    const fit = () => move(graphFit(layout, size.width, size.height))
    const center = (at, zoom = camera.zoom) => move({ zoom, x: size.width / 2 - at.x * zoom, y: size.height / 2 - at.y * zoom })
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
      fit()
    }, [layout, size])
    useEffect(() => {
      const point = focus && layout.byId.get(focus.id)
      if (point) center(point, Math.max(camera.zoom, .82))
    }, [focus])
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
        ctx.strokeStyle = ink
        ctx.lineWidth = 1
        for (const { from, to } of layout.links) {
          const ax = from.x * zoom + x, ay = from.y * zoom + y
          const bx = to.x * zoom + x, by = to.y * zoom + y
          if (!visible(ax, ay) && !visible(bx, by)) continue
          ctx.globalAlpha = !chosen ? .24 : distances.has(from.node.id) && distances.has(to.node.id) ? .62 : .075
          ctx.beginPath()
          ctx.moveTo(ax, ay)
          ctx.lineTo(bx, by)
          ctx.stroke()
        }
        ctx.font = '12px ' + (skin.fontFamily || 'system-ui')
        for (const point of layout.points) {
          const { node } = point
          const px = point.x * zoom + x, py = point.y * zoom + y
          if (!visible(px, py)) continue
          const active = [chosen, hover].includes(node.id)
          const close = distances.has(node.id)
          const radius = active ? 8 : node.type === 'source' ? 6 : close ? 5 : 4
          ctx.globalAlpha = !chosen || active || close ? 1 : .24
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
          if (active || (zoom > .74 && (!chosen || close) && node.type !== 'entry' && (node.type === 'source' || zoom > 1.3))) {
            const visibleLabel = Array.from(node.label ?? '')
            const text = visibleLabel.length > 29 ? visibleLabel.slice(0, 28).join('') + '…' : node.label
            ctx.lineWidth = 3
            ctx.strokeStyle = bg
            ctx.strokeText(text ?? '', px + radius + 5, py + 4)
            ctx.fillStyle = ink
            ctx.fillText(text ?? '', px + radius + 5, py + 4)
          }
        }
        const mw = overview.clientWidth || 126, mh = overview.clientHeight || 84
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
    }, [layout, size, camera, distances, chosen, hover])
    const locate = event => {
      const box = event.currentTarget.getBoundingClientRect()
      const x = event.clientX - box.left, y = event.clientY - box.top
      let best = null, distance = 13
      for (const point of layout.points) {
        const delta = Math.hypot(x - (point.x * camera.zoom + camera.x), y - (point.y * camera.zoom + camera.y))
        if (delta < distance) {
          distance = delta
          best = point.node.id
        }
      }
      return best
    }
    return h('div', { className: 'rw-network-stage', ref: stageRef },
      h('canvas', {
        ref: canvasRef, className: 'rw-network-canvas', tabIndex: 0, role: 'img',
        'aria-label': '关系图画布。可缩放、拖拽平移，也可用节点搜索定位。',
        onPointerDown: event => {
          if (event.button !== 0) return
          event.currentTarget.setPointerCapture(event.pointerId)
          pointer.current = { x: event.clientX, y: event.clientY, startX: event.clientX, startY: event.clientY }
        },
        onPointerMove: event => {
          const at = pointer.current
          if (!at) return setHover(locate(event))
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
            if (found) choose(found)
            else clear()
          }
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

  function Inspector({ selected, dataMap, layout, fullLayout, pick, openNode, openEvidence, traceEvidence, hops }) {
    if (!selected) return h('aside', { className: 'rw-network-inspector', 'aria-label': '图谱详情' },
      h('p', { className: 'rw-meta' }, '点击图中节点，或搜索节点名称来查看证据。'))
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
    return h('aside', { className: 'rw-network-inspector', 'aria-label': '图谱详情', 'aria-live': 'polite' },
      tag(selected), h('h3', null, caption(selected, dataMap)),
      h('div', { className: 'rw-network-tools' }, btn(selected.type === 'entry' ? '查看来源' : '打开详情', () => openNode(selected)),
        traceEvidence && btn('查看关联证据', () => traceEvidence(selected))),
      graphStates[selected.effective_status || selected.review_status] && h('p', { className: 'rw-meta' }, graphStates[selected.effective_status || selected.review_status]),
      selected.pending_update && h('p', { className: 'rw-meta' }, '当前显示已发布版本。'),
      selected.entry_count != null && h('p', { className: 'rw-meta' }, graphNumber.format(selected.entry_count) + ' 条证据'),
      selected.evidence_page != null && h('p', { className: 'rw-meta' }, 'PDF 第 ' + selected.evidence_page + ' 页' + (selected.evidence_page_verified === false ? '（待核）' : '')),
      (selected.reason || selected.condition) && h('p', null, selected.reason || selected.condition),
      selected.evidence && h('blockquote', null, selected.evidence),
      selected.type === 'entry' && Number.isInteger(selected.evidence_start) && btn('定位原文', () => openEvidence(selected)),
      adjacent.length > 0 && h('div', null, h('p', { className: 'rw-meta' }, '关联节点 ' + adjacent.length),
        h('div', { className: 'rw-network-near' }, adjacent.slice(0, 16).map(([id, distance]) =>
          btn(caption(dataMap.get(id), dataMap), () => pick(id), { key: id, className: 'rw-chip', title: distance + ' 跳' })))),
      entries.size > 0 && h('div', null, h('p', { className: 'rw-meta' }, '关联证据 ' + entries.size),
        h('div', { className: 'rw-network-near' }, [...entries].slice(0, 12).map(id =>
          btn(caption(dataMap.get(id), dataMap), () => pick(id, true), { key: id, className: 'rw-chip' })))))
  }

  function Graph({ data, navigate, route, open }) {
    const [find, setFind] = useState(''), [filter, setFilter] = useState(route?.query ?? '')
    const [compact, setCompact] = useState(true), [chosen, choose] = useState(null)
    const [focus, focusOn] = useState(null), [hops, setHops] = useState(1)
    const overview = data.overview === true
    const fullModel = useMemo(() => ({
      neighbors: graphNeighbors(data.nodes, data.edges),
      byId: new Map(data.nodes.map(node => [node.id, node])),
    }), [data])
    const shown = useMemo(() => !overview && compact ? compactGraph(data) : data, [data, compact, overview])
    const layout = useMemo(() => layoutGraph(shown.nodes, shown.edges), [shown])
    const count = data.nodes.filter(node => node.type === 'entry').length
    const pick = (id, detailOnly = false) => {
      if (detailOnly) setCompact(false)
      choose(id)
      focusOn({ id })
    }
    const openNode = node => {
      if (node.type === 'disagreement') navigate({ screen: 'difference', name: node.disagreement_id, label: node.label })
      else if (node.type === 'source' || node.type === 'entry') navigate({ screen: 'page', type: 'source', name: node.source_id,
        label: node.type === 'source' ? node.label : fullModel.byId.get('source:' + node.source_id)?.label })
      else navigate({ screen: 'page', type: node.type, name: node.label, label: node.label })
    }
    const openEvidence = node => {
      if (open) open({ ...node, title: fullModel.byId.get('source:' + node.source_id)?.label })
      else navigate({ screen: 'passage', name: node.source_id, digest: node.digest, offset: Math.max(0, node.evidence_start - 80),
        label: fullModel.byId.get('source:' + node.source_id)?.label, hitStart: node.evidence_start, hitText: node.evidence })
    }
    const locate = find.trim().toLocaleLowerCase()
    const matches = locate ? data.nodes.filter(node => caption(node, fullModel.byId)?.toLocaleLowerCase().includes(locate)).slice(0, 8) : []
    const searchNode = node => pick(node.id, !layout.byId.has(node.id))
    const active = fullModel.byId.get(chosen)
    const trace = filter.trim() || (active && (active.type === 'entry' ? fullModel.byId.get('source:' + active.source_id)?.label : active.label)) || ''
    const submit = (event, action) => { event.preventDefault(); action() }
    const mode = value => { setCompact(value); if (value && !['source', 'problem', 'method'].includes(active?.type)) choose(null) }
    const queryGraph = query => navigate({ screen: 'graph', query, mode: 'evidence' })
    return h('section', { className: 'rw-network', 'aria-label': '探索图谱' },
      h('div', { className: 'rw-network-tools' },
        btn('全库概览', () => navigate({ screen: 'graph', mode: 'overview' }), { 'aria-pressed': overview, className: 'rw-chip' }),
        h('form', { onSubmit: event => submit(event, () => queryGraph(filter.trim())) },
          h('input', { value: filter, onChange: event => setFilter(event.target.value), 'aria-label': '筛选关系图', placeholder:'搜索全库关系' }),
          h('button', { className: 'rw-btn', type: 'submit' }, '筛选关系图')),
        btn('证据路径图', () => navigate({ screen: 'paths', query: trace }), { disabled: !trace, title: trace || '先输入概念或选择节点' }),
        ...['problem', 'method'].map(type => btn(graphTypes[type] + '社区', () => navigate({ screen: 'communities', type }), { key: type, className: 'rw-chip' }))),
      h('div', { className: 'rw-network-tools' },
        overview ? btn('证据详情图', () => queryGraph(trace), { className: 'rw-chip' }) :
          h(React.Fragment, null,
            btn('核心关系', () => mode(true), { 'aria-pressed': compact, className: 'rw-chip' }),
            btn('完整证据图', () => mode(false), { 'aria-pressed': !compact, className: 'rw-chip' })),
        btn('一跳', () => setHops(1), { 'aria-pressed': hops === 1, className: 'rw-chip' }),
        btn('两跳', () => setHops(2), { 'aria-pressed': hops === 2, className: 'rw-chip' }),
        h('form', { onSubmit: event => submit(event, () => { if (matches.length) searchNode(matches[0]) }) },
          h('input', { value: find, onChange: event => setFind(event.target.value), 'aria-label': '搜索图中节点', placeholder: '图内找节点' }),
          h('button', { className: 'rw-btn', type: 'submit', disabled: !matches.length }, '定位'))),
      locate && h('div', { className: 'rw-network-results', 'aria-label': '图内节点搜索结果' }, matches.length
        ? matches.map(node => btn(caption(node, fullModel.byId), () => searchNode(node), { key: node.id, className: 'rw-chip' }))
        : h('p', { className: 'rw-meta' }, '当前图中没有匹配节点。可用「搜索全库关系」扩大查找。')),
      shown.nodes.length ? h(React.Fragment, null,
        h('div', { className: 'rw-network-main' },
          h(GraphCanvas, { layout, chosen, choose, focus, clear: () => choose(null), hops }),
          h(Inspector, { selected: active, dataMap: fullModel.byId, layout, fullLayout: fullModel, pick, openNode, openEvidence, hops,
            traceEvidence: overview ? node => queryGraph(node.label) : null })),
        h('div', { className: 'rw-network-legend', 'aria-label': '图例' },
          [...new Set(shown.nodes.map(node => node.type))].map(type => h('span', { key: type }, tag({ type }))),
          h('span', null, graphNumber.format(shown.nodes.length) + ' 个节点 · ' + (overview
            ? '覆盖 ' + graphNumber.format(data.source_count ?? shown.nodes.filter(node => node.type === 'source').length) + ' 份来源' +
              (data.truncated ? ' · 已聚合主要主题，可搜索查看更多关系' : '')
            : graphNumber.format(count) + ' 条证据' + (data.truncated ? ' · 当前结果为节选，可筛选全库关系' : '')))))
        : h('p', { className: 'rw-meta' }, '没有匹配的关系。试试其他问题、方法或论文标题。'))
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

  return { Graph, Paths }
}
