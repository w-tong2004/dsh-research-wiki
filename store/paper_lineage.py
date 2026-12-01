"""Read-only citation maps grounded in reference text at a specific revision."""

import json
from collections import defaultdict

from . import library, pdf_ast, revisions
from .cancellation import check_cancelled
from .paper_relations import paper_catalog, _BIBLIOGRAPHY, _publication_year
from .paper_dates import apply_timeline_dates, bibliography_years


def _node(paper):
    return {key: paper[key] for key in ("source_id", "digest", "kind", "title", "year", "year_basis")}


def _has_reference_index(conn):
    return conn is not None and all(library._has_table(conn, t) for t in ("source_sections", "source_references"))


def _snapshot(conn, sid, digest):
    for table in ("sources", "prior_publications", "workspace_revisions"):
        if not library._has_table(conn, table):
            continue
        pages = "pages" if table == "workspace_revisions" else "NULL"
        row = conn.execute(f"SELECT kind,title,content,{pages} FROM {table} WHERE source_id=? AND digest=?",
                           (sid, digest)).fetchone()
        if row:
            ranges = json.loads(row[3]) if row[3] is not None else library._ranges(conn, sid, digest)
            return row["kind"], row["title"], row["content"], ranges
    return None


def _references(conn, paper, indexed, resolve, focus, scope):
    sid, digest = paper["source_id"], paper["digest"]
    snapshot = None
    if indexed and conn.execute("SELECT 1 FROM source_sections WHERE source_id=? AND digest=? LIMIT 1",
                                (sid, digest)).fetchone():
        rows = conn.execute("SELECT ordinal,start,end,raw FROM source_references WHERE source_id=? AND digest=? ORDER BY ordinal",
                            (sid, digest))
    else:
        # An archived text may outlive its section index. Parse that exact snapshot in memory.
        snapshot = _snapshot(conn, sid, digest)
        if not snapshot:
            return
        _, refs = pdf_ast.structure(snapshot[2], snapshot[3])
        rows = ((ordinal, *ref) for ordinal, ref in enumerate(refs))
    seen = set()
    for ordinal, start, end, raw in rows:
        check_cancelled()
        target = resolve(raw, sid)
        if target is None or target not in scope or target in seen or (focus and focus not in (sid, target)):
            continue
        snapshot = snapshot or _snapshot(conn, sid, digest)
        if not snapshot or start < 0 or end != start + len(raw) or raw != snapshot[2][start:end]:
            continue
        # When a very long record wraps across pages, keep the matched title in the clickable excerpt.
        if len(raw) > 2000:
            window = next((i for i in range(0, len(raw), 1000) if resolve(raw[i:i + 2000], sid) == target), None)
            if window is None:
                continue
            start += window
            quote = raw[window:window + 2000]
        else:
            quote = raw
        seen.add(target)
        yield dict(source_id=sid, digest=digest, target_id=target, reference=ordinal, start=start,
                   end=start + len(quote), page=revisions.page_at(snapshot[3], start), quote=quote,
                   truncated=len(raw) != len(quote))


def library_lineage(db, source_id=None, digest=None, target_id=None, target_digest=None):
    """Return the whole published graph, or verify one displayed edge against both pinned revisions."""
    pins = (source_id, digest, target_id, target_digest)
    detail = any(value is not None for value in pins)
    if detail:
        if any(value is None for value in pins):
            raise ValueError("Select an edge with source_id, digest, target_id and target_digest")
        source_id, target_id = library._text(source_id, "source_id"), library._text(target_id, "target_id")
        digest, target_digest = library._digest(digest), library._digest(target_digest)
    with library._connection(db) as conn:
        papers = {sid: paper for sid, paper in paper_catalog(conn).items() if paper["published"]}
        resolve = pdf_ast.title_resolver((sid, paper["title"]) for sid, paper in papers.items())
        indexed = _has_reference_index(conn)
        if detail:
            if any(sid not in papers or papers[sid]["digest"] != pin
                   for sid, pin in ((source_id, digest), (target_id, target_digest))):
                raise ValueError("论文的发布版本已更改，请刷新全库论文脉络。")
            edge = next(_references(conn, papers[source_id], indexed, resolve, None, {target_id}), None)
            if edge is None:
                raise ValueError("当前书目无法确认这条直接引用，请刷新全库论文脉络。")
            return {"citation": dict(edge, target_digest=target_digest)}

        apply_timeline_dates(papers)
        fallback_years = defaultdict(set)
        edges = []
        for paper in papers.values():
            check_cancelled()
            for edge in _references(conn, paper, indexed, resolve, None, papers):
                edges.append({"source_id": edge["source_id"], "target_id": edge["target_id"]})
                target = papers[edge["target_id"]]
                if target["year"] is None and not edge["truncated"]:
                    fallback_years[edge["target_id"]].update(bibliography_years(edge["quote"], target["title"]))
        for sid, years in fallback_years.items():
            if len(years) == 1:
                papers[sid].update(year=next(iter(years)), year_basis="bibliography")
        return dict(papers=[dict(_node(paper), month=paper["month"]) for paper in papers.values()], citations=edges,
                    total_papers=len(papers), total_citations=len(edges))


