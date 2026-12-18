"""Richieste dette alla segretaria al telefono → comandi governati di Lex AI (note, atti, invii, correzioni).

Completa ``lex_colloquio_comandi`` (scadenze, appuntamenti, attività, bozze di messaggi, ore). Qui si traduce
soltanto: i permessi, le verifiche e il codice di conferma monouso restano dei gestori nativi di Lex AI.

* **Note sul fascicolo** → ``lex/http_modifica_note_fascicolo.py`` («aggiungi in chat la nota “…” al fascicolo id …»),
  che prepara la modifica con conferma (``lex/http_modifica_dati_fascicolo.py``).
* **Note generali**: il software non ha un archivio di note slegate dalle pratiche; la nota diventa un promemoria
  in Agenda (``lex/http_crea_appuntamento.py``), con giorno e ora chiesti all'avvocato e verifica dei conflitti.
* **Atti** → compilatore dei modelli con l'anagrafica del fascicolo (``lex/http_template_bridge.py``,
  ``lex/bozza_atto_runtime.py``): la bozza si salva solo con la conferma «Salva la bozza nel fascicolo».
* **Invio di email e PEC** → ``lex/http_bozza_messaggio.py`` nella forma «invia …», che non spedisce: propone
  «Conferma invio …» (``lex/http_invia_messaggio_telefono.py``). A voce l'invio parte solo con «confermo l'invio».
* **Correzione di una bozza** → ``lex/http_regole_studio.modifica_testo_bozza_passi_http_payload``: sostituzione
  di un passaggio con conferma; la versione precedente resta nello storico del documento
  (``web/services/bozze_passi_runtime.scrivi_pdf``).

Nulla viene inventato: se manca il fascicolo, il testo o il passaggio da correggere, si chiede.
Depositi e invii sui portali non si traducono: restano in preparazione (``lex_colloquio_comandi.deposito_a_voce``).
"""
from __future__ import annotations

import re
from datetime import date
from html import unescape

_QUESTA = r"(?:(?:su|in|per|a|di)\s+quest[ao]\s+(?:pratica|causa|fascicolo)|(?:sulla|nella|per la|alla|della)\s+pratica\s+(?:aperta|corrente)|(?:sul|nel|per il|al|del)\s+fascicolo\s+(?:aperto|corrente))"
_PRATICA = r"(?:(?:sulla|nella|per la|alla|della)\s+(?:pratica|causa)|(?:sul|nel|per il|al|del)\s+fascicolo)\s+"
_FINE_NOME = r"(?=\s*[:,;]|\s+(?:che|di|dicendo|scrivendo|con scritto|con testo|testo)\b|\s*$)"
_NOTA = re.compile(
    r"\b(?:prend\w+|segn\w+|annot\w+|scriv\w+|aggiung\w+|mett\w+|inserisc\w+|appunt\w+)\s+(?:(?:mi|ti|ci)\s+)?"
    r"(?:(?:una|la|un|questa|questo|un['’])\s*)?(?:nota|appunto|annotazione)\b(.*)", re.IGNORECASE | re.DOTALL)
_ANNOTA = re.compile(r"^\s*(?:(?:per favore|lex|allora|senti)\s+)*(?:annota|appunta)(?:ti|mi|lo|la)?\b(?!\s+(?:una|la|un)?\s*(?:nota|appunto))(.*)",
                     re.IGNORECASE | re.DOTALL)
_GENERALE = re.compile(r"^\s*(?:generale|in generale|generica|per me|personale|dello studio|per lo studio)\b", re.IGNORECASE)
_ATTI = (r"lettera di diffida|diffida ad adempiere|diffida|messa in mora|atto di citazione|citazione|"
         r"ricorso per decreto ingiuntivo|ricorso|decreto ingiuntivo|comparsa di costituzione e risposta|comparsa conclusionale|"
         r"comparsa|memoria difensiva|memoria di replica|memoria|atto di precetto|precetto|procura alle liti|procura|istanza|"
         r"querela|denuncia|reclamo|atto di appello|appello|opposizione|atto di pignoramento|pignoramento|transazione|"
         r"note di trattazione scritta|note scritte|nota di iscrizione a ruolo|conferimento d['’ ]?incarico|contratto|parere|lettera")
