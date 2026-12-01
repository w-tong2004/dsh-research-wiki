"""Authoritative source views and evidence records shared by indexing and live search."""

from dataclasses import dataclass
from bisect import bisect_right
from hashlib import sha256
import json

from . import experience, library


def source_view(conn, *, content=False):
    """A staged replacement keeps its earlier publication. New sources are readable immediately."""
    if not library._has_table(conn, "prior_publications"):
        return "(SELECT *,0 AS pending_update FROM sources)"
    fields = ["kind", "title", "digest", "summary"] + (["content"] if content else [])
    selected = ",".join(f"coalesce(p.{f},s.{f}) AS {f}" for f in fields)
    return f"""(SELECT s.source_id,s.updated_at,s.status,{selected},
                p.source_id IS NOT NULL AS pending_update FROM sources s LEFT JOIN prior_publications p
                ON p.source_id=s.source_id AND s.status='pending')"""


def library_identity(conn):
    if library._has_table(conn, "workspace_meta"):
        saved = conn.execute("SELECT value FROM workspace_meta WHERE key='library_uuid'").fetchone()
        if saved:
            return saved[0]
    return "legacy"


def catalogue(conn):
    if conn is None:
        return {}
    view = source_view(conn)
    changes = library._has_table(conn, "workspace_changes")
    sequence = ("coalesce((SELECT max(seq) FROM workspace_changes c WHERE c.source_id=s.source_id),0)"
                if changes else "0")
    rows = conn.execute(f"SELECT s.*,{sequence} AS seq FROM {view} s ORDER BY source_id")
    boundaries = {}
    if library._has_table(conn, "workspace_experience_policy"):
        for policy in conn.execute("""SELECT e.source_id,e.exp_id,p.failure_boundary,p.inactive
            FROM workspace_experience_policy p JOIN agent_experiences e USING(exp_id) ORDER BY e.exp_id"""):
            boundaries.setdefault(policy["source_id"], []).append(tuple(policy)[1:])
    result = {}
    for row in rows:
        src = dict(row)
        signature = [src[k] for k in ("digest", "title", "kind", "status", "pending_update", "updated_at", "seq")]
        if src["source_id"] in boundaries:
            signature.extend(("experience-policy-v1", boundaries[src["source_id"]]))
        if not changes:
            # Old databases have no transaction feed. Include derived card/review edits in their generation.
            if library._has_table(conn, "agent_experiences"):
                signature.extend(tuple(r) for r in conn.execute(
                    "SELECT exp_id,status,updated_at FROM agent_experiences WHERE source_id=? ORDER BY exp_id",
                    (src["source_id"],)))
            signature.extend(tuple(r) for r in conn.execute(
                "SELECT * FROM entries WHERE source_id=? ORDER BY ordinal",
                (src["source_id"],)))
        src["stamp"] = sha256(json.dumps(signature, ensure_ascii=False).encode()).hexdigest()
        result[src["source_id"]] = src
    return result


@dataclass(frozen=True)
class Record:
    target: str
    ref: str
    text: str
    start: int | None = None
    end: int | None = None
    quote: str | None = None
    review: str | None = None


def select_revisions(conn, catalogue, pins):
    """Overlay explicitly selected revisions on the live source view without changing the index."""
    if not pins:
        return catalogue, set()
    selected = dict(catalogue)
    unavailable = set()
    for sid, digest in pins:
        current = catalogue.get(sid)
        if current and current["digest"] == digest:
            continue
        # A reader can open a pending replacement while the searchable publication
        # is still the previous version. That pending text has no published cards.
        row = conn.execute("SELECT kind,title,summary,status FROM sources WHERE source_id=? AND digest=?",
                           (sid, digest)).fetchone()
        if row:
            selected[sid] = dict(row, source_id=sid, digest=digest, pending_update=False, stamp=None,
                                 snapshot_table="sources")
            continue
        if current and library._has_table(conn, "workspace_revisions"):
            row = conn.execute("SELECT kind,title,pages FROM workspace_revisions WHERE source_id=? AND digest=?",
                               (sid, digest)).fetchone()
            if row:
                selected[sid] = dict(source_id=sid, digest=digest, kind=row["kind"], title=row["title"],
                                     summary="", status="historical", pending_update=False, stamp=None,
                                     snapshot_table="workspace_revisions", snapshot_pages=json.loads(row["pages"]))
                continue
        selected.pop(sid, None)
        unavailable.add(sid)
    return selected, unavailable


