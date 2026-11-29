"""Suggest cross-paper evidence pairs. Text similarity never decides a disagreement."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import fsum, log, sqrt
import re
import unicodedata

from . import knowledge, library


_SCAN_SQL = """
    CREATE TABLE IF NOT EXISTS wiki_disagreement_scans (
        source_id TEXT PRIMARY KEY REFERENCES sources(source_id) ON DELETE CASCADE,
        digest TEXT NOT NULL
    )
"""
_TOKEN_PATTERN = re.compile(r"[\u3400-\u9fff]+|[a-z][a-z0-9]+(?:[-_][a-z0-9]+)*")
_STOP_WORDS = frozenset(
    "the and of in at to on as by from for is are this that with without be a an it or each "
    "does do during using use can may paper table figure results shows show under results based".split()
)
_COMPARISON_TERMS = {
    "retrieval_timing": r"动态检索|在线检索|重检索|逐步检索|固定技能|开局.{0,3}检索|dynamic retrieval|online retrieval|re-retrieval|static retrieval|pre-execution retrieval",
    "retrieval_size": r"检索数量|召回.{0,4}条|多条.{0,4}经验|注入.{0,5}技能|经验.{0,4}数量|top[-‐‑ ]?k|number of.{0,25}(retrieved|injected|experiences)",
    "failure_memory": r"失败轨迹|失败经验|失败来源|失败示范|failed (runs?|trajector(?:y|ies)|experiences?|traces?)|failure (trajector(?:y|ies)|traces?|memory)",
    "raw_trajectory": r"原始轨迹|整条轨迹|完整轨迹|raw (trajector(?:y|ies)|traces?)|full trajectories",
    "experience_abstraction": r"抽象见解|抽象技能|提炼.{0,4}经验|归纳.{0,4}工作流|abstract(?:ion|ed) (?:memory|skills?|strateg(?:y|ies))|distill.{0,20}(?:guidance|workflows?|strategies|insights)",
    "persistence": r"持久化|常驻|丢弃|持续写入|persist(?:ence|ent|ed)?|discard(?:ing)?",
    "paired_memory_sources": r"记忆.{0,6}(?:组合|合用)|组合.{0,6}(?:工作流|记忆)|both sources|combined memory|joint memory|unified memory",
}
_COMPARISON_PATTERNS = {name: re.compile(pattern, re.I) for name, pattern in _COMPARISON_TERMS.items()}


def _targets_sql(conn):
    pending = ""
    if library._has_table(conn, "wiki_disagreement_scans"):
        pending = """AND NOT EXISTS (
            SELECT 1 FROM wiki_disagreement_scans d WHERE d.source_id=s.source_id AND d.digest=s.digest
        )"""
    return "FROM sources s WHERE s.kind='paper' AND s.status='ready' " + pending


def targets(db: str, limit: int = 16) -> list[dict]:
    limit = library._integer(limit, "limit", 1, 200)
    with library._connection(db) as conn:
        if conn is None:
            return []
        return [dict(row) for row in conn.execute(
            "SELECT s.source_id, s.digest, s.title " + _targets_sql(conn) + " ORDER BY s.source_id LIMIT ?", (limit,)
        )]


def counts(conn) -> dict:
    if conn is None:
        return {"total": 0, "remaining": 0}
    return {
        "total": conn.execute("SELECT count(*) FROM sources WHERE kind='paper' AND status='ready'").fetchone()[0],
        "remaining": conn.execute("SELECT count(*) " + _targets_sql(conn)).fetchone()[0],
    }


def overview(db: str) -> dict:
    with library._connection(db) as conn:
        return counts(conn)


def _mark_complete(conn, source_id, digest):
    conn.execute(_SCAN_SQL)
    conn.execute("""
        INSERT INTO wiki_disagreement_scans(source_id,digest) VALUES (?,?)
        ON CONFLICT(source_id) DO UPDATE SET digest=excluded.digest
    """, (source_id, digest))


def _is_current(conn, source_id, digest):
    return conn is not None and conn.execute(
        "SELECT 1 FROM sources WHERE source_id=? AND digest=? AND kind='paper' AND status='ready'",
        (source_id, digest),
    ).fetchone() is not None


def finish(db: str, source_id: str, digest: str) -> dict:
    with library._connection(db, write=True) as conn:
        if not _is_current(conn, source_id, digest):
            return {"completed": False}
        _mark_complete(conn, source_id, digest)
        return {"completed": True}


def _terms(text):
    for token in _TOKEN_PATTERN.findall(unicodedata.normalize("NFKC", text).lower()):
        if token[0] >= "\u3400":
            yield from (token[i:i + 2] for i in range(len(token) - 1))
        elif token not in _STOP_WORDS:
            yield token
            if "-" in token or "_" in token:
                yield from (part for part in re.split("[-_]", token) if len(part) > 2 and part not in _STOP_WORDS)


def _related(rows, source_id, limit):
    """Use distinctive shared terms and existing label aliases to shortlist diverse pairs."""
    term_docs = defaultdict(list)
    doc_terms = []
    comparison_axes = []
    for index, row in enumerate(rows):
        core = set(_terms(" ".join(row[key] for key in ("problem", "method", "claim", "topic", "approach"))))
        context = set(_terms(row["condition"] + " " + row["evidence"][:500]))
        terms = {term: 1.0 if term in core else 0.45 for term in core | context}
        doc_terms.append(terms)
        material = row["problem"] + " " + row["claim"] + " " + row["evidence"][:500]
        comparison_axes.append({name for name, pattern in _COMPARISON_PATTERNS.items() if pattern.search(material)})
        for term in sorted(terms):
            term_docs[term].append(index)
    max_frequency = max(2, int(len(rows) * .18))
    idf = {term: log(1 + len(rows) / len(indices)) for term, indices in term_docs.items()
           if 2 <= len(indices) <= max_frequency}
    # Reader and writer workers use independent hash seeds. Stable norms keep the shortlist receipt reusable.
    norms = [sqrt(fsum(weight * weight * idf[term] for term, weight in terms.items() if term in idf))
             for terms in doc_terms]
    # Include exact canonical label matches even when every document uses the same term.
    labels = defaultdict(list)
    for index, row in enumerate(rows):
        for field in ("topic", "approach"):
            if row[field]:
                labels[field, row[field]].append(index)

    ranked = []
    for left, row in enumerate(rows):
        if row["source_id"] != source_id:
            continue
        scores = defaultdict(float)
        if norms[left]:
            for term, weight in sorted(doc_terms[left].items()):
                if term not in idf:
                    continue
                for right in term_docs[term]:
                    if rows[right]["source_id"] != source_id and rows[right]["digest"] != row["digest"]:
                        scores[right] += weight * doc_terms[right][term] * idf[term] / (norms[left] * norms[right])
        for field, bonus in (("topic", .40), ("approach", .18)):
            similar = labels.get((field, row[field]), ())
            for right in similar:
                if rows[right]["source_id"] != source_id and rows[right]["digest"] != row["digest"]:
                    scores[right] += bonus / sqrt(len(similar))
        for right in scores:
            if comparison_axes[left] & comparison_axes[right]:
                scores[right] += .18
        ranked.extend((score, left, right) for right, score in
                      sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:5] if score >= .11)

    selected = []
    by_entry, by_source = Counter(), Counter()
    for score, left, right in sorted(ranked, key=lambda item: (-item[0], item[1], item[2])):
        other_source = rows[right]["source_id"]
        if by_entry[left] >= 2 or by_entry[right] >= 2 or by_source[other_source] >= 4:
            continue
        selected.append((left, right, score))
        by_entry.update((left, right))
        by_source[other_source] += 1
        if len(selected) == limit:
            break
    return selected


def candidates(db: str, source_id: str, digest: str, limit: int = 12) -> dict:
    limit = library._integer(limit, "limit", 1, 100)
    with library._connection(db) as conn:
        if not _is_current(conn, source_id, digest):
            return {"current": False, "entries": [], "pairs": []}
        rows = _evidence_rows(conn)
    return _shortlist(rows, source_id, limit)


def _evidence_rows(conn):
    resolver = knowledge.label_resolver(conn)
    rows = []
    for value in conn.execute("""
        SELECT s.source_id,s.digest,s.title,e.ordinal,e.problem,e.method,e.claim,e.condition,
               substr(e.evidence,1,1800) AS evidence,e.evidence_page,e.review_status
        FROM entries e JOIN sources s USING(source_id)
        WHERE s.kind='paper' AND s.status='ready' AND e.claim<>'' AND e.review_status='supported'
        ORDER BY s.source_id,e.ordinal
    """):
        row = dict(value)
        row["topic"] = resolver.key("problem", row["problem"])
        row["approach"] = resolver.key("method", row["method"])
        rows.append(row)
    return rows


def _shortlist(rows, source_id, limit=12):
    pairs = _related(rows, source_id, limit)
    selected = list(dict.fromkeys(i for left, right, _ in pairs for i in (left, right)))
    indices = {old: new for new, old in enumerate(selected)}
    return {
        "current": True,
        "entries": [{key: val for key, val in rows[i].items() if key not in ("topic", "approach")} for i in selected],
        "pairs": [{"left": indices[left], "right": indices[right], "similarity": round(score, 4)}
                  for left, right, score in pairs],
    }


def _scan_receipt(source_id, digest, shortlist):
    evidence = json.dumps([source_id, digest, shortlist], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(evidence.encode("utf-8")).hexdigest()


def scan_next(db: str) -> dict:
    with library._connection(db) as conn:
        if conn is None:
            return {"source": None}
        target = conn.execute(
            "SELECT s.source_id,s.digest,s.title " + _targets_sql(conn) + " ORDER BY s.source_id LIMIT 1"
        ).fetchone()
        if target is None:
            return {"source": None}
        rows = _evidence_rows(conn)
    shortlist = _shortlist(rows, target["source_id"])
    return {
        "source": dict(target),
        "receipt": _scan_receipt(target["source_id"], target["digest"], shortlist),
        "pairs": [{"pair": index, **pair} for index, pair in enumerate(shortlist["pairs"])],
        "entries": shortlist["entries"],
    }


def scan_commit(db: str, source_id: str, digest: str, receipt: str, reviews: list[dict]) -> dict:
    with library._connection(db, write=True) as conn:
        if not _is_current(conn, source_id, digest):
            raise ValueError("This paper revision is no longer current. Request the next pending scan.")
        if library._has_table(conn, "wiki_disagreement_scans") and conn.execute(
            "SELECT 1 FROM wiki_disagreement_scans WHERE source_id=? AND digest=?", (source_id, digest)
        ).fetchone():
            return {"completed": True, "already_completed": True, "records": []}
        shortlist = _shortlist(_evidence_rows(conn), source_id)
        if _scan_receipt(source_id, digest, shortlist) != receipt:
            raise ValueError("The evidence shortlist changed or is for a different revision. Request a fresh scan.")
        if not isinstance(reviews, list):
            raise ValueError("reviews must contain a decision for each offered pair")
        pair_indexes = [item.get("pair") for item in reviews if isinstance(item, dict)]
        if (len(pair_indexes) != len(reviews) or any(type(index) is not int for index in pair_indexes)
                or sorted(pair_indexes) != list(range(len(shortlist["pairs"])))):
            raise ValueError("Review each offered pair exactly once before completing this paper's scan.")
        findings = [review for review in reviews if "finding" in review]
        if len(findings) > 3:
            raise ValueError("Retain at most three evidence-supported findings.")
        records = []
        for review in reviews:
            reason = knowledge._text(review.get("reason"), "review reason", 9500)
            if "finding" not in review:
                continue
            finding = review["finding"]
            pair = shortlist["pairs"][review["pair"]]
            references = []
            for side in ("left", "right"):
                entry = shortlist["entries"][pair[side]]
                ref = {field: entry[field] for field in ("source_id", "digest", "ordinal")}
                references.append({**ref, "direction": finding[f"{side}_direction"]})
            status = finding["status"]
            if status == "comparable_opposite":
                status = "candidate"
            result = knowledge._save_disagreement(conn, finding["title"], status, reason,
                                                  references, conditions=finding["conditions"])
            records.append({key: result[key] for key in ("disagreement_id", "effective_status", "changed")})
        _mark_complete(conn, source_id, digest)
        return {"completed": True, "already_completed": False, "records": records}
