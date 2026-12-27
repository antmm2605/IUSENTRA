"""Stato del riconoscimento di Lex: se il modello di decisione c'è e se la modalità richiesta può lavorare.

La modalità predefinita (R) usa le regole e il modello di decisione (decisione.py), che legge la frase con il servizio di
embedding. La modalità S, a richiesta, usa anche i vicini: senza l'indice dei vicini (lex/harness/vicini.py) la modalità S torna da sola alle regole: niente scelte «prima il
lato», niente risposta pronta con le alternative. Il controllo legge solo i file (nessuna chiamata di rete) e si usa
nello stato di Lex (/api/assistente/stato), all'avvio e da ``scripts/installa_indice_vicini.py --stato``.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)
_SEGNALATO = False


def _indice(cartella: str, file: tuple[str, ...]) -> dict[str, Any]:
    if not cartella:
        return {"presente": False, "cartella": "", "motivo": "nessuna cartella con l'indice (variabile o cartella dati)"}
    c = Path(cartella)
    mancanti = [f for f in file if not (c / f).is_file()]
    if mancanti:
        return {"presente": False, "cartella": cartella, "motivo": "mancano " + ", ".join(mancanti)}
    stato: dict[str, Any] = {"presente": True, "cartella": cartella}
    try:
        versione = json.loads((c / "versione.json").read_text(encoding="utf-8"))
        stato.update({k: versione.get(k) for k in ("impronta", "vettori", "installato_il", "modello_embedding", "sorgente_del")})
    except (OSError, ValueError):
        stato["versione"] = "non dichiarata (indice non installato con scripts/installa_indice_vicini.py)"
    return stato


def stato_riconoscimento() -> dict[str, Any]:
    """Modalità richiesta e modalità effettiva, con lo stato dei due indici e del servizio di embedding configurato."""
    from . import decisione, vicini, wiki
    from .riconoscimento import variante_attiva

    richiesta = variante_attiva()
    dei_vicini = _indice(vicini.cartella_indice(), ("vettori.npy", "etichette.json"))
    delle_schede = _indice(wiki.cartella_indice(), ("vettori.npy", "schede.json"))
    effettiva = richiesta if richiesta != "S" or dei_vicini["presente"] else "R"
    modello = decisione.presente()
    pronto = effettiva == richiesta and (richiesta != "R" or modello)
    return {
        "pronto": pronto, "modalita_richiesta": richiesta, "modalita_effettiva": effettiva,
        "modello_decisione": modello, "indice_vicini": dei_vicini, "indice_schede": delle_schede, "servizio_embedding": vicini.url(),
        "messaggio": ("Riconoscimento dello strumento completo (modalità S)." if pronto and richiesta == "S" else
                      "Riconoscimento con le regole e il modello di decisione." if pronto and richiesta == "R" else
                      f"Riconoscimento con la modalità {effettiva}." if pronto else
                      "Modello di decisione non installato: Lex usa le sole regole." if richiesta == "R" else
                      "Indice dei vicini non installato: Lex usa le sole regole, senza scelte «prima il lato» e senza "
                      "risposta pronta con le alternative. Installare con scripts/installa_indice_vicini.py."),
    }


def segnala_se_manca() -> dict[str, Any]:
    """Scrive una volta nel log se manca il modello di decisione o l'indice della modalità S; restituisce lo stato."""
    global _SEGNALATO
    stato = stato_riconoscimento()
    if not stato["pronto"] and not _SEGNALATO:
        _SEGNALATO = True
        _log.warning("Lex: %s", stato["messaggio"])
    return stato
