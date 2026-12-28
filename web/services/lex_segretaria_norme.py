"""Lettura a voce di un articolo o di un comma dal testo ufficiale che usa la chat di Lex AI.

«Leggimi l'articolo 2043 del codice civile», «leggimi il comma 2 dell'articolo 5 del decreto legislativo 28
del 2010». Il testo è quello dell'archivio Normattiva di IUSENTRA restituito dal gestore certo di Lex AI
(``lex/testi_ufficiali.risposta_articolo``): qui non si cerca e non si riscrive nulla. Se l'archivio non ha
il testo, lo si dice e si lascia il collegamento a Normattiva: una norma non si ricostruisce a memoria.

Il comma si legge da solo soltanto quando il testo ha i commi numerati («1. … 2. …», leggi e decreti); nei
codici i commi non sono numerati e nell'archivio non sono separati: lì si legge l'articolo dall'inizio e lo si
dice. Le note di aggiornamento in calce non si leggono a voce; l'avviso di illegittimità costituzionale sì.

Base: principio delle fonti certe di Lex (``lex/guards``); testi vigenti di Normattiva (art. 5 e 10 delle
preleggi sulla pubblicazione degli atti: fa fede la fonte ufficiale, sempre citata nella risposta scritta).
"""
from __future__ import annotations

import re

from lex.voce_giuridica.suffissi import ALTERNATIVE

BLOCCO = 620
_ORDINALI = {"primo": 1, "secondo": 2, "terzo": 3, "quarto": 4, "quinto": 5, "sesto": 6, "settimo": 7, "ottavo": 8,
             "nono": 9, "decimo": 10, "undicesimo": 11, "dodicesimo": 12, "ultimo": -1}
_SUFFISSI = ALTERNATIVE
_COMMA = re.compile(rf"\b(?:(?:il|al|del) )?(?:(?:comma|co) (\d{{1,2}}|{'|'.join(_ORDINALI)})(?: ({_SUFFISSI}))?"
                    rf"|({'|'.join(_ORDINALI)}) comma)( (?:dell|del|dello)(?= (?:articolo|art)\b))?\b ?")
_CONTINUA = {"continua", "avanti", "prosegui", "vai avanti", "continua pure", "prosegua", "continui", "si continua", "il seguito"}
_NOTE = re.compile(r"\s-{5,}|\sAGGIORNAMENTO \(\d+\)")


def _richiesta(q: str) -> tuple[str, str, int, str] | None:
    """(domanda senza comma, citazione «articolo 183 c.p.c.», comma o 0, suffisso del comma) se si chiede di leggere un articolo."""
    from web.services.lex_colloquio_studio import Clarify
    from web.services.lex_lettura_norme import reference

    if not re.search(r"\b(?:articolo|art) \d+", q):
        return None
    comma, suffisso = 0, ""
    if m := _COMMA.search(q):
        detto = m[1] or m[3]
        comma = int(detto) if detto.isdigit() else _ORDINALI[detto]
        suffisso = m[2] or ""
        q = (q[:m.start()] + ("l " if m[4] else "") + q[m.end():]).strip()
        q = re.sub(r"\s+", " ", q)
    q = re.sub(r"^(?:(?:per favore|lex|senti|allora|mi puoi|puoi|potresti|vorrei che mi) )+", "", q)
    q = re.sub(r"^(?:leggere|leggermi|rileggimi|rileggi|leggimi il testo dell|leggi il testo dell|il testo dell|testo dell) ", "leggimi ", q)
    q = re.sub(r"^leggimi (?=art)", "leggimi l ", q)
    try:
        citazione, _chiave, _articolo = reference(q)
    except Clarify:
        return None
    # «art 2043 c.c.» (sigla detta o scritta) si dice e si scrive «articolo 2043 c.c.»: senza, la voce leggerebbe «art».
    citazione = re.sub(r"^art\.?(?=\s)", "articolo", citazione)
    return q, citazione, comma, suffisso


def _pulisci(corpo: str) -> str:
    """Testo dell'articolo senza note di aggiornamento in calce e senza i segni redazionali di Normattiva."""
    corpo = _NOTE.split(corpo, maxsplit=1)[0]
    corpo = corpo.replace("((", "").replace("))", "")
    corpo = re.sub(r"\s\(\d{1,4}[a-z]?\)(?=\s|$|[.,;])", "", corpo)
    return re.sub(r"\s+([.,;:])", r"\1", " ".join(corpo.split())).strip()


def articolo_da_risposta(grezzo: str) -> tuple[str, str, str]:
    """(intestazione, testo dell'articolo, collegamento alla fonte ufficiale) dalla risposta certa di Lex AI."""
    righe = (grezzo or "").splitlines()
    corpo = " ".join(r.lstrip("> ").strip() for r in righe if r.startswith(">"))
    intestazione = next((r for r in righe if r.strip() and not r.startswith(">")), "")
    intestazione = re.sub(r"\*\*", "", intestazione).split(":")[0].split(" — testo")[0].strip()
    fonte = re.search(r"https?://\S+", grezzo or "")
    return intestazione, _pulisci(corpo), (fonte[0].rstrip(".,)") if fonte else "")


