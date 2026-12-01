"""SQLite storage for source snapshots and grounded, reviewed findings."""

from collections.abc import Iterator
from contextlib import closing, contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from . import keyword_index, pdf_ast, revisions
from .cancellation import check_cancelled, guard_connection


_SOURCES_SQL = """
    CREATE TABLE IF NOT EXISTS sources (
        source_id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        content TEXT NOT NULL,
        digest TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'ready')),
        summary TEXT NOT NULL DEFAULT '',
        updated_at INTEGER NOT NULL
    )
"""
_ENTRIES_SQL = """
    CREATE TABLE IF NOT EXISTS entries (
        source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL,
        problem TEXT NOT NULL,
        method TEXT NOT NULL,
        gap TEXT NOT NULL,
        claim TEXT NOT NULL,
        condition TEXT NOT NULL,
        evidence TEXT NOT NULL,
        evidence_start INTEGER NOT NULL,
        evidence_page INTEGER CHECK (evidence_page > 0),
        interpretation TEXT NOT NULL,
        PRIMARY KEY (source_id, ordinal)
    )
"""
_FILES_SQL = """
    CREATE TABLE IF NOT EXISTS tracked_files (
        path_key TEXT PRIMARY KEY,
        source_id TEXT NOT NULL UNIQUE,
        stamp TEXT NOT NULL,
        digest TEXT NOT NULL,
        excluded INTEGER NOT NULL DEFAULT 0 CHECK (excluded IN (0, 1))
    )
"""
_DISCUSSIONS_SQL = """
    CREATE TABLE IF NOT EXISTS paper_discussions (
        note_id TEXT PRIMARY KEY REFERENCES sources(source_id) ON DELETE CASCADE,
        paper_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
        paper_digest TEXT NOT NULL
    )
"""
_SOURCE = "s.source_id, s.kind, s.title, s.digest"
_PUBLISHED = f"{_SOURCE}, s.current_digest, s.pending_update"
_ENTRY = "e.ordinal, e.problem, e.method, e.gap, e.claim, e.condition, e.evidence, e.evidence_start, e.interpretation"
_LABELS = ("problem", "method", "claim", "gap")
_RELATIONS = {
    "problem": "studies",
    "method": "uses",
    "claim": "reports",
    "gap": "identifies_gap",
}
_LABEL_TITLES = {"problem": "研究问题", "method": "方法", "claim": "来源主张", "gap": "研究空白"}
_GRAPH_EVIDENCE_LIMIT = 500
_PAGE_EVIDENCE_LIMIT = 1600
_SHA256 = re.compile(r"[0-9a-f]{64}")
_WORDS = re.compile(r"[\u3400-\u9fff]+|[^\W_]+", re.UNICODE)
_MARKDOWN = re.compile(r"([\\`*_\[\]{}()<>#+!|~\-])")
_REVIEW_STATES = {"supported", "contradicted", "insufficient"}
_REVIEW_PRIORITY = {"unreviewed": 1, "supported": 0, "insufficient": 2, "contradicted": 3}
_ENTRY_VALUES = (*_LABELS, "condition", "interpretation", "evidence", "evidence_start", "evidence_page")
_REVIEW_VALUES = ("review_status", "review_reason", "reviewer", "reviewed_at")
_SCHEMA_VERSION = 5


class FileExcludedError(ValueError):
    """A background import encountered an excluded file registration."""


