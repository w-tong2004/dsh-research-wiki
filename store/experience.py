"""Compress an explicitly imported trajectory into cards with revisitable receipts."""

from difflib import SequenceMatcher
import json
import math
import re
import time

from . import grounding as g, library, trajectory


def ensure_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS agent_experiences (
        exp_id TEXT PRIMARY KEY, exp_kind TEXT NOT NULL CHECK(exp_kind IN ('skill','lesson')),
        title TEXT NOT NULL, trigger_or_error TEXT NOT NULL, body_json TEXT NOT NULL,
        source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE, digest TEXT NOT NULL,
        evidence_start INTEGER NOT NULL, evidence_end INTEGER NOT NULL, evidence_quote TEXT NOT NULL, evidence_page INTEGER,
        support_count INTEGER NOT NULL DEFAULT 1, retrievals INTEGER NOT NULL DEFAULT 0, successes INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','superseded')),
        superseded_by TEXT REFERENCES agent_experiences(exp_id) ON DELETE SET NULL,
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS wiki_experience_support (
        exp_id TEXT REFERENCES agent_experiences(exp_id) ON DELETE CASCADE, receipt TEXT, source_id TEXT NOT NULL,
        digest TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL, PRIMARY KEY(exp_id,receipt))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS wiki_experience_feedback (
        exp_id TEXT REFERENCES agent_experiences(exp_id) ON DELETE CASCADE, event_id TEXT NOT NULL, outcome TEXT NOT NULL,
        receipt TEXT NOT NULL, source_id TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(exp_id,event_id),
        UNIQUE(exp_id,receipt))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_experience_policy(
        exp_id TEXT PRIMARY KEY REFERENCES agent_experiences(exp_id) ON DELETE CASCADE,
        failure_boundary TEXT NOT NULL DEFAULT '', inactive INTEGER NOT NULL DEFAULT 0 CHECK(inactive IN (0,1)))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS workspace_external_feedback(
        exp_id TEXT NOT NULL REFERENCES agent_experiences(exp_id) ON DELETE CASCADE, event_id TEXT NOT NULL,
        external_run_id TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL,
        PRIMARY KEY(exp_id,event_id), UNIQUE(exp_id,external_run_id))""")

    for table, fields in (
        ("wiki_experience_support", {"body_json": "TEXT", "page": "INTEGER"}),
        ("wiki_experience_feedback", {"start": "INTEGER", "end": "INTEGER"}),
    ):
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for field, datatype in fields.items():
            if field not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {field} {datatype}")
    conn.execute("""UPDATE wiki_experience_support AS x SET (body_json,page)=(SELECT e.body_json,e.evidence_page
        FROM agent_experiences e WHERE e.exp_id=x.exp_id) WHERE x.body_json IS NULL AND EXISTS(
        SELECT 1 FROM agent_experiences e WHERE e.exp_id=x.exp_id AND e.source_id=x.source_id
        AND e.digest=x.digest AND e.evidence_start=x.start AND e.evidence_end=x.end)""")
    # Reuse another independently recorded, current trace when a source is
    # replaced or removed. All offsets and serialized trace receipts move together.
    alternative = """FROM wiki_experience_support x JOIN sources s USING(source_id,digest)
        WHERE x.exp_id=agent_experiences.exp_id AND x.source_id<>OLD.source_id AND x.body_json IS NOT NULL"""
    for op, event, guard in (
        ("delete", "DELETE", ""),
        ("replace", "UPDATE OF digest", "WHEN OLD.digest<>NEW.digest"),
    ):
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS wiki_reanchor_experience_{op}
            BEFORE {event} ON sources {guard} BEGIN
            UPDATE agent_experiences SET (source_id,digest,evidence_start,evidence_end,evidence_quote,evidence_page,body_json)=
              (SELECT x.source_id,x.digest,x.start,x.end,substr(s.content,x.start+1,x.end-x.start),x.page,x.body_json
               {alternative} ORDER BY x.receipt LIMIT 1)
            WHERE source_id=OLD.source_id AND EXISTS(SELECT 1 {alternative});
            DELETE FROM wiki_experience_support WHERE source_id=OLD.source_id AND digest=OLD.digest;
            END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS wiki_experience_support_removed AFTER DELETE ON wiki_experience_support
        BEGIN UPDATE agent_experiences SET support_count=(SELECT count(*) FROM wiki_experience_support WHERE exp_id=OLD.exp_id)
        WHERE exp_id=OLD.exp_id; END""")


