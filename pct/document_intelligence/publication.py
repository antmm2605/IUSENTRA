"""Fence di pubblicazione per l'estrazione; nessun lock durante la lettura dei byte."""
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

_GUARD = ContextVar("document_ai_publication_guard", default=None)


@contextmanager
def reading_publication(guard):
    token = _GUARD.set(guard)
    try:
        yield
    finally:
        _GUARD.reset(token)


def publication():
    factory = _GUARD.get()
    return factory() if factory else nullcontext()


def extraction_complete(extraction):
    warnings = " ".join(str(item) for item in getattr(extraction, "warnings", [])).casefold()
    return bool(str(getattr(extraction, "text", "") or "").strip()) and not any(
        term in warnings for term in ("truncat", "troncat", "partial", "parzial", "incomplet"))


def system_failure(exc):
    import sqlite3
    from pct.registro_letture import RegistroLettureError
    return (isinstance(exc, (sqlite3.Error, RegistroLettureError, MemoryError))
            or type(exc).__module__.split(".", 1)[0] in {"psycopg", "psycopg2", "sqlalchemy"})
