"""Turni di conversazione per gli utenti autenticati dello studio."""
from datetime import datetime, timedelta
import re

from lex.consultazione_pratica import area_pratica
from web.services import lex_colloquio_fonti as db
from web.services.lex_colloquio_studio import (
    Clarify, describe_case, label, norm, resolve, rg, short,
)


def giornata(day):
    """Il punto della giornata o della settimana: gli impegni detti insieme, poi le PEC (24/12/2026).

    Prima erano quattro elenchi uno dopo l'altro («Non risultano udienze… Non risultano appuntamenti…»): in una
    conversazione si dice prima il quadro, poi il dettaglio. Ogni parte resta soggetta al permesso di chi chiede.
    """
    sections, sources = [], []
    if db.allowed("agenda.leggi") or db.allowed("scadenziario.leggi"):
        try:
            answer, source, _ = resolve(f"impegni {day}", {}, "")
            sections.append(answer)
            sources.append(source)
        except (Clarify, PermissionError, db.TooMany, OSError, RuntimeError):
            sections.append("Non sono riuscita a leggere l’agenda.")
    if day in {"oggi", "questa settimana"} and db.allowed("messaggi.leggi"):
        try:
            answer, source, follow = resolve(f"pec {day}", {}, "")
            if follow.get("more"):
                answer = answer.replace("Dica “continua” per proseguire.", f"Per approfondire chieda le PEC di {day}.")
            sections.append(answer)
            sources.append(source)
        except (Clarify, PermissionError, db.TooMany, OSError, RuntimeError):
            sections.append("Non sono riuscita a leggere le PEC.")
    if not sections:
        raise PermissionError
    return " ".join(sections), " · ".join(dict.fromkeys(filter(None, sources))), {}


_ELENCO_DOCUMENTI = re.compile(
    r"(?:(?:quali|che) (?:documenti|atti|file)(?: abbiamo| ci sono| risultano| sono presenti)?"
    r"|(?:mostrami|mi mostri|mi fai vedere|fammi vedere|elenca|elencami|posso vedere) "
    r"(?:i documenti|gli atti|i file)|(?:che )?cosa c e tra (?:gli atti|i documenti))"
    r"(?: (?:nel|del|in questo|di questo) fascicolo| (?:nella|della|in questa|di questa) pratica)?"
    r"(?: per favore)?")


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
            lines.append(f"Numero {len(lines) + 1}. {names[id(row)]}, caricamento: {date_label}.")
        else:
            lines.append(f"{date_label}, {short(row.titolo)}.")
    after = {"case": case.id}
    if documents and lines:
        after["opzioni_atto"] = [getattr(row, "id", "") for _, row in ordered[offset:offset+3]]
    if not lines:
        lines.append(f"Non trovo altre voci in {kind}.")
    if len(ordered) > offset+3:
        after.update(history=kind, offset=offset+3)
        lines.append("Posso proseguire se mi dice continua.")
    return f"Per {label(case)}. " + " ".join(lines), "Fascicolo · " + kind, after


def _scheda(area, key):
    """Rilegge solo la fonte richiesta, dopo il controllo di visibilità a ogni turno."""
    state = {"case": key}
    if area in {"documenti", "attivita"}:
        return storico("documenti" if area == "documenti" else "attività", state, "")
    if area == "depositi":
        return resolve("depositi", state, "")
    case = db.case_by_id(key)
    if not case:
        raise PermissionError
    intro = f"Per {label(case)}. "
    if area == "telematico":
        status = short(getattr(case, "sync_status", "")).replace("_", " ").lower()
        when = db.instant(getattr(case, "last_sync_at", ""))
        if not when and not status:
            text = "Non risulta un allineamento telematico registrato."
        else:
            text = f"Stato registrato del collegamento telematico: {status or 'non indicato'}."
            text += f" Ultimo allineamento il {when:%d/%m/%Y}." if when else " Data non indicata."
        return intro + text, "Fascicolo · allineamento telematico", state

    from web.services.riscontri_processuali_runtime import risultato_materializzato

    conto = risultato_materializzato(case.id, "conto-economico")
    if not conto or not conto.get("ok") or conto.get("fascicoloId", case.id) != case.id:
        return intro + "Il conto economico aggiornato non è disponibile. Non posso confermare gli importi.", "", state
    rows = []
    for row in conto.get("righe") or []:
        values = [str(row[k]) for k in ("importoLabel", "stato") if row.get(k)]
        if row.get("etichetta") and values:
            rows.append(f"{row['etichetta']}: {', '.join(values)}.")
    if conto.get("aggiornamentoPendente"):
        intro += "Le fonti sono in aggiornamento. Le leggo l’ultimo conto disponibile. "
    return intro + (" ".join(rows) or "Nel conto non trovo voci valorizzate."), "Conto economico", state