def _text(value: object, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if "\x00" in value:
        raise ValueError(f"{name} must not contain NUL characters")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must not be blank")
    return value


def _integer(value: object, name: str, minimum: int, maximum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _digest(value: str) -> str:
    value = _text(value, "digest")
    if not _SHA256.fullmatch(value):
        raise ValueError("digest must be a lowercase SHA-256 hex string")
    return value


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _entry_annotations(conn: sqlite3.Connection) -> str:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(entries)")}
    fields = {"evidence_page": "NULL", "evidence_page_verified": "0", "review_status": "'unreviewed'",
              "review_reason": "''", "reviewer": "''", "reviewed_at": "NULL"}
    return ", ".join(f"e.{name}" if name in columns else f"{fallback} AS {name}" for name, fallback in fields.items())


def _row_dict(row: sqlite3.Row) -> dict:
    result = dict(row)
    for key in ("pending_update", "evidence_page_verified"):
        if key in result:
            result[key] = bool(result[key])
    return result


def _published_sources(conn: sqlite3.Connection) -> str:
    return revisions.publication_table(conn)


def _enable_wal(conn: sqlite3.Connection) -> None:
    # SQLite can return SQLITE_BUSY immediately when two first writers switch journal mode.
    deadline = time.monotonic() + 15
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL").fetchone()
            return
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower() or time.monotonic() >= deadline:
                raise
            time.sleep(.05)


def _migrate(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
        _migrate_base(conn)
    repair_label_index(conn)
    if not (_has_table(conn,"source_sections") and _has_table(conn,"source_references")):
        pdf_ast.install(conn)
    from . import workspace
    workspace.install(conn)
    conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")


def repair_label_index(conn: sqlite3.Connection) -> None:
    # Some v1 publications have populated original labels but empty derived keys.
    from . import knowledge
    conn.create_function("wiki_raw_label", 1, knowledge.label_key, deterministic=True)
    for label in knowledge.ALIAS_TYPES:
        conn.execute(f"UPDATE entries SET {label}_key=wiki_raw_label({label}) "
                     f"WHERE {label}_key<>wiki_raw_label({label})")


def _migrate_base(conn: sqlite3.Connection) -> None:
    from . import files, knowledge
    conn.execute(_SOURCES_SQL)
    conn.execute(_ENTRIES_SQL)
    conn.execute(_FILES_SQL)
    files.ensure_schema(conn)
    revisions.ensure_schema(conn)
    conn.execute(knowledge._ALIAS_SQL)
    conn.execute("CREATE INDEX IF NOT EXISTS wiki_alias_target ON wiki_label_aliases(label_type, target_key)")
    conn.create_function("wiki_raw_label", 1, knowledge.label_key, deterministic=True)
    for label in knowledge.ALIAS_TYPES:
        conn.execute(f"ALTER TABLE entries ADD COLUMN {label}_key TEXT NOT NULL DEFAULT ''")
        conn.execute(f"UPDATE entries SET {label}_key=wiki_raw_label({label})")
        conn.execute(f"CREATE INDEX entries_by_{label} ON entries({label}_key,source_id,ordinal)")


@contextmanager
def _connection(db: str, *, write: bool = False, create: bool = False) -> Iterator[sqlite3.Connection | None]:
    path = Path(_text(db, "db"))
    if not path.is_absolute():
        raise ValueError("db must be an absolute file path")
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.exists():
        yield None
        return

    mode = "rwc" if create else "rw" if write else "ro"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        guard_connection(conn)
        conn.execute("PRAGMA foreign_keys = ON")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > _SCHEMA_VERSION:
            raise ValueError("This library requires a newer version of the research wiki plugin.")
        if write and version in (1,2) and _has_table(conn, "sources"):
            raise ValueError("This legacy master is read-only. Migrate to a separate v1 master before writing.")
        if write and version < _SCHEMA_VERSION and (create or _has_table(conn, "sources")):
            _enable_wal(conn)
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        with conn:
            if not create and not _has_table(conn, "sources"):
                yield None
                return
            if write and version < _SCHEMA_VERSION:
                # The version may have changed while waiting for another writer.
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version > _SCHEMA_VERSION:
                    raise ValueError("This library requires a newer version of the research wiki plugin.")
                if version < _SCHEMA_VERSION:
                    _migrate(conn)
            yield conn
            if write:
                check_cancelled()


def _metadata(conn: sqlite3.Connection, source_id: str) -> dict | None:
    published = _published_sources(conn)
    row = conn.execute(f"""
        SELECT {_SOURCE}, s.status, s.updated_at, p.digest AS published_digest, p.no_findings_reason,
            coalesce(p.pending_update, 0) AS pending_update,
            (SELECT count(*) FROM entries AS e WHERE e.source_id = s.source_id) AS entry_count
        FROM sources AS s LEFT JOIN {published} AS p ON p.source_id = s.source_id WHERE s.source_id = ?
    """, (source_id,)).fetchone()
    return _row_dict(row) if row else None


def _file_registration(conn: sqlite3.Connection, column: str, value: str) -> dict | None:
    if not _has_table(conn, "tracked_files"):
        return None
    row = conn.execute(f"""
        SELECT source_id, path_key, stamp, digest, excluded FROM tracked_files WHERE {column} = ?
    """, (value,)).fetchone()
    return {**dict(row), "excluded": bool(row["excluded"])} if row else None


def tracked_file(db: str, path_key: str) -> dict | None:
    path_key = _text(path_key, "path_key")
    with _connection(db) as conn:
        return _file_registration(conn, "path_key", path_key) if conn else None


def source_path(db: str, source_id: str) -> dict | None:
    source_id = _text(source_id, "source_id")
    with _connection(db) as conn:
        return _file_registration(conn, "source_id", source_id) if conn else None


def _check_expected_digest(previous, expected_digest):
    if expected_digest is not None:
        expected = _digest(expected_digest)
        if not previous or previous["digest"] != expected:
            raise ValueError("source is missing or its digest has changed; read the current source before retrying")


def put(db: str, source_id: str, kind: str, title: str, content: str, digest: str,
        file_info: dict | None = None, page_ranges: list[dict] | None = None, *,
        connection: sqlite3.Connection | None = None, expected_digest: str | None = None,
        discussion: bool = False) -> dict:
    """Stage new text while keeping the most recently published snapshot queryable."""
    source_id = _text(source_id, "source_id")
    kind = _text(kind, "kind").strip()
    title = _text(title, "title").strip()
    content = _text(content, "content")
    digest = _digest(digest)
    if hashlib.sha256(content.encode("utf-8")).hexdigest() != digest:
        raise ValueError("digest does not match the UTF-8 content")
    if kind in ("trajectory", "note", "chat"):
        from . import trajectory
        if kind == "trajectory" or trajectory.structured_log(content):
            trajectory.accepted(content)
    ranges = revisions.page_ranges(page_ranges, len(content))
    if file_info is not None:
        if not isinstance(file_info, dict):
            raise TypeError("file_info must be a dictionary")
        path_key = _text(file_info.get("path_key"), "file_info.path_key")
        stamp = _text(file_info.get("stamp"), "file_info.stamp")
        allow_restore = file_info.get("allow_restore", True)
        if not isinstance(allow_restore, bool):
            raise TypeError("file_info.allow_restore must be a boolean")
        expected_stamp = file_info.get("expected_stamp")
        if expected_stamp is not None:
            expected_stamp = _text(expected_stamp, "file_info.expected_stamp")
    if ranges and (file_info is None or not path_key.lower().endswith(".pdf")):
        raise ValueError("structured PDF page ranges require a PDF file registration")
    with (nullcontext(connection) if connection is not None else _connection(db, write=True, create=True)) as conn:
        bound = _file_registration(conn, "source_id", source_id)
        if file_info is None:
            if bound is not None:
                raise ValueError("file-backed sources must be updated from their registered path")
        else:
            if bound is not None and bound["path_key"] != path_key:
                raise ValueError("source is already registered to another path")
            other = _file_registration(conn, "path_key", path_key)
            if other is not None and other["source_id"] != source_id:
                raise ValueError("path is already registered to another source")
            if other is not None and other["excluded"] and not allow_restore:
                raise FileExcludedError("background import cannot restore an excluded file")
            current_stamp = other["stamp"] if other is not None else None
            if "expected_stamp" in file_info and current_stamp not in (expected_stamp, stamp):
                raise ValueError("file registration changed while importing; retry the import")
        previous = _metadata(conn, source_id)
        _check_expected_digest(previous, expected_digest)
        if not discussion and _has_table(conn, "paper_discussions") and conn.execute(
            "SELECT 1 FROM paper_discussions WHERE note_id = ?", (source_id,)
        ).fetchone():
            if not previous or (kind, title, digest) != (previous["kind"], previous["title"], previous["digest"]):
                raise ValueError("Use discussion_save to update a paper's linked discussion note.")
        changed = previous is None or previous["digest"] != digest
        if changed:
            if previous:
                revisions.archive(conn, source_id)
            revisions.preserve_publication(conn, source_id)
            conn.execute("""
                INSERT INTO sources (source_id, kind, title, content, digest, status, updated_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    kind = excluded.kind, title = excluded.title, content = excluded.content,
                    digest = excluded.digest, status = 'pending', summary = '', no_findings_reason = '',
                    updated_at = excluded.updated_at
            """, (source_id, kind, title, content, digest, time.time_ns()))
            conn.execute("DELETE FROM checkpoints WHERE source_id = ?", (source_id,))
            conn.execute("""
                DELETE FROM source_pages WHERE source_id = ? AND digest <> ? AND NOT EXISTS (
                    SELECT 1 FROM prior_publications AS p
                    WHERE p.source_id = source_pages.source_id AND p.digest = source_pages.digest)
            """, (source_id, digest))
        elif (kind, title) != (previous["kind"], previous["title"]):
            conn.execute("UPDATE sources SET kind = ?, title = ?, updated_at = ? WHERE source_id = ?",
                         (kind, title, time.time_ns(), source_id))
            keyword_index.update_summary(conn, source_id)
        if changed:
            keyword_index.update_raw(conn, source_id, content)
        new_ranges = ranges is not None and ranges != _ranges(conn, source_id, digest)
        if new_ranges:
            conn.execute("DELETE FROM source_pages WHERE source_id = ? AND digest = ?", (source_id, digest))
            conn.executemany("INSERT INTO source_pages (source_id, digest, page, start, end) VALUES (?, ?, ?, ?, ?)",
                             [(source_id, digest, *page) for page in ranges])
            if not changed and previous["status"] == "ready":
                existing = conn.execute("SELECT ordinal, evidence_start FROM entries WHERE source_id = ?", (source_id,))
                positions = [(row["ordinal"], revisions.page_at(ranges, row["evidence_start"])) for row in existing]
                conn.executemany("UPDATE entries SET evidence_page = ?, evidence_page_verified = ? WHERE source_id = ? AND ordinal = ?",
                                 [(page, page is not None, source_id, ordinal) for ordinal, page in positions])
            if not changed:
                for draft in _checkpoint_rows(conn, source_id, digest, drafts=True):
                    entries = json.loads(draft["entries"])
                    for entry in entries:
                        entry["evidence_page"] = revisions.page_at(ranges, entry["evidence_start"])
                    conn.execute("""UPDATE checkpoints SET entries = ? WHERE source_id = ? AND digest = ?
                                    AND start = ? AND end = ?""",
                                 (json.dumps(entries, ensure_ascii=False), source_id, digest, draft["start"], draft["end"]))
        if changed or new_ranges:
            pdf_ast.index_snapshot(conn, source_id, digest, content, ranges)
            pdf_ast.prune(conn, source_id, digest)
        if file_info is not None:
            conn.execute("""
                INSERT INTO tracked_files (path_key, source_id, stamp, digest) VALUES (?, ?, ?, ?)
                ON CONFLICT(path_key) DO UPDATE SET stamp = excluded.stamp, digest = excluded.digest, excluded = 0
            """, (path_key, source_id, stamp, digest))
        return {**_metadata(conn, source_id), "changed": changed}


def _anchored_entries(entries, content, ranges, start=0, end=None):
    from . import evidence as evidence_check

    if not isinstance(entries, list):
        raise TypeError("entries must be a list")
    end = len(content) if end is None else end
    anchored = []
    for index, entry in enumerate(entries):
        name = f"entries[{index}]"
        if not isinstance(entry, dict):
            raise TypeError(f"{name} must be a dictionary")
        fields = (*_LABELS, "condition", "interpretation")
        result = {field: _text(entry.get(field, ""), f"{name}.{field}", allow_empty=True).strip()
                  for field in fields}
        if not any(_label_key(result[label]) for label in _LABELS):
            raise ValueError(f"{name} needs at least one problem, method, claim, or gap")
        quote = _text(entry.get("evidence"), f"{name}.evidence")
        wanted_page = entry.get("evidence_page")
        if wanted_page is not None:
            wanted_page = _integer(wanted_page, f"{name}.evidence_page", 1, 2**31 - 1)
        position = entry.get("evidence_start")
        if position is None:
            found = content.find(quote, start, end)
            while found >= 0:
                if wanted_page is None or revisions.page_at(ranges, found) == wanted_page:
                    if position is not None:
                        raise ValueError(f"{name}.evidence occurs more than once; provide evidence_start, page, or more context")
                    position = found
                found = content.find(quote, found + 1, end)
            if position is None:
                raise ValueError(f"{name}.evidence was not found in the acknowledged text and requested page")
        else:
            position = _integer(position, f"{name}.evidence_start", start, end - 1)
            if not content.startswith(quote, position, end):
                raise ValueError(f"{name}.evidence does not match evidence_start in the acknowledged text")
        page = revisions.page_at(ranges, position)
        if wanted_page is not None and wanted_page != page:
            raise ValueError(f"{name}.evidence_page does not match the parser's PDF page range")
        warnings = evidence_check.check_review(result["claim"], quote)
        if warnings:
            raise ValueError(f"{name}.claim needs correction or a different quote: {'; '.join(warnings)}")
        result.update(evidence=quote, evidence_start=position, evidence_page=page)
        anchored.append(result)
    return anchored


def _no_findings(entries: list, reason: str | None) -> str:
    if reason is not None:
        reason = _text(reason, "no_findings_reason").strip()
    if entries and reason:
        raise ValueError("no_findings_reason only applies to empty entries")
    if not entries and not reason:
        raise ValueError("empty entries require an explicit no_findings_reason")
    return reason or ""


def _staged_content(conn: sqlite3.Connection | None, source_id: str, digest: str) -> str:
    row = conn.execute("SELECT digest, content FROM sources WHERE source_id = ?",
                       (source_id,)).fetchone() if conn else None
    if not row or row["digest"] != digest:
        raise ValueError("source is missing or digest has changed")
    return row["content"]


def _ranges(conn: sqlite3.Connection, source_id: str, digest: str) -> list[tuple[int, int, int]]:
    if not _has_table(conn, "source_pages"):
        return []
    return [tuple(row) for row in conn.execute("""
        SELECT page, start, end FROM source_pages WHERE source_id = ? AND digest = ? ORDER BY start
    """, (source_id, digest))]


def _checkpoint_rows(conn: sqlite3.Connection, source_id: str, digest: str, *, drafts: bool = False) -> list[sqlite3.Row]:
    if not _has_table(conn, "checkpoints"):
        return []
    fields = "start, end, summary, no_findings_reason, entries" if drafts else "start, end"
    return conn.execute(f"""
        SELECT {fields} FROM checkpoints WHERE source_id = ? AND digest = ? ORDER BY start, end
    """, (source_id, digest)).fetchall()


def _progress(conn: sqlite3.Connection, source_id: str, limit: int, offset: int, include_entries: bool) -> dict:
    meta = _metadata(conn, source_id)
    if meta is None:
        raise ValueError("source not found")
    total = conn.execute("SELECT length(content) FROM sources WHERE source_id = ?", (source_id,)).fetchone()[0]
    digest = meta["digest"]
    rows = _checkpoint_rows(conn, source_id, digest)
    covered, gap = revisions.coverage(rows, total)
    chunks = []
    if rows:
        # A previous release's database can be opened read-only before it is upgraded.
        has_notes = any(column["name"] == "notes" for column in conn.execute("PRAGMA table_info(checkpoints)"))
        fields = "start, end, summary, no_findings_reason," + ("notes" if has_notes else "'[]' AS notes")
        if include_entries:
            fields += ", entries"
        chunks = [dict(row) for row in conn.execute(f"""
            SELECT {fields} FROM checkpoints WHERE source_id = ? AND digest = ? ORDER BY start, end LIMIT ? OFFSET ?
        """, (source_id, digest, limit, offset))]
        for chunk in chunks:
            chunk["notes"] = json.loads(chunk["notes"])
            if include_entries:
                chunk["entries"] = json.loads(chunk["entries"])
    seek = offset + len(chunks)
    return {**meta, "total_length": total, "covered_chars": covered, "next_read_offset": gap,
            "complete": gap is None, "checkpoint_count": len(rows), "checkpoints": chunks,
            "next_offset": seek if seek < len(rows) else None}


def progress(db: str, source_id: str, limit: int = 30, offset: int = 0, include_entries: bool = False) -> dict:
    source_id = _text(source_id, "source_id")
    limit = _integer(limit, "limit", 1, 200)
    offset = _integer(offset, "offset", 0, 2**63 - 1)
    if not isinstance(include_entries, bool):
        raise TypeError("include_entries must be a boolean")
    with _connection(db) as conn:
        if not conn:
            raise ValueError("source not found")
        return _progress(conn, source_id, limit, offset, include_entries)


def checkpoint(db: str, source_id: str, digest: str, offset: int, end: int, receipt: str,
               summary: str, entries: list[dict], no_findings_reason: str | None = None,
               assessments: list[dict] | None = None, notes: list[str] | None = None) -> dict:
    """Acknowledge one read range and persist what was distilled from it."""
    source_id, digest = _text(source_id, "source_id"), _digest(digest)
    offset = _integer(offset, "offset", 0, 2**63 - 2)
    end = _integer(end, "end", offset + 1, 2**63 - 1)
    receipt = _text(receipt, "receipt")
    summary = _text(summary, "summary").strip()
    if notes is None:
        notes = []
    if not isinstance(notes, list) or len(notes) > 50:
        raise ValueError("notes must be a list of at most 50 messages")
    notes = [_text(note, "note")[:600] for note in notes]
    with _connection(db, write=True) as conn:
        from . import task_lease
        task_lease.guard_connection(conn,source_id,digest)
        content = _staged_content(conn, source_id, digest)
        if end > len(content) or end - offset > 120000 or receipt != revisions.receipt(source_id, digest, offset, end, content[offset:end]):
            raise ValueError("read receipt does not match this acknowledged range and source revision")
        if assessments is not None and conn.execute(
            "SELECT 1 FROM checkpoints WHERE source_id=? AND digest=? AND start=? AND end=?",
            (source_id, digest, offset, end),
        ).fetchone():
            # Concurrent automatic extractions may finish out of order. Keep the
            # first durable result even if another task already published it.
            return _progress(conn, source_id, 30, 0, False)
        if _metadata(conn, source_id)["status"] == "ready":
            raise ValueError("this source revision is already published; use review for an existing entry")
        anchored = _anchored_entries(entries, content, _ranges(conn, source_id, digest), offset, end)
        reason = _no_findings(anchored, no_findings_reason)
        if assessments is not None:
            if not isinstance(assessments, list) or len(assessments) != len(anchored):
                raise ValueError("assessments must contain exactly one review for each entry")
            for entry, assessment in zip(anchored, assessments):
                if not isinstance(assessment, dict) or assessment.get("status") not in _REVIEW_STATES:
                    raise ValueError("each assessment requires a supported, contradicted, or insufficient status")
                entry.update(review_status=assessment["status"], reviewer="model", reviewed_at=time.time_ns(),
                             review_reason=_text(assessment.get("reason"), "assessment reason").strip())
        conn.execute("""
            INSERT INTO checkpoints (source_id, digest, start, end, summary, entries, no_findings_reason, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id, digest, start, end) DO UPDATE SET
                summary = excluded.summary, entries = excluded.entries, no_findings_reason = excluded.no_findings_reason,
                notes = excluded.notes
        """, (source_id, digest, offset, end, summary, json.dumps(anchored, ensure_ascii=False), reason,
              json.dumps(notes, ensure_ascii=False)))
        return _progress(conn, source_id, 30, 0, False)


def finalize(db: str, source_id: str, digest: str, summary: str | None = None,
             entries: list[dict] | None = None, no_findings_reason: str | None = None) -> dict:
    """Atomically publish a complete revision, merging stored drafts if no overrides are supplied."""
    source_id, digest = _text(source_id, "source_id"), _digest(digest)
    with _connection(db, write=True) as conn:
        from . import task_lease
        task_lease.guard_connection(conn,source_id,digest)
        content = _staged_content(conn, source_id, digest)
        meta = _metadata(conn, source_id)
        drafts = _checkpoint_rows(conn, source_id, digest, drafts=True)
        _, gap = revisions.coverage(drafts, len(content))
        if gap is not None:
            raise ValueError(f"cannot publish with incomplete coverage; next unacknowledged offset is {gap}")
        if summary is None:
            summary = "\n\n".join(dict.fromkeys(row["summary"] for row in drafts))
        summary = _text(summary, "summary").strip()
        candidates = {}
        for row in drafts:
            for entry in json.loads(row["entries"]):
                key = tuple(entry[field] for field in _ENTRY_VALUES)
                previous = candidates.get(key)
                if not previous or _REVIEW_PRIORITY[entry.get("review_status", "unreviewed")] > _REVIEW_PRIORITY[previous.get("review_status", "unreviewed")]:
                    candidates[key] = entry
        explicit_entries = entries is not None
        if not explicit_entries:
            entries = list(candidates.values())
            if not entries and no_findings_reason is None:
                no_findings_reason = "\n\n".join(dict.fromkeys(row["no_findings_reason"] for row in drafts))
        anchored = _anchored_entries(entries, content, _ranges(conn, source_id, digest))
        reason = _no_findings(anchored, no_findings_reason)
        keys = dict.fromkeys(tuple(entry[field] for field in _ENTRY_VALUES) for entry in anchored)
        if explicit_entries and set(keys) != candidates.keys():
            raise ValueError("explicit entries must match the complete set of acknowledged checkpoint entries")
        if meta["status"] == "ready":
            return {**meta, "changed": False}
        rows = []
        for index, values in enumerate(keys):
            entry = candidates[values]
            review = (entry[field] for field in _REVIEW_VALUES) if "review_status" in entry else ("unreviewed", "", "", None)
            rows.append((source_id, index, *values, entry["evidence_page"] is not None, *review,
                         _label_key(entry["problem"]), _label_key(entry["method"])))
        revisions.archive_prior(conn, source_id)
        conn.execute("DELETE FROM entries WHERE source_id = ?", (source_id,))
        conn.executemany("""
            INSERT INTO entries (source_id, ordinal, problem, method, claim, gap, condition, interpretation,
                                 evidence, evidence_start, evidence_page, evidence_page_verified,
                                 review_status, review_reason, reviewer, reviewed_at, problem_key, method_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)
        conn.execute("""
            UPDATE sources SET status = 'ready', summary = ?, no_findings_reason = ?, updated_at = ? WHERE source_id = ?
        """, (summary, reason, time.time_ns(), source_id))
        keyword_index.update_entries(conn, source_id)
        keyword_index.update_summary(conn, source_id)
        conn.execute("DELETE FROM prior_publications WHERE source_id = ?", (source_id,))
        pdf_ast.prune(conn, source_id, digest)
        conn.execute("DELETE FROM source_pages WHERE source_id = ? AND digest <> ?", (source_id, digest))
        return {**_metadata(conn, source_id), "changed": True, "no_findings_reason": reason}


def commit(db: str, source_id: str, digest: str, summary: str, entries: list[dict],
           no_findings_reason: str | None = None) -> dict:
    """Publish explicit findings after all source text has acknowledged coverage."""
    return finalize(db, source_id, digest, summary, entries, no_findings_reason)


def entry_at(conn: sqlite3.Connection, source_id: str, digest: str, ordinal: int) -> dict | None:
    row = conn.execute(f"""
        SELECT {_PUBLISHED}, {_ENTRY}, {_entry_annotations(conn)}
        FROM {_published_sources(conn)} AS s JOIN entries AS e USING (source_id)
        WHERE s.source_id = ? AND s.digest = ? AND e.ordinal = ?
    """, (source_id, digest, ordinal)).fetchone()
    return _row_dict(row) if row else None


def source_stale(conn: sqlite3.Connection, source_id: str, digest: str) -> bool:
    row = conn.execute("SELECT digest FROM sources WHERE source_id = ?", (source_id,)).fetchone()
    return row is None or row["digest"] != digest


def review(db: str, source_id: str, digest: str, ordinal: int, status: str, reason: str, reviewer: str = "human") -> dict:
    """Record an explicit independent judgement for a published entry."""
    from . import evidence as evidence_check

    source_id, digest = _text(source_id, "source_id"), _digest(digest)
    ordinal = _integer(ordinal, "ordinal", 0, 2**63 - 1)
    status = _text(status, "status")
    if status not in _REVIEW_STATES:
        raise ValueError("review status must be supported, contradicted, or insufficient")
    reason, reviewer = _text(reason, "reason").strip(), _text(reviewer, "reviewer").strip()
    with _connection(db, write=True) as conn:
        entry = entry_at(conn, source_id, digest, ordinal) if conn else None
        if entry is None:
            raise ValueError("published entry is missing or its digest has changed")
        if status == "supported":
            warnings = evidence_check.check_review(entry["claim"], entry["evidence"])
            if warnings:
                raise ValueError(f"cannot mark the entry supported: {'; '.join(warnings)}")
        conn.execute("UPDATE entries SET review_status = ?, review_reason = ?, reviewer = ?, reviewed_at = ? "
                     "WHERE source_id = ? AND ordinal = ?", (status, reason, reviewer, time.time_ns(), source_id, ordinal))
        return entry_at(conn, source_id, digest, ordinal)


def remove(db: str, source_id: str, *, expected_digest: str | None = None) -> bool:
    source_id = _text(source_id, "source_id")
    with _connection(db, write=True) as conn:
        if expected_digest is not None:
            _check_expected_digest(_metadata(conn, source_id) if conn else None, expected_digest)
        if not conn:
            return False
        conn.execute("UPDATE tracked_files SET excluded = 1 WHERE source_id = ?", (source_id,))
        return bool(conn.execute("DELETE FROM sources WHERE source_id = ?", (source_id,)).rowcount)


def get_source_metadata(db: str, source_id: str) -> dict | None:
    source_id = _text(source_id, "source_id")
    with _connection(db) as conn:
        return _metadata(conn, source_id) if conn else None


def _discussion_rows(conn, paper_id: str, paper_digest: str, limit: int, offset: int) -> list[dict]:
    if not _has_table(conn, "paper_discussions"):
        return []
    return [{**dict(row), "paper_changed": bool(row["paper_changed"]), "note_revision":str(row["updated_at"]),
             "evidence": _note_refs(conn,row["source_id"],row["digest"])} for row in conn.execute("""
        SELECT s.source_id, s.title, s.digest, s.updated_at, substr(s.content, 1, 160) AS preview, d.paper_digest,
            d.paper_digest != ? AS paper_changed
        FROM paper_discussions d JOIN sources s ON s.source_id = d.note_id
        WHERE d.paper_id = ? ORDER BY s.updated_at DESC, s.source_id LIMIT ? OFFSET ?
    """, (paper_digest, paper_id, limit, offset))]


def _note_refs(conn,note_id,digest):
    if not _has_table(conn,"workspace_note_evidence"):
        return []
    row = conn.execute("SELECT refs FROM workspace_note_evidence WHERE note_id=? AND note_digest=?", (note_id,digest)).fetchone()
    return json.loads(row[0]) if row else []


def discussion_notes(db: str, paper_id: str, limit: int = 20, offset: int = 0) -> dict:
    paper_id = _text(paper_id, "paper_id")
    limit = _integer(limit, "limit", 1, 100)
    offset = _integer(offset, "offset", 0, 2**63 - 1)
    with _connection(db) as conn:
        paper = _metadata(conn, paper_id) if conn else None
        if paper is None or paper["kind"] != "paper":
            raise ValueError("Select an existing paper by its source_id.")
        notes = _discussion_rows(conn, paper_id, paper["digest"], limit + 1, offset)
        return {"paper_id": paper_id, "paper_digest": paper["digest"], "notes": notes[:limit],
                "next_offset": offset + limit if len(notes) > limit else None}


def discussion_save(db: str, paper_id: str, paper_digest: str, content: str,
                    source_id: str | None = None, expected_digest: str | None = None,
                    evidence_refs: list | None = None, expected_revision: str | None = None) -> dict:
    """Save selected takeaways as a note linked to the paper revision the user discussed."""
    paper_id = _text(paper_id, "paper_id")
    paper_digest = _digest(paper_digest)
    content = _text(content, "content").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not content or len(content) > 6000:
        raise ValueError("Save 1–6000 characters of selected discussion takeaways.")
    if (source_id is None) != (expected_digest is None):
        raise ValueError("An edit requires both the note source_id and its expected_digest.")
    content_digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    editing = source_id is not None
    if not editing:
        key = json.dumps([paper_id, paper_digest, content_digest], ensure_ascii=False)
        source_id = "paper-discussion:" + hashlib.sha256(key.encode("utf-8")).hexdigest()
    with _connection(db, write=True) as conn:
        paper = _metadata(conn, paper_id) if conn else None
        if paper is None or paper["kind"] != "paper":
            raise ValueError("Select an existing paper by its source_id.")
        if paper["digest"] != paper_digest:
            raise ValueError("The paper revision has changed. Reopen the paper before saving the note.")
        conn.execute(_DISCUSSIONS_SQL)
        conn.execute("CREATE INDEX IF NOT EXISTS paper_discussions_by_paper ON paper_discussions(paper_id)")
        previous = _metadata(conn, source_id)
        relation = conn.execute("SELECT paper_id, paper_digest FROM paper_discussions WHERE note_id = ?",
                                (source_id,)).fetchone()
        if previous and (not relation or relation["paper_id"] != paper_id):
            raise ValueError("This note source_id is not linked to the selected paper.")
        pinned_digest = relation["paper_digest"] if relation else paper_digest
        old_refs = _note_refs(conn,source_id,previous["digest"]) if previous else []
        refs = old_refs
        if evidence_refs is not None:
            from . import grounding
            if not isinstance(evidence_refs,list) or len(evidence_refs)>64:
                raise ValueError("Supply at most 64 original paper citations")
            if evidence_refs and pinned_digest != paper_digest:
                raise ValueError("Create a new discussion note for citations from the newer paper revision")
            refs = []
            for r in evidence_refs:
                if not isinstance(r,dict) or r.get("source_id",paper_id)!=paper_id or r.get("digest",pinned_digest)!=pinned_digest:
                    raise ValueError("Discussion citations must belong to the selected paper revision")
                anchor=grounding.anchor(conn,{**r,"source_id":paper_id,"digest":pinned_digest})
                if r.get("quote",anchor["quote"])!=anchor["quote"]:
                    raise ValueError("Discussion quote does not match the paper")
                refs.append(anchor)
        if previous and previous["digest"] == content_digest and refs==old_refs:
            return {**previous, "paper_id": paper_id, "paper_digest": pinned_digest, "changed": False,
                    "note_revision":str(previous["updated_at"]),"evidence":refs}
        if editing:
            _check_expected_digest(previous, expected_digest)
            if (expected_revision is not None or refs!=old_refs) and str(expected_revision)!=str(previous["updated_at"]):
                raise ValueError("Discussion note changed; reload its note_revision before editing its citations")
        elif previous:
            raise ValueError("This discussion note was edited. Read it before applying another change.")
        title = f"{paper['title']} · 讨论要点"
        put(db, source_id, "note", title, content, content_digest, connection=conn, discussion=True)
        conn.execute("""
            INSERT INTO paper_discussions (note_id, paper_id, paper_digest) VALUES (?, ?, ?)
            ON CONFLICT(note_id) DO NOTHING
        """, (source_id, paper_id, pinned_digest))
        conn.execute("UPDATE sources SET status = 'ready', updated_at = ? WHERE source_id = ?",
                     (max(time.time_ns(),previous["updated_at"]+1 if previous else 0), source_id))
        conn.execute("DELETE FROM prior_publications WHERE source_id = ?", (source_id,))
        if refs or old_refs:
            conn.execute("""INSERT INTO workspace_note_evidence VALUES(?,?,?)
                ON CONFLICT(note_id,note_digest) DO UPDATE SET refs=excluded.refs""",
                (source_id,content_digest,json.dumps(refs,ensure_ascii=False)))
        keyword_index.update_summary(conn, source_id)
        meta=_metadata(conn,source_id)
        return {**meta, "paper_id": paper_id, "paper_digest": pinned_digest, "changed": True,
                "note_revision":str(meta["updated_at"]),"evidence":refs}


def status(db: str, limit: int = 50, offset: int = 0, kind: str | None = None,
           state: str | None = None, sort: str = "recent") -> dict:
    limit = _integer(limit, "limit", 1, 1000)
    offset = _integer(offset, "offset", 0, 2**63 - 1)
    if kind is not None and kind not in ("paper", "note", "chat", "trajectory", "exemplar"):
        raise ValueError("Unknown library source kind")
    if state is not None and state not in ("ready", "pending", "pending_update", "needs_review"):
        raise ValueError("Unknown library source state")
    order = {
        "recent": "s.updated_at DESC, s.source_id",
        "title": "s.title COLLATE NOCASE, s.source_id",
        "evidence": "entry_count DESC, s.updated_at DESC, s.source_id",
    }.get(sort)
    if order is None:
        raise ValueError("Unknown library sort order")
    counts = {"pending": 0, "ready": 0}
    filtered = kind is not None or state is not None
    with _connection(db) as conn:
        if not conn:
            return {"sources": [], "counts": counts, "next_offset": None, **({"matching_count": 0} if filtered else {})}
        counts.update(dict(conn.execute("SELECT status, count(*) FROM sources GROUP BY status")))
        conditions = []
        parameters = []
        if kind is not None:
            conditions.append("s.kind = ?")
            parameters.append(kind)
        if state == "pending_update":
            conditions.append("p.pending_update = 1")
        elif state == "needs_review":
            review_column = any(r["name"] == "review_status" for r in conn.execute("PRAGMA table_info(entries)"))
            needs_review = "AND e.review_status IN ('unreviewed','insufficient','contradicted')" if review_column else ""
            conditions.append(f"p.source_id IS NOT NULL AND EXISTS (SELECT 1 FROM entries e WHERE e.source_id = s.source_id {needs_review})")
        elif state is not None:
            conditions.append("s.status = ? AND coalesce(p.pending_update, 0) = 0")
            parameters.append(state)
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        base = f"FROM sources AS s LEFT JOIN {_published_sources(conn)} AS p ON p.source_id = s.source_id {where}"
        sources = [_row_dict(row) for row in conn.execute(f"""
            SELECT {_SOURCE}, s.status, s.updated_at, p.digest AS published_digest, p.no_findings_reason,
                coalesce(p.pending_update, 0) AS pending_update,
                (SELECT count(*) FROM entries AS e WHERE e.source_id = s.source_id) AS entry_count
            {base} ORDER BY {order} LIMIT ? OFFSET ?
        """, (*parameters, limit, offset))]
        matching = conn.execute("SELECT count(*) " + base, parameters).fetchone()[0] if filtered else sum(counts.values())
        next_offset = offset + len(sources)
        return {"sources": sources, "counts": counts,
                "next_offset": next_offset if next_offset < matching else None,
                **({"matching_count": matching} if filtered else {})}


def read_source(db: str, source_id: str, offset: int = 0, limit: int = 3600,
                digest: str | None = None, natural: bool = False) -> dict | None:
    """Read one stored slice. Character offsets are zero-based and page across the snapshot."""
    source_id = _text(source_id, "source_id")
    offset = _integer(offset, "offset", 0, 2**63 - 2)
    limit = _integer(limit, "limit", 1, 120000)
    if digest is not None:
        digest = _digest(digest)
    if not isinstance(natural, bool):
        raise TypeError("natural must be a boolean")
    with _connection(db) as conn:
        if not conn:
            return None
        meta = _metadata(conn, source_id)
        if meta is None:
            return None
        snapshot = "current" if digest in (None, meta["digest"]) else "published"
        historical_pages = None
        if snapshot == "published" and meta["published_digest"] != digest:
            if not _has_table(conn, "workspace_revisions"):
                raise ValueError("requested source revision is no longer available")
            historical = conn.execute("SELECT pages FROM workspace_revisions WHERE source_id=? AND digest=?",
                                      (source_id, digest)).fetchone()
            if historical is None:
                raise ValueError("requested source revision is no longer available")
            snapshot, historical_pages = "historical", json.loads(historical["pages"])
        tables = {"current": "sources", "published": revisions.publication_table(conn, with_content=True),
                  "historical": "(SELECT source_id,kind,title,digest,content,'historical' AS status FROM workspace_revisions)"}
        table = tables[snapshot]
        row = conn.execute(f"""
            SELECT {_SOURCE}, s.status, length(s.content) AS total_length, substr(s.content, ?, ?) AS content
            FROM {table} AS s WHERE s.source_id = ? AND s.digest = ?
        """, (offset + 1, limit, source_id, digest or meta["digest"])).fetchone()
        if not row:
            return None
        if offset > row["total_length"]:
            raise ValueError("offset is beyond the end of the source")
        content = row["content"]
        if natural and offset + len(content) < row["total_length"]:
            boundary = max(content.rfind(mark) for mark in ("\n", "。", "！", "？", ". ", "! ", "? "))
            if boundary >= len(content) * 0.65:
                content = content[:boundary + 1]
        end = offset + len(content)
        pages = [{"page": page, "start": start, "end": stop}
                 for page, start, stop in (historical_pages if historical_pages is not None else _ranges(conn, source_id, row["digest"])) if start < end and stop > offset]
        receipt = revisions.receipt(source_id, row["digest"], offset, end, content) if snapshot == "current" and end > offset else None
        origin = None
        if row["kind"]=="note" and _has_table(conn,"paper_discussions"):
            link=conn.execute("""SELECT d.paper_id,d.paper_digest,s.digest AS current_digest FROM paper_discussions d
                                 JOIN sources s ON s.source_id=d.paper_id WHERE d.note_id=?""",(source_id,)).fetchone()
            if link:
                available = link["current_digest"]==link["paper_digest"] or conn.execute(
                    "SELECT 1 FROM prior_publications WHERE source_id=? AND digest=?",(link["paper_id"],link["paper_digest"])).fetchone()
                if not available and _has_table(conn,"workspace_revisions"):
                    available = conn.execute("SELECT 1 FROM workspace_revisions WHERE source_id=? AND digest=?",
                        (link["paper_id"],link["paper_digest"])).fetchone()
                origin={"paper_id":link["paper_id"],"paper_digest":link["paper_digest"],
                        "available":bool(available),
                        "paper_changed":link["current_digest"]!=link["paper_digest"],
                        "evidence":_note_refs(conn,source_id,row["digest"])}
        return {**meta, **dict(row), "content": content, "snapshot": snapshot, "offset": offset, "end_offset": end,
                **({"discussion_origin":origin,"note_revision":str(meta["updated_at"])} if origin else {}),
                "evidence_receipt": revisions.receipt(source_id, row["digest"], offset, end, content) if end > offset else None,
                "receipt": receipt, "page_ranges": pages,
                "next_offset": end if end < row["total_length"] else None}


def _normalize(text: str) -> str:
    return keyword_index.normalize(text)


def _label_key(text: str) -> str:
    return _normalize(text).strip(" .。!?;:、,，")


def _query_terms(normalized: str) -> set[str]:
    terms = set()
    for word in _WORDS.findall(normalized):
        if len(word) > 2 and "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[index:index + 2] for index in range(len(word) - 1))
        else:
            terms.add(word)
    return terms


def _ranker(query: str, *, keywords: bool = True):
    normalized = _normalize(query)
    if not normalized:
        return lambda *columns: 0
    terms = _query_terms(normalized) if keywords else set()

    def score(*columns: str) -> int:
        total = 0
        for weight, column in zip((5, 5, 3, 3, 2, 1, 1, 1), columns):
            text = _normalize(column)
            if normalized in text:
                total += 10 * weight
            total += weight * sum(term in text for term in terms)
        return total

    return score


def _label_match(conn, labels, label_type, value):
    key = labels.key(label_type, value)
    if label_type in ("problem", "method") and conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
        if not labels.routes:
            return f"e.{label_type}_key = ?", (key,)
        # Expand aliases on their own small indexed table, without normalizing each finding.
        return f"""e.{label_type}_key IN (WITH RECURSIVE variants(k) AS (
                   SELECT ? UNION SELECT a.alias_key FROM wiki_label_aliases a JOIN variants v
                   ON a.target_key=v.k WHERE a.label_type='{label_type}'
               ) SELECT k FROM variants)""", (key,)
    conn.create_function("wiki_label", 2, labels.key, deterministic=True)
    return f"wiki_label('{label_type}', e.{label_type}) = ?", (key,)


def raw_search(db: str, query: str, limit: int = 12) -> list[dict]:
    """Case-sensitive original-text hits, including pending sources; offsets refer to stored text."""
    query = _text(query, "query").strip()
    limit = _integer(limit, "limit", 1, 200)
    with _connection(db) as conn:
        if conn is None:
            return []
        match = keyword_index.match_expression([query]) if keyword_index.available(conn) else None
        candidates = "WHERE rowid IN (SELECT rowid FROM wiki_raw_fts WHERE wiki_raw_fts MATCH ?)" if match else ""
        params = (query, match, limit) if match else (query, limit)
        rows = conn.execute(f"""WITH hits AS (
            SELECT source_id, title, kind, digest, content, status, instr(content, ?) AS pos
            FROM sources {candidates})
            SELECT source_id, title, kind, digest, status, pos-1 AS match_offset,
                   substr(content,max(1,pos-120),360) AS passage
            FROM hits WHERE pos>0 ORDER BY source_id LIMIT ?""", params)
        return [dict(row) for row in rows]


def search(db: str, query: str, limit: int = 12, *, include_titles: bool = False) -> dict:
    """Search published evidence, optionally including titles of current source revisions."""
    query = _text(query, "query").strip()
    limit = _integer(limit, "limit", 1, 200)
    if not isinstance(include_titles, bool):
        raise TypeError("include_titles must be a boolean")
    result = {"summaries": [], "entries": []}
    if include_titles:
        result["title_hits"] = []
    with _connection(db) as conn:
        if not conn:
            return result
        from . import knowledge
        labels = knowledge.label_resolver(conn)
        conn.create_function("wiki_display", 2, labels.display, deterministic=True)
        published = _published_sources(conn)
        rank = _ranker(query)
        conn.create_function("wiki_rank", -1, rank, deterministic=True)
        normalized = _normalize(query)
        if include_titles:
            conn.create_function("wiki_normalize", 1, _normalize, deterministic=True)
            title_rows = conn.execute("""
                SELECT source_id, title, kind, digest, status FROM sources
                WHERE instr(wiki_normalize(title), ?) > 0
                ORDER BY wiki_normalize(title) = ? DESC, updated_at DESC, source_id LIMIT ?
            """, (normalized, normalized, limit))
            result["title_hits"] = [dict(row) for row in title_rows]
        match = keyword_index.match_expression(_query_terms(normalized) or [normalized]) if keyword_index.available(conn) else None
        summary_filter, entry_filter = "", ""
        summary_params, entry_params = [], []
        if match:
            summary_hits = """SELECT source_id FROM sources WHERE rowid IN
                              (SELECT rowid FROM wiki_summary_fts WHERE wiki_summary_fts MATCH ?)"""
            summary_filter = f"s.source_id IN ({summary_hits}) AND"
            summary_params = [match]
            candidates = ["""e.rowid IN (SELECT rowid FROM wiki_entry_fts WHERE wiki_entry_fts MATCH ?)""",
                          f"e.source_id IN ({summary_hits})"]
            entry_params = [match, match]
            # A preferred display label can match even when neither its alias nor source text does.
            # When this happens keep the full exact scorer rather than omitting alias-only hits.
            if not any(rank(display) for display in labels.preferred.values()):
                entry_filter = " (" + " OR ".join(candidates) + ") AND"
            else:
                entry_params = []
        summaries = conn.execute(f"""
            SELECT {_PUBLISHED}, s.summary, s.no_findings_reason FROM {published} AS s
            WHERE {summary_filter} wiki_rank(s.title, s.summary) > 0
            ORDER BY wiki_rank(s.title, s.summary) DESC, s.updated_at DESC, s.source_id LIMIT ?
        """, (*summary_params, limit))
        score = """wiki_rank(e.problem, e.method, e.gap, e.claim, e.condition, e.evidence, e.interpretation, s.title)
                    + wiki_rank(wiki_display('problem', e.problem), wiki_display('method', e.method))"""
        findings = conn.execute(f"""
            SELECT {_PUBLISHED}, {_ENTRY}, {_entry_annotations(conn)}
            FROM entries AS e JOIN {published} AS s ON e.source_id = s.source_id
            WHERE {entry_filter} ({score}) > 0
            ORDER BY ({score}) DESC, s.updated_at DESC, s.source_id, e.ordinal LIMIT ?
        """, (*entry_params, limit))
        result["summaries"] = [_row_dict(row) for row in summaries]
        result["entries"] = [_row_dict(row) for row in findings]
        return result


def compare(db: str, problem: str, method: str = "", limit: int = 24, papers_only: bool = False) -> dict:
    """Compare grounded, case- and width-normalized exact labels, round-robin by source."""
    problem = _text(problem, "problem").strip()
    method = _text(method, "method", allow_empty=True).strip()
    problem_key, method_key = _label_key(problem), _label_key(method)
    if not problem_key or (method and not method_key):
        raise ValueError("problem and any specified method must have a nonblank label")
    limit = _integer(limit, "limit", 1, 200)
    if not isinstance(papers_only, bool):
        raise TypeError("papers_only must be a boolean")
    result = {"problem": problem, "method": method, "source_count": 0, "entries": [], "truncated": False}
    with _connection(db) as conn:
        if not conn:
            return result
        from . import knowledge
        labels = knowledge.label_resolver(conn)
        predicate, keys = _label_match(conn, labels, "problem", problem)
        if method:
            method_predicate, method_args = _label_match(conn, labels, "method", method)
            predicate += " AND " + method_predicate
            keys += method_args
        eligible_source = ""
        if papers_only:
            eligible_source = " AND s.kind='paper' AND s.pending_update=0"
            if any(row["name"] == "review_status" for row in conn.execute("PRAGMA table_info(entries)")):
                predicate += " AND e.review_status NOT IN ('contradicted','insufficient')"
        matching = f"""FROM entries AS e JOIN {_published_sources(conn)} AS s ON e.source_id = s.source_id
                       WHERE {predicate}{eligible_source}"""
        counts = conn.execute(f"""SELECT count(DISTINCT e.source_id), count(*) FROM entries e
            WHERE {predicate} AND EXISTS (SELECT 1 FROM {_published_sources(conn)} s
                                          WHERE s.source_id=e.source_id{eligible_source})""", keys).fetchone()
        rows = conn.execute(f"""
            SELECT {_PUBLISHED}, {_ENTRY}, {_entry_annotations(conn)} {matching}
            ORDER BY row_number() OVER (PARTITION BY s.source_id ORDER BY e.ordinal), s.source_id LIMIT ?
        """, (*keys, limit))
        return {**result, "source_count": counts[0], "entries": [_row_dict(row) for row in rows],
                "truncated": counts[1] > limit}


def graph(db: str, query: str = "", limit: int = 100, overview: bool = False) -> dict:
    raise ValueError("Graph browsing has been retired. Use evidence search or a project comparison.")


def _wiki_rows(conn: sqlite3.Connection, labels, page_type: str, name: str, limit: int, offset: int) -> list[sqlite3.Row]:
    published = _published_sources(conn)
    evidence = f"""
        e.ordinal, e.problem, e.method, e.gap, e.claim, e.condition, e.interpretation,
        substr(e.evidence, 1, ?) AS evidence, length(e.evidence) AS evidence_length,
        e.evidence_start, {_entry_annotations(conn)}
    """
    if page_type == "source":
        return conn.execute(f"""
            WITH matching AS (SELECT * FROM entries WHERE source_id = ?),
            page_entries AS (SELECT * FROM matching ORDER BY ordinal LIMIT ? OFFSET ?)
            SELECT {_PUBLISHED}, s.summary, s.no_findings_reason, (SELECT count(*) FROM matching) AS total, {evidence}
            FROM {published} AS s LEFT JOIN page_entries AS e ON e.source_id = s.source_id
            WHERE s.source_id = ? ORDER BY e.ordinal
        """, (name, limit, offset, _PAGE_EVIDENCE_LIMIT, name)).fetchall()

    predicate, params = _label_match(conn, labels, page_type, name)
    return conn.execute(f"""
        WITH matching AS (
            SELECT e.source_id, e.ordinal FROM entries AS e JOIN {published} AS s USING (source_id)
            WHERE {predicate}
        ), page_entries AS (SELECT * FROM matching ORDER BY source_id, ordinal LIMIT ? OFFSET ?)
        SELECT {_PUBLISHED}, counts.total, {evidence}
        FROM (SELECT count(*) AS total FROM matching) AS counts LEFT JOIN page_entries AS p ON 1
        LEFT JOIN entries AS e ON e.source_id = p.source_id AND e.ordinal = p.ordinal
        LEFT JOIN {published} AS s ON s.source_id = e.source_id
        ORDER BY s.source_id, e.ordinal
    """, (*params, limit, offset, _PAGE_EVIDENCE_LIMIT)).fetchall()


def _markdown_text(value: str) -> str:
    return _MARKDOWN.sub(r"\\\1", value)


def _wiki_markdown(labels, page_type: str, name: str, rows: list[sqlite3.Row], offset: int) -> tuple[str, list[dict]]:
    head = rows[0]
    if page_type == "source":
        lines = [f"# {_markdown_text(head['title'])}"]
        if head["pending_update"]:
            lines.extend(["", "当前版本待更新。此处显示上次发布的来源和证据。"])
        lines.extend(["", "## 摘要", "", _markdown_text(head["summary"])])
        if head["no_findings_reason"]:
            lines.extend(["", f"本次完整提炼无发现 · {_markdown_text(head['no_findings_reason'])}"])
    else:
        lines = [f"# {_LABEL_TITLES[page_type]} · {_markdown_text(name)}"]
    lines.extend(["", "## 证据", ""])
    related = {}
    has_entries = False
    for row in rows:
        if row["ordinal"] is None:
            continue
        has_entries = True
        heading = f"第 {row['ordinal'] + 1} 条"
        if page_type != "source":
            heading = f"{_markdown_text(row['title'])} · {heading}"
            if row["pending_update"]:
                heading += "（已发布旧版，待更新）"
            related.setdefault(("source", row["source_id"]), {
                "page_type": "source", "name": row["source_id"], "label": row["title"],
            })
        lines.extend([f"### {heading}", ""])
        for label_type in _LABELS:
            label = row[label_type]
            key = labels.key(label_type, label)
            if not key or label_type == page_type:
                continue
            label = labels.display(label_type, label)
            lines.append(f"- {_LABEL_TITLES[label_type]} · {_markdown_text(label)}")
            related.setdefault((label_type, key), {"page_type": label_type, "name": label, "label": label})
        if row["condition"]:
            lines.append(f"- 条件 · {_markdown_text(row['condition'])}")
        if row["interpretation"]:
            lines.append(f"- 解读 · {_markdown_text(row['interpretation'])}")
        state = {"unreviewed": "尚未独立核验", "supported": "独立评阅认为有支持",
                 "contradicted": "独立评阅发现不支持该结论", "insufficient": "独立评阅发现证据不足"}[row["review_status"]]
        lines.append(f"- 证据评阅 · {state}")
        if row["review_reason"]:
            lines.append(f"- 评阅依据 · {_markdown_text(row['review_reason'])}")
        location = f"字符偏移 {row['evidence_start']}"
        if row["evidence_page"] is not None:
            page = f"PDF 第 {row['evidence_page']} 页"
            if not row["evidence_page_verified"]:
                page += "（旧记录，页码待核）"
            location = f"{page} · {location}"
        lines.extend([f"- 原文位置 · {location}", ""])
        lines.extend(f"> {_markdown_text(line)}" if line else ">" for line in row["evidence"].splitlines())
        if row["evidence_length"] > len(row["evidence"]):
            lines.extend(["", f"引文显示前 {len(row['evidence'])} 个字符，共 {row['evidence_length']} 个字符。"])
        lines.append("")
    if not has_entries:
        lines.append("此页没有更多证据记录。" if offset else "该来源还没有已提炼的证据记录。")
    return "\n".join(lines).rstrip() + "\n", list(related.values())


def page(db: str, page_type: str, name: str, limit: int = 30, offset: int = 0, include_entries: bool = False) -> dict:
    """Render a published source or label as a Markdown page without reopening source files."""
    page_type = _text(page_type, "page_type")
    name = _text(name, "name")
    if page_type != "source" and page_type not in _LABELS:
        raise ValueError("page_type must be source, problem, method, gap, or claim")
    if page_type != "source" and not _label_key(name):
        raise ValueError("name must contain a label")
    limit = _integer(limit, "limit", 1, 200)
    offset = _integer(offset, "offset", 0, 2**63 - 1)
    with _connection(db) as conn:
        from . import knowledge
        labels = knowledge.label_resolver(conn)
        rows = _wiki_rows(conn, labels, page_type, name, limit, offset) if conn else []
        if not rows and conn and page_type == "source" and _metadata(conn, name):
            raise ValueError("source is pending and has no published wiki page")
        if not rows or (page_type != "source" and rows[0]["total"] == 0):
            raise ValueError(f"wiki {page_type} page not found")
        total = rows[0]["total"]
        next_offset = offset + limit
        display_name = name if page_type == "source" else labels.display(page_type, name)
        markdown, related = _wiki_markdown(labels, page_type, display_name, rows, offset)
        fields = ("source_id", "digest", "ordinal", "evidence_start", "evidence_page", *_REVIEW_VALUES)
        refs = [{**{field: row[field] for field in fields}, "pending_update": bool(row["pending_update"])}
                for row in rows if row["ordinal"] is not None]
        result = {"page_type": page_type, "name": name, "markdown": markdown, "related_pages": related,
                  "evidence_refs": refs, "pending_update": any(row["pending_update"] for row in rows),
                  "entry_count": total, "offset": offset, "next_offset": next_offset if next_offset < total else None}
        if include_entries:
            result.update(title=rows[0]["title"] if page_type == "source" else display_name,
                          summary=rows[0]["summary"] if page_type == "source" else "",
                          no_findings_reason=rows[0]["no_findings_reason"] if page_type == "source" else "",
                          entries=[{key: value for key, value in _row_dict(row).items()
                                    if key not in {"total", "summary", "no_findings_reason"}}
                                   for row in rows if row["ordinal"] is not None])
        if page_type == "source" and rows[0]["kind"] == "paper":
            paper = _metadata(conn, name)
            discussions = _discussion_rows(conn, name, paper["digest"], 21, 0)
            result.update(discussions=discussions[:20], discussions_more=len(discussions) > 20)
        return knowledge.attach_disagreements(conn, result, entry_keys=(
            (r["source_id"], r["digest"], r["ordinal"]) for r in refs
        ))
