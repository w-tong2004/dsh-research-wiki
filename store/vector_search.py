"""Exact dense retrieval over SQLite vectors with a process-local memmap fallback."""

from functools import lru_cache
import hashlib
from pathlib import Path
import sqlite3
import tempfile
from threading import Lock
import weakref


def _table(model):
    return "bge_vec_" + hashlib.sha256(model.encode()).hexdigest()[:24]


def _load(conn):
    try:
        import sqlite_vec

        conn.enable_load_extension(True)
        try:
            sqlite_vec.load(conn)
        finally:
            conn.enable_load_extension(False)
        return True
    except (ImportError, AttributeError, OSError, sqlite3.Error):
        return False


def sync(conn, model, dim):
    if not _load(conn):
        return
    table = _table(model)
    try:
        conn.execute(f"""CREATE VIRTUAL TABLE IF NOT EXISTS {table} USING vec0(
            embedding float[{int(dim)}], level integer partition key, paper integer partition key)""")
    except sqlite3.OperationalError:
        return
    conn.execute(
        f"DELETE FROM {table} WHERE rowid IN (SELECT chunk FROM bge_vec_deletes WHERE model=?)",
        (model,),
    )
    conn.execute("DELETE FROM bge_vec_deletes WHERE model=?", (model,))
    rows = conn.execute(
        """SELECT c.chunk_id,c.vector,c.level,s.kind='paper' FROM bge_chunks c
        JOIN sources s USING(source_id) WHERE model=? AND vec_ready=0""",
        (model,),
    )
    conn.executemany(
        f"INSERT INTO {table}(rowid,embedding,level,paper) VALUES(?,?,?,?)", rows
    )
    conn.execute(
        "UPDATE bge_chunks SET vec_ready=1 WHERE model=? AND vec_ready=0", (model,)
    )


class _CacheFolder:
    def __init__(self):
        temp = tempfile.TemporaryDirectory(
            prefix="dsh-bge-vectors-", ignore_cleanup_errors=True
        )
        self.path = Path(temp.name)
        self.lock = Lock()
        # Eviction can race a reader. The mapped view keeps this owner alive
        # until it releases the snapshot, then explicitly closes the directory.
        weakref.finalize(self, temp.cleanup)


@lru_cache(maxsize=2)
def _scratch(database, model, generation):
    return _CacheFolder()


def _mapped(conn, model, dim, np):
    filename = conn.execute("PRAGMA database_list").fetchone()[2]
    generation = conn.execute("SELECT revision FROM bge_cache_version").fetchone()[0]
    root = _scratch(filename, model, generation)
    path = root.path / "vectors"
    dtype = np.dtype(
        [("id", "<i8"), ("level", "u1"), ("paper", "u1"), ("vector", "<f4", (dim,))]
    )
    size = conn.execute(
        "SELECT count(*) FROM bge_chunks WHERE model=?", (model,)
    ).fetchone()[0]
    if not size:
        return None
    # Keep the snapshot closed to new readers while its Windows file is renamed.
    with root.lock:
        if not path.exists():
            with tempfile.NamedTemporaryFile(dir=root.path, delete=False) as temp:
                pending = Path(temp.name)
            try:
                matrix = np.memmap(pending, dtype=dtype, mode="w+", shape=(size,))
                for i, (cid, level, paper, blob) in enumerate(
                    conn.execute(
                        """SELECT c.chunk_id,c.level,
                        s.kind='paper',c.vector FROM bge_chunks c JOIN sources s USING(source_id)
                        WHERE model=? ORDER BY c.chunk_id""",
                        (model,),
                    )
                ):
                    matrix[i] = (cid, level, paper, np.frombuffer(blob, dtype="<f4"))
                matrix.flush()
                del matrix
                pending.rename(path)
            finally:
                pending.unlink(missing_ok=True)
        mapped = np.memmap(path, dtype=dtype, mode="r", shape=(size,))
    mapped._scratch_owner = root
    return mapped


def nearest(conn, model, vector, pool, paper_only):
    import numpy as np

    query = np.asarray(vector, dtype="<f4")
    table = _table(model)
    levels = (0, 1, 2)
    ranks = {}
    pending = conn.execute(
        "SELECT 1 FROM bge_chunks WHERE model=? AND vec_ready=0 LIMIT 1", (model,)
    ).fetchone()
    dirty = conn.execute(
        "SELECT 1 FROM bge_vec_deletes WHERE model=? LIMIT 1", (model,)
    ).fetchone()
    if (
        not pending
        and not dirty
        and _load(conn)
        and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=?", (table,)
        ).fetchone()
    ):
        clause = "AND paper=1" if paper_only else ""
        for level in levels:
            rows = conn.execute(
                f"""SELECT rowid,distance FROM {table} WHERE embedding MATCH ?
                AND k=? AND level=? {clause} ORDER BY distance""",
                (query.tobytes(), pool, level),
            )
            ranks[level] = [cid for cid, distance in rows if distance < 2**0.5]
        return ranks, "sqlite-vec"
    matrix = _mapped(conn, model, len(vector), np)
    best = {level: [] for level in levels}
    if matrix is not None:
        # Score contiguous vector blocks, bounding intermediate allocations.
        for start in range(0, len(matrix), 4096):
            block = matrix[start : start + 4096]
            scores = np.einsum("ij,j->i", block["vector"], query)
            for level in levels:
                mask = (block["level"] == level) & (scores > 0)
                if paper_only:
                    mask &= block["paper"] == 1
                ids = np.flatnonzero(mask)
                if len(ids) > pool:
                    ids = ids[np.argpartition(scores[ids], -pool)[-pool:]]
                best[level].extend((float(scores[i]), int(block["id"][i])) for i in ids)
                best[level] = sorted(best[level], key=lambda x: (-x[0], x[1]))[:pool]
    return {
        level: [cid for _, cid in values] for level, values in best.items()
    }, "numpy.memmap"
