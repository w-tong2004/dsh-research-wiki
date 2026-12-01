"""Legacy bounded indexing function backed by the v1 search sidecar."""
from . import search_index


def build(db, batch_size=32, encoder=None):
    return search_index.build_index(db, batch_size=batch_size, encoder=encoder)
