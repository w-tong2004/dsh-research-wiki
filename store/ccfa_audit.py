"""Offline citation and arithmetic checks. Exact wording and human review are separate verdicts."""

from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation, localcontext
import csv
import io
import json
import re
import unicodedata

from . import evidence, grounding


_CITE = re.compile(
    r"\\(?:[Cc]ite(?:t|p|alt|alp|author|year)?|auto[cC]ite|parencite|textcite)\*?(?:\s*\[[^\]]*\]){0,2}\s*\{([^}]+)\}"
)
_BLANK = re.compile(r"\\emptycell\b|\b(?:TBD|TODO|XX)\b|(?<=\|)\s*—\s*(?=\|)")
_TITLE = re.compile(r"\btitle\s*=\s*([{\"])", re.I)


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold().replace("_", " ")))


def _wording(text):
    # Preserve signs, decimal points, units, inequalities and case-sensitive labels.
    return " ".join(unicodedata.normalize("NFC", text).split()).strip(" \t.,，。")


_DECIMAL = r"[+-]?\d+(?:\.\d+)?"
_DELTA = re.compile(
    rf"(?:from|从)\s*({_DECIMAL})\s*(%|％)?\s*(?:to|到|至)\s*({_DECIMAL})\s*(%|％)?"
    rf"[\s,，(（]*(?:(?:an?|for|relative|absolute|of)\s+)*"
    rf"(increase|gain|improvement|decrease|reduction|drop|提升|提高|下降|降低)"
    rf"(?:\s+(?:of|by))?\s*({_DECIMAL})\s*(percentage\s+points?|percent\b|%|％|个百分点|pts?\b)",
    re.I,
)


def _reported_deltas(text):
    for match in _DELTA.finditer(text):
        before, before_unit, after, after_unit, sign, reported, unit = match.groups()
        if bool(before_unit) != bool(after_unit):
            continue
        pp = "point" in unit.lower() or unit.lower().startswith("pt") or "百分点" in unit
        if pp and not after_unit:
            continue
        yield {
            "baseline": before,
            "value": after,
            "reported": reported,
            "mode": "percentage_points" if pp else "relative_percent",
            "direction": "lower"
            if sign.lower() in ("decrease", "reduction", "drop", "下降", "降低")
            else "higher",
            "line": text.count("\n", 0, match.start()) + 1,
        }


def _titles(bib):
    # Locate complete title fields, including capitalization braces used by BibTeX.
    entries = list(re.finditer(r"(?im)^\s*@\w+\s*[{(]\s*([^,\s]+)\s*,", bib))
    result = {}
    for i, entry in enumerate(entries):
        body = bib[entry.end() : entries[i + 1].start() if i + 1 < len(entries) else len(bib)]
        start = _TITLE.search(body)
        title = ""
        if start:
            delim, depth = start[1], 1
            for pos in range(start.end(), len(body)):
                ch = body[pos]
                if delim == '"' and ch == '"' and body[pos - 1] != "\\":
                    break
                if delim == "{":
                    depth += (ch == "{") - (ch == "}")
                    if depth == 0:
                        break
                if ch not in "{}":
                    title += ch
        result[entry[1]] = title.strip()
    return result


