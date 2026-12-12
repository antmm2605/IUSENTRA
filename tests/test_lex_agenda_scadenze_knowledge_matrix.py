from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as Row

import pytest

from web.services import lex_dialogo_professionale as lex


MATRIX = Path("docs/LEX_STUDIO_LLM_DOMAIN_MATRIX.md")


def _matrix_text() -> str:
    return MATRIX.read_text(encoding="utf-8")


def test_matrice_lex_agenda_scadenze_definisce_sorgenti_tenant_aware() -> None:
    text = _matrix_text()

    assert "## Agenda, calendario, scadenze e termini" in text
    assert "pct.agenda.Agenda" in text
    assert "pct.scadenziario.GestioneScadenziario" in text
    assert "AGENDA_DB" in text
    assert "SCADENZIARIO_DB" in text
    assert "CALENDAR_SYNC_DB" in text
    assert "/data/tenants/<studio>/agenda/appuntamenti.json" in text
    assert "/data/tenants/<studio>/scadenziario/scadenze.json" in text
    assert "fallire chiuso" in text
    assert "./agenda/appuntamenti.json" in text
    assert "./scadenziario/scadenze.json" in text


def test_matrice_lex_agenda_scadenze_copre_campi_utili_ed_esclusioni() -> None:
    text = _matrix_text()

    for expected in (
        "data_ora",
        "durata_minuti",
        "legal_due_at",
        "operational_due_at",
        "deadline_profile_code",
        "source_event_type",
        "trace_json",
        "external_provider",
        "external_uid",
        "token OAuth",
        "refresh token",
        "path assoluti",
        "Scadenze o udienze ipotetiche non presenti",
    ):
        assert expected in text


def test_matrice_lex_agenda_scadenze_governa_qa_permessi_privacy_e_azioni() -> None:
    text = _matrix_text()

    for expected in (
        "pending_human_review",
        "agenda.leggi",
        "scadenziario.leggi",
        "scadenze.leggi",
        "fascicoli.leggi",
        "messaggi.leggi",
        "brief della giornata",
        "termini urgenti",
        "preparazione udienza",
        "prossima azione",
        "conflitti calendario",
        "non crea né modifica scadenze",
        "addestrare automaticamente",
    ):
        assert expected in text


def test_matrice_lex_agenda_scadenze_contiene_test_accettazione_minimi() -> None:
    text = _matrix_text()

    for expected in (
        "appuntamento udienza",
        "scadenza perentoria",
        "operational_due_at",
        "profilo calendario sync senza segreti",
        "tentativo senza tenant valido",
        "fatti certi, calcoli derivati e lacune",
    ):
        assert expected in text


def test_saluti_e_congedo():
    state = {"case": "1"}
    assert lex.colloquio("Buongiorno Lex!", state, "")[0].startswith("Buongiorno, avvocato")
    assert lex.colloquio("Grazie mille", state, "")[2] == state
    assert lex.colloquio("Arrivederci", state, "")[2] == {}
    assert lex.colloquio("A che punto siamo?", {}, "")[2] == {"pending": "fascicoli"}


def test_selezione_e_risposta_contestuale(monkeypatch):
    case = Row(id="1", numero_rg="42/2026", titolo="Alfa", tribunale="", stato=Row(value="aperto"),
               ultima_attivita=None, oggetto="", giudice="", depositi_pct=[], id_cliente="")
    monkeypatch.setattr(lex.db, "allowed", lambda p: p in {"fascicoli.leggi", "agenda.leggi"})
    monkeypatch.setattr(lex.db, "case_page", lambda n: ([case], 3 if n == 0 else None))
    monkeypatch.setattr(lex.db, "case_by_id", lambda key: case if key == "1" else None)
    monkeypatch.setattr(lex.db, "appointments", lambda *args: [])
    text, _, state = lex.colloquio("Buonasera Lex, mostrami tutti i fascicoli", {}, "")
    assert "Alfa" in text and "continua" in text
    _, _, state = lex.colloquio("continua", state, "")
    assert "more" not in state
    text, _, state = lex.colloquio("il primo", state, "")
    assert "aperto" in text and state["offer"] == "udienze"
    assert "scadenze" not in text
    text, source, _ = lex.colloquio("Sì, grazie", state, "")
    assert "Alfa" in text and source == "Agenda"
    monkeypatch.setattr(lex.db, "allowed", lambda p: False)
    with pytest.raises(PermissionError):
        lex.colloquio("Sì", state, "")


