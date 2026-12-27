"""Ogni importo del tariffario confrontato con le tabelle pubblicate in Gazzetta (D.M. 147/2022)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pct.tariffario import Fase, Grado, Materia, _snapshot_table, calcola_compenso
from pct.tariffario_catalogo import tariffario_scaglioni_rows

FONTE = Path(__file__).resolve().parents[1] / "docs/specs/ministero/fonti_ufficiali/2026-12-27/dm147_2022_tabelle.json"
UFFICIALI = json.loads(FONTE.read_text(encoding="utf-8"))["tabelle"]
CODICI = {"20-bis": "A20-BIS", "25-bis": "A27"}
# La fase cautelare monocratica (tabelle 21 e 22) spetta solo per attività ulteriori rispetto
# all'istanza: il tariffario non la propone.
NON_PROPOSTE = "monocratica"


def _codice(numero: str) -> str:
    return CODICI.get(numero, f"A{numero}")


def _attesi(numero: str) -> dict[float, list[float]]:
    tabella = UFFICIALI[numero]
    righe = [riga["importi"] for riga in tabella["righe"] if NON_PROPOSTE not in riga["voce"].replace("- ", "")]
    return {limite: sorted(riga[i] for riga in righe) for i, limite in enumerate(tabella["fino_a"])}


@pytest.mark.parametrize("numero", sorted(UFFICIALI))
def test_scaglioni_e_importi_coincidono_con_la_gazzetta(numero):
    calcolo = _snapshot_table(_codice(numero))
    catalogo = [riga for riga in tariffario_scaglioni_rows() if riga["table_code"] == _codice(numero)]
    da = 0.0
    for limite, importi in _attesi(numero).items():
        scaglione = next(s for s in calcolo if limite <= s.valore_a)
        # Le prime colonne possono essere spezzate, mai spostate: stessa fascia, stessi importi.
        assert sorted(fase.base for fase in scaglione.fasi.values()) == importi, (numero, limite)
        assert scaglione.valore_da >= da
        righe = [riga for riga in catalogo if riga["value_to"] == scaglione.valore_a or
                 (riga["value_to"] is None and scaglione.valore_a == float("inf"))]
        assert sorted(riga["base_amount"] for riga in righe) == importi, (numero, limite)
        da = limite if limite < 520000 else da


@pytest.mark.parametrize("profilo,valore,atteso", [
    ("civile_monitorio", 1000, 473), ("civile_monitorio", 8000, 567), ("civile_monitorio", 26000, 567),
    ("civile_monitorio", 30000, 1370), ("civile_monitorio", 100000, 2242), ("civile_monitorio", 400000, 4394),
    ("esecuzione_precetto", 8000, 236), ("esecuzione_precetto", 30000, 331),
])
def test_decreto_ingiuntivo_e_precetto(profilo, valore, atteso):
    esito = calcola_compenso(Materia.CIVILE_COGN, Grado.TRIBUNALE, valore, [Fase.STUDIO], profile_code=profilo)
    assert esito.totale_base == atteso


@pytest.mark.parametrize("materia,valore,atteso", [
    (Materia.ARBITRATO, 8000, 1701), (Materia.ARBITRATO, 100000, 7439),
    (Materia.AFFARI_IPOTECARI, 30000, 709), (Materia.CRISI_IMPRESA, 30000, 1470),
])
def test_compensi_unici_seguono_il_valore(materia, valore, atteso):
    esito = calcola_compenso(materia, Grado.FUORI_GIUDIZIO, valore, [Fase.STUDIO])
    assert esito.totale_base == atteso
