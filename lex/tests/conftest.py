"""Regole comuni ai test di lex/tests."""
import pytest


@pytest.fixture(autouse=True)
def _ricerca_ufficiale_spenta(monkeypatch):
    """Nei test Lex non interroga i siti ufficiali (lex/ricerca_ufficiale)."""
    monkeypatch.setenv("LEX_RICERCA_UFFICIALE", "0")
