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
