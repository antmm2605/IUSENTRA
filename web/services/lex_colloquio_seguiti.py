"""Seguiti naturali del colloquio con Lex: le domande che un avvocato fa subito dopo una risposta.

Dopo «domani ha un'udienza» si chiede «a che ora?», «chi è il giudice?», «il cliente come lo chiamo?»;
dopo l'elenco delle PEC «cosa dice quella del tribunale?»; e di una scadenza precisa «la conclusionale
è perentoria?». Il colloquio firma nel contesto solo i riferimenti minimi dell'ultima risposta
(``udienza``, ``pec_refs``); qui si rilegge la fonte, con gli stessi permessi del colloquio, e si
risponde a quella domanda sola. Sola lettura: nessun dato viene modificato e la PEC non viene segnata
come letta.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from web import helpers
from web.services import lex_colloquio_fonti as db

_ORA = re.compile(r"\b(?:a che ora|che ora|a che ore|orario|a quando|quando (?:e|sara|si tiene))\b")
_DOVE = re.compile(r"\b(?:dove|in che aula|quale aula|che aula|in quale tribunale|in che tribunale|che ufficio)\b")
_GIUDICE = re.compile(r"\b(?:giudice|magistrato|davanti a chi|chi la tiene|chi e il giudice)\b")
_CLIENTE = re.compile(r"\b(?:client\w*|assistit\w*|telefono|cellulare|numero|come lo chiamo|come la chiamo|recapit\w*|"
                      r"contatt\w*|email|pec del cliente)\b")
_PRATICA = re.compile(r"\b(?:che causa|di cosa si tratta|che pratica|di che pratica|controparte|chi e la controparte|oggetto)\b")
_LEGGI_PEC = re.compile(r"\b(?:cosa dice|che dice|cosa scrive|cosa vuole|cosa chiede|leggimela|leggila|leggimi|leggi|"
                        r"di cosa (?:parla|si tratta)|contenuto|aprila|cosa c e scritto|cosa contiene|allegati)\b")
_ORDINALI = {"prima": 0, "primo": 0, "ultima": 0, "piu recente": 0, "seconda": 1, "secondo": 1, "terza": 2, "terzo": 2}
_SCADENZA = re.compile(r"\b(?:perentori\w*|scade|scadenza|scadenze|termine|entro quando|quando (?:devo|dobbiamo) depositare)\b")
_GENERICHE = set("""perentorio perentoria perentori scadenza scadenze termine termini quando entro scade deposito depositare
depositata atto ancora sempre questa questo quella quello settimana domani prossima prossimo dobbiamo devo
cliente clienti pratica pratiche fascicolo fascicoli aperte aperti scadute scaduti mese mesi giorni studio""".split())


def _parole(q: str) -> list[str]:
    return [w for w in q.split() if len(w) >= 5 and w not in _GENERICHE]


def _norm(value) -> str:
    from web.services.lex_colloquio_studio import norm

    return norm(value)


def _pratica(udienza: dict):
    key = udienza.get("case") or ""
    if not key:
        return None
    case = db.case_by_id(key)
    if case is None:
        raise PermissionError
    return case


def _seguito_udienza(question: str, q: str, state: dict):
    from web.services.lex_colloquio_studio import describe_case, describe_client

    udienza = state.get("udienza")
    if not isinstance(udienza, dict):
        return None
    # Una domanda con un nuovo riferimento (altre udienze, un periodo, un numero di ruolo) è una domanda nuova.
    if len(q.split()) > 9 or re.search(r"\b(?:prossim\w*|udienze|settimana|mese|oggi|domani|ieri|rg|\d+)\b", q):
        return None
    luogo = udienza.get("luogo") or udienza.get("ufficio") or ""
    if _GIUDICE.search(q):
        case = _pratica(udienza)
        giudice = (getattr(case, "giudice", "") or "").strip() if case else ""
        if not giudice:
            return "Nel fascicolo di questa udienza il giudice non è indicato.", "Fascicolo", state
        rif = f" del fascicolo RG {udienza['rg']}" if udienza.get("rg") else ""
        articolo = "la " if re.match(r"(?i)dott\.?ssa|dottoressa", giudice) else ("il " if re.match(r"(?i)dott\b|dottor", giudice) else "")
        return f"Il giudice{rif} è {articolo}{giudice}.", "Fascicolo", state
    if _CLIENTE.search(q):
        case = _pratica(udienza)
        if not case or not case.id_cliente or not db.allowed("clienti.leggi"):
            return "Per questa udienza non trovo un cliente collegato.", "Anagrafica", state
        client = helpers.get_clienti().get(case.id_cliente)
        if not client:
            raise PermissionError
        contatti = bool(re.search(r"\b(?:telefono|cellulare|numero|chiamo|recapit\w*|contatt\w*|email|pec)\b", q))
        return describe_client(client, q, contatti), "Anagrafica", state
    if _PRATICA.search(q):
        case = _pratica(udienza)
        if not case:
            return "Questa udienza non è collegata a un fascicolo.", "Agenda", state
        return describe_case(case, q), "Fascicolo", state
    if _ORA.search(q) or _DOVE.search(q):
        dove = f", {luogo}" if luogo else ""
        if _DOVE.search(q) and not _ORA.search(q):
            testo = f"L’udienza si tiene {luogo}." if luogo else "In agenda non è indicato il luogo dell’udienza."
            return testo, "Agenda", state
        return f"L’udienza è il {udienza['quando']}{dove}.", "Agenda", state
    return None


def _scegli_pec(q: str, refs: list) -> int | None:
    for parola, indice in _ORDINALI.items():
        if re.search(rf"\b{parola}\b", q) and indice < len(refs):
            return indice
    parole = [w for w in q.split() if len(w) >= 4 and w not in {"quella", "quello", "dice", "cosa", "della", "dello"}]
    punteggi = [sum(w in _norm(nome).split() for w in parole) for _key, nome in refs]
    migliore = max(punteggi, default=0)
    if migliore and punteggi.count(migliore) == 1:
        return punteggi.index(migliore)
    if len(refs) == 1:
        return 0
    return None


def _seguito_pec(q: str, state: dict):
    refs = state.get("pec_refs")
    solo_ordinale = re.fullmatch(r"(?:e )?(?:la |quella )?(?:prima|seconda|terza|ultima|piu recente)(?: pec)?", q)
    if not refs or not (_LEGGI_PEC.search(q) or solo_ordinale):
        return None
    indice = _scegli_pec(q, refs)
    if indice is None:
        nomi = ", ".join(f"quella di {nome}" for _key, nome in refs[:3])
        return f"Quale PEC le leggo? {nomi[:1].upper() + nomi[1:]}.", "PEC ricevute", state
    key, nome = refs[indice]
    record = db.pec_ricevuta(key)
    if not record:
        return "Non trovo più questa PEC nella casella in arrivo.", "PEC ricevute", state
    when = db.instant(record.get("data") or record.get("ricevuta_il"))
    data = f" il {when:%d/%m/%Y alle %H:%M}" if when else ""
    oggetto = (record.get("oggetto") or "").strip() or "senza oggetto"
    corpo = re.sub(r"\s+", " ", str(record.get("corpo_testo") or "")).strip()
    allegati = [a.get("nome") for a in record.get("allegati") or [] if isinstance(a, dict) and a.get("nome")]
    testo = f"La PEC di {nome}, arrivata{data}, ha oggetto «{oggetto}»."
    if corpo and _norm(corpo) != _norm(oggetto):
        estratto = corpo[:420].rsplit(" ", 1)[0] + "…" if len(corpo) > 420 else corpo
        testo += f" Nel testo: {estratto}"
    if allegati:
        elenco = ", ".join(allegati[:3]) + (" e altri" if len(allegati) > 3 else "")
        testo += f" {'Ha un allegato' if len(allegati) == 1 else f'Ha {len(allegati)} allegati'}: {elenco}."
    elif not corpo:
        testo += " Il messaggio non contiene testo né allegati leggibili."
    return testo, "PEC ricevute", state


def _seguito_scadenza(q: str, state: dict):
    if not _SCADENZA.search(q) or not db.allowed("scadenziario.leggi"):
        return None
    parole = _parole(q)
    if not parole:
        return None
    oggi = datetime.now(db.ROME).date()
    trovate = [(due, item) for due, item in db.deadlines(oggi - timedelta(days=30), oggi + timedelta(days=365), "", "")
               if any(w in _norm(item.titolo).split() for w in parole)]
    if not trovate:
        return None
    due, item = sorted(trovate, key=lambda pair: pair[0])[0]
    titolo = item.titolo.strip()
    scaduta = " ed è già scaduta" if due < oggi else ""
    if re.search(r"\bperentori", q):
        if item.perentorio:
            testo = f"Sì, è un termine perentorio: {titolo[:1].lower() + titolo[1:]}, scadenza il {due:%d/%m/%Y}{scaduta}."
        else:
            testo = (f"Nello scadenziario non è indicato come perentorio: {titolo[:1].lower() + titolo[1:]}, "
                     f"scadenza il {due:%d/%m/%Y}{scaduta}.")
    else:
        tipo = ", termine perentorio" if item.perentorio else ""
        testo = f"{titolo}: scadenza il {due:%d/%m/%Y}{tipo}{scaduta}."
    if len(trovate) > 1:
        testo += f" Nello scadenziario ci sono altre {len(trovate) - 1} scadenze con lo stesso nome."
    return testo, "Scadenziario", {"topic": "scadenze"}


def seguito(question: str, state: dict):
    """Risposta a un seguito della risposta precedente, oppure None se la domanda è nuova."""
    q = _norm(question)
    for gestore in (lambda: _seguito_udienza(question, q, state), lambda: _seguito_pec(q, state),
                    lambda: _seguito_scadenza(q, state)):
        risposta = gestore()
        if risposta is not None:
            return risposta
    return None
