"""Difetti trovati nel collaudo a voce della segretaria del 20/12/2026."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest


@pytest.fixture
def agenda_lex(tmp_path, monkeypatch):
    from flask import Flask, g, session

    from pct.agenda import Agenda
    from pct.storage import StudioDB

    db = StudioDB(str(tmp_path / "agenda.db"))
    agenda = Agenda(str(tmp_path / "agenda.json"), studio_db=db)
    monkeypatch.setattr("web.helpers.get_agenda", lambda: agenda)
    monkeypatch.setattr("web.services.registro_letture_runtime.percorso_registro", lambda: tmp_path / "letture.json")
    app = Flask(__name__)
    app.secret_key = "collaudo"
    app.extensions["core_runtime"] = {"audit": lambda *a: None, "sync_pubblica": lambda *a: None}
    with app.test_request_context():
        session["tenant_slug"] = "studio"
        g.utente_corrente = SimpleNamespace(id="op", ha_permesso={"agenda.leggi", "agenda.scrivi"}.__contains__)
        yield agenda
    db.chiudi()


def _conferma(payload):
    return payload["lex_unified_chat"]["renderer_blocks"][-1]["items"][-1]["prompt"]


def test_orario_occupato_dice_con_chi_e_propone_il_primo_libero(agenda_lex):
    from lex.http_crea_appuntamento import crea_appuntamento_http_payload as crea
    from pct.agenda import TipoAppuntamento

    agenda_lex.aggiungi("Udienza Rossi", TipoAppuntamento.UDIENZA, "2027-01-12T16:00:00", 60)
    risposta = crea("crea un appuntamento “PROVA COLLAUDO LEX” il 12/01/2027 alle 16:00")
    assert risposta["answer"] == ("Alle 16:00 del 12/01/2027 ha già «Udienza Rossi». Vuole che lo fissi comunque, "
                                  "o preferisce un altro orario? Il primo libero è alle 17:00.")
    assert "si sovrappone" not in risposta["answer"]
    # «Lo fissi comunque»: la conferma crea l'appuntamento accettando la sovrapposizione mostrata.
    assert "aggiunto all’Agenda" in crea(_conferma(risposta))["answer"]
    titoli = sorted(a.titolo for a in agenda_lex._appuntamenti.values())
    assert titoli == ["PROVA COLLAUDO LEX", "Udienza Rossi"]



def test_orario_occupato_non_rivela_impegni_non_visibili(agenda_lex, monkeypatch):
    """Un impegno di una pratica che l'utente non vede: si dice solo «un impegno riservato»."""
    from lex.http_crea_appuntamento import crea_appuntamento_http_payload as crea
    from pct.agenda import TipoAppuntamento

    agenda_lex.aggiungi("Udienza riservata Verdi", TipoAppuntamento.UDIENZA, "2027-01-12T16:00:00", 60)
    monkeypatch.setattr("web.services.agenda_accesso.appuntamento_visibile", lambda voce, get_fascicoli=None: False)
    risposta = crea("crea un appuntamento “PROVA COLLAUDO LEX” il 12/01/2027 alle 16:00")["answer"]
    assert "Verdi" not in risposta
    assert risposta.startswith("Alle 16:00 del 12/01/2027 ha già un impegno riservato.")

def test_sovrapposizione_nuova_dopo_la_proposta_non_passa(agenda_lex):
    from lex.http_crea_appuntamento import crea_appuntamento_http_payload as crea
    from pct.agenda import TipoAppuntamento

    proposta = crea("crea un appuntamento “Colloquio Bianchi” il 12/01/2027 alle 10:00")
    agenda_lex.aggiungi("Riunione inserita nel frattempo", TipoAppuntamento.ALTRO, "2027-01-12T10:30:00", 30)
    esito = crea(_conferma(proposta))["answer"]
    assert esito.startswith("Alle 10:00 del 12/01/2027 ha già «Riunione inserita nel frattempo» (dalle 10:30).")
    assert len(agenda_lex._appuntamenti) == 1


def test_orario_occupato_detto_a_voce():
    from web.services.lex_colloquio_operazioni import proposta

    messaggio = "Alle 16:00 del 12/01/2027 ha già «Udienza Rossi». Vuole che lo fissi comunque, o preferisce un altro orario?"
    blocchi = [{"type": "client_card", "title": "PROVA", "fields": [{"label": "Già in Agenda a quell’ora", "value": messaggio}]},
               {"type": "actions", "items": [{"label": "Conferma creazione appuntamento sovrapposto",
                                              "requires_confirmation": True,
                                              "prompt": "Conferma creazione appuntamento " + "a" * 24}]}]
    scritto, parlato, comando = proposta(blocchi)
    assert parlato == messaggio and comando.tipo == "scrittura"
    from web.services.lex_segretaria_conferme import risposta
    assert risposta("si lo fissi comunque") == "si"


