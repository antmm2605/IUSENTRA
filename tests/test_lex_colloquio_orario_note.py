"""L'ora del registro non è prova dell'ora assegnata al deposito."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from web.services import lex_colloquio_studio as studio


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
