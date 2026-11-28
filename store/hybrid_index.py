"""Version-fenced, resumable BGE document, card and original-span indexing."""

from bisect import bisect_right
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
from struct import Struct
import math

from . import library, vector_search

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS bge_state(model TEXT,source_id TEXT REFERENCES sources ON DELETE CASCADE,
       stage INTEGER NOT NULL,cursor INTEGER NOT NULL,PRIMARY KEY(model,source_id))""",
    """CREATE TABLE IF NOT EXISTS bge_epochs(source_id TEXT PRIMARY KEY REFERENCES sources ON DELETE CASCADE,
       epoch TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS bge_chunks(chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
       model TEXT NOT NULL,source_id TEXT NOT NULL REFERENCES sources ON DELETE CASCADE,digest TEXT NOT NULL,
       level INTEGER NOT NULL,target_kind TEXT NOT NULL,ref_id TEXT NOT NULL,start_offset INTEGER,
       end_offset INTEGER,section_id INTEGER,text_hash TEXT NOT NULL,passage TEXT NOT NULL,vector BLOB NOT NULL,
       vec_ready INTEGER NOT NULL DEFAULT 0, UNIQUE(model,source_id,level,target_kind,ref_id))""",
    "CREATE INDEX IF NOT EXISTS bge_by_model ON bge_chunks(model,vec_ready)",
    "CREATE INDEX IF NOT EXISTS bge_by_source ON bge_chunks(source_id)",
    """CREATE TABLE IF NOT EXISTS bge_sparse_postings(token_id INTEGER NOT NULL,
       chunk_id INTEGER REFERENCES bge_chunks ON DELETE CASCADE,weight REAL NOT NULL,
       PRIMARY KEY(token_id,chunk_id)) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS bge_postings_chunk ON bge_sparse_postings(chunk_id)",
    """CREATE TABLE IF NOT EXISTS bge_vec_deletes(model TEXT,chunk INTEGER,PRIMARY KEY(model,chunk))""",
    "CREATE TABLE IF NOT EXISTS bge_cache_version(id INTEGER PRIMARY KEY CHECK(id=1),revision TEXT NOT NULL)",
    "INSERT OR IGNORE INTO bge_cache_version VALUES(1,hex(randomblob(16)))",
    """CREATE TRIGGER IF NOT EXISTS bge_chunk_deleted AFTER DELETE ON bge_chunks BEGIN
       INSERT OR IGNORE INTO bge_vec_deletes SELECT OLD.model,OLD.chunk_id WHERE OLD.vec_ready=1;
       UPDATE bge_cache_version SET revision=hex(randomblob(16)); END""",
    """CREATE TRIGGER IF NOT EXISTS bge_chunk_added AFTER INSERT ON bge_chunks BEGIN
       UPDATE bge_cache_version SET revision=hex(randomblob(16)); END""",
)
_TRACK = {
    "sources": "digest,title,kind,status,summary",
    "entries": "problem,method,claim,gap,condition,interpretation,evidence,evidence_start",
    "source_sections": "title,start,end,parent_ordinal",
    "agent_experiences": "digest,title,trigger_or_error,body_json,status,evidence_quote,evidence_start,evidence_end",
    "wiki_exemplars": "digest,title,story_pattern,moves_json,reusable_techniques,evidence_quote,evidence_start,evidence_end",
}
_DONE = 3


def _watch_card_moves(conn, table, kind, id_column):
    name = "bge_move_" + table
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name=?", (name,)
    ).fetchone():
        return
    # Self-heal old index rows left behind by a previously re-anchored card.
    owners = [
        r[0]
        for r in conn.execute(
            f"""SELECT DISTINCT c.source_id FROM bge_chunks c
        WHERE c.target_kind=? AND NOT EXISTS(SELECT 1 FROM {table} a WHERE a.{id_column}=c.ref_id
        AND a.source_id=c.source_id AND a.digest=c.digest)""",
            (kind,),
        )
    ]
    for sid in owners:
        conn.execute("DELETE FROM bge_chunks WHERE source_id=?", (sid,))
        conn.execute("DELETE FROM bge_state WHERE source_id=?", (sid,))
        conn.execute(
            "INSERT OR REPLACE INTO bge_epochs VALUES(?,hex(randomblob(16)))", (sid,)
        )
    conn.execute(f"""CREATE TRIGGER {name} AFTER UPDATE OF source_id ON {table}
        WHEN OLD.source_id<>NEW.source_id BEGIN
        DELETE FROM bge_state WHERE source_id IN (OLD.source_id,NEW.source_id);
        DELETE FROM bge_chunks WHERE source_id IN (OLD.source_id,NEW.source_id);
        INSERT OR REPLACE INTO bge_epochs SELECT source_id,hex(randomblob(16)) FROM sources
            WHERE source_id IN (OLD.source_id,NEW.source_id); END""")


