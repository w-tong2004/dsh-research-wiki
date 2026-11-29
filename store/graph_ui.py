"""Read-only graph views with stable relations and revision-pinned evidence."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
import hashlib
import json

from . import knowledge, library, pdf_ast, revisions
from .cancellation import check_cancelled
from .graph_search import concept_id


@dataclass(frozen=True)
class EvidenceRef:
    source_id: str
    digest: str
    ordinal: int
    kind: str = 'entry'
    direction: str | None = None
    issue: str | None = None
    target_id: str | None = None
    target_digest: str | None = None


class Graph:
    def __init__(self):
        self.nodes = {}
        self.edges = {}
        self.incident = defaultdict(set)
        self.references = defaultdict(dict)
        self.papers = defaultdict(set)
        self.parents = defaultdict(set)
        self.children = defaultdict(set)
        self.sources = {}
        self.grounded_entries = set()
        self.citations = defaultdict(dict)
        self.citing_sources = defaultdict(set)

    def node(self, ident, node_type, label, **fields):
        self.nodes.setdefault(ident, dict(id=ident, type=node_type, label=label, **fields))
        return ident

    def edge(self, source, target, kind, *, directed=True, support_count=None, key='', **fields):
        if not directed:
            source, target = sorted((source, target))
        payload = json.dumps((source, target, kind, key), ensure_ascii=False, separators=(',', ':'))
        ident = 'edge:' + hashlib.sha256(payload.encode()).hexdigest()
        if ident not in self.edges:
            self.edges[ident] = dict(id=ident, source=source, target=target, type=kind, directed=directed, **fields)
            self.incident[source].add(ident)
            self.incident[target].add(ident)
        if support_count is not None:
            self.edges[ident]['support_count'] = support_count
        return ident

    def link_parent(self, child, parent, relation, *, connects=False):
        if connects:
            self.parents[child].add(parent)
            self.children[parent].add(child)
        self.papers[parent].update(self.papers[child])
        return self.edge(child, parent, relation, support_count=len(self.papers[child]), membership=True)

    def public_node(self, ident):
        node = self.nodes[ident]
        parents = sorted(self.parents[ident])
        communities = [parent for parent in parents if self.nodes[parent]['type'] == 'community']
        degree = len(self.incident[ident])
        return dict(node, degree=degree, paper_count=len(self.papers[ident]), expandable=bool(degree),
                    hierarchy_parent_ids=parents, community_id=communities[0] if communities else None)

    def public_edge(self, ident):
        edge = self.edges[ident]
        return dict(edge, support_count=edge.get('support_count', len(self.references[ident])))

    def rank(self, ident):
        return (-len(self.papers[ident]), -len(self.incident[ident]), self.nodes[ident]['label'].casefold(), ident)


def _sources_and_concepts(conn, graph, labels):
    published = library._published_sources(conn)
    for row in conn.execute(f'SELECT source_id,kind,title,digest,current_digest,pending_update FROM {published} ORDER BY source_id'):
        sid = row['source_id']
        ident = graph.node(f'source:{sid}', 'source', row['title'], source_id=sid, digest=row['digest'],
                           kind=row['kind'], layer='source', pending_update=bool(row['pending_update']))
        graph.sources[sid] = dict(row)
        if row['kind'] == 'paper':
            graph.papers[ident].add(sid)

    content = revisions.publication_table(conn, with_content=True)
    filters = library._entry_annotations(conn)
    rows = conn.execute(f'''SELECT * FROM (
        SELECT e.source_id,e.ordinal,e.problem,e.method,e.claim,e.gap,s.digest,{filters}
        FROM entries e JOIN {content} s USING(source_id)
        WHERE e.evidence_start>=0 AND length(e.evidence)>0
          AND substr(s.content,e.evidence_start+1,length(e.evidence))=e.evidence
        ) WHERE review_status NOT IN ('insufficient','contradicted') ORDER BY source_id,ordinal''')
    for row in rows:
        check_cancelled()
        sid = row['source_id']
        ref = EvidenceRef(sid, row['digest'], row['ordinal'])
        graph.grounded_entries.add(ref)
        for kind in library._LABELS:
            value = row[kind]
            if key := labels.key(kind, value):
                ident = graph.node(concept_id(kind, key), kind, labels.display(kind, value), layer='concept')
                src = f'source:{sid}'
                graph.papers[ident].update(graph.papers[src])
                edge_id = graph.edge(src, ident, library._RELATIONS[kind])
                graph.references[edge_id][ref] = None


def _communities(conn, graph, labels):
    if library._has_table(conn, 'wiki_concepts'):
        groups = []
        for kind, key, group, domain in conn.execute('''SELECT label_type,label_key,community,domain
                FROM wiki_concepts ORDER BY label_type, label_key'''):
            check_cancelled()
            child = concept_id(kind, labels.key(kind, key))
            if child not in graph.nodes or not group.strip():
                continue
            parent = graph.node(concept_id(f'community-{kind}', group), 'community', group, layer='community',
                                label_type=kind)
            graph.link_parent(child, parent, 'member_of', connects=True)
            if domain.strip() and domain != group:
                groups.append((kind, parent, domain))
        for kind, parent, domain in sorted(set(groups)):
            root = graph.node(concept_id(f'domain-{kind}', domain), 'domain', domain, layer='domain', label_type=kind)
            graph.link_parent(parent, root, 'subtopic_of', connects=True)
    if library._has_table(conn, 'wiki_alignment_reviews'):
        for kind, key, target in conn.execute('''SELECT label_type,label_key,target_key
                FROM wiki_alignment_reviews WHERE decision='subtopic_of' ORDER BY label_type,label_key'''):
            child, parent = concept_id(kind, labels.key(kind, key)), concept_id(kind, labels.key(kind, target))
            if child != parent and child in graph.nodes and parent in graph.nodes:
                graph.edge(child, parent, 'subtopic_of', support_count=len(graph.papers[child]), membership=True)


def _disagreements(conn, graph):
    if not library._has_table(conn, 'wiki_disagreements'):
        return
    for record in conn.execute('SELECT * FROM wiki_disagreements ORDER BY disagreement_id'):
        check_cancelled()
        refs = knowledge._resolve_references(conn, record)
        if not refs:
            continue
        status = knowledge._attachment(record, refs)['effective_status']
        if status == 'comparable_opposite' and any(
            EvidenceRef(ref['source_id'], ref['digest'], ref['ordinal']) not in graph.grounded_entries for ref in refs
        ):
            status = 'needs_review'
        ident = record['disagreement_id']
        sources = sorted({f'source:{ref["source_id"]}' for ref in refs} & graph.nodes.keys())
        if len(sources) == 2 and len({ref['source_id'] for ref in refs}) == 2:
            pairs = [tuple(sources)]
        else:
            topic = graph.node(f'disagreement:{ident}', 'disagreement', record['title'], layer='concept',
                               status=status, disagreement_id=ident)
            pairs = [(topic, source) for source in sources]
            for source in sources:
                graph.papers[topic].update(graph.papers[source])
        for source, target in pairs:
            edge_id = graph.edge(source, target, 'disagreement', directed=False, key=ident,
                                 status=status, disagreement_id=ident, title=record['title'])
            for ref in refs:
                anchor = EvidenceRef(ref['source_id'], ref['digest'], ref['ordinal'],
                                     direction=ref['direction'], issue=ref['issue'])
                graph.references[edge_id][anchor] = None


def _citations(conn, graph):
    for row in pdf_ast.citations(conn):
        check_cancelled()
        citing = f'source:{row["source_id"]}'
        cited = f'source:{row["target_id"]}'
        ref = EvidenceRef(row['source_id'], row['digest'], row['reference'], 'bibliography',
                          target_id=row['target_id'], target_digest=row['target_digest'])
        edge_id = graph.edge(citing, cited, 'cites')
        graph.references[edge_id][ref] = None
        previous = graph.citations[citing].get(cited)
        if previous is None or ref.ordinal < previous.ordinal:
            graph.citations[citing][cited] = ref
        graph.citing_sources[cited].add(citing)


def _co_citations(graph, active):
    for source in active:
        counts = defaultdict(int)
        for citing in graph.citing_sources[source]:
            check_cancelled()
            for target in graph.citations[citing]:
                if source != target:
                    counts[target] += 1
        for target, count in counts.items():
            graph.edge(source, target, 'co_cited', directed=False, support_count=count)


def _build(conn, labels, *, disagreements=True):
    graph = Graph()
    _sources_and_concepts(conn, graph, labels)
    _communities(conn, graph, labels)
    if disagreements:
        _disagreements(conn, graph)
    return graph


def _page(limit, offset, maximum=100):
    library._integer(limit, 'limit', 1, maximum)
    library._integer(offset, 'offset', 0, 2**53 - 1)


def _selection(graph, selected, extra_edges=()):
    ids = set(selected)
    edges = set(extra_edges)
    for ident in selected:
        for edge_id in graph.incident[ident]:
            edge = graph.edges[edge_id]
            if edge['source'] in ids and edge['target'] in ids:
                edges.add(edge_id)
    ordered_edges = sorted(edges, key=lambda ident: (ident not in extra_edges, graph.edges[ident]['type'], ident))
    return dict(nodes=[graph.public_node(ident) for ident in selected],
                edges=[graph.public_edge(ident) for ident in ordered_edges[:400]])


def hierarchy(db, limit=40, offset=0):
    """Start with present domains and communities, plus a pageable ungrouped index."""
    _page(limit, offset)
    with library._connection(db) as conn:
        graph = _build(conn, knowledge.label_resolver(conn)) if conn is not None else Graph()
        groups = [ident for ident, node in graph.nodes.items()
                  if node['type'] in {'domain', 'community'} and not graph.parents[ident]]
        others = [ident for ident, node in graph.nodes.items()
                  if node['type'] not in {'source', 'domain', 'community'} and not graph.parents[ident]]
        sources = [ident for ident, node in graph.nodes.items() if node['type'] == 'source']
        sources.sort(key=graph.rank)
        others.sort(key=graph.rank)
        groups.sort(key=lambda ident: (graph.nodes[ident]['type'] != 'domain', graph.rank(ident)))
        # Only concepts with several papers precede the source index. Every other concept remains browseable.
        core = [ident for ident in others if len(graph.papers[ident]) > 1]
        leaves = [ident for ident in others if len(graph.papers[ident]) <= 1]
        roots = groups + core + sources + leaves
        end = offset + limit
        visible = roots[offset:end]
        visible_sources = [ident for ident in visible if graph.nodes[ident]['type'] == 'source']
        if len(visible_sources) >= 2:
            _citations(conn, graph)
            _co_citations(graph, visible_sources)
        return dict(**_selection(graph, visible), overview=True, hierarchical=True,
                    source_count=len(sources), total_sources=len(sources),
                    visible_source_count=len(visible_sources),
                    total_nodes=len(roots), next_offset=end if end < len(roots) else None, truncated=end < len(roots))


def _walk(graph, root, depth):
    distance = {root: 0}
    previous = {}
    frontier = [root]
    restricted = graph.nodes[root]['type'] in {'domain', 'community'}
    for hop in range(1, depth + 1):
        following = []
        _co_citations(graph, [ident for ident in frontier if graph.nodes[ident]['type'] == 'source'])
        for node in sorted(frontier, key=graph.rank):
            check_cancelled()
            for edge_id in sorted(graph.incident[node]):
                edge = graph.edges[edge_id]
                other = edge['target'] if edge['source'] == node else edge['source']
                if other in distance or (restricted and other not in graph.children[node]):
                    continue
                distance[other] = hop
                previous[other] = (node, edge_id)
                following.append(other)
        frontier = following
    return distance, previous


def neighbors(db, node_id=None, node_type=None, name=None, depth=1, limit=36, offset=0):
    _page(limit, offset)
    library._integer(depth, 'depth', 1, 2)
    if node_id is None:
        if node_type not in (*library._LABELS, 'source'):
            raise ValueError('Provide node_id or a supported node_type and name')
        library._text(name, 'name')
    else:
        library._text(node_id, 'node_id')
    with library._connection(db) as conn:
        labels = knowledge.label_resolver(conn)
        if node_id is None:
            node_id = f'source:{name}' if node_type == 'source' else concept_id(node_type, labels.key(node_type, name))
        group = node_id.startswith(('community-', 'domain-'))
        graph = _build(conn, labels, disagreements=not group) if conn is not None else Graph()
        if node_id not in graph.nodes:
            return dict(root_id=node_id, nodes=[], edges=[], total_neighbors=0, next_offset=None,
                        truncated=False, unavailable=True)
        root_type = graph.nodes[node_id]['type']
        if root_type == 'source' or (depth == 2 and root_type not in {'domain', 'community'}):
            _citations(conn, graph)
        distance, previous = _walk(graph, node_id, depth)
        ordered = sorted(previous, key=lambda ident: (distance[ident], graph.rank(ident)))
        end = offset + limit
        selected = {node_id: None}
        links = set()
        for ident in ordered[offset:end]:
            while ident not in selected:
                selected[ident] = None
                ident, edge_id = previous[ident]
                links.add(edge_id)
        return dict(**_selection(graph, selected, links), root_id=node_id, depth=depth,
                    total_neighbors=len(ordered), next_offset=end if end < len(ordered) else None,
                    truncated=end < len(ordered))


def _co_cited_edge(graph, edge_id):
    # Pairings are inferred from actual common bibliography sources only. Do not materialize a clique globally.
    seen = set()
    for targets in graph.citations.values():
        check_cancelled()
        for left, right in combinations(sorted(targets), 2):
            if (left, right) in seen:
                continue
            seen.add((left, right))
            payload = json.dumps((left, right, 'co_cited', ''), ensure_ascii=False, separators=(',', ':'))
            if edge_id == 'edge:' + hashlib.sha256(payload.encode()).hexdigest():
                shared = graph.citing_sources[left] & graph.citing_sources[right]
                graph.edge(left, right, 'co_cited', directed=False, support_count=len(shared))
                return [graph.citations[citing][target] for citing in sorted(shared) for target in (left, right)]
    return []


def _exact_evidence(conn, ref, sources):
    meta = sources.get(ref.source_id, {})
    title = meta.get('title') or ref.source_id
    row = dict(source_id=ref.source_id, digest=ref.digest, ordinal=ref.ordinal, title=title,
               evidence_kind=ref.kind, direction=ref.direction, issue=ref.issue,
               evidence='', evidence_start=None, evidence_end=None, evidence_page=None,
               evidence_page_verified=False, evidence_state='unavailable')
    if ref.target_id is not None:
        row.update(cited_source_id=ref.target_id, cited_digest=ref.target_digest,
                   cited_title=sources.get(ref.target_id, {}).get('title') or ref.target_id)
    if ref.issue in {'entry_missing', 'entry_changed'}:
        row['evidence_state'] = 'stale' if ref.issue == 'entry_changed' else 'unavailable'
        return row

    published = revisions.publication_table(conn, with_content=True)
    if ref.kind == 'bibliography':
        text = conn.execute(f'''SELECT r.start,r.raw,s.title
            FROM source_references r JOIN {published} s USING(source_id,digest)
            WHERE r.source_id=? AND r.digest=? AND r.ordinal=? AND r.start>=0 AND length(r.raw)>0
              AND substr(s.content,r.start+1,length(r.raw))=r.raw''',
                            (ref.source_id, ref.digest, ref.ordinal)).fetchone()
    else:
        text = conn.execute(f'''SELECT e.evidence_start,e.evidence,s.title
            FROM entries e JOIN {published} s USING(source_id)
            WHERE e.source_id=? AND s.digest=? AND e.ordinal=? AND e.evidence_start>=0 AND length(e.evidence)>0
              AND substr(s.content,e.evidence_start+1,length(e.evidence))=e.evidence''',
                            (ref.source_id, ref.digest, ref.ordinal)).fetchone()
    if text is None:
        row.update(issue=ref.issue or 'quote_unavailable')
        return row
    start, quote, title = text
    clipped = quote[:2000]
    end = start + len(clipped)
    page = None
    if library._has_table(conn, 'source_pages'):
        physical = conn.execute('''SELECT page FROM source_pages WHERE source_id=? AND digest=?
            AND start <= ? AND end > ? ORDER BY start DESC LIMIT 1''', (ref.source_id, ref.digest, start, start)).fetchone()
        page = physical['page'] if physical else None
    archived = bool(meta.get('current_digest') and meta['current_digest'] != ref.digest)
    row.update(title=title, evidence=clipped, evidence_start=start, evidence_end=end, evidence_page=page,
               evidence_page_verified=page is not None, evidence_truncated=quote != clipped,
               evidence_state='archived' if archived else 'stale' if ref.issue else 'current')
    if archived and row['issue'] is None:
        row['issue'] = 'source_updated'
    return row


def edge_evidence(db, edge_id, limit=10, offset=0):
    _page(limit, offset, maximum=30)
    library._text(edge_id, 'edge_id')
    with library._connection(db) as conn:
        if conn is not None:
            graph = _build(conn, knowledge.label_resolver(conn))
            if edge_id not in graph.edges:
                _citations(conn, graph)
            refs = list(graph.references.get(edge_id, ())) if edge_id in graph.edges else _co_cited_edge(graph, edge_id)
            if edge_id in graph.edges:
                edge = graph.public_edge(edge_id)
                end = offset + limit
                return dict(edge=edge, total=len(refs), next_offset=end if end < len(refs) else None,
                            items=[_exact_evidence(conn, ref, graph.sources) for ref in refs[offset:end]])
    return dict(edge=None, items=[], total=0, next_offset=None, unavailable=True)
