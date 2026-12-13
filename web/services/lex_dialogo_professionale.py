"""Turni di conversazione per gli utenti autenticati dello studio."""
from datetime import datetime, timedelta
import re

from web.services import lex_colloquio_fonti as db
from web.services.lex_colloquio_studio import (
    Clarify, describe_case, label, norm, resolve, rg, short,
)


def giornata(day):
    """Report only the sections the current user can consult."""
    sections = []
    sources = []
    for permission, kind in (("agenda.leggi", "udienze"), ("agenda.leggi", "appuntamenti"),
                             ("scadenziario.leggi", "scadenze"), ("messaggi.leggi", "pec")):
        if kind == "pec" and day == "domani":
            continue
        if not db.allowed(permission):
            continue
        try:
            answer, source, follow = resolve(f"{kind} {day}", {}, "")
        except (Clarify, PermissionError, db.TooMany, OSError, RuntimeError):
            sections.append(f"Non ho potuto verificare {kind}.")
            continue
        if follow.get("more"):
            answer = answer.replace("Di’ “continua” per proseguire.", f"Per approfondire chieda {kind} {day}.")
        sections.append(answer)
        if source and source not in sources:
            sources.append(source)
    if not sections:
        raise PermissionError
    return " ".join(sections), " · ".join(sources), {}


def storico(kind, state, opened, offset=0):
    key = state.get("case") or opened
    if not key:
        raise Clarify("Mi indichi prima la pratica, con il nome del cliente o il numero di ruolo e l’anno.")
    case = db.case_by_id(key)
    if not case:
        raise PermissionError
    documents = kind == "documenti"
    from web.services.lex_lettura_atti import documenti, nomi_visibili
    names = nomi_visibili(case) if documents else {}
    rows = documenti(case) if documents else case.attivita
    dated_rows = [(db.instant(row.data_caricamento if documents else row.data), row) for row in rows]
    if not documents:
        today = datetime.now(db.ROME).date()
        dated_rows = [(moment, row) for moment, row in dated_rows if moment and moment.date() <= today]
    ordered = sorted(dated_rows, key=lambda pair: pair[0] or datetime.min, reverse=True)
    lines = []
    for moment, row in ordered[offset:offset+3]:
        date_label = moment.strftime("%d/%m/%Y") if moment else "data non indicata"
        if documents:
            lines.append(f"Numero {offset + len(lines) + 1}. {names[id(row)]}, caricamento: {date_label}.")
        else:
            lines.append(f"{date_label}, {short(row.titolo)}.")
    after = {"case": case.id}
    if not lines:
        lines.append(f"Non trovo altre voci in {kind}.")
    if len(ordered) > offset+3:
        after.update(history=kind, offset=offset+3)
        lines.append("Posso proseguire se mi dice continua.")
    return f"Per {label(case)}. " + " ".join(lines), "Fascicolo · " + kind, after