def _policy(conn, row):
    if library._has_table(conn, "workspace_experience_policy"):
        policy = conn.execute(
            "SELECT failure_boundary,inactive FROM workspace_experience_policy WHERE exp_id=?",
            (row["exp_id"],),
        ).fetchone()
        if policy is not None:
            return policy["failure_boundary"], bool(policy["inactive"])
    return "", False


def _card(row, boundary="", inactive=False):
    return {
        "exp_id": row["exp_id"],
        "uri": f"wiki://{row['exp_kind']}/{row['exp_id']}",
        "kind": row["exp_kind"],
        "title": row["title"],
        "trigger": row["trigger_or_error"],
        "revision": str(row["updated_at"]),
        "status": "inactive" if inactive else row["status"],
        "failure_boundary": boundary,
    }


def _distill(conn, args):
    row = g.snapshot(conn, args)
    if row["kind"] not in ("chat", "trajectory", "note"):
        raise ValueError("Distillation requires a chat, trajectory or note with a recorded outcome")
    content = row["content"]
    start = library._integer(args.get("start", 0), "start", 0, len(content) - 1)
    end = library._integer(args.get("end", len(content)), "end", start + 1, len(content))
    trace = trajectory.accepted(content, start, end)
    outcome, trigger, steps, result = (trace[k] for k in ("outcome", "trigger", "steps", "result"))
    scope = {"source_id": row["source_id"], "digest": row["digest"]}
    spans = [g.anchor(conn, {**scope, "start": s, "end": min(e, s + 16384)}) for s, e in trace["ranges"]]
    ref = g.anchor(conn, {**scope, "start": start, "end": end}) if end - start <= 16384 else spans[-1]
    if args.get("outcome", outcome) != outcome:
        raise ValueError("Declared outcome conflicts with the selected evidence")
    kind = "skill"
    trigger = g.string(args.get("trigger", trigger[:500]), "trigger")
    if "trigger" in args and not any(
        trigger in observed for observed in (trace["trigger"], *trace["steps"], trace["result"])
    ):
        raise ValueError("The trigger must be present in the selected trace")
    title = g.string(args.get("title", trigger[:80]), "title", 200)
    steps = g.strings(args.get("steps", [s[:300] for s in steps][-6:]), "steps", 12)
    if any(not any(step in observed for observed in trace["steps"]) for step in steps):
        raise ValueError("Workflow steps must be present in the selected trace")
    body = {
        "steps": steps,
        "result": result[:1000],
        "outcome": outcome,
        "trace_refs": [g.without_quote(s) for s in spans],
    }
    body["verification_rule"] = result[:350]

    def fingerprint(s):
        return " ".join(s.casefold().split())

    exp_id = g.key(
        kind,
        fingerprint(trigger),
        [fingerprint(s) for s in steps],
        fingerprint(body["result"]),
        [body.get(k, "") for k in ("failed_assumption", "recovery_recipe", "hard_constraint")],
    )
    old = conn.execute("SELECT * FROM agent_experiences WHERE exp_id=?", (exp_id,)).fetchone()
    if old and old["status"] != "active":
        return {
            **_card(old, *_policy(conn, old)),
            "superseded_by": old["superseded_by"],
            "changed": False,
        }
    now = time.time_ns()
    conn.execute(
        """INSERT INTO agent_experiences(exp_id,exp_kind,title,trigger_or_error,body_json,source_id,digest,
                    evidence_start,evidence_end,evidence_quote,evidence_page,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(exp_id) DO NOTHING""",
        (
            exp_id,
            kind,
            title,
            trigger,
            json.dumps(body, ensure_ascii=False),
            ref["source_id"],
            ref["digest"],
            ref["start"],
            ref["end"],
            ref["quote"],
            ref["page"],
            now,
            now,
        ),
    )
    added = conn.execute(
        "INSERT OR IGNORE INTO wiki_experience_support(exp_id,receipt,source_id,digest,start,end,body_json,page) VALUES(?,?,?,?,?,?,?,?)",
        (
            exp_id,
            ref["receipt"],
            ref["source_id"],
            ref["digest"],
            ref["start"],
            ref["end"],
            json.dumps(body, ensure_ascii=False),
            ref["page"],
        ),
    ).rowcount
    if added or old and library.source_stale(conn, old["source_id"], old["digest"]):
        # Re-anchor an identical card when its original source is edited.
        conn.execute(
            """UPDATE agent_experiences SET support_count=(SELECT count(*) FROM wiki_experience_support WHERE exp_id=?),
                        source_id=?,digest=?,evidence_start=?,evidence_end=?,evidence_quote=?,evidence_page=?,body_json=?,updated_at=? WHERE exp_id=?""",
            (
                exp_id,
                ref["source_id"],
                ref["digest"],
                ref["start"],
                ref["end"],
                ref["quote"],
                ref["page"],
                json.dumps(body, ensure_ascii=False),
                now,
                exp_id,
            ),
        )
    previous = args.get("supersedes")
    if previous:
        if (
            previous == exp_id
            or not conn.execute(
                """UPDATE agent_experiences SET status='superseded',superseded_by=?,updated_at=?
                   WHERE exp_id=? AND (status='active' OR superseded_by=?)""",
                (exp_id, now, previous, exp_id),
            ).rowcount
        ):
            raise ValueError("Superseded card must be a different active card")
    suggestions = []
    for other in conn.execute(
        """SELECT e.exp_id,e.title,e.trigger_or_error FROM agent_experiences e JOIN sources s
               ON s.source_id=e.source_id AND s.digest=e.digest WHERE e.exp_id<>? AND e.exp_kind=? AND e.status='active'""",
        (exp_id, kind),
    ):
        if (
            SequenceMatcher(None, fingerprint(trigger), fingerprint(other["trigger_or_error"])).ratio()
            >= 0.78
        ):
            suggestions.append({"exp_id": other["exp_id"], "title": other["title"]})
            if len(suggestions) == 5:
                break
    stored = conn.execute("SELECT * FROM agent_experiences WHERE exp_id=?", (exp_id,)).fetchone()
    return {
        **_card(stored, *_policy(conn, stored)),
        "changed": bool(added),
        "support_count": stored["support_count"],
        "source": g.without_quote(ref),
        "similar_cards": suggestions,
    }


