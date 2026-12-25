"""Memoria breve nel contesto firmato. Le risposte rileggono sempre la fonte."""
import re

from web.services.lex_colloquio_studio import norm, rg
from web.services.lex_lettura_atti import confronto_ora_agenda, leggi_atto


_TOPICS = {
    "domande": ("la richiesta della parte", "cosa ha chiesto la parte"),
    "decisione": ("la decisione del giudice", "cosa ha deciso il giudice"),
    "invito": ("l’orario nell’invito", "termine orario invito"),
    "contenuto_invito": ("il contenuto dell’invito", "contenuto invito"),
    "termini": ("il termine per il deposito", "quale termine ha assegnato il giudice"),
    "udienza": ("la data dell’udienza", "udienza"),
    "confronto": ("la differenza fra richiesta e decisione", "confronta quanto chiesto e quanto deciso dal giudice"),
    "riepilogo": ("il riepilogo del documento", "riepilogo atto corrente"),
    "fonte": ("il passaggio originale", "qual e la fonte"),
}
_MODALITA = re.compile(
    r"(?:(?:e|ma|quindi|in pratica|allora|scusa|senti|lex|alla fine|dimmi|mi dici) )*"
    r"(?:(?:devo|dobbiamo|bisogna|occorre|serve) (?:ancora )?(?:andare|venire|presentarci|presentarmi|comparire|esserci)"
    r"(?: di persona)?(?: in (?:aula|tribunale|presenza|udienza))?(?: di persona)?"
    r"(?: (?:o|oppure) (?:bastano |basta |ci sono |depositare |depositiamo )?(?:le )?note(?: scritte)?)?"
    r"|(?:l udienza |la discussione )?(?:e |sara |si tiene |si terra )?(?:in presenza|da remoto|a distanza|cartolare)"
    r"(?: o (?:da remoto|in presenza|cartolare|(?:bastano |con )?(?:le )?note(?: scritte)?))?"
    r"|(?:bastano|sono sufficienti|servono|dobbiamo depositare) (?:le )?note(?: scritte)?"
    r"|come si (?:svolge|svolgera|tiene) l udienza)(?: per favore)?")
_ORARIO_INVITO = re.compile(
    r"(?:(?:e|ma|quindi|allora|invece|scusa) )*"
    r"(?:(?:le (?:ore )?[a-z0-9]+(?: (?:e )?[a-z0-9]+)?|l orario|quell orario|questo orario) "
    r"(?:sono |e )?(?:davvero |proprio )?(?:tassativ[oe]|vincolant[ei]|obbligator(?:io|ie)|perentori[oe])"
    r"|(?:e |sono )?(?:solo )?un invito|(?:e |un |e un )?orario (?:tassativo|vincolante|obbligatorio))")
_VALORE_INVITO = re.compile(
    r"(?:(?:e|ma|quindi|allora|in pratica|invece|questo|l invito) )*"
    r"(?:(?:solo |soltanto )?(?:un )?(?:invito|obbligo|termine(?: perentorio)?)"
    r"(?: (?:o|oppure) (?:e )?(?:un )?(?:invito|obbligo|termine(?: perentorio)?|vincolante))?"
    r"|tassativo|vincolante|perentorio|obbligatorio|dobbiamo farlo per forza)")
_ORA_UDIENZA = re.compile(
    r"(?:(?:e|ma|quindi|allora|mi ricordi|mi dici|scusa) )*"
    r"(?:(?:a che ora|a che orario) (?:e |si tiene |e fissata |sara )?l udienza"
    r"|l orario dell udienza|a che ora (?:dobbiamo presentarci|devo presentarmi|ci dobbiamo presentare))")
_RETTIFICA_TERMINE = re.compile(
    r"(?:no |scusa )?(?:intendevo|volevo sapere|mi riferivo a) (?:il|al|la|alla) "
    r"(?:termine|scadenza)(?: (?:per le note|delle note|per il deposito|del deposito)(?: scritte)?)?")