_ATTO = re.compile(
    r"\b(?:prepar\w+|redig\w+|scriv\w+|stend\w+|predispon\w+|compil\w+|crea\w*|genera\w*|fammi|facciamo|mi serve|mi occorre|vorrei)\s+"
    r"(?:(?:mi|ci)\s+)?(?:(?:una|un|uno|la|il|le|l['’])\s*)?(?:bozza\s+(?:di|del|della|dell['’]|per)\s*(?:(?:una|un|l['’])\s*)?)?"
    rf"({_ATTI})\b(.*)", re.IGNORECASE | re.DOTALL)
_INVIA_BOZZA = re.compile(r"(?:(?:si|ok|va bene|bene|perfetto|allora) )?(?:adesso |ora )?(?:invia|manda|spedisci|inoltra)(?:la|lo|gliela|glielo)?"
                          r"(?: pure| adesso| ora| subito| al cliente| la pec| la mail| l email| il messaggio)*")
_CORREZIONE = re.compile(r"\b(?:corregg\w+|sostituisc\w+|modific\w+|cambia\w*|rettific\w+)\b", re.IGNORECASE)
_OGGETTO_CORREZIONE = re.compile(r"\b(?:bozza|bozze|documento|atto|testo|diffida|ricorso|memoria|comparsa|lettera|istanza|precetto)\b", re.IGNORECASE)
_CODA_SOSTITUZIONE = (r"\s+(?:la parola\s+|le parole\s+|il testo\s+|la frase\s+)?[«“\"']?(.+?)[»”\"']?\s+(?:con|in)\s+"
                      r"(?:la parola\s+|le parole\s+|il testo\s+|la frase\s+)?[«“\"']?(.+?)[»”\"'.]?\s*$")
# Prima il verbo che introduce il passaggio («sostituisci X con Y»); «correggi X in Y» solo se quello manca.
_SOSTITUZIONE = re.compile(r"\b(?:sostituisc\w+|cambia\w*|rimpiazza\w*)" + _CODA_SOSTITUZIONE, re.IGNORECASE | re.DOTALL)
_SOSTITUZIONE_CORREGGI = re.compile(r"\b(?:corregg\w+|rettific\w+)(?!\s+(?:la|il|l['’]|nella|nel|questa|questo)\s*(?:bozza|documento|atto)\b)"
                                    + _CODA_SOSTITUZIONE, re.IGNORECASE | re.DOTALL)
_NEGAZIONE = {"no", "no grazie", "niente", "lascia stare", "lascia perdere", "annulla", "non importa", "nessuna", "nessuno"}


def _pulito(testo: str, massimo: int) -> str:
    """Testo dettato pronto per un comando fra virgolette: senza virgolette interne, con la maiuscola iniziale."""
    testo = " ".join(str(testo or "").split()).strip(" ,;:.«»“”\"")
    testo = re.sub(r"[«»“”\"]", "'", testo)
    testo = testo[:massimo].rstrip()
    return testo[:1].upper() + testo[1:]


def fascicolo_del_discorso(state: dict, opened: str = "") -> str:
    """La pratica di cui si sta parlando: quella aperta a schermo o quella del contesto del colloquio."""
    return str(opened or state.get("case") or (state.get("udienza") or {}).get("case") or state.get("ultimo_fascicolo") or "")


NON_ACCESSIBILE = "Non trovo questa pratica fra quelle a cui ha accesso. Mi dice il cliente o il numero di ruolo?"


def _accessibile(chiave: str) -> bool:
    """Il fascicolo esiste ed è visibile all'utente (permesso «fascicoli.leggi» e visibilità del cliente)."""
    from web.services import lex_colloquio_fonti as db

    if not chiave:
        return False
    try:
        return db.case_by_id(chiave) is not None
    except Exception:  # archivio non leggibile: senza certezza sull'accesso la pratica non si usa
        return False


