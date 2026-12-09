"""Scadenze dei prossimi N giorni: solo termini aperti nel periodo chiesto.

Difetto del collaudo in chat del 07/12 (F17): «Quali scadenze ho nei prossimi
15 giorni?» elencava termini di ottobre già passati, perché l'elenco non era
filtrato per periodo.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from lex.operational_knowledge.intervallo_scadenze import intervallo_dalla_domanda
from lex.operational_knowledge.models import OperationalRoute

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_lex_operational_knowledge as base  # noqa: E402

OGGI = date(2026, 12, 9)  # mercoledì


@pytest.mark.parametrize(
    "domanda,inizio,fine",
    [
        ("Quali scadenze ho nei prossimi 15 giorni?", date(2026, 12, 9), date(2026, 12, 24)),
        ("scadenze dei prossimi quindici giorni", date(2026, 12, 9), date(2026, 12, 24)),
        ("termini nelle prossime 2 settimane", date(2026, 12, 9), date(2026, 12, 23)),
        ("Quali scadenze ho questa settimana?", date(2026, 12, 9), date(2026, 12, 13)),
        ("Scadenze della prossima settimana", date(2026, 12, 14), date(2026, 12, 20)),
        ("Che scadenze ho oggi?", date(2026, 12, 9), date(2026, 12, 9)),
        ("e domani?", date(2026, 12, 10), date(2026, 12, 10)),
        ("Scadenze entro il 22/12/2026", date(2026, 12, 9), date(2026, 12, 22)),
        ("Termini di questo mese", date(2026, 12, 9), date(2026, 12, 31)),
        ("Scadenze del prossimo mese", date(2027, 1, 1), date(2027, 1, 31)),
        ("Scadenze dal 10/12/2026 al 20/12/2026", date(2026, 12, 10), date(2026, 12, 20)),
        ("Quali scadenze ho?", date(2026, 12, 9), date(2026, 12, 23)),
    ],
)
def test_intervallo_ricavato_dalla_domanda(domanda, inizio, fine):
    intervallo = intervallo_dalla_domanda(domanda, today=OGGI)
    assert (intervallo.inizio, intervallo.fine) == (inizio, fine)
    assert not intervallo.scadute


def test_intervallo_futuro_non_comincia_mai_prima_di_oggi():
    intervallo = intervallo_dalla_domanda("Scadenze dal 01/10/2026 al 20/12/2026", today=OGGI)
    assert intervallo.inizio == OGGI


def test_termini_scaduti_solo_se_chiesti():
    intervallo = intervallo_dalla_domanda("Quali termini sono già scaduti?", today=OGGI)
    assert intervallo.scadute and intervallo.fine == date(2026, 12, 8)


def _scadenza(idx, giorno, stato="APERTO"):
    return SimpleNamespace(id=f"s{idx}", titolo=f"Termine {idx}", data_scadenza=giorno, note="", stato=stato)


class _Scadenziario:
    def __init__(self, rows):
        self.rows = rows

    def tutte(self, solo_aperte=True, **_kw):
        return sorted(
            [r for r in self.rows if not solo_aperte or r.stato == "APERTO"],
            key=lambda r: r.data_scadenza,
        )


def test_prossimi_15_giorni_elenca_solo_termini_aperti_del_periodo(monkeypatch):
    monkeypatch.setenv("IUSENTRA_LEX_REFERENCE_DATE", "2026-12-09")
    passati = [_scadenza(i, f"2026-10-{i:02d}") for i in range(1, 8)]
    nel_periodo = [_scadenza(100 + i, f"2026-12-{9 + i:02d}") for i in range(0, 15)]
    chiuso = [_scadenza(900, "2026-12-12", stato="COMPLETATO")]
    oltre = [_scadenza(901, "2027-01-15")]
    repositories = base._base_repositories()
    repositories["scadenziario"] = _Scadenziario(passati + nel_periodo + chiuso + oltre)
    service, user = base._service(repositories=repositories)
    monkeypatch.setattr(
        service.router, "route",
        lambda *a, **kw: OperationalRoute("deadlines_overview", "deadlines_overview", ("agenda", "scadenziario")),
    )

    answer = service.answer(question="Quali scadenze ho nei prossimi 15 giorni?", user=user, studio=SimpleNamespace(slug="tenant-a"))

    testo = answer.answer
    assert "Periodo: prossimi 15 giorni, dal 09/12/2026 al 24/12/2026." in testo
    assert "Scadenze consultabili: 15" in testo
    assert "ottobre" not in testo
    assert "Termine 900" not in testo and "Termine 901" not in testo
    for riga in nel_periodo:
        assert f"{riga.titolo} (" in testo


@pytest.mark.parametrize(
    "domanda",
    [
        "Quali scadenze ho nei prossimi 15 giorni?",
        "Che scadenze ho oggi?",
        "Quali termini scadono nei prossimi 10 giorni?",
        "Termini in scadenza questa settimana",
        "Cosa scade domani?",
    ],
)
def test_domande_sullo_scadenziario_restano_ai_dati_dello_studio(domanda):
    from lex.operational_knowledge.query_router import OperationalQueryRouter

    route = OperationalQueryRouter().route(domanda, metadata={})
    assert route is not None and route.intent in {"deadlines_overview", "calendar_query_page"}


def test_consultazione_per_periodo_dello_scadenziario_solo_aperti_da_oggi():
    from lex.operational_knowledge.query_selection import resolve_query_selection

    selection = resolve_query_selection("Quali scadenze ho questa settimana?", today=OGGI)
    assert selection.states == ("APERTO",)
    assert selection.dates.ranges == ((OGGI, date(2026, 12, 13)),)
    annullate = resolve_query_selection("Scadenze annullate questa settimana", today=OGGI)
    assert annullate.states == ("ANNULLATO",)