_SCADENZA_NOTE = re.compile(
    r"(?:(?:e|ma|quindi|allora|scusa|invece) )*(?:entro quando|fino a quando|per quando|quanti giorni)"
    r"(?: (?:dobbiamo|devo|abbiamo|possiamo|vanno|si possono|le|per|ho|tempo|depositare|depositarle|"
    r"depositate|presentare|presentarle|queste|note|scritte|il|deposito|delle|farlo|mandarle)){0,12}")
_YES = {"si", "esatto", "proprio cosi", "esattamente", "si grazie", "vai", "va bene", "certo", "proprio quello"}
_NO = {"no", "no grazie", "non proprio", "non e questo", "lascia stare"}
# Frasi complete: «un attimo fa» e «aspetta, cambia argomento» non sono pause.
_PAUSA_PROPOSTA = re.compile(
    r"(?:(?:si|no|ok|va bene|certo|ma|pero|prima|scusa|scusami|lex|per favore|per cortesia) )*"
    r"(?:(?:aspetta|attendi)(?: (?:un attimo|un momento|un secondo))?"
    r"|(?:dammi (?:ancora )?)?(?:un attimo|un momento|un secondo)"
    r"|(?:ora )?ti spiego(?: meglio)?|te lo spiego meglio|lasciami spiegare"
    r"|senti|ascolta|ascoltami|torno subito|non (?:ora|adesso)(?: ne parliamo dopo)?|ne parliamo dopo)"
    r"(?: torno subito)?"
    r"(?: (?:per favore|per cortesia|grazie))?")
_RIPRESA_PROPOSTA = re.compile(
    r"(?:(?:si|ok|bene|va bene|allora|lex|eccomi) )*"
    r"(?:eccomi|ci sono|sono tornat[oa]|continuiamo|continua|prosegui|andiamo avanti"
    r"|riprend(?:iamo|i)(?: (?:da dove eravamo rimasti|il discorso))?"
    r"|(?:torniamo|torna|ritorniamo) a prima)"
    r"(?: (?:per favore|per cortesia|grazie))?")
_RESET = {"azzera", "ripartiamo", "ricomincia", "cambia argomento", "nuova ricerca",
          "arrivederci", "a presto", "buon lavoro", "grazie arrivederci"}
_BACK = re.compile(r"^(?:torniamo|torna|ritorniamo|riprendiamo|riprendi)(?: a prima| da dove eravamo rimasti|"
                   r" il discorso| (?:al|il|dal) (?:documento|verbale|provvedimento)(?: di prima)?| all atto)(?: |$)")
_DAY = re.compile(r"(?:(?:e|invece|poi|no|allora|scusa|intendevo|per|passiamo a|guarda|controlla|"
                  r"cosa abbiamo|cosa c e|che impegni ho|come sono messo|come siamo messi|"
                  r"che cosa abbiamo|fammi il punto|mi fai il punto|in agenda|l agenda di) )*"
                  r"(oggi|domani|questa settimana|la prossima settimana|settimana prossima)"
                  r"(?: in agenda| invece| come siamo messi| che impegni ho| cosa abbiamo)?")
_ACTION = re.compile(r"\b(?:invia|manda|cancella|crea|sposta|modifica|elimina|segna|deposita|scrivi|"
                     r"firma|notifica|aggiungi|redigi|inoltra|salva|prepara)\b")


_CONGEDO = re.compile(
    r"(?:(?:ok|bene|va bene|perfetto|grazie(?: mille)?|ti ringrazio|lex) )*"
    r"(?:buon lavoro|arrivederci|a presto|buona giornata|buona serata|a domani|ci sentiamo domani)"
    r"(?: (?:e |anche a te )?(?:grazie(?: mille)?|lex|buon lavoro|a presto))*")
_DEPOSITO = re.compile(
    r"(?:(?:e|ma|quindi|allora|scusa|mi dici|mi ricordi) )*"
    r"(?:a che ora|entro che ora|entro quale ora|fino a che ora|quando|entro quando) "
    r"si deposita(?:no)?(?: (?:le note(?: scritte)?|l atto|la memoria))?(?: per favore)?")