def _list(conn, args):
    limit = library._integer(args.get("limit", 20), "limit", 1, 100)
    query = args.get("query", "")
    if not isinstance(query, str):
        raise ValueError("query must be text")
    include_inactive = args.get("include_inactive", False)
    if not isinstance(include_inactive, bool):
        raise ValueError("include_inactive must be a boolean")
    policy = (
        "workspace_experience_policy"
        if library._has_table(conn, "workspace_experience_policy")
        else "(SELECT NULL exp_id,'' failure_boundary,0 inactive)"
    )
    external = (
        "workspace_external_feedback"
        if library._has_table(conn, "workspace_external_feedback")
        else "(SELECT NULL exp_id)"
    )
    rows = conn.execute(
        f"""SELECT e.*,count(f.outcome)+coalesce(x.failures,0) AS uses,coalesce(sum(f.outcome='success'),0) AS wins,
                    coalesce(x.failures,0) AS external_failures,coalesce(p.failure_boundary,'') AS boundary,coalesce(p.inactive,0) AS inactive
             FROM agent_experiences e JOIN sources s ON s.source_id=e.source_id AND s.digest=e.digest
             LEFT JOIN {policy} p ON p.exp_id=e.exp_id
             LEFT JOIN (SELECT exp_id,count(*) AS failures FROM {external} GROUP BY exp_id) x ON x.exp_id=e.exp_id
             LEFT JOIN (SELECT f.* FROM wiki_experience_feedback f JOIN sources s ON s.source_id=f.source_id AND s.digest=f.digest) f
               ON f.exp_id=e.exp_id WHERE e.exp_kind='skill' AND ((e.status='active' AND coalesce(p.inactive,0)=0) OR (? AND p.inactive=1))
               AND instr(lower(e.title||' '||e.trigger_or_error||' '||e.body_json||' '||coalesce(p.failure_boundary,'')),lower(?))>0
             GROUP BY e.exp_id""",
        (include_inactive, query),
    ).fetchall()
    total = sum(r["uses"] for r in rows)
    items = []
    for row in rows:
        uses, wins = row["uses"], row["wins"]
        score = (1 + wins) / (2 + uses) + math.sqrt(2 * math.log(2 + total) / (1 + uses))
        items.append(
            {
                **_card(row, row["boundary"], row["inactive"]),
                "outcomes": uses,
                "successes": wins,
                "external_failures": row["external_failures"],
                "ucb": round(score, 5),
            }
        )
    items.sort(key=lambda item: (-item["ucb"], item["exp_id"]))
    return {"items": items[:limit], "total": len(items)}


