"""Calcolatori aggiunti il 30/11/2026: licenziamento, dimissioni, cassazione, vizi, occupazione, revocatoria.

Le attese sono calcolate a mano sul testo vigente delle norme (Normattiva, consultato il 30/11/2026), con il
calendario civile: dies a quo escluso, agosto sospeso solo per i termini processuali, sabato prorogato solo per gli
atti processuali, festivi nazionali dal calendario versionato. I casi di riferimento completi sono anche nel collaudo
normativo (``pct/calcolatori/collaudo_casi/termini_sostanziali.json``).
"""
from __future__ import annotations

import pytest

from pct.calcolatori.collaudo import CASI, esito_caso
from pct.calcolatori.metodi import TOOL_METHODS
from pct.calcolatori.schema import SCHEMI_CALCOLATORI
from pct.strumenti_legali import GestioneStrumentiLegali

NUOVI = ("impugnazione_licenziamento", "revoca_dimissioni", "deposito_ricorso_cassazione", "controricorso_cassazione",
         "garanzia_vizi_vendita", "indennita_occupazione", "revocatoria_ordinaria")
G = GestioneStrumentiLegali()


def _calcola(tool: str, dati: dict) -> dict:
    return getattr(G, TOOL_METHODS[tool])(dati)


@pytest.mark.parametrize("tool", NUOVI)
def test_registrati_come_gli_altri(tool):
    catalogo = {v["id"]: v for v in G.catalogo_moduli()}
    assert tool in catalogo and tool in SCHEMI_CALCOLATORI and tool in TOOL_METHODS
    assert len(CASI.get(tool, ())) >= 3, "ogni calcolatore ha almeno tre casi di collaudo calcolati a mano"


@pytest.mark.parametrize(("tool", "caso"), [(t, c) for t in NUOVI for c in CASI[t]], ids=lambda x: getattr(x, "descrizione", x))
def test_collaudo_normativo(tool, caso):
    assert esito_caso(G, tool, caso) == ""


@pytest.mark.parametrize("tool", NUOVI)
def test_ogni_risultato_mostra_la_norma_con_url_e_data(tool):
    dati = dict(CASI[tool][0].dati)
    fonti = _calcola(tool, dati)["sources"]
    assert fonti and all(f["url"].startswith("https://www.normattiva.it/") for f in fonti)
    assert all("consultato il 30/11/2026" in f["title"] for f in fonti)


def test_le_date_si_accettano_anche_in_formato_italiano():
    assert _calcola("revoca_dimissioni", {"dim_data_trasmissione": "23/11/2026"})["revoca_entro"] == "30/11/2026"


# ------------------------------------------------------------------ licenziamento
def test_licenziamento_motivi_comunicati_dopo_spostano_la_decorrenza():
    r = _calcola("impugnazione_licenziamento", {"lic_imp_data_comunicazione": "2026-10-10", "lic_imp_data_motivi": "2026-10-20"})
    assert r["decorrenza"] == "20/10/2026" and r["termine_impugnazione"] == "19/12/2026"


def test_licenziamento_a_natale_si_indica_la_data_senza_proroga_e_la_proroga_a_parte():
    r = _calcola("impugnazione_licenziamento", {"lic_imp_data_comunicazione": "2026-10-26"})
    assert r["termine_impugnazione"] == "25/12/2026"
    assert any("28/12/2026" in n for n in r["notes"]), r["notes"]


def test_licenziamento_impugnazione_tardiva_e_segnalata():
    r = _calcola("impugnazione_licenziamento", {"lic_imp_data_comunicazione": "2026-10-10", "lic_imp_data_impugnazione": "2026-12-15"})
    assert any("non impugnato in tempo" in a for a in r["warnings"])


def test_licenziamento_senza_ricezione_si_ferma():
    with pytest.raises(ValueError):
        _calcola("impugnazione_licenziamento", {})


# ------------------------------------------------------------------ cassazione
def test_controricorso_prima_del_2023_non_si_calcola():
    with pytest.raises(ValueError, match="1° gennaio 2023"):
        _calcola("controricorso_cassazione", {"cass_contr_notifica": "2022-12-20"})


def test_deposito_ricorso_senza_notificazioni_si_ferma():
    with pytest.raises(ValueError, match="art. 369"):
        _calcola("deposito_ricorso_cassazione", {})


