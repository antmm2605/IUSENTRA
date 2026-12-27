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
# Domande sul diritto («come si calcola il termine per l'appello?»): risponde la norma, non una scadenza della pratica.
_DIRITTO = re.compile(r"\b(?:come si (?:calcola|calcolano|computa|computano|conta|contano)|quanto dura|quanti giorni|"
                      r"cosa prevede|che cosa prevede|secondo la legge|secondo il codice|la legge|il codice|articol\w*|"
                      r"art|norma|norme|in generale)\b")
_GENERICHE = set("""perentorio perentoria perentori scadenza scadenze termine termini quando entro scade deposito depositare
depositata atto ancora sempre questa questo quella quello settimana domani prossima prossimo dobbiamo devo
cliente clienti pratica pratiche fascicolo fascicoli aperte aperti scadute scaduti mese mesi giorni studio
della delle dello degli nella nelle nello negli sulla sulle sullo sugli dalla dalle dallo dagli quale quali quanto
quanta quante quanti sono hanno abbiamo avete essere stato stata stati state ancora anche oppure ovvero quindi
invece tutte tutti tutto tutta altra altre altri altro prime primi primo prima ultima ultimo ultime ultimi questi
queste quelli quelle domani dopodomani stamattina stasera lunedi martedi mercoledi giovedi venerdi sabato domenica
gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre settimane prossime
prossimi successiva successivo successive successivi seguente dimmi dammi ricordi ricordami vorrei voglio sapere
dirmi scadono scaduta scaduto scadenziario esattamente""".split())
# «Scadenze della prossima settimana» chiedeva un periodo, ma «della» (5 lettere) sceglieva l'«Impugnazione della
# sentenza» fra sei mesi (prova scritta del 25/12/2026): le parole che non sono un titolo non scelgono una scadenza.


# Parole comuni a molti titoli: da sole non dicono di quale scadenza si parla («l'opposizione a decreto ingiuntivo»
# trovava «Notificare ricorso e decreto di fissazione dell'udienza», prova del 26/12/2026).
_DEBOLI = {"decreto", "ricorso", "udienza", "notifica", "notificare", "istanza", "giudice", "tribunale", "sentenza", "causa"}


def _piu_vicine(scadenze, parole: list[str]) -> list:
    """Le scadenze con più parole in comune con la domanda; nessuna se in comune ci sono solo parole generiche."""
    comuni = [(set(parole) & set(_norm(item.titolo).split()), (due, item)) for due, item in scadenze]
    forti = set(parole) - _DEBOLI
    valide = [(len(c), voce) for c, voce in comuni if c and (c & forti or not forti)]
    massimo = max((n for n, _ in valide), default=0)
    return [voce for n, voce in valide if n == massimo]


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
        if case and case.nome_cliente and not (case.id_cliente and db.allowed("clienti.leggi")):
            return f"Il cliente è {case.nome_cliente}. Recapiti non consultabili da qui.", "Fascicolo", state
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


def _scadenza_indicata(trovate, oggi, state: dict):
    """La scadenza di cui si parla: quella che Lex ha appena nominato («quella dell'appello»), altrimenti la prossima
    ancora da venire, altrimenti l'ultima già passata (prova a voce del 24/12/2026: prima si prendeva la più vecchia)."""
    from web.services.lex_colloquio_studio import MESI, _GIORNI

    storia = state.get("storia") or []
    detto = _norm(storia[-1][1]) if storia and isinstance(storia[-1], (list, tuple)) and len(storia[-1]) == 2 else ""

    def nominata(due):
        forme = (f"{due:%d/%m/%Y}", f"{_GIORNI[due.weekday()]} {due.day}", f"{due.day} {MESI[due.month - 1]}")
        # Confronto a cifre intere: «2 gennaio» non è dentro «12 gennaio», «venerdì 2» non è «venerdì 23».
        return bool(detto) and any(re.search(rf"(?<!\d){re.escape(_norm(f))}(?!\d)", detto) for f in forme)

    ordinate = sorted(trovate, key=lambda pair: pair[0])
    future = [pair for pair in ordinate if pair[0] >= oggi]
    for gruppo in ([p for p in future if nominata(p[0])], [p for p in ordinate if nominata(p[0])], future):
        if gruppo:
            return gruppo[0]
    return ordinate[-1]


def _chiave_scadenza(due, item):
    """Giorno, titolo senza la coda tecnica e pratica: due scadenze con la stessa chiave sono la stessa scadenza."""
    from web.services.lex_colloquio_studio import _di_quale_pratica

    return due, _norm(str(item.titolo).split(" — ")[0]), _di_quale_pratica(item)


def _seguito_scadenza(q: str, state: dict):
    if not _SCADENZA.search(q) or _DIRITTO.search(q) or not db.allowed("scadenziario.leggi"):
        return None
    parole = _parole(q)
    if not parole:
        return None
    from web.services.lex_colloquio_studio import _di_quale_pratica

    oggi = datetime.now(db.ROME).date()
    trovate = _piu_vicine(db.deadlines(oggi - timedelta(days=30), oggi + timedelta(days=365), "", ""), parole)
    if not trovate:
        return None
    due, item = _scadenza_indicata(trovate, oggi, state)
    # Il titolo come lo direbbe una persona: senza la coda tecnica («— notifica ricevuta: sentenza») e con la pratica.
    titolo = (str(item.titolo).split(" — ")[0].strip() or str(item.titolo).strip()) + _di_quale_pratica(item)
    scaduta = " ed è già scaduta" if due < oggi else ""
    if re.search(r"\bperentori", q):
        if item.perentorio:
            testo = f"Sì, è un termine perentorio: {titolo[:1].lower() + titolo[1:]}, scadenza il {due:%d/%m/%Y}{scaduta}."
        else:
            testo = (f"Nello scadenziario non è indicato come perentorio: {titolo[:1].lower() + titolo[1:]}, "
                     f"scadenza il {due:%d/%m/%Y}{scaduta}.")
    else:
        tipo = ", termine perentorio" if item.perentorio else ""
        testo = f"{titolo}: scade il {due:%d/%m/%Y}{tipo}{scaduta}."
    # La stessa scadenza registrata da più ricevute PEC dello stesso evento (una per destinatario) è una sola; «con lo
    # stesso titolo» conta solo i titoli uguali, nella stessa pratica o in altre (25/12/2026).
    scelta = _chiave_scadenza(due, item)
    altre = {k for k in (_chiave_scadenza(d, i) for d, i in trovate if d >= oggi) if k[1] == scelta[1]} - {scelta}
    if altre:
        # La pratica si nomina solo se è nota per tutte: senza pratica nota non si sa se è la stessa.
        nota = bool(scelta[2]) and all(k[2] for k in altre)
        stessa = all(k[2] == scelta[2] for k in altre)
        dove = ("" if not nota else ", per la stessa pratica" if stessa
                else ", in un’altra pratica" if len(altre) == 1 else ", in altre pratiche")
        testo += (f" Con lo stesso titolo ce n’è un’altra{dove}." if len(altre) == 1
                  else f" Con lo stesso titolo ce ne sono altre {len(altre)}{dove}.")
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
