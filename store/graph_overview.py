"""Build a compact graph that starts from published sources, not a slice of evidence."""
from collections import Counter, defaultdict
from hashlib import sha256

from . import knowledge, library


_SOURCE_LIMIT = 600
_CONCEPT_LIMIT = 420
_SHARED_CONCEPT_LIMIT = 90


def overview(db: str) -> dict:
    result = {
        "overview": True, "nodes": [], "edges": [], "truncated": False,
        "source_count": 0, "total_sources": 0, "concepts_shown": 0,
    }
    with library._connection(db) as conn:
        if conn is None:
            return result
        publication = library._published_sources(conn)
        result["total_sources"] = conn.execute(f"SELECT count(*) FROM {publication}").fetchone()[0]
        sources = conn.execute(f"""
            SELECT source_id,title,kind,digest,current_digest,pending_update
            FROM {publication} ORDER BY kind<>'paper',updated_at DESC,source_id LIMIT ?
        """, (_SOURCE_LIMIT,)).fetchall()
        if not sources:
            return result
        result["source_count"] = len(sources)
        result["truncated"] = result["total_sources"] > len(sources)
        resolver = knowledge.label_resolver(conn)
        included = {row["source_id"] for row in sources}
        marks = ",".join("?" for _ in included)
        local = defaultdict(Counter)
        labels = {}
        entry_counts = Counter()
        for row in conn.execute(f"""
            SELECT source_id,problem,method,count(*) AS support
            FROM entries WHERE source_id IN ({marks}) GROUP BY source_id,problem,method
            ORDER BY source_id,problem,method
        """, sorted(included)):
            source = row["source_id"]
            entry_counts[source] += row["support"]
            for kind in ("problem", "method"):
                key = resolver.key(kind, row[kind])
                if key:
                    concept = (kind, key)
                    local[source][concept] += row["support"]
                    labels.setdefault(concept, resolver.display(kind, row[kind]))
        degree = Counter(concept for score in local.values() for concept in score)

        ranked = sorted(degree, key=lambda concept: (-degree[concept], concept))
        shared = {concept for concept in ranked[:_SHARED_CONCEPT_LIMIT] if degree[concept] > 1}
        shown = {}
        for row in sources:
            source = row["source_id"]
            source_node = f"source:{source}"
            supports = local[source]
            result["nodes"].append({
                "id": source_node, "type": "source", "label": row["title"], "source_id": source,
                "kind": row["kind"], "digest": row["digest"], "current_digest": row["current_digest"],
                "pending_update": bool(row["pending_update"]), "entry_count": entry_counts[source],
            })
            ordered = sorted(supports, key=lambda node: (-degree[node], -supports[node], node))
            chosen = [node for node in ordered if node in shared][:5] or ordered[:1]
            for concept in chosen:
                kind, key = concept
                if concept not in shown:
                    if len(shown) >= _CONCEPT_LIMIT:
                        continue
                    concept_id = f"{kind}:{sha256(key.encode('utf-8')).hexdigest()}"
                    shown[concept] = concept_id
                    result["nodes"].append({"id": concept_id, "type": kind, "label": labels[concept]})
                result["edges"].append({
                    "source": source_node, "target": shown[concept],
                    "type": library._RELATIONS[kind], "support_count": supports[concept],
                })
        result["concepts_shown"] = len(shown)
        return result