# ------------------------------------------------------------------ vizi della vendita
def test_consumatore_contratto_prima_del_2022_non_si_calcola():
    with pytest.raises(ValueError, match="1° gennaio 2022"):
        _calcola("garanzia_vizi_vendita", {"gv_regime": "consumatore", "gv_data_contratto": "2021-05-01", "gv_data_consegna": "2021-05-10"})


def test_bene_usato_non_sotto_un_anno():
    base = {"gv_regime": "consumatore", "gv_data_contratto": "2026-01-10", "gv_data_consegna": "2026-01-10", "gv_bene_usato": "1"}
    with pytest.raises(ValueError, match="un anno"):
        _calcola("garanzia_vizi_vendita", {**base, "gv_mesi_responsabilita_pattuiti": "6"})
    r = _calcola("garanzia_vizi_vendita", {**base, "gv_mesi_responsabilita_pattuiti": "12", "gv_mesi_prescrizione_pattuiti": "12"})
    assert r["venditore_responsabile_fino_al"] == "10/01/2027" and r["prescrizione_azione"] == "11/01/2027"


def test_durate_ridotte_solo_per_i_beni_usati():
    with pytest.raises(ValueError, match="usati"):
        _calcola("garanzia_vizi_vendita", {"gv_regime": "consumatore", "gv_data_contratto": "2026-01-10",
                                           "gv_data_consegna": "2026-01-10", "gv_mesi_responsabilita_pattuiti": "12"})


def test_codice_civile_termine_di_denuncia_pattuito():
    r = _calcola("garanzia_vizi_vendita", {"gv_regime": "codice_civile", "gv_data_consegna": "2026-03-02",
                                           "gv_data_scoperta": "2026-03-10", "gv_giorni_denuncia_pattuiti": "30"})
    assert r["termine_denuncia"] == "09/04/2026"


# ------------------------------------------------------------------ dimissioni
@pytest.mark.parametrize("caso", ["sede_protetta", "pubblica_amministrazione", "genitore_convalida", "assenza_ingiustificata"])
def test_dimissioni_casi_esclusi_non_hanno_termine(caso):
    r = _calcola("revoca_dimissioni", {"dim_esclusione": caso})
    assert r["revoca_telematica_applicabile"] is False and "revoca_entro" not in r


# ------------------------------------------------------------------ occupazione
def test_occupazione_dal_31_gennaio_conta_i_mesi_dal_giorno_iniziale():
    r = _calcola("indennita_occupazione", {"locc_canone_mensile": "1000", "locc_data_inizio_mora": "2027-01-31", "locc_data_riconsegna": "2027-04-30"})
    # 31/01 → 28/02 → 31/03 → 30/04: tre mesi interi fino al 29/04, più il 30/04 (un giorno su trenta di aprile)
    assert (r["mesi_interi"], r["giorni_residui"], r["totale_dovuto_per_occupazione"]) == (3, 1, 3033.33)


def test_occupazione_riconsegna_prima_della_mora_si_ferma():
    with pytest.raises(ValueError):
        _calcola("indennita_occupazione", {"locc_canone_mensile": "800", "locc_data_inizio_mora": "2027-02-01", "locc_data_riconsegna": "2027-01-01"})


# ------------------------------------------------------------------ revocatoria
def test_revocatoria_domanda_tempestiva_interrompe():
    r = _calcola("revocatoria_ordinaria", {"rev_data_atto": "2021-06-10", "rev_data_trascrizione": "2021-06-25",
                                           "rev_data_notifica_domanda": "2026-06-20"})
    assert r["prescrizione_interrotta"] is True and not r["scadenze_proposte"]


def test_revocatoria_domanda_tardiva_e_prescritta():
    r = _calcola("revocatoria_ordinaria", {"rev_data_atto": "2021-06-10", "rev_data_notifica_domanda": "2026-06-20"})
    assert r["prescrizione_interrotta"] is False


def test_2929_bis_richiede_la_trascrizione():
    with pytest.raises(ValueError, match="trascrizione"):
        _calcola("revocatoria_ordinaria", {"rev_data_atto": "2021-06-10", "rev_atto_gratuito_registrato": "1"})


