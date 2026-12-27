"""Riscaldamento in sfondo del worker web (collaudo del 19/12/2026: prima risposta di Lex oltre 60 secondi)."""
import threading
import time
from pathlib import Path

import pytest

from web.services import riscaldamento_avvio as r


class App:
    def __init__(self, **config):
        self.config = config


@pytest.fixture(autouse=True)
def _pulito(monkeypatch):
    monkeypatch.setattr(r, "_AVVIATO", False)
    monkeypatch.setattr(r, "MODULI", ("json",))
    monkeypatch.delenv("IUSENTRA_RISCALDAMENTO_AVVIO", raising=False)
    monkeypatch.delenv("IUSENTRA_RISCALDAMENTO_AVVIO_SECONDI", raising=False)


def test_non_parte_nello_scheduler_nei_test_o_se_spento(monkeypatch):
    assert r.riscalda_in_sfondo(App(PCT_SCHEDULER_WORKER=True)) is None
    assert r.riscalda_in_sfondo(App(SCHEDULER_ONLY=True)) is None
    assert r.riscalda_in_sfondo(App(TESTING=True)) is None
    for valore in ("0", "false", "no", "off"):
        monkeypatch.setenv("IUSENTRA_RISCALDAMENTO_AVVIO", valore)
        assert r.riscalda_in_sfondo(App()) is None
    assert r._AVVIATO is False


def test_parte_una_volta_per_processo_in_un_thread_demone_e_a_qualunque_ora(monkeypatch, tmp_path):
    chiamate = []
    monkeypatch.setattr(r, "riscalda", lambda app: chiamate.append(app))
    app = App()
    filo = r.riscalda_in_sfondo(app, blocco=str(tmp_path / "turno.lock"))
    assert filo is not None and filo.daemon and filo.name == "riscaldamento-avvio"
    filo.join(5)
    assert chiamate == [app]
    assert r.riscalda_in_sfondo(app, blocco=str(tmp_path / "turno.lock")) is None
    sorgente = Path(r.__file__).read_text(encoding="utf-8")
    for vietato in ("datetime.now", ".hour", "notte", "scheduler_registry"):   # nessuna condizione sull'orario
        assert vietato not in sorgente.split('"""', 2)[2]


def test_l_avvio_non_aspetta_il_riscaldamento_e_una_richiesta_non_lo_aspetta_tutto(monkeypatch, tmp_path):
    """Il thread parte e torna subito; durante un passo lungo il resto del processo lavora."""
    via, dentro = threading.Event(), threading.Event()

    def lungo(app):
        dentro.set()
        via.wait(10)

    monkeypatch.setattr(r, "riscalda", lungo)
    inizio = time.monotonic()
    filo = r.riscalda_in_sfondo(App(), blocco=str(tmp_path / "turno.lock"))
    assert time.monotonic() - inizio < 1.0 and dentro.wait(5) and filo.is_alive()
    # Una «richiesta» nello stesso processo non è bloccata: nessun blocco globale tenuto dal riscaldamento.
    assert r.stato()["stato"] in {"non_avviato", "in_corso", "completato", "interrotto"}
    via.set()
    filo.join(5)
    assert not filo.is_alive()


def test_un_passo_alla_volta_il_guasto_di_uno_non_ferma_gli_altri(monkeypatch):
    ordine = []

    def guasto():
        ordine.append("guasto")
        raise RuntimeError("archivio non disponibile")

    esito = r.riscalda(None, passi_studio=[("a", guasto), ("b", lambda: ordine.append("b"))], pausa=0)
    assert esito["stato"] == "completato" and "moduli" in esito["tempi"]   # senza applicazione: solo i moduli
    assert ordine == []


def test_tetto_di_tempo_ferma_i_passi_che_restano():
    istanti = iter([0.0, 0.0, 0.0, 0.5, 100.0, 100.0, 100.0, 100.0])
    esito = r.riscalda(None, secondi=10, orologio=lambda: next(istanti, 100.0), pausa=0)
    assert esito["stato"] == "completato"
    istanti = iter([0.0, 50.0, 50.0, 50.0])
    esito = r.riscalda(None, secondi=10, orologio=lambda: next(istanti, 50.0), pausa=0)
    assert esito["stato"] == "interrotto" and "moduli" not in esito["tempi"]


def test_passi_dello_studio_in_un_contesto_per_studio(monkeypatch):
    from contextlib import contextmanager, nullcontext

    visti = []

    class Flask(App):
        def app_context(self):
            return nullcontext()

        @contextmanager
        def test_request_context(self, percorso):
            visti.append(("apre", percorso))
            yield
            visti.append(("chiude", percorso))

    monkeypatch.setattr(r, "_studi", lambda app: [])
    ordine = []

    def guasto():
        ordine.append("a")
        raise RuntimeError("archivio non disponibile")

    esito = r.riscalda(Flask(), passi_studio=[("a", guasto), ("b", lambda: ordine.append("b"))], pausa=0)
    assert ordine == ["a", "b"] and esito["stato"] == "completato"
    assert "a:errore" in esito["tempi"] and "b" in esito["tempi"]
    assert visti == [("apre", "/__riscaldamento"), ("chiude", "/__riscaldamento")]


def test_gunicorn_avvia_il_riscaldamento_dopo_la_ricerca_unica():
    testo = Path("gunicorn.conf.py").read_text(encoding="utf-8")
    blocco = testo[testo.index("def post_worker_init"):testo.index("def pre_request")]
    assert "riscalda_avvio_in_sfondo(getattr(worker, \"wsgi\", None))" in blocco
    assert "IUSENTRA_RISCALDAMENTO_AVVIO=0" in blocco
    assert blocco.index("lex.ricerca_unica") < blocco.index("web.services.riscaldamento_avvio")


def test_passi_veri_con_l_applicazione_su_dati_temporanei(tmp_path):
    """I passi reali (moduli, intelligenza legale, archivi dello studio) girano fuori da una richiesta, senza errori."""
    from tests.test_web_bootstrap import _cfg_web, _write_studio_config
    from web.app import create_app

    _write_studio_config(tmp_path / "config" / "studio.json")
    app = create_app(_cfg_web(tmp_path))
    esito = r.riscalda(app, secondi=300, pausa=0)
    assert esito["stato"] == "completato", esito
    assert not [nome for nome in esito["tempi"] if nome.endswith(":errore")], esito
    assert {"moduli", "intelligenza_legale", "archivi_dello_studio", "totale"} <= set(esito["tempi"])
