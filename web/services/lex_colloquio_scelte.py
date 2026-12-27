"""La scelta detta a voce dopo «Intende questo o quello?» (26/12/2026).

Quando Lex AI non riconosce con certezza l'argomento propone due o tre voci. Al telefono si risponde «la prima», «sì»,
«quella del testamento»: qui la risposta diventa la domanda di prima con la voce scelta, nella forma che il motore
giuridico riconosce («… (strumento: nome)»). Se la risposta è una domanda nuova, la scelta in sospeso si lascia cadere.
"""
from __future__ import annotations

import re

from lex.ambito_domande import piano

_VOCE = re.compile(r"\(strumento:\s*((?:[^()]|\([^()]*\))+)\)")
_SI = re.compile(r"(?:si|esatto|certo|giusto|proprio quell[oa]|quell[oa]|ok|va bene|confermo)(?: (?:grazie|si|esatto|quell[oa]|proprio quell[oa]))?")
_NO = re.compile(r"(?:no )*(?:no|niente|nessun[oa](?: (?:dei|delle|di) (?:due|tre|quest[ei]))?|ne l una ne l altra|un altra cosa)(?: grazie)?")
_ORDINE = ((re.compile(r"\b(?:prim[oa]|uno|1)\b"), 0), (re.compile(r"\b(?:second[oa]|due|2)\b"), 1),
           (re.compile(r"\b(?:terz[oa]|tre|3)\b"), 2), (re.compile(r"\bultim[oa]\b"), -1))
_VUOTE = frozenset("della dello delle degli dalla quella quello questa questo intendo intendevo parlo riguarda voglio "
                   "sapere caso cosa come sono senza dopo prima contro".split())
PAROLE_MASSIME = 9


def proposte(domanda: str, risposta: str) -> dict | None:
    """La scelta in sospeso da ricordare: la domanda e i nomi proposti, se la risposta di Lex AI ne propone."""
    nomi = list(dict.fromkeys(n.strip() for n in _VOCE.findall(risposta or "")))
    return {"domanda": domanda[:300], "nomi": nomi[:3]} if nomi and "Serve una precisazione" in risposta else None


def scritta(in_sospeso: dict) -> str:
    """La scelta sul pannello della chiamata: i nomi numerati e come si risponde, senza ripetere la domanda detta."""
    righe = "\n".join(f"{k}. {nome}" for k, nome in enumerate(in_sospeso["nomi"], 1))
    return f"Intende:\n{righe}\nRisponda «la prima», «la seconda»… oppure «nessuna di queste»."


def _radici(testo: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z]{4,}", piano(testo)) if w not in _VUOTE}


def _per_parole(detto: str, nomi: list[str]) -> str:
    """Il nome che ha più parole in comune con la risposta, se è uno solo."""
    mie = _radici(detto)
    punti = [len(mie & _radici(n)) for n in nomi]
    migliore = max(punti, default=0)
    return nomi[punti.index(migliore)] if migliore and punti.count(migliore) == 1 else ""


def domanda_scelta(risposta: str, in_sospeso: dict | None) -> str:
    """La domanda completa della voce scelta; "" se la risposta non sceglie; "no" se rifiuta le proposte;
    "quale" se dice sì senza dire quale."""
    nomi = list((in_sospeso or {}).get("nomi") or [])
    detto = piano(risposta)
    if not nomi or not detto or len(detto.split()) > PAROLE_MASSIME:
        return ""
    if _NO.fullmatch(detto):
        return "no"
    scelto = ""
    if _SI.fullmatch(detto):
        if len(nomi) > 1:
            return "quale"
        scelto = nomi[0]
    else:
        scelto = _per_parole(detto, nomi)
        posizione = next((i for forma, i in _ORDINE if forma.search(detto)), None)
        if not scelto and posizione is not None and posizione < len(nomi) and len(detto.split()) <= 4:
            scelto = nomi[posizione]
    return f"{in_sospeso['domanda']} (strumento: {scelto})" if scelto else ""


def richiama(in_sospeso: dict) -> str:
    """«Sì» detto davanti a più proposte: Lex richiede quale."""
    return "Mi dica quale: " + " o ".join(in_sospeso["nomi"]) + "?"


# «La prima», «nessuna di queste» detti quando Lex non ha proposto niente (prova a voce del 27/12/2026: la frase finiva
# in una ricerca di quaranta secondi sulla prima casa).
_SCELTA_A_VUOTO = re.compile(r"(?:(?:la|il|l|quella|quello|i|e) )?(?:prim[oa]|second[oa]|terz[oa]|ultim[oa])(?: (?:grazie|scelta|opzione))?"
                             r"|nessun[oa](?: (?:dei|delle|di) (?:due|tre|quest[ei]))?|quell[oa](?: li| la)?")
A_VUOTO = "Adesso non le ho proposto una scelta. Mi dica in due parole che cosa le serve."


def scelta_a_vuoto(detto: str, in_sospeso: dict | None) -> bool:
    return not in_sospeso and bool(_SCELTA_A_VUOTO.fullmatch(piano(detto)))


NESSUNA = "Va bene. Mi aggiunga un particolare o me lo racconti con altre parole, e cerco la regola giusta."


def racconto_in_sospeso(proposte_rifiutate: dict) -> dict:
    """Dopo «nessuna di queste»: la frase di prima e le voci rifiutate, da leggere insieme a quello che si dirà ora."""
    from lex.harness.significato import strumento_indicato

    regole = [strumento_indicato(f"Mi serve (strumento: {n})") for n in proposte_rifiutate["nomi"]]
    return {"domanda": proposte_rifiutate["domanda"], "scartate": [r for r in regole if r]}


def racconto_completo(frase: str, in_sospeso: dict | None) -> str:
    """La frase di prima con il particolare aggiunto adesso; "" se ora si chiede altro (agenda, pratiche, una battuta)."""
    from lex.ambito_domande import chiede_allo_studio, chiede_il_proprio_compenso

    if not in_sospeso or not piano(frase) or chiede_allo_studio(frase) or chiede_il_proprio_compenso(frase):
        return ""
    return f"{in_sospeso['domanda'].rstrip(' .?!')}. {frase}"[:400]
