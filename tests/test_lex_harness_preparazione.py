"""La prima domanda a voce dopo un riavvio non deve caricare vocabolario, argomenti e pesi (telefonata del 27/12/2026)."""
import socket

from lex.harness import decisione, normalizzazione, preparazione, voce_istituto
from web.services import riscaldamento_avvio


def _in_memoria():
    return [f.cache_info().currsize for f in (normalizzazione.lessico, voce_istituto._nomi, voce_istituto._reati, decisione._modello,
                                               decisione._storie, decisione._testi, decisione.casi)]


def test_apre_gli_archivi_senza_interrogare_modelli(monkeypatch):
    for f in (normalizzazione.lessico, voce_istituto._nomi, voce_istituto._reati, decisione._modello, decisione._storie, decisione._testi, decisione.casi):
        f.cache_clear()

    def niente_rete(*_a, **_k):
        raise AssertionError("la preparazione non chiama la rete")

    monkeypatch.setattr(socket.socket, "connect", niente_rete)
    tempi = preparazione.prepara()
    assert set(tempi) == {nome for nome, _ in preparazione.PASSI}
    assert all(_in_memoria())


def test_un_archivio_mancante_non_ferma_gli_altri(monkeypatch):
    fatti = []

    def guasto():
        raise OSError("file assente")

    monkeypatch.setattr(preparazione, "PASSI", (("a", guasto), ("b", lambda: fatti.append("b"))))
    assert list(preparazione.prepara()) == ["b"] and fatti == ["b"]


def test_fa_parte_del_riscaldamento_all_avvio(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    chiamate = []
    monkeypatch.setattr(preparazione, "prepara", lambda: chiamate.append(1))
    app = SimpleNamespace(config={}, app_context=nullcontext, test_request_context=lambda _p: nullcontext())
    esito = riscaldamento_avvio.riscalda(app, passi_studio=[], pausa=0)
    assert chiamate == [1] and "parlato" in esito["tempi"]
