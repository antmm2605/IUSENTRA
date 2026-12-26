"""Apertura della chiamata con Lex: saluto secondo l'ora di Roma, fasce configurabili, nome dal profilo, promemoria."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from flask import Flask, g

from web.services import lex_segretaria as segretaria

ROMA = ZoneInfo("Europe/Rome")


@pytest.fixture
def app():
    app = Flask(__name__)
    app.testing = True
    app.secret_key = "x" * 48
    return app


def _utente(nome="Giuseppe Montagnese", ruolo="AVVOCATO", permessi=("agenda.leggi", "scadenziario.leggi")):
    return SimpleNamespace(id="u1", username="avv", nome_completo=nome, ruolo=ruolo,
                           ha_permesso=lambda p: p in permessi)


@pytest.mark.parametrize("ora, atteso", [
    ("05:00", "Buongiorno"), ("08:30", "Buongiorno"), ("12:59", "Buongiorno"),
    ("13:00", "Buon pomeriggio"), ("17:59", "Buon pomeriggio"),
    ("18:00", "Buonasera"), ("23:30", "Buonasera"), ("02:00", "Buonasera"), ("04:59", "Buonasera"),
])
def test_saluto_secondo_l_ora_di_roma(ora, atteso):
    hh, mm = map(int, ora.split(":"))
    assert segretaria.saluto(datetime(2026, 12, 18, hh, mm, tzinfo=ROMA)) == atteso


def test_il_saluto_usa_il_fuso_di_roma_e_non_quello_del_server():
    # Il server lavora in UTC: le 11:30 UTC di dicembre sono le 12:30 a Roma, le 12:30 UTC sono le 13:30.
    assert segretaria.saluto(datetime(2026, 12, 18, 11, 30, tzinfo=timezone.utc)) == "Buongiorno"
    assert segretaria.saluto(datetime(2026, 12, 18, 12, 30, tzinfo=timezone.utc)) == "Buon pomeriggio"
    # D'estate Roma è a +2: le 16:30 UTC sono le 18:30, quindi sera.
    assert segretaria.saluto(datetime(2026, 7, 10, 16, 30, tzinfo=timezone.utc)) == "Buonasera"
    assert segretaria.saluto(datetime(2026, 7, 10, 15, 30, tzinfo=timezone.utc)) == "Buon pomeriggio"
    # Un orario senza fuso è già un orario italiano (regola dei confronti fra date con e senza fuso).
    assert segretaria.saluto(datetime(2026, 12, 18, 12, 59)) == "Buongiorno"


def test_fasce_configurabili_dalla_configurazione_e_dall_ambiente(app, monkeypatch):
    with app.app_context():
        app.config["LEX_SEGRETARIA_FASCE"] = "06:00,12:00,19:30"
        assert segretaria.saluto(datetime(2026, 12, 18, 12, 30, tzinfo=ROMA)) == "Buon pomeriggio"
        assert segretaria.saluto(datetime(2026, 12, 18, 19, 0, tzinfo=ROMA)) == "Buon pomeriggio"
        assert segretaria.saluto(datetime(2026, 12, 18, 19, 30, tzinfo=ROMA)) == "Buonasera"
        assert segretaria.saluto(datetime(2026, 12, 18, 5, 30, tzinfo=ROMA)) == "Buonasera"
        app.config["LEX_SEGRETARIA_FASCE"] = "14:00,20:00"  # solo pomeriggio e sera: il giorno resta alle 5
        assert segretaria.saluto(datetime(2026, 12, 18, 13, 30, tzinfo=ROMA)) == "Buongiorno"
        app.config["LEX_SEGRETARIA_FASCE"] = "non valido"  # una configurazione sbagliata non blocca la chiamata
        assert segretaria.fasce() == segretaria.FASCE_PREDEFINITE
        app.config["LEX_SEGRETARIA_FASCE"] = "18:00,13:00"
        assert segretaria.fasce() == segretaria.FASCE_PREDEFINITE
    monkeypatch.setenv("IUSENTRA_LEX_SEGRETARIA_FASCE", "12:00,17:00")
    assert segretaria.saluto(datetime(2026, 12, 18, 12, 30, tzinfo=ROMA)) == "Buon pomeriggio"
    assert segretaria.saluto(datetime(2026, 12, 18, 17, 0, tzinfo=ROMA)) == "Buonasera"


@pytest.mark.parametrize("nome, atteso", [
    ("Giuseppe Montagnese", "Montagnese"), ("Avv. Mario Rossi", "Rossi"), ("Maria Grazia Rossi", "Rossi"),
    ("Giuseppe De Luca", "De Luca"), ("Anna Maria Della Valle", "Della Valle"), ("avv. paolo d'amico", "D'amico"),
    ("Super Amministratore", ""), ("Prova Prova", ""), ("Rossi", ""), ("", ""), ("Studio Legale", ""),
])
def test_cognome_dal_profilo_solo_se_certo(nome, atteso):
    assert segretaria.cognome(nome) == atteso


def test_frase_di_apertura_con_e_senza_nome():
    mattina = datetime(2026, 12, 18, 9, 0, tzinfo=ROMA)
    assert segretaria.frase_di_apertura(mattina, _utente()) == "Buongiorno, Avvocato Montagnese. Come posso esserle utile?"
    assert segretaria.frase_di_apertura(datetime(2026, 12, 18, 15, 0, tzinfo=ROMA), _utente("Super Amministratore", "AMMINISTRATORE")) \
        == "Buon pomeriggio, Avvocato. Come posso esserle utile?"
    # Chi non è avvocato non viene chiamato «Avvocato»: il titolo non si inventa.
    assert segretaria.frase_di_apertura(datetime(2026, 12, 18, 19, 0, tzinfo=ROMA), _utente("Lucia Bianchi", "SEGRETERIA")) \
        == "Buonasera. Come posso esserle utile?"


def _fonti(monkeypatch, udienze, scadenze, giorni):
    from web.services import lex_colloquio_fonti as db

    def appuntamenti(inizio, fine, udienza):
        giorni.append(inizio)
        return iter(range(udienze))

    monkeypatch.setattr(db, "appointments", appuntamenti)
    monkeypatch.setattr(db, "deadlines", lambda inizio, fine, f, c: iter(range(scadenze)))


def test_apertura_con_promemoria_solo_se_ci_sono_impegni(app, monkeypatch):
    from web.services.lex_colloquio_studio import context_signer

    giorni: list[date] = []
    with app.test_request_context("/"):
        g.utente_corrente = _utente()
        _fonti(monkeypatch, 2, 1, giorni)
        esito = segretaria.apertura(datetime(2026, 12, 18, 9, 0, tzinfo=ROMA))
        assert esito["text"] == ("Buongiorno, Avvocato Montagnese. Come posso esserle utile? "
                                 "Oggi ha due udienze e una scadenza: vuole che gliele legga?")
        assert esito["voice"] == esito["text"] and giorni == [date(2026, 12, 18)]
        assert context_signer().loads(esito["context"]) == {"salutato": True, "offerta": "Che impegni ho oggi?"}
        _fonti(monkeypatch, 1, 0, giorni)
        assert segretaria.apertura(datetime(2026, 12, 18, 15, 0, tzinfo=ROMA))["text"] == (
            "Buon pomeriggio, Avvocato Montagnese. Come posso esserle utile? Oggi ha un’udienza: vuole che gliela legga?")
        # Di sera il promemoria guarda a domani.
        giorni.clear()
        esito = segretaria.apertura(datetime(2026, 12, 18, 19, 0, tzinfo=ROMA))
        assert "Domani ha un’udienza" in esito["text"] and giorni == [date(2026, 12, 19)]
        # Nessun impegno: solo il saluto. Il contesto ricorda che il saluto è stato detto, così al «Buonasera»
        # dell'avvocato il cognome non si ripete (prova a voce h11 del 25/12/2026).
        _fonti(monkeypatch, 0, 0, giorni)
        esito = segretaria.apertura(datetime(2026, 12, 18, 9, 0, tzinfo=ROMA))
        assert esito["text"] == "Buongiorno, Avvocato Montagnese. Come posso esserle utile?"
        assert context_signer().loads(esito["context"]) == {"salutato": True}


def test_promemoria_rispetta_i_permessi_e_non_blocca_il_saluto(app, monkeypatch):
    from web.services import lex_colloquio_fonti as db

    with app.test_request_context("/"):
        g.utente_corrente = _utente(permessi=("scadenziario.leggi",))
        monkeypatch.setattr(db, "appointments", lambda *a: pytest.fail("l'agenda non va letta senza permesso"))
        monkeypatch.setattr(db, "deadlines", lambda *a: iter(range(3)))
        assert segretaria.promemoria(datetime(2026, 12, 18, 9, 0, tzinfo=ROMA))[0] == "Oggi ha tre scadenze: vuole che gliele legga?"

        def rotto(*a):
            raise RuntimeError("archivio non leggibile")

        monkeypatch.setattr(db, "deadlines", rotto)
        assert segretaria.apertura(datetime(2026, 12, 18, 9, 0, tzinfo=ROMA))["text"] == \
            "Buongiorno, Avvocato Montagnese. Come posso esserle utile?"


def test_risposta_al_saluto_dell_avvocato(app):
    with app.test_request_context("/"):
        g.utente_corrente = _utente()
        assert segretaria.risposta_al_saluto("buongiorno", datetime(2026, 12, 18, 9, 0, tzinfo=ROMA)) == \
            "Buongiorno, Avvocato Montagnese. Mi dica pure."
        assert segretaria.risposta_al_saluto("pronto lex", datetime(2026, 12, 18, 19, 0, tzinfo=ROMA)) == \
            "Buonasera, Avvocato Montagnese. Mi dica pure."
        assert segretaria.risposta_al_saluto("buongiorno quali udienze ho oggi") == ""
