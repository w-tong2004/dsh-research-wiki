"""Resolve a named research source and retrieve passages using its actual text and outline."""

from bisect import bisect_right
from dataclasses import dataclass
import re

from . import library, pdf_ast, search_records
from .cancellation import check_cancelled


WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*")
STOP = set(
    "a an the of and on in for by via from to with using is what which this paper model models agent agents llm llms".split()
)
READING_NOTE = re.compile(
    r"笔记|讨论|我.{0,8}研究|我的.{0,5}课题|对我|与.{1,20}关系|my research|discussion note",
    re.I,
)


def _literal(label):
    return r"(?<![A-Za-z0-9])" + re.escape(label) + r"(?![A-Za-z0-9])"


def source_mentions(catalogue, query, scope):
    """Only hard-scope an explicit title, distinctive identifier or attested title acronym."""
    query = query.replace("’", "'")
    folded = query.casefold()
    tokens = {m.group().casefold() for m in WORD.finditer(query)}
    matches = {}
    for sid, src in catalogue.items():
        if src["kind"] != "paper":
            continue
        title = src["title"].replace("’", "'")
        head = re.split(r"\s*[:：|｜]\s*", title, maxsplit=1)[0].strip()
        for label in dict.fromkeys((title, head)):
            if len(label) >= 3 and re.search(_literal(label.casefold()), folded):
                if len(label.split()) > 1 or re.search(
                    r"[a-z][A-Z]|[0-9]|^[A-Z]{2,}$", label
                ):
                    matches.setdefault(label, set()).add(sid)
        words = WORD.findall(head)
        # e.g. a paper introduces the initials of its own title in its summary.
        acronym = "".join(
            w[0]
            for w in words
            if w.casefold()
            not in {
                "a",
                "an",
                "the",
                "of",
                "and",
                "for",
                "with",
                "in",
                "on",
                "to",
                "by",
            }
        ).upper()
        if (
            2 < len(acronym) <= 8
            and acronym.casefold() in tokens
            and re.search(
                r"(?<![A-Za-z0-9])" + re.escape(acronym) + r"(?![A-Za-z0-9])",
                title + " " + (src["summary"] or ""),
            )
        ):
            matches.setdefault(acronym, set()).add(sid)
        for word in WORD.findall(title):
            if (
                word.casefold() in tokens
                and len(word) >= 3
                and word.casefold() not in STOP
                and (
                    re.search(r"[a-z][A-Z]|[A-Za-z][0-9]", word)
                    or word.isupper()
                    or re.match(re.escape(word) + r"\s*[:：]", title, re.I)
                )
            ):
                matches.setdefault(word, set()).add(sid)
    aliases = [s for s, ids in matches.items() if 0 < len(ids) <= 3]
    focus = set().union(*(matches[s] for s in aliases))
    if scope == "all" and READING_NOTE.search(query):
        for sid, src in catalogue.items():
            if src["kind"] in {"chat", "note"} and any(
                re.search(_literal(a), src["title"], re.I) for a in aliases
            ):
                focus.add(sid)
    question = query
    for alias in sorted(aliases, key=len, reverse=True):
        question = re.sub(_literal(alias), " ", question, flags=re.I)
    question = re.sub(r"[【】\[\]]", " ", question)
    return focus, " ".join(question.split()).strip(" ：:，,。的") or query