_CONFERMA = re.compile(
    r"(?:(?:e|ma|quindi|allora|mi confermi|confermi) )*(?:la data|l orario|il termine|la scadenza)"
    r"(?: (?:e |resta )?(?:confermat[ao]|sicura|definitiv[ao]|corrett[ao]))?")
_FONTE = re.compile(
    r"(?:(?:e|ma|quindi|mi dai|mi dici|mi indichi|qual e|puoi indicarmi) )*la fonte(?: per favore)?"
    r"|da quale documento|dove (?:lo leggi|sta scritto|l hai letto)"
    r"|(?:e |ma |quindi )?(?:come lo sai|da dove lo sai|su cosa ti basi|da dove lo ricavi)")
_PRESENTARSI = re.compile(
    r"(?:(?:e|ma|quindi|allora|in pratica) )*(?:quando|a che ora|che giorno|in che data) "
    r"(?:(?:ci dobbiamo|mi devo) presentare|dobbiamo presentarci|devo presentarmi|"
    r"(?:dobbiamo|devo) (?:andare|tornare) in (?:aula|tribunale))")
_RINVIO = re.compile(
    r"(?:(?:ma|quindi|allora|mi confermi che|mi dici se|l udienza|questa udienza) )*"
    r"(?:(?:e |si tratta di )?(?:un |una )?(?:rinvio|prima fissazione)"
    r"(?: (?:o|oppure) (?:un |una )?(?:rinvio|prima fissazione))?"
    r"|(?:e |e stata |l hanno |hanno )?(?:rinviata|spostata|differita|rinviato l udienza))"
    r"(?: d ufficio)?")


def _discordanza(state, fonte, deposito):
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_lettura_atti import controllo_ruolo, documenti, nomi_visibili, testo

    if not db.allowed("fascicoli.leggi"):
        raise PermissionError
    case = db.case_by_id(state["case"])
    if not case:
        raise PermissionError
    doc = next((d for d in documenti(case) if d.id == state["disputed"]), None)
    if not doc:
        return "L’atto non è più disponibile. Selezioni un altro documento.", "", {}
    name = nomi_visibili(case)[id(doc)]
    _, body = testo(case, doc, name)
    if not controllo_ruolo(case, doc, name, body).startswith("Attenzione"):
        return "Il confronto è cambiato. Riapra l’atto prima di verificare la data.", "", {"case": case.id}
    if fonte:
        answer = f"Il documento è «{name}». Il suo RG è discordante con quello della pratica."
    elif deposito:
        answer = "Non posso ricavare l’orario di deposito da questo atto perché il suo RG è discordante."
    else:
        answer = "La data non è confermata. L’atto ha un RG discordante. Controlliamo un’altra fonte?"
    return answer, name, state


def _bookmark(state):
    if state.get("atto") and not state.get("disputed"):
        keys = ("case", "atto", "impronta", "tema_atto", "parte_atto", "pagina_termini", "altri_termini")
        return {k: state[k] for k in keys if k in state}
    return state.get("sospeso")


