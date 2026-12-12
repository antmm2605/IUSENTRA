"""Dialogo consultivo in italiano. Le risposte sono composte dai record visibili del turno."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import re
import unicodedata

from flask import current_app, g
from itsdangerous import BadData, URLSafeTimedSerializer

from web import helpers
from web.services import lex_colloquio_fonti as db


def norm(value):
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in text if not unicodedata.combining(c))))


def short(value, length=125):
    text = " ".join(str(value or "").split())
    return text if len(text) <= length else text[:length].rsplit(" ", 1)[0] + "…"


def rg(value):
    value = re.sub(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{4}\b", "", str(value))
    match = re.search(r"\b(\d{1,8})\s*(?:/|del|barra|-)\s*((?:19|20)\d\d)\b", str(value), re.I)
    return f"{int(match[1])}/{match[2]}" if match else ""


def reference(case):
    return rg(case.numero_rg) or (rg(case.rg_completo) if case.anno_rg else "")


def label(case):
    number = "RG " + reference(case) if reference(case) else "pratica " + case.numero
    return ", ".join(filter(None, [short(case.titolo, 85), number, short(case.tribunale, 70)]))


class Clarify(Exception):
    pass


def period(q, today, kind):
    weekdays = "lunedi martedi mercoledi giovedi venerdi sabato domenica".split()
    if match := re.search(r"\b(\d{1,2}) (\d{1,2}) (\d{4})\b", q):
        try:
            start = date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            raise Clarify("Puoi precisare la data?") from None
    elif any(d in q.split() for d in weekdays):
        day = next(i for i, d in enumerate(weekdays) if d in q.split())
        delta = (day - today.weekday()) % 7
        if "scors" in q:
            delta -= 7
        elif not delta and "prossim" in q:
            delta = 7
        start = today + timedelta(days=delta)
    elif "dopodomani" in q:
        start = today + timedelta(days=2)
    elif "domani" in q:
        start = today + timedelta(days=1)
    elif "ieri" in q:
        start = today - timedelta(days=1)
    elif "oggi" in q or "stamattina" in q or "stasera" in q:
        start = today
    elif "settimana" in q:
        monday = today - timedelta(days=today.weekday())
        if "settimana prossima" in q or "prossima settimana" in q or "successiva" in q:
            monday += timedelta(days=7)
        elif "scorsa" in q:
            monday -= timedelta(days=7)
        return monday, monday + timedelta(days=6)
    elif match := re.search(r"\b(\d{1,2}) (gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)(?: (\d{4}))?\b", q):
        month = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split().index(match[2]) + 1
        try:
            start = date(int(match[3] or today.year), month, int(match[1]))
        except ValueError:
            raise Clarify("La data non è valida. Puoi indicarmi giorno, mese e anno?") from None
        if match[3] is None and start < today:
            raise Clarify("Di quale anno parli? Ripeti giorno, mese e anno.")
    elif "scadut" in q and kind == "scadenze":
        return date.min, today - timedelta(days=1)
    elif kind == "pec":
        return date.min, today
    else:
        return today, today + timedelta(days=365 if kind != "scadenze" else 30)
    return start, start


def topic(q, previous):
    if re.search(r"\b(invia|manda|cancella|crea|sposta|modifica|elimina|segna|deposita|scrivi|firma|notifica|aggiungi)\b", q):
        raise Clarify("Posso consultare i dati, ma non eseguire operazioni. Non ho modificato nulla.")
    if "pec" in q and re.search(r"\b(consegnata|consegna|inviata|inviate|accettazione)\b", q):
        raise Clarify("Posso consultare le PEC in arrivo. Non posso confermare la consegna da questo elenco.")
    if re.search(r"\b(telefono|email|numero di telefono|cellulare|recapit\w*|email del cliente|pec del cliente|indirizzo pec|contatt\w*|come lo chiamo)\b", q):
        return "recapiti"
    if re.search(r"\b(pec|p e c|posta certificata|posta in arrivo|messaggi certificati|posta elettronica certificata)\b", q):
        return "pec"
    if re.search(r"\b(udienz\w*|in aula|comparire|comparizione|torniamo in tribunale)\b", q):
        return "udienze"
    if re.search(r"\b(appuntament\w*|incontr\w*|riunion\w*)\b", q):
        return "appuntamenti"
    if re.search(r"\b(scadenz\w*|scad\w*|termini|termine)\b", q):
        return "scadenze"
    if re.search(r"\b(depositi|deposito|depositato|depositata)\b", q):
        return "depositi"
    if re.search(r"\b(fascicol\w*|pratic\w*|causa|procediment\w*|giudice|magistrato|tribunale|controparte|sezione|oggetto|novita|aggiornamenti|attivita|stato|rg|r g)\b", q):
        return "fascicoli"
    if re.search(r"\b(client\w*|assistit\w*|anagrafica)\b", q):
        return "clienti"
    if previous and re.search(r"\b(domani|oggi|settimana|prossima|ieri|dove|che ora|quando|non lette|mittente|da chi|quante|orario)\b", q):
        return previous
    return ""


IGNORED = set("""chi qual sai dici dai puoi potresti dirmi raccontami quante ricevuto arrivato ricevuta
ci oggi orario ora ore dove fissata sara prossimamente novita mittente posta elettronica certificata messaggi certificati
magistrato oggetto generalita collegati collegato relative relativi scadute aperte da leggere dopodomani scorsa successiva
lunedi martedi mercoledi giovedi venerdi sabato domenica gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
nei nella nel nelle allo ai alla al sugli sulle sui agli sullo nostre nostro nostri nostra nuovi nuove nuova ultime
a al alla alle della delle degli dello del da di per sul sulla sui in un uno una i il la le lo gli e o mi puoi potrebbe
dare dimmi parla parlami cerca trova apri sapere vorrei dammi fammi vedere cosa che come va sono ho quali quale quanto quanti quando
riguarda su con ha abbiamo ci questo questa quel quella cliente clienti assistito assistita fascicolo fascicoli pratica pratiche
causa procedimento stato notizie aggiornamenti giudice tribunale sezione controparte udienza udienze prossima prossime prossimo prossimi
appuntamento appuntamenti scadenza scadenze deposito depositi ultimo ultima ultime ultimamente ultime pec arrivate ricevute arrivo nuove
nuova arrivata oggi domani ieri settimana corrente numero telefono cellulare email indirizzo recapiti recapito suo sua suoi suoi
lex avvocato studio mio mia miei mie favore grazie cortesemente puoi consultare informazioni situazione dettaglio dettagli
mostrami sapere ci sono tutte tutti non lette leggere riassumi riepilogo aggiornami da parte intestato intestata relativo relativa
signor signora signore sig dottor dottore dottoressa novita attivita punto siamo cosa successo risulta risulta anche dell all l""".split())


def search_terms(q):
    words = [w for w in q.split() if len(w) > 1 and w not in IGNORED and not w.isdigit()]
    return words[:8]


def matches(words, value):
    return set(words).issubset(norm(value).split())


def dated(value):
    dt = db.instant(value)
    return dt.strftime("%d/%m/%Y") if dt else "data non indicata"


def describe_case(f, q):
    if "giudice" in q or "magistrato" in q:
        return "Giudice indicato: " + (short(f.giudice) or "dato non disponibile") + "."
    if "controparte" in q:
        return "Controparte registrata: " + (short(f.controparte) or "dato non disponibile") + "."
    if "sezione" in q or "tribunale" in q:
        return f"Ufficio: {short(f.tribunale) or 'non indicato'}. Sezione: {short(f.sezione) or 'non indicata'}."
    parts = [label(f), "Stato: " + norm(f.stato.value)]
    if f.oggetto:
        parts.append("Oggetto: " + short(f.oggetto))
    if f.giudice:
        parts.append("Giudice: " + short(f.giudice))
    activity = f.ultima_attivita
    if activity:
        parts.append(f"Ultima attività registrata il {dated(activity.data)}: {short(activity.titolo)}")
    elif "attivita" in q:
        parts.append("Non trovo attività registrate")
    return ". ".join(parts) + "."


def describe_client(c, q, contact):
    info = [short(c.nome_completo)]
    fields = [("telefono", "Telefono"), ("cellulare", "Cellulare"), ("email", "Email"), ("pec", "PEC")]
    if contact:
        selected = [(k, title) for k, title in fields if k in q]
        for k, title in selected or fields:
            value = short(getattr(c.recapiti, k, ""))
            if value or selected:
                info.append(f"{title}: {value or 'non registrato'}")
        if len(info) == 1:
            info.append("Non trovo recapiti registrati")
    else:
        info.append("Stato: " + norm(c.stato.value))
        info.append("Puoi chiedermi i recapiti o i fascicoli collegati")
    return ". ".join(info) + "."


def context_signer():
    user = g.utente_corrente
    tenant = g.get("tenant")
    return URLSafeTimedSerializer(current_app.secret_key, salt=f"lex-read-v1:{getattr(tenant, 'id', '')}:{getattr(tenant, 'slug', '')}:{user.id}")


def dialogue(question, token, opened=""):
    signer = context_signer()
    state = {}
    if token:
        try:
            state = signer.loads(token, max_age=900)
        except BadData:
            return {"text": "Il contesto è scaduto. Indica di nuovo il cliente o il fascicolo.", "context": "", "source": ""}
    try:
        text, source, state = resolve(question, state, opened)
    except db.TooMany:
        text, source, state = "Ci sono molti risultati. Puoi precisare il numero di ruolo e l’anno?", "", {}
    except PermissionError:
        text, source, state = "Questi dati non sono disponibili con i permessi attuali.", "", {}
    except Clarify as exc:
        text, source = str(exc), ""
    return {"text": text, "source": source, "context": signer.dumps(state) if state else ""}


def resolve(question, state, opened):
    now = datetime.now(db.ROME).replace(tzinfo=None)
    today = now.date()
    q = norm(question)
    if q in {"ricomincia", "cambia argomento", "nuova ricerca", "azzera", "ripartiamo"}:
        return "Ho chiuso il riferimento precedente. Cosa vuoi consultare?", "", {}
    if q in {"grazie", "buongiorno", "ciao", "buonasera", "salve", "ciao lex", "aiuto", "cosa puoi fare"}:
        return "Posso consultare lo studio in sola lettura. Indicami una pratica, un cliente o un periodo per agenda e PEC.", "", state
    offset = 0
    choice = re.fullmatch(r"(?:(?:il|la|numero) )?(prim[oa]|second[oa]|terz[oa]|[123])", q)
    if choice and state.get("choices"):
        index = {"p": 0, "s": 1, "t": 2}.get(choice[1][0], int(choice[1]) - 1 if choice[1].isdigit() else 0)
        if index >= len(state["choices"]):
            raise Clarify("Indica uno dei numeri che ho appena elencato.")
        key = state["choices"][index]
        state = {state["pick"]: key}
        q = "cliente" if "client" in state else "fascicolo"
        question = q
    elif q in {"continua", "avanti", "gli altri", "le altre"} and state.get("more"):
        question = state["more"]
        q = norm(question)
        offset = state["offset"]
    if re.search(r"\b(tutto lo studio|in generale|tutti i clienti|tutte le pratiche|tutti i fascicoli)\b", q):
        state = {}
        q = q.replace("in generale", "").replace("tutto lo studio", "")
    kind = topic(q, state.get("topic"))
    number = rg(question)
    if number:
        kind = kind or "fascicoli"
    if not kind and state.get("pending"):
        kind = state["pending"]
    if not kind:
        raise Clarify("Puoi precisare se ti interessa un fascicolo, un cliente, un’udienza, una scadenza o la posta PEC?")
    permission = {"pec": "messaggi", "recapiti": "clienti", "depositi": "fascicoli",
                  "udienze": "agenda", "appuntamenti": "agenda", "scadenze": "scadenziario"}.get(kind, kind)
    if not db.allowed(permission + ".leggi"):
        raise PermissionError
    words = search_terms(q) if not number else []
    explicit = bool(number or words and re.search(r"\b(fascicolo|pratica|causa|cliente|assistito|assistita|per|di|del|della)\b", q))
    case = client = None
    cid, fid = state.get("client", ""), state.get("case", "")
    if kind == "pec" and not explicit and not offset and re.search(r"\b(in arrivo|in studio|dello studio)\b", q):
        fid = cid = ""
    if (explicit and words) or number or (words and kind in {"clienti", "recapiti", "fascicoli"}):
        fid = cid = ""
    if opened and not number and not words and ("questo fascicolo" in q or "questa pratica" in q):
        fid, cid = opened, ""
    if fid:
        case = db.case_by_id(fid)
        if case is None:
            raise PermissionError
    if cid:
        if not db.allowed("clienti.leggi"):
            raise PermissionError
        client = helpers.get_clienti().get(cid)
        if not client:
            raise PermissionError

    def choose(rows, key, title, display):
        visible = rows[offset:offset+3]
        if not visible:
            return f"Non trovo altre corrispondenze in {title}.", title, {}
        options = " ".join(f"{i}. {display(row)}." for i, row in enumerate(visible, 1))
        follow = {"choices": [v.id for v in visible], "pick": key, "topic": kind}
        if len(rows) > offset+3:
            follow.update(more=question, offset=offset+3)
        return f"{title}: {options} Quale vuoi approfondire?" + (" Puoi anche dire continua." if "more" in follow else ""), title, follow

    if kind in {"clienti", "recapiti"} and case and not number:
        if not case.id_cliente:
            raise Clarify("Nel fascicolo non risulta un cliente collegato.")
        client = helpers.get_clienti().get(case.id_cliente)
        if not client:
            raise PermissionError
    elif not number and words and (kind in {"clienti", "recapiti"} or "cliente" in q):
        candidates = [c for c in helpers.get_clienti().tutti() if matches(words, c.nome_completo)] if db.allowed("clienti.leggi") else []
        if not candidates:
            return "Non trovo un cliente con questo nominativo. Puoi precisare nome e cognome?", "Anagrafica", {"pending": "clienti"}
        if len(candidates) > 1:
            return choose(candidates, "client", "Clienti", lambda c: short(c.nome_completo))
        client = candidates[0]
    if (kind in {"fascicoli", "depositi"} and not case) or number or (explicit and not client and words):
        if not number and not words and not client:
            return "Quale fascicolo vuoi consultare? Dimmi il numero di ruolo con l’anno oppure il nome del cliente.", "", {"pending": "fascicoli"}
        records = db.cases(number.split("/")[0] if number else max(words, key=len, default=""), client.id if client else "")
        if number:
            records = [f for f in records if reference(f) == number]
        elif not client:
            records = [f for f in records if matches(words, f"{f.titolo} {f.nome_cliente} {f.controparte} {f.numero}")]
        if not records:
            return "Non trovo una pratica visibile con questo riferimento. Puoi precisare RG e anno?", "Fascicoli", {"pending": "fascicoli"}
        if len(records) > 1:
            return choose(records, "case", "Fascicoli", label)
        case = records[0]
    if kind in {"clienti", "recapiti"}:
        if case and case.id_cliente:
            client = helpers.get_clienti().get(case.id_cliente)
        if not client:
            return "Di quale cliente parliamo? Indicami il nome o la ragione sociale.", "", {"pending": kind}
        context = {"case": case.id} if case else {"client": client.id}
        return describe_client(client, q, kind == "recapiti"), "Anagrafica", dict(context, topic=kind)
    current = {"topic": kind}
    if case:
        current["case"] = case.id
    elif client:
        current["client"] = client.id
    if kind == "fascicoli":
        return describe_case(case, q), "Fascicolo", current
    return events(kind, q, question, current, now, offset, case, client)


def events(kind, q, question, state, now, offset, case, client):
    start, end = period(q, now.date(), kind)
    day = start.strftime("%d/%m/%Y")
    interval = f"il {day}" if start == end else f"dal {day} al {end:%d/%m/%Y}"
    if start == date.min:
        interval = f"fino al {end:%d/%m/%Y}"
    prefix = f"Per {label(case)}. " if case else (f"Per {short(client.nome_completo)}. " if client else "")
    items = []
    warning = ""
    if kind == "depositi":
        rows = sorted(case.depositi_pct, key=lambda x: db.instant(x.timestamp) or datetime.min, reverse=True)
        for row in rows:
            items.append(f"{dated(row.timestamp)}, {short(row.tipo_atto)}. Stato registrato: {short(row.stato).replace('_', ' ')}")
        source, title = "Depositi del fascicolo", "Depositi registrati, dal più recente"
    elif kind in {"udienze", "appuntamenti"}:
        source, title = "Agenda", f"{kind.capitalize()} in agenda {interval}"
        for event in sorted(db.appointments(start, end, kind == "udienze"), key=lambda e: e.data_ora_dt):
            dt = event.data_ora_dt
            if dt < now and end >= now.date() and (start != end or "prossim" in q):
                continue
            if client and event.id_cliente != client.id:
                continue
            extra = ""
            if case and event.id_fascicolo != case.id:
                if event.id_fascicolo or not reference(case) or rg(event.procedimento) != reference(case):
                    continue
                if event.id_cliente and event.id_cliente != case.id_cliente:
                    continue
                extra = "Coincidenza di RG, collegamento da verificare"
            items.append(", ".join(filter(None, [dt.strftime("%d/%m/%Y alle %H:%M"), short(event.titolo),
                                                short(event.luogo), short(event.procedimento), extra])))
    elif kind == "scadenze":
        source, title = "Scadenziario", f"Scadenze aperte {interval}"
        for due, item in db.deadlines(start, end, case.id if case else "", client.id if client else ""):
            items.append(f"{due:%d/%m/%Y}, {short(item.titolo)}" + (", termine perentorio" if item.perentorio else ""))
    else:
        source = "PEC ricevute"
        rows, partial = db.inbox()
        unread = "non lett" in q or "da leggere" in q
        title = ("PEC non lette" if unread else "PEC ricevute") + (" " + interval if start != date.min else "") + ", dalla più recente"
        if partial:
            warning = " Verifica limitata alle ultime 100 PEC indicizzate con data disponibile."
        if client:
            address = str(client.recapiti.pec or "").strip().casefold()
            if not address:
                raise Clarify("Non trovo un indirizzo PEC per il cliente. Per la casella completa chiedi le PEC di tutto lo studio.")
            title += " dal domicilio PEC registrato"
        if case:
            deposits = {d.id for d in case.depositi_pct if d.id}
        for received, row in rows:
            if not start <= received.date() <= end or (unread and row.get("stato") != "NON_LETTA"):
                continue
            subject = row.get("oggetto", "")
            if client and str(row.get("mittente") or "").strip().casefold() != address:
                continue
            link = ""
            if case and row.get("id_deposito_pct") not in deposits:
                if not reference(case) or rg(subject) != reference(case):
                    continue
                link = "Possibile corrispondenza per RG. "
            sender = short(row.get("mittente_nome") or row.get("mittente"), 80) or "mittente non indicato"
            items.append(f"{link}{received:%d/%m/%Y alle %H:%M}, da {sender}. Oggetto: {short(subject) or 'assente'}")
    if not items:
        return prefix + "Non trovo riscontri per questa richiesta. " + title + "." + warning, source, state
    size = 1 if re.search(r"\b(prossima|prossimo|ultima|ultimo|prima|primo)\b", q) else 3
    if re.search(r"\b(ultima|ultimo)\b", q) and kind in {"udienze", "appuntamenti", "scadenze"}:
        items.reverse()
    page = items[offset:offset+size]
    more = offset + size < len(items)
    if more:
        state.update(more=question, offset=offset+size)
    return (prefix + title + f": {len(items)}. " + ". ".join(page) + "." + warning
            + (" Di’ “continua” per proseguire." if more else "")), source, state
