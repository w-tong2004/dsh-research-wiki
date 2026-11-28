"""Personalized PageRank on grounded entries, canonical concepts and local citations."""

from collections import Counter, defaultdict, deque
from itertools import combinations
import hashlib

from . import knowledge, library, pdf_ast, revisions
from .cancellation import check_cancelled


def concept_id(kind, key):
    return kind + ":" + hashlib.sha256(key.encode()).hexdigest()


def _graph(conn):
    nodes, edges, entries = {}, {}, {}
    adjacency = defaultdict(dict)

    def node(id, kind, label, **attrs):
        nodes.setdefault(id, dict(id=id, type=kind, label=label, **attrs))
        return id

    def edge(a, b, kind, weight, **attrs):
        adjacency[a][b] = adjacency[b][a] = weight + adjacency[a].get(b, 0)
        edges.setdefault((a, b, kind), dict(source=a, target=b, type=kind, support_count=1, **attrs))

    labels = knowledge.label_resolver(conn)
    published = library._published_sources(conn)
    for row in conn.execute(f"SELECT source_id,title,digest,current_digest,pending_update FROM {published}"):
        node("source:" + row["source_id"], "source", row["title"], **dict(row))
    content = revisions.publication_table(conn, with_content=True)
    reviewed = any(r["name"] == "review_status" for r in conn.execute("PRAGMA table_info(entries)"))
    review_filter = "AND e.review_status NOT IN ('insufficient','contradicted')" if reviewed else ""
    rows = conn.execute(f"""SELECT e.source_id,e.ordinal,e.problem,e.method,e.claim,
        e.condition,s.digest,s.pending_update FROM entries e JOIN {content} s USING(source_id)
        WHERE e.evidence_start>=0 AND length(e.evidence)>0
        AND substr(s.content,e.evidence_start+1,length(e.evidence))=e.evidence {review_filter}""")
    for sid, ordinal, problem, method, claim, condition, digest, pending_update in rows:
        eid = node(
            f"entry:{sid}:{digest}:{ordinal}",
            "entry",
            claim or condition or f"第 {ordinal + 1} 条证据",
            source_id=sid,
            digest=digest,
            ordinal=ordinal,
            pending_update=bool(pending_update),
        )
        entries[eid] = sid, digest, ordinal
        edge("source:" + sid, eid, "has_entry", 0.65)
        for kind, value in (("problem", problem), ("method", method)):
            if key := labels.key(kind, value):
                cid = node(concept_id(kind, key), kind, labels.display(kind, value))
                edge(eid, cid, library._RELATIONS[kind], 1)
    if library._has_table(conn, "wiki_disagreements"):
        for row in conn.execute("SELECT * FROM wiki_disagreements"):
            refs = knowledge._resolve_references(conn, row)
            if not refs or any(ref["issue"] for ref in refs):
                continue
            ident = node(
                "disagreement:" + row["disagreement_id"], "disagreement", row["title"], status=row["status"]
            )
            for ref in refs:
                eid = f"entry:{ref['source_id']}:{ref['digest']}:{ref['ordinal']}"
                if eid in entries:
                    edge(ident, eid, "compares", 0.9, direction=ref["direction"])
    for table, field, kind in (
        ("agent_experiences", "exp_id", "experience"),
        ("wiki_exemplars", "exemplar_id", "exemplar"),
    ):
        if library._has_table(conn, table):
            active = " AND a.status='active'" if kind == "experience" else ""
            for row in conn.execute(f"""SELECT a.{field} AS card_id,a.title,a.source_id,a.digest,s.title AS source_title,
                a.evidence_start,a.evidence_end,a.evidence_quote,a.evidence_page
                FROM {table} a JOIN sources s USING(source_id,digest)
                WHERE a.evidence_start>=0 AND a.evidence_end=a.evidence_start+length(a.evidence_quote)
                AND length(a.evidence_quote)>0 AND substr(s.content,a.evidence_start+1,length(a.evidence_quote))=a.evidence_quote{active}"""):
                ident, title, sid, digest = (row[key] for key in ("card_id", "title", "source_id", "digest"))
                source = "source:" + sid
                if source in nodes and nodes[source]["digest"] != digest:
                    source = f"snapshot:{sid}:{digest}"
                node(source, "source", row["source_title"], source_id=sid, digest=digest)
                card = node(kind + ":" + ident, kind, title, **dict(row))
                edge(card, source, "grounded_in", 1)
    if library._has_table(conn, "wiki_concepts"):
        for kind, key, group, domain in conn.execute(
            "SELECT label_type,label_key,community,domain FROM wiki_concepts"
        ):
            cid = concept_id(kind, key)
            if cid in nodes:
                gid = node(concept_id("community-" + kind, group), "community", group)
                edge(cid, gid, "member_of", 0.5)
                if domain != group:
                    did = node(concept_id("domain-" + kind, domain), "domain", domain)
                    edge(gid, did, "subtopic_of", 0.3)
    if library._has_table(conn, "wiki_alignment_reviews"):
        for kind, key, target in conn.execute(
            "SELECT label_type,label_key,target_key FROM wiki_alignment_reviews WHERE decision='subtopic_of'"
        ):
            a, b = concept_id(kind, labels.key(kind, key)), concept_id(kind, labels.key(kind, target))
            if a != b and a in nodes and b in nodes:
                edge(a, b, "subtopic_of", 0.75)
    cited = defaultdict(dict)
    for citation in pdf_ast.citations(conn):
        a, b = "source:" + citation["source_id"], "source:" + citation["target_id"]
        edge(a, b, "cites", 1.25, **citation)
        cited[a].setdefault(b, citation)
    shared = Counter()
    anchors = defaultdict(list)
    for targets in cited.values():
        check_cancelled()
        for a, b in combinations(sorted(targets), 2):
            shared[a, b] += 1
            if len(anchors[a, b]) < 3:
                anchors[a, b].append(
                    {
                        "source_id": targets[a]["source_id"],
                        "digest": targets[a]["digest"],
                        "references": [targets[a]["reference"], targets[b]["reference"]],
                    }
                )
    for (a, b), count in shared.items():
        edge(a, b, "co_cited", min(count, 4) * 0.25)
        edges[a, b, "co_cited"]["support_count"] = count
        edges[a, b, "co_cited"]["anchors"] = anchors[a, b]
    return nodes, edges, adjacency, entries


