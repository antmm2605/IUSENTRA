"""Esporta il dizionario della voce giuridica per il browser: una sola fonte di verità.

Il file ``web/static/js/lex-tts/dizionario-giuridico.js`` è generato da ``dizionario.json`` e non si modifica a
mano. Lo leggono ``lex-tts/legal-speech-normalizer.js`` (lettura ad alta voce della chat) e ``voceGiuridica`` del
colloquio: nel browser non resta nessun elenco di sigle scritto a parte.

    python -m lex.voce_giuridica.esporta           # rigenera il file
    python -m lex.voce_giuridica.esporta --check   # fallisce se il file non è allineato al dizionario
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from lex.voce_giuridica import dizionario

DESTINAZIONE = Path(__file__).resolve().parents[2] / "web" / "static" / "js" / "lex-tts" / "dizionario-giuridico.js"
_INIZIO_PAROLA = r"(^|[^\wÀ-ÿ.])"  # il browser non deve dipendere dal «lookbehind»: il confine è un gruppo che si riscrive


def dati_per_il_browser() -> dict:
    """Voci del dizionario nella forma che legge il browser, nello stesso ordine usato dal server."""
    forme = []
    for voce in dizionario.voci():
        for forma in voce.scritto:
            a_inizio_parola, corpo, dopo = dizionario.parti_regola(forma, voce)
            forme.append((len(forma), {"r": (_INIZIO_PAROLA if a_inizio_parola else "()") + "(" + corpo + ")" + dopo,
                                       "i": not voce.maiuscole_esatte, "d": voce.detto, "f": voce.fine_frase}))
    forme.sort(key=lambda f: -f[0])
    dati = dizionario.carica()
    return {
        "versione": dati["versione"],
        "sigle": [forma for _, forma in forme],
        "latino": [[voce["scritto"], voce["detto"]] for voce in dizionario.latino()],
        "suffissi": dizionario.suffissi(),
        "sezioni": dizionario.sezioni(),
        "preposizioni": dizionario.preposizioni(),
        "lettere": dizionario.lettere(),
        "non_letti": dizionario.non_letti(),
    }


def contenuto() -> str:
    corpo = json.dumps(dati_per_il_browser(), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return ("/* Generato da lex/voce_giuridica/esporta.py a partire da lex/voce_giuridica/dizionario.json.\n"
            "   Non modificare a mano: python -m lex.voce_giuridica.esporta */\n"
            "(function (root) {\n  'use strict';\n  root.IusentraDizionarioGiuridico = " + corpo + ";\n"
            "})(typeof globalThis !== 'undefined' ? globalThis : this);\n")


def allineato() -> bool:
    return DESTINAZIONE.is_file() and DESTINAZIONE.read_text(encoding="utf-8") == contenuto()


def main(argomenti: list[str]) -> int:
    if "--check" in argomenti:
        if allineato():
            return 0
        print("Il dizionario per il browser non è allineato: python -m lex.voce_giuridica.esporta", file=sys.stderr)
        return 1
    DESTINAZIONE.write_text(contenuto(), encoding="utf-8")
    print(f"Scritto {DESTINAZIONE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