def _calculation(item):
    mode = item.get("mode")
    direction = item.get("direction", "higher")
    if mode not in ("difference", "percentage_points", "relative_percent") or direction not in (
        "higher",
        "lower",
    ):
        raise ValueError(
            "Use difference, percentage_points or relative_percent and direction higher or lower"
        )
    try:
        baseline, value, reported = (Decimal(str(item[k])) for k in ("baseline", "value", "reported"))
        if not all(v.is_finite() and abs(v.adjusted()) < 256 for v in (baseline, value, reported)):
            raise ValueError("Calculation values must be finite")
        delta = (value - baseline) * (1 if direction == "higher" else -1)
        if mode == "relative_percent":
            if baseline == 0:
                return {"status": "undefined", "reason": "zero baseline"}
            delta = delta / abs(baseline) * 100
        if mode == "percentage_points":
            scale = item.get("scale", "percent")
            if scale not in ("fraction", "percent"):
                raise ValueError("percentage_points scale must be fraction or percent")
            if scale == "fraction":
                delta *= 100
        with localcontext() as ctx:
            ctx.prec = 1024
            rounded = delta.quantize(Decimal(1).scaleb(reported.as_tuple().exponent))
        return {
            "status": "matched" if rounded == reported else "numeric_mismatch",
            "expected": str(delta),
            "reported": str(reported),
            "mode": mode,
            "direction": direction,
        }
    except (KeyError, InvalidOperation) as exc:
        raise ValueError("Calculations require decimal baseline, value and reported") from exc


