"""Prepare model-generated candidates. Only exact substrings of the input can survive."""

import re

from . import library


_LAYOUT = re.compile(
    r"(?P<word_wrap>(?<=[A-Za-z])[-\u00ad][ \t]*\r?\n\s*(?=[A-Za-z])"
    r"|(?<=[\u3400-\u9fff])[ \t]*\r?\n\s*(?=[\u3400-\u9fff]))|\s+|."
)
_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})


def _fold(text, page_ranges=(), offset=0):
    # Mask only page markers whose location came from the PDF parser. A paper
    # or note can contain strings such as "[PDF 2]" as part of its real text.
    chars = list(text)
    for page in page_ranges:
        stop = page["start"] - offset
        prefix = f"[PDF {page['page']}]\n"
        start = stop - len(prefix)
        if 0 <= start < stop <= len(text) and text[start:stop] == prefix:
            chars[start:stop] = " " * len(prefix)
    folded, spans = [], []
    for match in _LAYOUT.finditer("".join(chars)):
        token = match.group()
        if match.lastgroup == "word_wrap":
            continue
        value = " " if token.isspace() else token.translate(_LIGATURES)
        folded.append(value)
        spans.extend([match.span()] * len(value))
    return "".join(folded), spans


def _locate(text, quote, folded, spans):
    start = text.find(quote)
    if start >= 0:
        if text.find(quote, start + 1) >= 0:
            raise ValueError("引文在本段出现多次，需要更长的引文。")
        return start, start + len(quote)
    needle = _fold(quote)[0].strip()
    start = folded.find(needle) if needle else -1
    match = None
    while start >= 0:
        end = start + len(needle)
        # A partial match inside 'ﬁ' must not turn into a quote of the whole glyph.
        if (start == 0 or spans[start] != spans[start - 1]) and (end == len(spans) or spans[end - 1] != spans[end]):
            if match is not None:
                raise ValueError("版式归一后有多处匹配，需要更长的引文。")
            match = (spans[start][0], spans[end - 1][1])
        start = folded.find(needle, start + 1)
    if match is None:
        raise ValueError("未在本段定位到连续原文。")
    return match


def prepare_candidates(passage, offset, page_ranges, entries):
    """Restore selected quotes to their source layout before the independent model audit."""
    folded, spans = _fold(passage, page_ranges, offset)
    checked, notes = [], []
    for index, candidate in enumerate(entries):
        try:
            if not isinstance(candidate, dict):
                raise ValueError("条目格式无效。")
            quote = library._text(candidate.get("evidence"), "evidence")
            start, end = _locate(passage, quote, folded, spans)
            # Offsets and PDF page numbers are trusted only when derived from source.
            restored = {**candidate, "evidence": passage[start:end], "evidence_start": start}
            restored.pop("evidence_page", None)
            entry, = library._anchored_entries([restored], passage, [])
            entry["evidence_start"] += offset
            del entry["evidence_page"]
            checked.append(entry)
        except (ValueError, TypeError) as exc:
            notes.append(f"第 {index + 1} 个候选已跳过：{exc}")
    return {"entries": checked, "notes": notes}