def test_termini_decorsi_avvisati_e_non_proposti_allo_scadenziario():
    from datetime import date

    from pct.calcolatori._computo_termini import con_stato_di_oggi
    from pct.calcolatori.revocatoria import calcola

    r = con_stato_di_oggi(calcola({"rev_data_atto": "2021-06-10", "rev_data_trascrizione": "2021-06-25",
                                   "rev_atto_gratuito_registrato": "1"}), oggi=date(2026, 1, 15))
    assert any("25/06/2022" in a for a in r["warnings"])
    assert [p["data"] for p in r["scadenze_proposte"]] == ["2026-06-25"]


# ------------------------------------------------------------------ tetti di sicurezza sui valori inseriti
def test_termine_di_denuncia_enorme_e_rifiutato_subito():
    with pytest.raises(ValueError, match="3650"):
        _calcola("garanzia_vizi_vendita", {"gv_regime": "codice_civile", "gv_data_consegna": "2026-03-02",
                                           "gv_data_scoperta": "2026-03-10", "gv_giorni_denuncia_pattuiti": "999999999999"})
    assert SCHEMI_CALCOLATORI["garanzia_vizi_vendita"]["campi"][3]["max"] == 3650


def test_mesi_pattuiti_enormi_sono_rifiutati():
    base = {"gv_regime": "consumatore", "gv_data_contratto": "2026-01-10", "gv_data_consegna": "2026-01-10", "gv_bene_usato": "1"}
    with pytest.raises(ValueError, match="un anno"):
        _calcola("garanzia_vizi_vendita", {**base, "gv_mesi_responsabilita_pattuiti": "99999999999"})
    with pytest.raises(ValueError, match="un anno"):
        _calcola("garanzia_vizi_vendita", {**base, "gv_mesi_prescrizione_pattuiti": "99999999999"})


def test_occupazione_periodo_o_canone_fuori_misura():
    with pytest.raises(ValueError, match="cinquant"):
        _calcola("indennita_occupazione", {"locc_canone_mensile": "800", "locc_data_inizio_mora": "0001-01-01",
                                           "locc_data_riconsegna": "9999-12-31"})
    with pytest.raises(ValueError, match="fuori misura"):
        _calcola("indennita_occupazione", {"locc_canone_mensile": "1e300", "locc_data_inizio_mora": "2027-01-01",
                                           "locc_data_riconsegna": "2027-02-01"})


@pytest.mark.parametrize(("valore", "unita"), [(10**12, "days"), (10**9, "months"), (0, "days")])
def test_il_computo_comune_rifiuta_le_durate_fuori_misura(valore, unita):
    from datetime import date

    from pct.calcolatori._computo_termini import termine

    with pytest.raises(ValueError, match="fuori misura"):
        termine(date(2026, 1, 1), valore, unita=unita)


def test_il_motore_dei_termini_rifiuta_le_durate_enormi():
    from datetime import date

    from pct.termini_processuali import DEFAULT_TEMPLATES, ItalianDeadlineCalculator

    with pytest.raises(ValueError, match="fuori misura"):
        ItalianDeadlineCalculator().calculate(date(2026, 1, 1), 10**12)
    with pytest.raises(ValueError, match="fuori misura"):
        ItalianDeadlineCalculator().calculate_template(date(2026, 1, 1), DEFAULT_TEMPLATES[0], overrides={"base_value": 10**12})


def test_termini_processuali_durata_personalizzata_enorme():
    from pct.strumenti_legali import GestioneStrumentiLegali

    with pytest.raises(ValueError, match="fuori misura"):
        GestioneStrumentiLegali().calcola_termini_processuali({"term_modello": "CIV_APPELLO_BREVE", "term_data_evento": "2026-01-10",
                                                              "term_valore_personalizzato": "999999999999"})


@pytest.mark.parametrize(("tool", "dati"), [
    ("impugnazione_licenziamento", {"lic_imp_data_comunicazione": "9999-12-01"}),
    ("revoca_dimissioni", {"dim_data_trasmissione": "9999-12-30"}),
    ("deposito_ricorso_cassazione", {"cass_dep_notifica_1": "9999-12-30"}),
    ("controricorso_cassazione", {"cass_contr_notifica": "9999-12-30"}),
    ("revocatoria_ordinaria", {"rev_data_atto": "9999-12-30"}),
])
def test_date_al_limite_del_calendario_danno_un_errore_chiaro(tool, dati):
    with pytest.raises(ValueError):
        _calcola(tool, dati)
