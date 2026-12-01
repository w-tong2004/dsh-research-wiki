"""Durable work requests and renewable leases shared by every client of one library."""
import time
from contextvars import ContextVar
from contextlib import contextmanager
from uuid import uuid4

from . import library


_TABLE = "workspace_task_leases"
_LEASE_MS = 120_000
_CREDENTIAL = ContextVar("wiki_extraction_lease", default=None)


def _now():
    return time.time_ns() // 1_000_000


def install(conn):
    conn.execute(f"""CREATE TABLE IF NOT EXISTS {_TABLE}(
        kind TEXT,source_id TEXT,digest TEXT,requested INTEGER NOT NULL DEFAULT 0,
        completed INTEGER NOT NULL DEFAULT 0,claimed INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL,token TEXT UNIQUE,owner TEXT,expires_at INTEGER,
        updated_at INTEGER NOT NULL,detail TEXT NOT NULL DEFAULT '',PRIMARY KEY(kind,source_id,digest))""")
    # A committed mutation and its index request survive a crash as one transaction.
    if library._has_table(conn, "workspace_changes"):
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS workspace_schedule_search AFTER INSERT ON workspace_changes BEGIN
            INSERT INTO {_TABLE}(kind,source_id,digest,requested,state,updated_at) VALUES
              ('index','','',NEW.seq,'queued',CAST(strftime('%s','now') AS INTEGER)*1000)
            ON CONFLICT(kind,source_id,digest) DO UPDATE SET requested=NEW.seq,
              state=CASE WHEN state='running' THEN state ELSE 'queued' END,
              detail='',updated_at=excluded.updated_at; END""")


def _index_request(conn, now, *, force=False):
    seq = conn.execute("SELECT coalesce(max(seq),0) FROM workspace_changes").fetchone()[0]
    conn.execute(f"""INSERT INTO {_TABLE}(kind,source_id,digest,state,updated_at,requested)
        VALUES('index','','','queued',?,?) ON CONFLICT(kind,source_id,digest) DO UPDATE SET
        requested=MAX(requested,excluded.requested),updated_at=excluded.updated_at,detail='',
        state=CASE WHEN state='running' THEN state ELSE 'queued' END
        WHERE excluded.requested>requested OR ?""", (now,seq,force))


def _public(row, now):
    if row is None:
        return {"state":"idle","requested":0,"completed":0,"detail":""}
    view = {k: row[k] for k in ("kind","source_id","digest","requested","completed","state","detail","updated_at")}
    if row["state"] == "running":
        if row["expires_at"] <= now:
            view["state"] = "queued"
        else:
            view.update(owner=row["owner"],expires_at=row["expires_at"])
    return view


def status(db):
    from . import import_issues
    now = _now()
    with library._connection(db) as conn:
        issues = import_issues.pending(conn)
        if conn is None or not library._has_table(conn, _TABLE):
            return {"index":_public(None,now),"extractions":[], "import_issues":issues}
        row = conn.execute(f"SELECT * FROM {_TABLE} WHERE kind='index'").fetchone()
        extracts = conn.execute(f"""SELECT l.* FROM {_TABLE} l INNER JOIN sources s USING(source_id,digest)
            WHERE l.kind='extract' ORDER BY (l.state='running') DESC,l.updated_at DESC LIMIT 30""")
        return {"index":_public(row,now),"extractions":[_public(r,now) for r in extracts], "import_issues":issues}


def _require(token):
    token = library._text(token,"token")
    if len(token) != 32:
        raise ValueError("Invalid task lease token")
    return token


def _held(conn, token, now, *, kind=None):
    live = conn.execute(f"SELECT * FROM {_TABLE} WHERE token=? AND state='running' AND expires_at>?",
                        (_require(token),now)).fetchone() if conn is not None and library._has_table(conn, _TABLE) else None
    if live is None or kind and live["kind"] != kind:
        raise ValueError("Task lease expired or belongs to a different worker")
    return live


@contextmanager
def credential(token):
    marker = _CREDENTIAL.set(token)
    try:
        yield
    finally:
        _CREDENTIAL.reset(marker)


def guard_connection(conn, source_id, digest):
    """Called inside the writer's BEGIN IMMEDIATE transaction, not as a separate preflight."""
    token = _CREDENTIAL.get()
    if conn is None or not library._has_table(conn,_TABLE):
        if token:
            raise ValueError("Unknown extraction lease")
        return
    now = _now()
    current = conn.execute(f"""SELECT token FROM {_TABLE} WHERE kind='extract' AND source_id=? AND digest=?
        AND state='running' AND expires_at>?""",(source_id,digest,now)).fetchone()
    if (current and current[0] != token) or (token and not current):
        raise ValueError("This source revision needs its current extraction lease")


