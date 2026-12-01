"""Local, version-aware retrieval of papers. The vectors only rank source passages."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite, sqrt
import re
import sqlite3
from struct import Struct

from . import library, revisions

_CHARS = 900
_OVERLAP = 120
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS discovery_papers (
        model TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
        digest TEXT NOT NULL, title TEXT NOT NULL, cursor INTEGER NOT NULL, done INTEGER NOT NULL,
        PRIMARY KEY(model,source_id))""",
    """CREATE TABLE IF NOT EXISTS discovery_vectors (
        id INTEGER PRIMARY KEY, model TEXT NOT NULL, hash TEXT NOT NULL, vector BLOB NOT NULL, UNIQUE(model,hash))""",
    """CREATE TABLE IF NOT EXISTS discovery_spans (
        model TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
        digest TEXT NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL, hash TEXT NOT NULL,
        PRIMARY KEY(model,source_id,digest,start),
        FOREIGN KEY(model,hash) REFERENCES discovery_vectors(model,hash))""",
    "CREATE INDEX IF NOT EXISTS discovery_hash ON discovery_spans(model,hash)",
    """CREATE TRIGGER IF NOT EXISTS discovery_forget_vector AFTER DELETE ON discovery_spans
       BEGIN DELETE FROM discovery_vectors WHERE model=OLD.model AND hash=OLD.hash
       AND NOT EXISTS (SELECT 1 FROM discovery_spans WHERE model=OLD.model AND hash=OLD.hash); END""",
    """CREATE TRIGGER IF NOT EXISTS discovery_replace_vector AFTER UPDATE OF hash ON discovery_spans
       WHEN OLD.hash <> NEW.hash BEGIN DELETE FROM discovery_vectors WHERE model=OLD.model AND hash=OLD.hash
       AND NOT EXISTS (SELECT 1 FROM discovery_spans WHERE model=OLD.model AND hash=OLD.hash); END""",
)
_CURRENT = "p.model=? AND p.source_id=s.source_id AND p.digest=s.digest AND p.title=s.title"
_TITLE = -1


def _key(encoder, version=2):
    return f"{encoder.model_id}|dim={encoder.dimension}|paper-chunks-v{version}"


def _has_index(conn):
    return library._has_table(conn, "discovery_papers")


def _unit(values, dimension):
    if len(values) != dimension or dimension < 1:
        raise ValueError("Embedding dimension does not match model")
    length = sqrt(sum(float(x) ** 2 for x in values))
    if not isfinite(length) or length == 0:
        raise ValueError("Embedding must have a finite, positive norm")
    return [float(v) / length for v in values]


@dataclass
class Plan:
    source_id: str
    digest: str
    title: str
    previous: tuple | None
    spans: list
    cursor: int
    done: bool


