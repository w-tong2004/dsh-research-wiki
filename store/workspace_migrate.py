"""Copy, reconcile, seal and restore Research Wiki databases without replacing existing files."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing, contextmanager

from . import library, revisions, trajectory, workspace


# Everything explicitly curated is carried over. New, unknown tables require a decision.
RECORDS = {
    "sources",
    "entries",
    "tracked_files",
    "file_copies",
    "paper_discussions",
    "prior_publications",
    "source_pages",
    "checkpoints",
    "wiki_label_aliases",
    "wiki_disagreements",
    "wiki_disagreement_references",
    "wiki_alignment_reviews",
    "ccfa_projects",
    "ccfa_claim_ledger",
    "wiki_exemplars",
    "ccfa_monitor_snapshots",
    "ccfa_workspace_documents",
    "agent_experiences",
    "wiki_experience_support",
    "wiki_experience_feedback",
    "source_sections",
    "source_references",
    "batch_failures",
    "wiki_disagreement_scans",
}
DERIVED = ("bge_", "discovery_", "wiki_raw_fts", "wiki_summary_fts", "wiki_entry_fts", "sqlite_")
SEAL = 1000003


def _q(name):
    return '"' + name.replace('"', '""') + '"'


def _uri(path, mode="ro"):
    return Path(path).resolve().as_uri() + "?mode=" + mode


def _connect(path, mode="ro"):
    con = sqlite3.connect(_uri(path, mode), uri=True, timeout=45)
    con.row_factory = sqlite3.Row
    return con


@contextmanager
def _new(path):
    dest = Path(path).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError(f"Destination already exists: {dest}")
    fd, temp = tempfile.mkstemp(prefix="." + dest.name + "-", dir=dest.parent)
    os.close(fd)
    try:
        yield Path(temp)
        # Hard-link publication is atomic, and refuses to replace a concurrent destination.
        os.link(temp, dest)
    finally:
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(temp + suffix).unlink(missing_ok=True)


def backup(source, dest):
    with _new(dest) as temp, closing(_connect(source)) as old, closing(_connect(temp, "rw")) as out:
        old.backup(out, pages=1024)


def _tables(conn, name):
    rows = conn.execute(f"SELECT name FROM {name}.sqlite_schema WHERE type='table'")
    tables = {r[0] for r in rows}
    unknown = {
        t
        for t in tables.difference(RECORDS, {"wiki_concepts", "wiki_concept_vectors"})
        if not t.startswith((*DERIVED, "workspace_"))
    }
    if unknown:
        raise ValueError("Unclassified legacy tables: " + ", ".join(sorted(unknown)))
    return {t for t in tables if t in RECORDS or t.startswith("workspace_")}


def _columns(conn, schema, table):
    return [r["name"] for r in conn.execute(f"PRAGMA {schema}.table_info({_q(table)})")]


def _hash(row):
    # Canonical records carry text, numbers and NULL. Encoding bytes retains type information.
    data = json.dumps(
        list(row), ensure_ascii=False, separators=(",", ":"), default=lambda b: {"$bytes": b.hex()}
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _diff(conn, table, source, target):
    columns = _columns(conn, source, table)
    if table == "entries":
        # Earlier 0.x builds left normalised lookup keys empty. The source wording is authoritative.
        columns = [c for c in columns if c not in ("problem_key", "method_key")]
    if not set(columns).issubset(_columns(conn, target, table)):
        raise ValueError(f"Canonical column missing in {target}.{table}")
    cols = ",".join(map(_q, columns))
    return conn.execute(
        f"SELECT {cols} FROM {source}.{_q(table)} EXCEPT SELECT {cols} FROM {target}.{_q(table)}"
    )


def _clone(conn, schema, tables):
    # Tables are created before data is loaded; no derived index is copied or materialized.
    for row in conn.execute(f"SELECT name,sql FROM {schema}.sqlite_schema WHERE type='table' ORDER BY name"):
        if row["name"] in tables:
            conn.execute(row["sql"])
    for t in sorted(tables):
        conn.execute(f"INSERT INTO main.{_q(t)} SELECT * FROM {schema}.{_q(t)}")
    for row in conn.execute(
        f"SELECT type,tbl_name,name,sql FROM {schema}.sqlite_schema WHERE sql IS NOT NULL AND type IN ('index','view')"
    ):
        if (
            row["type"] == "index"
            and row["tbl_name"] in tables
            or row["name"] in ("published_sources", "published_metadata")
        ):
            conn.execute(row["sql"])


def _archive_exclusions(conn, old_tables):
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_exclusions(
        table_name TEXT NOT NULL,row_hash TEXT NOT NULL,PRIMARY KEY(table_name,row_hash))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_policy_rows(
        table_name TEXT NOT NULL,old_hash TEXT NOT NULL,new_hash TEXT NOT NULL,
        PRIMARY KEY(table_name,old_hash))""")
    conn.execute("DELETE FROM workspace_exclusions")
    conn.execute("DELETE FROM workspace_policy_rows")
    invalid = []
    for r in conn.execute(
        "SELECT source_id,kind,content FROM sources WHERE kind IN ('trajectory','chat','note')"
    ):
        if r["kind"] == "trajectory" or trajectory.structured_log(r["content"]):
            try:
                trajectory.accepted(r["content"])
            except ValueError:
                invalid.append(r["source_id"])
    for r in list(
        conn.execute(
            "SELECT source_id,digest,kind,content FROM prior_publications WHERE kind IN ('trajectory','chat','note')"
        )
    ):
        if r["kind"] != "trajectory" and not trajectory.structured_log(r["content"]):
            continue
        try:
            trajectory.accepted(r["content"])
        except ValueError:
            if conn.execute(
                "SELECT 1 FROM sources WHERE source_id=? AND status='pending'", (r["source_id"],)
            ).fetchone():
                conn.execute("DELETE FROM entries WHERE source_id=?", (r["source_id"],))
            for table in ("source_sections", "source_references", "source_pages", "prior_publications"):
                if table in old_tables:
                    conn.execute(
                        f"DELETE FROM {_q(table)} WHERE source_id=? AND digest=?",
                        (r["source_id"], r["digest"]),
                    )
    if "wiki_experience_support" in old_tables:
        for support in list(
            conn.execute("""SELECT x.*,s.content FROM wiki_experience_support x
                    LEFT JOIN sources s ON s.source_id=x.source_id AND s.digest=x.digest""")
        ):
            if not support["content"]:
                continue
            try:
                trajectory.accepted(support["content"], support["start"], support["end"])
            except ValueError:
                conn.execute(
                    "DELETE FROM wiki_experience_support WHERE exp_id=? AND receipt=?",
                    (support["exp_id"], support["receipt"]),
                )
    if "agent_experiences" in old_tables:
        for row in list(
            conn.execute("""SELECT a.*,s.content FROM agent_experiences a
                LEFT JOIN sources s ON a.source_id=s.source_id AND a.digest=s.digest WHERE a.status='active'""")
        ):
            accepted = False
            if row["content"] and row["exp_kind"] == "skill":
                try:
                    trajectory.accepted(row["content"], row["evidence_start"], row["evidence_end"])
                    accepted = True
                except ValueError:
                    pass
            alternate = None
            if not accepted and row["exp_kind"] == "skill" and "wiki_experience_support" in old_tables:
                alternate = conn.execute(
                    """SELECT x.*, substr(s.content,x.start+1,x.end-x.start) AS quote
                    FROM wiki_experience_support x JOIN sources s USING(source_id,digest)
                    WHERE x.exp_id=? AND x.body_json IS NOT NULL ORDER BY x.receipt LIMIT 1""",
                    (row["exp_id"],),
                ).fetchone()
            if alternate:
                conn.execute(
                    """UPDATE agent_experiences SET source_id=?,digest=?,evidence_start=?,
                    evidence_end=?,evidence_quote=?,evidence_page=?,body_json=? WHERE exp_id=?""",
                    (
                        alternate["source_id"],
                        alternate["digest"],
                        alternate["start"],
                        alternate["end"],
                        alternate["quote"],
                        alternate["page"],
                        alternate["body_json"],
                        row["exp_id"],
                    ),
                )
            elif not accepted:
                conn.execute(
                    "UPDATE agent_experiences SET status='superseded' WHERE exp_id=?", (row["exp_id"],)
                )
    for sid in invalid:
        conn.execute("DELETE FROM sources WHERE source_id=?", (sid,))
        # The legacy registry has no FK, and background sync must not re-import the record.
        conn.execute("UPDATE tracked_files SET excluded=1 WHERE source_id=?", (sid,))
    if "wiki_experience_support" in old_tables:
        conn.execute("""UPDATE agent_experiences SET support_count=(SELECT count(*) FROM wiki_experience_support x
            WHERE x.exp_id=agent_experiences.exp_id) WHERE exp_id IN
            (SELECT exp_id FROM original.wiki_experience_support EXCEPT SELECT exp_id FROM wiki_experience_support)
            OR support_count<>(SELECT count(*) FROM wiki_experience_support x WHERE x.exp_id=agent_experiences.exp_id)
            AND exp_id IN (SELECT exp_id FROM original.wiki_experience_support)""")
    # Pin exact excluded originals in the separate full backup. No prohibited text enters this manifest.
    for table in sorted(old_tables & RECORDS):
        for row in _diff(conn, table, "original", "main"):
            conn.execute("INSERT OR IGNORE INTO workspace_exclusions VALUES(?,?)", (table, _hash(row)))
        key = {"agent_experiences": "exp_id", "tracked_files": "source_id"}.get(table)
        if key:
            for row in _diff(conn, table, "main", "original"):
                old = conn.execute(
                    f"SELECT * FROM original.{_q(table)} WHERE {_q(key)}=?", (row[key],)
                ).fetchone()
                if not old:
                    raise ValueError(f"Unexpected row in {table} during admission migration")
                conn.execute(
                    "INSERT INTO workspace_policy_rows VALUES(?,?,?)", (table, _hash(old), _hash(row))
                )


