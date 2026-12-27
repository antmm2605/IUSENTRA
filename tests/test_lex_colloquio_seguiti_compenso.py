"""Dopo il compenso dell'avvocato (D.M. 55/2014): «e con cassa forense e IVA?» parla ancora di quel calcolo (27/12/2026)."""
from __future__ import annotations

import pytest

from web.services import lex_colloquio_ponte as ponte
from web.services import lex_colloquio_studio as studio

ULTIMO = "calcola i compensi forensi; area=Civile di cognizione; procedimento=civile_monitorio; valore=50000"
DOPO = {"via_compensi": True, "ultimo_compenso": ULTIMO}


@pytest.fixture
def comandi(monkeypatch):
    chiesti = []
    monkeypatch.setattr(studio, "ponte_attivo", lambda: True)
    monkeypatch.setattr(studio, "_stato_dopo_lex_ai", lambda state, esito: {})
    monkeypatch.setattr(ponte, "chiedi_a_lex", lambda comando, *_: chiesti.append(comando) or ("detto", "detto", "Lex AI"))
    return chiesti


@pytest.mark.parametrize("seguito, atteso", [
    ("E con cassa forense e IVA?", ULTIMO),
    ("Quant'è in tutto?", ULTIMO),
    ("Con complessità alta", ULTIMO + "; complessità=alta"),
])
def test_il_seguito_ridice_lo_stesso_calcolo(comandi, seguito, atteso):
    esito = studio._turno_compensi(seguito, dict(DOPO), [], "")
    assert esito[0] == "detto" and comandi == [atteso]
    assert studio._segue_il_compenso(seguito, DOPO)


@pytest.mark.parametrize("domanda, state", [
    ("E con cassa forense e IVA?", {}),                                              # nessun compenso prima
    ("Mio marito ha svuotato il conto, posso chiedere i soldi?", DOPO),              # un'altra questione
])
def test_senza_un_compenso_prima_non_e_un_seguito(domanda, state):
    assert not studio._segue_il_compenso(domanda, state)


def test_con_cassa_e_iva_si_dice_soltanto_il_totale():
    from web.services.lex_colloquio_operazioni import solo_totale

    detto = ("Secondo i parametri forensi, il compenso è di € 652,05, spese generali comprese; "
             "con CPA e IVA il totale è € 827,32. Sono i valori medi: posso ricalcolarlo con un’altra complessità.")
    assert solo_totale(detto) == "Con cassa forense e IVA il totale è € 827,32."
    assert solo_totale("Qual è il valore della causa?") == "Qual è il valore della causa?"


def test_chiedere_il_proprio_compenso_non_e_una_questione_di_legge(comandi):
    """Prova a voce del 27/12/2026: rispondeva con la regola sui compensi invece che con l'importo."""
    from lex.ambito_domande import chiede_il_proprio_compenso

    domanda = "Quanto posso chiedere per un decreto ingiuntivo da 8.000 euro?"
    assert chiede_il_proprio_compenso(domanda)
    assert studio._turno_compensi(domanda, {}, [], "")[0] == "detto"
    assert "procedimento=civile_monitorio" in comandi[0] and "valore=8000" in comandi[0]


@pytest.mark.parametrize("domanda, state", [
    ("Quanto posso chiedere per un decreto ingiuntivo da 8.000 euro?", {}),
    ("E con cassa forense e IVA?", DOPO),
    ("Il valore è di 8.000 euro", {"compensi": "compenso per un decreto ingiuntivo"}),
])
def test_il_modello_non_riformula_la_domanda_sul_compenso(domanda, state):
    """Telefonata del 27/12/2026: il modello la riscriveva come «scadenze della settimana» e Lex leggeva l'agenda."""
    from web.services import lex_segretaria

    assert not studio._da_capire(domanda, dict(state), lex_segretaria)