def test_articolo_senza_riscontro(monkeypatch):
    from lex.retrieval import normativa

    def lookup(query, *, exact_reference_only):
        assert query == "art 416 c.p.c." and exact_reference_only
        return []

    monkeypatch.setattr(normativa, "search_normativa_sources", lookup)
    with pytest.raises(lex.Clarify, match="univoco"):
        lex.colloquio("Cosa dice l’art. 416 c.p.c.?", {}, "")


def test_estratto_con_fonte(monkeypatch):
    from lex.retrieval import normativa

    source = Row(title="Articolo di prova", excerpt="Estratto di prova.", metadata={"authority": "Archivio"})
    monkeypatch.setattr(normativa, "search_normativa_sources", lambda *args, **kwargs: [source])
    text, citation, state = lex.colloquio("Leggi l’articolo 416 del codice di procedura civile", {"case": "1"}, "")
    assert "Estratto di prova" in text and "vigenza" in text
    assert "Archivio" in citation and state["case"] == "1"


def test_riepilogo_ordinato(monkeypatch):
    from datetime import date, datetime

    day = date(2026, 12, 12)
    case = Row(id="1", numero_rg="42/2026", titolo="Alfa", tribunale="", stato=Row(value="aperto"),
               ultima_attivita=None, oggetto="", giudice="", depositi_pct=[
                   Row(timestamp="2026-11-02", tipo_atto="Vecchio", stato="inviato"),
                   Row(timestamp="2026-12-01", tipo_atto="Memoria", stato="inviato")])
    monkeypatch.setattr(lex.db, "instant", datetime.fromisoformat)
    monkeypatch.setattr(lex.db, "allowed", lambda p: p == "scadenziario.leggi")
    monkeypatch.setattr(lex.db, "deadlines", lambda *args: [
        (day, Row(id_fascicolo="2", titolo="Altra causa")),
        (day, Row(id_fascicolo="1", titolo="Note"))])
    text, source = lex.situazione(case, "", day)
    assert "Memoria" in text and "Note" in text and "Scadenziario" in source
    assert "Vecchio" not in text and "Altra causa" not in text


def test_lex_pagine_documenti_con_revoca(monkeypatch):
    from datetime import datetime

    docs = [Row(nome=f"Documento {i}", data_caricamento=f"2026-01-0{i}") for i in range(1, 5)]
    case = Row(id="1", numero_rg="42/2026", titolo="Alfa", tribunale="", documenti=docs)
    monkeypatch.setattr(lex.db, "instant", datetime.fromisoformat)
    monkeypatch.setattr(lex.db, "case_by_id", lambda key: case)
    answer, _, state = lex.colloquio("E i documenti?", {"case": "1"}, "")
    assert "Documento 4" in answer and "Documento 1" not in answer
    assert "Documento 1" in lex.colloquio("continua", state, "")[0]
    monkeypatch.setattr(lex.db, "case_by_id", lambda key: None)
    with pytest.raises(PermissionError):
        lex.colloquio("continua", state, "")


def test_lex_giornata_solo_scadenze(monkeypatch):
    monkeypatch.setattr(lex.db, "allowed", lambda p: p == "scadenziario.leggi")
    monkeypatch.setattr(lex.db, "deadlines", lambda *args: [])
    answer, source, state = lex.colloquio("Buongiorno Lex, cosa abbiamo oggi?", {}, "")
    assert "Buongiorno" in answer and source == "Scadenziario" and not state
