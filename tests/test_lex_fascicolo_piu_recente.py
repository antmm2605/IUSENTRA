"""«Il fascicolo più recente»: si risolve con quello aperto per ultimo fra i visibili (collaudo in chat 07/12/2026,
F12, F13, F15: «non ho trovato un fascicolo visibile» con 320 fascicoli in archivio)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from lex.fascicolo_accesso import chiede_il_piu_recente, e_il_piu_recente, fascicoli_per_riferimento, piu_recenti


def _f(ident, apertura, creato="2026-01-01T00:00:00", cliente=""):
    return SimpleNamespace(id=ident, numero=ident, titolo=f"Fascicolo {ident}", rg_completo="", id_cliente=cliente,
                           data_apertura=apertura, creato_il=creato)


class _Gestore:
    def __init__(self, righe):
        self.righe = righe

    def tutti(self, archiviati=False):
        return list(self.righe)

    def get(self, ident):
        return next((r for r in self.righe if r.id == ident), None)


@pytest.mark.parametrize("riferimento", ["più recente", "il fascicolo più recente dello studio", "ultimo fascicolo",
                                         "ultima pratica aperta", "aperto per ultimo"])
def test_riferimento_al_piu_recente(riferimento):
    from pct.template_atti_lex_service import normalize_text

    assert e_il_piu_recente(normalize_text(riferimento))


def test_il_piu_recente_e_quello_aperto_per_ultimo_fra_i_visibili():
    righe = [_f("A", "2026-03-01"), _f("B", "2026-11-20", cliente="nascosto"), _f("C", "2026-11-10"),
             _f("D", "2026-11-10", creato="2026-11-10T18:00:00")]
    trovati = fascicoli_per_riferimento(_Gestore(righe), "più recente", visibilita=lambda f: f.id_cliente != "nascosto")
    assert [f.id for f in trovati] == ["D"]
    assert [f.id for f in piu_recenti(righe)][:2] == ["B", "D"]


def test_un_titolo_resta_una_ricerca_per_titolo():
    righe = [_f("A", "2026-03-01"), _f("C", "2026-11-10")]
    assert fascicoli_per_riferimento(_Gestore(righe), "A", visibilita=lambda f: True)[0].id == "A"
    assert not e_il_piu_recente("rossi")


@pytest.mark.parametrize("domanda,attesa", [
    ("Cerca il fascicolo più recente dello studio", True),
    ("Qual è l'ultimo fascicolo aperto?", True),
    ("più recente", True),
    ("Cerca il fascicolo Rossi", False),
    ("Giurisprudenza più recente sulla custodia", False),
])
def test_domanda_che_chiede_il_piu_recente(domanda, attesa):
    assert chiede_il_piu_recente(domanda) is attesa
