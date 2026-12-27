"""«Intende questo o quello?» «La prima.» La scelta detta a voce riprende la domanda di prima (26/12/2026)."""
from __future__ import annotations

import pytest

from web.services import lex_colloquio_scelte as scelte

RISPOSTA = ("**Serve una precisazione**\n- Dai fatti descritti non riconosco con certezza lo strumento.\n\n"
            "**Scegli una delle domande e rimandala**\n1. Che faccio? (strumento: preavviso di dimissioni)\n"
            "2. Che faccio? (strumento: disdetta dell'affitto)")
IN_SOSPESO = {"domanda": "Che faccio?", "nomi": ["preavviso di dimissioni", "disdetta dell'affitto"]}


def test_le_proposte_si_ricordano():
    assert scelte.proposte("Che faccio?", RISPOSTA) == IN_SOSPESO
    assert scelte.proposte("Che faccio?", "La caparra vale il doppio.") is None


@pytest.mark.parametrize("detto,nome", [
    ("La prima", "preavviso di dimissioni"), ("la seconda, grazie", "disdetta dell'affitto"),
    ("L'ultima", "disdetta dell'affitto"), ("Quella dell'affitto", "disdetta dell'affitto"),
    ("Parlo delle dimissioni", "preavviso di dimissioni"), ("affitto", "disdetta dell'affitto"),
])
def test_la_scelta_riprende_la_domanda(detto, nome):
    assert scelte.domanda_scelta(detto, IN_SOSPESO) == f"Che faccio? (strumento: {nome})"


def test_si_con_una_sola_proposta_e_quella():
    assert scelte.domanda_scelta("Sì, esatto", {"domanda": "Che faccio?", "nomi": ["caparra"]}).endswith("(strumento: caparra)")


def test_si_con_piu_proposte_chiede_quale():
    assert scelte.domanda_scelta("Sì", IN_SOSPESO) == "quale"
    assert "preavviso di dimissioni o disdetta dell'affitto" in scelte.richiama(IN_SOSPESO)


def test_nessuna_delle_due():
    assert scelte.domanda_scelta("No, nessuna delle due", IN_SOSPESO) == "no"
    assert scelte.domanda_scelta("Nessuna delle due", IN_SOSPESO) == "no"


@pytest.mark.parametrize("detto", [
    "Che udienze ho domani mattina?", "Quali impegni ho la prossima settimana e a che ora comincio lunedì?", "Buongiorno",
])
def test_una_domanda_nuova_non_e_una_scelta(detto):
    assert scelte.domanda_scelta(detto, IN_SOSPESO) == ""


def test_senza_proposte_in_sospeso_non_cambia_nulla():
    assert scelte.domanda_scelta("La prima", None) == ""


# ------------------------------------------- «nessuna di queste»: il particolare aggiunto si legge con la frase di prima
def test_dopo_nessuna_di_queste_la_frase_si_completa():
    sospeso = scelte.racconto_in_sospeso({"domanda": "Mi hanno rovinato la macchina.", "nomi": ["preavviso di dimissioni"]})
    assert sospeso["scartate"] and sospeso["domanda"] == "Mi hanno rovinato la macchina."
    assert scelte.racconto_completo("È stato il carrozziere", sospeso) == "Mi hanno rovinato la macchina. È stato il carrozziere"


@pytest.mark.parametrize("detto", ["Che impegni ho domani?", "Grazie", "Apri il fascicolo Rossi", "Quando ho udienza?"])
def test_se_si_chiede_altro_il_racconto_si_lascia(detto):
    assert scelte.racconto_completo(detto, {"domanda": "Mi hanno rovinato la macchina", "scartate": []}) == ""


def test_senza_un_racconto_in_sospeso_non_cambia_nulla():
    assert scelte.racconto_completo("È stato il carrozziere", None) == ""


def test_le_voci_rifiutate_non_tornano(monkeypatch):
    from lex.harness import decisione, vicini

    decisione._ultime.clear()
    monkeypatch.setattr(vicini, "embed", lambda *a, **k: [[1.0]])
    monkeypatch.setattr(decisione, "probabilita", lambda letture: [("cons_volo", 0.6), ("vj_treno_ritardo", 0.3), ("vz_bagaglio", 0.1)])
    monkeypatch.setattr(decisione, "simili", lambda lettura, voci: [[] for _ in voci])
    assert decisione.decidi("Siamo arrivati tardi").regola == "cons_volo"
    with decisione.senza(["cons_volo"]):
        dopo = decisione.decidi("Siamo arrivati tardi")
        assert dopo.regola == "vj_treno_ritardo" and dopo.certezza == pytest.approx(0.75)
    assert decisione.decidi("Siamo arrivati tardi").regola == "cons_volo"
    decisione._ultime.clear()


def test_la_scelta_sullo_schermo_e_breve_e_senza_la_domanda_ripetuta():
    """Prova a voce del 27/12/2026: il pannello ripeteva tre volte la domanda con «(strumento: …)» accanto."""
    scritto = scelte.scritta(scelte.proposte("Vicino e tetto", RISPOSTA))
    assert scritto.startswith("Intende:\n1. ") and "\n2. " in scritto
    assert "strumento" not in scritto and "Vicino e tetto" not in scritto
    assert "«la prima»" in scritto and "«nessuna di queste»" in scritto


@pytest.mark.parametrize("detto,a_vuoto", [
    ("La prima.", True), ("Il secondo", True), ("Nessuna di queste.", True), ("Quella lì", True),
    ("La prima casa si può pignorare?", False), ("Prima udienza", False), ("Grazie", False),
])
def test_una_scelta_senza_proposte_si_dice_subito(detto, a_vuoto):
    """Prova a voce del 27/12/2026: «La prima» detta a vuoto cercava per quaranta secondi la «prima casa»."""
    assert scelte.scelta_a_vuoto(detto, None) is a_vuoto
    assert scelte.scelta_a_vuoto(detto, {"domanda": "x", "nomi": ["a", "b"]}) is False


def test_dopo_nessuna_di_queste_il_compenso_non_si_unisce_al_racconto():
    assert scelte.racconto_completo("Quanto posso chiedere per un decreto ingiuntivo da 8.000 euro?",
                                    {"domanda": "Mio padre è stato dimesso", "scartate": []}) == ""
