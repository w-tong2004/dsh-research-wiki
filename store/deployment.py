"""Activate a verified sibling database and recover the old application without losing new writes."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from . import library, workspace_migrate as migration


def _pointer(configured):
    return configured.with_name(configured.name + ".active.json")


def _state(path):
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def _digest(path):
    h = sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def resolved(configured):
    configured = Path(configured).resolve()
    pointer = _pointer(configured)
    if not pointer.exists():
        return configured
    manifest = json.loads(pointer.read_text(encoding="utf-8"))
    target = manifest.get("target")
    if (manifest.get("format") != 1 or not isinstance(target, str) or Path(target).name != target
            or target in ("", ".", "..", configured.name)):
        raise ValueError("Invalid Research Wiki activation manifest")
    active = configured.with_name(target)
    if not active.is_file():
        raise ValueError("The active Research Wiki database is missing")
    return active


def check_request(path, action, args):
    """A freshly installed client can inspect an old master, but upgrading it requires a verified copy."""
    readonly = {"status", "read", "progress", "page", "search_v1", "search", "discover", "hybrid_search",
                "capabilities", "job_status", "index_status", "discussion_notes", "sections", "paper_relations", "paper_lineage", "library_lineage",
                "source_export", "experience_export",
                "project_materials", "project_compare", "project_export", "compare", "list_aliases",
                "list_disagreements", "read_disagreement", "archive_list", "archive_export", "task_status", "vocabulary", "experience_list", "experience_resolve",
                "batch_overview", "batch_targets", "prepare_candidates", "ccfa_audit", "ccfa_gap"}
    if action in readonly or not path.is_file():
        return
    if action == "ccfa_project" and set(args) <= {"project_id"}:
        return
    if _state(path) in (1, 2):
        raise ValueError("Legacy library is read-only in v1. Migrate a copy, verify it and activate it first.")


def _publish(pointer, value):
    with tempfile.NamedTemporaryFile("w", encoding="utf8", delete=False, dir=pointer.parent) as stream:
        temp = Path(stream.name)
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temp, pointer)
    finally:
        temp.unlink(missing_ok=True)


def activate(configured, target, backup):
    old, new, saved = map(lambda p: Path(p).resolve(), (configured, target, backup))
    if len({old, new, saved}) != 3 or old.parent != new.parent:
        raise ValueError("Use distinct original, backup and migrated paths; the new master must be a sibling.")
    pointer = _pointer(old)
    if pointer.exists():
        if resolved(old) == new and _state(new) == library._SCHEMA_VERSION:
            return {"active": str(new), "already_active": True}
        raise ValueError("Another database is already active")
    if _state(new) != library._SCHEMA_VERSION:
        raise ValueError("The target must be a migrated v1 workspace")
    # Compare candidate with the exact backup. Seal performs the second comparison against live writes.
    migration.verify(saved, new)
    if _state(old) != migration.SEAL:
        migration.seal(old, saved)
    else:
        migration.verify(old, new)
    _publish(pointer, {"format": 1, "target": new.name})
    return {"active": str(new), "original": str(old), "backup": str(saved)}


def restore(configured, recovery, backup):
    """Recreate the old schema at its original path. Run with the clients in maintenance mode."""
    old, recovered, saved = map(lambda p: Path(p).resolve(), (configured, recovery, backup))
    active = resolved(old)
    if active == old or _state(old) != migration.SEAL or len({old, active, recovered, saved}) != 4:
        raise ValueError("Restore requires an active migration and a separate recovery path")
    with closing(sqlite3.connect(active.as_uri()+"?mode=rw", uri=True, timeout=45)) as lock:
        lock.execute("BEGIN IMMEDIATE")
        migration.rollback(active, recovered, saved)
        uuid = lock.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()[0]
        certificate = json.dumps({"uuid": uuid, "recovery": str(recovered), "sha256": _digest(recovered)})
        lock.execute("INSERT OR REPLACE INTO workspace_meta VALUES ('rollback_image',?)", (certificate,))
        # Fence already-running v1 clients before publishing the recovered legacy master.
        for (name,) in lock.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall():
            if name not in migration.RECORDS and not name.startswith("workspace_"):
                continue
            for op in ("INSERT","UPDATE","DELETE"):
                trig = migration._q("retired_v1_" + name + "_" + op)
                lock.execute(f"CREATE TRIGGER IF NOT EXISTS {trig} BEFORE {op} ON {migration._q(name)} "
                             "BEGIN SELECT RAISE(ABORT,'Research Wiki restored to previous release'); END")
        lock.execute(f"PRAGMA user_version={migration.SEAL}")
        lock.commit()
    readable = finish_restore(old, recovered)
    return {"active": str(old), "recovery": str(recovered), "preserved_v1": str(active),
            "readable_v1_records": str(readable)}


def _export_extensions(recovered):
    """Leave revision-level materials readable even when opening the library in an older client."""
    output = recovered.with_name(recovered.name + ".v1-records.jsonl")
    tables = ("workspace_project_sources", "workspace_note_evidence", "workspace_revisions",
              "workspace_revision_entries", "workspace_experience_policy", "workspace_external_feedback",
              "workspace_import_issues")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output.parent,
                                     delete=False) as stream:
        temp = Path(stream.name)
        try:
            with closing(sqlite3.connect(recovered.as_uri()+"?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.execute("BEGIN")
                stream.write(json.dumps({"format": 1, "tables": list(tables)}) + "\n")
                for table in tables:
                    if not library._has_table(db, table):
                        continue
                    key = [migration._q(r["name"]) for r in sorted(db.execute(f"PRAGMA table_info({table})"),
                                                                  key=lambda field: field["pk"]) if r["pk"]]
                    order = ",".join(key) or "rowid"
                    for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}"):
                        record = dict(row)
                        for key in ("data", "pages", "refs"):
                            if key in record:
                                record[key] = json.loads(record[key])
                        stream.write(json.dumps({"table": table, **record}, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        try:
            os.link(temp, output)
        except FileExistsError:
            if _digest(temp) != _digest(output):
                raise ValueError("Existing readable recovery export differs. Preserve it before resuming.")
    finally:
        temp.unlink(missing_ok=True)
    return output


def finish_restore(configured, recovery):
    """Finish a restore interrupted after the immutable recovery image was written."""
    old, recovered = Path(configured).resolve(), Path(recovery).resolve()
    active = resolved(old)
    if active == old or _state(active) != migration.SEAL or _state(recovered) != 2:
        raise ValueError("No fenced v1 master and completed legacy recovery image to publish")
    with closing(sqlite3.connect(active.as_uri()+"?mode=ro", uri=True)) as db:
        cert = json.loads(db.execute("SELECT value FROM workspace_meta WHERE key='rollback_image'").fetchone()[0])
    if cert["recovery"] != str(recovered) or cert["sha256"] != _digest(recovered):
        raise ValueError("Recovery image differs from the fenced workspace")
    readable = _export_extensions(recovered)
    if _state(old) == 2:
        with closing(sqlite3.connect(old.as_uri()+"?mode=ro", uri=True)) as db:
            identity = db.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()
        if not identity or identity[0] != cert["uuid"]:
            raise ValueError("A different library now occupies the former configured path")
        _pointer(old).unlink()
        return readable
    if _state(old) != migration.SEAL:
        raise ValueError("Cannot replace an unfenced library")
    with closing(sqlite3.connect(recovered.as_uri()+"?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(old.as_uri()+"?mode=rw", uri=True, timeout=45)) as dest:
            source.backup(dest)
    _pointer(old).unlink()
    return readable


def main():
    parser=ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    for name in ("activate","restore","finish-restore"):
        p=sub.add_parser(name)
        p.add_argument("--configured",required=True)
        p.add_argument("--target" if name=="activate" else "--recovery",required=True)
        if name!="finish-restore": p.add_argument("--backup",required=True)
    a=parser.parse_args()
    if a.action=="activate": result=activate(a.configured,a.target,a.backup)
    elif a.action=="restore": result=restore(a.configured,a.recovery,a.backup)
    else: result=finish_restore(a.configured,a.recovery)
    print(json.dumps(result or {"restored":True}))


if __name__=="__main__":
    main()