def _rank(adjacency, seeds):
    # Sparse row-normalized transition matrix; dangling mass returns to personalization.
    mass = dict(seeds)
    totals = {node: sum(neighbors.values()) for node, neighbors in adjacency.items()}
    for _ in range(48):
        check_cancelled()
        dangling = sum(v for node, v in mass.items() if node not in totals)
        nxt = {node: (0.18 + 0.82 * dangling) * v for node, v in seeds.items()}
        for node, value in mass.items():
            if node in totals:
                share = 0.82 * value / totals[node]
                for other, w in adjacency[node].items():
                    nxt[other] = nxt.get(other, 0) + share * w
        delta = sum(abs(value - mass.get(node, 0)) for node, value in nxt.items())
        mass = nxt
        if delta < 1e-7:
            break
    return mass


def search(db, query, limit=12, seed_entries=None):
    query = library._text(query, "query").strip()
    library._integer(limit, "limit", 1, 100)
    result = {
        "entries": [],
        "cards": [],
        "nodes": [],
        "edges": [],
        "paths": [],
        "seeds": [],
        "algorithm": "personalized_pagerank",
    }
    with library._connection(db) as conn:
        if not conn:
            return result
        nodes, edges, adj, entries = _graph(conn)
        rank = library._ranker(query)
        scored = []
        for ident, item in nodes.items():
            exact = knowledge.label_key(query) == knowledge.label_key(item["label"])
            score = rank(item["label"]) + (120 if exact else 0)
            if score > 0:
                scored.append((score, ident))
        scores = {ident: value for value, ident in scored}
        for i, reference in enumerate((seed_entries or [])[:32]):
            ident = f"entry:{reference['source_id']}:{reference['digest']}:{reference['ordinal']}"
            if ident in entries:
                scores[ident] = scores.get(ident, 0) + 70 / (1 + 0.15 * i)
        scored = sorted(
            ((value, ident) for ident, value in scores.items()), key=lambda pair: (-pair[0], pair[1])
        )
        if not scored:
            return result
        strongest = scored[0][0]
        top = [(s, n) for s, n in scored[:16] if s >= 0.30 * strongest]
        total = sum(s for s, n in top)
        seeds = {n: s / total for s, n in top}
        result["seeds"] = list(seeds)
        mass = _rank(adj, seeds)
        # Trace a real shortest path to a seed; this is explanatory, not a causal proof.
        previous = dict.fromkeys(seeds)
        todo = deque(seeds)
        while todo:
            here = todo.popleft()
            for other in adj.get(here, {}):
                if other not in previous:
                    previous[other] = here
                    todo.append(other)
        shown_nodes, shown_pairs = set(), set()

        def show_path(target):
            path = [target]
            while previous[path[-1]] is not None:
                path.append(previous[path[-1]])
            path.reverse()
            shown_nodes.update(path)
            shown_pairs.update(frozenset((a, b)) for a, b in zip(path, path[1:]))
            result["paths"].append(path)
            return path

        content_table = revisions.publication_table(conn, with_content=True)
        for eid in sorted((node for node in entries if node in mass), key=lambda v: (-mass[v], v)):
            sid, digest, ordinal = entries[eid]
            item = library.entry_at(conn, sid, digest, ordinal)
            verified = conn.execute(
                f"""SELECT substr(content,?,?)=? FROM {content_table}
                WHERE source_id=? AND digest=?""",
                (item["evidence_start"] + 1, len(item["evidence"]), item["evidence"], sid, digest),
            ).fetchone()
            if not (verified and verified[0] and item["evidence"]):
                continue
            result["entries"].append({**item, "score": mass[eid], "path": show_path(eid)})
            source = "source:" + sid
            shown_nodes.add(source)
            shown_pairs.add(frozenset((source, eid)))
            if len(result["entries"]) == limit:
                break
        cards = [i for i in mass if nodes[i]["type"] in {"experience", "exemplar"}]
        for card in sorted(cards, key=lambda i: (-mass[i], i))[:limit]:
            result["cards"].append({**nodes[card], "score": mass[card], "path": show_path(card)})
        result["nodes"] = [nodes[v] for v in sorted(shown_nodes)]
        result["edges"] = [edge for (a, b, _), edge in edges.items() if frozenset((a, b)) in shown_pairs]
        return result
