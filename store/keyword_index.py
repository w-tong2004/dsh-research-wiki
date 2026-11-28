"""An optional FTS5 candidate index. The caller verifies the original match and score."""

import re
import sqlite3
import unicodedata


_CJK_BOUNDARY = re.compile(r"(?<=[\u3400-\u9fff])(?=[\u3400-\u9fff])")
_FIELD_BREAK = "\n"


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _index_text(text):
    # Encoding a separator between Han characters turns a two-character term into
    # an indexable trigram. Candidates are always verified against the original.
    return _CJK_BOUNDARY.sub("\ue000", text)


def _field_text(*fields):
    return _index_text(_FIELD_BREAK.join(normalize(field) for field in fields))


def available(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wiki_raw_fts'").fetchone() is not None


def install(conn):
    storage = "content='', contentless_delete=1" if sqlite3.sqlite_version_info >= (3, 43, 0) else "columnsize=0"
    options = f"tokenize='trigram', detail=none, {storage}"
    try:
        conn.execute(f"CREATE VIRTUAL TABLE wiki_raw_fts USING fts5(body, {options})")
    except sqlite3.OperationalError as exc:
        if "no such module: fts5" in str(exc).lower() or "no such tokenizer: trigram" in str(exc).lower():
            return
        raise
    for name in ("wiki_summary_fts", "wiki_entry_fts"):
        conn.execute(f"CREATE VIRTUAL TABLE {name} USING fts5(body, {options})")
    # Use the source rowid for raw and published summaries. A pending replacement
    # still has the old published rowid, even though its title or summary may differ.
    conn.create_function("wiki_index_text", 1, _index_text, deterministic=True)
    conn.create_function("wiki_index_fields", -1, _field_text, deterministic=True)
    conn.execute("INSERT INTO wiki_raw_fts(rowid,body) SELECT rowid,wiki_index_text(content) FROM sources")
    conn.execute("""INSERT INTO wiki_summary_fts(rowid,body)
        SELECT s.rowid,wiki_index_fields(p.title,p.summary) FROM sources s
        JOIN published_sources p USING(source_id)""")
    conn.execute("""INSERT INTO wiki_entry_fts(rowid,body)
        SELECT rowid,wiki_index_fields(problem,method,gap,claim,condition,evidence,interpretation) FROM entries""")
    # Cascading deletes and rowid reuse must not leave stale candidates.
    conn.execute("""CREATE TRIGGER wiki_remove_source_fts AFTER DELETE ON sources BEGIN
        DELETE FROM wiki_raw_fts WHERE rowid=old.rowid;
        DELETE FROM wiki_summary_fts WHERE rowid=old.rowid;
        END""")
    conn.execute("""CREATE TRIGGER wiki_remove_entry_fts AFTER DELETE ON entries BEGIN
        DELETE FROM wiki_entry_fts WHERE rowid=old.rowid;
        END""")


def update_raw(conn, source_id, content):
    if available(conn):
        conn.execute("""INSERT OR REPLACE INTO wiki_raw_fts(rowid,body)
            SELECT rowid,? FROM sources WHERE source_id=?""", (_index_text(content), source_id))


def update_summary(conn, source_id):
    if available(conn):
        row = conn.execute("SELECT rowid,title,summary FROM sources WHERE source_id=? AND status='ready'",
                           (source_id,)).fetchone()
        if row:
            conn.execute("INSERT OR REPLACE INTO wiki_summary_fts(rowid,body) VALUES(?,?)",
                         (row[0], _field_text(row[1], row[2])))


def update_entries(conn, source_id):
    if available(conn):
        conn.create_function("wiki_index_fields", -1, _field_text, deterministic=True)
        conn.execute("""INSERT INTO wiki_entry_fts(rowid,body)
            SELECT rowid,wiki_index_fields(problem,method,gap,claim,condition,evidence,interpretation)
            FROM entries WHERE source_id=?""", (source_id,))


def match_expression(terms):
    """Return an FTS5 disjunction covering ALL potential matches, or None for a scan."""
    grams = set()
    for term in terms:
        gram = _index_text(term)[:3]
        if len(gram) < 3:
            return None
        grams.add('"' + gram.replace('"', '""') + '"')
        if len(grams) > 96:
            return None
    return " OR ".join(sorted(grams)) or None