def commi_numerati(testo: str) -> dict[str, str]:
    """I commi «1. … 2. …» di un articolo, solo se la numerazione parte da 1 ed è consecutiva; altrimenti vuoto."""
    testo = re.sub(rf"^Art\. ?\d+(?:[- ](?:{_SUFFISSI}))?\.\s*", "", testo)  # «Art. 1.» non è il comma 1
    inizio = re.search(r"(?:^|[\])]\s|\.\s)1\. (?=[A-ZÈÀ«\"])", testo)
    if not inizio:
        return {}
    coda = testo[inizio.end() - 3:]
    parti = re.split(rf"(?:(?<=[.;:)\]])|^)\s*(\d{{1,2}}(?:-(?:{_SUFFISSI}))?)\. (?=[A-ZÈÀ«\"(\[])", coda)
    commi: dict[str, str] = {}
    corrente, atteso = "", 1
    for numero, corpo in zip(parti[1::2], parti[2::2]):
        base, aggiunto = int(numero.split("-")[0]), "-" in numero
        if (not aggiunto and base == atteso) or (aggiunto and corrente and base == atteso - 1):
            corrente = numero
            commi[numero] = corpo.strip()
            if not aggiunto:
                atteso = base + 1
        elif corrente:  # un «1.» interno al testo (elenco, rinvio) resta nel comma in corso
            commi[corrente] += f" {numero}. {corpo.strip()}"
    return commi if "1" in commi else {}


def _blocco(testo: str, inizio: int) -> tuple[str, int]:
    fine = min(inizio + BLOCCO, len(testo))
    if fine < len(testo):
        taglio = max(testo.rfind(". ", inizio, fine), testo.rfind("; ", inizio, fine))
        fine = taglio + 1 if taglio > inizio + 200 else (testo.rfind(" ", inizio, fine) if testo.rfind(" ", inizio, fine) > inizio else fine)
    return testo[inizio:fine].strip(), fine


def turno_norma(question: str, state: dict, storia: list, opened: str):
    """(testo, fonte, stato) per la lettura di un articolo o di un comma; None se la richiesta non è questa."""
    from web.services.lex_colloquio_ponte import risposta_di_lex
    from web.services.lex_colloquio_studio import Clarify, norm

    q = norm(question)
    in_lettura = state.get("norma")
    accetta = isinstance(in_lettura, dict) and in_lettura.get("o") and q in {"si", "si grazie", "va bene", "certo", "d accordo",
                                                                             "legga pure", "si legga", "leggilo", "si leggilo"}
    if isinstance(in_lettura, dict) and (q in _CONTINUA or accetta):
        citazione, comma, suffisso, posizione = in_lettura["c"], in_lettura.get("k", 0), in_lettura.get("s", ""), in_lettura.get("p", 0)
        domanda = ""
    else:
        richiesta = _richiesta(q)
        if richiesta is None:
            return None
        domanda, citazione, comma, suffisso = richiesta
        posizione = 0
    esito = risposta_di_lex(f"Qual è il testo dell'{citazione}?", {}, "")
    resta = {k: v for k, v in state.items() if k in {"case", "client"}}
    if esito is None or not esito[0]:
        return ("In questo momento non riesco a consultare l’archivio normativo. Può riprovare tra poco oppure "
                "aprire Lex Normativa.", "", resta)
    from web.services.lex_voce_naturale import _OCCUPATO, _SOVRACCARICO

    if _SOVRACCARICO.search(esito[0]) or _OCCUPATO.search(esito[0]):
        # Archivio lento o occupato: non è «testo non trovato», e non si dice che la norma manca.
        return ("In questo momento l’archivio normativo è lento e ho interrotto la lettura. Me lo richiede tra un minuto?",
                "", resta)
    intestazione, testo, fonte = articolo_da_risposta(esito[0])
    if not testo and domanda and not comma:
        # Il testo ufficiale della chat non c'è: resta la lettura dell'archivio del colloquio (testo consolidato).
        from web.services.lex_lettura_norme import leggi

        try:
            return leggi(domanda, {k: v for k, v in state.items() if k not in {"lettura", "norma"}}, "")
        except Clarify:
            pass
        except Exception as exc:
            from flask import current_app

            current_app.logger.warning("Lettura dell'archivio del colloquio non riuscita (%s)", type(exc).__name__)
    if not testo:
        return (f"Nell’archivio non ho reperito il testo dell’{citazione} e non lo ricostruisco a memoria. "
                "Può consultarlo su Normattiva" + (f": {fonte}" if fonte else " o in Lex Normativa") + ".", "Normattiva", resta)
    premessa = ""
    if comma:
        commi = commi_numerati(testo)
        chiave = (list(commi)[-1] if comma == -1 else f"{comma}{'-' + suffisso if suffisso else ''}") if commi else ""
        if commi and chiave in commi:
            testo = commi[chiave]
            intestazione = f"{intestazione}, comma {chiave}"
        elif commi:
            return (f"L’{citazione} nell’archivio ha {len(commi)} commi: il comma {comma}{' ' + suffisso if suffisso else ''} non c’è. "
                    "Vuole che le legga l’articolo dall’inizio?", "Normattiva", dict(resta, norma={"c": citazione, "p": 0, "o": 1}))
        else:
            premessa = ("Nel testo dell’archivio i commi di questo articolo non sono numerati, quindi non isolo il comma "
                        "per non sbagliare: le leggo l’articolo dall’inizio. ")
            comma = 0
    if posizione >= len(testo):
        return "Il testo dell’articolo è finito. Mi dica pure.", "Normattiva", resta
    brano, fine = _blocco(testo, posizione)
    titolo = f"l’{citazione}" + (intestazione[intestazione.rfind(", comma"):] if ", comma" in intestazione else "")
    risposta = ("Proseguo. " if posizione else premessa + f"Le leggo {titolo}, dall’archivio Normattiva. ") + brano
    dopo = dict(resta)
    if fine < len(testo):
        dopo["norma"] = {"c": citazione, "k": comma, "s": suffisso, "p": fine}
        risposta += " Mi dica «continua» per il seguito."
    elif not posizione or fine >= len(testo):
        risposta += " Fine del testo. La vigenza alla data che le interessa va sempre verificata sulla fonte ufficiale."
    return risposta, "Normattiva · " + citazione + (f" · {fonte}" if fonte else ""), dopo
