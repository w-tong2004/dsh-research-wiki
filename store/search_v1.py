"""One read-only search across sources, evidence, successful experience, and local projects."""

import heapq
import json
import re
import struct
from collections import defaultdict

from . import embedding, keyword_index, library, search_records as records
from . import search_index as index
from .cancellation import check_cancelled

build_index = index.build_index
index_status = index.index_status
rollback_index = index.rollback_index


def _candidates(main, query, terms, catalogue):
    if not keyword_index.available(main):
        return None
    match = keyword_index.match_expression([query, *terms])
    if match is None:
        return None
    ids = {r[0] for r in main.execute("""SELECT source_id FROM sources WHERE rowid IN
        (SELECT rowid FROM wiki_raw_fts WHERE wiki_raw_fts MATCH ?) UNION
        SELECT source_id FROM entries WHERE rowid IN (SELECT rowid FROM wiki_entry_fts WHERE wiki_entry_fts MATCH ?)""",
        (match, match))}
    if library._has_table(main, "agent_experiences"):
        ids.update(r[0] for r in main.execute("SELECT DISTINCT source_id FROM agent_experiences WHERE exp_kind='skill' AND status='active'"))
    # Raw FTS covers current text. Staged replacements expose the previous published text.
    ids.update(sid for sid, row in catalogue.items() if row["pending_update"])
    return ids


def _literal_record(main, src, content, left, right):
    ranges = library._ranges(main, src["source_id"], src["digest"])
    page = next(((a, b) for _, a, b in ranges if a <= left < right <= b), None)
    lo, hi = page or (0, len(content))
    start, end = max(lo, left - 110), min(hi, right + 180)
    quote = content[start:end]
    return records.Record("passage", str(start), quote, start, end, quote)