# Bilingual names of common paper-reading fields. Section titles and original sentences
# supply the evidence; these words only nominate passages for the local reranker.
FACETS = (
    (
        r"作者|谁发表|哪个大学|机构|发表在哪|发表于|哪个会[议场]|affiliation|authors?|venue|published where",
        r"university|institute|laboratory|department|school of|proceedings|conference|arxiv|@|作者|大学",
        "authors affiliations publication venue",
    ),
    (
        r"附录|补充材料|appendi[xc]|supplement",
        r"appendi[xc]|supplement|additional|details|^\s*(?-i:[A-Z])(?:\.|\s)|附录",
        "appendix supplementary materials additional experiments",
    ),
    (
        r"局限|不足|空白|缺陷|不能|limitations?|weakness",
        r"limitation|restricted|only applies|cannot|however|future work|局限|不足",
        "limitations assumptions scope and failure cases",
    ),
    (
        r"指标|度量|评测标准|metric|分别是什么|分别是什么意思",
        r"evaluation metrics?|success rate|defined as|measur|proportion|denot|指标|定义",
        "evaluation metrics definitions and measurements",
    ),
    (
        r"什么.{0,7}模型|哪些.{0,5}模型|用.{0,8}(?:llm|模型)|基础模型|骨干|backbone|which model|implementation",
        r"backbone|base (?:llm|model|agent)|we (?:use|employ|adopt)|gpt[- ]?\d|llama[- ]?\d|qwen[- ]?\d|implementation|setup|模型",
        "experimental setup base language model and implementation details",
    ),
    (
        r"差别|区别|对比|不同|相比|消融|对照|ablation|compar",
        r"compar|ablation|variant|baseline|unlike|whereas|versus|differ|对比|消融",
        "comparison variants experimental settings differences",
    ),
    (
        r"实验结果|实验结论|提高多少|提升多少|准确率|结果如何|results?|performance",
        r"result|performance|improv|accuracy|outperform|table|结果|提升",
        "main experimental results performance findings",
    ),
    (
        r"怎么做|如何实现|怎样实现|流程|机制|步骤|方法是|算法|how does|procedure|algorithm",
        r"method|algorithm|procedure|framework|consists of|we (?:propose|use)|流程|方法",
        "method procedure components and algorithm",
    ),
    (
        r"动机|为什么|为何|理由|挑战|问题是什么|背景|motivat|challenge|why ",
        r"introduction|motivat|challenge|because|limited|however|difficult|挑战|动机",
        "motivation challenges and reasons",
    ),
    (
        r"数据集|哪些任务|benchmark|dataset|训练数据",
        r"dataset|benchmark|environment|tasks?|evaluation setup|数据集",
        "datasets benchmark tasks and evaluation setup",
    ),
    (
        r"(?:测试|训练|推理|部署)(?:之?[前后]|时)|离线.{0,12}在线|before.{0,15}after|offline.{0,15}online",
        r"offline|online|at (?:test|inference|training) time|during (?:training|inference|deployment)|before deployment|离线|在线",
        "when the method is applied offline training online inference or at test time",
    ),
    (
        r"我.{0,8}研究|我的课题|我的判断|对我|与.{1,20}关系|讨论笔记",
        r"与.{1,20}(关系|相关)|我的判断|课题|研究方向|下一步|讨论",
        "研究课题的关联 讨论判断 适用条件",
    ),
)
FIELDS = [(re.compile(q, re.I), re.compile(s, re.I), en) for q, s, en in FACETS]
(
    AUTHOR,
    APPENDIX,
    LIMITATIONS,
    METRICS,
    MODEL,
    COMPARISON,
    RESULTS,
    METHOD,
    MOTIVATION,
    DATASETS,
    TIMING,
    RESEARCH_NOTE,
) = FIELDS
NUMS = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

_ORDINAL = r"(?:\d+(?:\.\d+)*|[一二三四五六七八九十]+)"
_ARABIC = r"\d+(?:\.\d+)*"
_REQUESTED_SECTIONS = re.compile(
    rf"第\s*{_ORDINAL}(?:\s*[章节]?\s*(?:和|与|及|、|，|,|至|到|[-–—~～])\s*第?\s*{_ORDINAL})*\s*[章节]"
    rf"|(?:\bsections?\b|\bchapters?\b|§§?)\s*{_ARABIC}(?:\s*(?:,\s*(?:and\s+)?|\band\b|\bthrough\b|\bto\b|[-–—])"
    rf"\s*(?:(?:sections?|chapters?)\s+)?{_ARABIC})*", re.I
)


def _number(value):
    if value in NUMS:
        return str(NUMS[value])
    if re.fullmatch(r"[一二三四五六七八九]?十[一二三四五六七八九]?", value):
        left, right = value.split("十")
        return str(NUMS.get(left, 1) * 10 + NUMS.get(right, 0))
    return value


