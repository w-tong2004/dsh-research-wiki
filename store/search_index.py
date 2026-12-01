"""Versioned local dense index. Readers only open a published generation."""

from contextlib import closing, contextmanager, ExitStack
from hashlib import sha256
from itertools import islice
import math
from pathlib import Path
import sqlite3
import struct

from . import embedding, library, search_records as records
from .cancellation import check_cancelled, guard_connection


FORMAT = 1
CHUNKER = "pages-v1"
_TABLES = (
    "CREATE TABLE IF NOT EXISTS generations(id INTEGER PRIMARY KEY AUTOINCREMENT, library_id TEXT, model TEXT, dimension INTEGER, chunker TEXT)",
    "CREATE TABLE IF NOT EXISTS pointers(slot TEXT PRIMARY KEY, generation INTEGER REFERENCES generations ON DELETE CASCADE)",
    """CREATE TABLE IF NOT EXISTS documents(generation INTEGER REFERENCES generations ON DELETE CASCADE,
       sid TEXT, stamp TEXT, phase INTEGER, cursor INTEGER, done INTEGER, blocks INTEGER,
       PRIMARY KEY(generation,sid)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS chunks(generation INTEGER, sid TEXT, target TEXT, ref TEXT, vector BLOB,
       start INTEGER, end INTEGER, text TEXT, quote TEXT, review TEXT, PRIMARY KEY(generation,sid,target,ref),
       FOREIGN KEY(generation,sid) REFERENCES documents(generation,sid) ON DELETE CASCADE) WITHOUT ROWID""",
)


def index_path(db):
    return Path(str(Path(db).resolve()) + ".search-v1.sqlite3")


@contextmanager
def connection(db, *, write=False, create=False):
    path = index_path(db)
    if not create and not path.is_file():
        yield None
        return
    mode = "rwc" if create else "rw" if write else "ro"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        guard_connection(conn)
        if create and conn.execute("PRAGMA user_version").fetchone()[0] == 0:
            library._enable_wal(conn)
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        with conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if create and version == 0:
                for statement in _TABLES:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version={FORMAT}")
            elif version != FORMAT:
                raise ValueError("Unknown search index format. Rebuild the local index in a new sidecar.")
            yield conn
            if write:
                check_cancelled()


@contextmanager
def readable(db):
    """A missing, foreign or damaged derived index never blocks searching the source library."""
    with ExitStack() as opened:
        try:
            side = opened.enter_context(connection(db))
        except (sqlite3.DatabaseError, ValueError) as exc:
            yield None, str(exc)
        else:
            yield side, ""


def _generation(side, slot):
    if side is None:
        return None
    return side.execute("""SELECT g.* FROM pointers p JOIN generations g ON g.id=p.generation
        WHERE slot=?""", (slot,)).fetchone()


def _point(side, slot, generation):
    side.execute("INSERT OR REPLACE INTO pointers VALUES(?,?)", (slot, generation))


def _prune(side):
    side.execute("DELETE FROM generations WHERE id NOT IN (SELECT generation FROM pointers)")


def _matches(generation, identity, encoder):
    return bool(generation and generation["library_id"] == identity and generation["model"] == encoder.model_id
                and generation["dimension"] == encoder.dimension and generation["chunker"] == CHUNKER)


def _select_build(side, identity, encoder, rebuild):
    draft, active = _generation(side, "building"), _generation(side, "active")
    if _matches(draft, identity, encoder):
        return draft["id"]
    if not rebuild and _matches(active, identity, encoder):
        return active["id"]
    ident = side.execute("INSERT INTO generations(library_id,model,dimension,chunker) VALUES(?,?,?,?)",
                         (identity, encoder.model_id, encoder.dimension, CHUNKER)).lastrowid
    _point(side, "building", ident)
    _prune(side)
    return ident


def states(side, generation):
    if side is None or generation is None:
        return {}
    return {r["sid"]: (r["stamp"], r["phase"], r["cursor"], bool(r["done"]))
            for r in side.execute("SELECT * FROM documents WHERE generation=?", (generation,))}


def coverage(side, generation, catalogue):
    gen = generation["id"] if generation is not None else None
    built = states(side, gen)
    current = {sid for sid, src in catalogue.items() if sid in built and built[sid][0] == src["stamp"] and built[sid][3]}
    papers = {sid for sid, src in catalogue.items() if src["kind"] == "paper"}
    blocks = 0
    if side is not None and gen is not None:
        blocks = sum(row["n"] for row in side.execute(
            "SELECT sid,blocks n FROM documents WHERE generation=?", (gen,))
            if row["sid"] in built and row["sid"] in catalogue and built[row["sid"]][0] == catalogue[row["sid"]]["stamp"])
    return dict(complete=len(current) == len(catalogue), total_sources=len(catalogue), indexed_sources=len(current),
                total_papers=len(papers), indexed_papers=len(papers & current), indexed_passages=blocks, generation=gen)