def _card_records(conn, src, content):
    sid = src["source_id"]
    rows = ()
    if src.get("snapshot_table") == "workspace_revisions" and library._has_table(conn, "workspace_revision_entries"):
        rows = (json.loads(row[0]) for row in conn.execute(
            "SELECT data FROM workspace_revision_entries WHERE source_id=? AND digest=? ORDER BY ordinal",
            (sid, src["digest"])))
    elif not src.get("snapshot_table") and (src["status"] == "ready" or src["pending_update"]):
        rows = conn.execute(f"""SELECT e.*, {library._entry_annotations(conn)}
            FROM entries e WHERE source_id=? ORDER BY ordinal""", (sid,))
    if src["kind"] != "trajectory":
        for row in rows:
            entry = dict(row)
            quote, start = entry["evidence"], entry["evidence_start"]
            if not quote or start < 0 or not content.startswith(quote, start):
                continue
            fields = ("problem", "method", "claim", "condition", "gap", "interpretation", "evidence")
            yield Record("entry", str(entry["ordinal"]), "\n".join(entry[f] for f in fields if entry.get(f)),
                         start, start + len(quote), quote, entry.get("review_status", "unreviewed"))
    if library._has_table(conn, "agent_experiences"):
        rows = conn.execute("""SELECT * FROM agent_experiences WHERE source_id=? AND digest=?
            AND exp_kind='skill' AND status='active' ORDER BY exp_id""", (sid, src["digest"]))
        for row in rows:
            start, end, quote = row["evidence_start"], row["evidence_end"], row["evidence_quote"]
            if not quote or not 0 <= start < end <= len(content) or content[start:end] != quote:
                continue
            body = json.loads(row["body_json"])
            if body.get("outcome") != "success":
                continue
            boundary, inactive = experience._policy(conn,row)
            if inactive:
                continue
            fields = [row["title"], row["trigger_or_error"], *body.get("steps", []),
                      body.get("result", ""), body.get("verification_rule", "")]
            if boundary:
                fields.append("适用边界：" + boundary)
            yield Record("experience", row["exp_id"], "\n".join(str(f) for f in fields if f),
                         start, end, quote)


def content_of(conn, src):
    table = src.get("snapshot_table") or source_view(conn, content=True)
    return conn.execute(f"SELECT content FROM {table} WHERE source_id=? AND digest=?",
                        (src["source_id"], src["digest"])).fetchone()[0]


def page_ranges(conn, src):
    if "snapshot_pages" in src:
        return src["snapshot_pages"]
    return library._ranges(conn, src["source_id"], src["digest"])


def header_and_cards(conn, src, content):
    if src["kind"] != "trajectory":
        yield Record("title", src["source_id"], "\n".join(filter(None, (src["title"], src["summary"]))))
    yield from _card_records(conn, src, content)


