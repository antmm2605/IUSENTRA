"""Transazione breve delle ricevute PEC, condivisa solo da questa istanza e contesto."""
from contextlib import contextmanager
from contextvars import ContextVar

_ACTIVE = ContextVar("notification_presidio_transaction", default=None)


def bound_connection(repository):
    active = _ACTIVE.get()
    return active[1] if active and active[0] is repository else None


@contextmanager
def atomic(repository):
    current = bound_connection(repository)
    if current is not None:
        yield current
        return
    with repository.connection() as conn:
        if repository.backend_kind == "sqlite":
            conn.execute("BEGIN IMMEDIATE")
        token = _ACTIVE.set((repository, conn))
        try:
            yield conn
        finally:
            _ACTIVE.reset(token)