def status_snapshot(side, main, catalogue):
    ident = records.library_identity(main) if main is not None else None
    active, draft = _generation(side, "active"), _generation(side, "building")
    valid = active if active and active["library_id"] == ident else None
    status = coverage(side, valid, catalogue)
    status.update(active_generation=status["generation"], model=valid["model"] if valid else None)
    if draft and draft["library_id"] == ident:
        status["building"] = coverage(side, draft, catalogue)
        if not valid:
            status["mode"] = "keyword-only"
            status["detail"] = "语义索引正在追赶主库版本，完整发布前只使用关键词。"
    return status


def index_status(db):
    with library._connection(db) as main, readable(db) as (side, error):
        status = status_snapshot(side, main, records.catalogue(main))
        if error:
            status["detail"] = error
        return status


def vectors(encoder, texts, *, query=False):
    method = getattr(encoder, "encode_queries" if query else "encode_passages", None)
    output = method(texts) if method else encoder.encode_hybrid(texts)[0]
    if len(output) != len(texts):
        raise ValueError("Incomplete encoder output")
    packed = []
    for values in output:
        if len(values) != encoder.dimension:
            raise ValueError("Encoder dimension mismatch")
        norm = math.sqrt(sum(float(v) ** 2 for v in values))
        if not math.isfinite(norm) or norm <= 0:
            raise ValueError("Invalid dense vector")
        packed.append(struct.pack(f"<{len(values)}f", *(float(v) / norm for v in values)))
    return packed


def _unit_blob(blob, dimension):
    if not isinstance(blob, bytes) or len(blob) != 4 * dimension:
        return False
    norm = sum(v*v for v in struct.unpack(f"<{dimension}f", blob))
    return math.isfinite(norm) and abs(norm-1) < 0.001


def _side_vectors(db, plans, identity, encoder):
    """A rebuild, edit or resumed import can reuse identical inputs from an existing generation."""
    found = {}
    with connection(db) as side:
        generations = [r[0] for r in side.execute("""SELECT id FROM generations
            WHERE library_id=? AND model=? AND dimension=? AND chunker=? ORDER BY id DESC""",
            (identity, encoder.model_id, encoder.dimension, CHUNKER))]
        for sid, _, _, _, _, batch in plans:
            for r in batch:
                for gen in generations:
                    previous = side.execute("SELECT text,vector FROM chunks WHERE generation=? AND sid=? AND target=? AND ref=?",
                                            (gen, sid, r.target, r.ref)).fetchone()
                    if previous and previous[0] == r.text and _unit_blob(previous[1], encoder.dimension):
                        found[r.text] = previous[1]
                        break
    return found


def reusable_vectors(legacy_db, plans, sources, encoder, found):
    """Read legacy vector bytes only after independently deriving this generation's records."""
    model = f"{encoder.model_id}|dim={encoder.dimension}|hybrid-v1"
    with library._connection(legacy_db) as legacy:
        if legacy is None or not library._has_table(legacy, "bge_chunks"):
            return found
        for sid, _, _, _, _, batch in plans:
            wanted = {sha256(r.text.encode()).hexdigest(): r.text for r in batch if r.text not in found}
            if not wanted:
                continue
            slots = ",".join("?" for _ in wanted)
            rows = legacy.execute(f"""SELECT text_hash,passage,vector FROM bge_chunks WHERE source_id=?
                AND digest=? AND model=? AND text_hash IN ({slots})""",
                (sid, sources[sid]["digest"], model, *wanted))
            for digest, text, blob in rows:
                if text == wanted[digest] and _unit_blob(blob, encoder.dimension):
                    found[text] = blob
    return found