def _resolve(conn, args):
    uri = g.string(args.get("uri"), "uri")
    match = re.fullmatch(r"wiki://(skill|lesson)/([0-9a-f]{24})", uri)
    if not match:
        raise ValueError("Invalid skill or lesson URI")
    kind, exp_id = match.groups()
    row = conn.execute(
        "SELECT * FROM agent_experiences WHERE exp_kind=? AND exp_id=?", (kind, exp_id)
    ).fetchone()
    if (
        not row
        or row["exp_kind"] != "skill"
        or row["status"] != "active"
        or _policy(conn, row)[1]
        or library.source_stale(conn, row["source_id"], row["digest"])
    ):
        raise ValueError("Experience is missing, superseded, or its source has changed")
    level = args.get("level", "L1")
    result = _card(row, *_policy(conn, row))
    uses, wins = conn.execute(
        """SELECT count(*),coalesce(sum(f.outcome='success'),0) FROM wiki_experience_feedback f
        JOIN sources s ON s.source_id=f.source_id AND s.digest=f.digest WHERE f.exp_id=?""",
        (exp_id,),
    ).fetchone()
    outside = (
        conn.execute("SELECT count(*) FROM workspace_external_feedback WHERE exp_id=?", (exp_id,)).fetchone()[
            0
        ]
        if library._has_table(conn, "workspace_external_feedback")
        else 0
    )
    result.update(outcomes=uses + outside, successes=wins, external_failures=outside)
    body = json.loads(row["body_json"])
    trace_refs = body.pop("trace_refs", [])
    if level in ("L1", "L2"):
        result.update(body)
    if level == "L2":
        result["source"] = g.anchor(
            conn, {**dict(row), "start": row["evidence_start"], "end": row["evidence_end"]}
        )
        result["trace"] = [g.anchor(conn, r) for r in trace_refs]
        result["external_feedback"] = (
            [
                dict(r)
                for r in conn.execute(
                    """SELECT event_id,external_run_id,reason,created_at
            FROM workspace_external_feedback WHERE exp_id=? ORDER BY created_at DESC LIMIT 50""",
                    (exp_id,),
                )
            ]
            if library._has_table(conn, "workspace_external_feedback")
            else []
        )
    if level not in ("L0", "L1", "L2"):
        raise ValueError("level must be L0, L1, or L2")
    return result