def colloquio(question, state, opened):
    q = norm(question)
    if q in {"grazie", "grazie mille", "grazie lex", "ti ringrazio", "perfetto grazie"}:
        return "È un piacere, avvocato. Sono qui se serve altro.", "", state
    if q in {"arrivederci", "a presto", "buon lavoro", "grazie arrivederci"}:
        return "A presto, avvocato. Buon lavoro!", "", {}
    prefix = ""
    greeting = re.match(r"^(?:(?:ehi )?lex )?(buon giorno|buongiorno|buonasera|buona sera|salve|ciao)(?: lex)?\b", q)
    if greeting:
        prefix = greeting[1].capitalize() + ", avvocato! "
        q = q[greeting.end():].strip()
        if not q:
            return prefix + ("Riprendiamo dalla pratica di cui parlavamo?" if state.get("case")
                             else "Da dove cominciamo oggi?"), "", state
    if q in {"come stai", "come va", "ci sei", "sei li", "mi senti", "lex", "pronto"}:
        return (prefix or "Sono qui, avvocato. ") + "Mi dica pure.", "", state
    if q in {"come stai oggi", "tutto bene", "tutto bene lex"}:
        return prefix + "Sono pronto, grazie. Su cosa lavoriamo oggi?", "", state
    if q in {"aiuto", "cosa puoi fare", "come puoi aiutarmi"}:
        return ("Posso consultare le pratiche e i dati a cui ha accesso, controllare agenda e PEC "
                "o cercare un articolo nell’archivio normativo. Da dove partiamo?"), "", state
    if q in {"continua", "avanti", "prosegui"} and state.get("lettura"):
        from web.services.lex_lettura_norme import leggi
        return leggi(state["lettura"][0], state, prefix)
    from web.services.lex_lettura_atti import leggi_atto, nome_richiesto, richiesta
    if nome_richiesto(question) and not re.search(r"\b(?:invia|firma|deposita|cancella|crea|modifica|elimina|scrivi|redigi)\b", q):
        return leggi_atto(question, q, state, opened)
    if re.search(r"\b(?:articolo|art) \d+", q):
        from web.services.lex_lettura_norme import leggi
        return leggi(q, {k: v for k, v in state.items() if k != "lettura"}, prefix)
    state = {k: v for k, v in state.items() if k != "lettura"}
    if richiesta(q, state):
        return leggi_atto(question, q, state, opened)
    if q in {"analizzalo", "analizza il fascicolo", "analizza la pratica", "fammi un quadro", "esamina la pratica"}:
        q = "analizza questo fascicolo" if opened and not state.get("case") else "analizza fascicolo"
    if q in {"chi rappresentiamo", "chi e il nostro assistito", "chi difendiamo"}:
        q = "chi assistiamo"
    if q in {"chi giudica", "a chi e assegnata la causa", "chi e il giudice designato"}:
        q = "giudice"
    if q in {"qual e l oggetto", "di cosa si tratta", "qual e la materia del contendere"}:
        q = "oggetto"
    if q in {"davanti a quale tribunale", "presso quale ufficio giudiziario"}:
        q = "tribunale"
    if q in {"continua", "avanti", "gli altri", "le altre"} and state.get("history"):
        return storico(state["history"], state, "", state["offset"])
    if q in {"documenti", "gli ultimi documenti", "ultimi documenti", "e i documenti",
             "quali documenti sono stati caricati", "quali sono gli ultimi documenti", "mostrami i documenti"}:
        return storico("documenti", state, opened)
    if q in {"ultime attivita", "cronologia", "le ultime attivita", "cosa e successo di recente",
             "ricostruiamo la pratica", "quali sono le ultime attivita", "storico della pratica"}:
        return storico("attività", state, opened)
    if q in {"cosa abbiamo oggi", "cosa abbiamo domani", "riepilogo della giornata", "organizzami la giornata",
             "impegni di oggi", "impegni di domani", "cosa mi aspetta oggi", "cosa mi aspetta domani",
             "fammi il punto della giornata", "come si presenta la giornata"}:
        answer, source, after = giornata("domani" if "domani" in q else "oggi")
        return prefix + answer, source, after
    q = {"e le scadenze": "scadenze", "e i depositi": "depositi", "e le pec": "pec",
         "e le udienze": "udienze", "chi e il giudice": "giudice",
         "mi ricordi la controparte": "controparte", "abbiamo ricevuto nuove pec": "pec in arrivo",
         "ci sono pec da leggere": "pec non lette", "quali sono i prossimi impegni": "appuntamenti"
         }.get(q, q)
    if q in {"si", "si grazie", "certamente", "va bene", "procedi", "controlla pure", "no", "no grazie"} and not state.get("offer"):
        raise Clarify("Mi precisa che cosa vuole controllare?")
    if q in {"come siamo messi", "a che punto siamo", "facciamo il punto", "come procede"} and not (opened or state.get("case")):
        return "Di quale pratica parliamo, avvocato? Mi basta il nome del cliente o il numero di ruolo con l’anno.", "", {"pending": "fascicoli"}
    if q in {"e la prossima udienza", "quando e la prossima udienza", "quando abbiamo la prossima udienza"}:
        q = "prossima udienza"
    if q in {"a che punto e la pratica", "a che punto e il fascicolo", "a che punto e questa pratica"}:
        q = "situazione di questa pratica"
    if state.get("case") or opened:
        if q in {"e adesso", "e ora", "come siamo messi", "a che punto siamo", "facciamo il punto",
                 "cosa e successo", "che novita ci sono", "cosa resta da fare", "come procede"}:
            q = "situazione fascicolo" if state.get("case") else "situazione di questo fascicolo"
    q = re.sub(r"^(?:lex |per favore |mi puo dire |mi puoi dire |puoi controllare |mi dici |"
               r"mi fai il punto |facciamo il punto |mi aggiorni |vorrei sapere )+", "", q)
    if q in {"si", "si grazie", "certamente", "va bene", "procedi", "controlla pure", "no", "no grazie"}:
        state = dict(state)
        state.pop("offer", None)
        if q.startswith("no"):
            return "Va bene, avvocato. Resto a disposizione.", "", state
        q = "prossime udienze"

    pages = {"tutti i fascicoli", "tutte le pratiche", "elenco fascicoli", "mostrami tutti i fascicoli",
             "quali fascicoli abbiamo", "fascicoli", "pratiche"}
    if q in pages or (q in {"continua", "avanti", "gli altri", "le altre"} and "cursor" in state):
        rows, cursor = db.case_page(0 if q in pages else state["cursor"])
        follow = {"choices": [row.id for row in rows], "pick": "case", "topic": "fascicoli"}
        options = " ".join(f"{n}. {label(row)}." for n, row in enumerate(rows, 1))
        answer = options + " Quale desidera approfondire?" if rows else "Non trovo pratiche visibili in questa pagina."
        if cursor is not None:
            follow["cursor"] = cursor
            answer += " Può dire continua."
        return prefix + answer, "Fascicoli", follow

    if "punto" in q.split() and not re.search(r"\b(fascicolo|pratica|causa)\b", q):
        q = "fascicolo " + q
    # Keep docket numbers intact after removing polite introductions.
    number = rg(question)
    if number and norm(question) != q:
        q = re.sub(r"\b\d{1,8} (?:del |barra )?(?:19|20)\d\d\b", number, q, count=1)
    if not q:
        raise Clarify("Mi dica pure, avvocato. Quale pratica consultiamo?")
    text, source, after = resolve(question if norm(question) == q else q, state, opened)
    if source == "Fascicolo" and after.get("case") and not re.search(
            r"\b(giudice|magistrato|controparte|tribunale|sezione|oggetto)\b", q):
        case = db.case_by_id(after["case"])
        if not case:
            raise PermissionError
        text, source = situazione(case, q, datetime.now(db.ROME).date())
        if db.allowed("agenda.leggi"):
            text += " Vuole che controlli anche le prossime udienze?"
            after["offer"] = "udienze"
    return prefix + text, source, after


