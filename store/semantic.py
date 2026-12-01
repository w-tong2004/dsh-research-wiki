"""Compatibility entry points for the one local search index."""
from . import search_v1


def build_index(db, *, batch_size=32, encoder=None):
    return search_v1.build_index(db, batch_size=batch_size, encoder=encoder)


def build_hybrid_index(db, batch_size=32, encoder=None):
    return build_index(db, batch_size=batch_size, encoder=encoder)


def search(db, query, limit=12, *, encoder=None, graph_rank=None, rerank=None, source_id=None, weights=None):
    return search_v1.search(db, query, limit, encoder=encoder, source_id=source_id, rerank=rerank)


def discover(db, query, limit=12, *, build=False, batch_size=32, encoder=None):
    """The compatibility read never builds an index, including legacy callers passing build=True."""
    return search_v1.discover(db, query, limit, encoder=encoder)
