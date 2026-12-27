"""L'ora del registro non è prova dell'ora assegnata al deposito."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from web.services import lex_colloquio_studio as studio


@pytest.fixture(autouse=True)
def _senza_fascicoli(monkeypatch):
    """Qui si provano orari e raggruppamenti: chi è il cliente si prova in test_lex_colloquio_udienza_cliente."""
    monkeypatch.setattr(studio.db, "allowed", lambda permesso: permesso != "fascicoli.leggi")


@pytest.mark.parametrize("hour,minute", [(9, 30), (0, 0)])
@pytest.mark.parametrize("question", [
    "quali sono i termini per note sostitutive",
    "qual è la prossima udienza",
])
def test_orario_agenda_non_diventa_orario_di_deposito(monkeypatch, hour, minute, question):
    now = datetime(2026, 12, 12, 11)
    written = SimpleNamespace(
        data_ora_dt=datetime(2026, 12, 12, hour, minute),
        procedimento="101/2026",
        tribunale="Ufficio fittizio",
        titolo="Deposito di note scritte in sostituzione dell’udienza",
        hearing_mode="note_scritte",
    )
    ordinary = SimpleNamespace(
        data_ora_dt=datetime(2026, 12, 13, 10),
        procedimento="102/2026",
        tribunale="Ufficio fittizio",
        titolo="Udienza ordinaria",
        hearing_mode="",
    )
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [written, ordinary])

    output, source, _ = studio.events("udienze", question, question, {}, now, 0, None, None)

    assert source == "Agenda"
    assert "12/12/2026" in output
    assert "Orario di deposito non verificato" in output
    assert f"{hour:02d}:{minute:02d}" not in output
    if "prossima" in question:
        assert "13/12/2026 alle 10:00" in output


def test_settimana_con_udienze_gia_trascorse_non_dice_solo_che_non_trova_nulla(monkeypatch):
    """Di sabato «quali udienze ho questa settimana?»: non ne restano, ma quelle di martedì si dicono."""
    now = datetime(2026, 12, 19, 11)
    scritta = SimpleNamespace(
        data_ora_dt=datetime(2026, 12, 15, 9, 30), procedimento="RG 805/2026", tribunale="Tribunale di Palmi",
        titolo="Deposito di note scritte in sostituzione dell’udienza", hearing_mode="note_scritte",
        id_cliente="", id_fascicolo="A",
    )
    ordinaria = SimpleNamespace(
        data_ora_dt=datetime(2026, 12, 16, 10), procedimento="RG 910/2026", tribunale="Tribunale di Palmi",
        titolo="Udienza di discussione", hearing_mode="", id_cliente="", id_fascicolo="B",
    )
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [scritta, ordinaria])
    domanda = "quali udienze ho questa settimana"

    output, source, _ = studio.events("udienze", domanda, domanda, {}, now, 0, None, None)

    assert source == "Agenda"
    assert "Non trovo riscontri" not in output
    assert output.startswith("Da oggi fino al 20/12/2026 non risultano altre udienze in Agenda.")
    assert "15/12/2026, trattazione scritta in sostituzione dell’udienza, Tribunale di Palmi, RG 805/2026" in output
    assert "16/12/2026 alle 10:00, Tribunale di Palmi, RG 910/2026" in output
    assert "15/12/2026 alle 09:30" not in output  # l'ora del registro non è l'ora del deposito

    # Settimana davvero vuota: resta la risposta di sempre.
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    output, _, _ = studio.events("udienze", domanda, domanda, {}, now, 0, None, None)
    assert output.startswith("Non risultano udienze in agenda ") and "Non trovo riscontri" not in output


def test_udienze_trascorse_dello_stesso_giorno_e_ufficio_si_dicono_insieme(monkeypatch):
    now = datetime(2026, 12, 19, 11)
    scritte = [SimpleNamespace(
        data_ora_dt=datetime(2026, 12, 15, 9, 30), procedimento=f"RG {n}/2026", tribunale="Tribunale di Palmi",
        titolo="Deposito di note scritte in sostituzione dell’udienza", hearing_mode="note_scritte",
        id_cliente="", id_fascicolo=str(n)) for n in (805, 910, 699)]
    monkeypatch.setattr(studio.db, "appointments", lambda *_: scritte)
    domanda = "quali udienze ho questa settimana"

    output, _, _ = studio.events("udienze", domanda, domanda, {}, now, 0, None, None)

    assert output.endswith("Nel periodo sono già trascorse: 15/12/2026, 3 trattazioni scritte in sostituzione "
                           "dell’udienza, Tribunale di Palmi, RG 805/2026, RG 910/2026, RG 699/2026.")


@pytest.mark.parametrize("oggi,domanda,attesa", [
    ((2026, 12, 19), "che appuntamenti ho il 12 gennaio", (2027, 1, 12)),   # a dicembre «12 gennaio» è il prossimo
    ((2026, 12, 19), "che appuntamenti avevo il 3 dicembre", (2026, 12, 3)),  # appena passato: resta quest'anno
    ((2027, 1, 5), "che udienze avevo il 20 dicembre", (2026, 12, 20)),
    ((2026, 6, 10), "che udienze ho il 12 giugno", (2026, 6, 12)),
    ((2026, 12, 19), "che appuntamenti ho il 12 gennaio 2026", (2026, 1, 12)),  # l'anno detto vale sempre
])
def test_data_senza_anno_vale_la_piu_vicina_a_oggi(oggi, domanda, attesa):
    from datetime import date

    inizio, fine = studio.period(domanda, date(*oggi), "appuntamenti")
    assert inizio == fine == date(*attesa)
