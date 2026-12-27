"""Colonne di valore delle tabelle dei compensi che non partono da € 1.100.

Base normativa: tabelle allegate al D.M. 55/2014, sostituite dal D.M. 147/2022 (Gazzetta
Ufficiale n. 236 dell'8 ottobre 2022, atto 22G00157), lette il 27/12/2026. Quasi tutte le
tabelle hanno sei colonne, la prima fino a € 1.100. Fanno eccezione:

- tabella 6 (precetto), 8 (procedimenti monitori) e 9 (istruzione preventiva): cinque
  colonne, la prima fino a € 5.200;
- tabella 26 (arbitrato): quattro colonne, la prima fino a € 26.000.

Leggerle con le sei colonne comuni sposta ogni importo di uno scaglione: per un decreto
ingiuntivo da € 8.000 si ottenevano € 1.370 al posto di € 567.
"""

from __future__ import annotations

OLTRE = (520000.0, float("inf"), "Oltre € 520.000")

_CINQUE_COLONNE = (
    (0.0, 5200.0, "Fino a € 5.200"),
    (5200.0, 26000.0, "Da € 5.200 a € 26.000"),
    (26000.0, 52000.0, "Da € 26.000 a € 52.000"),
    (52000.0, 260000.0, "Da € 52.000 a € 260.000"),
    (260000.0, 520000.0, "Da € 260.000 a € 520.000"),
)
_QUATTRO_COLONNE = (
    (0.0, 26000.0, "Fino a € 26.000"),
    (26000.0, 52000.0, "Da € 26.000 a € 52.000"),
    (52000.0, 260000.0, "Da € 52.000 a € 260.000"),
    (260000.0, 520000.0, "Da € 260.000 a € 520.000"),
)

COLONNE_PARTICOLARI = {
    "A6": _CINQUE_COLONNE,
    "A8": _CINQUE_COLONNE,
    "A9": _CINQUE_COLONNE,
    "A26": _QUATTRO_COLONNE,
}


def colonne_particolari(table_code: str) -> list[tuple[int, float, float, str]]:
    """Colonne (posizione nei dati, da, a, etichetta) della tabella, o lista vuota se usa quelle comuni.

    Oltre € 520.000 si parte dall'ultima colonna, come per le altre tabelle (art. 6 D.M. 55/2014).
    """
    colonne = COLONNE_PARTICOLARI.get(table_code)
    if not colonne:
        return []
    return [(posizione, *colonna) for posizione, colonna in enumerate(colonne)] + [(len(colonne) - 1, *OLTRE)]
