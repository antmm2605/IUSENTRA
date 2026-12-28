"""Le battute di una telefonata che non chiedono niente allo studio né alla legge (27/12/2026).

«Ho capito», «e quindi?», «lei che cosa ne pensa?», «può parlare più piano?», «che bella giornata»: nelle prove a voce
finivano a Lex AI, che dopo quindici secondi rispondeva «su questo non ho fonti». Una persona risponde subito.
"""
from __future__ import annotations

import re

_PREMESSA = r"(?:(?:ok|va bene|d accordo|perfetto|bene|si|no|ah|eh|allora|beh|mi scusi|scusi|scusa|lex|avvocato|per favore|ma|e|quindi|dunque|lei|tu) ){0,4}"
_CODA = r"(?: (?:grazie|lex|per favore|cortesemente|allora|adesso|ora|bene|un po|pero|davvero)){0,4}"


def _forma(testo: str) -> re.Pattern[str]:
    return re.compile(_PREMESSA + f"(?:{testo})" + _CODA)


_RITMO = _forma(
    r"(?:(?:puo|puoi|potrebbe|potresti|riesce a|riesci a) )?(?:parlare|parli|parla|andare|vada|vai|leggere|legga|dire|dirlo)?(?: (?:un po|un poco))?"
    r" ?(?:piu (?:piano|lentamente|lento|adagio|veloce|velocemente|in fretta)|con (?:piu )?calma)"
    # «Parlare» sentito male («può giocare più piano»): la richiesta è la stessa.
    r"|(?:puo|puoi|potrebbe|potresti) [a-z]{3,12} (?:un po )?piu (?:piano|lentamente|adagio)"
    r"|(?:va|vai|parla|sta andando) troppo (?:veloce|in fretta|piano|lentamente|lento)")
_VOLUME = _forma(
    r"(?:(?:puo|puoi|potrebbe|potresti) )?(?:parlare|parli|parla|alzare|alzi)?(?: (?:un po|un poco))? ?(?:piu forte|il volume|piu ad alta voce)"
    r"|(?:la|ti) sento (?:poco|male|piano|a scatti)|non (?:la|ti|si) (?:sento|sente)(?: bene| niente)?")
_PRESA_D_ATTO = _forma(
    r"(?:ho |abbiamo )?capito(?: tutto)?|(?:tutto |e )?(?:chiaro|chiarissimo)|ricevuto|interessante|non lo sapevo|lo sapevo|lo immaginavo|come immaginavo"
    r"|(?:ci (?:penso|rifletto|penser[oa]|riflettero)(?: su| sopra| un po| un attimo)?|vedo|vediamo|valuto|ne parlo (?:con|in) .{2,40})"
    r"|(?:va bene|d accordo|perfetto|bene) cosi|(?:mi )?ha convint[oa]|ho preso nota|me lo segno")
_SEGUITO = _forma(
    r"(?:e )?quindi|(?:e )?allora|in che senso|cioe|(?:e )?dunque|che (?:cosa )?(?:ne pensa|ne pensi|mi consiglia|mi consigli|mi suggerisce)"
    r"|cosa (?:ne pensa|ne pensi|mi consiglia|mi consigli|mi suggerisce)|(?:lei|tu) (?:che )?(?:cosa )?(?:ne pensa|ne pensi|mi consiglia|farebbe|faresti)"
    r"|(?:lei |tu )?(?:che )?cosa farebbe|(?:e )?(?:in )?(?:pratica|concreto)|mi spieghi meglio|spiegami meglio|puo spiegarmi meglio")
#: Dopo una risposta di legge «che cosa devo fare?» chiede i passi, non gli impegni di oggi.
_PASSI = _forma(r"(?:e )?(?:che (?:cosa )?|cosa )?(?:devo|dovrei|posso|conviene|mi conviene) fare|come (?:mi muovo|devo muovermi|procedo|si procede)|da dove comincio|che faccio")
_TEMPO = _forma(r"(?:che|oggi e una) (?:bella|brutta) giornata|che (?:bel|brutto) tempo|(?:che|fa) (?:un )?(?:gran )?(?:caldo|freddo)(?: oggi)?|piove(?: ancora)?")
_FATICA = _forma(r"(?:sono|mi sento) (?:molto |un po |davvero )?(?:stanc[oa]|stressat[oa]|a pezzi|distrutt[oa]|esaust[oa])|che (?:stanchezza|fatica|giornata(?:ccia)?)|(?:e stata )?una giornata (?:pesante|lunga|difficile)")

LENTA = "La velocità della voce per ora non la posso cambiare."
VOLUME = "Il volume si regola dal dispositivo."
SOLO_ASCOLTO = "Mi dica pure, la ascolto."
DACCORDO = "Va bene. Se le serve altro, mi dica."
SENZA_ARGOMENTO = "Mi racconti prima di che cosa si tratta, anche con parole semplici."
DETTO_TUTTO = "Le ho detto l’essenziale. Se mi aggiunge un particolare del suo caso, posso essere più precisa."
GIORNATA = "Eh sì. Mi dica pure in che cosa posso esserle utile."
STANCHEZZA = "La capisco. Se vuole le tolgo qualcosa di mano: mi dica pure."
IL_RESTO = "leggimi il resto"


def risposta(frase: str, *, ultima: dict, resto: bool) -> tuple[str, str]:
    """(frase da dire subito, richiesta al posto di quella detta): al più una delle due non è vuota.

    ``frase`` è già normalizzata (minuscola, senza accenti né segni); ``ultima`` è l'ultima risposta detta, ``resto`` dice
    se Lex ha offerto di leggerne il seguito.
    """
    detta = (ultima or {}).get("voce") or ""
    if not frase or len(frase.split()) > 12:
        return "", ""
    if _RITMO.fullmatch(frase) or _VOLUME.fullmatch(frase):
        inizio = LENTA if _RITMO.fullmatch(frase) else VOLUME
        return f"{inizio} {'Le ripeto: ' + detta if detta else SOLO_ASCOLTO}", ""
    if _SEGUITO.fullmatch(frase) or (resto and _PASSI.fullmatch(frase)):
        if resto:
            return "", IL_RESTO
        return (DETTO_TUTTO if detta else SENZA_ARGOMENTO), ""
    if _PRESA_D_ATTO.fullmatch(frase):
        return DACCORDO, ""
    if _TEMPO.fullmatch(frase):
        return GIORNATA, ""
    return (STANCHEZZA, "") if _FATICA.fullmatch(frase) else ("", "")


__all__ = ["risposta", "IL_RESTO"]
