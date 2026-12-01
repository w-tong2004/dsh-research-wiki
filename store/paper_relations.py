"""Read-only paper relationships grounded in stored bibliographies and comparisons."""

from collections import defaultdict
import json
import re

from . import grounding, knowledge, library, pdf_ast, revisions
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


def disagreement_data(conn, papers, source_id=None):
    """Show recorded paper pairs, keeping evidence that requires review explicitly marked."""
    result = []
    for linked, participant_count, comparison in _comparisons(conn, papers, source_id):
        # A multi-paper comparison does not establish a disagreement for every possible pair.
        if len(linked) == participant_count == 2:
            result.append(dict(source_id=linked[0], target_id=linked[1], **comparison))
    return result


def project_memberships(conn, papers):
    """Return project IDs only where a reference still resolves against the current paper."""
    members = defaultdict(set)
    if conn is None or not library._has_table(conn, "ccfa_claim_ledger"):
        return members
    for row in conn.execute("SELECT project_id,linked_refs_json FROM ccfa_claim_ledger"):
        check_cancelled()
        for ref in json.loads(row["linked_refs_json"]):
            paper = papers.get(ref.get("source_id"))
            if not paper or ref.get("digest") != paper["current_digest"]:
                continue
            try:
                grounding.anchor(conn, ref)
            except ValueError:
                continue
            members[paper["source_id"]].add(row["project_id"])
    return members


def _reachable(dependencies, start):
    seen = set()
    frontier = list(dependencies[start])
    while frontier:
        node = frontier.pop()
        if node not in seen:
            seen.add(node)
            frontier.extend(dependencies[node])
    return seen


def _backbone(papers, citations):
    """Use citation depth, collapse cycles into a shared column, and reduce the display DAG."""
    dependencies = {sid: set() for sid in papers}
    for edge in citations:
        dependencies[edge["source_id"]].add(edge["target_id"])
    reachable = {sid: _reachable(dependencies, sid) for sid in dependencies}
    component = {sid: min({sid} | {peer for peer in reachable[sid] if sid in reachable[peer]})
                 for sid in dependencies}
    collapsed = {root: set() for root in component.values()}
    for sid, targets in dependencies.items():
        collapsed[component[sid]].update(component[target] for target in targets if component[target] != component[sid])
    depth = {}

    def layer(root):
        if root not in depth:
            depth[root] = 1 + max((layer(target) for target in collapsed[root]), default=-1)
        return depth[root]

    closure = {root: _reachable(collapsed, root) for root in collapsed}
    retained = {root: {target for target in targets
                       if not any(peer != target and target in closure[peer] for peer in targets)}
                for root, targets in collapsed.items()}
    visible = []
    for edge in citations:
        source, target = component[edge["source_id"]], component[edge["target_id"]]
        if source == target or target in retained[source]:
            visible.append({**edge, "cyclic": source == target})
    return {sid: layer(root) for sid, root in component.items()}, visible


def _select_backbone(ranked, related, compared, limit):
    """Give strong papers a real neighbor when their strongest citations lie outside the top slice."""
    ranks = {sid: i for i, sid in enumerate(ranked)}
    selected = {}
    for sid in ranked:
        if len(selected) == limit:
            break
        if sid in selected:
            continue
        selected[sid] = None
        neighbors = (related[sid] | compared[sid]) & ranks.keys()
        if neighbors and not neighbors & selected.keys() and len(selected) < limit:
            peer = min(neighbors, key=lambda other: (other not in related[sid], ranks[other]))
            selected[peer] = None
    return list(selected)


def lineage(db, query="", source_id=None, project_id=None, limit=32):
    """Open a small paper-only overview or show direct evidence connections around a paper."""
    from .paper_matrix import classify_papers

    limit = library._integer(limit, "limit", 1, 40)
    query = knowledge.label_key(library._text(query, "query", allow_empty=True))
    if source_id is not None:
        source_id = library._text(source_id, "source_id")
    if project_id is not None:
        project_id = library._text(project_id, "project_id")
    with library._connection(db) as conn:
        papers = paper_catalog(conn)
        if source_id is not None and source_id not in papers:
            raise ValueError("Paper not found")
        if project_id is not None and (conn is None or not library._has_table(conn, "ccfa_projects") or
                                      not conn.execute("SELECT 1 FROM ccfa_projects WHERE project_id=?", (project_id,)).fetchone()):
            raise ValueError("Unknown project_id")
        citations = citation_data(conn, papers)
        # Use all pairs for ranking, including evidence-requiring comparisons that the UI labels separately.
        disagreements = disagreement_data(conn, papers, source_id)
        cited_by = defaultdict(int)
        related = defaultdict(set)
        for edge in citations:
            citer, cited = edge["source_id"], edge["target_id"]
            cited_by[cited] += 1
            related[citer].add(cited)
            related[cited].add(citer)
        compared = defaultdict(set)
        for edge in disagreements:
            compared[edge["source_id"]].add(edge["target_id"])
            compared[edge["target_id"]].add(edge["source_id"])
        members = project_memberships(conn, papers) if project_id is not None else {}
        words = query.split() if source_id is None else ()
        candidates = {sid for sid, paper in papers.items()
                      if (paper["published"] or words or project_id is not None)
                      and all(word in knowledge.label_key(paper["title"]) for word in words)
                      and (project_id is None or project_id in members.get(sid, ()))}
        if source_id is not None:
            candidates = ({source_id} | related[source_id] | compared[source_id]) & (candidates | {source_id})
        ranked = sorted(candidates, key=lambda sid: (sid != source_id, -cited_by[sid],
                        -len(compared[sid]), knowledge.label_key(papers[sid]["title"]), sid))
        selected = (_select_backbone(ranked, related, compared, limit)
                    if not query and source_id is None and project_id is None else ranked[:limit])
        chosen = {sid: papers[sid] for sid in selected}
        visible_citations = [edge for edge in citations if edge["source_id"] in chosen and edge["target_id"] in chosen]
        depths, backbone = _backbone(chosen, visible_citations)
        # In the focused view direct citations to and from the subject are always visible.
        if source_id is not None:
            seen = {(edge["source_id"], edge["target_id"]) for edge in backbone}
            backbone.extend({**edge, "cyclic": False} for edge in visible_citations
                            if source_id in (edge["source_id"], edge["target_id"]) and
                            (edge["source_id"], edge["target_id"]) not in seen)
        themes = classify_papers(conn, chosen) if chosen else {}
        rows = []
        for sid, paper in chosen.items():
            theme_id, theme = themes.get(sid, ("unclassified", "待分类"))
            rows.append(dict(paper, depth=depths[sid], cited_by_count=cited_by[sid], theme_id=theme_id, theme=theme))
        rows.sort(key=lambda row: (row["depth"], row["year"] is None, row["year"] or 0,
                                   row["theme_id"], -row["cited_by_count"], row["source_id"]))
        return dict(papers=rows, citations=backbone,
                    disagreements=[edge for edge in disagreements if edge["source_id"] in chosen and edge["target_id"] in chosen],
                    total_papers=len(candidates), focus_source_id=source_id, project_id=project_id,
                    omitted_citations=len(visible_citations) - len(backbone),
                    cyclic_citations=sum(edge["cyclic"] for edge in backbone))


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
