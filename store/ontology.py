"""Reversible concept alignment. Community membership never rewrites a finding."""

from collections import Counter, defaultdict
import json
import math
import os
import random
import sys

from . import embedding, knowledge, library
from .cancellation import check_cancelled

_CONCEPT_VECTOR_CACHE = {}


def install(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS wiki_concepts(
        label_type TEXT NOT NULL,label_key TEXT NOT NULL,canonical TEXT NOT NULL,
        community TEXT NOT NULL,domain TEXT NOT NULL,algorithm TEXT NOT NULL,
        PRIMARY KEY(label_type,label_key))""")
    conn.execute(
        """CREATE INDEX IF NOT EXISTS wiki_concepts_by_community ON wiki_concepts(label_type,community)"""
    )
    conn.execute("""CREATE TABLE IF NOT EXISTS wiki_alignment_reviews(
        label_type TEXT NOT NULL,label_key TEXT NOT NULL,target_key TEXT NOT NULL,decision TEXT NOT NULL,
        PRIMARY KEY(label_type,label_key,target_key))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS wiki_concept_vectors(
        model TEXT NOT NULL,label TEXT NOT NULL,dense BLOB NOT NULL,sparse TEXT NOT NULL,
        PRIMARY KEY(model,label))""")


def _catalog(conn, kind):
    labels = knowledge.label_resolver(conn)
    catalog = Counter()
    display = {}
    published = library._published_sources(conn)
    for (
        raw,
        count,
    ) in conn.execute(f"""SELECT e.{kind},count(*) FROM entries e JOIN {published} s USING(source_id)
        GROUP BY e.{kind} ORDER BY e.{kind}"""):
        key = labels.key(kind, raw)
        if key:
            catalog[key] += count
            display.setdefault(key, labels.display(kind, raw))
    return [(key, display[key], count) for key, count in sorted(catalog.items())]


def _tokens(text):
    words = library._query_terms(knowledge.label_key(text))
    # Token overlap distinguishes a shared substantive phrase from character overlap.
    return {
        word
        for word in words
        if word not in {"a", "an", "the", "of", "in", "on", "to", "for", "and", "with", "by"}
    }


def _lexical(a, b):
    return len(a & b) / math.sqrt(len(a) * len(b)) if a and b else 0.0


def _vectors(db, texts, *, query=None):
    # Read paths never bootstrap the vocabulary or persist their input.
    if query is not None:
        with library._connection(db) as conn:
            if (
                not conn
                or not library._has_table(conn, "wiki_concept_vectors")
                or not conn.execute("SELECT 1 FROM wiki_concept_vectors LIMIT 1").fetchone()
            ):
                return None
    try:
        enc = embedding.get_encoder()
    except (ImportError, embedding.EmbeddingUnavailable):
        return None
    if not hasattr(enc, "encode_hybrid"):
        return None
    import numpy as np

    texts = list(dict.fromkeys(texts))
    model = enc.model_id
    cached = {}
    with library._connection(db) as conn:
        if conn and library._has_table(conn, "wiki_concept_vectors"):
            row_count = conn.execute(
                "SELECT count(*) FROM wiki_concept_vectors WHERE model=?", (model,)
            ).fetchone()[0]
            if row_count:
                try:
                    st = os.stat(db)
                    db_key = (db, st.st_ctime_ns, st.st_ino, model)
                except OSError:
                    db_key = None
                mem = _CONCEPT_VECTOR_CACHE.get(db_key) if db_key else None
                if mem is None or mem[0] != row_count:
                    items = dict(mem[1]) if mem and mem[0] < row_count else {}
                    for label, blob, terms in conn.execute(
                        "SELECT label,dense,sparse FROM wiki_concept_vectors WHERE model=?", (model,)
                    ):
                        if label not in items:
                            items[label] = (
                                np.frombuffer(blob, dtype="<f4").copy(),
                                {int(k): v for k, v in json.loads(terms).items()},
                            )
                    mem = (row_count, items)
                    if db_key:
                        if len(_CONCEPT_VECTOR_CACHE) >= 8:
                            _CONCEPT_VECTOR_CACHE.clear()
                        _CONCEPT_VECTOR_CACHE[db_key] = mem
                store_items = mem[1]
                for label in texts:
                    hit = store_items.get(label)
                    if hit is not None:
                        cached[label] = hit
    pending = [label for label in (texts if query is None else [query]) if label not in cached]
    if query is not None and not cached:
        return None
    for offset in range(0, len(pending), 16):
        check_cancelled()
        batch = pending[offset : offset + 16]
        dense, sparse = enc.encode_hybrid(batch)
        saved = []
        for label, vector, terms in zip(batch, dense, sparse, strict=True):
            vector = np.asarray(vector, dtype="<f4")
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or norm == 0:
                raise ValueError("Invalid concept embedding")
            vector = vector / norm
            sparse_norm = math.sqrt(sum(float(v) ** 2 for v in terms.values()))
            terms = {int(k): float(v) / sparse_norm for k, v in terms.items()} if sparse_norm else {}
            cached[label] = (vector, terms)
            if query is None:
                saved.append((model, label, vector.tobytes(), json.dumps(terms)))
        if saved:
            with library._connection(db, write=True, create=True) as conn:
                conn.executemany("INSERT OR REPLACE INTO wiki_concept_vectors VALUES(?,?,?,?)", saved)
    return cached


def _sparse_dot(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(value * b.get(term, 0) for term, value in a.items())


def _neighbors(catalog, vectors, query_labels, size):
    displays = [name for _, name, _ in catalog]
    tokens = [_tokens(label) for label in displays]
    if vectors:
        import numpy as np

        matrix = np.stack([vectors[label][0] for label in displays])
    else:
        postings = defaultdict(list)
        for idx, words in enumerate(tokens):
            for word in words:
                postings[word].append(idx)
    for start in range(0, len(query_labels), 32):
        check_cancelled()
        batch = query_labels[start : start + 32]
        if vectors:
            similarities = np.stack([vectors[name][0] for name in batch]) @ matrix.T
        for row, name in enumerate(batch):
            if vectors:
                # Bound the sparse rescoring cost while retaining strong lexical-only candidates.
                dense = similarities[row]
                count = min(len(displays), max(64, size * 8))
                candidates = np.argpartition(dense, -count)[-count:]
                terms = vectors[name][1]
                scores = (
                    (idx, 0.7 * float(dense[idx]) + 0.3 * _sparse_dot(terms, vectors[displays[idx]][1]))
                    for idx in candidates
                )
            else:
                words = _tokens(name)
                candidates = {idx for word in words for idx in postings.get(word, ())}
                scores = ((idx, _lexical(words, tokens[idx])) for idx in candidates)
            yield sorted(
                ((int(i), min(1.0, s)) for i, s in scores if s > 0), key=lambda v: (-v[1], catalog[v[0]][0])
            )[:size]


def suggest(db, label_type, label, limit=10):
    knowledge._alias_type(label_type)
    label = knowledge._text(label, "label", maximum=16000)
    library._integer(limit, "limit", 1, 100)
    with library._connection(db) as conn:
        catalog = _catalog(conn, label_type) if conn else []
        resolver = knowledge.label_resolver(conn)
    if not catalog:
        return {"candidates": [], "model": "lexical"}
    vectors = _vectors(db, [label] + [name for _, name, _ in catalog], query=label)
    buckets = [(catalog, None)]
    if vectors:
        buckets = [
            ([row for row in catalog if row[1] in vectors], vectors),
            ([row for row in catalog if row[1] not in vectors], None),
        ]
    key = resolver.key(label_type, label)
    result = []
    for bucket, model in buckets:
        if not bucket:
            continue
        for idx, score in next(_neighbors(bucket, model, [label], limit + 1)):
            candidate, name, count = bucket[idx]
            result.append(
                dict(
                    canonical=name,
                    canonical_key=candidate,
                    count=count,
                    score=round(score, 6),
                    model="dense+sparse" if model else "lexical",
                    decision="existing"
                    if candidate == key
                    else "high_similarity"
                    if model and score >= 0.88
                    else "review"
                    if score >= 0.75
                    else "related",
                )
            )
    result.sort(key=lambda v: (v["decision"] != "existing", -v["score"], v["canonical_key"]))
    return {
        "label_type": label_type,
        "label": label,
        "model": "dense+sparse" if vectors else "lexical",
        "candidates": result[:limit],
    }


def vocabulary(db, query, limit=25):
    """Query-conditioned canonical terminology for the next extraction pass."""
    query = library._text(query, "query")[:16000]
    data = {}
    for kind in knowledge.ALIAS_TYPES:
        result = suggest(db, kind, query, limit)
        data[kind + "s"] = [
            {
                "canonical": row["canonical"],
                "canonical_key": row["canonical_key"],
                "score": row["score"],
                "finding_count": row["count"],
            }
            for row in result["candidates"]
        ]
        data["model"] = result["model"]
    return data


def align(db, label_type, label, decision="auto", canonical=None):
    knowledge._alias_type(label_type)
    label = knowledge._text(label, "label")
    if decision not in {"auto", "equivalent", "subtopic_of", "distinct"}:
        raise ValueError("Unknown ontology decision")
    key = knowledge.label_key(label)
    with library._connection(db) as conn:
        labels = knowledge.label_resolver(conn)
        if labels.key(label_type, label) != key:
            return {"decision": "existing", "canonical": labels.display(label_type, label), "changed": False}
        catalog = _catalog(conn, label_type) if conn else []
        known = {k: name for k, name, count in catalog}
        reviewed = {}
        if conn and library._has_table(conn, "wiki_alignment_reviews"):
            for left, right, prior in conn.execute(
                "SELECT label_key,target_key,decision FROM wiki_alignment_reviews WHERE label_type=?",
                (label_type,),
            ):
                # Non-equivalence constrains both directions, including aliases added after the review.
                left = labels.key(label_type, left)
                right = labels.key(label_type, right)
                if key == left or key == right:
                    reviewed[right if key == left else left] = prior
    if decision == "auto":
        result = suggest(db, label_type, label, limit=5)
        candidates = [
            row
            for row in result["candidates"]
            if row["canonical_key"] != key
            and row["canonical_key"] not in reviewed
            and row["model"] == "dense+sparse"
        ]
        if not candidates or candidates[0]["score"] < 0.75 or result["model"] != "dense+sparse":
            return {"decision": "distinct", "changed": False}
        if candidates[0]["score"] < 0.88 or (
            len(candidates) > 1 and candidates[0]["score"] - candidates[1]["score"] < 0.02
        ):
            return {"decision": "review", "candidates": candidates, "changed": False}
        canonical = candidates[0]["canonical"]
        decision = "equivalent"
    target = labels.key(label_type, knowledge._text(canonical, "canonical"))
    if target == key or target not in known:
        raise ValueError("Alignment target must be a distinct existing concept of the same type")
    if decision == "equivalent":
        if target in reviewed:
            return {
                "decision": "review_conflict",
                "previous": reviewed[target],
                "canonical": known[target],
                "changed": False,
            }
        return {"decision": decision, **knowledge.add_alias(db, label_type, label, known[target])}
    with library._connection(db, write=True, create=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO wiki_alignment_reviews VALUES(?,?,?,?)",
            (label_type, key, target, decision),
        )
    return {"decision": decision, "canonical": known[target], "changed": reviewed.get(target) != decision}


def _partition(count, edges, resolution):
    if not edges:
        return list(range(count)), "isolated"
    try:
        private = embedding.semantic_home() / ("ontology-" + sys.implementation.cache_tag)
        if private.is_dir() and str(private) not in sys.path:
            sys.path.append(str(private))
        import igraph

        igraph.set_random_number_generator(random.Random(29))
        graph = igraph.Graph(n=count, edges=[(a, b) for a, b, _ in edges])
        parts = graph.community_leiden(
            objective_function="modularity",
            weights=[s for _, _, s in edges],
            resolution=resolution,
            n_iterations=4,
        )
        return list(parts.membership), "leiden"
    except ImportError:
        # Portable fallback, explicitly reported. Require direct similarity to each representative.
        adj = defaultdict(dict)
        for a, b, s in edges:
            adj[a][b] = adj[b][a] = s
        membership = [-1] * count
        for idx in sorted(range(count), key=lambda i: (-sum(adj[i].values()), i)):
            if membership[idx] == -1:
                membership[idx] = idx
                for other, s in adj[idx].items():
                    if membership[other] == -1 and s >= (0.78 if resolution >= 1 else 0.65):
                        membership[other] = idx
        return membership, "representative_neighbors"


def communities(db, label_type="problem", community=None, limit=40, offset=0):
    """Browse domain → community → canonical labels, retaining community/alias semantics."""
    knowledge._alias_type(label_type)
    knowledge._pagination(limit, offset)
    with library._connection(db) as conn:
        if not conn or not library._has_table(conn, "wiki_concepts"):
            return {"items": [], "total": 0, "next_offset": None}
        labels = {key: count for key, _, count in _catalog(conn, label_type)}
        active = [
            dict(row)
            for row in conn.execute(
                """SELECT canonical,label_key,community,domain,algorithm FROM wiki_concepts
               WHERE label_type=? AND (? IS NULL OR community=?) ORDER BY domain,community,label_key""",
                (label_type, community, community),
            )
            if row["label_key"] in labels
        ]
        if community is None:
            grouped = {}
            for row in active:
                group = grouped.setdefault(
                    row["community"],
                    {
                        "community": row["community"],
                        "domain": row["domain"],
                        "label_count": 0,
                        "finding_count": 0,
                        "algorithm": row["algorithm"],
                    },
                )
                group["label_count"] += 1
                group["finding_count"] += labels[row["label_key"]]
            result = sorted(grouped.values(), key=lambda r: (-r["finding_count"], r["community"]))
        else:
            result = sorted(
                ({**row, "finding_count": labels[row["label_key"]]} for row in active),
                key=lambda r: (-r["finding_count"], r["label_key"]),
            )
        return {
            "items": result[offset : offset + limit],
            "total": len(result),
            "next_offset": offset + limit if len(result) > offset + limit else None,
        }


def rebuild(db, label_type="problem", limit=12):
    knowledge._alias_type(label_type)
    library._integer(limit, "limit", 1, 100)
    with library._connection(db) as conn:
        catalog = _catalog(conn, label_type) if conn else []
    if not catalog:
        with library._connection(db, write=True) as conn:
            if conn and not _catalog(conn, label_type):
                conn.execute("DELETE FROM wiki_concepts WHERE label_type=?", (label_type,))
        return {"label_type": label_type, "labels": 0, "community_count": 0, "communities": []}
    names = [name for _, name, _ in catalog]
    vectors = _vectors(db, names)
    # Relative local neighborhoods allow related subtopics to cluster even when they are
    # distinct concepts. A reciprocal edge is harder for a single broad hub to attract.
    threshold = 0.35 if vectors else 0.65
    neighbors = [
        {j: score for j, score in hits if j != i and score >= threshold}
        for i, hits in enumerate(_neighbors(catalog, vectors, names, 9))
    ]
    weighted = [
        (i, j, (score + neighbors[j][i]) / 2)
        for i, links in enumerate(neighbors)
        for j, score in links.items()
        if i < j and i in neighbors[j]
    ]
    groups, algorithm = _partition(len(catalog), weighted, 1.2)
    domains, _ = _partition(len(catalog), weighted, 0.55)

    def leaders(parts):
        result = {}

        def rank(index):
            return -catalog[index][2], len(names[index]), catalog[index][0]

        for i, group in enumerate(parts):
            previous = result.get(group)
            if previous is None or rank(i) < rank(previous):
                result[group] = i
        return result

    exemplars, broad = leaders(groups), leaders(domains)
    rows = [
        (
            label_type,
            key,
            name,
            names[exemplars[groups[i]]],
            names[broad[domains[exemplars[groups[i]]]]],
            algorithm,
        )
        for i, (key, name, _) in enumerate(catalog)
    ]
    with library._connection(db, write=True, create=True) as conn:
        if catalog != _catalog(conn, label_type):
            raise ValueError("Published labels changed during clustering; rerun to publish this vocabulary.")
        conn.execute("DELETE FROM wiki_concepts WHERE label_type=?", (label_type,))
        conn.executemany("INSERT INTO wiki_concepts VALUES(?,?,?,?,?,?)", rows)
    clusters = Counter(row[3] for row in rows)
    return {
        "label_type": label_type,
        "labels": len(catalog),
        "community_count": len(clusters),
        "algorithm": algorithm,
        "model": "dense+sparse" if vectors else "lexical",
        "communities": [dict(canonical=n, members=k) for n, k in clusters.most_common(limit)],
    }


if __name__ == "__main__":
    import argparse
    import subprocess

    parser = argparse.ArgumentParser(description="Install the optional Leiden backend for this worker.")
    parser.add_argument("--setup", action="store_true", required=True)
    parser.parse_args()
    destination = embedding.semantic_home() / ("ontology-" + sys.implementation.cache_tag)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--only-binary=:all:",
            "--target",
            str(destination),
            "igraph==0.11.9",
            "texttable==1.7.4",
        ],
        check=True,
    )
    print(destination)
