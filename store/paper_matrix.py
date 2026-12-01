"""Group papers by readable topics and link comparison labels to stored text."""

from collections import Counter, defaultdict
import re
import unicodedata

from . import library, revisions
from .cancellation import check_cancelled


def _labels(definitions, *, ascii_token=False):
    result = {}
    for identifier, label, pattern in definitions:
        if ascii_token:
            pattern = rf"(?<![A-Za-z0-9_])(?:{pattern})(?![A-Za-z0-9_])"
        result[identifier] = label, re.compile(pattern, re.I)
    return result


_THEMES = _labels((
    ("graph-structure", "图结构与结构化记忆", r"knowledge graphs?|memory graphs?|experience graphs?|graph.structured memory|知识图谱|图结构|图记忆"),
    ("memory-representation", "记忆表示与组织", r"memory (?:representations?|architecture|hierarch(?:y|ies)|storage|organization)|episodic memory|semantic memory|记忆表示|记忆架构|情节记忆|语义记忆|层次记忆"),
    ("memory-update", "记忆更新与压缩", r"memory (?:updat(?:e|es|ing)|consolidation|compression|management|decay)|memory pruning|forgetting|记忆更新|记忆压缩|记忆管理|记忆巩固|记忆遗忘"),
    ("retrieval-use", "记忆检索与使用", r"memory (?:retrieval|recall)|retriev[a-z]*.{0,35}memor(?:y|ies)|retrieval.augmented|记忆检索|记忆召回|检索增强|检索后使用"),
    ("trajectory-reuse", "经验复用与技能学习", r"experience (?:reuse|retrieval|learning)|skill (?:reuse|library|learning)|trajectory (?:reuse|retrieval)|经验复用|经验检索|技能学习|技能库|轨迹检索"),
    ("evaluation", "长程评测与基准", r"\bbenchmark(?:ing|s)?\b|long.term (?:evaluation|assessment)|长程评测|评测基准|基准测试"),
    ("reliability", "记忆可靠性与错误恢复", r"false memor(?:y|ies)|memory (?:errors?|failures?|contamination)|error recovery|虚假记忆|记忆错误|记忆失效|错误恢复"),
    ("planning-tools", "规划与工具交互", r"planning|tool (?:use|learning|calling)|embodied agents?|任务规划|工具调用|工具使用|具身智能体"),
))
_THEME_NAMES = {identifier: label for identifier, (label, _) in _THEMES.items()}
_THEME_NAMES["unclassified"] = "待分类"

_BENCHMARKS = _labels((
    ("locomo", "LoCoMo", r"locomo"),
    ("longmemeval", "LongMemEval", r"long[ -]?mem[ -]?eval"),
    ("webarena", "WebArena", r"webarena"),
    ("visualwebarena", "VisualWebArena", r"visualwebarena"),
    ("appworld", "AppWorld", r"appworld"),
    ("scienceworld", "ScienceWorld", r"scienceworld"),
    ("alfworld", "ALFWorld", r"alfworld"),
    ("osworld", "OSWorld", r"osworld"),
    ("gaia", "GAIA", r"GAIA"),
    ("agentbench", "AgentBench", r"agentbench"),
    ("toolbench", "ToolBench", r"toolbench"),
    ("workarena", "WorkArena", r"workarena"),
    ("swe-bench", "SWE-bench", r"swe[\s\-–‐‑]?bench"),
    ("tau-bench", "τ-bench", r"(?:tau|τ)[\s\-–‐‑]?bench"),
), ascii_token=True)

_MECHANISMS = _labels((
    ("graph", "图结构", r"knowledge graphs?|memory graphs?|experience graphs?|graph.structured memory|知识图谱|图结构|图记忆"),
    ("vector-retrieval", "向量检索", r"vector (?:search|retrieval)|dense (?:search|retrieval)|embedding similarities|embedding similarity|向量检索|稠密检索|嵌入相似度"),
    ("keyword-retrieval", "关键词检索", r"keyword (?:search|retrieval)|sparse retrieval|\bBM25\b|关键词检索|稀疏检索"),
    ("reranking", "候选重排", r"\brerank(?:s|ed|ing|er)?\b|re.rank(?:s|ed|ing|er)?|重排"),
    ("summarization", "摘要与压缩", r"summari[sz](?:ation|e|es|ing)|memory compression|记忆压缩|摘要压缩|摘要生成"),
    ("memory-update", "记忆更新", r"memory (?:updat(?:e|es|ing)|consolidation|pruning)|记忆更新|记忆巩固|记忆裁剪"),
    ("trajectory-reuse", "轨迹与经验复用", r"experience (?:reuse|retrieval)|(?:trajectory|trajectories) (?:reuse|retrieval)|经验复用|经验检索|轨迹复用|轨迹检索"),
    ("skill-reuse", "技能复用", r"skill (?:reuse|retrieval|library)|技能复用|技能检索|技能库"),
    ("reflection", "反思与纠错", r"\bself.reflection\b|error correction|self.correction|自我反思|自我纠错|错误纠正"),
))