def _update(conn, args):
    exp_id = g.string(args.get("exp_id"), "exp_id")
    revision = g.string(args.get("revision"), "revision", 64)
    row = conn.execute(
        "SELECT * FROM agent_experiences WHERE exp_id=? AND exp_kind='skill'", (exp_id,)
    ).fetchone()
    if row is None or library.source_stale(conn, row["source_id"], row["digest"]):
        raise ValueError("Experience is missing or stale")
    boundary, inactive = _policy(conn, row)
    if row["status"] != "active" and not inactive:
        raise ValueError("Superseded or quarantined experience cannot be edited")
    if revision != str(row["updated_at"]):
        raise ValueError("Experience changed; reload its revision")
    if "failure_boundary" not in args and not args.get("deactivate"):
        raise ValueError("Select a failure boundary or deactivate the experience")
    deactivate = args.get("deactivate", False)
    new_boundary = args.get("failure_boundary", boundary)
    if not isinstance(deactivate, bool) or not isinstance(new_boundary, str) or len(new_boundary) > 2000:
        raise ValueError("Invalid experience update; the boundary must be text of at most 2000 characters")
    new_boundary = new_boundary.strip()
    new_inactive = inactive or deactivate
    changed = (new_boundary, new_inactive) != (boundary, inactive)
    if changed:
        conn.execute(
            """INSERT INTO workspace_experience_policy VALUES(?,?,?)
            ON CONFLICT(exp_id) DO UPDATE SET failure_boundary=excluded.failure_boundary,inactive=excluded.inactive""",
            (exp_id, new_boundary, int(new_inactive)),
        )
        conn.execute(
            "UPDATE agent_experiences SET updated_at=?,status=? WHERE exp_id=?",
            (max(time.time_ns(), int(revision) + 1), "superseded" if new_inactive else "active", exp_id),
        )
        row = conn.execute("SELECT * FROM agent_experiences WHERE exp_id=?", (exp_id,)).fetchone()
    return {**_card(row, new_boundary, new_inactive), "changed": changed}


def _external_feedback(conn, args, row, event):
    if args.get("outcome") != "failure" or any(
        k in args for k in ("source_id", "digest", "start", "end", "ordinal", "receipt")
    ):
        raise ValueError("External failure feedback takes an independent run ID and no source evidence")
    run = g.string(args.get("external_run_id"), "external_run_id", 512)
    reason = args.get("reason", "")
    if (
        any(c.isspace() or ord(c) < 32 for c in run)
        or not isinstance(reason, str)
        or len(reason) > 500
        or len(reason.splitlines()) > 1
    ):
        raise ValueError("Supply one external run identifier and an optional short, single-line reason")
    exp_id = row["exp_id"]
    if (
        run == row["source_id"]
        or conn.execute(
            "SELECT 1 FROM wiki_experience_support WHERE exp_id=? AND source_id=?", (exp_id, run)
        ).fetchone()
    ):
        raise ValueError("Reuse feedback needs an independent external run")
    if conn.execute(
        "SELECT 1 FROM wiki_experience_feedback WHERE exp_id=? AND event_id=?", (exp_id, event)
    ).fetchone():
        raise ValueError("Feedback event already recorded with source evidence")
    previous = conn.execute(
        """SELECT * FROM workspace_external_feedback
        WHERE exp_id=? AND (event_id=? OR external_run_id=?)""",
        (exp_id, event, run),
    ).fetchall()
    if previous:
        if (
            len(previous) != 1
            or previous[0]["external_run_id"] != run
            or previous[0]["reason"] != reason.strip()
        ):
            raise ValueError("External feedback event already recorded with a different run or reason")
        return {"exp_id": exp_id, "recorded": False, "evidence_type": "external_run", "external_run_id": run}
    now = max(time.time_ns(), row["updated_at"] + 1)
    conn.execute(
        "INSERT INTO workspace_external_feedback VALUES(?,?,?,?,?)", (exp_id, event, run, reason.strip(), now)
    )
    conn.execute(
        "UPDATE agent_experiences SET retrievals=retrievals+1,updated_at=? WHERE exp_id=?", (now, exp_id)
    )
    return {"exp_id": exp_id, "recorded": True, "evidence_type": "external_run", "external_run_id": run}