def install(conn):
    for statement in _SCHEMA:
        conn.execute(statement)
    for table, fields in _TRACK.items():
        if not library._has_table(conn, table):
            continue
        if table == "agent_experiences":
            _watch_card_moves(conn, table, "experience", "exp_id")
        elif table == "wiki_exemplars":
            _watch_card_moves(conn, table, "exemplar", "exemplar_id")
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='trigger' AND name=?",
            ("bge_dirty_" + table + "_update",),
        ).fetchone():
            continue
        # Optional card tables can appear after an earlier build. Revisit owners only.
        if table != "sources":
            for target in ("bge_state", "bge_chunks"):
                conn.execute(
                    f"DELETE FROM {target} WHERE source_id IN (SELECT source_id FROM {table})"
                )
        events = [("update", "UPDATE OF " + fields, "NEW")]
        if table != "sources":
            events.extend([("insert", "INSERT", "NEW"), ("delete", "DELETE", "OLD")])
        for name, event, row in events:
            guard = (
                f"WHEN EXISTS(SELECT 1 FROM sources WHERE source_id={row}.source_id)"
                if event == "DELETE"
                else ""
            )
            conn.execute(f"""CREATE TRIGGER bge_dirty_{table}_{name} AFTER {event} ON {table} {guard} BEGIN
                DELETE FROM bge_state WHERE source_id={row}.source_id;
                DELETE FROM bge_chunks WHERE source_id={row}.source_id;
                INSERT INTO bge_epochs VALUES({row}.source_id,hex(randomblob(16)))
                ON CONFLICT(source_id) DO UPDATE SET epoch=excluded.epoch; END""")


def _model_key(model_id, dimension):
    return f"{model_id}|dim={dimension}|hybrid-v1"


def key(encoder):
    return _model_key(encoder.model_id, encoder.dimension)


@dataclass
class Chunk:
    level: int
    kind: str
    ref: str
    text: str
    start: int | None = None
    end: int | None = None
    section: int | None = None


def _cards(conn, sid, digest, status, *, target=None, ref_id=None):
    if status == "ready" and target in (None, "entry"):
        for r in conn.execute(
            """SELECT e.* FROM entries e JOIN sources s USING(source_id) WHERE e.source_id=?
                AND s.digest=? AND s.status='ready' AND e.evidence_start>=0 AND (? IS NULL OR e.ordinal=?)
                AND substr(s.content,e.evidence_start+1,length(e.evidence))=e.evidence AND length(e.evidence)>0
                ORDER BY e.ordinal""",
            (sid, digest, ref_id, ref_id),
        ):
            text = "\n".join(
                r[k]
                for k in (
                    "problem",
                    "method",
                    "claim",
                    "condition",
                    "gap",
                    "interpretation",
                    "evidence",
                )
                if r[k]
            )
            yield Chunk(
                1,
                "entry",
                str(r["ordinal"]),
                text,
                r["evidence_start"],
                r["evidence_start"] + len(r["evidence"]),
            )
    for table, ident, fields, tag, clause in (
        (
            "agent_experiences",
            "exp_id",
            ("title", "trigger_or_error", "body_json"),
            "experience",
            " AND status='active'",
        ),
        (
            "wiki_exemplars",
            "exemplar_id",
            ("title", "story_pattern", "moves_json", "reusable_techniques"),
            "exemplar",
            "",
        ),
    ):
        if target in (None, tag) and library._has_table(conn, table):
            for r in conn.execute(
                f"""SELECT a.* FROM {table} a JOIN sources s USING(source_id,digest)
                    WHERE a.source_id=? AND a.digest=? {clause.replace("status=", "a.status=")}
                    AND (? IS NULL OR a.{ident}=?) AND a.evidence_start>=0
                    AND length(a.evidence_quote)>0 AND a.evidence_end-a.evidence_start=length(a.evidence_quote)
                    AND substr(s.content,a.evidence_start+1,length(a.evidence_quote))=a.evidence_quote
                    ORDER BY a.{ident}""",
                (sid, digest, ref_id, ref_id),
            ):
                text = "\n".join(str(r[k]) for k in (*fields, "evidence_quote") if r[k])
                yield Chunk(
                    1, tag, r[ident], text, r["evidence_start"], r["evidence_end"]
                )


def _sections(conn, sid, digest):
    if library._has_table(conn, "source_sections"):
        return conn.execute(
            """SELECT ordinal,title,start,end FROM source_sections WHERE source_id=? AND digest=?
                               ORDER BY start,end DESC,ordinal""",
            (sid, digest),
        ).fetchall()
    return []