def dispatch(db, action, args):
    if action == "task_status":
        return status(db)
    if action == "index_task_batch":
        from . import search_index
        with library._connection(db) as conn:
            _held(conn,args.get("token"),_now(),kind="index")
        return search_index.build_index(db, batch_size=args.get("batch_size",32), rebuild=args.get("rebuild",False))
    if action.startswith("extraction_"):
        action = {"extraction_claim":"task_claim","extraction_renew":"task_renew","extraction_finish":"task_finish"}[action]
        args = {**args,"kind":"extract"}
    with library._connection(db, write=True) as conn:
        if conn is None:
            if action == "task_claim":
                return {"acquired":False,"reason":"empty"}
            raise ValueError("The library has not been created")
        install(conn)
        now = _now()
        if action == "task_enqueue_index":
            _index_request(conn,now,force=args.get("force") is True)
            return _public(conn.execute(f"SELECT * FROM {_TABLE} WHERE kind='index'").fetchone(),now)
        if action == "task_claim":
            kind = args.get("kind")
            owner = library._text(args.get("owner","manual"),"owner")[:150]
            if kind == "index":
                sid,digest = "",""
                _index_request(conn,now,force=args.get("force") is True)
            elif kind == "extract":
                sid = library._text(args.get("source_id"),"source_id")
                digest = library._digest(args.get("digest"))
                src = conn.execute("SELECT digest,status FROM sources WHERE source_id=?",(sid,)).fetchone()
                if not src or src["digest"] != digest:
                    return {"acquired":False,"reason":"stale"}
                if src["status"] == "ready":
                    return {"acquired":False,"reason":"done"}
                conn.execute(f"""INSERT OR IGNORE INTO {_TABLE}(kind,source_id,digest,state,updated_at)
                    VALUES('extract',?,?,'queued',?)""",(sid,digest,now))
            else:
                raise ValueError("Task kind must be index or extract")
            key = (kind,sid,digest)
            row = conn.execute(f"SELECT * FROM {_TABLE} WHERE kind=? AND source_id=? AND digest=?",key).fetchone()
            if row["state"] == "running" and row["expires_at"] > now:
                return {"acquired":False,"reason":"busy","retry_after_ms":row["expires_at"]-now}
            if kind == "index" and row["state"] in ("done","blocked","error"):
                return {"acquired":False,"reason":row["state"],"detail":row["detail"]}
            token = uuid4().hex
            conn.execute(f"""UPDATE {_TABLE} SET state='running',owner=?,token=?,expires_at=?,claimed=requested,
                detail='',updated_at=? WHERE kind=? AND source_id=? AND digest=?""",
                (owner,token,now+_LEASE_MS,now,*key))
            return {"acquired":True,"token":token,"expires_at":now+_LEASE_MS,"renew_after_ms":_LEASE_MS//3}
        if action not in ("task_renew","task_finish"):
            raise ValueError("Unknown task lease action")
        row = _held(conn,args.get("token"),now,kind=args.get("kind"))
        if action == "task_renew":
            if row["kind"] == "extract" and not conn.execute("SELECT 1 FROM sources WHERE source_id=? AND digest=?",
                                                             (row["source_id"],row["digest"])).fetchone():
                raise ValueError("The source changed during extraction")
            conn.execute(f"UPDATE {_TABLE} SET expires_at=?,updated_at=? WHERE token=?",
                         (now+_LEASE_MS,now,row["token"]))
            return {"renewed":True,"expires_at":now+_LEASE_MS}
        state = args.get("state")
        if state not in ("done","queued","blocked","error"):
            raise ValueError("Invalid final task state")
        finished = row["completed"]
        if state == "done":
            finished = row["claimed"]
            if row["requested"] > finished:
                state = "queued"
            if row["kind"] == "extract" and conn.execute("SELECT 1 FROM sources WHERE source_id=? AND digest=? AND status='pending'",
                                                         (row["source_id"],row["digest"])).fetchone():
                state = "queued"
        detail = library._text(args.get("detail",""),"detail",allow_empty=True)[:1000]
        conn.execute(f"""UPDATE {_TABLE} SET completed=?,state=?,detail=?,owner=NULL,expires_at=NULL,
            token=NULL,updated_at=? WHERE token=?""",(finished,state,detail,now,row["token"]))
        return {"state":state}
