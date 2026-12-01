"""One read-only search across sources, evidence, successful experience, and local projects."""

import heapq
import json
import re
import struct
from collections import defaultdict

from . import embedding, keyword_index, library, reading_search, search_records as records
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
    ranges = records.page_ranges(main, src)
    page = next(((a, b) for _, a, b in ranges if a <= left < right <= b), None)
    lo, hi = page or (0, len(content))
    start, end = max(lo, left - 110), min(hi, right + 180)
    quote = content[start:end]
    return records.Record("passage", str(start), quote, start, end, quote)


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
            if candidates is not None and sid not in candidates and not src.get("snapshot_table"):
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
    paper_entries = defaultdict(list)
    for row in ranked():
        group = groups[row[2]]
        group.append(row)
        if len(group) >= pool * 2:
            group[:] = heapq.nsmallest(pool, group)
        if row[2] == "entry":
            nearest = paper_entries[row[1]]
            nearest.append(row)
            if len(nearest) > 4:
                nearest[:] = heapq.nsmallest(2, nearest)
    best = {item for group in groups.values() for item in heapq.nsmallest(pool, group)}
    # A paper title can match before any one of its individual findings clears the
    # global cutoff. Reuse scores already computed in this pass to bring its strongest
    # anchored findings into consideration.
    for _, sid, _, _ in heapq.nsmallest(8, groups["title"]):
        best.update(heapq.nsmallest(2, paper_entries[sid]))
    results = []
    for score, sid, target, ref in sorted(best):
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


def _cross_source_window(pools, found, query, limit):
    """Nominate papers independently by title, finding and passage, then rank their evidence."""
    channels = (("dense","entry",1.15), ("dense","passage",0.75), ("dense","title",1.1),
                ("keyword","entry",0.8), ("keyword","title",0.55))
    source_score = defaultdict(float)
    evidence_score = defaultdict(float)
    for channel, target, weight in channels:
        seen = set()
        for rank,key in enumerate(pools[channel,target],1):
            sid = key[0]
            if sid not in seen:
                source_score[sid] += weight / (5 + rank)
                seen.add(sid)
            if target == "entry":
                evidence_score[key] += weight / (7 + rank)
    papers = sorted(source_score,key=lambda sid:(-source_score[sid],sid))
    per_paper = defaultdict(list)
    for key in sorted(evidence_score,key=lambda k:(-evidence_score[k],k)):
        per_paper[key[0]].append(key)
    ranked = sorted(evidence_score,key=lambda k:(-(evidence_score[k]+0.28*source_score[k[0]]),k))
    def nominate():
        for sid in papers[:6]:
            if per_paper[sid]:
                yield per_paper[sid][0]
        yield from pools["dense","experience"][:2]
        yield from pools["keyword","experience"][:2]
        yield from ranked[:9]
        yield from pools["dense","passage"][:3]
        yield from pools["keyword","entry"][:4]
        for sid in papers[:5]:
            yield from per_paper[sid][1:2]
        yield from pools["dense","entry"]
        yield from pools["dense","passage"]
    budget = min(28, max(18, limit * 2))
    window = list(dict.fromkeys(nominate()))[:budget]
    # Unreviewed sources can contain the verbatim query but have no findings to
    # nominate. Keep direct text matches in the reranker when semantic neighbors
    # fill the window. All displayed hits still pass the original-text check.
    needle = query.casefold()
    literal = [key for key in pools["keyword", "passage"]
               if key not in window and needle in (found[key].quote or "").casefold()][:2]
    return [*literal, *window][:budget]


def _rank_evidence(query, catalogue, lists, limit, rerank, result, broad=False, reading=None):
    scores, found, matches = {}, {}, {}
    pools = defaultdict(list)
    for channel, candidates in lists:
        if candidates:
            result["channels"].append(channel)
        for rank, (quality, sid, record) in enumerate(candidates, 1):
            key = (sid, record.target, record.ref)
            contribution = (1.25 if channel == "dense" else 1.) / (30 + rank)
            scores[key] = scores.get(key, 0) + contribution
            if key not in found:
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
        if broad:
            window = _cross_source_window(pools, found, query, limit) or window
        if reading:
            queues = [pools["outline","passage"][:9],pools["dense","passage"][:7],
                      pools["dense","entry"][:5],pools["keyword","entry"][:3]]
            nominated = [q[i] for i in range(9) for q in queues if i<len(q)]
            window = []
            for key in dict.fromkeys([*nominated,*order]):
                if any(key[0]==k[0] and reading_search.overlap(found[key],found[k]) for k in window):
                    continue
                window.append(key)
                if len(window)>=min(26,max(19,limit*2)): break
        texts = [catalogue[key[0]]["title"]+"\n"+found[key].text for key in window]
        if broad:
            # A finding's leading claim and its original quote are independently useful.
            # Bound long excerpts so cross-paper evidence selection remains interactive.
            texts = [catalogue[key[0]]["title"][:140]+"\n"+found[key].text[:520] for key in window]
        if reading:
            texts = [found[key].text[:940] for key in window]
        logits = model.score(reading.for_model() if reading else query, texts)
        if len(logits) != len(window):
            raise ValueError("Incomplete reranker output")
        reranked = sorted(zip(window, logits), key=lambda pair: (-float(pair[1]), -scores[pair[0]]))
        window_set = set(window)
        semantic_order = [k for k, score in reranked]
        if reading and pools["outline","passage"]:
            # Retain a direct text/outline match alongside semantic results. A general
            # similarity model often ranks an abstract above the requested table or section.
            direct = pools["outline","passage"][:2 if reading.section or reading.navigational() else 1]
            semantic_order = list(dict.fromkeys([semantic_order[0],direct[0],*semantic_order[1:3],*direct[1:],*semantic_order[3:]]))
        order = semantic_order + [k for k in order if k not in window_set and k not in semantic_order]
        result["reranker"] = model.model_id
    except embedding.EmbeddingUnavailable as exc:
        result["detail"] = (result["detail"] + " " + str(exc)).strip()
    return order, scores, found, matches