def _feedback(conn, args):
    exp_id = g.string(args.get("exp_id"), "exp_id")
    event = g.string(args.get("event_id"), "event_id", 180)
    row = conn.execute("SELECT * FROM agent_experiences WHERE exp_id=?", (exp_id,)).fetchone()
    if (
        not row
        or row["exp_kind"] != "skill"
        or row["status"] != "active"
        or library.source_stale(conn, row["source_id"], row["digest"])
    ):
        raise ValueError("Experience is missing, superseded, or stale")
    if "external_run_id" in args:
        return _external_feedback(conn, args, row, event)
    if (
        "reason" in args
        or conn.execute(
            "SELECT 1 FROM workspace_external_feedback WHERE exp_id=? AND event_id=?", (exp_id, event)
        ).fetchone()
    ):
        raise ValueError("Source feedback cannot overwrite an external report")
    ref = g.anchor(conn, args)
    overlap = conn.execute(
        """SELECT 1 FROM wiki_experience_support WHERE exp_id=? AND source_id=? AND digest=?
                              AND start<? AND end>?""",
        (exp_id, ref["source_id"], ref["digest"], ref["end"], ref["start"]),
    ).fetchone()
    trace_refs = json.loads(row["body_json"]).get("trace_refs", [])
    if overlap or any(
        r["source_id"] == ref["source_id"]
        and r["digest"] == ref["digest"]
        and r["start"] < ref["end"]
        and ref["start"] < r["end"]
        for r in trace_refs
    ):
        raise ValueError("A reuse outcome needs evidence separate from the original trace")
    feedback_source = g.snapshot(conn, args)
    if feedback_source["kind"] not in ("trajectory", "note", "chat"):
        raise ValueError("Reuse feedback requires a recorded trajectory, chat or note")
    folded = trajectory.fold(feedback_source["content"], ref["start"], ref["end"])
    if folded["outcome"] != args.get("outcome"):
        raise ValueError("Outcome does not match recorded evidence")
    start, end = folded["outcome_range"]
    outcome_ref = g.anchor(
        conn, {"source_id": ref["source_id"], "digest": ref["digest"], "start": start, "end": end}
    )
    # Distinct windows around the same observed result count as a single use.
    receipts = (ref["receipt"], outcome_ref["receipt"])
    previous = conn.execute(
        "SELECT * FROM wiki_experience_feedback WHERE exp_id=? AND (event_id=? OR receipt IN (?,?))",
        (exp_id, event, *receipts),
    ).fetchall()
    if previous:
        if (
            len(previous) != 1
            or previous[0]["receipt"] not in receipts
            or previous[0]["outcome"] != args["outcome"]
        ):
            raise ValueError("Feedback event already recorded with different evidence")
        return {"exp_id": exp_id, "recorded": False}
    conn.execute(
        "INSERT INTO wiki_experience_feedback(exp_id,event_id,outcome,receipt,source_id,digest,start,end) VALUES(?,?,?,?,?,?,?,?)",
        (
            exp_id,
            event,
            args["outcome"],
            outcome_ref["receipt"],
            ref["source_id"],
            ref["digest"],
            start,
            end,
        ),
    )
    conn.execute(
        "UPDATE agent_experiences SET retrievals=retrievals+1,successes=successes+?,updated_at=? WHERE exp_id=?",
        (int(args["outcome"] == "success"), time.time_ns(), exp_id),
    )
    return {"exp_id": exp_id, "recorded": True}


def dispatch(db, action, args):
    ops = {
        "experience_distill": _distill,
        "experience_feedback": _feedback,
        "experience_list": _list,
        "experience_resolve": _resolve,
        "experience_update": _update,
    }
    if action not in ops:
        raise ValueError("Unknown experience action")
    write = action in ("experience_distill", "experience_feedback", "experience_update")
    with library._connection(db, write=write) as conn:
        if conn and conn.execute("PRAGMA user_version").fetchone()[0] in (1, 2):
            raise ValueError("Migrate this legacy library to validate experience admission before reuse")
        if conn and write:
            ensure_schema(conn)
        if not conn or not library._has_table(conn, "agent_experiences"):
            if action == "experience_list":
                return {"items": [], "total": 0}
            raise ValueError("No imported sources or experiences")
        return ops[action](conn, args)
