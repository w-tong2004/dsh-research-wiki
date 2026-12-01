"""Project material lists, evidence comparisons and versioned local records."""

import csv
import io
import json
import re
import time
import uuid

from . import ccfa_builtin, experience, grounding, library, revisions


DIMENSIONS = {"task": "任务", "dataset": "数据集", "metric": "指标", "baseline": "基线", "budget": "预算"}
STATUS_LABELS = {
    "missing": "未报告",
    "different": "条件不同",
    "reported": "已报告",
    "incomplete": "部分未报告",
}
CONDITION_FIELDS = {
    "task": "task|任务",
    "dataset": "dataset|data|benchmark|数据集|基准",
    "metric": "metric|指标",
    "baseline": "baseline|基线",
    "budget": "budget|预算",
}


def install(conn):
    ccfa_builtin.ensure_schema(conn)
    experience.ensure_schema(conn)
    conn.execute(library._DISCUSSIONS_SQL)
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_note_evidence(
        note_id TEXT REFERENCES sources(source_id) ON DELETE CASCADE,note_digest TEXT NOT NULL,
        refs TEXT NOT NULL,PRIMARY KEY(note_id,note_digest))""")
    conn.execute("CREATE TABLE IF NOT EXISTS workspace_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    conn.execute("INSERT OR IGNORE INTO workspace_meta VALUES('library_uuid',?)", (str(uuid.uuid4()),))
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_exclusions(
        table_name TEXT NOT NULL,row_hash TEXT NOT NULL,PRIMARY KEY(table_name,row_hash))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_project_sources(
        project_id TEXT NOT NULL REFERENCES ccfa_projects ON DELETE CASCADE,
        source_id TEXT NOT NULL REFERENCES sources ON DELETE CASCADE,digest TEXT NOT NULL,
        PRIMARY KEY(project_id,source_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_revisions(
        source_id TEXT NOT NULL REFERENCES sources ON DELETE CASCADE,digest TEXT NOT NULL,kind TEXT NOT NULL,
        title TEXT NOT NULL,content TEXT NOT NULL,pages TEXT NOT NULL,PRIMARY KEY(source_id,digest))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_revision_entries(
        source_id TEXT NOT NULL,digest TEXT NOT NULL,ordinal INTEGER NOT NULL,data TEXT NOT NULL,
        PRIMARY KEY(source_id,digest,ordinal),FOREIGN KEY(source_id,digest)
        REFERENCES workspace_revisions ON DELETE CASCADE)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_changes(
        seq INTEGER PRIMARY KEY AUTOINCREMENT,source_id TEXT NOT NULL,kind TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS workspace_changes_by_source ON workspace_changes(source_id,seq)")
    from . import task_lease

    task_lease.install(conn)
    for table in (
        "sources",
        "entries",
        "agent_experiences",
        "wiki_exemplars",
        "source_pages",
        "paper_discussions",
    ):
        field = "note_id" if table == "paper_discussions" else "source_id"
        for operation in ("insert", "update", "delete"):
            ref = "OLD" if operation == "delete" else "NEW"
            conn.execute(f"""CREATE TRIGGER IF NOT EXISTS workspace_{table}_{operation} AFTER {operation} ON {table}
                BEGIN INSERT INTO workspace_changes(source_id,kind) VALUES ({ref}.{field},'{table}:{operation}'); END""")
    if not conn.execute("SELECT 1 FROM workspace_meta WHERE key='seeded'").fetchone():
        conn.execute(
            "INSERT INTO workspace_changes(source_id,kind) SELECT source_id,'baseline' FROM sources ORDER BY source_id"
        )
        conn.execute("INSERT INTO workspace_meta VALUES('seeded','1')")
        for row in conn.execute(
            "SELECT project_id,linked_refs_json FROM ccfa_claim_ledger ORDER BY updated_at DESC"
        ):
            for ref in json.loads(row["linked_refs_json"]):
                conn.execute(
                    """INSERT OR IGNORE INTO workspace_project_sources SELECT ?,s.source_id,?
                    FROM sources s WHERE s.source_id=?""",
                    (row["project_id"], ref["digest"], ref["source_id"]),
                )
        for row in conn.execute("SELECT source_id FROM prior_publications"):
            revisions.archive_prior(conn, row[0])


def _materials(conn, project):
    items = [
        dict(row)
        for row in conn.execute(
            """SELECT s.source_id,m.digest,
            CASE WHEN s.digest=m.digest THEN s.title ELSE coalesce(p.title,r.title,m.source_id) END AS title,
            CASE WHEN s.digest=m.digest THEN s.kind ELSE coalesce(p.kind,r.kind,'unknown') END AS kind,
            s.status,s.digest AS current_digest
        FROM workspace_project_sources m JOIN sources s USING(source_id)
        LEFT JOIN prior_publications p ON p.source_id=m.source_id AND p.digest=m.digest
        LEFT JOIN workspace_revisions r ON r.source_id=m.source_id AND r.digest=m.digest
        WHERE m.project_id=? ORDER BY title,s.source_id""",
            (project["project_id"],),
        )
    ]
    return {"project_id": project["project_id"], "revision": str(project["updated_at"]), "items": items}


def _link(conn, project, args):
    sid = grounding.string(args.get("source_id"), "source_id")
    digest = library._digest(args.get("digest"))
    if not isinstance(args.get("remove", False), bool):
        raise ValueError("remove must be a boolean")
    if str(project["updated_at"]) != str(args.get("revision")):
        raise ValueError("Project changed; reload its revision")
    if args.get("remove"):
        changed = conn.execute(
            """DELETE FROM workspace_project_sources WHERE project_id=? AND source_id=? AND digest=?""",
            (project["project_id"], sid, digest),
        ).rowcount
        if not changed:
            raise ValueError("Linked material changed or is missing")
    else:
        grounding.snapshot(conn, {"source_id": sid, "digest": digest})
        changed = conn.execute(
            """INSERT INTO workspace_project_sources VALUES(?,?,?)
            ON CONFLICT(project_id,source_id) DO UPDATE SET digest=excluded.digest
            WHERE digest<>excluded.digest""",
            (project["project_id"], sid, digest),
        ).rowcount
    if changed:
        rev = max(time.time_ns(), int(project["updated_at"]) + 1)
        conn.execute("UPDATE ccfa_projects SET updated_at=? WHERE project_id=?", (rev, project["project_id"]))
    return _materials(conn, ccfa_builtin._project(conn, project["project_id"]))


def _findings(conn, item):
    row = conn.execute(
        "SELECT content,digest FROM published_sources WHERE source_id=? AND digest=?",
        (item["source_id"], item["digest"]),
    ).fetchone()
    if row:
        entries = list(
            conn.execute("SELECT * FROM entries WHERE source_id=? ORDER BY ordinal", (item["source_id"],))
        )
    else:
        row = conn.execute(
            "SELECT content,digest FROM workspace_revisions WHERE source_id=? AND digest=?",
            (item["source_id"], item["digest"]),
        ).fetchone()
        entries = [
            json.loads(r[0])
            for r in conn.execute(
                "SELECT data FROM workspace_revision_entries WHERE source_id=? AND digest=? ORDER BY ordinal",
                (item["source_id"], item["digest"]),
            )
        ]
    for entry in entries:
        if not row:
            continue
        start, quote = entry["evidence_start"], entry["evidence"]
        end = start + len(quote)
        if row["content"][start:end] != quote:
            raise ValueError("Comparison evidence does not match its source revision")
        anchor = {
            "source_id": item["source_id"],
            "digest": item["digest"],
            "ordinal": entry["ordinal"],
            "start": start,
            "end": end,
            "quote": quote,
            "page": entry["evidence_page"],
            "page_verified": bool(entry["evidence_page_verified"]),
            "receipt": revisions.receipt(item["source_id"], item["digest"], start, end, quote),
        }
        conditions = {}
        for field, aliases in CONDITION_FIELDS.items():
            found = re.search(
                r"(?:^|[;,，；\n|])\s*(?:" + aliases + r")\s*[:：=]\s*([^;,，；\n|]+)",
                entry["condition"],
                re.I,
            )
            conditions[field] = found[1].strip() if found else None
        yield {
            **item,
            **conditions,
            **{key: entry[key] if key in entry.keys() else "" for key in (
                "method", "claim", "condition", "review_status", "reviewer", "review_reason", "interpretation")},
            "evidence": anchor,
        }


def _compare(conn, project, args, *, exporting=False):
    material = _materials(conn, project)
    selected = args.get("source_ids")
    if selected is not None:
        selected = set(grounding.strings(selected, "source_ids", 2000))
        if selected.difference(i["source_id"] for i in material["items"]):
            raise ValueError("The selection contains sources outside this project")
    limit = library._integer(args.get("limit", 100), "limit", 1, 10000)
    offset = library._integer(args.get("offset", 0), "offset", 0, 2**63 - 1)
    dimensions = grounding.strings(args.get("dimensions", list(DIMENSIONS)), "dimensions", len(DIMENSIONS))
    if not dimensions or set(dimensions) - DIMENSIONS.keys():
        raise ValueError("Select at least one supported comparison dimension")
    rows = []
    for item in material["items"]:
        if selected is not None and item["source_id"] not in selected:
            continue
        findings = list(_findings(conn, item))
        rows.extend(
            findings
            or [
                {
                    **item,
                    "method": None,
                    "claim": None,
                    "condition": None,
                    "review_status": "no_finding",
                    "evidence": None,
                }
            ]
        )
    checks = {}
    for key in dimensions:
        present = [r[key] for r in rows if r.get(key)]
        # Normalise whitespace and case only; retain distinct budgets, metrics and settings.
        values = {" ".join(value.split()).casefold(): value for value in present}
        missing = len(rows) - len(present)
        state = (
            "different"
            if len(values) > 1
            else "missing"
            if not values
            else "incomplete"
            if missing
            else "reported"
        )
        checks[key] = {"status": state, "values": list(values.values()), "missing": missing}
        for row in rows:
            row.setdefault("condition_status", {})[key] = (
                "missing" if not row.get(key) else "different" if len(values) > 1 else "reported"
            )
    for row in rows:
        for key in DIMENSIONS.keys() - set(dimensions):
            row.pop(key, None)
    return {
        "project_id": project["project_id"],
        "revision": material["revision"],
        "total": len(rows),
        "dimensions": dimensions,
        "condition_checks": checks,
        "rows": rows if exporting else rows[offset : offset + limit],
        "next_offset": None if exporting or len(rows) <= offset + limit else offset + limit,
    }


def _export(conn, project, args):
    fmt = args.get("format", "markdown")
    if fmt not in ("markdown", "csv"):
        raise ValueError("format must be markdown or csv")
    result = _compare(conn, project, args, exporting=True)
    dimensions = result["dimensions"]
    fields = (
        "title",
        "source_id",
        "digest",
        "method",
        "condition",
        *(col for d in dimensions for col in (d, d + "_status", d + "_comparison")),
        "claim",
        "review_status",
        "reviewer",
        "review_reason",
        "interpretation",
        "quote",
        "page",
        "start",
        "end",
        "receipt",
    )
    out = io.StringIO(newline="")
    if fmt == "csv":
        writer = csv.writer(out)
        writer.writerow(fields)
    else:
        out.write("# " + project["title"] + "\n\n")
    for r in result["rows"]:
        values = {**r, **(r["evidence"] or {})}
        for key in dimensions:
            values[key + "_status"] = STATUS_LABELS[r["condition_status"][key]]
            values[key + "_comparison"] = STATUS_LABELS[result["condition_checks"][key]["status"]]
        if fmt == "csv":
            cells = [values.get(key, "") for key in fields]
            writer.writerow(
                [
                    "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                    for v in cells
                ]
            )
        else:
            out.write("## " + r["title"] + "\n\n")
            for key in dimensions:
                state = values[key + "_status"]
                out.write(
                    f"- {DIMENSIONS[key]}  {r.get(key) or '未报告'}（{state}，本组{values[key + '_comparison']}）\n"
                )
            for label, key in (
                ("方法", "method"),
                ("条件", "condition"),
                ("结论", "claim"),
                ("复核", "review_status"),
                ("审核人", "reviewer"),
                ("审核理由", "review_reason"),
                ("模型整理", "interpretation"),
                ("原文", "quote"),
                ("页码", "page"),
                ("来源", "source_id"),
                ("版本", "digest"),
                ("起点", "start"),
                ("终点", "end"),
                ("凭据", "receipt"),
            ):
                val = values.get(key)
                out.write(f"- {label}  {val if val is not None and val != '' else '未记录'}\n")
            out.write("\n")
    return {
        "project_id": project["project_id"],
        "format": fmt,
        "filename": "project-comparison." + ("md" if fmt == "markdown" else "csv"),
        "content": out.getvalue(),
    }


def _archive_rows(conn, kind, args):
    if kind == "aliases":
        for r in conn.execute("SELECT * FROM wiki_label_aliases ORDER BY label_type,alias_key"):
            yield {
                "record_type": "alias",
                "id": r["label_type"] + "/" + r["alias_key"],
                "title": r["alias_label"] + " → " + r["target_label"],
                **dict(r),
            }
        if library._has_table(conn, "wiki_alignment_reviews"):
            for r in conn.execute(
                "SELECT * FROM wiki_alignment_reviews ORDER BY label_type,label_key,target_key"
            ):
                yield {
                    "record_type": "alignment_review",
                    "id": r["label_type"] + "/" + r["label_key"] + "/" + r["target_key"],
                    "title": r["label_key"] + " → " + r["target_key"],
                    **dict(r),
                }
    elif kind == "exemplars":
        for r in conn.execute("SELECT * FROM wiki_exemplars ORDER BY title,exemplar_id"):
            record = dict(r)
            quote = record["evidence_quote"]
            sid, rev = record["source_id"], record["digest"]
            start, end = record["evidence_start"], record["evidence_end"]
            version = conn.execute(
                """SELECT substr(content,?,?) FROM (
                SELECT source_id,digest,content FROM sources UNION ALL SELECT source_id,digest,content FROM prior_publications
                UNION ALL SELECT source_id,digest,content FROM workspace_revisions) WHERE source_id=? AND digest=? LIMIT 1""",
                (start + 1, end - start, sid, rev),
            ).fetchone()
            record["moves"] = json.loads(record.pop("moves_json"))
            yield {
                **record,
                "record_type": "exemplar",
                "id": record["exemplar_id"],
                "evidence": {
                    "source_id": sid,
                    "digest": rev,
                    "start": start,
                    "end": end,
                    "page": record["evidence_page"],
                    "quote": quote,
                    "receipt": revisions.receipt(sid, rev, start, end, quote),
                    "available": bool(version and version[0] == quote),
                },
            }
    elif kind == "project_state":
        project = ccfa_builtin._project(conn, args.get("project_id"))
        ident = project["project_id"]
        yield {"record_type": "project", "id": ident, **ccfa_builtin._project_info(project)}
        for item in ccfa_builtin._read_claims(conn, ident):
            yield {"record_type": "claim", "id": item["claim_id"], "title": item["text"], **item}
        native = conn.execute(
            "SELECT * FROM ccfa_workspace_documents WHERE project_id=?", (ident,)
        ).fetchone()
        if native:
            yield {
                "record_type": "workspace",
                "id": ident,
                "title": "课题工作状态",
                "ccfa_yaml": json.loads(native["ccfa_yaml_json"]),
                "task_state": json.loads(native["task_state_json"]),
            }
        for r in conn.execute(
            "SELECT * FROM ccfa_monitor_snapshots WHERE project_id=? ORDER BY created_at,snapshot_id",
            (ident,),
        ):
            yield {
                "record_type": "saved_snapshot",
                "id": r["snapshot_id"],
                "title": r["query"],
                "comparators": json.loads(r["comparators"]),
                "created_at": r["created_at"],
            }
    else:
        raise ValueError("kind must be exemplars, aliases or project_state")


def _archive(conn, action, args):
    kind = args.get("kind")
    rows = list(_archive_rows(conn, kind, args))
    term = args.get("query")
    if term is not None:
        term = grounding.string(term, "query", 2000).casefold()
        rows = [row for row in rows if term in json.dumps(row, ensure_ascii=False).casefold()]
    if action == "archive_list":
        limit = library._integer(args.get("limit", 30), "limit", 1, 200)
        offset = library._integer(args.get("offset", 0), "offset", 0, 2**63 - 1)
        return {
            "kind": kind,
            "items": rows[offset : offset + limit],
            "total": len(rows),
            "next_offset": offset + limit if offset + limit < len(rows) else None,
        }
    fmt = args.get("format", "markdown")
    out = io.StringIO(newline="")
    if fmt == "csv":
        writer = csv.writer(out)
        writer.writerow(
            [
                "type",
                "id",
                "title",
                "source_id",
                "digest",
                "quote",
                "page",
                "start",
                "end",
                "receipt",
                "record_json",
            ]
        )
        for r in rows:
            evidence = r.get("evidence") or {}
            cells = [
                r["record_type"],
                r["id"],
                r["title"],
                *[
                    evidence.get(k)
                    for k in ("source_id", "digest", "quote", "page", "start", "end", "receipt")
                ],
                json.dumps(r, ensure_ascii=False),
            ]
            writer.writerow(
                [
                    "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                    for v in cells
                ]
            )
    elif fmt == "markdown":
        out.write(
            "# "
            + {"exemplars": "写作范例", "aliases": "人工术语对照", "project_state": "课题档案"}[kind]
            + "\n\n"
        )
        for r in rows:
            out.write("## " + r["title"] + "\n\n")
            # Serialize nested originals losslessly, including manual judgments and version-pinned citations.
            data = json.dumps(r, ensure_ascii=False, indent=2)
            fence = "`" * (1 + max([2] + [len(s) for s in re.findall(r"`+", data)]))
            out.write(f"{fence}json\n{data}\n{fence}\n\n")
    else:
        raise ValueError("format must be markdown or csv")
    return {
        "kind": kind,
        "format": fmt,
        "content": out.getvalue(),
        "filename": "archive-" + kind + (".csv" if fmt == "csv" else ".md"),
    }


def dispatch(db, action, args):
    if action not in (
        "project_materials",
        "project_link",
        "project_compare",
        "project_export",
        "archive_list",
        "archive_export",
    ):
        raise ValueError("Unknown workspace operation")
    with library._connection(db, write=action == "project_link") as conn:
        if not conn or not library._has_table(conn, "workspace_project_sources"):
            raise ValueError("Project workspace requires a migrated library")
        if action.startswith("archive_"):
            return _archive(conn, action, args)
        project = ccfa_builtin._project(conn, args.get("project_id"))
        if action == "project_materials":
            return _materials(conn, project)
        if action == "project_link":
            return _link(conn, project, args)
        if action == "project_export":
            return _export(conn, project, args)
        return _compare(conn, project, args)
