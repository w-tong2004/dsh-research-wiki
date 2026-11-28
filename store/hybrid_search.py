"""Fuse typed BGE and PPR candidates and return verifiable local source anchors."""

from collections import defaultdict
import json

from . import embedding, graph_search, hybrid_index, library, revisions, vector_search

_WEIGHTS = {
    "document": 0.6,
    "dense_card": 1.0,
    "dense_span": 1.0,
    "learned_sparse": 0.9,
    "graph": 0.8,
    "keyword": 0.8,
}
_LEVELS = ("L0_doc", "L1_card", "L2_span")


def _key(hit):
    return (
        hit["source_id"],
        hit["digest"],
        hit["granularity"],
        hit["target_kind"],
        hit["ref_id"],
    )


def _row(
    conn, sid, digest, level, kind, ref, text, start, stop, section=None, *, card=None
):
    if start is not None and (
        type(start) is not int or type(stop) is not int or not 0 <= start < stop
    ):
        return None
    src = conn.execute(
        """SELECT source_id,digest,kind,title,status,
        CASE WHEN ? IS NOT NULL THEN substr(content,?+1,?) END quote
        FROM sources WHERE source_id=? AND digest=?""",
        (start, start, (stop - start) if start is not None else 0, sid, digest),
    ).fetchone()
    if src is None:
        return None
    if level == 1:
        if card is None:
            card = next(
                hybrid_index._cards(
                    conn, sid, digest, src["status"], target=kind, ref_id=ref
                ),
                None,
            )
        if card is None or (card.start, card.end, card.text) != (start, stop, text):
            return None
    info = dict(src)
    quote = info.pop("quote")
    if start is not None and (
        not quote or len(quote) != stop - start or (level == 2 and quote != text)
    ):
        return None
    page = (
        revisions.page_at(library._ranges(conn, sid, digest), start)
        if start is not None
        else None
    )
    info.update(
        granularity=_LEVELS[level],
        target_kind=kind,
        ref_id=str(ref),
        passage=text,
        evidence_quote=quote,
        evidence_start=start,
        evidence_end=stop,
        evidence_page=page,
        evidence_page_verified=page is not None,
        section=None,
    )
    if section is not None:
        node = conn.execute(
            """SELECT ordinal,parent_ordinal,title,start,end FROM source_sections
            WHERE source_id=? AND digest=? AND ordinal=?""",
            (sid, digest, section),
        ).fetchone()
        if node:
            parent = dict(node)
            at = max(node["start"], (start or node["start"]) - 180)
            length = max(0, min(node["end"] - at, 1200))
            parent["context_start"] = at
            parent["context"] = conn.execute(
                "SELECT substr(content,?,?) FROM sources WHERE source_id=?",
                (at + 1, length, sid),
            ).fetchone()[0]
            info["section"] = parent
    return info


def _keywords(conn, query, pool, paper_only, source_id):
    rank = library._ranker(query)
    conn.create_function("bge_lex", 2, rank, deterministic=True)
    rows = conn.execute(
        """SELECT source_id,digest,title,kind,instr(lower(content),lower(?)) p,
        bge_lex(title,CASE WHEN status='ready' THEN summary ELSE '' END) score FROM sources
        WHERE (?=0 OR kind='paper') AND (? IS NULL OR source_id=?)
        AND (p>0 OR score>0) ORDER BY (p>0) DESC,score DESC,source_id LIMIT ?""",
        (query, paper_only, source_id, source_id, pool),
    )
    results = []
    for r in rows:
        if r["p"]:
            start = max(0, r["p"] - 1 - 90)
            quote = conn.execute(
                "SELECT substr(content,?,?) FROM sources WHERE source_id=?",
                (start + 1, len(query) + 250, r["source_id"]),
            ).fetchone()[0]
            hit = _row(
                conn,
                r["source_id"],
                r["digest"],
                2,
                "source",
                start,
                quote,
                start,
                start + len(quote),
            )
        else:
            hit = _row(
                conn,
                r["source_id"],
                r["digest"],
                0,
                "source",
                r["source_id"],
                r["title"],
                None,
                None,
            )
        if hit:
            results.append(hit)
    return results