def _fascicolo(testo: str, state: dict, opened: str) -> tuple[str, str, str, bool]:
    """(ID del fascicolo, domanda di chiarimento, testo senza il riferimento alla pratica, pratica detta espressamente).

    L'ID arriva dalla pagina aperta (dato del browser), dal contesto o dal nome detto: prima di usarlo per leggere,
    elencare o nominare qualunque cosa si verifica che l'utente possa accedere al fascicolo (art. 32 Reg. UE
    2016/679; segreto professionale, art. 13 L. 247/2012). Se non può, la risposta è generica e senza nomi.
    """
    from web.services.lex_colloquio_comandi import fascicolo_unico

    chiave, domanda, resto, detta = fascicolo_del_discorso(state, opened), "", testo, False
    if m := re.search(r"\s*" + _QUESTA, testo, re.IGNORECASE):
        resto, detta = (testo[:m.start()] + " " + testo[m.end():]).strip(), True
    else:
        m = re.search(r"\s*" + _PRATICA + r"(.+?)" + _FINE_NOME, testo, re.IGNORECASE)
        if m and m[1].strip():
            chiave, domanda = fascicolo_unico(m[1].strip())
            resto, detta = (testo[:m.start()] + " " + testo[m.end():]).strip(), True
    if chiave and not _accessibile(chiave):
        return "", NON_ACCESSIBILE, resto, detta
    return chiave, domanda, resto, detta


def _etichetta(chiave: str) -> str:
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_colloquio_studio import label, short

    pratica = db.case_by_id(chiave)
    return short(label(pratica), 90) if pratica else ""


def _esito(comando="", chiarimento="", aperto="", stato=None, tipo="") -> dict:
    return {"comando": comando, "chiarimento": chiarimento, "aperto": aperto, "stato": stato or {}, "tipo": tipo}