def search(db, query, limit=12, *, scope="all", mode="hybrid", source_id=None, digest=None, topic_id=None, encoder=None, rerank=None):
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
    if digest is not None:
        if not source_id:
            raise ValueError("digest requires source_id")
        digest = library._digest(digest)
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
        if digest and members is not None and (source_id,digest) not in members:
            result["detail"] = "指定的资料版本未选入当前课题。"
            return result
        pins = {(source_id,digest)} if digest else members
        catalogue, unavailable = records.select_revisions(main,catalogue,pins)
        if digest and source_id in unavailable:
            result["detail"] = "所选资料版本已不可用。"
            return result
        named, question = reading_search.source_mentions(catalogue,query,scope) if (
            scope in ("all","paper") and mode == "hybrid" and not source_id) else (set(),query)
        if named and scope=="all" and reading_search.READING_NOTE.search(query) and library._has_table(main,"paper_discussions"):
            named.update(row[0] for row in main.execute(
                "SELECT d.note_id FROM paper_discussions d WHERE d.paper_id IN (SELECT value FROM json_each(?))",
                (json.dumps(sorted(named)),)))
        focused = {sid:src for sid,src in catalogue.items() if sid in named and
                   (members is None or (sid,src["digest"]) in members)}
        if named and members is not None and not focused:
            result["detail"] = "指定的论文版本未选入当前课题。"
            return result
        candidates = focused if named else catalogue
        reading_sources=focused
        if mode=="hybrid" and source_id in catalogue and records.eligible(catalogue[source_id],scope,"passage",source_id,members):
            reading_sources={source_id:catalogue[source_id]}
        plan=reading_search.ReadingQuestion.parse(question) if reading_sources else None
        # Broad requests like "how does this paper work" benefit from the original
        # title and reviewed findings. Use question-only ranking for directed readings.
        reading = plan if plan and plan.directed() else None
        broad = not focused and not source_id and scope in ("all","paper","note") and mode == "hybrid" and len(candidates)>1
        model_query = reading.for_model() if reading else reading_search.diagnostic_query(query) if broad else query
        if pins:
            candidates = {sid:src for sid,src in candidates.items()
                          if (sid,src["digest"]) in pins and (not source_id or sid==source_id)}
        snapshots = any(src.get("snapshot_table") for src in candidates.values()) if pins else False
        lexical = _lexical(main, candidates, question if reading else query, scope, source_id, members, mode == "exact", max(pool,100) if broad else pool)
        lists = [("keyword", lexical)]
        section_bounds = {}
        section_detail = ""
        if reading:
            outlined, section_bounds, located = reading_search.structural(main,reading_sources,reading)
            lists.append(("outline",outlined[:pool]))
            missing = [n for n in reading.sections if n not in located]
            if missing:
                section_detail = "在所选资料的原文目录中未找到第 "+"、".join(missing)+" 节。"
            if reading.sections and not located:
                result["detail"] = section_detail
                return result
        active = index._generation(side, "active")
        entirely_snapshots = snapshots and all(src.get("snapshot_table") for src in candidates.values())
        if mode == "hybrid" and active and status["active_generation"] is not None and not entirely_snapshots:
            try:
                if rerank is None:
                    rerank = encoder is None
                encoder = encoder or embedding.get_encoder()
                if index._matches(active, records.library_identity(main), encoder):
                    dense = _dense(side, active, main, candidates, encoder, model_query, scope, source_id, members, pool)
                    lists.append(("dense", dense))
                    result.update(model=encoder.model_id, backend="sqlite-dense", semantic_available=True)
                else:
                    result["detail"] = "当前编码模型与已发布索引不匹配，已按关键词检索。"
            except embedding.EmbeddingUnavailable as exc:
                result["detail"] = str(exc)
        elif mode == "hybrid" and catalogue and not entirely_snapshots:
            result["detail"] = ("语义索引不可用：" + index_error if index_error else "语义索引尚未发布") + "，已按关键词检索。"
        if reading and reading.section:
            topics = []
            lists = [(channel, [(score, sid, rec) for score, sid, rec in items if rec.start is not None
                                and any(a <= rec.start < rec.end <= b for a,b in section_bounds.get(sid, []))])
                     for channel, items in lists]
        order, scores, found, matches = _rank_evidence(model_query if broad else query, catalogue, lists, limit, rerank, result, broad,reading)
        if section_detail:
            result["detail"] = (section_detail+" "+result["detail"]).strip()
        if snapshots and mode == "hybrid":
            result["detail"] = (result["detail"] + " 所选版本中未包含在当前语义索引的资料按原文、章节与证据卡检索。").strip()
        if unavailable:
            result["detail"] = (result["detail"] + f" 有 {len(unavailable)} 个选入版本已不可用。").strip()
        ranked = []
        shown = []
        for key in order:
            if reading and any(key[0]==prior[0] and reading_search.overlap(found[key],found[prior]) for prior in shown):
                continue
            hit = records.hit(main, catalogue[key[0]], found[key])
            if hit is None:
                continue
            hit.update(rrf_score=scores[key], match=matches[key])
            ranked.append(hit)
            shown.append(key)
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