def lineage(db, source_id=None, digest=None, project_id=None, limit=8, offset=0):
    if (source_id is None) == (project_id is None) or (digest is not None and source_id is None):
        raise ValueError("Select exactly one paper (source_id, optional digest) or project (project_id)")
    if source_id is not None:
        source_id = library._text(source_id, "source_id")
    if project_id is not None:
        project_id = library._text(project_id, "project_id")
    if digest is not None:
        digest = library._digest(digest)
    limit = library._integer(limit, "limit", 1, 32)
    offset = library._integer(offset, "offset", 0, 2**53 - 1)
    with library._connection(db) as conn:
        papers = paper_catalog(conn)
        if source_id:
            if not conn or (source_id not in papers and digest is None):
                raise ValueError("Paper not found")
            pinned = {source_id: digest or papers[source_id]["digest"]}
        else:
            if (not conn or not library._has_table(conn, "ccfa_projects") or
                    not conn.execute("SELECT 1 FROM ccfa_projects WHERE project_id=?", (project_id,)).fetchone()):
                raise ValueError("Project not found")
            pinned = {}
            if library._has_table(conn, "workspace_project_sources"):
                pinned = dict(conn.execute("SELECT source_id,digest FROM workspace_project_sources WHERE project_id=?",
                                           (project_id,)))
        unavailable = 0
        for sid, version in pinned.items():
            paper = papers.get(sid)
            if paper and paper["digest"] == version:
                continue
            snap = _snapshot(conn, sid, version)
            if not snap or snap[0] != "paper":
                if source_id:
                    raise ValueError("Requested paper revision is unavailable")
                if not snap:
                    unavailable += 1
                papers.pop(sid, None)
                continue
            year, basis = _publication_year(_BIBLIOGRAPHY.split(snap[2][:2000], maxsplit=1)[0])
            papers[sid] = dict(source_id=sid, kind="paper", digest=version, title=snap[1], year=year, year_basis=basis)

        scope = set(papers) if source_id else papers.keys() & pinned.keys()
        resolve = pdf_ast.title_resolver((sid, paper["title"]) for sid, paper in papers.items())
        indexed = _has_reference_index(conn)
        edges = []
        for sid in sorted(scope):
            check_cancelled()
            edges.extend(_references(conn, papers[sid], indexed, resolve, source_id, scope))
        # Stable pagination preserves all direct citations, including shortcuts and reciprocal links.
        edges.sort(key=lambda edge: (edge["source_id"] != source_id, papers[edge["source_id"]]["title"],
                                     edge["source_id"], edge["reference"], edge["target_id"]))
        displayed = edges[offset:offset + limit]
        nodes = {source_id} if source_id else set()
        related = {source_id} if source_id else set(scope)
        for edge in edges:
            related.update((edge["source_id"], edge["target_id"]))
        for edge in displayed:
            nodes.update((edge["source_id"], edge["target_id"]))
            edge["target_digest"] = papers[edge["target_id"]]["digest"]
        return dict(source_id=source_id, project_id=project_id,
                    papers=[_node(papers[sid]) for sid in sorted(nodes)], citations=displayed, total_citations=len(edges),
                    total_papers=len(related), unavailable_papers=unavailable, offset=offset,
                    next_offset=offset + limit if offset + limit < len(edges) else None)