def _requested_numbers(text):
    numbers = []
    for group in _REQUESTED_SECTIONS.finditer(text):
        clause = group[0]
        last, stop = None, 0
        for match in re.finditer(_ORDINAL, clause):
            value = _number(match[0])
            if last and re.search(r"至|到|[-–—~～]|\b(?:to|through)\b", clause[stop:match.start()], re.I):
                first, final = last.split("."), value.split(".")
                if first[:-1] != final[:-1] or not (first[-1].isdigit() and final[-1].isdigit()):
                    return ()  # A cross-level range needs the actual hierarchy; allow full-paper ranking.
                a, b = int(first[-1]), int(final[-1])
                if not 0 <= b-a <= 64:
                    return ()
                numbers.extend(".".join([*first[:-1], str(i)]) for i in range(a+1,b))
            numbers.append(value)
            last, stop = value, match.end()
    return tuple(dict.fromkeys(numbers))


def diagnostic_query(query):
    """Keep the causal question in a long request that also narrates prior experiments."""
    if len(query) < 100:
        return query
    stages = (
        (
            r"写入|存入|记录漏|记忆缺|未记录|没有记录",
            "memory storage and missing evidence",
        ),
        (r"检索|找回|未检出|没找对", "retrieval and evidence access"),
        (r"送达|送入|传递|放进提示", "delivery to the agent"),
        (
            r"用错|使用错误|未使用|没用上|误用",
            "evidence utilization and downstream failure",
        ),
    )
    clauses = re.split(r"[。！？!?\n]", query)
    for clause in clauses:
        stages_found = [hint for pattern, hint in stages if re.search(pattern, clause)]
        if len(stages_found) >= 3:
            return clause.strip(" *") + " | " + ", ".join(stages_found)
    return query


@dataclass
class ReadingQuestion:
    text: str
    fields: list
    sections: tuple
    table: str

    @property
    def section(self):
        return self.sections[0] if self.sections else ""

    @classmethod
    def parse(cls, text):
        table = re.search(
            r"(?:table|表)\s*[第#]?\s*(\d+|[一二三四五六七八九十])", text, re.I
        )
        return cls(
            text,
            [f for f in FIELDS if f[0].search(text)],
            _requested_numbers(text),
            str(NUMS.get(table[1], table[1])) if table else "",
        )

    def for_model(self):
        hints = "; ".join(f[2] for f in self.fields[:3])
        return self.text + (" | " + hints if hints else "")

    def directed(self):
        return (
            self.navigational()
            or any(f != METHOD for f in self.fields)
            or len(WORD.findall(self.text)) >= 2
        )

    def navigational(self):
        return bool(
            self.section
            or self.table
            or any(
                f in self.fields
                for f in (AUTHOR, APPENDIX, METRICS, MODEL, TIMING, RESEARCH_NOTE)
            )
        )


def _paragraphs(text, left, right):
    """Bounded contiguous source passages; preserve exact offsets and natural paragraph ends."""
    pos = left
    while pos < right:
        while pos < right and text[pos].isspace():
            pos += 1
        if pos >= right:
            break
        end = min(right, pos + 840)
        if end < right:
            for sep in ("\n\n", ". ", "。", "\n", " "):
                at = text.rfind(sep, pos + 240, end)
                if at >= 0:
                    end = at + len(sep)
                    break
        trimmed = end
        while trimmed > pos and text[trimmed - 1].isspace():
            trimmed -= 1
        yield pos, trimmed
        pos = end


_HEADING_NUMBER = re.compile(
    r"^(?:第\s*([一二三四五六七八九十\d.]+)\s*[章节]|"
    r"(?:(?:section|chapter)\s+|§\s*)?(\d+(?:\.\d+)*)(?=$|[\s.、:：)]))", re.I
)


def _section_bounds(body, outline, numbers):
    """Read section numbers from the original heading; the display title may omit them."""
    numbered = []
    for start, end, title in outline:
        line = body[start:start + 240].partition("\n")[0].strip(" \t\r#*")
        match = _HEADING_NUMBER.match(line) or _HEADING_NUMBER.match(title)
        if match:
            value = match[1] or match[2]
            numbered.append((start, end, _number(value)))
    ranges = []
    found = set()
    for start, end, value in numbered:
        matched = {n for n in numbers if value == n or value.startswith(n + ".")}
        if not matched:
            # Markdown nesting can disagree with the printed section number.
            if ranges and start < ranges[-1][1]:
                ranges[-1] = (ranges[-1][0], start)
            continue
        found.update(matched)
        if ranges and start <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(end, ranges[-1][1]))
        else:
            ranges.append((start, end))
    return ranges, found