def situazione(case, q, today):
    text = "Ho consultato il fascicolo " + describe_case(case, q, today).replace(". Stato: ", ". Lo stato registrato è ", 1)
    sources = ["Fascicolo"]
    if re.search(r"\b(analizza|analisi|esamina|inquadramento|quadro)\b", q):
        from web.services.lex_lettura_atti import documenti, nomi_visibili
        documents = documenti(case) if getattr(case, "documenti", None) else []
        text += f" Nel fascicolo risultano {len(documents)} documenti."
        if documents:
            latest = max(documents, key=lambda row: db.instant(row.data_caricamento) or datetime.min)
            if db.instant(latest.data_caricamento):
                text += f" Ultimo file caricato, {nomi_visibili(case)[id(latest)]}."
            text += " Per esaminare il contenuto dica «analizza documento uno» oppure «leggi il documento chiamato» seguito dal nome visualizzato."
        if getattr(case, "controparte", ""):
            text += f" La controparte indicata è {short(case.controparte)}."

    deposits = [(db.instant(row.timestamp), row) for row in case.depositi_pct]
    last = max((item for item in deposits if item[0] and item[0].date() <= today), key=lambda item: item[0], default=None)
    if last:
        when, row = last
        text += (f" L’ultimo deposito registrato è del {when:%d/%m/%Y}, {short(row.tipo_atto)}. "
                 f"Lo stato indicato è {short(row.stato).replace('_', ' ')}.")
        sources.append("Depositi")
    if db.allowed("scadenziario.leggi"):
        end = today + timedelta(days=30)
        due = min(((day, item) for day, item in db.deadlines(today, end, case.id, "")
                   if item.id_fascicolo == case.id), key=lambda pair: pair[0], default=None)
        if due:
            text += f" La prima scadenza aperta che vedo è il {due[0]:%d/%m/%Y}, {short(due[1].titolo)}."
        else:
            text += " Non vedo scadenze aperte collegate oggi o nei prossimi trenta giorni."
        sources.append("Scadenziario")
    return text, " · ".join(sources)
