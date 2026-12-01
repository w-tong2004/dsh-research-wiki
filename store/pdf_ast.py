"""Section and bibliography anchors into immutable, digest-addressed source text."""

from bisect import bisect_right
from collections import defaultdict
from contextlib import redirect_stdout
import re
import sys
import unicodedata

from . import revisions


def pdf_text(stream, fallback):
    """Prefer layout Markdown when installed. Physical page numbers precede normalization."""
    warnings = []
    try:
        # Some versions print initialization and progress to stdout, reserved for worker RPC.
        with redirect_stdout(sys.stderr):
            import pymupdf

            stream.seek(0)
            with pymupdf.open(stream=stream.read(), filetype="pdf") as doc:
                try:
                    import pymupdf4llm

                    chunks = pymupdf4llm.to_markdown(doc, page_chunks=True, show_progress=False)
                    if len(chunks) != len(doc):
                        raise ValueError("layout parser returned incomplete physical page mapping")
                    bodies = [chunk["text"].strip() for chunk in chunks]
                    recovered = []
                    for index, body in enumerate(bodies):
                        if not body:
                            bodies[index] = doc[index].get_text("text", sort=True).strip()
                            if bodies[index]:
                                recovered.append(str(index + 1))
                    if recovered:
                        warnings.append("Used reading-order text on PDF pages: " + ", ".join(recovered))
                except (ImportError, OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
                    bodies = [page.get_text("text", sort=True).strip() for page in doc]
                    warnings.append(
                        "Layout Markdown unavailable; used physical pages and reading-order text."
                    )
        blocks, ranges, empty = [], [], []
        end = 0
        for page, body in enumerate(bodies, 1):
            if not body:
                empty.append(page)
                continue
            prefix = f"[PDF {page}]\n"
            start = end + (2 if blocks else 0) + len(prefix)
            end = start + len(body)
            blocks.append(prefix + body)
            ranges.append(dict(page=page, start=start, end=end))
        if blocks:
            if empty:
                warnings.append("PDF pages without extractable text: " + ", ".join(map(str, empty)))
            return "\n\n".join(blocks), warnings, ranges
    except (ImportError, OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        stream.seek(0)
        return fallback(stream)
    raise ValueError("PDF has no extractable text. Supply an OCR text/PDF version.")


_KNOWN = re.compile(
    r"(?:abstract|introduction|background|related work|methods?|methodology|experiments?|results?|discussion|limitations?|conclusions?|references|bibliography|appendix(?: [a-z])?|摘要|引言|相关工作|研究方法|实验|结果|讨论|结论|参考文献|附录)[:：.]?",
    re.I,
)
_REFERENCE = re.compile(r"^(?:references|bibliography|参考文献)[:：.]?$", re.I)
_NUMBERED = re.compile(r"^(\d+(?:\.\d+){0,4})[.)]?\s+([^\d].{0,130})$")
_MARKDOWN = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_LINES = re.compile(r"[^\r\n]+")
_REF_START = re.compile(r"^\s*(?:\[\d{1,4}\]|\d{1,4}[.)])\s*\S")
_PAGE_MARK = re.compile(r"^\[PDF \d+\]$")


def _heading(line, in_bibliography):
    line = line.strip().strip("*").strip()
    mark = _MARKDOWN.fullmatch(line)
    numbered = _NUMBERED.fullmatch(line)
    if mark:
        title = mark[2].strip().strip("*").strip()
        return len(mark[1]), title
    if _KNOWN.fullmatch(line):
        return 1, line
    if numbered and not in_bibliography and len(line) <= 96 and line[-1] not in ".?!。；;":
        return 1 + numbered[1].count("."), numbered[2]
    return None


def structure(content, ranges):
    heads, references = [], []
    in_bib = False
    ref_start = ref_end = None

    def finish_ref():
        if ref_start is not None:
            references.append((ref_start, ref_end, content[ref_start:ref_end]))

    for match in _LINES.finditer(content):
        line = match[0].strip()
        if _PAGE_MARK.fullmatch(line):
            continue
        heading = _heading(line, in_bib) if 0 < len(line) <= 180 else None
        if heading:
            level, title = heading
            title_key = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", title)
            finish_ref()
            ref_start = ref_end = None
            in_bib = bool(_REFERENCE.fullmatch(title_key))
            heads.append((match.start(), level, title))
        elif in_bib and line:
            # Numbered citations may wrap across lines; blank paragraphs delimit unnumbered records.
            if ref_start is not None and (
                _REF_START.match(line) or "\n\n" in content[ref_end : match.start()].replace("\r", "")
            ):
                finish_ref()
                ref_start = ref_end = None
            if ref_start is None:
                ref_start = match.start()
            ref_end = match.end()
    finish_ref()
    if not heads and ranges:
        heads = [(start, 1, f"Page {page}") for page, start, _ in ranges]
    elif not heads or heads[0][0] > 0:
        heads.insert(0, (0, 1, "正文"))
    rows, stack = [], []
    for ordinal, (start, level, title) in enumerate(heads):
        while stack and rows[stack[-1]][2] >= level:
            rows[stack.pop()][5] = start
        rows.append([ordinal, stack[-1] if stack else None, level, title, start, len(content)])
        stack.append(ordinal)
    starts = [start for _, start, _ in ranges]

    def physical(offset):
        idx = bisect_right(starts, offset) - 1
        return ranges[max(0, idx)][0] if ranges else None

    for row in rows:
        row.extend([physical(row[4]), physical(max(row[4], row[5] - 1))])
    return rows, references


def install(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS source_sections(
        source_id TEXT NOT NULL REFERENCES sources ON DELETE CASCADE,digest TEXT NOT NULL,
        ordinal INTEGER NOT NULL,parent_ordinal INTEGER,level INTEGER NOT NULL,title TEXT NOT NULL,
        start INTEGER NOT NULL,end INTEGER NOT NULL,start_page INTEGER,end_page INTEGER,
        PRIMARY KEY(source_id,digest,ordinal))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS source_references(
        source_id TEXT NOT NULL REFERENCES sources ON DELETE CASCADE,digest TEXT NOT NULL,
        ordinal INTEGER NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,raw TEXT NOT NULL,
        PRIMARY KEY(source_id,digest,ordinal))""")
    for table in ("sources", "prior_publications"):
        for sid, digest, content in conn.execute(f"SELECT source_id,digest,content FROM {table}"):
            ranges = list(
                conn.execute(
                    "SELECT page,start,end FROM source_pages WHERE source_id=? AND digest=? ORDER BY page",
                    (sid, digest),
                )
            )
            index_snapshot(conn, sid, digest, content, ranges)


def index_snapshot(conn, source_id, digest, content, ranges):
    rows, refs = structure(content, ranges or [])
    for table in ("source_sections", "source_references"):
        conn.execute(f"DELETE FROM {table} WHERE source_id=? AND digest=?", (source_id, digest))
    conn.executemany(
        "INSERT INTO source_sections VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(source_id, digest, *row) for row in rows],
    )
    conn.executemany(
        "INSERT INTO source_references VALUES (?,?,?,?,?,?)",
        [(source_id, digest, i, *ref) for i, ref in enumerate(refs)],
    )


def prune(conn, source_id, digest):
    for table in ("source_sections", "source_references"):
        conn.execute(
            f"""DELETE FROM {table} WHERE source_id=? AND digest<>? AND NOT EXISTS(
            SELECT 1 FROM prior_publications AS p WHERE p.source_id={table}.source_id AND p.digest={table}.digest)""",
            (source_id, digest),
        )


def sections(db, source_id, digest=None):
    from . import library

    with library._connection(db) as conn:
        if not conn:
            return {"sections": [], "references": []}
        meta = library._metadata(conn, source_id)
        if not meta or (digest and digest not in {meta["digest"], meta["published_digest"]}):
            raise ValueError("Unknown source snapshot")
        digest = digest or meta["published_digest"] or meta["digest"]
        if library._has_table(conn, "source_sections"):
            rows = list(
                map(
                    dict,
                    conn.execute(
                        "SELECT * FROM source_sections WHERE source_id=? AND digest=? ORDER BY ordinal",
                        (source_id, digest),
                    ),
                )
            )
            refs = list(
                map(
                    dict,
                    conn.execute(
                        "SELECT * FROM source_references WHERE source_id=? AND digest=? ORDER BY ordinal",
                        (source_id, digest),
                    ),
                )
            )
        else:
            table = (
                "sources"
                if digest == meta["digest"]
                else revisions.publication_table(conn, with_content=True)
            )
            body = conn.execute(
                f"SELECT content FROM {table} WHERE source_id=? AND digest=?", (source_id, digest)
            ).fetchone()[0]
            parsed, references = structure(body, library._ranges(conn, source_id, digest))
            rows = [
                dict(
                    zip(
                        (
                            "ordinal",
                            "parent_ordinal",
                            "level",
                            "title",
                            "start",
                            "end",
                            "start_page",
                            "end_page",
                        ),
                        row,
                    )
                )
                for row in parsed
            ]
            refs = [dict(ordinal=i, start=a, end=b, raw=s) for i, (a, b, s) in enumerate(references)]
        return {"source_id": source_id, "digest": digest, "sections": rows, "references": refs}


_TITLE_WORD = re.compile(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+")


def _title_boundaries(text, tokens, first, end):
    """A title inside a longer, unindexed paper title is not evidence of a citation."""
    start_offset, end_offset = tokens[first].start(), tokens[end - 1].end()
    # Layout extraction often preserves the original italic/bold title as Markdown.
    # Require the very same delimiter on both ends, followed by a citation boundary.
    opening = re.search(r"(?<![\w_*])(\*{1,3}|_{1,3})$", text[:start_offset])
    if opening and re.match(re.escape(opening[1]) + r"(?![_*])\s*(?:[,.;!?。]|$)", text[end_offset:]):
        return True
    if first:
        before = text[tokens[first - 1].end():tokens[first].start()]
        if not re.search(r"""[.,;!?。、「『《"'“‘(\[)\]]""", before):
            return False
    if end == len(tokens):
        return True
    after = text[tokens[end - 1].end():tokens[end].start()]
    # A colon or dash is a common subtitle separator. Bare whitespace is
    # also insufficient to distinguish a shorter title from an extended one.
    if re.search(r"""[.!?。！？"”’」』》»]""", after):
        return True
    # A comma followed by a venue/identifier or year is also common in references.
    if re.search(r"[,;(\[]", after):
        following = tokens[end].group()
        # A short venue acronym followed by a year is a separate publication field.
        if ("," in after and sum(ch.isupper() for ch in following) >= 2
                and re.match(r"\s*,\s*(?:19|20)\d{2}\b", text[tokens[end].end():])):
            return True
        return following.casefold() in {"in", "proceedings", "proc", "journal", "vol", "volume", "arxiv", "doi"} or bool(
            re.fullmatch(r"(?:19|20)\d{2}[a-z]?", following)
        )
    return False


def title_resolver(papers):
    """Match a complete local paper title; reject ambiguous titles and merged references."""
    titles = defaultdict(list)
    for sid, title in papers:
        words = tuple(word.casefold() for word in _TITLE_WORD.findall(unicodedata.normalize("NFKC", title)))
        if len(words) >= 3 and sum(map(len, words)) >= 10:
            titles[words].append(sid)
    prefixes = defaultdict(list)
    for words, ids in titles.items():
        prefixes[words[:3]].append((words, ids))

    def resolve(raw, citing):
        text = unicodedata.normalize("NFKC", raw)
        tokens = list(_TITLE_WORD.finditer(text))
        words = tuple(token.group().casefold() for token in tokens)
        matches = []
        for i in range(len(words) - 2):
            for title, ids in prefixes.get(words[i:i + 3], ()):
                if words[i:i + len(title)] == title:
                    matches.append((i, i + len(title), ids))
        # Keep all maximal title matches when screening for accidentally merged
        # records. A broken boundary on one title cannot prove the other is unique.
        maximal = [(a, b, ids) for a, b, ids in matches
                   if not any(x <= a and b <= y and (x, y) != (a, b) for x, y, _ in matches)]
        targets = {sid for _, _, ids in maximal for sid in ids}
        if len(targets) != 1 or citing in targets:
            return None
        return next(iter(targets)) if any(_title_boundaries(text, tokens, a, b) for a, b, _ in maximal) else None

    return resolve


def citations(conn):
    """Only resolve a whole, uniquely titled local paper in a bibliography record."""
    from . import library

    if not library._has_table(conn, "source_references"):
        return []
    published = revisions.publication_table(conn, with_content=True)
    papers = list(conn.execute(f"SELECT source_id,title,digest FROM {published} WHERE kind='paper'"))
    snapshots = {sid: digest for sid, _, digest in papers}
    resolve = title_resolver((sid, title) for sid, title, _ in papers)
    edges = []
    for row in conn.execute(
        f"""SELECT r.* FROM source_references r JOIN {published} s USING(source_id,digest) WHERE s.kind='paper'
            AND r.start>=0 AND r.end=r.start+length(r.raw) AND substr(s.content,r.start+1,r.end-r.start)=r.raw"""
    ):
        sid = resolve(row["raw"], row["source_id"])
        if sid:
            edges.append(
                dict(
                    source_id=row["source_id"],
                    digest=row["digest"],
                    target_id=sid,
                    target_digest=snapshots[sid],
                    start=row["start"],
                    end=row["end"],
                    reference=row["ordinal"],
                )
            )
    return edges
