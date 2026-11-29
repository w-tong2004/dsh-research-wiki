"""Durable extraction failures. Pending revisions and their checkpoints already live in the library."""
from . import library


def _pending_query(conn):
    if library._has_table(conn, "batch_failures"):
        return """SELECT s.source_id,s.title,s.digest,f.reason
                  FROM sources s LEFT JOIN batch_failures f
                  ON f.source_id=s.source_id AND f.digest=s.digest WHERE s.status='pending'"""
    return "SELECT source_id,title,digest,NULL AS reason FROM sources WHERE status='pending'"


def counts(conn):
    if conn is None:
        return {"pending": 0, "failed": 0}
    pending, failed = conn.execute(f"SELECT count(*),count(reason) FROM ({_pending_query(conn)})").fetchone()
    return {"pending": pending, "failed": failed}


def overview(db):
    with library._connection(db) as conn:
        if conn is None:
            return {"pending": 0, "failed": 0, "failures": []}
        base = _pending_query(conn)
        errors = conn.execute(f"SELECT * FROM ({base}) WHERE reason IS NOT NULL ORDER BY source_id LIMIT 20")
        return {**counts(conn), "failures": [dict(row) for row in errors]}


def targets(db, cursor="", retry=False, limit=32):
    limit = library._integer(limit, "limit", 1, 32)
    with library._connection(db) as conn:
        if conn is None:
            return []
        condition = "IS NOT NULL" if retry else "IS NULL"
        rows = conn.execute(f"""SELECT source_id,title,digest FROM ({_pending_query(conn)})
                               WHERE source_id>? AND reason {condition} ORDER BY source_id LIMIT ?""", (cursor, limit))
        return [dict(row) for row in rows]


def record_failure(db, source_id, digest, reason):
    with library._connection(db, write=True) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS batch_failures (
            source_id TEXT PRIMARY KEY REFERENCES sources(source_id) ON DELETE CASCADE,
            digest TEXT NOT NULL, reason TEXT NOT NULL)""")
        conn.execute("""CREATE TRIGGER IF NOT EXISTS batch_clear_failure
            AFTER UPDATE OF digest,status ON sources
            WHEN NEW.status='ready' OR NEW.digest<>OLD.digest
            BEGIN DELETE FROM batch_failures WHERE source_id=NEW.source_id; END""")
        conn.execute("""INSERT OR REPLACE INTO batch_failures SELECT source_id,digest,?
                        FROM sources WHERE source_id=? AND digest=? AND status='pending'""",
                     (str(reason)[:1000], source_id, digest))
    return {}