def _proposta(q, topic):
    """Il modello locale può suggerire solo una domanda, mai fornire i dati."""
    from urllib.parse import urlsplit
    from lex.providers.ollama_runtime import resolved_ollama_runtime
    from lex.providers.ollama_provider import _call_ollama

    runtime = resolved_ollama_runtime()
    url = runtime["api_base_url"]
    parsed = urlsplit(url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1", "ollama"} or parsed.scheme not in {"http", "https"}:
        return ""
    payload = {
        "model": runtime["chat_model"], "think": False,
        "options": {"temperature": 0, "num_predict": 8},
        "messages": [
            {"role": "system", "content": "Classifica solo l'intenzione sul documento aperto. "
             "Restituisci una sola etichetta tra " + ", ".join(_TOPICS) +
             ", altro. domande = istanze delle parti. Se incerto, altro. Tema precedente: " + topic},
            {"role": "user", "content": q},
        ],
    }
    return str(_call_ollama(payload, url, timeout=3)).strip().lower()


def _read(topic, book):
    command = _TOPICS[topic][1]
    return leggi_atto(command, command, book, "")


def _scambio_breve(q, state):
    """Gestisce solo turni completi, senza intercettare le domande dopo un saluto."""
    apertura = re.match(
        r"^(?:ehi |senti |scusa(?:mi)? )?(?:lex )?"
        r"(?:(buon ?giorno|buona ?sera|salve|ciao)(?: lex)? )?", q)
    saluto = apertura[1].capitalize() + ", avvocato. " if apertura[1] else ""
    resto = q[apertura.end():].removesuffix(" per favore").removesuffix(" lex")
    if re.fullmatch(r"(?:hai|avresti|mi dedichi|puoi dedicarmi) un (?:momento|minuto|attimo)"
                    r"(?: per (?:me|parlare|una domanda))?|(?:posso disturbarti|sei disponibile)"
                    r"(?: un (?:attimo|momento))?", resto):
        return saluto + "Certo, mi dica pure.", "", state
    if re.fullmatch(r"(?:volevo|vorrei) (?:solo )?salutarti(?: come (?:va|stai))?", resto):
        return saluto + "Grazie del saluto, avvocato. Sono qui se ha bisogno.", "", state
    if re.fullmatch(r"(?:prima di (?:iniziare|cominciare) )?(?:posso|potrei|vorrei) "
                    r"(?:farti|farle|porti|porle) (?:una domanda|un quesito)", resto):
        return saluto + "Certo. Qual è la domanda?", "", state
    chiede_parola = re.fullmatch(
        r"(?:no )?(?:aspetta |un attimo |un momento )?"
        r"(?:fammi|lasciami|mi lasci) (?:finire|parlare|spiegare)(?: il discorso)?", resto)
    if chiede_parola or _PAUSA_PROPOSTA.fullmatch(q):
        if state.get("in_pausa"):
            return "Prenda pure il tempo che le serve.", "", {k: v for k, v in state.items() if k != "in_pausa"}
        if chiede_parola or re.search(r"\b(?:ti spiego|te lo spiego|lasciami spiegare)\b", q):
            risposta = "Prego, la ascolto."
        elif state.get("hearing_documents"):
            risposta = "Certo, faccia con calma. Quando vuole, riprendiamo dai documenti."
        elif re.search(r"\b(?:aspetta|attendi|attimo|momento|secondo|torno subito)\b", q):
            # «Un attimo» chiede di aspettare, non di ascoltare (telefonata del 25/12/2026).
            risposta = "Certo, faccia con calma."
        elif re.search(r"\b(?:non ora|non adesso|ne parliamo dopo)\b", q):
            risposta = "Va bene, ne parliamo quando vuole."
        else:
            risposta = "Certo, la ascolto."
        return risposta, "", dict(state, in_pausa=True)
    ripresa = re.fullmatch(
        r"(?:eccomi |bene |ok |allora )?(?:riprendiamo|possiamo riprendere|continuiamo|eccomi|sono tornat[oa])", resto)
    if ripresa or (state.get("hearing_documents") and _RIPRESA_PROPOSTA.fullmatch(q)):
        state = {k: v for k, v in state.items() if k != "in_pausa"}
        if state.get("hearing_documents") or (state.get("atto") and not state.get("disputed")):
            from web.services import lex_colloquio_fonti as db
            if not db.case_by_id(state.get("case", "")):
                raise PermissionError
        if state.get("hearing_documents"):
            return ("Riprendiamo dalla verifica del provvedimento. "
                    "Vuole che le elenchi i documenti del fascicolo?"), "", state
        if state.get("atto") and not state.get("disputed"):
            if state.get("altri_termini"):
                return "Eravamo ai termini. Le leggo il seguito?", "", dict(_bookmark(state), offer="seguito_termini")
            return "Riprendiamo dal documento di prima?", "", dict(_bookmark(state), offer="ripresa_atto")
        if state.get("agenda_turno") or state.get("topic") == "udienze":
            return "Riprendiamo dall’agenda. Che cosa vuole controllare?", "", state
        if state.get("case"):
            return "Riprendiamo dalla pratica. Quale punto vuole approfondire?", "", state
        return "Eccomi. Da dove riprendiamo?", "", state
    return None


def dialoga(question, state, opened, turno, giornata):
    from web.services.lex_colloquio_studio import Clarify

    q = norm(question)
    proposta_rinvio = state.pop("offerta_rinvio", False)
    proposta_agenda = state.pop("verifica_agenda", False)
    if state.get("atto") and _ORA_UDIENZA.fullmatch(q):
        return leggi_atto(question, "ora udienza mirata", state, "")
    if state.get("atto") and state.get("tema_atto") == "contenuto_invito" and _VALORE_INVITO.fullmatch(q):
        return leggi_atto(question, "valore invito", state, "")
    scambio = _scambio_breve(q, state)
    if scambio:
        return scambio
    state.pop("in_pausa", None)
    if state.get("hearing_documents"):
        # Consumare sul dict originale: dialogue lo rifirma anche dopo Clarify.
        # Una nuova domanda non deve far riapparire la proposta precedente.
        state.pop("hearing_documents")
        if q in _YES | {"mostrameli", "si mostrameli", "si per favore", "elencameli"}:
            if not state.get("case"):
                raise PermissionError
            return turno("documenti", {"case": state["case"]}, "")
        if q in _NO:
            return "Va bene, restiamo sull’udienza in agenda.", "", state
    if re.fullmatch(r"(?:(?:ciao|buongiorno|buonasera|salve|lex|senti|scusa) )*(?:mi dai una mano|mi aiuti|puoi aiutarmi|mi puoi aiutare)(?: per favore)?", q):
        greeting = q.split()[0].capitalize() if q.split()[0] in {"ciao", "buongiorno", "buonasera", "salve"} else "Certo"
        focus = "Riprendiamo dall’atto aperto?" if state.get("atto") else "Parliamo di una pratica o degli impegni dello studio?"
        after = dict(state, offer="ripresa_atto") if state.get("atto") else state
        return f"{greeting}, avvocato. {focus}", "", after
    if q in {"una singola pratica grazie", "una pratica grazie", "una pratica in particolare", "di una pratica"}:
        return turno("una singola pratica", {}, opened)
    if _CONGEDO.fullmatch(q):
        if "domani" in q:
            return "A domani, avvocato.", "", {}
        return "A presto, avvocato. Buon lavoro!", "", {}
    if state.get("disputed") and (_DEPOSITO.fullmatch(q) or _CONFERMA.fullmatch(q)
                                  or _FONTE.fullmatch(q) or _MODALITA.fullmatch(q)):
        return _discordanza(state, _FONTE.fullmatch(q), _DEPOSITO.fullmatch(q))
    if _DEPOSITO.fullmatch(q):
        if state.get("atto"):
            return _read("termini", state)
        return turno("Entro quando dobbiamo depositare?", state, opened)
    if state.get("atto") and _FONTE.fullmatch(q):
        return _read("fonte", state)
    if q in _RESET:
        return turno(question, {}, opened)
    if _ACTION.search(q) and not re.match(r"^(?:leggi|analizza|esamina) .+ (?:pdf|p7m)$", q):
        return "Posso consultare i dati, ma non eseguire operazioni. Non ho modificato nulla.", "", state
    if proposta_agenda and q in _NO:
        return "Va bene, restiamo sul documento.", "", state
    quando = _PRESENTARSI.fullmatch(q) or _ORA_UDIENZA.fullmatch(q)
    if (state.get("case") and not state.get("disputed")
            and (quando or (proposta_agenda and q in _YES | {"controlla pure", "verifica pure"}))):
        key = state["case"]
        domanda = "Quando è la prossima udienza di questa pratica?" if quando else "Prossima udienza di questa pratica"
        text, source, after = turno(domanda, {"case": key}, key)
        book = _bookmark(state)
        if source == "Agenda" and book and book.get("case") == key:
            after = dict(after, sospeso=book)
            confronto = confronto_ora_agenda(after)
            if confronto:
                return confronto
        return text, source, after
    if state.get("rinvio_incerto"):
        if _MODALITA.fullmatch(q):
            return ("Senza il provvedimento di rinvio non posso confermare né la presenza in aula "
                    "né la sostituzione con note scritte. Vuole consultare i documenti?", "",
                    dict(state, offerta_rinvio=True))
        if _FONTE.fullmatch(q):
            return "Non ho identificato un atto che provi il rinvio per questo RG.", "", state
        if proposta_rinvio and q in _NO:
            return "Va bene, lasciamo in sospeso la verifica del rinvio.", "", state
        if proposta_rinvio and q in _YES:
            return turno("documenti", {"case": state["case"]}, "")
    if rg(question):
        return turno(question, state, opened)
    if state.get("topic") == "udienze" and state.get("hearing_refs") and not state.get("atto"):
        source = bool(_FONTE.fullmatch(q) or q in {"da dove ricavi questa data", "da dove lo ricavi",
                                                 "da dove viene questa data", "dove hai letto questa data"})
        if source or _RINVIO.fullmatch(q):
            from web.services.lex_colloquio_studio import hearing_detail
            if source and state.pop("orari_diversi", False):
                confronto = confronto_ora_agenda(state, fonte=True)
                if confronto:
                    return confronto
                return "Non riesco a riconfermare entrambe le fonti. Ricontrolliamo l’udienza?", "", {}
            return hearing_detail(state, source=source)
        modo = _MODALITA.fullmatch(q)
        if state.get("case") and (modo or re.fullmatch(
                r"(?:(?:e|ma|allora|quindi) )*(?:che cosa|che|cosa) ha (?:disposto|deciso|stabilito) il giudice", q)):
            from web.services.lex_colloquio_studio import hearing_detail
            # Ricontrollare voce e permessi. Un atto lasciato in sospeso
            # può riguardare un'udienza diversa da quella appena trovata.
            text, source, after = hearing_detail(state)
            if not after:
                return text, source, after
            if modo:
                text = ("La voce in agenda non basta a stabilire se occorra presentarsi "
                        "o bastino le note scritte. Vuole vedere i documenti della pratica?")
            else:
                text = ("Abbiamo la data in agenda. Per dirle che cosa ha disposto il giudice "
                        "devo leggere il provvedimento relativo a questa udienza. Le elenco gli atti?")
            return text, source, dict(state, hearing_documents=True)
    book = _bookmark(state)
    pending = state.get("proposta_atto")
    if pending and book and q in _YES:
        return _read(pending, book)
    state = {k: v for k, v in state.items() if k != "proposta_atto"}
    if pending and q in _NO:
        return "D’accordo. Quale punto vuole approfondire?", "", state
    back = _BACK.match(q)
    if back:
        if not book:
            return "Da quale documento riprendiamo?", "", state
        rest = q[back.end():].strip()
        if not rest:
            previous = book.get("tema_atto")
            return _read(previous if previous in _TOPICS else "riepilogo", book)
        return turno(rest, book, "")
    day = _DAY.fullmatch(q)
    if day and not state.get("disputed") and (state.get("agenda_turno") or re.search(r"\b(?:agenda|impegni|abbiamo|messo|messi|punto)\b", q)):
        text, source, after = giornata(day[1].removeprefix("la ").replace("prossima settimana", "settimana prossima"))
        after = dict(after, agenda_turno=True)
        if book:
            after["sospeso"] = book
        return text, source, after
    if not state.get("atto") or not book:
        return turno(question, state, opened)
    if "pagina_termini" in book:
        if state.get("offer") == "seguito_termini" and q in _NO:
            return "Va bene. Quale punto dell’atto vuole verificare?", "", book
        if ((state.get("offer") == "seguito_termini" and q in _YES)
                or q in {"e poi", "vai avanti", "continua pure", "si continua pure", "prosegui pure",
                         "quali altri termini", "quali sono gli altri termini", "leggimi il seguito"}):
            return leggi_atto("continua", "continua", book, "")
        if q in {"me lo ripeti", "ripeti", "non ho sentito", "puoi ripetere", "puoi ripeterlo", "come dicevi"}:
            return _read("fonte", book)
    if state.get("offer") == "termine_note":
        if q in _YES:
            return _read("termini", book)
        if q in _NO:
            return "Va bene. Restiamo sullo stesso documento.", "", book
    if _MODALITA.fullmatch(q):
        return leggi_atto(question, "modalita udienza", book, "")
    if re.fullmatch(r"(?:(?:e|ma|invece|quindi|allora) )*(?:l invito|cosa dice l invito|"
                    r"(?:che cosa|cosa|che) (?:ci |mi )?invita a fare(?: il giudice)?|"
                    r"a (?:che cosa|cosa) (?:ci |mi )?invita(?: il giudice)?|"
                    r"qual e l invito(?: del giudice)?)", q):
        return _read("contenuto_invito", book)
    if _ORARIO_INVITO.fullmatch(q):
        return _read("invito", book)
    if _RETTIFICA_TERMINE.fullmatch(q):
        return leggi_atto(question, "termine rettifica", book, "")
    if _SCADENZA_NOTE.fullmatch(q):
        return _read("termini", book)
    if q in {"me lo ripeti", "ripeti", "non ho sentito", "puoi ripetere", "puoi ripeterlo", "come dicevi"}:
        previous = book.get("tema_atto")
        return _read(previous if previous in _TOPICS else "riepilogo", book)
    if q in {"ciao", "buongiorno", "buonasera", "salve", "buongiorno lex", "ciao lex"}:
        return q.split()[0].capitalize() + ", avvocato. Riprendiamo dal documento di prima?", "", dict(book, offer="ripresa_atto")
    if state.get("offer") == "ripresa_atto":
        if q in _NO:
            return "Va bene. Da dove partiamo?", "", {}
        if q in _YES:
            return _read("riepilogo", book)
        state = book
    change = re.fullmatch(
        r"(?:(?:no|aspetta|scusa) )?(?:non |lascia perdere )"
        r"(?:il termine|il deposito|la scadenza|l udienza|la decisione|le richieste|la richiesta) "
        r"(?:(?:ma|volevo|intendevo|mi interessa|parlavo di) )*"
        r"(il termine|il deposito|la scadenza|l udienza|la decisione|le richieste|la richiesta)", q)
    if change:
        topic = {"l udienza": "udienza", "la decisione": "decisione",
                 "le richieste": "domande", "la richiesta": "domande"}.get(change[1], "termini")
        return _read(topic, book)
    if q in {"non ho capito", "puoi spiegarti meglio", "me lo spieghi meglio", "in parole semplici",
             "in pratica", "cosa significa in concreto", "fammi capire meglio"}:
        if book.get("tema_atto") == "udienza":
            return leggi_atto(question, "modalita udienza semplice", book, "")
        return _read("riepilogo", book)
    if re.fullmatch(r"(?:quindi |allora )?(?:cosa |che cosa )?(?:ha chiesto|chiedeva) (?:la parte|la controparte) e (?:invece )?(?:cosa |che cosa )?ha (?:deciso|disposto) il giudice", q):
        return _read("riepilogo", book)
    try:
        return turno(question, state, opened)
    except Clarify as exc:
        if exc.repair != "topic" or not 4 <= len(q.split()) <= 36 or len(q) > 220:
            raise
        if re.search(r"\b(?:cliente|causa|pratica|fascicolo|altro|altra|rg|studio|agenda|pec|\d+)\b", q):
            raise
        from web.services import lex_colloquio_fonti as db
        if not db.allowed("fascicoli.leggi") or not db.case_by_id(book["case"]):
            raise PermissionError from None
        try:
            suggestion = _proposta(q, book.get("tema_atto", ""))
        except Exception:
            suggestion = ""
        if suggestion not in _TOPICS or suggestion == state.get("ultima_proposta"):
            raise
        return ("Vuole che controlli " + _TOPICS[suggestion][0] + "?", "",
                dict(book, proposta_atto=suggestion, ultima_proposta=suggestion))