def _check(conn, old_tables):
    report = {}
    unresolved = []
    archived = {}
    if "workspace_exclusions" in _tables(conn, "main"):
        for row in conn.execute("SELECT table_name,row_hash FROM workspace_exclusions"):
            archived.setdefault(row[0], set()).add(row[1])
    for table in sorted(old_tables & RECORDS):
        lost = {_hash(r) for r in _diff(conn, table, "original", "main")}
        if lost != archived.get(table, set()):
            unresolved.append(table + " (missing or modified)")
        # New rows may only represent the precise post-policy form of an original record.
        added = (
            list(_diff(conn, table, "main", "original"))
            if table in ("tracked_files", "agent_experiences")
            else None
        )
        if added is not None:
            key = {"tracked_files": "source_id", "agent_experiences": "exp_id"}[table]
            expected = (
                {
                    r[0]
                    for r in conn.execute(
                        "SELECT new_hash FROM workspace_policy_rows WHERE table_name=?", (table,)
                    )
                }
                if archived.get(table)
                else set()
            )
            if {_hash(row) for row in added} != expected:
                unresolved.append(table + " (post-policy rows differ)")
            for new in added:
                old = conn.execute(
                    f"SELECT * FROM original.{_q(table)} WHERE {_q(key)}=?", (new[key],)
                ).fetchone()
                boundary = (
                    old
                    and _hash(old) in lost
                    and conn.execute(
                        """SELECT 1 FROM workspace_policy_rows
                    WHERE table_name=? AND old_hash=? AND new_hash=?""",
                        (table, _hash(old), _hash(new)),
                    ).fetchone()
                )
                if not boundary:
                    unresolved.append(table + " (unexpected change)")
        elif (
            conn.execute(f"SELECT count(*) FROM main.{_q(table)}").fetchone()[0] + len(lost)
            != conn.execute(f"SELECT count(*) FROM original.{_q(table)}").fetchone()[0]
        ):
            unresolved.append(table + " (unexpected row count)")
        report[table] = {
            "original": conn.execute(f"SELECT count(*) FROM original.{_q(table)}").fetchone()[0],
            "active_database": conn.execute(f"SELECT count(*) FROM main.{_q(table)}").fetchone()[0],
            "retained_in_backup": len(lost),
        }
    if unresolved:
        raise ValueError("Reconciliation failed: " + ", ".join(unresolved))
    return report