_CONDITIONS = _labels((
    ("zero-shot", "零样本", r"\bzero[\s\-–‐‑]?shot\b|零样本"),
    ("few-shot", "少样本", r"\bfew[\s\-–‐‑]?shot\b|少样本"),
    ("fixed-budget", "固定预算", r"(?:fixed|matched|same|equal) (?:token |inference |compute )?budget|固定(?:令牌|推理|计算)?预算|相同预算"),
    ("ablation", "消融实验", r"\bablation(?:s)?\b|消融实验"),
    ("same-model", "相同模型", r"same (?:backbone|base model|model)|相同(?:基座)?模型|同一(?:基座)?模型"),
    ("held-out", "留出测试", r"\bheld[\s\-–‐‑]?out\b|留出(?:测试|数据)"),
))


def _grounded_entries(conn):
    """Only select excerpts that still match the displayed paper revision."""
    published = revisions.publication_table(conn, with_content=True)
    annotations = library._entry_annotations(conn)
    return conn.execute(f"""
        SELECT * FROM (
            SELECT p.source_id, p.title, p.digest, e.problem, e.method, e.ordinal,
                   e.evidence AS quote, e.evidence_start AS start, {annotations}
            FROM entries e JOIN {published} p USING(source_id)
            WHERE p.kind = 'paper' AND e.evidence_start >= 0 AND length(e.evidence) > 0
                AND substr(p.content, e.evidence_start + 1, length(e.evidence)) = e.evidence
        ) WHERE review_status NOT IN ('contradicted', 'insufficient')
        ORDER BY source_id, review_status = 'supported' DESC, ordinal
    """)


def _theme_hits(row, signals):
    text = f"{row['problem']} {row['method']}"
    signals.update(identifier for identifier, (_, pattern) in _THEMES.items() if pattern.search(text))


def _classified(papers, signals):
    groups = {}
    for identifier, paper in papers.items():
        scores = signals.get(identifier, {})
        chosen, best = "unclassified", 0
        for theme, (_, pattern) in _THEMES.items():
            score = 10 * bool(pattern.search(paper["title"])) + min(8, scores.get(theme, 0))
            if score > best:
                chosen, best = theme, score
        groups[identifier] = chosen, _THEME_NAMES[chosen]
    return groups


def classify_papers(conn, papers):
    """Read the shared, deterministic topic labels for a paper catalog."""
    signals = defaultdict(Counter)
    if papers:
        for row in _grounded_entries(conn):
            check_cancelled()
            _theme_hits(row, signals[row["source_id"]])
    return _classified(papers, signals)


def _record_tags(tags, definitions, row, *, basis):
    quote = row["quote"]
    for identifier, (label, pattern) in definitions.items():
        if identifier in tags or not (match := pattern.search(quote)):
            continue
        # Return the exact stored text around a match even when the whole excerpt is large.
        left = max(0, match.start() - 190)
        right = min(len(quote), match.end() + 210)
        anchor = {
            "source_id": row["source_id"], "digest": row["digest"], "title": row["title"],
            "evidence": quote[left:right], "evidence_start": row["start"] + left,
            "evidence_end": row["start"] + right, "evidence_page": row["page"] if left == 0 else None,
            "kind": "entry" if basis == "evidence" else "bibliography",
        }
        tags[identifier] = {"id": identifier, "label": label, "basis": basis, "evidence": [anchor]}


def _facets(counts, names, selected):
    return [
        {"id": identifier, "label": label, "count": counts[identifier]}
        for identifier, label in names.items() if counts[identifier] or selected == identifier
    ]


