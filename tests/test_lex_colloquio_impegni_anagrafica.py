"""24/12/2026, prova dell'avvocato a voce: «gli impegni della prossima settimana» e «l'anagrafica di un cliente».

Il colloquio non conosceva «impegni», «agenda» e «calendario», e cercava un cliente il cui nome contenesse anche
la parola «anagrafica»; trovato il cliente, diceva solo nome e stato.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from pct.clienti import Cliente, Indirizzo, TipoCliente
from web.services import lex_colloquio_studio as studio


def _lunedi_prossimo():
    oggi = datetime.now(studio.db.ROME).replace(tzinfo=None)
    return (oggi + timedelta(days=7 - oggi.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


@pytest.fixture
def agenda(monkeypatch):
    lunedi = _lunedi_prossimo()
    udienza = SimpleNamespace(data_ora_dt=lunedi.replace(hour=9, minute=30), procedimento="RG 101/2026",
                              tribunale="Tribunale di Prova", titolo="Udienza di discussione", hearing_mode="",
                              id_cliente="", id_fascicolo="F1", luogo="", )
    incontro = SimpleNamespace(data_ora_dt=(lunedi + timedelta(days=2)).replace(hour=16), procedimento="",
                               tribunale="", titolo="Incontro con il cliente", hearing_mode="", id_cliente="",
                               id_fascicolo="", luogo="Studio")
    scadenza = SimpleNamespace(titolo="Deposito memoria — notifica ricevuta: sentenza", perentorio=True,
                               id_fascicolo="F1")
    monkeypatch.setattr(studio.db, "case_by_id", lambda cid: SimpleNamespace(
        id=cid, titolo="Rossi contro Bianchi", nome_cliente="Mario Rossi", controparte="Bianchi S.r.l."))
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda start, end, udienze: [udienza] if udienze else [incontro])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [((lunedi + timedelta(days=3)).date(), scadenza)])
    return lunedi


@pytest.mark.parametrize("domanda", [
    "che impegni ho la prossima settimana",
    "mi dici gli impegni della settimana prossima",
    "cosa ho in agenda la prossima settimana",
    "com'è il calendario della prossima settimana",
])
def test_impegni_della_prossima_settimana_uniscono_udienze_appuntamenti_e_scadenze(agenda, domanda):
    testo, fonte, stato = studio.resolve(domanda, {}, "")
    assert testo.startswith("La prossima settimana ha 1 udienza, 1 appuntamento e 1 scadenza.")
    domenica = datetime.now(studio.db.ROME).weekday() == 6  # il lunedì dopo, detto di domenica, è «domani»
    assert ("Domani " if domenica else "Lunedì ") in testo and \
        "alle 09:30, udienza per Mario Rossi contro Bianchi S.r.l., RG 101/2026, Tribunale di Prova" in testo
    assert "alle 16:00, Incontro con il cliente in Studio" in testo
    assert "scade deposito memoria per la pratica Rossi contro Bianchi, termine perentorio." in testo
    assert "notifica ricevuta" not in testo
    assert "/" not in testo.split(".")[0], "il riepilogo parlato non legge date in cifre"
    assert stato.get("topic") == "impegni"


def test_settimana_libera_detta_in_una_frase(agenda, monkeypatch):
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    testo, _, _ = studio.resolve("che impegni ho la prossima settimana", {}, "")
    assert testo == "La prossima settimana è libero: nessuna udienza, nessun appuntamento e nessuna scadenza."


def _cliente():
    cliente = Cliente(id="CL1", tipo=TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi",
                      codice_fiscale="RSSMRA80A01L219K", data_nascita="1980-01-01", luogo_nascita="Torino")
    cliente.indirizzo_residenza = Indirizzo(via="Via Roma", civico="1", cap="10121", comune="Torino", provincia="TO")
    cliente.recapiti.telefono = "011 123456"
    cliente.recapiti.pec = "mario.rossi@pec.prova.it"
    return cliente


@pytest.mark.parametrize("domanda", [
    "dammi l'anagrafica del cliente Mario Rossi",
    "anagrafica di Rossi Mario",
    "mi leggi i dati del cliente Rossi",
    "la scheda anagrafica del cliente Mario Rossi",
])
def test_anagrafica_del_cliente_trova_il_nome_e_legge_i_dati(monkeypatch, domanda):
    cliente = _cliente()
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.helpers, "get_clienti",
                        lambda: SimpleNamespace(tutti=lambda: [cliente], get=lambda cid: cliente))
    testo, fonte, _ = studio.resolve(domanda, {}, "")
    assert fonte == "Anagrafica"
    assert "Rossi" in testo and "Mario" in testo
    assert "RSSMRA80A01L219K" in testo
    assert "Via Roma 1, 10121 Torino (TO)" in testo
    assert "011 123456" in testo


def test_dal_colloquio_completo_gli_impegni_contano_anche_le_scadenze(agenda):
    """Prova a vista del 24/12/2026: la panoramica rispondeva «non ha impegni» con tre scadenze nella settimana."""
    from web.services.lex_colloquio_panoramica import panoramica

    assert panoramica("che impegni ho la prossima settimana?", {}) is None
    assert panoramica("cosa ho in agenda lunedì?", {}) is None


def test_il_punto_della_settimana_dice_il_quadro_non_quattro_elenchi(agenda):
    from web.services.lex_dialogo_professionale import giornata

    testo, fonte, _ = giornata("settimana prossima")
    assert testo.startswith("La prossima settimana ha 1 udienza, 1 appuntamento e 1 scadenza.")
    assert "Non risultano" not in testo


def test_scadenza_senza_fascicolo_dice_cliente_e_ruolo_e_i_doppioni_si_uniscono(agenda, monkeypatch):
    lunedi = agenda
    doppia = SimpleNamespace(titolo="Appello (termine breve) — notifica ricevuta: sentenza", perentorio=True,
                             id_fascicolo="", descrizione="sentenza da notificare RG: 166/2026 Cliente: MARIO ROSSI Evento: CONSEGNA")
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [(lunedi.date(), doppia), (lunedi.date(), doppia)])
    testo, _, _ = studio.resolve("che impegni ho la prossima settimana", {}, "")
    assert testo.startswith("La prossima settimana ha 1 scadenza.")
    assert "scade appello (termine breve) per Mario Rossi, RG 166/2026, termine perentorio." in testo


@pytest.mark.parametrize("domanda", [
    "senti mi ricordi un po cosa devo fare la settimana dopo",
    "che ho da fare la settimana che viene",
    "cosa abbiamo in programma la settimana successiva",
    "chi devo chiamare la prossima settimana?",
    "chi vedo la prossima settimana?",
])
def test_cosa_devo_fare_la_settimana_dopo_e_la_prossima_settimana(agenda, domanda):
    testo, _, stato = studio.resolve(domanda, {}, "")
    assert testo.startswith("La prossima settimana ha 1 udienza, 1 appuntamento e 1 scadenza.")
    assert stato["topic"] == "impegni"


def test_cosa_devo_fare_per_un_atto_resta_una_domanda_per_lex_ai(monkeypatch):
    monkeypatch.setattr(studio, "ponte_attivo", lambda: True)
    assert studio._materia_per_lex_ai("cosa devo fare per impugnare la sentenza", {})
    assert not studio._materia_per_lex_ai("cosa devo fare la settimana dopo", {})


def test_impegni_passa_titoli_e_pratiche_come_testi_liberi(agenda, monkeypatch):
    from web.services import lex_colloquio_naturale as naturale

    dichiarati = []
    monkeypatch.setattr(naturale, "dichiara_testi_liberi", lambda testi: dichiarati.extend(testi))
    testo, _, _ = studio.resolve("che impegni ho la prossima settimana", {}, "")
    assert dichiarati and all(t in testo for t in dichiarati)
    assert "Tribunale di Prova" in dichiarati and "RG 101/2026" in dichiarati
