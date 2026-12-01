"""Compatibility adapter used by local callers of the earlier hybrid API."""
from . import search_v1


def search(db, query, limit=12, *, encoder=None, graph_rank=None, rerank=None, paper_only=False,
           source_id=None, weights=None):
    return search_v1.search(db, query, limit, scope="paper" if paper_only else "all",
                            source_id=source_id, encoder=encoder, rerank=rerank)