def structural(main, catalogue, plan):
    candidates = []
    sections = {}
    found_numbers = set()
    identifiers = {
        t.casefold()
        for t in WORD.findall(plan.text)
        if len(t) > 1 and t.casefold() not in STOP
    }
    chinese = set(re.findall(r"(?=([\u3400-\u9fff]{2}))", plan.text))
    for sid, src in catalogue.items():
        check_cancelled()
        body = search_records.content_of(main, src)
        if not body or src["kind"] not in {"paper", "note", "chat"}:
            continue
        pages = library._ranges(main, sid, src["digest"]) or [(0, 0, len(body))]
        outline = list(main.execute(
            "SELECT start,end,title FROM source_sections WHERE source_id=? AND digest=? ORDER BY start",
            (sid, src["digest"]),
        )) if library._has_table(main, "source_sections") else []
        if plan.section and not outline:
            parsed, _ = pdf_ast.structure(body, [])
            outline = [(row[4], row[5], row[3]) for row in parsed]
        if plan.section:
            sections[sid], found = _section_bounds(body, outline, plan.sections)
            found_numbers.update(found)
            pages = [(page, max(left, start), min(right, end)) for page, left, right in pages
                     for start, end in sections[sid] if max(left, start) < min(right, end)]
        heads = {start:title for start, _, title in outline}
        starts = sorted(heads)
        for _, left, right in pages:
            bounds = [
                left,
                *starts[bisect_right(starts, left) : bisect_right(starts, right - 1)],
                right,
            ]
            for low, high in zip(bounds, bounds[1:]):
                hi = bisect_right(starts, low) - 1
                heading = heads[starts[hi]] if hi >= 0 else ""
                for start, end in _paragraphs(body, low, high):
                    if end - start < 20 and not plan.section:
                        continue
                    quote = body[start:end]
                    folded = quote.casefold()
                    score = sum(
                        2.5
                        for t in identifiers
                        if re.search(
                            r"(?<![\w-])" + re.escape(t) + r"(?![\w-])",
                            folded,
                            re.ASCII,
                        )
                    )
                    score += sum(0.45 for t in chinese if t in quote)
                    for _, pattern, _ in plan.fields:
                        score += (
                            2.2 * bool(pattern.search(heading))
                            + min(3, len(pattern.findall(quote))) * 0.75
                        )
                    if TIMING in plan.fields:
                        if "offline" in folded and (
                            "online" in folded
                            or "test" in folded
                            or "inference" in folded
                        ):
                            score += 4
                        if re.search("related work|prior work", heading, re.I):
                            score -= 4
                    if LIMITATIONS in plan.fields:
                        if re.search(
                            r"cannot (?:determine|assess|handle|capture)|our (?:approach|method|study) (?:assumes|is limited)|does not (?:hold|generaliz)|we (?:assume|restrict)|not applicable",
                            folded,
                        ):
                            score += 5
                        if re.search(
                            r"checklist|the authors should|question:|answer:|guidelines:",
                            folded,
                        ):
                            score -= 8
                    if METRICS in plan.fields and re.search(
                        r"denotes?|abbreviat|defined as|proportion of|mean (?:of|reward)|stands? for",
                        folded,
                    ):
                        score += 4
                    if RESEARCH_NOTE in plan.fields and re.search(
                        r"与.{1,16}(关系|相关)|研究方向|我的判断", heading
                    ):
                        score += 8
                    if plan.fields and plan.fields[0] == AUTHOR and start < 2400:
                        score += 6 / (1 + start / 850)
                    if plan.section:
                        score += 12
                    if plan.table and re.search(
                        r"(?:table|表)\s*" + re.escape(plan.table) + r"(?!\d)",
                        quote,
                        re.I,
                    ):
                        score += 6
                    if re.match(r"references|bibliography|参考文献", heading, re.I):
                        score -= 9
                    if score > 0:
                        rec = search_records.Record(
                            "passage", f"{start}:{end}", quote, start, end, quote
                        )
                        candidates.append((score, sid, rec))
    return sorted(candidates, key=lambda h: (-h[0], h[1], h[2].start)), sections, found_numbers


def overlap(a, b):
    if a.start is None or b.start is None:
        return False
    size = min(a.end - a.start, b.end - b.start)
    return (
        max(0, min(a.end, b.end) - max(a.start, b.start)) >= 0.68 * size
        if size
        else False
    )
