const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5))
const MAX_NODES = 420
const MAX_LINKS = 1200
const EMPTY = { nodes: [], links: [] }

export const graph3DStyles = `
.rw-network-three {background:var(--rw-paper)}
.rw-network-three-view,.rw-network-three-labels {position:absolute;inset:0;overflow:hidden}
.rw-network-three-view canvas {display:block;cursor:grab;touch-action:none}
.rw-network-three-view canvas:active {cursor:grabbing}
.rw-network-three-view canvas.clickable {cursor:pointer}
.rw-network-three-labels {pointer-events:none}
.rw-network-three-label {position:absolute;top:0;left:0;display:block;max-width:min(180px,48%);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:1px 4px;border-radius:3px;color:var(--rw-ink);background:var(--rw-paper);font-size:12px;line-height:17px}
.rw-network-three-label[data-active] {font-weight:650}
.rw-network-three-nav {flex-wrap:wrap;right:10px;width:fit-content;max-width:calc(100% - 20px)}
.rw-network-three-loading {position:absolute;inset-inline-start:12px;top:12px}
.rw-network-three .graph-info-msg {display:none}
.rw-network-three .float-tooltip-kap {max-width:min(250px,75%);white-space:normal;overflow-wrap:anywhere;line-height:1.4}
`

function alpha(hex, opacity) {
  const value = Number.parseInt(hex.slice(1), 16)
  return 'rgba(' + [value >> 16 & 255, value >> 8 & 255, value & 255, opacity].join(',') + ')'
}

function seed(index, total, radius, phase = 0) {
  const y = 1 - 2 * ((index + .5) / total)
  const planar = Math.sqrt(1 - y * y) * radius
  const angle = index * GOLDEN_ANGLE + phase
  return { x:Math.cos(angle) * planar, y:y * radius, z:Math.sin(angle) * planar }
}

function graphData(layout, positions) {
  const previous = new Map(positions)
  const around = new Map()
  const roots = []
  for (const { node } of layout.points) {
    if (previous.has(node.id)) continue
    const parent = node.hierarchy_parent_ids?.find(id => previous.has(id))
      ?? [...(layout.neighbors.get(node.id) ?? [])].find(id => previous.has(id))
    if (!parent) roots.push(node.id)
    else {
      if (!around.has(parent)) around.set(parent, [])
      around.get(parent).push(node.id)
    }
  }
  const extent = 28 + 33 * Math.cbrt(roots.length)
  roots.forEach((id, index) => {
    positions.set(id, roots.length === 1 && !previous.size ? { x:0, y:0, z:0 } :
      seed(index, roots.length, extent, previous.size % 8))
  })
  for (const [parent, children] of around) {
    const at = previous.get(parent)
    const radius = 38 + 15 * Math.cbrt(children.length)
    children.forEach((id, index) => {
      const offset = seed(index, children.length, radius, (positions.size % 11) * .55)
      positions.set(id, { x:at.x + offset.x, y:at.y + offset.y, z:at.z + offset.z })
    })
  }
  // The engine adds simulation fields to nodes and replaces link endpoint IDs.
  // Keep those objects distinct from the graph and evidence data shared by 2D and 3D.
  return {
    nodes: layout.points.map(({ node }) => {
      const { x, y, z } = positions.get(node.id)
      return { id:node.id, type:node.type, label:node.label, size:node.paper_count
        ?? layout.neighbors.get(node.id)?.size ?? 0, x, y, z, fx:x, fy:y, fz:z }
    }),
    links: layout.links.map(({ edge, key, lane }) => ({
      source:edge.source, target:edge.target, sourceId:edge.source, targetId:edge.target,
      edge, key, lane,
    })),
  }
}

function nearby(layout, chosen, hops) {
  if (!chosen) return null
  const distances = new Map([[chosen, 0]])
  for (const [id, step] of distances) {
    if (step >= hops) continue
    for (const other of layout.neighbors.get(id) ?? []) {
      if (!distances.has(other)) distances.set(other, step + 1)
    }
  }
  return distances
}

