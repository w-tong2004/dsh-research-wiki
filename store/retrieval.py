"""Retrieval fusion configuration.

The hybrid pipeline gathers candidates from several channels and fuses them with
relative positional weights. These defaults are the single source of truth for
that ranking; every caller that needs different weights passes an override
mapping rather than editing constants inline.
"""

import math

CHANNELS = (
    "document",
    "dense_card",
    "dense_span",
    "learned_sparse",
    "graph",
    "keyword",
)

DEFAULT_WEIGHTS = {
    "document": 0.6,
    "dense_card": 1.0,
    "dense_span": 1.0,
    "learned_sparse": 0.9,
    "graph": 0.8,
    "keyword": 0.8,
}


def weights(overrides=None):
    """Return a validated channel→weight mapping for hybrid fusion.

    Weights are relative: a channel weighted 0 is still retrieved but does not
    contribute to the fused ranking. Unknown channels, booleans, non-numbers,
    non-finite and negative values are rejected so a configuration typo fails
    loudly instead of silently dropping or poisoning a retrieval branch.
    """
    if overrides is not None and not isinstance(overrides, dict):
        raise ValueError("weights must be a mapping of channel names to numbers")
    result = dict(DEFAULT_WEIGHTS)
    for name, value in (overrides or {}).items():
        if name not in result:
            raise ValueError(f"unknown retrieval channel: {name}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"weight for {name} must be a number")
        if not math.isfinite(value):
            raise ValueError(f"weight for {name} must be finite")
        if value < 0:
            raise ValueError(f"weight for {name} must be non-negative")
        result[name] = float(value)
    return result
