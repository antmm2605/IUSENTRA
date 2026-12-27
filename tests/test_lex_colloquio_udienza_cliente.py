"""27/12/2026, l'avvocato: «devo sapere per quale cliente, così la risposta è incompleta». Nomi inventati."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from web.services import lex_colloquio_seguiti, lex_colloquio_studio as studio, lex_colloquio_udienza as udienza


def _pratica(ident, ruolo, cliente, controparte, ufficio="Tribunale di Prova", id_cliente=""):
    return SimpleNamespace(id=ident, numero_rg=ruolo, rg_completo=ruolo, anno_rg="", nome_cliente=cliente, controparte=controparte,
                           tribunale=ufficio, id_cliente=id_cliente, titolo=f"{cliente} c/ {controparte}", numero=ident)


def _udienza(giorno, ruolo, **altro):
    base = dict(id="E" + ruolo, data_ora_dt=giorno, procedimento=f"RG {ruolo}", tribunale="Tribunale di Prova", titolo="Udienza",
                hearing_mode="", id_cliente="", id_fascicolo="", luogo="", cliente="", note="", tipo="UDIENZA")
    return SimpleNamespace(**(base | altro))


@pytest.fixture
def studio_finto(monkeypatch):
    adesso = datetime.now(studio.db.ROME).replace(tzinfo=None, hour=9, minute=30, second=0, microsecond=0)
    pratiche = [_pratica("F1", "101/2026", "ROSSI MARIO", "BETA S.R.L."), _pratica("F2", "202/2026", "Verdi Anna", ""),
                _pratica("F3", "303/2026", "Neri Ugo", "Gamma S.p.A."),
                _pratica("F4", "303/2026", "Blu Ada", "Delta S.p.A.")]
    eventi = [_udienza(adesso + timedelta(days=1), "101/2026", id_fascicolo="F1"),   # collegata
              _udienza(adesso + timedelta(days=2), "202/2026"),                        # individuata da ruolo e ufficio
              _udienza(adesso + timedelta(days=3), "303/2026")]                        # due fascicoli possibili: non si sceglie
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "case_by_id", lambda k: next((p for p in pratiche if p.id == k), None))
    monkeypatch.setattr(studio.db, "cases", lambda query="", client_id="": pratiche)
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    monkeypatch.setattr(studio.db, "appointments", lambda start, end, udienze: [
        e for e in eventi if udienze and start <= e.data_ora_dt.date() <= end])
    return eventi


def test_elenco_delle_udienze_dice_per_quale_cliente(studio_finto):
    testo, fonte, _ = studio.resolve("quali udienze ho nei prossimi 10 giorni", {}, "")
    assert fonte == "Agenda"
    assert "per Rossi Mario contro Beta S.r.l., RG 101/2026, Tribunale di Prova" in testo
    assert "per Verdi Anna, RG 202/2026, Tribunale di Prova" in testo
    assert "cliente non collegato in agenda, RG 303/2026" in testo
    assert "Neri" not in testo and "Blu" not in testo


def test_la_prossima_udienza_dice_per_quale_cliente(studio_finto):
    testo, _, _ = studio.resolve("quando è la prossima udienza", {}, "")
    assert "alle 09:30, per Rossi Mario contro Beta S.r.l., RG 101/2026" in testo


def test_impegni_dicono_per_quale_cliente(studio_finto):
    testo, _, _ = studio.resolve("che impegni ho domani", {}, "")
    assert "Alle 09:30, udienza per Rossi Mario contro Beta S.r.l., RG 101/2026, Tribunale di Prova" in testo


def test_il_nome_scritto_in_agenda_vale_senza_fascicolo(studio_finto, monkeypatch):
    evento = _udienza(datetime(2027, 1, 12, 9, 27), "999/2026", cliente="Bruni Carla")
    assert udienza.per_chi(evento) == "per Bruni Carla"
    assert udienza.per_chi(_udienza(datetime(2027, 1, 12, 9, 27), "999/2026")) == udienza.NON_COLLEGATO


def test_stesso_ruolo_in_un_altro_ufficio_non_e_la_stessa_causa(studio_finto):
    evento = _udienza(datetime(2027, 1, 12, 9, 27), "101/2026", tribunale="Tribunale di Altrove")
    assert udienza.fascicolo(evento) is None


def test_seguito_chi_e_il_cliente_senza_collegamento_in_agenda(studio_finto):
    fuoco = studio.udienza_in_focus(studio_finto[1])
    assert fuoco["case"] == "F2"
    testo, _, _ = lex_colloquio_seguiti._seguito_udienza("chi è il cliente", "chi e il cliente", {"udienza": fuoco})
    assert "Verdi Anna" in testo


def test_senza_permesso_sui_fascicoli_non_si_cerca(studio_finto, monkeypatch):
    monkeypatch.setattr(studio.db, "allowed", lambda p: p != "fascicoli.leggi")
    assert udienza.fascicolo(studio_finto[1]) is None


def test_senza_permesso_non_si_dice_che_il_cliente_manca(studio_finto, monkeypatch):
    monkeypatch.setattr(studio.db, "allowed", lambda p: p not in {"fascicoli.leggi", "clienti.leggi"})
    monkeypatch.setattr(studio.db, "case_by_id", lambda *_: None)
    testo, _, _ = studio.resolve("quali udienze ho nei prossimi 10 giorni", {}, "")
    assert udienza.NON_COLLEGATO not in testo and "RG 101/2026" in testo


def test_piu_udienze_nella_stessa_frase(studio_finto):
    assert udienza.ruolo_e_cliente("RG 101/2026", studio_finto[0]) == "RG 101/2026 per Rossi Mario contro Beta S.r.l."
    assert udienza.ruolo_e_cliente("RG 303/2026", studio_finto[2]) == "RG 303/2026"
    assert udienza.ruolo_e_cliente("RG 101/2026", studio_finto[0], pratica=object()) == "RG 101/2026"


def test_appuntamento_con_il_cliente():
    incontro = SimpleNamespace(tipo="APPUNTAMENTO", cliente="Bruni Carla", id_cliente="", id_fascicolo="", procedimento="", tribunale="")
    assert udienza.con_cliente("Incontro, Studio", incontro) == "Incontro, Studio, con Bruni Carla"
    assert udienza.con_cliente("Incontro con Bruni Carla", incontro) == "Incontro con Bruni Carla"


def test_domani_mattina_dice_per_quale_cliente(studio_finto):
    from web.services.lex_colloquio_panoramica import _voce_evento

    assert _voce_evento(studio_finto[0], False) == "alle 09:30 udienza, Tribunale di Prova, per Rossi Mario"


def test_a_voce_le_udienze_con_il_cliente():
    from datetime import date

    from web.services.lex_voce_naturale import colloquio_parlato

    scritto = ("Udienze in agenda dal 01/01/2027 al 31/01/2027, escluse le trattazioni scritte: 2. 12/01/2027 alle 09:27, "
               "per Mario Rossi contro Beta S.r.l., RG 101/2026, Tribunale di Prova. 13/01/2027 alle 11:00, per Anna Verdi, "
               "RG 202/2026, Tribunale di Prova.")
    parlato = colloquio_parlato(scritto, date(2026, 12, 27))
    assert "alle 9 e 27, per Mario Rossi contro Beta esse erre elle, RG 101/2026" in parlato
    assert "alle 11, per Anna Verdi, RG 202/2026" in parlato


@pytest.mark.parametrize("scritto,detto", [("TRIBUNALE DI TORINO", "Tribunale di Torino"), ("Tribunale di Bari", "Tribunale di Bari"),
                                           ("TAR LAZIO", "TAR Lazio"), ("", "")])
def test_ufficio_scritto_in_maiuscolo(scritto, detto):
    assert udienza.ufficio(SimpleNamespace(tribunale=scritto)) == detto
