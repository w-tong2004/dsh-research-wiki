"""Current-snapshot receipts shared by experience cards and project records."""

import hashlib
import json
import re

from . import library, revisions


def string(value, field, maximum=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{field} must be nonempty text of at most {maximum} characters")
    return value.strip()


def strings(values, field, maximum=64):
    if not isinstance(values, list) or len(values) > maximum:
        raise ValueError(f"{field} must be a list with at most {maximum} items")
    return list(dict.fromkeys(string(item, field) for item in values))


def key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


def snapshot(conn, ref):
    source_id = string(ref.get("source_id"), "source_id")
    row = conn.execute(
        "SELECT source_id,title,kind,digest,content FROM sources WHERE source_id=?", (source_id,)
    ).fetchone()
    if row is None or ref.get("digest", row["digest"]) != row["digest"]:
        raise ValueError("Source missing or digest is stale")
    return row


def anchor(conn, ref, *, require_digest=True):
    if not isinstance(ref, dict) or (require_digest and not ref.get("digest")):
        raise ValueError("Evidence requires a source_id and a current digest")
    row = snapshot(conn, ref)
    ordinal = ref.get("ordinal")
    if ordinal is not None:
        ordinal = library._integer(ordinal, "ordinal", 0, 2**63 - 1)
        entry = library.entry_at(conn, row["source_id"], row["digest"], ordinal)
        if not entry or entry.get("review_status") in ("insufficient", "contradicted"):
            raise ValueError("Evidence entry is unavailable or has a negative review")
        start, end = entry["evidence_start"], entry["evidence_start"] + len(entry["evidence"])
        if entry["evidence"] != row["content"][start:end]:
            raise ValueError("Entry evidence does not match the source")
    else:
        start = library._integer(ref.get("start"), "start", 0, len(row["content"]))
        end = library._integer(ref.get("end"), "end", start + 1, min(len(row["content"]), start + 16384))
    quote = row["content"][start:end]
    if not quote.strip():
        raise ValueError("Evidence span is empty")
    page = revisions.page_at(library._ranges(conn, row["source_id"], row["digest"]), start)
    receipt = revisions.receipt(row["source_id"], row["digest"], start, end, quote)
    if ref.get("receipt", receipt) != receipt:
        raise ValueError("Evidence receipt no longer matches")
    return {
        "source_id": row["source_id"],
        "digest": row["digest"],
        "start": start,
        "end": end,
        "ordinal": ordinal,
        "page": page,
        "quote": quote,
        "receipt": receipt,
    }


def without_quote(ref):
    return {k: v for k, v in ref.items() if k != "quote"}


def whole_statement(conn, source_id, start, end):
    """Reject excerpts that can drop a negation or qualifier in the same sentence or row."""
    text = conn.execute("SELECT content FROM sources WHERE source_id=?", (source_id,)).fetchone()[0]

    def ends_sentence(i):
        return 0 <= i < len(text) and (
            text[i] in "!?。！？" or text[i] == "." and (i + 1 == len(text) or text[i + 1].isspace())
        )

    before, after = text[:start], text[end:]
    left = len(before.rstrip()) - 1
    right = end + len(after) - len(after.lstrip())
    paragraph = r"\n[ \t\r]*\n"
    begins = left < 0 or ends_sentence(left) or re.search(paragraph, before[left + 1 :])
    finishes = (
        right == len(text)
        or ends_sentence(end - 1)
        or ends_sentence(right)
        or re.search(paragraph, text[end:right])
    )
    return bool(begins and finishes)
