"""Apre da Lex gli strumenti documentali del catalogo, con i loro input originali."""
from __future__ import annotations

import re
from functools import lru_cache

from lex.strumenti.estrazione import normalizza

_RICHIESTE = {
    "impronta_documenti": re.compile(
        r"(?:confronta(?:mi)? (?:le )?impronte dei documenti|confronta(?:mi)? (?:i )?(?:due )?(?:file|documenti) "
        r"(?:byte per byte|per impronta)|(?:calcola|verifica) (?:l')?(?:impronta|sha-?256) (?:di|del|dei) .+)"
    ),
    "confronta_testi": re.compile(
        r"confronta(?:mi)? (?:(?:i )?(?:due )?testi|(?:le )?(?:due )?versioni (?:di un|del) testo)"
    ),
    "ocr_documento_word": re.compile(
        r"(?:(?:l')?ocr|(?:esegui|avvia) (?:l')?ocr(?: (?:del|della|sul|sulla) .+)?|"
        r"riconosci (?:il )?testo (?:di|del|della|dalla) .+|"
        r"(?:converti (?:una |la )?)?scansione in (?:word|pdf(?: ricercabile)?))"
    ),
}
_ISTRUZIONI = {
    "impronta_documenti": "Scegli il documento di riferimento e, per il confronto, il secondo file nel pannello. I file restano sul dispositivo.",
    "confronta_testi": "Incolla nel pannello la versione precedente e quella nuova. Il confronto delle righe avviene sul dispositivo.",
    "ocr_documento_word": "Seleziona la scansione nel pannello, rivedi il testo riconosciuto e scegli il formato di esportazione.",
}


@lru_cache(maxsize=1)
def _strumenti() -> tuple[tuple[str, str], ...]:
    from pct.strumenti_legali import GestioneStrumentiLegali

    return tuple(
        (voce["id"], voce["title"]) for voce in GestioneStrumentiLegali.catalogo_moduli()
        if voce["id"] in _RICHIESTE and voce.get("componente")
    )


def strumento_richiesto(domanda: str) -> tuple[str, str, str] | None:
    testo = normalizza(domanda).strip().rstrip(".?!").rstrip()
    testo = re.sub(r"^(?:(?:apri|usa) (?:lo strumento )?|(?:vorrei|voglio) )", "", testo)
    if not testo:
        return None
    for ident, titolo in _strumenti():
        if _RICHIESTE[ident].fullmatch(testo) or testo == normalizza(titolo):
            return titolo, f"/strumenti-legali/?tool={ident}", _ISTRUZIONI[ident]
    return None