def run(conn, args, db=None):
    text = args.get("text", "")
    if not isinstance(text, str) or len(text) > 2_000_000:
        raise ValueError("text must be manuscript text up to 2M characters")
    mapping, bib = args.get("citations", {}), args.get("bibtex", "")
    if not isinstance(mapping, dict) or not isinstance(bib, str):
        raise ValueError("citations must map BibTeX keys to source IDs and bibtex must be text")
    bibs = _titles(bib)
    titles = {}
    papers = {}
    if conn:
        for r in conn.execute("SELECT source_id,title,digest FROM sources WHERE kind='paper'"):
            titles.setdefault(normalize(r["title"]), []).append(r["source_id"])
            papers[r["source_id"]] = r
    findings = []
    citation_cache = {}
    search_cache = {}
    breaks = list(re.finditer(r"\n[ \t\r]*\n|[。！？!?]|\.(?=\s|$)", text))
    starts = [m.start() for m in breaks]
    ends = [m.end() for m in breaks]
    for citation in _CITE.finditer(text):
        line = text.count("\n", 0, citation.start()) + 1
        before = bisect_right(ends, citation.start())
        after = bisect_left(starts, citation.end())
        left = ends[before - 1] if before else 0
        right = starts[after] if after < len(starts) else len(text)
        snippet_start = max(left, citation.start() - 1000)
        snippet_end = min(right, citation.end() + 1000)
        whole_claim = (snippet_start, snippet_end) == (left, right)
        context = text[snippet_start:snippet_end]
        sentence = _CITE.sub("", context).strip(" \t.,，。")
        for key in (s.strip() for s in citation[1].split(",")):
            candidates = titles.get(normalize(bibs.get(key, "")), [])
            sid = mapping.get(key) or (candidates[0] if len(candidates) == 1 else key)
            finding = {"key": key, "line": line, "claim": sentence, "source_id": sid}
            source = papers.get(sid)
            if bib and key not in bibs:
                finding["status"] = "missing_bibtex_key"
            elif not source:
                finding["status"] = "ambiguous_source" if len(candidates) > 1 else "unmapped_source"
            elif bibs.get(key) and normalize(bibs[key]) != normalize(source["title"]):
                finding["status"] = "metadata_mismatch"
            else:
                if sid not in citation_cache:
                    from . import library

                    published = library._published_sources(conn)
                    citation_cache[sid] = [
                        dict(r)
                        for r in conn.execute(
                            f"""SELECT e.* FROM entries e JOIN {published} s USING(source_id)
                         JOIN sources current ON current.source_id=e.source_id AND current.digest=s.digest
                         WHERE e.source_id=? AND s.digest=? AND length(e.evidence)>0
                         AND substr(current.content,e.evidence_start+1,length(e.evidence))=e.evidence""",
                            (sid, source["digest"]),
                        )
                    ]
                entries = citation_cache[sid]
                words = set(normalize(sentence).split())
                scored = sorted(
                    entries,
                    key=lambda r: len(words & set(normalize(r["claim"] + " " + r["evidence"]).split())),
                    reverse=True,
                )
                chosen = scored[0] if scored else None
                exact = _wording(sentence)
                for entry in scored:
                    if exact and exact in {_wording(entry["claim"]), _wording(entry["evidence"])}:
                        chosen = entry
                        break
                finding["status"] = "needs_review"
                if chosen:
                    finding["reference"] = {
                        "source_id": sid,
                        "digest": source["digest"],
                        "ordinal": chosen["ordinal"],
                        "quote": chosen["evidence"],
                        "page": chosen.get("evidence_page"),
                    }
                    if chosen.get("review_status") in ("contradicted", "insufficient"):
                        finding["status"] = "negative_review"
                    elif exact and (
                        (
                            exact == _wording(chosen["evidence"])
                            and grounding.whole_statement(
                                conn,
                                sid,
                                chosen["evidence_start"],
                                chosen["evidence_start"] + len(chosen["evidence"]),
                            )
                        )
                        or (
                            exact == _wording(chosen["claim"])
                            and chosen.get("review_status") == "supported"
                        )
                    ):
                        finding["status"] = "supported"
                    else:
                        finding["numeric_warnings"] = evidence.check_review(sentence, chosen["evidence"])
                if db and finding["status"] == "needs_review" and sentence:
                    from . import hybrid_search

                    cache_key = (sid, sentence)
                    if cache_key not in search_cache and len(search_cache) < 24:
                        if (
                            library._has_table(conn, "bge_chunks")
                            and conn.execute(
                                "SELECT 1 FROM bge_chunks WHERE source_id=? AND digest=? LIMIT 1",
                                (sid, source["digest"]),
                            ).fetchone()
                        ):
                            search = hybrid_search.search(
                                db, sentence[:2000], limit=3, source_id=sid, graph_rank={"entries": []}
                            )
                            search_cache[cache_key] = [
                                {
                                    "source_id": sid,
                                    "digest": h["digest"],
                                    "start": h["evidence_start"],
                                    "end": h["evidence_end"],
                                    "quote": h["evidence_quote"],
                                    "page": h["evidence_page"],
                                }
                                for h in search["hits"]
                                if h.get("evidence_quote") and h["digest"] == source["digest"]
                            ]
                        else:
                            source_text = conn.execute(
                                "SELECT content FROM sources WHERE source_id=?", (sid,)
                            ).fetchone()[0]
                            start = source_text.find(sentence)
                            search_cache[cache_key] = (
                                []
                                if start < 0
                                else [
                                    {
                                        "source_id": sid,
                                        "digest": source["digest"],
                                        "start": start,
                                        "end": start + len(sentence),
                                        "quote": sentence,
                                    }
                                ]
                            )
                    candidates = search_cache.get(cache_key, [])
                    finding["candidate_passages"] = candidates
                    for passage in candidates:
                        if _wording(sentence) == _wording(passage["quote"]) and grounding.whole_statement(
                            conn, sid, passage["start"], passage["end"]
                        ):
                            finding.update(status="supported", reference=passage)
                            break
            if not whole_claim and finding["status"] == "supported":
                finding["status"] = "needs_review"
            findings.append(finding)
    nums = args.get("calculations", [])
    records = args.get("results")
    if isinstance(records, str):
        if records.lstrip().startswith("["):
            records = json.loads(records)
        else:
            records = list(csv.DictReader(io.StringIO(records)))
    if records is not None:
        if not isinstance(records, list) or not isinstance(nums, list):
            raise ValueError("results must be JSON records or CSV with baseline,value,reported,mode")
        nums = [*nums, *records]
    if not isinstance(nums, list) or len(nums) > 1000:
        raise ValueError("Provide at most 1000 calculations")
    return {
        "citations": findings,
        "calculations": [_calculation(v) for v in nums],
        "manuscript_deltas": [
            {"line": item["line"], **_calculation(item)} for item in _reported_deltas(text)
        ],
        "placeholders": [
            {"line": text.count("\n", 0, m.start()) + 1, "token": m[0].strip()}
            for m in _BLANK.finditer(text)
        ],
    }