def build_index(db, *, batch_size=32, encoder=None, rebuild=False, legacy_db=None):
    budget = library._integer(batch_size, "batch_size", 1, 128)
    if type(rebuild) is not bool:
        raise ValueError("rebuild must be a boolean")
    with library._connection(db) as main:
        if main is None:
            return dict(coverage(None, None, {}), indexed_this_call=0)
        sources = records.catalogue(main)
        identity = records.library_identity(main)
    try:
        encoder = encoder or embedding.get_encoder()
    except embedding.EmbeddingUnavailable as exc:
        return dict(index_status(db), available=False, indexed_this_call=0, detail=str(exc))
    with connection(db, write=True, create=True) as side:
        gen = _select_build(side, identity, encoder, rebuild)
        previous = states(side, gen)
    plans = []
    with library._connection(db) as main:
        sources = records.catalogue(main)
        for sid, src in sources.items():
            check_cancelled()
            prior = previous.get(sid)
            same = prior and prior[0] == src["stamp"]
            if same and prior[3]:
                continue
            phase, offset = prior[1:3] if same else (0, 0)
            iterator = records.records_from(main, src, phase, offset, encoder)
            batch = list(islice(iterator, budget))
            done = next(iterator, None) is None
            if batch:
                phase, offset = batch[-1][1:]
            plans.append((sid, src["stamp"], phase, offset, done, [r for r, _, _ in batch]))
            budget -= max(1, len(batch))
            if budget <= 0:
                break
    texts = [record.text for *_, batch in plans for record in batch]
    unique = list(dict.fromkeys(texts))
    multidense = _side_vectors(db, plans, identity, encoder)
    if len(multidense) < len(unique):
        reusable_vectors(legacy_db or db, plans, sources, encoder, multidense)
    reused = len(multidense)
    missing = [text for text in unique if text not in multidense]
    if missing:
        multidense.update(zip(missing, vectors(encoder, missing)))
    saved = 0
    # Never hold a writer lock during model inference. Compare both the source version
    # and the saved cursor in the commit transaction; competing builders may finish first.
    with connection(db, write=True) as side, library._connection(db) as main:
        sources = records.catalogue(main)
        live = side.execute("SELECT * FROM generations WHERE id=?", (gen,)).fetchone()
        pointed = side.execute("SELECT 1 FROM pointers WHERE generation=? AND slot IN ('active','building')", (gen,)).fetchone()
        if main is None or not pointed or not _matches(live, records.library_identity(main), encoder):
            return dict(status_snapshot(side, main, sources), indexed_this_call=0, interrupted=True)
        now = states(side, gen)
        for sid in now.keys() - sources.keys():
            side.execute("DELETE FROM documents WHERE generation=? AND sid=?", (gen, sid))
        for sid, stamp, phase, offset, done, batch in plans:
            check_cancelled()
            if sid not in sources or stamp != sources[sid]["stamp"] or previous.get(sid) != now.get(sid):
                continue
            if sid in now and now[sid][0] != stamp:
                side.execute("DELETE FROM documents WHERE generation=? AND sid=?", (gen, sid))
            side.execute("""INSERT INTO documents VALUES(?,?,?,?,?,?,?) ON CONFLICT(generation,sid) DO UPDATE SET
                stamp=excluded.stamp,phase=excluded.phase,cursor=excluded.cursor,done=excluded.done,
                blocks=documents.blocks+excluded.blocks""", (gen, sid, stamp, phase, offset, done, len(batch)))
            side.executemany("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?,?)", [
                (gen, sid, r.target, r.ref, multidense[r.text], r.start, r.end, r.text, r.quote, r.review) for r in batch])
            saved += len(batch)
        result = coverage(side, live, sources)
        draft = _generation(side, "building")
        if result["complete"] and draft and draft["id"] == gen:
            old = _generation(side, "active")
            if old:
                _point(side, "previous", old["id"])
            _point(side, "active", gen)
            side.execute("DELETE FROM pointers WHERE slot='building'")
            _prune(side)
        active = _generation(side, "active")
        return dict(result, indexed_this_call=saved, reused_vectors=reused, encoded_vectors=len(missing),
                    available=True, model=encoder.model_id,
                    active_generation=active["id"] if active else None)


def rollback_index(db):
    with connection(db, write=True) as side, library._connection(db) as main:
        if side is None or main is None:
            raise ValueError("No previous search generation: the search sidecar or library does not exist")
        old = _generation(side, "previous")
        if not old or main is None or old["library_id"] != records.library_identity(main):
            raise ValueError("No previous search generation for this library")
        sources = records.catalogue(main)
        displaced = _generation(side, "active") or _generation(side, "building")
        side.execute("DELETE FROM pointers")
        if displaced and displaced["id"] != old["id"]:
            _point(side, "previous", displaced["id"])
        current = coverage(side,old,sources)["complete"]
        _point(side, "active" if current else "building", old["id"])
        _prune(side)
        result = status_snapshot(side, main, sources)
        result.update(rollback_generation=old["id"],requires_catch_up=not current,
                      mode="hybrid" if current else "keyword-only")
        return result