def content_spans(conn, src, content, offset, encoder):
    ranges = library._ranges(conn, src["source_id"], src["digest"])
    boundaries = {len(content)}
    if library._has_table(conn, "source_sections"):
        for start, end in conn.execute("SELECT start,end FROM source_sections WHERE source_id=? AND digest=?",
                                       (src["source_id"], src["digest"])):
            boundaries.update(p for p in (start, end) if 0 < p < len(content))
    boundaries = sorted(boundaries)
    pages = [(start, end) for _, start, end in ranges] or [(0, len(content))]
    for left, right in pages:
        pos = max(left, offset)
        while pos < right:
            end = min(right, boundaries[bisect_right(boundaries, pos)])
            text = content[pos:min(end, pos + 1600)]
            if pos + len(text) < end:
                boundary = max(text.rfind(token) for token in ("\n", "。", ". ", "？", "！"))
                if boundary >= len(text) // 2:
                    text = text[:boundary + 1]
            if hasattr(encoder, "passage_size"):
                length = encoder.passage_size(text)
                if not isinstance(length, int) or length <= 0:
                    raise ValueError("Encoder returned an invalid passage size")
                text = text[:length]
            left_trimmed = pos + len(text) - len(text.lstrip())
            quote = text.strip()
            pos += len(text)
            if pos < end:
                pos -= min(160, len(text) // 4)
                if quote:
                    pos = max(pos, left_trimmed + 1)
            if quote:
                yield Record("passage", str(left_trimmed), quote, left_trimmed, left_trimmed + len(quote), quote), pos


def records_from(conn, src, phase, offset, encoder):
    content = content_of(conn, src)
    if phase == 0:
        for index, record in enumerate(header_and_cards(conn, src, content)):
            if index >= offset:
                yield record, 0, index + 1
        offset = 0
    if src["kind"] != "trajectory":
        for record, next_offset in content_spans(conn, src, content, offset, encoder):
            yield record, 1, next_offset


def scopes(conn, topic_id):
    if not topic_id:
        return None
    if not library._has_table(conn, "workspace_project_sources"):
        return set()
    return {tuple(row) for row in conn.execute(
        "SELECT source_id,digest FROM workspace_project_sources WHERE project_id=?", (topic_id,))}


def source_kind(kind):
    return "paper" if kind == "paper" else "experience" if kind == "trajectory" else "note"


def eligible(src, scope, target, source_id=None, members=None):
    if source_id and source_id != src["source_id"]:
        return False
    if members is not None and (src["source_id"], src["digest"]) not in members:
        return False
    if src["kind"] == "trajectory" and target != "experience":
        return False
    kind = "experience" if target == "experience" else source_kind(src["kind"])
    return scope in ("all", kind)


def hit(conn, src, record):
    start, end = record.start, record.end
    page = None
    if start is not None:
        # Ranks come from a rebuildable cache. An exact quote always comes from the
        # authoritative revision in this reader's snapshot, including after rollback.
        table = src.get("snapshot_table") or source_view(conn,content=True)
        raw = conn.execute(f"""SELECT substr(content,?,?) FROM {table}
                           WHERE source_id=? AND digest=?""",
                           (start+1, end-start, src["source_id"], src["digest"])).fetchone()
        if not raw or not record.quote or raw[0] != record.quote:
            return None
        ranges = page_ranges(conn,src)
        page = next((p for p, a, b in ranges if a <= start < end <= b), None)
    result = {
        "kind": "experience" if record.target == "experience" else source_kind(src["kind"]), "source_kind": src["kind"],
        "source_id": src["source_id"], "digest": src["digest"], "title": src["title"],
        "status": src["status"], "pending_update": bool(src["pending_update"]),
        "target_kind": record.target, "ref_id": record.ref, "passage": record.text,
        "evidence_start": start, "evidence_end": end, "evidence_quote": record.quote,
        "evidence_page": page, "evidence_page_verified": page is not None,
        "review_status": record.review, "granularity": {"title":"L0_doc", "passage":"L2_span"}.get(record.target,"L1_card"),
    }
    if record.target == "experience":
        row = conn.execute("""SELECT exp_id FROM agent_experiences WHERE exp_id=? AND source_id=? AND digest=?
            AND status='active' AND exp_kind='skill'""", (record.ref,src["source_id"],src["digest"])).fetchone()
        if not row:
            return None
        boundary, inactive = experience._policy(conn,row)
        if inactive:
            return None
        result["failure_boundary"] = boundary
        result["uri"] = "wiki://skill/" + record.ref
        result["title"] = record.text.splitlines()[0]
    return result