_IDENTIFIER = re.compile(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*")


def _named_papers(catalogue, query):
    """Recognize rare method/benchmark identifiers in actual paper titles, using no paper-specific dictionary."""
    words = set(_IDENTIFIER.findall(query))
    if not words:
        return set()
    matches = defaultdict(set)
    for sid, src in catalogue.items():
        if src["kind"] != "paper":
            continue
        title = src["title"]
        tokens = {t.casefold():t for t in _IDENTIFIER.findall(title)}
        for word in words:
            token = tokens.get(word.casefold())
            if not token or len(token) < 3 or token.isdigit():
                continue
            distinct = token.isupper() or re.search(r"[a-z][A-Z]|[A-Za-z][0-9]|[0-9][A-Za-z]", token)
            named_prefix = bool(re.match(re.escape(token) + r"\s*[:：]", title, re.I))
            if distinct or named_prefix:
                matches[word].add(sid)
    return {sid for group in matches.values() if len(group) <= 3 for sid in group}


def _lexical(main, catalogue, query, scope, source_id, members, exact, pool):
    terms = [] if exact else sorted(library._query_terms(library._normalize(query)), key=lambda t: (-len(t), t))
    candidates = _candidates(main, query, terms, catalogue)
    full = re.compile(re.escape(query), 0 if exact else re.IGNORECASE)
    any_term = re.compile("|".join(re.escape(t) for t in terms), re.IGNORECASE) if terms else None
    def quality(text):
        return 20 * bool(full.search(text)) + (sum(t in text.casefold() for t in terms) if terms else 0)
    def ranked():
        for sid, src in catalogue.items():
            check_cancelled()
            allowed_raw = records.eligible(src, scope, "passage", source_id, members)
            allowed_cards = records.eligible(src, scope, "experience", source_id, members)
            if not (allowed_raw or allowed_cards):
                continue
            title = "\n".join(filter(None, (src["title"], src["summary"])))
            title_score = quality(title) if allowed_raw else 0
            if exact and allowed_raw:
                if query == sid:
                    title_score = 1002
                elif query == src["title"]:
                    title_score = 1001
            if title_score:
                yield title_score, sid, records.Record("title", sid, title)
            if candidates is not None and sid not in candidates:
                continue
            content = records.content_of(main, src)
            if allowed_raw:
                match = full.search(content) or (any_term.search(content) if any_term else None)
                if match:
                    span = _literal_record(main, src, content, *match.span())
                    yield quality(span.text) + 2, sid, span
            for card in records._card_records(main, src, content):
                if records.eligible(src, scope, card.target, source_id, members):
                    score = quality(card.text)
                    if exact and card.target == "experience" and query in (card.ref, "wiki://skill/" + card.ref):
                        score = 1002
                    if score:
                        yield score + 3, sid, card
    return heapq.nsmallest(pool, ranked(), key=lambda item: (-item[0], item[1], item[2].target, item[2].ref))


def _dense(side, active, main, catalogue, encoder, query, scope, source_id, members, pool):
    gen = active["id"]
    valid = {sid for sid, state in index.states(side, gen).items()
             if sid in catalogue and state[0] == catalogue[sid]["stamp"] and state[3]}
    raw = [sid for sid in sorted(valid) if records.eligible(catalogue[sid], scope, "passage", source_id, members)]
    cards = [sid for sid in sorted(valid) if records.eligible(catalogue[sid], scope, "experience", source_id, members)]
    if not (raw or cards):
        return []
    vector = index.vectors(encoder, [query], query=True)[0]
    cursor = side.execute("""SELECT sid,target,ref,vector FROM chunks WHERE generation=? AND (
        (target!='experience' AND sid IN (SELECT value FROM json_each(?))) OR
        (target='experience' AND sid IN (SELECT value FROM json_each(?))))""", (gen, json.dumps(raw), json.dumps(cards)))
    try:
        import numpy as np
    except ImportError:
        np = None
    values = np.frombuffer(vector, "<f4") if np is not None else struct.unpack(f"<{encoder.dimension}f", vector)
    def ranked():
        while rows := cursor.fetchmany(256):
            check_cancelled()
            if np is not None:
                matrix = np.frombuffer(b"".join(r["vector"] for r in rows), "<f4").reshape(-1, encoder.dimension)
                scores = np.einsum("ij,j->i", matrix, values)
            else:
                scores = [sum(v * w for v, w in zip(struct.unpack(f"<{encoder.dimension}f", r["vector"]), values)) for r in rows]
            for row, score in zip(rows, scores):
                if score > 0:
                    yield (-float(score), row["sid"], row["target"], row["ref"])
    # Dense passage counts dwarf structured evidence. Keep a pool for each result type
    # so a short, reviewed card cannot be buried by dozens of neighboring raw passages.
    groups = defaultdict(list)
    for row in ranked():
        group = groups[row[2]]
        group.append(row)
        if len(group) >= pool * 2:
            group[:] = heapq.nsmallest(pool, group)
    best = sorted(item for group in groups.values() for item in heapq.nsmallest(pool, group))
    results = []
    for score, sid, target, ref in best:
        row = side.execute("SELECT * FROM chunks WHERE generation=? AND sid=? AND target=? AND ref=?",
                           (gen, sid, target, ref)).fetchone()
        record = records.Record(target, ref, row["text"], row["start"], row["end"], row["quote"], row["review"])
        results.append((-score, sid, record))
    return results


def _topics(main, query, topic_id, exact):
    if not library._has_table(main, "ccfa_projects"):
        return []
    rank = library._ranker(query)
    hits = []
    for row in main.execute("SELECT project_id,title,public_terms FROM ccfa_projects WHERE ? IS NULL OR project_id=?", (topic_id, topic_id)):
        ident, title, terms = row
        text = "\n".join([title, *json.loads(terms)])
        score = int(query in text or query in ident) if exact else rank(ident, text)
        if score:
            hits.append((score, dict(kind="topic", title=title, passage=text, project_id=ident, source_id=None,
                                     target_kind="topic", ref_id=ident, digest=None, evidence_start=None,
                                     evidence_end=None, evidence_quote=None, evidence_page=None,
                                     evidence_page_verified=False, match=["keyword"])))
    return sorted(hits, key=lambda x: (-x[0], x[1]["project_id"]))


def _rank_evidence(query, catalogue, lists, limit, rerank, result):
    scores, found, matches = {}, {}, {}
    pools = defaultdict(list)
    for channel, candidates in lists:
        if candidates:
            result["channels"].append(channel)
        for rank, (quality, sid, record) in enumerate(candidates, 1):
            key = (sid, record.target, record.ref)
            contribution = (1.25 if channel == "dense" else 1.) / (30 + rank)
            scores[key] = scores.get(key, 0) + contribution
            found[key] = record
            matches.setdefault(key, []).append(channel)
            pools[(channel, record.target)].append(key)
    order = sorted(scores, key=lambda k: (-scores[k], k))
    if not rerank or not result["semantic_available"] or not order:
        return order, scores, found, matches
    try:
        model = embedding.get_reranker() if rerank is True else rerank
        groups = [pools[(channel, target)] for channel in ("dense","keyword")
                  for target in ("experience","entry","passage") if pools.get((channel, target))]
        selected = list(dict.fromkeys([group[depth] for depth in range(4)
                                       for group in groups if depth < len(group)]))
        # Give verified evidence a place before source-title candidates. Strictly bound
        # cross-encoder calls, even if an API client asks for several pages of results.
        budget = min(22, max(14, limit * 2))
        window = list(dict.fromkeys([*selected, *order]))[:budget]
        texts = [catalogue[key[0]]["title"]+"\n"+found[key].text for key in window]
        logits = model.score(query, texts)
        if len(logits) != len(window):
            raise ValueError("Incomplete reranker output")
        reranked = sorted(zip(window, logits), key=lambda pair: (-float(pair[1]), -scores[pair[0]]))
        window_set = set(window)
        order = [k for k, score in reranked] + [k for k in order if k not in window_set]
        result["reranker"] = model.model_id
    except embedding.EmbeddingUnavailable as exc:
        result["detail"] = (result["detail"] + " " + str(exc)).strip()
    return order, scores, found, matches


def search(db, query, limit=12, *, scope="all", mode="hybrid", source_id=None, topic_id=None, encoder=None, rerank=None):
    query = library._text(query, "query").strip()
    limit = library._integer(limit, "limit", 1, 100)
    if len(query) > 2000:
        raise ValueError("query must be at most 2000 characters")
    aliases = {"papers":"paper", "notes":"note", "experiences":"experience", "topics":"topic", "project":"topic"}
    scope = aliases.get(scope, scope)
    if scope not in ("all", "paper", "note", "experience", "topic") or mode not in ("hybrid", "keyword", "exact"):
        raise ValueError("Unknown search scope or mode")
    for name, value in (("source_id", source_id), ("topic_id", topic_id)):
        if value is not None:
            library._text(value, name)
    pool = max(40, 3 * limit)
    with library._connection(db) as main, index.readable(db) as (side, index_error):
        catalogue = records.catalogue(main)
        status = index.status_snapshot(side, main, catalogue)
        result = dict(hits=[], channels=[], coverage=status, answer_status="not_assessed", model=None, backend=None,
                      semantic_available=False, detail="", reranker=None)
        if main is None:
            return result
        topics = _topics(main, query, topic_id, mode == "exact") if scope in ("all", "topic") and not source_id else []
        if scope == "topic":
            result["hits"] = [hit for _, hit in topics[:limit]]
            result["channels"] = ["keyword"] if topics else []
            return result
        members = records.scopes(main, topic_id)
        named = _named_papers(catalogue, query) if scope in ("all","paper") and mode == "hybrid" and not source_id else set()
        focused = {sid:src for sid,src in catalogue.items() if sid in named and
                   (members is None or (sid,src["digest"]) in members)}
        candidates = focused or catalogue
        lexical = _lexical(main, candidates, query, scope, source_id, members, mode == "exact", pool)
        lists = [("keyword", lexical)]
        active = index._generation(side, "active")
        if mode == "hybrid" and active and status["active_generation"] is not None:
            try:
                if rerank is None:
                    rerank = encoder is None
                encoder = encoder or embedding.get_encoder()
                if index._matches(active, records.library_identity(main), encoder):
                    dense = _dense(side, active, main, candidates, encoder, query, scope, source_id, members, pool)
                    lists.append(("dense", dense))
                    result.update(model=encoder.model_id, backend="sqlite-dense", semantic_available=True)
                else:
                    result["detail"] = "当前编码模型与已发布索引不匹配，已按关键词检索。"
            except embedding.EmbeddingUnavailable as exc:
                result["detail"] = str(exc)
        elif mode == "hybrid" and catalogue:
            result["detail"] = ("语义索引不可用：" + index_error if index_error else "语义索引尚未发布") + "，已按关键词检索。"
        order, scores, found, matches = _rank_evidence(query, catalogue, lists, limit, rerank, result)
        ranked = []
        for key in order:
            hit = records.hit(main, catalogue[key[0]], found[key])
            if hit is None:
                continue
            hit.update(rrf_score=scores[key], match=matches[key])
            ranked.append(hit)
            if len(ranked) == limit:
                break
        for rank, (_, item) in enumerate(topics[:limit], 1):
            item["rrf_score"] = 1 / (30 + rank)
            if query.casefold() in (item["project_id"].casefold(), item["title"].casefold()):
                ranked.insert(0, item)
            else:
                ranked.append(item)
        if topics and "keyword" not in result["channels"]:
            result["channels"].append("keyword")
        result["hits"] = ranked[:limit]
        return result


def discover(db, query, limit=12, *, encoder=None):
    library._integer(limit, "limit", 1, 50)
    result = search(db, query, min(100, limit * 4), scope="paper", encoder=encoder)
    papers, seen = [], set()
    for row in result["hits"]:
        if row["source_id"] in seen:
            continue
        seen.add(row["source_id"])
        hit = dict(row)
        hit["match"] = list(hit["match"])
        if "dense" in hit["match"]:
            hit["match"].append("semantic")
        if hit["evidence_quote"]:
            hit["passage"] = hit["evidence_quote"]
        hit["similarity"] = None
        papers.append(hit)
        if len(papers) == limit:
            break
    return {**result, "papers": papers, "indexed_this_call": 0}