function mountGraph(ForceGraph3D, stage, surface, overlay, refs) {
  const graph = new ForceGraph3D(surface, {
    controlType:'orbit',
    rendererConfig:{ antialias:true, alpha:true, powerPreference:'low-power' },
  })
  const renderer = graph.renderer()
  const canvas = renderer.domElement
  const controls = graph.controls()
  const positions = new Map()
  const scheme = window.matchMedia('(prefers-color-scheme: dark)')
  let data = EMPTY
  let layout, chosen, selectedEdge, focus, hops, colors
  let hovered, lastClick, labelFrame, cameraFrame
  let spotlight, selectedIds = new Set(), fitted = false, disposed = false, inView = true
  let pendingFocus

  const tooltip = value => {
    const label = document.createElement('span')
    label.textContent = value || ''
    return label
  }
  const point = id => data.nodes.find(node => node.id === id)
  const fit = () => {
    if (data.nodes.length === 1) {
      const { x, y, z } = data.nodes[0]
      graph.cameraPosition({ x, y, z:z + 94 }, { x, y, z }, 230)
    } else if (data.nodes.length > 1) graph.zoomToFit(270, 46)
  }
  function center(id) {
    const node = point(id)
    if (!node) return
    const from = graph.camera().position.clone().sub(controls.target)
    if (from.lengthSq() < .01) from.set(0, 0, 1)
    const distance = Math.max(68, Math.min(180, from.length() * .64))
    from.setLength(distance)
    graph.cameraPosition({ x:node.x + from.x, y:node.y + from.y, z:node.z + from.z }, node, 280)
  }
  function paintLabels() {
    labelFrame = null
    if (disposed) return
    const width = surface.clientWidth, height = surface.clientHeight
    const visible = []
    const used = []
    const eligible = data.nodes.filter(node => node.id === chosen || node.id === hovered || selectedIds.has(node.id) ||
      (node.type === 'domain' || node.type === 'community') && (!spotlight || spotlight.has(node.id)))
    const weight = node => Number(node.id === chosen || node.id === hovered || selectedIds.has(node.id))
    eligible.sort((a,b) => weight(b) - weight(a) || b.size - a.size)
    const camera = graph.camera()
    const direction = camera.getWorldDirection(camera.position.clone())
    for (const node of eligible.slice(0, width < 450 ? 12 : 24)) {
      const ray = direction.x * (node.x - camera.position.x) + direction.y * (node.y - camera.position.y)
        + direction.z * (node.z - camera.position.z)
      if (ray <= camera.near) continue
      const { x, y } = graph.graph2ScreenCoords(node.x, node.y, node.z)
      if (![x, y].every(Number.isFinite) || x < 0 || y < 8 || x > width - 44 || y > height - 12) continue
      const label = document.createElement('span')
      label.textContent = node.label || node.id
      label.className = 'rw-network-three-label'
      if (weight(node)) label.dataset.active = ''
      const left = x + 8
      const right = left + Math.min(180, width * .48, Array.from(label.textContent).length * 10 + 8)
      if (used.some(box => Math.abs(box.y - y) < 19 && box.left < right && left < box.right)) continue
      used.push({ left, right, y })
      label.style.transform = 'translate(' + Math.round(left) + 'px,' + Math.round(y - 8) + 'px)'
      label.style.maxWidth = Math.min(180, width - left - 2) + 'px'
      visible.push(label)
    }
    overlay.replaceChildren(...visible)
  }
  function labelLater() {
    if (!disposed && !labelFrame) labelFrame = requestAnimationFrame(paintLabels)
  }
  function style() {
    if (!layout || !colors) return
    const skin = getComputedStyle(stage)
    const variant = skin.colorScheme === 'dark' || skin.colorScheme !== 'light' && scheme.matches ? 1 : 0
    const neutral = variant ? '#c2cdd5' : '#415765'
    const accent = variant ? '#8bd4c4' : '#176356'
    spotlight = nearby(layout, chosen, hops)
    const edge = data.links.find(link => link.key === selectedEdge)
    selectedIds = edge ? new Set([edge.sourceId, edge.targetId]) : new Set()
    const emphasized = node => node.id === chosen || selectedIds.has(node.id)
    const connected = link => spotlight?.has(link.sourceId) && spotlight.has(link.targetId)
    graph
      .nodeColor(node => alpha((colors[node.type] ?? colors.entry)[variant],
        !spotlight || emphasized(node) || spotlight.has(node.id) ? .98 : .18))
      .nodeVal(node => (emphasized(node) ? 2.8 : 1) *
        (1.5 + Math.min(7, Math.log2(1 + node.size)) + (node.type === 'domain' ? 3 : 0)))
      .linkColor(link => {
        const active = link.key === selectedEdge
        const color = link.edge.status === 'comparable_opposite' ? (variant ? '#ff7e92' : '#ad1834') :
          link.edge.status === 'different_conditions' ? (variant ? '#f2ad5f' : '#915719') :
          active ? accent : neutral
        return alpha(color, active ? .98 : !spotlight ? .48 : connected(link) ? .78 : .14)
      })
      .linkWidth(link => link.key === selectedEdge ? 2.2 : 0)
      .linkDirectionalArrowLength(link => link.edge.directed && (link.key === selectedEdge || connected(link)) ? 5 : 0)
    labelLater()
  }

  renderer.setPixelRatio(Math.min(1.6, window.devicePixelRatio || 1))
  controls.enableDamping = false
  graph
    .backgroundColor('rgba(0,0,0,0)')
    .showNavInfo(false)
    .enableNodeDrag(false)
    .nodeResolution(8)
    .nodeOpacity(1)
    .nodeRelSize(3.9)
    .linkOpacity(1)
    .linkHoverPrecision(4)
    .linkDirectionalArrowRelPos(.83)
    .linkCurvature(link => link.lane === 0 ? 0 : Math.max(-.38, Math.min(.38, link.lane * .17)))
    .cooldownTicks(0)
    .nodeLabel(node => tooltip(node.label || node.id))
    .linkLabel(link => tooltip(refs.current.describeEdge?.(link.edge)))
    .onNodeClick(node => {
      const now = performance.now()
      refs.current.choose?.(node.id)
      if (lastClick?.id === node.id && now - lastClick.at < 440) {
        refs.current.expand?.(node.id)
        lastClick = null
      } else lastClick = { id:node.id, at:now }
    })
    .onLinkClick(link => {
      lastClick = null
      refs.current.chooseEdge?.(link.key)
    })
    .onNodeHover(node => { hovered = node?.id; labelLater() })
    .onBackgroundClick(() => {
      lastClick = null
      refs.current.clear?.()
    })
    .onEngineStop(() => {
      // The library updates meshes after this callback, so fit their next frame.
      cancelAnimationFrame(cameraFrame)
      cameraFrame = requestAnimationFrame(() => {
        if (disposed) return
        if (!fitted && data.nodes.length) { fitted = true; fit() }
        if (pendingFocus) { center(pendingFocus); pendingFocus = null }
        labelLater()
      })
    })

  const resize = () => {
    const width = surface.clientWidth, height = surface.clientHeight
    if (width > 1 && height > 1) graph.width(width).height(height)
    labelLater()
  }
  const visibility = () => {
    if (inView && !document.hidden) { graph.resumeAnimation(); labelLater() }
    else graph.pauseAnimation()
  }
  const lose = event => {
    event.preventDefault()
    graph.pauseAnimation()
    refs.current.onUnavailable('webgl')
  }
  const sizes = new ResizeObserver(resize)
  sizes.observe(stage)
  const intersection = new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting
    visibility()
  })
  intersection.observe(stage)
  const theme = new MutationObserver(style)
  theme.observe(document.documentElement, { attributeFilter:['class', 'style', 'data-theme'] })
  const themedParent = stage.closest('.rw-view')
  if (themedParent) theme.observe(themedParent, { attributeFilter:['class', 'style', 'data-theme'] })
  controls.addEventListener('change', labelLater)
  document.addEventListener('visibilitychange', visibility)
  scheme.addEventListener('change', style)
  canvas.addEventListener('webglcontextlost', lose)
  resize()

  return {
    fit,
    zoom(factor) {
      const offset = graph.camera().position.clone().sub(controls.target)
      const targetDistance = Math.max(10, Math.min(3600, offset.length() * factor))
      offset.setLength(targetDistance).add(controls.target)
      graph.cameraPosition(offset, controls.target)
      labelLater()
    },
    rotate(angle) {
      const offset = graph.camera().position.clone().sub(controls.target)
      const x = offset.x * Math.cos(angle) + offset.z * Math.sin(angle)
      const z = -offset.x * Math.sin(angle) + offset.z * Math.cos(angle)
      graph.cameraPosition({ x:controls.target.x + x, y:controls.target.y + offset.y, z:controls.target.z + z }, controls.target)
      labelLater()
    },
    sync(props) {
      const changed = layout !== props.layout
      if (changed) {
        layout = props.layout
        data = graphData(layout, positions)
        graph.graphData(data)
      }
      if (changed || chosen !== props.chosen || selectedEdge !== props.selectedEdge || hops !== props.hops || colors !== props.colors) {
        chosen = props.chosen
        selectedEdge = props.selectedEdge
        hops = props.hops
        colors = props.colors
        style()
      }
      if (focus !== props.focus) {
        focus = props.focus
        if (focus && changed) pendingFocus = focus.id
        else if (focus) center(focus.id)
      }
    },
    dispose() {
      disposed = true
      sizes.disconnect()
      intersection.disconnect()
      theme.disconnect()
      cancelAnimationFrame(labelFrame)
      cancelAnimationFrame(cameraFrame)
      controls.removeEventListener('change', labelLater)
      document.removeEventListener('visibilitychange', visibility)
      scheme.removeEventListener('change', style)
      canvas.removeEventListener('webglcontextlost', lose)
      // 1.80.3 provides the complete cleanup hook for its renderer, controls, and RAF.
      graph._destructor()
      surface.replaceChildren()
      overlay.replaceChildren()
    },
  }
}

