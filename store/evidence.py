"""Conservative checks for quantitative claims; semantic review is separate."""

from decimal import Decimal
import re
import unicodedata


_VALUE = r"(?<![\d.])(?:\d+(?:\.\d+)?|\.\d+)"
_PERCENT = re.compile(rf"({_VALUE})\s*(?:%|percent(?:age)?\s+points?\b|percent\b|个百分点|百分點|個百分點)", re.I)
_NUMBER = re.compile(_VALUE)


def check_review(claim, quote):
    """Flag a percentage absent from the cited passage, including fraction notation.

    The presence of a number is deliberately not a positive entailment verdict.
    Report derived differences in the interpretation field with their inputs.
    """
    claim = unicodedata.normalize("NFKC", claim)
    quote = unicodedata.normalize("NFKC", quote)
    required = {Decimal(m.group(1)) for m in _PERCENT.finditer(claim)}
    if not required:
        return []
    observed = {Decimal(m.group()) for m in _NUMBER.finditer(quote)}
    missing = sorted(p for p in required if p not in observed and p / 100 not in observed)
    if not missing:
        return []
    values = ", ".join(f"{p:f}%" for p in missing)
    return [f"The quoted passage contains no value for {values}. Quote the reported value or put a derived calculation in interpretation."]