def _schedule(conn, model, budget, passage_size):
    rows = conn.execute("""
        SELECT s.source_id,s.digest,s.title,p.digest,p.title,p.cursor,p.done
        FROM sources s LEFT JOIN discovery_papers p ON p.model=? AND p.source_id=s.source_id
        WHERE s.kind='paper' AND (p.digest IS NULL OR p.digest<>s.digest OR p.title<>s.title OR p.done=0)
        ORDER BY (p.digest=s.digest AND p.title=s.title) IS TRUE, s.source_id LIMIT ?
    """, (model, budget)).fetchall()
    plans = []
    for index, row in enumerate(rows):
        sid, digest, title, old_digest, old_title, cursor, done = row
        previous = None if old_digest is None else (old_digest, old_title, cursor, done)
        same_version = digest == old_digest
        cursor = cursor if same_version else 0
        done = bool(same_version and done)
        room = max(1, budget // (len(rows) - index))
        spans = []
        if not same_version or title != old_title:
            excerpt = title[:_CHARS]
            spans.append((_TITLE, len(title), excerpt[:passage_size(excerpt)].strip()))
        room -= len(spans)
        if room and not done:
            ranges = library._ranges(conn, sid, digest)
            ends = [r[2] for r in ranges]
            window, start, eof = "", cursor, False
            for slot in range(room):
                if ranges:
                    page = bisect_right(ends, cursor)
                    if page == len(ranges):
                        done = True
                        break
                    cursor = max(cursor, ranges[page][1])
                if not eof and cursor + _CHARS + 1 > start + len(window):
                    # Read only this batch. Refresh after a gap between PDF pages if necessary.
                    start = cursor
                    size = (room - slot) * _CHARS + 1
                    window = conn.execute("SELECT substr(content,?,?) FROM sources WHERE source_id=?",
                                          (start + 1, size, sid)).fetchone()[0]
                    eof = len(window) < size
                pos = cursor - start
                portion = window[pos:pos + _CHARS + 1]
                if ranges:
                    portion = portion[:ranges[page][2] - cursor]
                if not portion:
                    done = True
                    break
                raw = portion[:_CHARS]
                if len(portion) > _CHARS:
                    split = max(raw.rfind(c) for c in ("\n", ". ", "。", "！", "？", "! ", "? ", "; "))
                    if split >= _CHARS // 2:
                        raw = raw[:split + 1]
                raw = raw[:passage_size(raw)]
                passage = raw.strip()
                if passage:
                    offset = cursor + len(raw) - len(raw.lstrip())
                    spans.append((offset, offset + len(passage), passage))
                cursor += len(raw)
                if ranges and cursor == ends[page]:
                    done = page == len(ranges) - 1
                elif eof and cursor == start + len(window):
                    done = True
                else:
                    cursor -= min(_OVERLAP, len(raw) // 4)
                if done:
                    break
        plans.append(Plan(sid, digest, title, previous, spans, cursor, done))
        budget -= max(1, len(spans))
    return plans


def _hash(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _extend(db, encoder, budget):
    model = _key(encoder)
    old_model = _key(encoder, version=1)
    with library._connection(db) as conn:
        if not conn:
            return 0
        exists = _has_index(conn)
    if not exists:
        with library._connection(db, write=True) as conn:
            for statement in _SCHEMA:
                conn.execute(statement)
            try:
                conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS discovery_fulltext USING fts5(passage, tokenize='trigram')")
            except sqlite3.OperationalError as error:
                if "no such module" not in str(error) and "tokenizer" not in str(error):
                    raise
            else:
                conn.execute("""CREATE TRIGGER IF NOT EXISTS discovery_forget_text AFTER DELETE ON discovery_vectors
                    BEGIN DELETE FROM discovery_fulltext WHERE rowid=OLD.id; END""")
    with library._connection(db) as conn:
        plans = _schedule(conn, model, budget, getattr(encoder, "passage_size", len))
        documents = {_hash(text): text for p in plans for _, _, text in p.spans}
        cache = {}
        for h in documents:
            hit = conn.execute("SELECT vector FROM discovery_vectors WHERE model IN (?,?) AND hash=? LIMIT 1",
                               (model, old_model, h)).fetchone()
            if hit is not None:
                cache[h] = hit[0]
    if not plans:
        return 0
    missing = [h for h in documents if h not in cache]
    if missing:
        # Release SQLite before model inference. A long batch never holds a database write lock.
        batch = encoder.encode_passages([documents[h] for h in missing])
        if len(batch) != len(missing):
            raise ValueError("Encoder returned an incomplete passage batch")
        pack = Struct(f"<{encoder.dimension}f").pack
        cache.update((h, pack(*_unit(v, encoder.dimension))) for h, v in zip(missing, batch))
    indexed = 0
    with library._connection(db, write=True) as conn:
        searchable = library._has_table(conn, "discovery_fulltext")
        for p in plans:
            current = conn.execute("SELECT kind,digest,title FROM sources WHERE source_id=?", (p.source_id,)).fetchone()
            if not current or tuple(current) != ("paper", p.digest, p.title):
                continue
            state = conn.execute("SELECT digest,title,cursor,done FROM discovery_papers WHERE model=? AND source_id=?",
                                 (model, p.source_id)).fetchone()
            if (tuple(state) if state is not None else None) != p.previous:
                continue
            conn.execute("INSERT OR REPLACE INTO discovery_papers VALUES(?,?,?,?,?,?)",
                         (model, p.source_id, p.digest, p.title, p.cursor, int(p.done)))
            for offset, end, text in p.spans:
                h = _hash(text)
                inserted = conn.execute("INSERT OR IGNORE INTO discovery_vectors(model,hash,vector) VALUES(?,?,?)",
                                        (model, h, cache[h]))
                if inserted.rowcount and searchable:
                    conn.execute("INSERT INTO discovery_fulltext(rowid,passage) VALUES(?,?)",
                                 (inserted.lastrowid, text))
                conn.execute("""
                    INSERT INTO discovery_spans VALUES(?,?,?,?,?,?) ON CONFLICT(model,source_id,digest,start)
                    DO UPDATE SET stop=excluded.stop, hash=excluded.hash
                """, (model, p.source_id, p.digest, offset, end, h))
            indexed += len(p.spans)
            if p.done:
                # The older links have remained available for vector reuse while rebuilding.
                conn.execute("DELETE FROM discovery_spans WHERE model=? AND source_id=? AND digest<>?",
                             (model, p.source_id, p.digest))
                # Retire old chunks only after the replacement for this paper is complete.
                conn.execute("DELETE FROM discovery_spans WHERE model=? AND source_id=?", (old_model, p.source_id))
                conn.execute("DELETE FROM discovery_papers WHERE model=? AND source_id=?", (old_model, p.source_id))
    return indexed


def _coverage(conn, model):
    total = conn.execute("SELECT count(*) FROM sources WHERE kind='paper'").fetchone()[0] if conn else 0
    finished = passages = 0
    if total and model and _has_index(conn):
        finished = conn.execute(f"""SELECT count(*) FROM sources s JOIN discovery_papers p ON {_CURRENT}
            WHERE s.kind='paper' AND p.done=1""", (model,)).fetchone()[0]
        passages = conn.execute(f"""SELECT count(*) FROM sources s JOIN discovery_papers p ON {_CURRENT}
            JOIN discovery_spans a ON a.model=p.model AND a.source_id=p.source_id AND a.digest=s.digest
            WHERE s.kind='paper'""", (model,)).fetchone()[0]
    return dict(total_papers=total, indexed_papers=finished, indexed_passages=passages, complete=finished == total)


_LITERAL = 1_000_000
_IDENTIFIER = 100_000


def _lexical(conn, query, model, limit, *, raw_fallback):
    # Current rows only: a pending replacement must never inherit the old paper's entries.
    rank = library._ranker(query)
    literal = library._label_key(query)
    names = {word.casefold() for word in re.findall(r"[A-Za-z0-9]+(?:[.\-_/][A-Za-z0-9]+)*", query)
             if len(word) >= 2 and (word.isupper() or
                 (any(ch.isdigit() for ch in word) and any(ch.isalpha() for ch in word)) or
                 (word[0].isupper() and any(ch.isupper() for ch in word[1:]) and any(ch.islower() for ch in word)))}
    def lexical_score(*columns):
        score = rank(*columns)
        normalized = [library._normalize(c) for c in columns]
        if len(literal) >= 2 and any(literal in c for c in normalized):
            return _LITERAL + score
        if names and any(names.intersection(re.findall(r"[a-z0-9]+(?:[.\-_/][a-z0-9]+)*", c)) for c in normalized):
            return _IDENTIFIER + score
        return score
    conn.create_function("discovery_rank", -1, lexical_score, deterministic=True)
    hits = {}
    for sid, score in conn.execute("""
        SELECT source_id,discovery_rank(title) AS score FROM sources
        WHERE kind='paper' AND score>0 ORDER BY score DESC,source_id LIMIT ?
    """, (limit,)):
        hits[sid] = (score, _TITLE, 0)
    for sid, start, size, score in conn.execute("""
        WITH matches AS (SELECT s.source_id,e.evidence_start,length(e.evidence) AS size,
            discovery_rank(e.problem,e.method,e.claim,e.gap,e.condition,e.evidence) AS score
            FROM sources s JOIN entries e USING(source_id) WHERE s.kind='paper' AND s.status='ready'),
        ranked AS (SELECT *,row_number() OVER(PARTITION BY source_id ORDER BY score DESC,evidence_start) AS n
                   FROM matches WHERE score>0)
        SELECT source_id,evidence_start,size,score FROM ranked WHERE n=1 ORDER BY score DESC,source_id LIMIT ?
    """, (limit,)):
        if sid not in hits or score > hits[sid][0]:
            hits[sid] = (score, start, start + size)
    has_fts = model and library._has_table(conn, "discovery_fulltext")
    terms = {t for t in {literal, *names} if len(t) >= 3}
    if has_fts and terms:
        expression = " OR ".join('"' + t.replace('"', '""') + '"' for t in sorted(terms))
        for sid, start, stop, score in conn.execute(f"""
            WITH matches AS (
                SELECT a.source_id,a.start,a.stop,discovery_rank(discovery_fulltext.passage) AS score
                FROM discovery_fulltext JOIN discovery_vectors v ON v.id=discovery_fulltext.rowid
                JOIN discovery_spans a ON a.hash=v.hash AND a.model=v.model
                JOIN sources s ON s.source_id=a.source_id AND s.kind='paper' AND s.digest=a.digest
                JOIN discovery_papers p ON {_CURRENT} AND p.model=a.model
                WHERE discovery_fulltext MATCH ?),
            ranked AS (SELECT *,row_number() OVER(PARTITION BY source_id ORDER BY score DESC,start) AS n FROM matches)
            SELECT source_id,start,stop,score FROM ranked WHERE n=1 ORDER BY score DESC,source_id LIMIT ?
        """, (model, expression, limit)):
            if sid not in hits or score > hits[sid][0]:
                hits[sid] = (score, start, stop)
    if raw_fallback or not has_fts or len(literal) < 3:
        # Legacy and pending papers still have a precise literal fallback before embeddings are available.
        for sid, position in conn.execute("""SELECT source_id,instr(content,?) AS at FROM sources
            WHERE kind='paper' AND at>0 ORDER BY source_id LIMIT ?""", (query, limit)):
            if sid not in hits or hits[sid][0] < _LITERAL:
                start = max(0, position - 1 - 55)
                hits[sid] = (_LITERAL, start, start + len(query) + 110)
    return dict(sorted(hits.items(), key=lambda pair: (-pair[1][0], pair[0]))[:limit])


def _dense(conn, model, old_model, query, dimension, limit):
    if not _has_index(conn):
        return {}
    rows = conn.execute(f"""
        SELECT a.source_id,a.start,a.stop,v.vector FROM sources s JOIN discovery_papers p
        ON p.model IN (?,?) AND p.source_id=s.source_id AND p.digest=s.digest AND p.title=s.title
        JOIN discovery_spans a ON a.model=p.model AND a.source_id=p.source_id AND a.digest=s.digest
        JOIN discovery_vectors v ON v.model=a.model AND v.hash=a.hash WHERE s.kind='paper'
        ORDER BY a.source_id,a.start
    """, (model, old_model))
    # NumPy is present with the ONNX runtime. The stdlib loop also supports standalone encoders.
    try:
        import numpy as np
    except ImportError:
        np = None
    unpack = Struct(f"<{dimension}f").unpack
    vector = np.asarray(query, dtype="<f4") if np is not None else query
    best = {}
    while batch := rows.fetchmany(256):
        if np is not None:
            matrix = np.frombuffer(b"".join(r[3] for r in batch), dtype="<f4").reshape(len(batch), dimension)
            scores = np.einsum("ij,j->i", matrix, vector)
        else:
            scores = [sum(q * v for q, v in zip(query, unpack(r[3]))) for r in batch]
        for row, score in zip(batch, scores):
            sid, start, end = row[:3]
            score = float(score)
            if score > 0 and (sid not in best or score > best[sid][0]):
                best[sid] = (score, start, end)
    return dict(sorted(best.items(), key=lambda pair: (-pair[1][0], pair[0]))[:limit])


def _combine(conn, lexical, dense, limit):
    # A question that shares only common words with a paper gains no advantage
    # over a cross-language paraphrase. Literal matches lead, while a named entity
    # in a longer question can move a dense candidate up by one position.
    dense_ranks = {sid: pos for pos, sid in enumerate(dense)}
    lexical_ranks = {sid: pos for pos, sid in enumerate(lexical)}
    def order(sid):
        strength = lexical.get(sid, (0,))[0]
        position = dense_ranks[sid] if sid in dense else len(dense) + lexical_ranks[sid]
        return (strength < _LITERAL, position - (1.25 if strength >= _IDENTIFIER else 0), sid)
    results = []
    published = library._published_sources(conn)
    for sid in sorted(lexical.keys() | dense.keys(), key=order)[:limit]:
        semantic = dense.get(sid)
        entry = lexical[sid] if sid in lexical and lexical[sid][0] >= _LITERAL else semantic or lexical[sid]
        _, start, stop = entry
        row = conn.execute(f"""SELECT s.source_id,s.kind,s.digest,s.status,s.title,
            coalesce(p.pending_update,0) AS pending_update,
            CASE WHEN ? < 0 THEN s.title ELSE substr(s.content,?,?) END AS passage
            FROM sources s LEFT JOIN {published} AS p ON p.source_id=s.source_id WHERE s.source_id=?""",
            (start, start + 1, min(_CHARS, stop - start), sid)).fetchone()
        hit = dict(row)
        hit["pending_update"] = bool(hit["pending_update"])
        page = revisions.page_at(library._ranges(conn, sid, row["digest"]), start) if start >= 0 else None
        hit.update(evidence_start=start if start >= 0 else None, evidence_page=page,
                   evidence_page_verified=page is not None,
                   match=[method for method, branch in (("keyword", lexical), ("semantic", dense)) if sid in branch],
                   similarity=round(semantic[0], 5) if semantic else None)
        results.append(hit)
    return results


def build_index(db, *, batch_size=32, encoder=None):
    """Advance one resumable batch without a query or an LLM call."""
    if encoder is None or hasattr(encoder, "encode_hybrid"):
        return build_hybrid_index(db, batch_size, encoder)
    with library._connection(db) as conn:
        initial = _coverage(conn, None)
    if initial["complete"]:
        return initial
    _extend(db, encoder, library._integer(batch_size, "batch_size", 1, 128))
    with library._connection(db) as conn:
        return _coverage(conn, _key(encoder))


def discover(db, query, limit=12, *, build=True, batch_size=32, encoder=None):
    """Find current papers; build at most one resumable batch when the caller permits cache writes."""
    from . import embedding
    query = library._text(query, "query").strip()
    if len(query) > 2000:
        raise ValueError("query must be at most 2000 characters")
    library._integer(limit, "limit", 1, 50)
    library._integer(batch_size, "batch_size", 1, 128)
    if type(build) is not bool:
        raise TypeError("build must be a boolean")
    with library._connection(db) as conn:
        coverage = _coverage(conn, None)
    result = {"papers": [], "semantic_available": False, "model": None, "detail": "",
              "coverage": coverage, "indexed_this_call": 0}
    if not coverage["total_papers"]:
        result["detail"] = "库中还没有标为论文的来源。"
        return result
    model = vector = None
    try:
        encoder = encoder or embedding.get_encoder()
        if hasattr(encoder, "encode_hybrid"):
            from . import hybrid_search
            count = build_hybrid_index(db, batch_size, encoder)["indexed_this_call"] if build else 0
            hybrid = hybrid_search.search(db, query, limit, encoder=encoder, paper_only=True)
            coverage = dict(hybrid["coverage"])
            coverage["complete"] = coverage["total_papers"] == coverage["indexed_papers"]
            for hit in hybrid["hits"]:
                if any(branch in hit["match"] for branch in ("dense_span", "document", "dense_card")):
                    hit["match"].append("semantic")
                hit["similarity"] = None
                if hit["evidence_quote"]:
                    hit["passage"] = hit["evidence_quote"]
            return {**result, "papers": hybrid["hits"], "model": hybrid["model"], "detail": hybrid["detail"],
                    "coverage": coverage, "semantic_available": hybrid["semantic_available"],
                    "indexed_this_call": count, "channels": hybrid["channels"], "reranker": hybrid["reranker"]}
        model = _key(encoder)
        result["model"] = encoder.model_id
        if build:
            result["indexed_this_call"] = _extend(db, encoder, batch_size)
        vector = _unit(encoder.encode_queries([query])[0], encoder.dimension)
        result["semantic_available"] = True
    except embedding.EmbeddingUnavailable as exc:
        result["detail"] = str(exc)
    with library._connection(db) as conn:
        coverage = _coverage(conn, model)
        result["coverage"] = coverage
        if not coverage["total_papers"]:
            return result
        pool = max(30, limit * 3)
        lexical = _lexical(conn, query, model, pool, raw_fallback=vector is None or not coverage["complete"])
        dense = _dense(conn, model, _key(encoder, version=1), vector, encoder.dimension, pool) if vector is not None else {}
        result["papers"] = _combine(conn, lexical, dense, limit)
    if result["semantic_available"] and not coverage["complete"]:
        result["detail"] = "语义索引尚未覆盖全部论文，当前显示已索引片段和关键词候选。"
    return result


def build_hybrid_index(db, batch_size=32, encoder=None):
    from . import hybrid_index
    return hybrid_index.build(db, batch_size, encoder)


def search(db, query, limit=12, *, encoder=None, graph_rank=None, rerank=True, source_id=None, weights=None):
    from . import hybrid_search
    return hybrid_search.search(db, query, limit, encoder=encoder, graph_rank=graph_rank, rerank=rerank, source_id=source_id, weights=weights)