export function createGraph3D(React) {
  const { createElement: h, useEffect, useRef, useState } = React
  const button = (label, onClick, title) =>
    h('button', { className:'rw-btn', type:'button', onClick, 'aria-label':title }, label)

  return function Graph3D(props) {
    const stage = useRef(null), surface = useRef(null), labels = useRef(null), engine = useRef(null)
    const refs = useRef(props)
    const [ready, setReady] = useState(false)
    refs.current = props
    const large = props.layout.points.length > MAX_NODES || props.layout.links.length > MAX_LINKS

    useEffect(() => {
      if (large) { refs.current.onUnavailable('large'); return }
      let cancelled = false
      async function load() {
        try {
          const { default: ForceGraph3D } = await import('3d-force-graph')
          if (cancelled) return
          engine.current = mountGraph(ForceGraph3D, stage.current, surface.current, labels.current, refs)
          engine.current.sync(refs.current)
          setReady(true)
        } catch {
          if (!cancelled) refs.current.onUnavailable('webgl')
        }
      }
      load()
      return () => {
        cancelled = true
        engine.current?.dispose()
        engine.current = null
      }
    }, [large])

    useEffect(() => { engine.current?.sync(props) })

    return h('div', { ref:stage, className:'rw-network-stage rw-network-three', 'data-renderer':ready ? '3d' : undefined },
      h('div', { ref:surface, className:'rw-network-three-view', role:'img', 'aria-label':'三维关系图画布' }),
      h('div', { ref:labels, className:'rw-network-three-labels', 'aria-hidden':true }),
      !ready && h('span', { className:'rw-meta rw-network-three-loading', role:'status' }, '正在准备 3D 关系图…'),
      ready && h('div', { className:'rw-network-nav rw-network-three-nav', role:'group', 'aria-label':'三维画布缩放与定位' },
        button('←', () => engine.current?.rotate(-.36), '向左旋转'),
        button('→', () => engine.current?.rotate(.36), '向右旋转'),
        button('−', () => engine.current?.zoom(1.25), '缩小'),
        button('+', () => engine.current?.zoom(.8), '放大'),
        button('适应画布', () => engine.current?.fit(), '适应画布')))
  }
}