def _anchors(conn):
    problems = {}
    for r in conn.execute(
        "SELECT source_id,digest,content FROM sources UNION ALL SELECT source_id,digest,content FROM prior_publications"
    ):
        if hashlib.sha256(r["content"].encode()).hexdigest() != r["digest"]:
            problems["source_digest"] = problems.get("source_digest", 0) + 1
    audit = {
        "entry_quotes": """SELECT count(*) FROM entries e LEFT JOIN published_sources p USING(source_id)
            WHERE p.source_id IS NULL OR e.evidence_start<0 OR substr(p.content,e.evidence_start+1,length(e.evidence))<>e.evidence""",
        "verified_pages": """SELECT count(*) FROM entries e JOIN published_sources p USING(source_id)
            WHERE e.evidence_page_verified=1 AND NOT EXISTS(SELECT 1 FROM source_pages r WHERE r.source_id=p.source_id
            AND r.digest=p.digest AND r.page=e.evidence_page AND r.start<=e.evidence_start AND r.end>e.evidence_start)""",
        "page_ranges": """SELECT count(*) FROM source_pages r JOIN sources s USING(source_id)
            LEFT JOIN prior_publications p ON p.source_id=r.source_id AND p.digest=r.digest
            WHERE r.start<0 OR r.end<=r.start OR r.end>CASE WHEN s.digest=r.digest THEN length(s.content) ELSE length(p.content) END""",
    }
    for key, query in audit.items():
        bad = conn.execute(query).fetchone()[0]
        if bad:
            problems[key] = bad
    if list(conn.execute("PRAGMA main.foreign_key_check")):
        problems["foreign_keys"] = True
    links = _linked_anchors(conn)
    if links["mismatches"]:
        problems["linked_evidence_mismatches"] = links["mismatches"]
    if problems:
        raise ValueError("Invalid canonical anchors: " + json.dumps(problems))
    return {
        "source_digests": "verified",
        "entry_quotes": "verified",
        "verified_pages": "verified",
        "foreign_keys": "verified",
        "linked_evidence": links,
    }


