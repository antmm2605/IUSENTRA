"""Stesura di fatto, diritto e conclusioni della bozza (lex/bozza_narrativa.py): i casi di confine.

Il modello locale sceglie e collega, il software scrive i dati verificati. Quando il modello non risponde, risponde
fuori formato o scrive dati da sé, il campo resta da completare con l'avvertenza: mai un dato inventato nell'atto.
"""
from __future__ import annotations

from lex import bozza_narrativa as bn

NORMA = {"citazione": "art. 1453 c.c.",
         "testo": "Art. 1453 (Risolubilità del contratto per inadempimento). Nei contratti con prestazioni corrispettive, "
                  "quando uno dei contraenti non adempie le sue obbligazioni, l'altro può a sua scelta chiedere "
                  "l'adempimento o la risoluzione del contratto."}
CAMPI = ["facts", "legal_arguments", "requests_or_conclusions"]


def _scrivi(chiama, **altro):
    dati = {"model_code": "CIV_CIT", "payload": {}, "campi_modello": CAMPI, "atto": "Atto di citazione",
            "richiesta": "Prepara la citazione", "fatti": altro.pop("fatti", []), "norme": altro.pop("norme", [NORMA]),
            "chiama_modello": chiama, "noti": []}
    dati.update(altro)
    return bn.scrivi_blocchi_brevi(**dati)


def _guasto(sistema, testo):
    raise TimeoutError("modello lento")


def test_richiami_sostituiti_solo_se_esistono():
    testo, errori = bn.sostituisci("Il fatto {F1}; la norma {N1}; il testo {T1}; inesistente {F9} e {N7}.",
                                   ["contratto del 01/02/2026"], [NORMA])
    assert "contratto del 01/02/2026" in testo and "art. 1453 c.c." in testo
    assert "«Nei contratti con prestazioni corrispettive, quando uno dei contraenti non adempie le sue obbligazioni," in testo
    assert errori == ["{F9}", "{N7}"]


def test_messaggio_al_modello_con_fatti_norme_e_blocchi_gia_scritti():
    testo = bn.messaggio("Diritto", "ragioni", atto="Citazione", richiesta="r", fatti=[], norme=[],
                         gia_scritti={"Fatto": "Il contratto."})
    assert "(nessun fatto)" in testo and "(nessuna norma)" in testo
    assert "### Fatto\nIl contratto." in testo and testo.endswith("Scrivi ora SOLO il blocco «Diritto»: ragioni.")
    pieno = bn.messaggio("Fatto", "fatti", atto="Citazione", richiesta="r", fatti=["F uno"], norme=[NORMA], gia_scritti={})
    assert "F1. F uno" in pieno and "N1. art. 1453 c.c. — " in pieno


def test_principio_senza_testo_non_si_scrive():
    assert bn.diritto_dai_principi({"testo": " ", "fonti": [{"norma": "art. 1 c.c."}]}) == ""


def test_modello_che_non_risponde_lascia_i_campi_da_completare():
    esito = _scrivi(_guasto)
    assert "Fatto: da completare, il fascicolo non contiene fatti verificati sufficienti." in esito.avvertenze
    assert "Diritto: il modello locale non ha risposto (TimeoutError)." in esito.avvertenze
    assert "Conclusioni: il modello locale non ha risposto (TimeoutError)." in esito.avvertenze
    assert esito.campi == {}


def test_principi_senza_collegamento_ai_fatti():
    punti = [{"testo": "Il contraente fedele può chiedere la risoluzione", "fonti": [{"norma": "art. 1453 c.c."}]}]
    esito = _scrivi(_guasto, punti=punti, fatti=["Documento nel fascicolo: contratto.pdf"])
    assert "Diritto: collegamento ai fatti non scritto (TimeoutError)." in esito.avvertenze
    assert "Diritto: il collegamento fra principi e fatti del caso va completato dall'avvocato." in esito.avvertenze
    assert esito.campi["legal_arguments"].startswith("Il contraente fedele può chiedere la risoluzione (art. 1453 c.c.).")

    esito = _scrivi(lambda s, t: ("P9: F1\nriga libera", "gemma"), punti=punti,
                    fatti=["Documento nel fascicolo: contratto.pdf"])
    assert "Diritto: il collegamento fra principi e fatti del caso va completato dall'avvocato." in esito.avvertenze


