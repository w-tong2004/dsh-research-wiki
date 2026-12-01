"""Read-only paper relationships grounded in stored bibliographies and comparisons."""

from collections import defaultdict
from calendar import monthrange
import json
import re

from . import knowledge, library, pdf_ast, revisions
from .cancellation import check_cancelled


_DATE_FIELD = re.compile(
    r"(?im)^\s*(?:published(?:\s+(?:on|date))?|publication\s+(?:date|year)|date(?:\s+of\s+publication)?|"
    r"year|发表(?:年份|日期|时间)|出版(?:年份|日期|时间))\s*[:：]\s*['\"]?(\d{4})(?=[\s'\"/.-]|$)"
)
_ARXIV_HEADER = re.compile(
    r"(?im)^\s*arXiv:\s*\d{4}\.\d{4,5}(?:v\d+)?\s*(?:\[[^\]\r\n]+\])?\s*"
    r"\d{1,2}\s+[A-Za-z]{3,9}\s+(\d{4})\b"
)
_BIBLIOGRAPHY = re.compile(r"(?im)^\s*(?:#{1,6}\s*)?(?:references|bibliography|参考文献)\s*$")
_REFERENCE_YEAR = re.compile(r"(?:^|[\s,;(])((?:19|20)\d{2})(?=\s*(?:[.,);]|$))")


def _one_year(values):
    years = {int(value) for value in values if 1900 <= int(value) <= 2099}
    return years.pop() if len(years) == 1 else None


def _publication_year(head):
    if year := _one_year(_DATE_FIELD.findall(head)):
        return year, "paper"
    if year := _one_year(_ARXIV_HEADER.findall(head)):
        return year, "arxiv"
    return None, None


def _publication_month(head, year):
    months = set()
    for field in _DATE_FIELD.finditer(head):
        date = re.match(r"[-/](\d{1,2})(?:[-/](\d{1,2}))?(?=$|[\s.,T'\";])", head[field.end():])
        if date and int(field[1]) == year:
            month = int(date[1])
            if 1 <= month <= 12 and (date[2] is None or 1 <= int(date[2]) <= monthrange(year, month)[1]):
                months.add(month)
    return months.pop() if len(months) == 1 else None


def paper_catalog(conn):
    """Prefer the published snapshot; keep pending-only papers available as paper choices."""
    if conn is None:
        return {}
    published = revisions.publication_table(conn, with_content=True)
    papers = {}
    for row in conn.execute(f"""
        SELECT s.source_id, coalesce(p.title,s.title) AS title, coalesce(p.digest,s.digest) AS digest,
               s.digest AS current_digest, s.status, coalesce(p.pending_update,0) AS pending_update,
               p.source_id IS NOT NULL AS published, substr(coalesce(p.content,s.content),1,2000) AS header
        FROM sources s LEFT JOIN {published} p USING (source_id)
        WHERE coalesce(p.kind,s.kind)='paper' ORDER BY s.source_id
    """):
        check_cancelled()
        paper = dict(row)
        head = _BIBLIOGRAPHY.split(paper.pop("header"), maxsplit=1)[0]
        year, year_basis = _publication_year(head)
        paper.update(kind="paper", year=year, year_basis=year_basis,
                     month=_publication_month(head, year) if year_basis == "paper" else None,
                     pending_update=bool(paper["pending_update"]), published=bool(paper["published"]))
        papers[paper["source_id"]] = paper
    return papers


def citation_data(conn, papers):
    """Return one exact bibliography record per directed pair and attach evidenced years."""
    if conn is None:
        return []
    pairs = {}
    years = defaultdict(set)
    ranges = {}
    for edge in sorted(pdf_ast.citations(conn), key=lambda r: (r["source_id"], r["target_id"], r["reference"])):
        check_cancelled()
        source_id, target_id = edge["source_id"], edge["target_id"]
        if source_id not in papers or target_id not in papers:
            continue
        reference = conn.execute("""
            SELECT raw FROM source_references WHERE source_id=? AND digest=? AND ordinal=?
        """, (source_id, edge["digest"], edge["reference"])).fetchone()
        if reference is None:
            continue
        raw = reference["raw"]
        years[target_id].update(_REFERENCE_YEAR.findall(raw))
        if (source_id, target_id) in pairs:
            continue
        snapshot = source_id, edge["digest"]
        if snapshot not in ranges:
            ranges[snapshot] = library._ranges(conn, *snapshot)
        quote = raw[:2000]
        pairs[source_id, target_id] = {**edge, "title": papers[source_id]["title"], "quote": quote,
                                      "end": edge["start"] + len(quote),
                                      "page": revisions.page_at(ranges[snapshot], edge["start"]),
                                      "truncated": quote != raw}
    for target_id, candidates in years.items():
        if papers[target_id]["year"] is None and (year := _one_year(candidates)):
            papers[target_id].update(year=year, year_basis="bibliography")
    return list(pairs.values())


def _comparisons(conn, papers, source_id=None):
    if conn is None or not library._has_table(conn, "wiki_disagreements"):
        return
    if not library._has_table(conn, "wiki_disagreement_references"):
        return
    sql = "SELECT d.* FROM wiki_disagreements d"
    if source_id is not None:
        sql += " WHERE EXISTS (SELECT 1 FROM wiki_disagreement_references r WHERE r.disagreement_id=d.disagreement_id AND r.source_id=?)"
    for row in conn.execute(sql + " ORDER BY d.updated_at DESC, d.disagreement_id", (source_id,) if source_id is not None else ()):
        check_cancelled()
        references = knowledge._resolve_references(conn, row)
        participants = {ref["source_id"] for ref in references}
        linked = sorted(participants & papers.keys())
        if len(linked) >= 2:
            yield linked, len(participants), dict(knowledge._attachment(row, references),
                                                  conditions=json.loads(row["conditions"]))


def relations(db, source_id, limit=12, offset=0):
    """Read all direct relationships for one paper without applying overview reduction."""
    source_id = library._text(source_id, "source_id")
    limit = library._integer(limit, "limit", 1, 50)
    offset = library._integer(offset, "offset", 0, 2**53 - 1)
    with library._connection(db) as conn:
        papers = paper_catalog(conn)
        if source_id not in papers:
            raise ValueError("Paper not found")
        citations = citation_data(conn, papers)
        upstream, downstream, disagreements = [], [], []
        for edge in citations:
            if edge["source_id"] == source_id:
                upstream.append(dict(paper=papers[edge["target_id"]], citation=edge))
            if edge["target_id"] == source_id:
                downstream.append(dict(paper=papers[edge["source_id"]], citation=edge))
        for linked, _, comparison in _comparisons(conn, papers, source_id):
            other_papers = [papers[sid] for sid in linked if sid != source_id]
            if other_papers:
                disagreements.append(dict(comparison, source_id=source_id, paper=other_papers[0],
                                           target_id=other_papers[0]["source_id"] if len(other_papers) == 1 else None,
                                           papers=other_papers))
        groups = dict(upstream=upstream, downstream=downstream, disagreements=disagreements)
        counts = {key: len(rows) for key, rows in groups.items()}
        page = {key: rows[offset:offset + limit] for key, rows in groups.items()}
        return dict(paper=papers[source_id], **page, counts=counts,
                    next_offset=offset + limit if max(counts.values()) > offset + limit else None)