def _section(sections, start):
    return next((r for r in reversed(sections) if r["start"] <= start < r["end"]), None)


def _sequence(conn, row, stage, cursor, encoder):
    sid, digest = row["source_id"], row["digest"]
    sections = _sections(conn, sid, digest)
    if stage == 0:
        summary = row["summary"] if row["status"] == "ready" else ""
        text = "\n".join(x for x in (row["title"], summary) if x)
        if text:
            yield Chunk(0, "source", sid, text), 1, 0
        stage, cursor = 1, 0
    if stage == 1:
        for n, card in enumerate(
            islice(_cards(conn, sid, digest, row["status"]), cursor, None), cursor
        ):
            if card.start is not None and card.end is not None:
                s = _section(sections, card.start)
                card.section = s["ordinal"] if s else None
            yield card, 1, n + 1
        cursor = 0
    ranges = library._ranges(conn, sid, digest)
    size = row["content_length"]
    boundaries = sorted(
        {x for r in sections for x in (r["start"], r["end"]) if 0 < x < size} | {size}
    )
    page_ends = [r[2] for r in ranges]
    if stage == 2:
        # Older checkpoints could point into whitespace before the last emitted anchor.
        # Continue just after that anchor while retaining the remainder of its evidence.
        last = conn.execute(
            """SELECT max(start_offset) FROM bge_chunks
            WHERE source_id=? AND digest=? AND model=? AND level=2""",
            (sid, digest, key(encoder)),
        ).fetchone()[0]
        if last is not None:
            cursor = max(cursor, last + 1)
    while cursor < size:
        end = boundaries[bisect_right(boundaries, cursor)]
        if ranges:
            page = bisect_right(page_ends, cursor)
            if page == len(ranges):
                break
            cursor = max(cursor, ranges[page][1])
            if cursor >= size:
                break
            end = min(boundaries[bisect_right(boundaries, cursor)], page_ends[page])
        if end <= cursor:
            break
        text = conn.execute(
            "SELECT substr(content,?,?) FROM sources WHERE source_id=?",
            (cursor + 1, min(1600, end - cursor), sid),
        ).fetchone()[0]
        # Prefer paragraph/sentence ends, then obey the actual tokenizer budget.
        if cursor + len(text) < end:
            cut = max(text.rfind(x) for x in ("\n", "。", ". ", "！", "？"))
            if cut >= len(text) // 2:
                text = text[: cut + 1]
        fit = (
            encoder.passage_size(text)
            if hasattr(encoder, "passage_size")
            else len(text)
        )
        raw = text[: max(1, fit)]
        start = cursor + len(raw) - len(raw.lstrip())
        next_cursor = cursor + len(raw)
        if next_cursor < end:
            next_cursor -= min(160, len(raw) // 4)
            if raw.strip():
                next_cursor = max(next_cursor, start + 1)
        cursor = next_cursor
        if raw.strip():
            section = _section(sections, start)
            body = raw.strip()
            yield (
                Chunk(
                    2,
                    "source",
                    str(start),
                    body,
                    start,
                    start + len(body),
                    section["ordinal"] if section else None,
                ),
                2,
                cursor,
            )


def coverage(conn, model):
    if conn is None:
        return dict(
            complete=True,
            total_sources=0,
            indexed_sources=0,
            total_papers=0,
            indexed_papers=0,
            indexed_passages=0,
        )
    total, papers = conn.execute(
        "SELECT count(*),coalesce(sum(kind='paper'),0) FROM sources"
    ).fetchone()
    indexed = ready = count = 0
    if model and library._has_table(conn, "bge_state"):
        indexed, ready = conn.execute(
            """SELECT count(*),coalesce(sum(kind='paper'),0) FROM bge_state
            JOIN sources USING(source_id) WHERE model=? AND stage=3""",
            (model,),
        ).fetchone()
        count = conn.execute(
            "SELECT count(*) FROM bge_chunks WHERE model=?", (model,)
        ).fetchone()[0]
    return dict(
        complete=total == indexed,
        total_sources=total,
        indexed_sources=indexed,
        total_papers=papers,
        indexed_papers=ready,
        indexed_passages=count,
    )


def build(db, batch_size=32, encoder=None):
    from . import embedding

    library._integer(batch_size, "batch_size", 1, 128)
    with library._connection(db) as conn:
        report = coverage(conn, None)
    if not report["total_sources"]:
        return {**report, "indexed_this_call": 0}
    try:
        encoder = encoder or embedding.get_encoder()
    except embedding.EmbeddingUnavailable as exc:
        # A previously built index can still be counted while model files are missing.
        with library._connection(db) as conn:
            report = coverage(conn, _model_key(embedding.default_model_id(), 1024))
        return {
            **report,
            "available": False,
            "indexed_this_call": 0,
            "detail": str(exc),
        }
    model = key(encoder)
    with library._connection(db, write=True) as conn:
        install(conn)
    budget, plans = batch_size, []
    with library._connection(db) as conn:
        rows = conn.execute(
            """SELECT s.source_id,s.digest,s.title,s.status,s.summary,length(s.content) content_length,
              coalesce(x.epoch,'') epoch,coalesce(b.stage,0) stage,coalesce(b.cursor,0) cursor
              FROM sources s LEFT JOIN bge_state b ON b.source_id=s.source_id AND b.model=?
              LEFT JOIN bge_epochs x ON x.source_id=s.source_id WHERE coalesce(b.stage,0)<3
              ORDER BY (b.stage IS NULL),s.source_id LIMIT ?""",
            (model, budget),
        )
        for row in rows:
            sequence = iter(_sequence(conn, row, row["stage"], row["cursor"], encoder))
            selected = list(islice(sequence, budget))
            stage, cursor = selected[-1][1:] if selected else (_DONE, 0)
            if next(sequence, None) is None:
                stage, cursor = _DONE, 0
            plans.append((row, stage, cursor, [c for c, _, _ in selected]))
            budget -= max(1, len(selected))
            if budget <= 0:
                break
    chunks = [c for *_, cards in plans for c in cards]
    vectors, weights = (
        encoder.encode_hybrid([c.text for c in chunks]) if chunks else ([], [])
    )
    if not len(chunks) == len(vectors) == len(weights):
        raise ValueError("Incomplete BGE output")
    pack = Struct(f"<{encoder.dimension}f").pack
    encoded = {}
    for chunk, vec, sparse in zip(chunks, vectors, weights):
        norm = math.sqrt(sum(v * v for v in vec))
        if len(vec) != encoder.dimension or not math.isfinite(norm) or norm <= 0:
            raise ValueError("Invalid BGE dense output")
        if any(
            type(t) is not int or not math.isfinite(w) or w <= 0
            for t, w in sparse.items()
        ):
            raise ValueError("Invalid BGE sparse output")
        encoded[id(chunk)] = pack(*(v / norm for v in vec)), sparse
    saved = 0
    with library._connection(db, write=True) as conn:
        for row, stage, cursor, cards in plans:
            sid, digest = row["source_id"], row["digest"]
            current = conn.execute(
                """SELECT s.digest,coalesce(x.epoch,''),coalesce(b.stage,0),coalesce(b.cursor,0)
                FROM sources s LEFT JOIN bge_epochs x USING(source_id) LEFT JOIN bge_state b
                ON b.source_id=s.source_id AND b.model=? WHERE s.source_id=?""",
                (model, sid),
            ).fetchone()
            if not current or tuple(current) != (
                digest,
                row["epoch"],
                row["stage"],
                row["cursor"],
            ):
                continue
            for c in cards:
                blob, postings = encoded[id(c)]
                cid = conn.execute(
                    """INSERT INTO bge_chunks(model,source_id,digest,level,target_kind,ref_id,
                    start_offset,end_offset,section_id,text_hash,passage,vector) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        model,
                        sid,
                        digest,
                        c.level,
                        c.kind,
                        c.ref,
                        c.start,
                        c.end,
                        c.section,
                        sha256(c.text.encode()).hexdigest(),
                        c.text,
                        blob,
                    ),
                ).lastrowid
                conn.executemany(
                    "INSERT INTO bge_sparse_postings VALUES(?,?,?)",
                    ((t, cid, w) for t, w in postings.items()),
                )
                saved += 1
            conn.execute(
                "INSERT OR REPLACE INTO bge_state VALUES(?,?,?,?)",
                (model, sid, stage, cursor),
            )
        vector_search.sync(conn, model, encoder.dimension)
        return {
            **coverage(conn, model),
            "indexed_this_call": saved,
            "model": encoder.model_id,
        }


def _main():
    import argparse
    import json
    import time
    from pathlib import Path

    parser = argparse.ArgumentParser(
        description="Build or resume the local BGE index in bounded transactions."
    )
    parser.add_argument("database", type=Path)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()
    path = args.database.expanduser().resolve(strict=True)
    started = time.monotonic()
    count = 0
    while True:
        result = build(str(path), args.batch_size)
        count += result["indexed_this_call"]
        print(
            json.dumps(
                {
                    **result,
                    "written_this_run": count,
                    "elapsed_seconds": round(time.monotonic() - started, 1),
                }
            ),
            flush=True,
        )
        if result.get("available") is False and not result["complete"]:
            raise SystemExit(result["detail"])
        if result["complete"]:
            break


if __name__ == "__main__":
    _main()