def test_diritto_mancante_o_con_dati_scritti_dal_modello():
    esito = _scrivi(lambda s, t: ("MANCANO: la data del contratto." if s == bn.SISTEMA_DIRITTO else "", "gemma"))
    assert "Diritto: da completare, mancano la data del contratto." in esito.avvertenze

    def risponde(sistema, testo):
        if sistema == bn.SISTEMA_DIRITTO:
            return ("N1: la parte assistita può chiedere la risoluzione per l'inadempimento della controparte.\n"
                    "N1: la controparte deve 5.000 euro dal 2020.", "gemma")
        return ("C1, C3", "gemma")

    esito = _scrivi(risponde)
    assert esito.campi["legal_arguments"].startswith("Ai sensi dell'art. 1453 c.c., secondo cui «")
    assert any(a.startswith("Diritto: scartate le motivazioni con dati scritti dal modello: art. 1453 c.c.: cifra «5.000»")
               for a in esito.avvertenze)
    assert esito.campi["requests_or_conclusions"].startswith("Voglia l'Ill.mo Giudice adito")


def test_racconto_di_merito_che_non_supera_il_controllo_di_provenienza(monkeypatch):
    monkeypatch.setattr("lex.bozza_atto.dati_senza_provenienza", lambda testo, fonti: ["data «01/02/2026»"])
    merito = [{"data": "2026-02-01", "frase": "Il contratto è stato firmato", "documento": "contratto.pdf"}]
    esito = _scrivi(_guasto, fatti=["Valore della causa: € 99.999,00"], fatti_merito=merito, norme=[],
                    noti=[], campi_modello=["facts"])
    assert esito.avvertenze == ["Fatto: il racconto di merito non ha superato il controllo di provenienza."]


# --- aiuti della composizione (lex/bozza_atto.py) ---------------------------------------------------------------------

def test_foro_nomi_propri_e_stato_della_causa():
    from types import SimpleNamespace

    from lex.bozza_atto import _foro, _nome_proprio, _stato_causa

    assert _foro("") == "" and _foro("ordine di Torino") == "Ordine di Torino" and _foro("Torino") == "Foro di Torino"
    assert _nome_proprio("TRIBUNALE DI TORINO") == "Tribunale di Torino" and _nome_proprio("Tribunale") == "Tribunale"
    vuoto = SimpleNamespace(tribunale="", sezione="", rg_completo="", numero_rg="", giudice="", controparte="", oggetto="",
                            data_prossima_udienza="")
    assert _stato_causa(vuoto, None) == ""
    fascicolo = SimpleNamespace(tribunale="TRIBUNALE DI TORINO", sezione="SEZIONE LAVORO", rg_completo="", numero_rg="1234",
                                anno_rg="2026", giudice="", controparte="", oggetto="", data_prossima_udienza="")
    assert _stato_causa(fascicolo, None) == ("Le scrivo per aggiornarLa sullo stato della causa: il giudizio R.G. n. 1234/2026 "
                                             "è pendente davanti al Tribunale di Torino, sezione lavoro.")


def test_competenze_del_precetto_per_regime_fiscale(monkeypatch):
    from decimal import Decimal

    from lex.bozza_atto import _precetto_competenze

    monkeypatch.setattr("pct.bozze_passi.catalogo.competenze_precetto", lambda totale, iva="": {"compenso": Decimal("100")})
    voci, imponibile = _precetto_competenze(Decimal("1000"), "RF19")
    assert voci.endswith("I.V.A. non dovuta (regime forfetario dello studio)") and imponibile == Decimal("119.60")
    voci, _ = _precetto_competenze(Decimal("1000"), "")
    assert "[I.V.A. sulle competenze:" in voci
    monkeypatch.setattr("pct.bozze_passi.catalogo.competenze_precetto", lambda totale, iva="": None)
    assert _precetto_competenze(Decimal("1000"), "RF01") is None


def test_diffida_per_il_compenso_scritta_dall_avvocato_al_cliente():
    import pytest

    from lex.bozza_atto import componi_bozza
    from tests.test_lex_bozza_atto import CONFIG, OGGI, _cliente

    bozza = componi_bozza("Preparami una diffida al cliente per il pagamento della parcella dello studio",
                          "STR_DIFF_001", cliente=_cliente(), config=CONFIG, oggi=OGGI)
    assert "Alfa Costruzioni S.r.l." in bozza.testo and "Avv. Laura Verdi" in bozza.testo
    assert not any(d.etichetta.startswith("Parte assistita") for d in bozza.compilati)
    bozza.avvertenze.append("Rileggere prima dell'invio.")
    assert bozza.sezione(con_testo=False).endswith("**Avvertenze sulla bozza**\n- Rileggere prima dell'invio.")
    with pytest.raises(ValueError, match="non presente nel catalogo"):
        componi_bozza("Preparami un atto", "MODELLO_INESISTENTE", config=CONFIG, oggi=OGGI)
