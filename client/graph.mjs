const graphTypes = {
  source: '来源', entry: '证据', problem: '研究问题', method: '方法', claim: '发现',
  gap: '研究空白', disagreement: '分歧', community: '社区', domain: '领域', experience: '经验', exemplar: '范例',
}
const graphColors = {
  source: ['#265d9a', '#8ebefd'], entry: ['#566b76', '#a6c0cb'], problem: ['#215f59', '#68cdbc'],
  method: ['#704aa1', '#c5a2f3'], claim: ['#965322', '#e4a26c'], gap: ['#a24455', '#f0a2b0'],
  disagreement: ['#a64f1e', '#ffad78'], community: ['#64528f', '#baa1ec'], domain: ['#5d6b32', '#bad47c'],
}
const graphRelations = {
  has_entry:'包含证据', studies:'研究问题', uses:'采用方法', finding:'发现', supports:'支持', gap:'研究空白',
  identifies_gap:'研究空白', finds:'发现', reports:'发现', raises_gap:'研究空白', cites:'引用', co_cited:'共同被引',
  disagreement:'研究分歧', disagrees:'研究分歧', compares:'对照', belongs_to:'归属', groups:'包含子社区',
  member_of:'所在社区', subtopic_of:'上层概念', grounded_in:'来源',
}

export const graphStyles = `
.rw-network {display:grid;gap:14px}
.rw-network-tools {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.rw-network-tools .rw-chip[aria-pressed=true] {background:var(--rw-accent);color:var(--rw-paper);border-color:var(--rw-accent)}
.rw-network-inspector {display:grid;gap:10px;padding:13px;min-width:0;max-height:clamp(320px,53vh,530px);overflow:auto;border:1px solid var(--rw-line);border-radius:10px;background:var(--rw-wash)}
.rw-network-inspector h3 {font-size:15px;line-height:1.35}
.rw-network-inspector blockquote {font-size:13px;line-height:1.55;border-inline-start:2px solid var(--rw-accent);padding-inline-start:9px;white-space:pre-wrap}
.rw-network-tag {display:inline-flex;align-items:center;gap:5px;color:var(--rw-muted);font-size:12px}
.rw-network-dot {width:8px;height:8px;border-radius:50%;background:light-dark(var(--graph-light),var(--graph-dark));flex:none}
.rw-path-graph {display:flex;align-items:center;gap:0;overflow:auto;list-style:none;margin:0;padding:12px;background:var(--rw-wash);border:1px solid var(--rw-line);border-radius:9px}
.rw-path-graph li {display:flex;align-items:center;flex:none}
.rw-path-card {display:grid;gap:7px;min-height:83px;width:174px;padding:8px 11px;border:1px solid var(--rw-line);border-radius:8px;background:var(--rw-paper);text-align:left;overflow-wrap:anywhere;font:inherit;color:inherit}
.rw-path-card[aria-pressed=true] {border:2px solid var(--rw-accent);padding:7px 10px}
.rw-path-card b {display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-height:1.42}
.rw-path-connector {position:relative;width:68px;min-width:68px;text-align:center;color:var(--rw-muted);font-size:10px}
.rw-path-connector::after {content:'⟶';display:block;color:var(--rw-accent);font-size:20px}
`

export function createGraphViews(React) {
  const { createElement: h, useState, useMemo } = React
  const btn = (label, onClick, attrs = {}) => h('button', { className: 'rw-btn', type: 'button', onClick, ...attrs }, label)
  const tag = node => {
    const [light, dark] = graphColors[node.type] ?? graphColors.entry
    return h('span', { className: 'rw-network-tag' }, h('i', { className: 'rw-network-dot', style: { '--graph-light': light, '--graph-dark': dark }, 'aria-hidden': true }), graphTypes[node.type] ?? node.type)
  }

  function Paths({ data, open }) {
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
        ...data.entries.map((item, i) => btn('路径 ' + (i + 1), () => { setSelected(i); setFocus(null) },
          { key: item.source_id + '/' + item.ordinal, className: 'rw-chip', 'aria-pressed': i === selected }))),
      h('ol', { className: 'rw-path-graph', 'aria-label': '按实际关联展开的证据路径' }, path.map((id, i) => {
        const node = nodes.get(id) ?? { type: '', label: id }
        const link = i && transition(path[i - 1], id)
        return h('li', { key: id }, i > 0 && h('span', { className: 'rw-path-connector' }, graphRelations[link?.type] || link?.type || '关联'),
          h('button', { type: 'button', className: 'rw-path-card', title: node.label, 'aria-pressed': focused?.id === id, onClick: () => setFocus(id) },
            tag(node), h('b', null, node.label)))
      })),
      h('div', { className: 'rw-network-inspector' },
        focused && h('h3', null, focused.label),
        entry.evidence_page != null && h('p', { className: 'rw-meta' }, 'PDF 第 ' + entry.evidence_page + ' 页'),
        h('blockquote', null, entry.evidence),
        h('div', { className: 'rw-network-tools' }, btn('查看原文', () => open(entry)))))
  }

  return { Paths }
}