def _indexed(conn, model, vector, sparse, pool, paper_only, source_id):
    if source_id is None:
        dense, backend = vector_search.nearest(conn, model, vector, pool, paper_only)
    else:
        import numpy as np

        q = np.asarray(vector, dtype="<f4")
        buckets = defaultdict(list)
        for cid, level, blob in conn.execute(
            """SELECT c.chunk_id,c.level,c.vector FROM bge_chunks c JOIN sources s
                USING(source_id) WHERE model=? AND c.source_id=? AND (?=0 OR s.kind='paper')""",
            (model, source_id, paper_only),
        ):
            score = float(np.dot(q, np.frombuffer(blob, dtype="<f4")))
            if score > 0:
                buckets[level].append((-score, cid))
        dense = {i: [c for _, c in sorted(buckets[i])[:pool]] for i in range(3)}
        backend = "source-scoped"
    ids = dict(
        zip(("document", "dense_card", "dense_span"), (dense[i] for i in range(3)))
    )
    # json_each uses only one bound variable even for very long tokenized queries.
    ids["learned_sparse"] = [
        r[0]
        for r in conn.execute(
            """SELECT p.chunk_id,sum(p.weight*q.value) score
        FROM json_each(?) q JOIN bge_sparse_postings p ON p.token_id=cast(q.key AS INTEGER)
        JOIN bge_chunks c USING(chunk_id) JOIN sources s ON s.source_id=c.source_id
        WHERE c.model=? AND (?=0 OR s.kind='paper') AND (? IS NULL OR c.source_id=?)
        GROUP BY p.chunk_id ORDER BY score DESC,p.chunk_id LIMIT ?""",
            (json.dumps(sparse), model, paper_only, source_id, source_id, pool),
        )
    ]
    unique = sorted({cid for branch in ids.values() for cid in branch})
    by_id = {}
    for cid in unique:
        r = conn.execute(
            """SELECT source_id,digest,level,target_kind,ref_id,passage,start_offset,end_offset,section_id
            FROM bge_chunks WHERE chunk_id=? AND model=?""",
            (cid, model),
        ).fetchone()
        if r is not None:
            by_id[cid] = _row(conn, *r)
    return {
        branch: [by_id[c] for c in values if by_id.get(c)]
        for branch, values in ids.items()
    }, backend