def _search_key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def matrix(db, query="", theme=None, benchmark=None, project_id=None, limit=24, offset=0, condition=None):
    """Describe reported evidence, not the comparability of experimental setups."""
    from .paper_relations import _comparisons, citation_data, paper_catalog, project_memberships

    term = _search_key(library._text(query, "query", allow_empty=True))
    for value, field, choices in ((theme, "theme", _THEME_NAMES), (benchmark, "benchmark", _BENCHMARKS),
                                  (condition, "condition", _CONDITIONS)):
        if value is not None and library._text(value, field) not in choices:
            raise ValueError(f"Unknown {field}")
    if project_id is not None:
        project_id = library._text(project_id, "project_id")
    limit = library._integer(limit, "limit", 1, 100)
    offset = library._integer(offset, "offset", 0, 2**63 - 1)

    signals = defaultdict(Counter)
    benchmarks, mechanisms, conditions = (defaultdict(dict) for _ in range(3))
    paired_tags = {}
    cited_by = defaultdict(set)
    disagreements = Counter()
    with library._connection(db) as conn:
        papers = paper_catalog(conn) if conn is not None else {}
        memberships = project_memberships(conn, papers) if papers else {}
        for row in _grounded_entries(conn) if papers else ():
            check_cancelled()
            identifier = row["source_id"]
            _theme_hits(row, signals[identifier])
            anchor = {**dict(row), "page": row["evidence_page"] if row["evidence_page_verified"] else None}
            _record_tags(benchmarks[identifier], _BENCHMARKS, anchor, basis="evidence")
            _record_tags(mechanisms[identifier], _MECHANISMS, anchor, basis="evidence")
            _record_tags(conditions[identifier], _CONDITIONS, anchor, basis="evidence")
            if benchmark and condition and identifier not in paired_tags:
                match_benchmark, match_condition = {}, {}
                _record_tags(match_benchmark, {benchmark: _BENCHMARKS[benchmark]}, anchor, basis="evidence")
                _record_tags(match_condition, {condition: _CONDITIONS[condition]}, anchor, basis="evidence")
                if match_benchmark and match_condition:
                    paired_tags[identifier] = match_benchmark[benchmark], match_condition[condition]
        for edge in citation_data(conn, papers) if papers else ():
            check_cancelled()
            cited_by[edge["target_id"]].add(edge["source_id"])
            if edge.get("quote"):
                _record_tags(benchmarks[edge["source_id"]], _BENCHMARKS, edge, basis="bibliography")
        for participants, _, record in _comparisons(conn, papers) if papers else ():
            if record["effective_status"] != "needs_review":
                disagreements.update(participants)

    groups = _classified(papers, signals)
    theme_counts, benchmark_counts, condition_counts = Counter(), Counter(), Counter()
    rows = []
    for identifier, paper in papers.items():
        check_cancelled()
        projects = sorted(memberships.get(identifier, ()))
        if project_id is not None and project_id not in projects:
            continue
        theme_id, theme_label = groups[identifier]
        benchmark_tags = benchmarks[identifier]
        mechanism_tags = mechanisms[identifier]
        condition_tags = conditions[identifier]
        tag_labels = [tag["label"] for category in (benchmark_tags, mechanism_tags, condition_tags)
                      for tag in category.values()]
        if term and not any(term in _search_key(text) for text in (paper["title"], theme_label, *tag_labels)):
            continue
        grounded_benchmarks = {key for key, tag in benchmark_tags.items() if tag["basis"] == "evidence"}
        theme_counts[theme_id] += 1
        benchmark_counts.update(grounded_benchmarks)
        condition_counts.update(condition_tags.keys())
        if (theme is not None and theme_id != theme or benchmark is not None and benchmark not in grounded_benchmarks
                or condition is not None and condition not in condition_tags):
            continue
        if benchmark and condition:
            if identifier not in paired_tags:
                continue
            benchmark_tags[benchmark], condition_tags[condition] = paired_tags[identifier]
        rows.append({**paper, "theme": theme_id, "theme_label": theme_label,
                     "benchmarks": list(benchmark_tags.values()), "mechanisms": list(mechanism_tags.values()),
                     "conditions": list(condition_tags.values()), "cited_by_count": len(cited_by[identifier]),
                     "disagreement_count": disagreements[identifier], "project_ids": projects})
    theme_order = {theme_id: position for position, theme_id in enumerate(_THEME_NAMES)}
    rows.sort(key=lambda row: (theme_order[row["theme"]], -row["cited_by_count"], _search_key(row["title"]), row["source_id"]))
    total = len(rows)
    return {
        "rows": rows[offset:offset + limit], "total": total, "offset": offset, "limit": limit,
        "next_offset": offset + limit if offset + limit < total else None,
        "themes": _facets(theme_counts, _THEME_NAMES, theme),
        "benchmarks": _facets(benchmark_counts, {key: value[0] for key, value in _BENCHMARKS.items()}, benchmark),
        "conditions": _facets(condition_counts, {key: value[0] for key, value in _CONDITIONS.items()}, condition),
    }
