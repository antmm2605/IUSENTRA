"""«Calcola il termine di 30 giorni dal 15/12/2026»: calcolo immediato (art. 155 c.p.c., l. 742/1969), mai la ricerca.

Collaudo in chat del 07/12/2026 (F01): la domanda finiva nel percorso generico e arrivava al limite di 60 secondi.
"""
from __future__ import annotations

import pytest

from lex.risposte_certe import risposta_certa, risposta_termine_generico


@pytest.mark.parametrize("domanda,attesa", [
    ("Calcola il termine di 30 giorni dal 15/12/2026", "14/01/2027"),
    ("Calcola 60 giorni dal 01/06/2026", "31/07/2026"),
    ("Termine di 6 mesi dal 31/08/2026", "01/03/2027"),          # 28/02/2027 è domenica: proroga al lunedì
    ("Termine di 20 giorni prima del 10/03/2027: quando scade?", "18/02/2027"),
    ("Termine di 17 giorni prima del 10/03/2027", "19/02/2027"),  # 21/02/2027 domenica: a ritroso si anticipa
])
def test_scadenza_calcolata(domanda, attesa):
    r = risposta_termine_generico(domanda)
    assert r is not None and r.tipo == "termine_generico"
    assert f"**{attesa}**" in r.testo.replace("lunedì ", "").replace("giovedì ", "").replace("venerdì ", "")


def test_periodo_che_tocca_agosto_da_i_due_risultati():
    r = risposta_termine_generico("Calcola il termine di 30 giorni dal 20/07/2026")
    assert "sospensione feriale" in r.testo and "21/09/2026" in r.testo and "19/08/2026" in r.testo
    assert any("742" in f["url"] for f in r.fonti) and any("art155" in f["url"] for f in r.fonti)


def test_risposta_certa_usa_il_calcolo_generico():
    r = risposta_certa("Calcola il termine di 30 giorni dal 15/12/2026")
    assert r is not None and r.tipo == "termine_generico"


@pytest.mark.parametrize("domanda", [
    "Entro quando devo proporre appello contro la sentenza notificata il 05/11/2026?",
    "Quanti giorni ha il convenuto per costituirsi?",
])
def test_termini_di_un_atto_restano_ai_loro_calcoli(domanda):
    assert risposta_termine_generico(domanda) is None