def _riparti(state, opened):
    # Preserve only the last unambiguous selection and no pending name search.
    kept = {k: state[k] for k in ("case", "atto", "impronta", "tema_atto", "client", "disputed") if k in state}
    if kept.get("disputed"):
        return "Il documento ha un RG discordante. Vuole cercare un altro atto o vedere le scadenze registrate?", "", kept
    if kept.get("atto"):
        return "Restiamo sul documento aperto. Le interessa la richiesta della parte, la decisione o il termine?", "", kept
    if kept.get("case") or opened:
        return "Restiamo sulla pratica. Vuole verificare un atto, le udienze o le scadenze?", "", kept
    return "Ripartiamo. Le interessa il lavoro dello studio o una singola pratica?", "", kept


# Un riferimento deittico non è una richiesta di fare il punto sulla pratica.
_RIFERIMENTO_VAGO = re.compile(
    r"(?:(?:no|ma|e|scusa|aspetta|intendevo|volevo dire|dicevo|mi riferivo a) )*"
    r"(?:(?:quel|questo|quell altro|l altro|il) (?:punto|passaggio|pezzo)"
    r"|(?:quello|questo|quell altro|l altro)(?: li| la| di prima| di cui parlavo| che dicevo))"
    r"(?: li| la| qui| di prima| di cui parlavo| che dicevo| del documento| dell atto)?")