def _linked_anchors(conn):
    refs = []
    for row in conn.execute("SELECT linked_refs_json FROM ccfa_claim_ledger"):
        refs.extend(json.loads(row[0]))
    if library._has_table(conn, "workspace_note_evidence"):
        for row in conn.execute("SELECT refs FROM workspace_note_evidence"):
            refs.extend(json.loads(row[0]))
    for table in ("wiki_exemplars", "agent_experiences"):
        refs.extend(
            dict(r)
            for r in conn.execute(f"""SELECT source_id,digest,evidence_start AS start,
            evidence_end AS end,evidence_quote AS quote FROM {table}""")
        )
    for table in ("wiki_experience_support", "wiki_experience_feedback"):
        refs.extend(dict(r) for r in conn.execute(f"SELECT source_id,digest,start,end,receipt FROM {table}"))
    result = {"checked": 0, "unavailable_historical_version": 0, "legacy_without_offsets": 0, "mismatches": 0}
    result["discussion_paper_versions_unavailable"] = conn.execute("""SELECT count(*) FROM paper_discussions d
        WHERE NOT EXISTS(SELECT 1 FROM sources s WHERE s.source_id=d.paper_id AND s.digest=d.paper_digest)
        AND NOT EXISTS(SELECT 1 FROM prior_publications s WHERE s.source_id=d.paper_id AND s.digest=d.paper_digest)
        AND NOT EXISTS(SELECT 1 FROM workspace_revisions s WHERE s.source_id=d.paper_id AND s.digest=d.paper_digest)""").fetchone()[0]
    for ref in refs:
        start, end = ref.get("start"), ref.get("end")
        if start is None or end is None:
            result["legacy_without_offsets"] += 1
            continue
        sid, version = ref["source_id"], ref["digest"]
        row = None
        for table in ("sources", "prior_publications", "workspace_revisions"):
            row = conn.execute(
                f"""SELECT length(content),substr(content,?,?) FROM {table}
                WHERE source_id=? AND digest=?""",
                (start + 1, end - start, sid, version),
            ).fetchone()
            if row:
                break
        if row is None:
            result["unavailable_historical_version"] += 1
            continue
        value = row[1]
        if (
            not (0 <= start < end <= row[0])
            or ref.get("quote", value) != value
            or (ref.get("receipt") and revisions.receipt(sid, version, start, end, value) != ref["receipt"])
        ):
            result["mismatches"] += 1
        else:
            result["checked"] += 1
    return result


