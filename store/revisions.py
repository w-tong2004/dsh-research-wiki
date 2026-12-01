"""Schema and helpers for staged source coverage and atomic publications."""

from bisect import bisect_right
import hashlib
import json


_TABLES = (
    """CREATE TABLE IF NOT EXISTS prior_publications (
        source_id TEXT PRIMARY KEY REFERENCES sources(source_id) ON DELETE CASCADE,
        kind TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, digest TEXT NOT NULL,
        summary TEXT NOT NULL, no_findings_reason TEXT NOT NULL, updated_at INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS source_pages (
        source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
        digest TEXT NOT NULL, page INTEGER NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
        PRIMARY KEY (source_id, digest, page)
    )""",
    """CREATE TABLE IF NOT EXISTS checkpoints (
        source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
        digest TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
        summary TEXT NOT NULL, entries TEXT NOT NULL, no_findings_reason TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '[]',
        PRIMARY KEY (source_id, digest, start, end)
    )""",
)
def _publication_view(name, with_content):
    return f"""
    CREATE VIEW IF NOT EXISTS {name} AS
    SELECT s.source_id, s.kind, s.title, {"s.content," if with_content else ""} s.digest, s.status, s.summary,
           s.updated_at, s.no_findings_reason, s.digest AS current_digest, 0 AS pending_update
    FROM sources AS s WHERE s.status = 'ready'
    UNION ALL
    SELECT p.source_id, p.kind, p.title, {"p.content," if with_content else ""} p.digest, s.status, p.summary,
           p.updated_at, p.no_findings_reason, s.digest AS current_digest, 1 AS pending_update
    FROM prior_publications AS p JOIN sources AS s USING (source_id) WHERE s.status = 'pending'
"""


def ensure_schema(conn):
    source_columns = {row["name"] for row in conn.execute("PRAGMA table_info(sources)")}
    if "no_findings_reason" not in source_columns:
        conn.execute("ALTER TABLE sources ADD COLUMN no_findings_reason TEXT NOT NULL DEFAULT ''")
    entry_columns = {row["name"] for row in conn.execute("PRAGMA table_info(entries)")}
    for name, declaration in (
        ("evidence_page", "INTEGER CHECK (evidence_page > 0)"),
        ("evidence_page_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("review_status", "TEXT NOT NULL DEFAULT 'unreviewed'"),
        ("review_reason", "TEXT NOT NULL DEFAULT ''"),
        ("reviewer", "TEXT NOT NULL DEFAULT ''"),
        ("reviewed_at", "INTEGER"),
    ):
        if name not in entry_columns:
            conn.execute(f"ALTER TABLE entries ADD COLUMN {name} {declaration}")
    for statement in _TABLES:
        conn.execute(statement)
    if "notes" not in {row["name"] for row in conn.execute("PRAGMA table_info(checkpoints)")}:
        conn.execute("ALTER TABLE checkpoints ADD COLUMN notes TEXT NOT NULL DEFAULT '[]'")
    conn.execute(_publication_view("published_sources", with_content=True))
    conn.execute(_publication_view("published_metadata", with_content=False))


def publication_table(conn, *, with_content=False):
    if not with_content and conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return "published_metadata"
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'view' AND name = 'published_sources'").fetchone()
    if exists:
        return "published_sources"
    # A legacy database stays readable before the first write migrates it.
    return """(SELECT *, digest AS current_digest, 0 AS pending_update, '' AS no_findings_reason
                FROM sources WHERE status = 'ready')"""


def preserve_publication(conn, source_id):
    conn.execute("""
        INSERT INTO prior_publications(source_id, kind, title, content, digest, summary, no_findings_reason, updated_at)
        SELECT source_id, kind, title, content, digest, summary, no_findings_reason, updated_at
        FROM sources WHERE source_id = ? AND status = 'ready'
        ON CONFLICT(source_id) DO UPDATE SET
            kind = excluded.kind, title = excluded.title, content = excluded.content,
            digest = excluded.digest, summary = excluded.summary,
            no_findings_reason = excluded.no_findings_reason, updated_at = excluded.updated_at
    """, (source_id,))


def archive(conn, source_id):
    """Keep immutable original text and page offsets before its replacement."""
    row = conn.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
    if row:
        _archive_row(conn, row)
    archive_prior(conn, source_id)


def archive_prior(conn, source_id):
    row = conn.execute("SELECT * FROM prior_publications WHERE source_id=?", (source_id,)).fetchone()
    if row:
        _archive_row(conn, row)


def _archive_row(conn, row):
    ident = (row["source_id"], row["digest"])
    ranges = [list(r) for r in conn.execute(
        "SELECT page,start,end FROM source_pages WHERE source_id=? AND digest=? ORDER BY page", ident)]
    conn.execute("""INSERT INTO workspace_revisions(source_id,digest,kind,title,content,pages)
        VALUES (?,?,?,?,?,?) ON CONFLICT(source_id,digest) DO NOTHING""",
        (*ident, row["kind"], row["title"], row["content"], json.dumps(ranges)))
    published = conn.execute(f"SELECT digest FROM {publication_table(conn)} WHERE source_id=?", ident[:1]).fetchone()
    if published and published[0] == ident[1]:
        for entry in conn.execute("SELECT * FROM entries WHERE source_id=? ORDER BY ordinal", ident[:1]):
            conn.execute("""INSERT INTO workspace_revision_entries(source_id,digest,ordinal,data)
                VALUES(?,?,?,?) ON CONFLICT(source_id,digest,ordinal) DO UPDATE SET data=excluded.data""",
                (*ident, entry["ordinal"], json.dumps(dict(entry), ensure_ascii=False)))


def page_ranges(value, content_length):
    if value is None:
        return None
    if not isinstance(value, list):
        raise TypeError("page_ranges must be a list")
    ranges = []
    prior_page, prior_end = 0, 0
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise TypeError(f"page_ranges[{index}] must be a dictionary")
        page, start, end = (item.get(field) for field in ("page", "start", "end"))
        if any(type(item) is not int for item in (page, start, end)):
            raise TypeError(f"page_ranges[{index}] needs integer page, start, and end")
        if not prior_page < page <= 2**31 - 1 or not prior_end <= start < end <= content_length:
            raise ValueError(f"page_ranges[{index}] is out of bounds, overlapping, or out of order")
        ranges.append((page, start, end))
        prior_page, prior_end = page, end
    return ranges


def page_at(ranges, position):
    index = bisect_right(ranges, position, key=lambda page: page[1]) - 1
    return ranges[index][0] if index >= 0 and position < ranges[index][2] else None


def receipt(source_id, digest, start, end, text):
    values = json.dumps([source_id, digest, start, end, text], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(values.encode("utf-8")).hexdigest()


def coverage(chunks, total_length):
    """Summarize the union of acknowledged ranges, including repeated partial reads."""
    current_end = covered = 0
    first_gap = None
    for chunk in sorted(chunks, key=lambda row: (row["start"], row["end"])):
        start, end = chunk["start"], chunk["end"]
        if current_end < start and first_gap is None:
            first_gap = current_end
        covered += max(0, end - max(start, current_end))
        current_end = max(current_end, end)
    if first_gap is None and current_end < total_length:
        first_gap = current_end
    return covered, first_gap