def _seguito_atto(q):
    """Solo riferimenti impliciti completi. Non perdere mai un nuovo RG o un nome."""
    from web.services.lex_lettura_atti import NUMERO_GIORNI, seguito_parte

    q = re.sub(r"^(?:(?:ma|e|no|invece|quindi|scusa|allora|lex|per favore|non hai capito|"
               r"intendevo|volevo sapere|mi interessa|parlavo di|parlavo del|mi riferivo a|"
               r"mi riferivo al|dimmi|mi dici|mi puoi dire|puoi dirmi|in breve|in due parole) )+", "", q)
    q = re.sub(r" (?:invece|per favore|in breve|in due parole)$", "", q)
    if re.fullmatch(r"di chi (?:e|era) (?:la|questa) (?:richiesta|istanza)|"
                    r"chi (?:lo |l )?ha (?:chiesto|formulato la richiesta|presentato l istanza)", q):
        return "autore della richiesta"
    if q in {"non ho capito", "non mi e chiaro", "puoi spiegarmi meglio", "me lo rispieghi"}:
        return "riepilogo atto corrente"
    if q in {"spiegamelo", "me lo spieghi", "puoi riassumere", "in due parole", "in breve"}:
        return "sintesi atto corrente"
    if "giorni" in q and re.fullmatch(
            rf"(?:(?:sono|erano|abbiamo|abbiamo avuto) )?{NUMERO_GIORNI}(?: giorni)? "
            rf"(?:o|oppure) {NUMERO_GIORNI}(?: giorni)?", q):
        return "confronta quanto chiesto e quanto deciso dal giudice"
    if re.fullmatch(r"(?:(?:il|la) )?(?:giudice|decisione|dispositivo|tribunale|corte)|"
                    r"(?:cosa|che cosa|cos) ha (?:deciso|stabilito|disposto|ordinato)(?: il giudice)?", q):
        return "cosa ha deciso il giudice"
    parte = seguito_parte(q)
    if parte:
        return parte
    if re.fullmatch(r"(?:(?:la|le) )?(?:richiest[ae](?: (?:della parte|di parte|delle parti))?|controparte|parti)|"
                    r"(?:cosa|che cosa|cos) (?:voleva|chiedeva|ha chiesto) (?:la parte|la controparte|il ricorrente)", q):
        return "cosa ha chiesto la parte"
    if re.fullmatch(r"(?:(?:l |la |dell )?udienza|quando (?:si torna|torniamo|dobbiamo tornare)"
                    r"(?: in aula| davanti al giudice| in tribunale)?|a quando e rinviata)", q):
        return "udienza"
    if re.fullmatch(r"(?:(?:il |la |del )?(?:deposito|termine|scadenza)(?: (?:per le note|delle note|per il deposito))?|"
                    r"entro quando(?: dobbiamo depositare(?: le note)?)?|quanto tempo abbiamo|quanti giorni abbiamo)", q):
        return "quale termine ha assegnato il giudice"
    if re.fullmatch(r"(?:da dove (?:viene|risulta|hai preso|ricavi) (?:questa data|questo orario|questo termine)|"
                    r"dove (?:lo leggi|sta scritto|l hai letto)|qual e la fonte|sei sicur[oa]|me lo confermi)", q):
        return "qual e la fonte"
    if re.fullmatch(r"(?:abbiamo|ci sono stati concessi|sono|il giudice ha concesso) (?:[a-z]+|[0-9]+) giorni"
                    r"(?: per (?:il deposito|le note))?", q):
        return "confronta quanto chiesto e quanto deciso dal giudice"
    if re.fullmatch(r"(?:(?:fammi|mi fai) (?:un |il )?riepilogo|ricapitoliamo|riassumi|tirando le somme)"
                    r"(?: di quello che abbiamo detto| del documento| di tutto| in breve)?", q):
        return "riepilogo atto corrente"
    return ""


def colloquio(question, state, opened):
    from hashlib import sha256
    from web.services.lex_filo_dialogo import dialoga

    q = norm(question)
    if q in {"ciao grazie", "grazie ciao", "grazie mille ciao", "ciao grazie mille"}:
        return "A presto, avvocato. Buon lavoro!", "", {}
    text, source, after = dialoga(question, state, opened, _colloquio, giornata)
    # Intervenire solo dopo che la lettura ha riconfermato identità, accesso e testo.
    if (source and after.get("atto") and after["atto"] == state.get("atto")
            and after.get("impronta") == state.get("impronta") and after.get("tema_atto")
            and q in {"non ho capito", "scusa non ho capito", "non mi e chiaro", "me lo rispieghi",
                      "puoi spiegarti meglio", "me lo spieghi meglio", "in parole semplici",
                      "spiegamelo in due parole", "in breve", "in pratica", "fammi capire meglio"}):
        digest = sha256(text.encode()).hexdigest()[:16]
        attempt = state.get("tentativo_spiegazione", 0) + 1 if state.get("spiegazione") == digest else 1
        after = dict(after, spiegazione=digest, tentativo_spiegazione=attempt)
        if attempt == 2:
            if after["tema_atto"] == "udienza":
                text = "Il dubbio riguarda la data o il modo in cui si svolge l’udienza?"
            else:
                text = "Quale punto resta poco chiaro, la richiesta della parte o la decisione del giudice?"
        elif attempt == 3:
            text = "Prendiamo una frase alla volta. Le leggo il passaggio originale?"
            after["proposta_atto"] = "fonte"
        elif attempt > 3:
            text = "Ripartiamo dal testo. " + text
            after.pop("spiegazione")
    return text, source, after