# ---------------------------------------------------------------- note
def _nota(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    m = _NOTA.search(question) or _ANNOTA.search(question)
    if not m:
        return None
    resto = m[1]
    generale = bool(_GENERALE.search(resto.lstrip(" ,:")))
    if generale:
        resto = _GENERALE.sub("", resto.lstrip(" ,:"), count=1)
        chiave, domanda, detta = "", "", False
    else:
        chiave, domanda, resto, detta = _fascicolo(resto, state, opened)
    if domanda:
        return _esito(chiarimento=domanda, stato={"operazione": question[:240]})
    testo = re.sub(r"^\s*[:,;]?\s*(?:che dice|dicendo|scrivendo|con scritto|con testo|testo|che|di)?\s*[:,]?\s*", "", resto,
                   count=1, flags=re.IGNORECASE)
    testo = _pulito(testo, 480)
    if len(testo) < 3:
        return _esito(chiarimento="Mi dica pure il testo della nota.", stato={"operazione": question[:240]})
    if detta and not chiave:
        return _esito(chiarimento="Di quale pratica parliamo? Mi dica il cliente o il numero di ruolo.",
                      stato={"operazione": question[:240]})
    if chiave:
        return _esito(f"aggiungi in chat la nota “{testo}” al fascicolo id {chiave}", aperto=chiave)
    return _esito(chiarimento=("La nota non è legata a una pratica: gliela segno come promemoria in agenda. "
                               "Per quale giorno e a che ora?"), stato={"nota_generale": testo[:200]})


def nota_generale_in_sospeso(question: str, state: dict, oggi: date) -> dict | None:
    """Giorno e ora del promemoria per una nota generale già dettata («domani alle 9»)."""
    from web.services.lex_colloquio_comandi import _data, _ora
    from web.services.lex_colloquio_studio import norm

    testo = state.get("nota_generale")
    if not testo:
        return None
    if norm(question) in _NEGAZIONE:
        return _esito(chiarimento="Va bene, non ho segnato nulla.")
    giorno, ora = _data(question, oggi), _ora(question)
    if not giorno:
        return _esito(chiarimento="Per quale giorno le segno il promemoria?", stato={"nota_generale": testo})
    if giorno < oggi:
        return _esito(chiarimento="Quel giorno è già passato. Per quale giorno lo segno?", stato={"nota_generale": testo})
    if not ora:
        return _esito(chiarimento="A che ora?", stato={"nota_generale": testo, "nota_giorno": giorno.isoformat()})
    return _esito(f"crea un promemoria “Nota: {testo}” il {giorno:%d/%m/%Y} alle {ora}")


def nota_generale_ora(question: str, state: dict) -> dict | None:
    """Solo l'ora, quando il giorno è già stato detto."""
    from web.services.lex_colloquio_comandi import _ora
    from web.services.lex_colloquio_studio import norm

    testo, giorno = state.get("nota_generale"), state.get("nota_giorno")
    if not (testo and giorno):
        return None
    if norm(question) in _NEGAZIONE:
        return _esito(chiarimento="Va bene, non ho segnato nulla.")
    ora = _ora(question) or _ora("alle " + question.strip())
    if not ora:
        return _esito(chiarimento="Mi dice l’ora, per esempio «alle 9»?", stato={"nota_generale": testo, "nota_giorno": giorno})
    return _esito(f"crea un promemoria “Nota: {testo}” il {date.fromisoformat(giorno):%d/%m/%Y} alle {ora}")


# ---------------------------------------------------------------- atti
def _atto(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    m = _ATTO.search(question)
    if not m or re.search(r"\b(?:pec|e-?mail|mail|sms|whatsapp|messaggio)\b", question[:m.start(1)], re.IGNORECASE):
        return None
    atto, resto = m[1].lower(), m[2]
    if re.match(r"\s+(?:al|alla|a)\s+(?:cliente|signor|sig)\b.*\b(?:con oggetto|oggetto)\b", resto, re.IGNORECASE):
        return None  # «scrivi una lettera al cliente con oggetto…» è un messaggio, non un atto
    chiave, domanda, resto, detta = _fascicolo(resto, state, opened)
    if domanda:
        return _esito(chiarimento=domanda, stato={"operazione": question[:240]})
    if not chiave:
        return _esito(chiarimento=f"Per quale pratica preparo {_articolo(atto)} {atto}? Mi dica il cliente o il numero di ruolo.",
                      stato={"atto_in_sospeso": question[:240]})
    dettaglio = " ".join(resto.split()).strip(" ,;:.")
    dettaglio = re.sub(r"\b(?:per favore|grazie)\b", "", dettaglio, flags=re.IGNORECASE).strip(" ,")
    comando = f"Preparami {_articolo(atto)} {atto}" + (f" {dettaglio}" if dettaglio else "") + " per il cliente di questo fascicolo"
    return _esito(comando, aperto=chiave, stato={"case": chiave}, tipo="atto")


def atto_in_sospeso(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    """La pratica detta dopo «Per quale pratica preparo la diffida?»."""
    from web.services.lex_colloquio_comandi import fascicolo_unico
    from web.services.lex_colloquio_studio import norm

    sospesa = state.get("atto_in_sospeso")
    if not sospesa:
        return None
    if norm(question) in _NEGAZIONE:
        return _esito(chiarimento="Va bene, non ho preparato nulla.")
    nome = re.sub(r"^\s*(?:(?:per|nella|sulla|della)\s+(?:la\s+)?(?:pratica|causa)|(?:per il|nel|sul|del)\s+fascicolo|per|quella di|quello di)\s+",
                  "", question.strip(" .?!"), flags=re.IGNORECASE)
    chiave, domanda = fascicolo_unico(nome)
    if not chiave:
        return _esito(chiarimento=domanda, stato={"atto_in_sospeso": sospesa})
    return _atto(sospesa, {"case": chiave}, "", oggi)


def _articolo(atto: str) -> str:
    if atto[0] in "aeiou":
        return "un" if atto.split()[0] in {"atto", "appello"} else "un’"
    return "un" if atto.split()[0] in {"ricorso", "decreto", "precetto", "reclamo", "pignoramento", "contratto", "parere",
                                       "conferimento"} else ("delle" if atto.startswith("note") else "una")


# ---------------------------------------------------------------- invio della bozza appena riletta
def invio_della_bozza(question: str, state: dict) -> dict | None:
    """«Inviala» dopo una bozza di email o PEC: diventa la proposta di invio, che parte solo con «confermo l'invio»."""
    from web.services.lex_colloquio_studio import norm

    bozza = state.get("bozza_messaggio")
    if not _INVIA_BOZZA.fullmatch(norm(question)):
        return None
    if not bozza:
        return _esito(chiarimento="Non ho una bozza pronta da inviare. Mi dica a chi scrivere, con quale oggetto e che cosa dire: "
                                  "gliela preparo e gliela rileggo prima dell’invio.")
    comando = re.sub(r"^prepara una bozza\s+", "invia una ", bozza, count=1)
    return _esito(comando) if comando != bozza else None


# ---------------------------------------------------------------- correzione di una bozza
def _testo_bozza(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "\n", html or ""))


def _passaggio(testo: str, detto: str) -> list[str]:
    """Passaggi del testo che corrispondono a quello detto, senza badare a maiuscole, spazi e apostrofi."""
    parole = re.findall(r"[^\W_]+", detto, re.UNICODE)
    if not parole:
        return []
    schema = r"[\s'’`.,;:()\-]*".join(re.escape(p) for p in parole)
    return [m[0] for m in re.finditer(r"(?<![^\W_])" + schema + r"(?![^\W_])", testo, re.IGNORECASE)
            if "\n" not in m[0]]


def _correzione(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    if not (_CORREZIONE.search(question) and _OGGETTO_CORREZIONE.search(question)):
        return None
    sostituzione = _SOSTITUZIONE.search(question) or _SOSTITUZIONE_CORREGGI.search(question)
    if not sostituzione and not re.search(r"\b(?:bozza|documento|atto)\b", question, re.IGNORECASE):
        return None
    chiave, domanda, _resto, _detta = _fascicolo(question, state, opened)
    if domanda:
        return _esito(chiarimento=domanda, stato={"operazione": question[:240]})
    if not chiave:
        return _esito(chiarimento="Di quale pratica è il documento da correggere? Mi dica il cliente o il numero di ruolo.",
                      stato={"operazione": question[:240]})
    from web.services.bozze_passi_runtime import payload_bozze
    from web.services.lex_colloquio_studio import norm

    if not _accessibile(chiave):  # nessun elenco e nessun titolo di bozza senza accesso al fascicolo
        return _esito(chiarimento=NON_ACCESSIBILE)
    bozze = payload_bozze(chiave).get("bozze") or []
    if not bozze:
        return _esito(chiarimento=("In questa pratica non ci sono bozze che posso correggere a voce. Posso correggere le bozze "
                                   "preparate dal software; gli altri documenti si modificano dall’editor del fascicolo, dove "
                                   "resta lo storico delle versioni. Vuole che le prepari una bozza?"), stato={"case": chiave})
    q = norm(question)
    scelte = [b for b in bozze if any(w in q.split() for w in norm(b["titolo"]).split() if len(w) > 4)] or bozze
    if len(scelte) > 1:
        elenco = "; ".join(f"{i}. {b['titolo']}" for i, b in enumerate(scelte[:4], 1))
        return _esito(chiarimento=f"In questa pratica ci sono più bozze: {elenco}. Quale correggo?",
                      stato={"operazione": question[:240], "case": chiave})
    bozza = scelte[0]
    if not sostituzione:
        return _esito(chiarimento=f"Nella bozza «{bozza['titolo']}» che cosa sostituisco, e con che cosa? "
                                  "Per esempio: «sostituisci dieci giorni con quindici giorni».",
                      stato={"operazione": question[:240], "case": chiave})
    from web.blueprints.api_v1_passaggi import _bozza_accessibile

    voce = _bozza_accessibile(chiave, bozza["documentoId"], scrittura=True)
    if voce is None:
        return _esito(chiarimento="Con il suo profilo non posso modificare questa bozza.")
    detto, nuovo = sostituzione[1].strip(" ,;:"), _pulito(sostituzione[2], 1000)
    nuovo = re.sub(r"\s+(?:nella|nel|della|del|sulla|sul)\s+(?:bozza|documento|atto|pratica|fascicolo)\b.*$", "", nuovo,
                   flags=re.IGNORECASE).strip()
    trovati = _passaggio(_testo_bozza(voce.testo_html), detto)
    if not trovati:
        return _esito(chiarimento=f"Nella bozza «{bozza['titolo']}» non trovo «{detto}». Me lo ripete come è scritto nel testo?",
                      stato={"case": chiave})
    if len(set(trovati)) > 1 or len(trovati) > 1:
        return _esito(chiarimento=f"«{detto}» compare {len(trovati)} volte nella bozza. Mi dica qualche parola in più del "
                                  "passaggio da correggere.", stato={"case": chiave})
    prima = trovati[0]
    if prima[:1].islower():
        nuovo = nuovo[:1].lower() + nuovo[1:]
    if not nuovo or "»" in prima or "»" in nuovo:
        return _esito(chiarimento="Mi ripete il testo corretto?", stato={"case": chiave})
    return _esito(f"sostituisci nella bozza dei prossimi passi id {bozza['documentoId']} del fascicolo id {chiave} "
                  f"il testo «{prima}» con «{nuovo}»", aperto=chiave, stato={"case": chiave})


# ---------------------------------------------------------------- consultazioni del fascicolo
_CONSULTAZIONI = [
    (r"\b(?:pec|posta certificata|comunicazioni)\b.*\b(?:pratica|causa|fascicolo)\b", "mostra le PEC del fascicolo id {id}"),
    (r"\b(?:conto economico|quanto (?:ha|abbiamo) (?:incassato|fatturato|speso)|situazione economica|economia)\b.*\b(?:pratica|causa|fascicolo)\b",
     "mostra il conto economico del fascicolo id {id}"),
    (r"\b(?:registro di cancelleria|stato (?:del|nel) registro|cosa risulta in cancelleria)\b",
     "mostra lo stato del registro di cancelleria del fascicolo id {id}"),
    (r"\b(?:storico|versioni) (?:delle versioni )?(?:del|di quel|dell) (?:documento|atto)\b", ""),
]


def _consultazione(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    from web.services.lex_colloquio_studio import norm

    q = norm(question)
    if re.match(r"(?:prepar|scriv|invi|mand|redig|compon)", q):
        return None
    for parlata, comando in _CONSULTAZIONI:
        if not comando or not re.search(parlata, q):
            continue
        chiave, domanda, _resto, _detta = _fascicolo(question, state, opened)
        if domanda:
            return _esito(chiarimento=domanda)
        if not chiave:
            return _esito(chiarimento="Di quale pratica parliamo? Mi dica il cliente o il numero di ruolo.")
        return _esito(comando.format(id=chiave), aperto=chiave, stato={"case": chiave})
    return None


_TERMINE = re.compile(r"\b(?:calcola\w*|conta\w*|quando scade|qual e|dimmi)\b.*\btermine di (\d{1,4}) (giorni|mesi|anni)\b.*?\b(?:dal|dall|da|a partire dal|decorrenti dal)\b(.+)$")


def _termine(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    """«Calcola il termine di 30 giorni dal 15 dicembre» → la forma con la data gg/mm/aaaa del calcolatore certo."""
    from web.services.lex_colloquio_comandi import _data
    from web.services.lex_colloquio_studio import norm

    m = _TERMINE.search(norm(question))
    if not m or re.search(r"\b\d{1,2}/\d{1,2}/\d{4}\b", question):
        return None
    giorno = _data(m[3], oggi)
    if not giorno:
        return None
    if re.search(r"\b(?:19|20)\d\d\b", m[3]) is None and (giorno.month, giorno.day) != (2, 29) \
            and not re.search(r"\b(?:oggi|domani|dopodomani|ieri|prossim\w+|scors\w+)\b", m[3]):
        # Giorno e mese senza anno: vale la data più vicina a oggi (il termine decorre quasi sempre da un fatto recente).
        giorno = min((giorno.replace(year=oggi.year + delta) for delta in (-1, 0, 1)), key=lambda d: abs((d - oggi).days))
    return _esito(f"Calcola il termine di {m[1]} {m[2]} dal {giorno:%d/%m/%Y}")


def comando_segretaria(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    """Traduce la richiesta; None se non è una di queste. Il risultato ha comando, chiarimento, aperto, stato."""
    for traduttore in (lambda: nota_generale_ora(question, state), lambda: nota_generale_in_sospeso(question, state, oggi),
                       lambda: atto_in_sospeso(question, state, opened, oggi), lambda: invio_della_bozza(question, state),
                       lambda: _correzione(question, state, opened, oggi), lambda: _nota(question, state, opened, oggi),
                       lambda: _atto(question, state, opened, oggi), lambda: _consultazione(question, state, opened, oggi),
                       lambda: _termine(question, state, opened, oggi)):
        esito = traduttore()
        if esito is not None:
            return esito
    return None