def migrate(source, target, backup_path):
    if len({Path(p).resolve() for p in (source, target, backup_path)}) != 3:
        raise ValueError("Use separate source, backup and target paths")
    if Path(target).exists():
        raise FileExistsError(f"Destination already exists: {target}")
    backup(source, backup_path)
    with _new(target) as temp, closing(_connect(temp, "rw")) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("ATTACH DATABASE ? AS original", (_uri(backup_path),))
        version = conn.execute("PRAGMA original.user_version").fetchone()[0]
        if version not in (1, 2):
            raise ValueError("Expected a legacy version 1 or 2 library")
        tables = _tables(conn, "original")
        if "sources" not in tables:
            raise ValueError("No Research Wiki sources table")
        # Copy even unusual FK ordering, then enforce all links for subsequent changes.
        with conn:
            _clone(conn, "original", tables)
            conn.execute(f"PRAGMA user_version={version}")
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            _archive_exclusions(conn, tables)
            library._migrate(conn)
            conn.execute(
                "INSERT OR REPLACE INTO workspace_meta VALUES('legacy_backup',?)",
                (str(Path(backup_path).resolve()),),
            )
            report = _check(conn, tables)
            anchors = _anchors(conn)
        if conn.execute("PRAGMA main.wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise ValueError("Migration output is still in use and cannot be published")
    return {"backup": str(backup_path), "target": str(target), "tables": report, "anchors": anchors}


def verify(source, target):
    with closing(_connect(target)) as conn:
        conn.execute("ATTACH DATABASE ? AS original", (_uri(source),))
        conn.execute("BEGIN")
        return {"tables": _check(conn, _tables(conn, "original")), "anchors": _anchors(conn)}


def seal(source, backup_path):
    """Exclude a final concurrent legacy write before making the old file read-only for legacy clients."""
    if Path(source).resolve() == Path(backup_path).resolve():
        raise ValueError("Select the distinct migration backup")
    with closing(_connect(source, "rw")) as conn:
        conn.execute("ATTACH DATABASE ? AS original", (_uri(backup_path),))
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA main.user_version").fetchone()[0]
        snapshot_version = conn.execute("PRAGMA original.user_version").fetchone()[0]
        if snapshot_version not in (1, 2) or version not in (snapshot_version, SEAL):
            raise ValueError("Only the original legacy master and its migration snapshot can be sealed")
        old = _tables(conn, "original") & RECORDS
        if old != _tables(conn, "main") & RECORDS:
            raise ValueError("Legacy schema changed after the snapshot")
        for table in sorted(old):
            if (
                _diff(conn, table, "main", "original").fetchone()
                or _diff(conn, table, "original", "main").fetchone()
            ):
                raise ValueError("Legacy library changed after the snapshot; repeat from a fresh backup")
        for table in sorted(old):
            for op in ("insert", "update", "delete"):
                conn.execute(f"""CREATE TRIGGER IF NOT EXISTS {_q("workspace_seal_" + table + "_" + op)}
                    BEFORE {op} ON {_q(table)} BEGIN SELECT RAISE(ABORT,'Legacy library sealed at migration'); END""")
        conn.execute(f"PRAGMA user_version={SEAL}")
        conn.commit()
    return {"sealed": True}


def rollback(source, target, backup_path=None):
    # Build an independent legacy-readable snapshot of the *current* facts. This includes
    # mutations and deletions since cutover, plus the workspace extension tables for a future upgrade.
    with _new(target) as temp, closing(_connect(temp, "rw")) as conn:
        conn.execute("ATTACH DATABASE ? AS live", (_uri(source),))
        conn.execute("BEGIN")
        if conn.execute("PRAGMA live.user_version").fetchone()[0] not in (3, 4, library._SCHEMA_VERSION):
            raise ValueError("Rollback requires a v1 workspace master")
        tables = _tables(conn, "live")
        _clone(conn, "live", tables)
        loc = conn.execute("SELECT value FROM workspace_meta WHERE key='legacy_backup'").fetchone()
        path = backup_path or (loc[0] if loc else None)
        if conn.execute("SELECT 1 FROM workspace_exclusions LIMIT 1").fetchone():
            if not path:
                raise ValueError("Rollback requires the original migration backup")
            conn.execute("ATTACH DATABASE ? AS original", (_uri(path),))
            for t in sorted(_tables(conn, "original") & RECORDS):
                missing = {
                    r[0]
                    for r in conn.execute(
                        "SELECT row_hash FROM workspace_exclusions WHERE table_name=?", (t,)
                    )
                }
                if not missing:
                    continue
                for row in conn.execute(f"SELECT * FROM original.{_q(t)}"):
                    h = (
                        _hash([row[k] for k in row.keys() if k not in ("method_key", "problem_key")])
                        if t == "entries"
                        else _hash(row)
                    )
                    if h in missing:
                        cols = ",".join(map(_q, row.keys()))
                        # An edited post-cutover record wins over the prior, quarantined version.
                        inserted = conn.execute(
                            f"INSERT OR IGNORE INTO main.{_q(t)}({cols}) VALUES({','.join('?' for _ in row)})",
                            tuple(row),
                        ).rowcount
                        key = {"tracked_files": "source_id", "agent_experiences": "exp_id"}.get(t)
                        if not inserted and key:
                            current = conn.execute(
                                f"SELECT * FROM main.{_q(t)} WHERE {_q(key)}=?", (row[key],)
                            ).fetchone()
                            if (
                                current
                                and conn.execute(
                                    """SELECT 1 FROM workspace_policy_rows
                                WHERE table_name=? AND old_hash=? AND new_hash=?""",
                                    (t, h, _hash(current)),
                                ).fetchone()
                            ):
                                update = ",".join(_q(col) + "=?" for col in row.keys() if col != key)
                                conn.execute(
                                    f"UPDATE main.{_q(t)} SET {update} WHERE {_q(key)}=?",
                                    (*[row[col] for col in row.keys() if col != key], row[key]),
                                )
                        missing.remove(h)
                if missing:
                    raise ValueError("Original backup does not match quarantine hashes")
        # Extensions may be retained in a v2 file; old clients do not need to understand them.
        from . import experience

        experience.ensure_schema(conn)
        workspace.install(conn)
        if path:
            # Restore empty optional legacy lookup structures from the original schema.
            if not any(r[1] == "original" for r in conn.execute("PRAGMA database_list")):
                conn.execute("ATTACH DATABASE ? AS original", (_uri(path),))
            for row in conn.execute("""SELECT name,sql FROM original.sqlite_schema
                    WHERE type='table' AND name IN ('wiki_concepts','wiki_concept_vectors')"""):
                conn.execute(row["sql"])
        conn.execute("PRAGMA user_version=2")
        if list(conn.execute("PRAGMA main.foreign_key_check")):
            raise ValueError("Rollback would leave invalid foreign keys")
        conn.commit()
    return {"target": str(target), "legacy_schema": 2, "includes_post_cutover_writes": True}


def upgrade(source):
    """Apply compatible workspace additions to an existing v1 master in one transaction."""
    path = Path(source).resolve(strict=True)
    with closing(_connect(path)) as preflight:
        start = preflight.execute("PRAGMA user_version").fetchone()[0]
        if start not in (3,4,library._SCHEMA_VERSION) or not library._has_table(preflight,"workspace_meta"):
            raise ValueError("Select an existing migrated Research Wiki workspace. Legacy masters require migrate.")
        identity = preflight.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()[0]
    with library._connection(str(path),write=True) as conn:
        actual = conn.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()[0]
        if actual != identity or list(conn.execute("PRAGMA foreign_key_check")):
            raise ValueError("Upgrade failed its workspace identity or reference check")
        return {"previous_schema":start,"schema":conn.execute("PRAGMA user_version").fetchone()[0],
                "library_uuid":actual,"changed":start!=library._SCHEMA_VERSION}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("migrate", "verify", "seal", "rollback", "upgrade"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--source", required=True)
        if action not in ("seal","upgrade"):
            cmd.add_argument("--target", required=True)
        if action in ("seal", "migrate", "rollback"):
            cmd.add_argument("--backup", required=action != "rollback")
    args = parser.parse_args()
    if args.action == "migrate":
        result = migrate(args.source, args.target, args.backup)
    elif args.action == "seal":
        result = seal(args.source, args.backup)
    elif args.action == "verify":
        result = verify(args.source, args.target)
    elif args.action == "upgrade":
        result = upgrade(args.source)
    else:
        result = rollback(args.source, args.target, args.backup)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