def _colloquio(question, state, opened):
    from hashlib import sha256

    q = norm(question)
    if state.get("atto") and not state.get("disputed") and not rg(question):
        if _RIFERIMENTO_VAGO.fullmatch(q):
            raise Clarify("Quale passaggio del documento?", repair="document")
        follow = _seguito_atto(q)
        if follow:
            from web.services.lex_lettura_atti import leggi_atto
            # Solo una rettifica completa sostituisce i due ruoli con quello richiesto.
            if follow.startswith("cosa ha chiesto ") and follow != "cosa ha chiesto la parte":
                question = follow
            return leggi_atto(question, follow, state, opened)
    prior = state.get("clarified")
    state = {k: v for k, v in state.items() if k != "clarified"}
    if q in {"non era quello che ti avevo chiesto", "non e quello che volevo sapere", "non hai capito", "non mi hai capito", "non ci siamo", "non e quello che ho chiesto",
             "hai frainteso", "mi sono spiegato male", "non intendevo questo", "no non e questo",
             "non e questo", "non era questo", "non ho capito", "cosa intendi", "riproviamo"}:
        if state.get("atto"):
            raise Clarify("Riformuliamo la domanda sul documento.", repair="document")
        text, source, after = _riparti(state, opened)
    elif q in {"ti spiego", "un attimo", "aspetta", "te lo spiego meglio", "lasciami spiegare", "senti",
               "ora ti spiego", "ti spiego meglio", "ascolta", "ascoltami"}:
        text, source, after = "Certo, la ascolto.", "", {k: v for k, v in state.items() if k != "pending"}
    else:
        try:
            text, source, after = _turno(question, state, opened)
        except Clarify as exc:
            if exc.repair or "univoco" in str(exc):
                raise
            text, source, after = str(exc), "", state
            if text.startswith("Puoi precisare se"):
                text, source, after = _riparti(state, opened)
    if text.startswith("Non trovo una pratica visibile") and not rg(question) and state.get("pending"):
        return _riparti({}, opened)
    if q in {"a che punto siamo", "grazie", "grazie mille", "arrivederci"} or text.startswith(("Buongiorno", "Buonasera", "Prego")):
        return text, source, after
    if not source or after.get("pending"):
        fingerprint = sha256(text.encode()).hexdigest()[:16]
        if prior == fingerprint:
            if after.get("pending"):
                return "Non ho identificato la pratica. Può aprirla dalla scheda e chiedermi di fare il punto.", "", {}
            if text.startswith(("Non ", "Il documento", "Mi indica", "Mi indichi", "Verifichi")):
                return "Non ho nuovi elementi per confermarlo. Proviamo a individuare la fonte insieme.", "", after
            if "?" in text:
                return "Proviamo con una domanda concreta. Per esempio, «quali scadenze abbiamo questa settimana?»", "", after
        after = dict(after, clarified=fingerprint) if after or "?" in text else after
    return text, source, after


_SI_CONTINUA = frozenset({"si", "si grazie", "si si", "si prego", "certo", "certamente", "va bene", "prosegui",
                          "prosegua", "continui", "vai avanti", "vada avanti", "si continua", "si continui",
                          "si prosegui", "si vai avanti", "avanti", "gli altri", "le altre"})


