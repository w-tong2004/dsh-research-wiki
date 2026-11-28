"""Cancellation is local to the thread processing a single worker request."""
from threading import local

_state = local()


def bind(probe):
    _state.probe = probe


def cancelled():
    probe = getattr(_state, "probe", None)
    return bool(probe and probe())


def check_cancelled():
    if cancelled():
        raise InterruptedError("Wiki operation cancelled")


def guard_connection(conn):
    conn.set_progress_handler(cancelled, 2000)