def test_il_titolo_e_il_testo_detto(monkeypatch):
    from web.services import lex_colloquio_operazioni as op

    monkeypatch.setattr(op, "_cliente_unico", lambda persona: "")
    oggi = date(2026, 12, 19)
    assert op.comando_appuntamento("fissa un appuntamento il 12 gennaio 2027 alle 16 PROVA COLLAUDO LEX", oggi) == (
        "crea un appuntamento “PROVA COLLAUDO LEX” il 12/01/2027 alle 16:00", "")
    assert op.comando_appuntamento("fissa un appuntamento con titolo PROVA COLLAUDO LEX il 12 gennaio 2027 alle 16", oggi) == (
        "crea un appuntamento “PROVA COLLAUDO LEX” il 12/01/2027 alle 16:00", "")
    assert op.comando_appuntamento("fissa un appuntamento domani pomeriggio alle 15", oggi) == (
        "crea un appuntamento “Incontro” il 20/12/2026 alle 15:00", "")
    assert op.comando_appuntamento("fissa un appuntamento domani alle 15 in studio", oggi) == (
        "crea un appuntamento “Incontro” il 20/12/2026 alle 15:00", "")


@pytest.mark.parametrize("prima,nuovo,atteso", [
    ("prova", "PROVA", "PROVA"),
    ("dieci giorni", "Quindici giorni", "quindici giorni"),
    ("ente", "INPS di Bari", "INPS di Bari"),
    ("Dieci giorni", "quindici giorni", "quindici giorni"),
    ("dieci", "Quindici E Venti", "quindici E Venti"),
])
def test_correzione_adatta_solo_la_prima_lettera(prima, nuovo, atteso):
    from web.services.lex_segretaria_comandi import _accorda_iniziale

    assert _accorda_iniziale(prima, nuovo) == atteso


def _procura(codice_fiscale="", sesso="", tipo="PERSONA_FISICA", nome="Rossi Maria"):
    from pct.compilatore_atti import prefill_payload
    from pct.template_atti_lex_service import render_template_act

    documenti = [SimpleNamespace(nome="pec.eml", id="d1"), SimpleNamespace(nome="DatiAtto.xml", id="d2")]
    fascicolo = SimpleNamespace(id="F1", titolo="Rossi c. Beta", oggetto="Risarcimento danni", tribunale="Tribunale di Bari",
                                numero_rg="12", anno_rg=2026, rg_completo="12/2026", id_cliente="C1", controparte="Beta S.r.l.",
                                nome_cliente=nome, note="", documenti=documenti)
    cliente = SimpleNamespace(id="C1", nome_completo=nome, codice_fiscale=codice_fiscale, sesso=sesso,
                              tipo=SimpleNamespace(value=tipo), indirizzo="Via Roma 1, Bari")
    dati = prefill_payload("CIV_PROC_001", fascicolo=fascicolo, cliente=cliente,
                           utente=SimpleNamespace(nome_completo="Mario Bianchi", username="mb"), config={}, parti=[])
    esito = render_template_act("CIV_PROC_001", dati)
    assert esito.ok, esito.warnings
    return esito.text


def test_procura_senza_elenco_dei_file_del_fascicolo():
    testo = _procura("RSSMRA80A41A662X")
    assert "ULTERIORI ELEMENTI" not in testo and "Documenti Giustificativi" not in testo
    assert "pec.eml" not in testo and "DatiAtto.xml" not in testo


@pytest.mark.parametrize("cf,sesso,attese,escluse", [
    ("RSSMRA80A41A662X", "", ["La sottoscritta Rossi Maria", "rappresentarla e difenderla", "essere stata informata"], ["/a"]),
    ("RSSMRA80A01A662X", "", ["Il sottoscritto Rossi Maria", "rappresentarlo e difenderlo", "essere stato informato"], ["/a"]),
    ("RSSMRA80A0MA662X", "", ["Il sottoscritto"], ["/a"]),  # omocodia: «0M» vale 01
    ("", "F", ["La sottoscritta", "rappresentarla e difenderla"], ["/a"]),
    ("", "", ["Il/La sottoscritto/a", "rappresentarlo/a e difenderlo/a", "stato/a informato/a"], []),
])
def test_procura_accordata_al_genere_del_cliente(cf, sesso, attese, escluse):
    testo = _procura(cf, sesso)
    for frase in attese:
        assert frase in testo, testo
    for frase in escluse:
        assert frase not in testo, testo


def test_procura_di_una_societa_resta_come_prima():
    testo = _procura("01234567890", "", tipo="PERSONA_GIURIDICA", nome="Beta S.r.l.")
    assert "Il/La sottoscritto/a" not in testo and "La sottoscritta" in testo