def search(
    db,
    query,
    limit=12,
    *,
    encoder=None,
    graph_rank=None,
    rerank=True,
    paper_only=False,
    source_id=None,
):
    query = library._text(query, "query").strip()
    if len(query) > 2000:
        raise ValueError("query must be at most 2000 characters")
    library._integer(limit, "limit", 1, 50)
    if source_id is not None:
        source_id = library._text(source_id, "source_id")
    details = []
    branches, backend, ranker_name = {}, None, None
    model = None
    pool = max(limit, 40)
    with library._connection(db) as conn:
        cover = hybrid_index.coverage(conn, None)
    if not cover["total_sources"]:
        return {
            "hits": [],
            "channels": [],
            "coverage": cover,
            "detail": "库中没有来源。",
            "model": None,
            "backend": None,
            "reranker": None,
            "semantic_available": False,
        }
    try:
        encoder = encoder or embedding.get_encoder()
        model = hybrid_index.key(encoder)
    except embedding.EmbeddingUnavailable as exc:
        details.append(str(exc))
    with library._connection(db) as conn:
        cover = hybrid_index.coverage(conn, model)
        if cover["indexed_passages"]:
            try:
                vectors, maps = encoder.encode_hybrid([query])
                branches, backend = _indexed(
                    conn, model, vectors[0], maps[0], pool, paper_only, source_id
                )
            except embedding.EmbeddingUnavailable as exc:
                details.append(str(exc))
        if not cover["complete"] or backend is None or source_id is not None:
            branches["keyword"] = _keywords(conn, query, pool, paper_only, source_id)
        else:
            # Keep literal identifiers discoverable even when a learned token gets zero weight.
            literal = []
            for item in library.raw_search(db, query, pool):
                sid = item["source_id"]
                if (paper_only and item["kind"] != "paper") or (
                    source_id and sid != source_id
                ):
                    continue
                start = item["match_offset"]
                hit = _row(
                    conn,
                    sid,
                    item["digest"],
                    2,
                    "source",
                    start,
                    query,
                    start,
                    start + len(query),
                )
                if hit:
                    literal.append(hit)
            if literal:
                branches["keyword"] = literal
        # PPR can expand a dense entry match even across query languages.
        if graph_rank is None:
            seeds = [
                {
                    "source_id": h["source_id"],
                    "digest": h["digest"],
                    "ordinal": int(h["ref_id"]),
                }
                for h in branches.get("dense_card", [])
                if h["target_kind"] == "entry"
            ]
            graph = graph_search.search(db, query, pool, seed_entries=seeds[:12])
        else:
            graph = graph_rank(db, query, pool) if callable(graph_rank) else graph_rank
        graph_hits = []
        for bucket in ("entries", "cards"):
            for item in graph.get(bucket, []):
                sid, digest = item["source_id"], item["digest"]
                if source_id is not None and sid != source_id:
                    continue
                kind = "entry" if bucket == "entries" else item["type"]
                ref = item["ordinal"] if bucket == "entries" else item["card_id"]
                quote = item.get(
                    "evidence" if bucket == "entries" else "evidence_quote"
                )
                if not quote or kind not in {"entry", "experience", "exemplar"}:
                    continue
                # PPR may have run on a later WAL snapshot. Resolve the actual card,
                # match its original quote and keep its current status in this reader.
                card = next(
                    hybrid_index._cards(
                        conn, sid, digest, "ready", target=kind, ref_id=ref
                    ),
                    None,
                )
                if not card or card.start != item["evidence_start"]:
                    continue
                hit = _row(
                    conn,
                    sid,
                    digest,
                    1,
                    kind,
                    ref,
                    card.text,
                    card.start,
                    card.end,
                    card=card,
                )
                if (
                    hit
                    and hit["evidence_quote"] == quote
                    and (not paper_only or hit["kind"] == "paper")
                ):
                    hit["path"] = item.get("path", [])
                    graph_hits.append(hit)
        branches["graph"] = graph_hits
        scores, candidates, matches = defaultdict(float), {}, defaultdict(list)
        for branch, hits in branches.items():
            for position, hit in enumerate(hits, 1):
                ident = _key(hit)
                scores[ident] += _WEIGHTS[branch] / (60 + position)
                matches[ident].append(branch)
                if ident not in candidates:
                    candidates[ident] = hit
                if hit.get("path"):
                    candidates[ident]["path"] = hit["path"]
        ordered = sorted(scores, key=lambda i: (-scores[i], i))
        published = library._published_sources(conn)
        for ident in ordered:
            hit = candidates[ident]
            hit["rrf_score"] = scores[ident]
            hit["match"] = matches[ident]
            hit["rerank_logit"] = None
            published_row = conn.execute(
                f"SELECT pending_update FROM {published} WHERE source_id=?",
                (hit["source_id"],),
            ).fetchone()
            hit["pending_update"] = bool(published_row and published_row[0])
    if rerank and ordered and model:
        try:
            ranker = embedding.get_reranker() if rerank is True else rerank
            top = ordered[:20]
            logits = ranker.score(query, [candidates[k]["passage"] for k in top])
            if len(logits) != len(top):
                raise ValueError("Incomplete reranker output")
            for k, value in zip(top, logits):
                candidates[k]["rerank_logit"] = value
            ordered[: len(top)] = sorted(
                top, key=lambda k: (-candidates[k]["rerank_logit"], -scores[k], k)
            )
            ranker_name = ranker.model_id
        except embedding.EmbeddingUnavailable as exc:
            details.append(str(exc))
    if model and not cover["complete"]:
        details.append("混合索引尚未覆盖全部来源，可运行 build_index 继续。")
    picked, seen = [], set()
    for k in ordered:
        if paper_only and k[0] in seen:
            continue
        seen.add(k[0])
        picked.append(candidates[k])
        if len(picked) >= limit:
            break
    return {
        "hits": picked,
        "channels": [b for b, h in branches.items() if h],
        "coverage": cover,
        "detail": " ".join(details),
        "model": encoder.model_id if model else None,
        "semantic_available": backend is not None,
        "backend": backend,
        "reranker": ranker_name,
    }
