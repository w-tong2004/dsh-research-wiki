"""Project continuity, grounded writing exemplars and evidence packets for DSH."""

import json
import re
import time
import unicodedata

from . import ccfa_audit, grounding as g, knowledge, library


def ensure_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS ccfa_projects(
        project_id TEXT PRIMARY KEY,title TEXT NOT NULL,public_terms TEXT NOT NULL,private_terms TEXT NOT NULL,
        updated_at INTEGER NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ccfa_claim_ledger(
        project_id TEXT REFERENCES ccfa_projects ON DELETE CASCADE, claim_id TEXT NOT NULL,claim_text TEXT NOT NULL,
        verification_state TEXT NOT NULL CHECK(verification_state IN ('proposed','executed','verified')),
        linked_refs_json TEXT NOT NULL,section_target TEXT NOT NULL,updated_at INTEGER NOT NULL,
        PRIMARY KEY(project_id,claim_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS wiki_exemplars(
        exemplar_id TEXT PRIMARY KEY,source_id TEXT NOT NULL REFERENCES sources ON DELETE CASCADE,digest TEXT NOT NULL,
        title TEXT NOT NULL,venue TEXT NOT NULL,story_pattern TEXT NOT NULL,moves_json TEXT NOT NULL,
        reusable_techniques TEXT NOT NULL,do_not_copy_boundary TEXT NOT NULL,evidence_start INTEGER NOT NULL,
        evidence_end INTEGER NOT NULL,evidence_quote TEXT NOT NULL,evidence_page INTEGER,updated_at INTEGER NOT NULL,
        UNIQUE(source_id,digest))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ccfa_monitor_snapshots(
        project_id TEXT REFERENCES ccfa_projects ON DELETE CASCADE,snapshot_id TEXT NOT NULL,query TEXT NOT NULL,
        comparators TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(project_id,snapshot_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ccfa_workspace_documents(
        project_id TEXT PRIMARY KEY REFERENCES ccfa_projects ON DELETE CASCADE,
        ccfa_yaml_json TEXT NOT NULL DEFAULT '{}', task_state_json TEXT NOT NULL DEFAULT '{}')""")


def _project(conn, ident):
    row = conn.execute(
        "SELECT * FROM ccfa_projects WHERE project_id=?", (g.string(ident, "project_id"),)
    ).fetchone()
    if not row:
        raise ValueError("Unknown project_id")
    return dict(row)


def _project_info(project):
    return {
        "project_id": project["project_id"],
        "title": project["title"],
        "public_terms": json.loads(project["public_terms"]),
        "revision": str(project["updated_at"]),
    }


def _projects(conn, args):
    if not args.get("project_id"):
        return {
            "items": [
                _project_info(r)
                for r in conn.execute("SELECT * FROM ccfa_projects ORDER BY title,project_id")
            ]
        }
    ident = g.string(args["project_id"], "project_id", 200)
    current = conn.execute("SELECT * FROM ccfa_projects WHERE project_id=?", (ident,)).fetchone()
    if args.get("revision") is not None and (
        not current or str(current["updated_at"]) != str(args["revision"])
    ):
        raise ValueError("Project changed; reload its revision")
    if current and not any(k in args for k in ("title", "public_terms", "private_terms")):
        return _project_info(current)
    title = g.string(args.get("title", current["title"] if current else ident), "title", 300)
    public, private = (
        g.strings(args[k], k) if k in args else json.loads(current[k]) if current else []
        for k in ("public_terms", "private_terms")
    )
    if current and (title,public,private)==(current["title"],json.loads(current["public_terms"]),json.loads(current["private_terms"])):
        return _project_info(current)
    if current and args.get("revision") is None:
        raise ValueError("Updating an existing project needs its current revision")
    conn.execute(
        """INSERT INTO ccfa_projects VALUES(?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET
                    title=excluded.title, public_terms=excluded.public_terms,private_terms=excluded.private_terms,updated_at=excluded.updated_at""",
        (
            ident,
            title,
            json.dumps(public, ensure_ascii=False),
            json.dumps(private, ensure_ascii=False),
            time.time_ns(),
        ),
    )
    return _project_info(_project(conn, ident))


def _read_claims(conn, ident):
    items = []
    for row in conn.execute(
        "SELECT * FROM ccfa_claim_ledger WHERE project_id=? ORDER BY claim_id", (ident,)
    ):
        refs = [{"relation":"supports", **ref} for ref in json.loads(row["linked_refs_json"])]
        valid = True
        supported = False
        for ref in refs:
            try:
                evidence = g.anchor(conn, ref)
                supported |= ref["relation"] == "supports" and _supports(conn, evidence, row["claim_text"])
            except ValueError:
                valid = False
        conflicting = any(ref["relation"]=="contradicts" for ref in refs)
        valid &= row["verification_state"] != "verified" or (supported and not conflicting)
        items.append(
            {
                "claim_id": row["claim_id"],
                "text": row["claim_text"],
                "state": row["verification_state"],
                "effective_state": row["verification_state"] if valid else "needs_review",
                "has_conflicting_evidence": conflicting,
                "refs": refs,
                "section_target": row["section_target"],
            }
        )
    return items


def _supports(conn, ref, claim):
    if claim.strip() == ref["quote"].strip() and g.whole_statement(
        conn, ref["source_id"], ref["start"], ref["end"]
    ):
        return True
    if ref["ordinal"] is not None:
        entry = library.entry_at(conn, ref["source_id"], ref["digest"], ref["ordinal"])
        return bool(
            entry and entry.get("review_status") == "supported" and claim.strip() == entry["claim"].strip()
        )
    return False


def _claims(conn, args):
    project = _project(conn, args.get("project_id"))
    ident = project["project_id"]
    if args.get("revision") is not None and str(args["revision"]) != str(project["updated_at"]):
        raise ValueError("Project changed; reload its revision")
    if "text" not in args:
        return {"project_id": ident, "revision": str(project["updated_at"]), "items": _read_claims(conn, ident)}
    text = g.string(args["text"], "text", 8000)
    cid = g.string(args.get("claim_id", g.key(text)), "claim_id", 200)
    state = args.get("state", "proposed")
    if state not in ("proposed", "executed", "verified"):
        raise ValueError("Unknown claim state")
    refs = args.get("refs", [])
    if not isinstance(refs, list) or len(refs) > 32:
        raise ValueError("refs must contain at most 32 receipts")
    checked = []
    seen = {}
    for ref in refs:
        anchor = g.anchor(conn,ref)
        relation = ref.get("relation","supports")
        if relation not in ("supports","limits","contradicts"):
            raise ValueError("Claim evidence relation must be supports, limits or contradicts")
        receipt = anchor["receipt"]
        if receipt in seen and seen[receipt]!=relation:
            raise ValueError("One evidence span cannot have conflicting roles in the same claim")
        if receipt not in seen:
            checked.append({**anchor,"relation":relation})
            seen[receipt]=relation
    if state == "verified" and not any(ref["relation"]=="supports" and _supports(conn, ref, text) for ref in checked):
        raise ValueError(
            "A verified claim needs a current exact quote or a matching independently supported entry"
        )
    previous = conn.execute("SELECT * FROM ccfa_claim_ledger WHERE project_id=? AND claim_id=?", (ident,cid)).fetchone()
    saved_refs = [g.without_quote(r) for r in checked]
    section = str(args.get("section_target", ""))[:300]
    if previous:
        previous_refs=[{"relation":"supports",**r} for r in json.loads(previous["linked_refs_json"])]
        if (previous["claim_text"],previous["verification_state"],previous_refs,
                previous["section_target"]) == (text,state,saved_refs,section):
            return {"project_id":ident,"claim_id":cid,"state":state,"revision":str(project["updated_at"])}
        if args.get("revision") is None:
            raise ValueError("Updating an existing claim needs its current project revision")
    conn.execute(
        """INSERT INTO ccfa_claim_ledger VALUES(?,?,?,?,?,?,?) ON CONFLICT(project_id,claim_id) DO UPDATE SET
                    claim_text=excluded.claim_text,verification_state=excluded.verification_state,linked_refs_json=excluded.linked_refs_json,
                    section_target=excluded.section_target,updated_at=excluded.updated_at""",
        (
            ident,
            cid,
            text,
            state,
            json.dumps(saved_refs),
            section,
            time.time_ns(),
        ),
    )
    if library._has_table(conn,"workspace_project_sources"):
        conn.executemany("INSERT OR IGNORE INTO workspace_project_sources VALUES(?,?,?)",
                         ((ident,r["source_id"],r["digest"]) for r in checked))
    revision = max(time.time_ns(),int(project["updated_at"])+1)
    conn.execute("UPDATE ccfa_projects SET updated_at=? WHERE project_id=?", (revision, ident))
    return {"project_id": ident, "claim_id": cid, "state": state, "revision":str(revision)}


_MOVES = (
    ("abstract", r"abstract|摘要"),
    ("introduction", r"introduction|引言|背景"),
    ("method", r"method|approach|methodology|方法"),
    ("evidence", r"result|evaluation|experiment|实验|结果"),
    ("citation", r"related work|prior work|相关工作"),
    ("discussion", r"discussion|conclusion|讨论|结论"),
)


def _exemplars(conn, args):
    if not args.get("source_id"):
        term, venue = args.get("query", ""), args.get("venue", "")
        rows = conn.execute(
            """SELECT e.exemplar_id,e.title,e.source_id,e.digest,e.venue,e.story_pattern,e.moves_json,
                 e.reusable_techniques,e.do_not_copy_boundary FROM wiki_exemplars e JOIN sources s ON
                 s.source_id=e.source_id AND s.digest=e.digest WHERE instr(lower(e.venue),lower(?))>0 AND
                 instr(lower(e.title||' '||e.story_pattern||' '||e.moves_json||' '||e.reusable_techniques),lower(?))>0
                 ORDER BY e.updated_at DESC LIMIT ?""",
            (venue, term, library._integer(args.get("limit", 20), "limit", 1, 100)),
        )
        return {
            "items": [
                {**{k: r[k] for k in r.keys() if k != "moves_json"}, "moves": json.loads(r["moves_json"])}
                for r in rows
            ]
        }
    source = g.snapshot(conn, args)
    if source["kind"] not in ("paper", "exemplar"):
        raise ValueError("An exemplar needs a paper or exemplar source")
    scope = {"source_id": source["source_id"], "digest": source["digest"]}
    moves = args.get("moves")
    if moves is None:
        sections = (
            conn.execute(
                "SELECT title,start,end FROM source_sections WHERE source_id=? AND digest=? ORDER BY start",
                tuple(scope.values()),
            )
            if library._has_table(conn, "source_sections")
            else []
        )
        moves = []
        seen = set()
        for sec in sections:
            name = next((name for name, pattern in _MOVES if re.search(pattern, sec["title"], re.I)), None)
            if name and name not in seen:
                # Skip the heading itself when a section has prose on the following line.
                start = sec["start"]
                first_end = source["content"].find("\n", start, sec["end"])
                if first_end >= 0 and source["content"][first_end + 1 : sec["end"]].strip():
                    start = first_end + 1
                moves.append({"move": name, "start": start, "end": min(start + 600, sec["end"])})
                seen.add(name)
        if not moves:
            moves = [
                {
                    "move": "passage",
                    "start": args.get("start", 0),
                    "end": args.get("end", min(600, len(source["content"]))),
                }
            ]
    if not isinstance(moves, list) or not 1 <= len(moves) <= 20:
        raise ValueError("Provide 1–20 writing moves with source offsets")
    verified = [
        {"move": g.string(m.get("move"), "move", 200), **g.anchor(conn, {**m, **scope})} for m in moves
    ]
    first = verified[0]
    story = g.string(args.get("story_pattern", " → ".join(v["move"] for v in verified)), "story_pattern")
    venue = str(args.get("venue", ""))[:200]
    boundary = g.string(
        args.get(
            "do_not_copy_boundary",
            "Reuse the argument structure. Cite original results and write new prose.",
        ),
        "do_not_copy_boundary",
    )
    techniques = str(args.get("reusable_techniques", ""))[:4000]
    eid = g.key(source["source_id"], source["digest"])
    conn.execute(
        """INSERT INTO wiki_exemplars VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(source_id,digest) DO UPDATE SET venue=excluded.venue,story_pattern=excluded.story_pattern,
                    moves_json=excluded.moves_json,reusable_techniques=excluded.reusable_techniques,do_not_copy_boundary=excluded.do_not_copy_boundary,
                    evidence_start=excluded.evidence_start,evidence_end=excluded.evidence_end,evidence_quote=excluded.evidence_quote,
                    evidence_page=excluded.evidence_page,updated_at=excluded.updated_at""",
        (
            eid,
            *scope.values(),
            source["title"],
            venue,
            story,
            json.dumps(verified, ensure_ascii=False),
            techniques,
            boundary,
            first["start"],
            first["end"],
            first["quote"],
            first["page"],
            time.time_ns(),
        ),
    )
    return {
        "exemplar_id": eid,
        "title": source["title"],
        "moves": verified,
        "venue": venue,
        "story_pattern": story,
    }


def _public_query(project):
    public, private = json.loads(project["public_terms"]), json.loads(project["private_terms"])

    def normalized(text):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())

    denied = [normalized(t) for t in private if normalized(t)]
    terms = []
    for term in public:
        if (
            len(term) > 100
            or len(term.split()) > 10
            or any(t in normalized(" ".join([*terms, term])) for t in denied)
            or re.search(
                r"[@/:\\%=]|\b\d+(?:\.\d+)?\b|(?:token|password|secret|apikey|credential)\b", term, re.I
            )
        ):
            continue
        terms.append(term)
    return " ".join(terms)[:500]


_ROLES = ("closest_comparator", "mechanism_inspiration", "counterexample")


def _radar(conn, args, monitor, db):
    project = _project(conn, args.get("project_id"))
    query = _public_query(project)
    supplied = args.get("comparators", [])
    if not isinstance(supplied, list) or len(supplied) > 100:
        raise ValueError("comparators must be a list of at most 100 receipts")
    cases = []
    for item in supplied:
        if item.get("role") not in _ROLES:
            raise ValueError("Unknown comparator role")
        ref = g.anchor(conn, item)
        if g.snapshot(conn, ref)["kind"] != "paper":
            raise ValueError("Comparators must refer to imported papers")
        cases.append({"role": item["role"], **g.without_quote(ref)})
    cases.sort(key=lambda c: (c["role"], c["receipt"]))
    cases = list({(c["role"], c["receipt"]): c for c in cases}.values())
    local = args.get("query") or query
    candidates = []
    if local:
        local = g.string(local, "query")
        hits = library.search(db, local, limit=24)["entries"]
        seen = set()
        for hit in hits:
            if (
                hit["kind"] != "paper"
                or hit["pending_update"]
                or hit["source_id"] in seen
                or hit.get("review_status") in ("contradicted", "insufficient")
            ):
                continue
            seen.add(hit["source_id"])
            candidates.append(
                {
                    k: hit[k]
                    for k in (
                        "source_id",
                        "digest",
                        "ordinal",
                        "title",
                        "problem",
                        "method",
                        "claim",
                        "evidence",
                    )
                }
            )
    result = {
        "public_query": query,
        "external_search_performed": False,
        "comparators": cases,
        "local_candidates": candidates,
    }
    if not monitor:
        return result
    history = conn.execute(
        "SELECT * FROM ccfa_monitor_snapshots WHERE project_id=? ORDER BY created_at DESC LIMIT 20",
        (project["project_id"],),
    ).fetchall()
    if "comparators" not in args:
        rows = []
        for r in history:
            refs = json.loads(r["comparators"])
            stale = any(library.source_stale(conn, k["source_id"], k["digest"]) for k in refs)
            rows.append(
                {
                    "snapshot_id": r["snapshot_id"],
                    "public_query": r["query"] if r["query"] == query else "",
                    "query_withheld": r["query"] != query,
                    "comparators": refs,
                    "stale": stale,
                }
            )
        return {**result, "items": rows}
    sid = g.key(query, cases)
    previous = (
        {(c["role"], c["receipt"]) for c in json.loads(history[0]["comparators"])} if history else set()
    )
    added = [c for c in cases if (c["role"], c["receipt"]) not in previous]
    signal = (
        "FOLLOW-UP"
        if any(c["role"] in ("closest_comparator", "counterexample") for c in added)
        else "RESEARCH"
        if not cases or added
        else "RELAX"
    )
    conn.execute(
        "INSERT OR IGNORE INTO ccfa_monitor_snapshots VALUES(?,?,?,?,?)",
        (project["project_id"], sid, query, json.dumps(cases), time.time_ns()),
    )
    return {**result, "snapshot_id": sid, "added": added, "signal": signal}


def _gap(db, args):
    problem = g.string(args.get("problem"), "problem")
    rows = library.compare(db, problem, limit=200, papers_only=True)
    verified = [
        r for r in rows["entries"] if r.get("review_status") == "supported" and not r.get("pending_update")
    ]
    gaps, protocol = [], []
    for row in verified:
        ref = {k: row[k] for k in ("source_id", "digest", "ordinal", "evidence", "evidence_page")}
        if row["gap"]:
            gaps.append({"gap": row["gap"], "reference": ref})
        if row["condition"]:
            fields = {}
            for field in ("dataset", "metric", "baseline", "budget"):
                matched = re.search(
                    r"(?:^|[;\n,|])\s*" + field + r"\s*[:=]\s*([^;,\n|]+)", row["condition"], re.I
                )
                fields[field] = matched[1].strip() if matched else "—"
            protocol.append({**fields, "condition": row["condition"], "reference": ref})
    opposite = {}
    with library._connection(db) as conn:
        if conn and library._has_table(conn, "wiki_disagreement_references"):
            for r in rows["entries"]:
                for row in conn.execute(
                    """SELECT d.* FROM wiki_disagreements d JOIN wiki_disagreement_references f USING(disagreement_id)
                         WHERE f.source_id=? AND f.digest=? AND f.ordinal=? AND d.status='comparable_opposite'""",
                    (r["source_id"], r["digest"], r["ordinal"]),
                ):
                    if row["disagreement_id"] not in opposite:
                        refs = knowledge._resolve_references(conn, row)
                        if not any(ref["issue"] for ref in refs):
                            opposite[row["disagreement_id"]] = {
                                "id": row["disagreement_id"],
                                "title": row["title"],
                                "reason": row["reason"],
                                "refs": [
                                    {k: ref[k] for k in ("source_id", "digest", "ordinal")} for ref in refs
                                ],
                            }

    def cell(value):
        return value.replace("|", r"\|").replace("\n", " ")

    lines = ["| Dataset | Metric | Baseline | Budget |", "|---|---|---|---|"]
    for p in protocol:
        lines.append(
            "| " + " | ".join(cell(p[k]) for k in ("dataset", "metric", "baseline", "budget")) + " |"
        )
    return {
        "problem": problem,
        "gaps": gaps,
        "opposite": list(opposite.values()),
        "protocol": protocol,
        "markdown": "\n".join(lines),
        "truncated": rows["truncated"],
    }


def _sync(conn, args):
    """Exchange explicit workspace document contents. File access belongs to the DSH host."""
    ident = g.string(args.get("project_id"), "project_id", 200)
    doc = args.get("ccfa_yaml")
    states = args.get("task_state")
    if doc is not None or states is not None:
        if isinstance(doc, str):
            try:
                doc = json.loads(doc)
            except ValueError:
                try:
                    import yaml
                except ImportError as exc:
                    raise ValueError(
                        "YAML import needs PyYAML; JSON-formatted YAML is also accepted"
                    ) from exc
                doc = yaml.safe_load(doc)
        if isinstance(states, str):
            states = json.loads(states)
        if (
            doc is not None
            and not isinstance(doc, dict)
            or states is not None
            and not isinstance(states, dict)
        ):
            raise ValueError("Workspace documents must be objects")
        for payload in (doc or {}, states or {}):
            if payload.get("project_id", ident) != ident:
                raise ValueError("Project ID mismatch")
        native = (doc or {}).get("project", {})
        privacy = (doc or {}).get("privacy", {})
        if not isinstance(native, dict) or not isinstance(privacy, dict):
            raise ValueError("project and privacy must be objects")
        fields = {
            k: v
            for k, v in {**privacy, **(doc or {})}.items()
            if k in ("title", "public_terms", "private_terms")
        }
        if native.get("title"):
            fields["title"] = native["title"]
        if native.get("short_name"):
            existing = conn.execute(
                "SELECT private_terms FROM ccfa_projects WHERE project_id=?", (ident,)
            ).fetchone()
            fallback = json.loads(existing[0]) if existing else []
            fields["private_terms"] = [
                *g.strings(fields.get("private_terms", fallback), "private_terms"),
                native["short_name"],
            ]
        _projects(
            conn,
            {
                **fields,
                **({"revision": args["revision"]} if "revision" in args else {}),
                "project_id": ident,
            },
        )
        for source_doc in (doc, states):
            claim_list = (source_doc or {}).get("claims", [])
            if not isinstance(claim_list, list) or len(claim_list) > 1000:
                raise ValueError("claims must be an array of at most 1000")
            for claim in claim_list:
                if isinstance(claim, dict) and isinstance(claim.get("text"), str):
                    _claims(conn, {**claim, "project_id": ident, "revision":str(_project(conn,ident)["updated_at"])})
        conn.execute("INSERT OR IGNORE INTO ccfa_workspace_documents(project_id) VALUES(?)", (ident,))
        if doc is not None:
            conn.execute(
                "UPDATE ccfa_workspace_documents SET ccfa_yaml_json=? WHERE project_id=?",
                (json.dumps(doc, ensure_ascii=False), ident),
            )
        if states is not None:
            conn.execute(
                "UPDATE ccfa_workspace_documents SET task_state_json=? WHERE project_id=?",
                (json.dumps(states, ensure_ascii=False), ident),
            )
        conn.execute("UPDATE ccfa_projects SET updated_at=? WHERE project_id=?", (time.time_ns(), ident))
    info = _project_info(_project(conn, ident))
    private = json.loads(_project(conn, ident)["private_terms"])
    saved = conn.execute("SELECT * FROM ccfa_workspace_documents WHERE project_id=?", (ident,)).fetchone()
    target_doc = json.loads(saved["ccfa_yaml_json"]) if saved else {}
    target_state = json.loads(saved["task_state_json"]) if saved else {}
    claims = _read_claims(conn, ident)
    if "project" in target_doc:
        target_doc["project"]["title"] = info["title"]
        target_doc["privacy"] = {
            **target_doc.get("privacy", {}),
            "public_terms": info["public_terms"],
            "private_terms": private,
        }
        old = [v for v in target_doc.get("claims", []) if not isinstance(v, dict) or "text" not in v]
        target_doc["claims"] = old + claims
    else:
        target_doc.update({**info, "private_terms": private, "claims": claims})
    # The native task-state validator rejects unknown top-level fields. Keep that format intact.
    if "task_id" not in target_state:
        target_state.update({"project_id": ident, "revision": info["revision"], "claims": claims})
    return {
        "revision": info["revision"],
        "ccfa_yaml": json.dumps(target_doc, ensure_ascii=False, indent=2),
        "task_state": target_state,
    }


def dispatch(db, action, args):
    if action == "ccfa_project" and "yaml_text" in args:
        return dispatch(db, "ccfa_sync", {**args, "ccfa_yaml": args["yaml_text"]})
    if action == "ccfa_gap":
        return _gap(db, args)
    if action == "ccfa_packet":
        claims = dispatch(db, "ccfa_claim", {"project_id": args.get("project_id")})["items"]
        project = dispatch(db, "ccfa_project", {"project_id": args.get("project_id")})
        return {
            "schema_version": 1,
            "project": project,
            "claims": claims,
            "evidence": _gap(db, args) if args.get("problem") else None,
        }
    if action == "ccfa_audit":
        with library._connection(db) as conn:
            return ccfa_audit.run(conn, args, db)
    ops = {
        "ccfa_project": _projects,
        "ccfa_claim": _claims,
        "ccfa_exemplar": _exemplars,
        "ccfa_novelty": lambda c, a: _radar(c, a, False, db),
        "ccfa_monitor": lambda c, a: _radar(c, a, True, db),
        "ccfa_sync": _sync,
    }
    if action not in ops:
        raise ValueError("Unknown CCFA action")
    write = (
        action == "ccfa_project"
        and any(k in args for k in ("title", "public_terms", "private_terms"))
        or action == "ccfa_claim"
        and "text" in args
        or action == "ccfa_exemplar"
        and bool(args.get("source_id"))
        or action == "ccfa_monitor"
        and "comparators" in args
        or action == "ccfa_sync"
        and ("ccfa_yaml" in args or "task_state" in args)
    )
    with library._connection(db, write=write, create=write) as conn:
        if conn and write:
            ensure_schema(conn)
        if not conn or not library._has_table(conn, "ccfa_projects"):
            if action in ("ccfa_project", "ccfa_exemplar") and not args.get("project_id"):
                return {"items": []}
            raise ValueError("Unknown project_id")
        if action == "ccfa_project" and "project_id" in args and not write:
            return _project_info(_project(conn, args["project_id"]))
        return ops[action](conn, args)
