"""Pending OCR work, keyed by a local path fingerprint. Never store document bytes or full paths."""
from hashlib import sha256
import os

from . import library


TABLE = "workspace_import_issues"


def record(db, path, started_at, detail):
    key = sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
    with library._connection(db, write=True, create=bool(detail)) as conn:
        if not conn:
            return
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE}(
            id TEXT PRIMARY KEY, name TEXT NOT NULL, detail TEXT NOT NULL, updated_at INTEGER NOT NULL)""")
        # A success watermark prevents an older failed attempt from reviving a cleared notification.
        conn.execute(f"""INSERT INTO {TABLE} VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            name=excluded.name,detail=excluded.detail,updated_at=excluded.updated_at
            WHERE excluded.updated_at >= updated_at""", (key, path.name if detail else "", detail, started_at))


def pending(conn):
    if conn is None or not library._has_table(conn, TABLE):
        return []
    return [{**dict(row), "status": "needs_ocr"} for row in conn.execute(
        f"SELECT id,name,detail,updated_at FROM {TABLE} WHERE detail<>'' ORDER BY updated_at DESC,id")]