def _turno(question, state, opened):
    q = norm(question)
    if state.get("atto_non_trovato") and not rg(question):
        from web.services.lex_lettura_atti import nome_richiesto, tema_domanda

        if (not nome_richiesto(question)
                and not re.search(r"\b(?:documento|atto|file) (?:numero )?(?:\d+|uno|due|tre|quattro|cinque|sei|sette|otto|nove|dieci)\b", q)
                and not re.search(r"\b(?:agenda|studio|pec|scadenze|prossima udienza)\b", q)
                and (tema_domanda(q) or re.search(r"\b(?:fonte|quando|giudice|parte|orario|depositare)\b", q))):
            return ("Mi manca il documento da controllare. Mi dica «documenti» per vedere "
                    "l’elenco o mi indichi il nome esatto.", "", state)
    q = re.sub(r"^(?:(?:senti|allora|scusa|per favore|gentilmente|lex|no intendevo|volevo dire|"
               r"mi riferivo a|no mi riferivo a|mi puoi dire|mi sai dire|puoi dirmi|mi aiuti a) )+", "", q)
    if re.fullmatch(r"(?:fare il punto|facciamo il punto|mi fai il punto|fammi il punto)(?: della situazione)?", q):
        if not (opened or state.get("case")):
            return "Facciamo il punto sulla giornata, sulla settimana o su una pratica?", "", {"focus": "quadro"}
        q = "a che punto siamo"
    if re.fullmatch(r"(?:(?:vorrei capire |dimmi )?(?:cosa (?:dobbiamo|devo|c e da) fare|quali impegni abbiamo|"
                    r"cosa abbiamo|fammi il punto|impegni|scadenze e udienze|udienze e scadenze) )?"
                    r"(?:questa settimana|la settimana prossima|la prossima settimana|settimana prossima|"
                    r"sulla settimana|la settimana)", q):
        return giornata("settimana prossima" if "prossima" in q else "questa settimana")
    if q in {"sulla giornata", "la giornata", "lo studio", "cosa dobbiamo fare oggi", "cosa devo fare oggi"}:
        return giornata("oggi")
    if q in {"una pratica", "sulla pratica", "su una pratica", "una singola pratica"}:
        return "Quale pratica, avvocato? Mi basta il cognome del cliente oppure RG e anno.", "", {"pending": "fascicoli"}
    if state.get("atto") and re.fullmatch(
            r"(?:e )?(?:a che ora|l orario|la data|a quale data|quando(?: esattamente)?)", q):
        # A time question without a subject inherits only a verified timing topic.
        # A general discussion of the order can contain both an udienza and a termine.
        last_topic = state.get("tema_atto")
        if last_topic == "udienza":
            q = "udienza"
        elif last_topic == "termini":
            q = "quale termine ha assegnato il giudice"
        else:
            return ("Intende la data o l’orario dell’udienza, oppure il termine per il deposito?",
                    "", state)
    if state.get("atto") and re.fullmatch(
            r"(?:e )?(?:a che ora|quando) (?:e |si tiene |e fissata |sara )?(?:l )?udienza", q):
        q = "udienza"
    if state.get("atto") and re.fullmatch(
            r"(?:e )?entro (?:che ora|che data|quale data) (?:dobbiamo|devo|si deve) depositare", q):
        q = "quale termine ha assegnato il giudice"
    if state.get("atto") and re.fullmatch(
            r"(?:e )?(?:quando (?:dobbiamo|devo|si deve) (?:tornare|comparire|presentarci)|a quando "
            r"(?:ha rinviato|e stata rinviata)|quando si discute|quando si torna in aula)", q):
        q = "udienza"
    if q in {"la decisione", "il dispositivo", "e il giudice", "il giudice", "e invece il giudice", "cosa ha stabilito"}:
        q = "cosa ha deciso il giudice"
    if q in {"la richiesta della parte", "e le parti", "le parti", "e la controparte", "le loro richieste"}:
        q = "cosa ha chiesto la parte"
    if q in {"la fonte", "fonte", "dove sta scritto", "come fai a saperlo", "da dove lo ricavi", "dove l hai letto"}:
        q = "qual e la fonte"
    if q in {"il termine", "e il termine", "per quando", "entro che ora", "entro che data", "entro quale data",
             "e per le note", "quando dobbiamo depositare", "quando devo depositare"} or (
            state.get("atto") and re.search(r"\b(?:tassativ\w*|perentori\w*|entro le ore)\b", q)):
        q = "quale termine ha assegnato il giudice"
    # Solo una scelta completa fra le opzioni mostrate. Non troncare una nuova ricerca.
    selection = ""
    if state.get("opzioni_atto") or state.get("choices"):
        phrase = re.sub(r" (?:per favore|per cortesia|grazie|se possibile)$", "", q)
        ordinal = re.fullmatch(
            r"(?:(?:leggi|apri|scelgo|intendo|no|quello|quella|direi) )?"
            r"(?:(?:il|la) )?(?:numero )?(prim[oa]|second[oa]|terz[oa]|uno|due|tre|[123])", phrase)
        if state.get("opzioni_atto") and not ordinal:
            ordinal = re.fullmatch(
                r"(?:leggi|apri|scelgo|intendo) (?:il |l )?(?:documento|atto|file) "
                r"(?:numero )?(uno|due|tre|[123])", phrase)
        if ordinal:
            selection = {"uno": "1", "due": "2", "tre": "3"}.get(ordinal[1], ordinal[1])
    if selection and state.get("opzioni_atto"):
        from web.services.lex_lettura_atti import leggi_atto, documenti
        index = int(selection)-1 if selection.isdigit() else "pst".index(selection[0])
        if index >= len(state["opzioni_atto"]):
            raise Clarify("Mi indichi uno dei numeri appena elencati.")
        item = db.case_by_id(state["case"])
        if not item:
            raise PermissionError
        selected = state["opzioni_atto"][index]
        position = next((i for i, d in enumerate(documenti(item), 1) if d.id == selected), None)
        if not selected or not position:
            raise Clarify("L’elenco è cambiato. Mi chieda di nuovo i documenti.")
        topic = state.get("richiesta_atto", "")
        question = q = f"leggi documento {position} {topic}".strip()
        return leggi_atto(question, q, state, opened)
    if selection and state.get("choices"):
        q = selection
    if q in {"confronta", "confrontali", "qual e la differenza", "mettili a confronto"} and state.get("atto"):
        q = "confronta quanto chiesto e quanto deciso dal giudice"
    if re.search(r"\b(?:giudice|tribunale|corte)\b", q) and re.search(
            r"\b(?:disposto|deciso|ordinato|stabilito|fissato|assegnato|pronunciato|rigettato|accolto)\b", q):
        judicial = True
    else:
        judicial = bool(re.search(r"\b(?:chiesto|chiedeva|richiesto|entro quando|quando scade|confronta|dispositivo)\b", q))
    if state.get("disputed") and not rg(question) and re.search(
            r"\b(?:termine|termini|scade|scadenze|quando|udienza|tassativo|orario|perentorio|che ora|quale data)\b", q
            ) and not re.search(r"\b(?:leggi|documento|atto|file|studio)\b", q):
        if not db.case_by_id(state["case"]):
            raise PermissionError
        return "Il documento ha un RG discordante. Non confermo la data o l’ora. Controlliamo un’altra fonte?", "", state
    if judicial and not re.search(r"\b(?:invia|firma|deposita|cancella|crea|sposta|scrivi|modifica|elimina|redigi|agenda|studio)\b", q):
        from web.services.lex_lettura_atti import leggi_atto, tema_domanda, TIPI
        if state.get("disputed") and not rg(question) and not re.search(r"\b(?:documento|atto|file)\b", q):
            return "Il numero di ruolo del documento è discordante. Prima di usare un termine, scelga un altro documento.", "", state
        if (not state.get("atto") or rg(question)) and not re.search(rf"\b(?:{TIPI}|documento|atto|file)\b", q):
            if not (state.get("case") or opened or rg(question)):
                return "Per quale pratica devo leggere il provvedimento? Mi indichi RG e anno.", "", {"pending": "fascicoli"}
            q += " provvedimento"
        if tema_domanda(q):
            return leggi_atto(question, q, state, opened)
    if q in {"grazie", "grazie mille", "grazie lex", "ti ringrazio", "perfetto grazie"}:
        return "È un piacere, avvocato. Sono qui se serve altro.", "", state
    if q in {"arrivederci", "a presto", "buon lavoro", "grazie arrivederci"}:
        return "A presto, avvocato. Buon lavoro!", "", {}
    prefix = ""
    greeting = re.match(r"^(?:(?:ehi )?lex )?(buon giorno|buongiorno|buonasera|buona sera|salve|ciao)(?: lex)?\b", q)
    if greeting:
        parola = {"buon giorno": "Buongiorno", "buona sera": "Buonasera"}.get(greeting[1], greeting[1].capitalize())
        prefix = parola + ", avvocato. "
        q = q[greeting.end():].strip()
        if not q:
            return prefix + ("Riprendiamo dalla pratica di cui parlavamo?" if state.get("case")
                             else "Da dove cominciamo oggi?"), "", state
    if q in {"come stai", "come va", "tutto bene", "tutto bene lex"}:
        return (prefix + "Bene, grazie. " if prefix else "Bene, grazie, avvocato. ") + "Mi dica pure.", "", state
    if q in {"ci sei", "sei li", "mi senti", "lex", "pronto"}:
        return (prefix or "Sono qui, avvocato. ") + "Mi dica pure.", "", state
    if q in {"come stai oggi"}:
        return prefix + "Sono pronto, grazie. Su cosa lavoriamo oggi?", "", state
    if q in {"aiuto", "cosa puoi fare", "come puoi aiutarmi"}:
        return ("Posso consultare le pratiche e i dati a cui ha accesso, controllare agenda e PEC "
                "o cercare un articolo nell’archivio normativo. Da dove partiamo?"), "", state
    area, screen = area_pratica(q)
    if area:
        # "Questa pratica" può riferirsi al dialogo anche a scheda chiusa.
        # "Che sto consultando" richiede invece una selezione attuale.
        if screen:
            key = opened
            if not key and re.search(r"\b(?:questa pratica|questa causa|questo fascicolo)\b", q):
                key = state.get("case")
        else:
            key = state.get("case") or opened
        if key:
            text, source, after = _scheda(area, key)
            return prefix + text, source, after
        if screen or area in {"economia", "telematico"}:
            return prefix + "Quale pratica consultiamo? Mi indica il numero di ruolo e l’anno?", "", {"pending": "fascicoli"}
    if q in {"continua", "avanti", "prosegui"} and state.get("lettura"):
        from web.services.lex_lettura_norme import leggi
        return leggi(state["lettura"][0], state, prefix)
    from web.services.lex_lettura_atti import leggi_atto, nome_richiesto, richiesta
    if nome_richiesto(question) and not re.search(r"\b(?:invia|firma|deposita|cancella|crea|modifica|elimina|scrivi|redigi)\b", q):
        try:
            text, source, after = leggi_atto(question, q, state, opened)
        except Clarify as exc:
            # Una nuova selezione non riuscita non conferma il documento precedente.
            if exc.repair:
                raise
            return prefix + str(exc), "", {"atto_non_trovato": True}
        return prefix + text, source, after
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
    if _ELENCO_DOCUMENTI.fullmatch(q) or q in {
            "documenti", "gli ultimi documenti", "ultimi documenti", "e i documenti",
            "quali documenti sono stati caricati", "quali sono gli ultimi documenti"}:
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
    # «Sì» dopo «Ce ne sono altri 13: vuole che continui?» prosegue l'elenco; «no» lo chiude (25/12/2026: il sì
    # riceveva «Non avevamo ancora scelto cosa controllare»).
    if state.get("more") and q in _SI_CONTINUA:
        q = "continua"
    elif state.get("more") and q in {"no", "no grazie", "basta cosi", "basta", "va bene cosi"}:
        return "Va bene. Mi dica pure se le serve altro.", "", {k: v for k, v in state.items() if k not in {"more", "offset"}}
    # «Sì» dopo «Intende Rossi Mario?» sceglie l'unico cliente proposto: lo decide il colloquio.
    if (q in {"si", "si grazie", "certamente", "va bene", "procedi", "controlla pure", "no", "no grazie"}
            and not state.get("offer") and len(state.get("choices") or []) != 1):
        raise Clarify("Mi precisa che cosa vuole controllare?", repair="unbound_reply")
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
    if q in {"si", "si grazie", "certamente", "va bene", "procedi", "controlla pure", "no", "no grazie"} \
            and len(state.get("choices") or []) != 1:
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
