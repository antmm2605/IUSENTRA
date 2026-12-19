"""Lettura estrattiva degli atti accessibili, senza generare decisioni o termini."""
import re
from datetime import datetime
from hashlib import sha256

from web.services import lex_colloquio_fonti as db
from web.services.lex_colloquio_studio import Clarify, label, norm, reference, resolve, rg, short
from web.services.lex_rinvii_cumulativi import gruppo_rinvio

TEMI = {
    "decisione": r"\bp\W*q\W*m\b|\b(?:dispone|ordina|decide|condanna|dichiara|accoglie|rigetta|revoca|fissa|anticipa|rinvia|sostituisce)\b",
    "termini": r"\b(?:entro|termine|termini|perentori\w*|non oltre|a pena di|giorni|scadenza)\b",
    "udienza": r"\b(?:udienz\w*|comparizione|trattazione|note scritte|rinvia|anticipa|differisce|discussione)\b",
    "domande": r"\b(?:chiede|conclusioni|domanda|voglia|istanze|ricorre|richiede)\b",
    "motivazione": r"\b(?:motivi|motivazione|in diritto|ritenuto|considerato|osserva|rilevato)\b",
    "importi": r"€|\b(?:euro|spese|compens\w+|liquida|interessi|somma)\b",
    "norme": r"\b(?:artt?\.|articol[oi]|legge|decreto legislativo|d\.lgs\.)",
}
TIPI = r"decreto|ordinanza|sentenza|ricorso|memoria|verbale|provvedimento|citazione|comparsa"
TEMI_DOMANDA = {
    "decisione": r"decis\w*|deciso|pronunciato|accolto|rigettato|stabilisce|dispositivo|dispo\w+|ordinato|stabilito|p q m",
    "termini": r"termin\w*|scad\w*|entro quando|quanto tempo|quanti giorni|fino a quando",
    "udienza": r"udienz\w*|note scritte|trattazione",
    "domande": r"domand\w*|conclusioni|chiede|chiesto|richiest[eo]|domandato",
    "motivazione": r"motiv\w*|perche|ragioni",
    "importi": r"import\w+|somme|spese|quanto|euro",
    "norme": r"articoli|norme|riferimenti normativi",
}


_DOMANDA_FONTE = {
    "dove lo leggi", "dove lo legge", "in quale passaggio", "da quale passaggio",
    "qual e la fonte", "da quale documento", "mi indica la fonte",
}
_CONTINUA_ATTO = {"continua", "avanti", "prosegui"}
NUMERO_GIORNI = (r"(?:[1-9][0-9]{0,3}|due|tre|quattro|cinque|sei|sette|otto|nove|dieci|undici|dodici|"
                 r"tredici|quattordici|quindici|sedici|diciassette|diciotto|diciannove|venti|trenta|"
                 r"quaranta|quarantacinque|cinquanta|sessanta|novanta|centoventi)")


_DOMANDA_DOPPIA = re.compile(
    r"\be (?:invece )?(?:(?:il giudice|il tribunale|la corte) )?(?:che cosa |cosa )?"
    r"ha (?:disposto|deciso|stabilito)\b|\be (?:la decisione|il dispositivo) del giudice\b")


def tema_domanda(q):
    richiesta_parte = re.search(r"\b(?:chiesto|chiede|chiedeva|domandato|richiesto)\b", q)
    autorita = re.search(r"\b(?:giudice|tribunale|corte|dispositivo)\b", q)
    esito = re.search(r"\b(?:accolt[oa]|rigettat[oa]|respint[oa]|accoglie|rigetta)\b", q)
    comando = re.search(r"\b(?:dispost[oa]|fissat[oa]|decis[oa]|assegnat[oa]|concess[oa]|ha dato)\b", q)
    if autorita and (richiesta_parte or re.search(r"\b(?:richiesta|istanza)\b", q)):
        if re.search(r"\b(?:confronta|confronti|differenza|paragona|paragoni)\b", q) or (
                _DOMANDA_DOPPIA.search(q)):
            return "confronto"
        if esito:
            return "decisione"
        if comando and re.search(r"\b(?:termin[ei]|giorni|scad\w*)\b", q):
            return "termini"
        if comando:
            return "decisione"
    if richiesta_parte:
        return "domande"
    if re.search(r"\b(?:scad\w*|termin[ei]|entro quando|quanti giorni)\b", q):
        return "termini"
    return next((k for k, v in TEMI_DOMANDA.items() if re.search(rf"\b(?:{v})\b", q)), "")


_RILEGGI = re.compile(
    rf"(?:(?:puoi|potresti|mi|per favore) ){{0,3}}rilegg(?:i|imi|ere|ermi|ilo|ila)"
    rf"(?: (?:il |la |l |questo |questa )?(?:{TIPI}|atto|documento|testo))?"
    r"(?: (?:da capo|dall inizio|per favore))?")


def richiesta(q, state):
    if re.search(r"\b(?:invia|firma|deposita|cancella|crea|modifica|elimina|scrivi|redigi)\b", q):
        return False
    if state.get("atti_offset") and q in {"continua", "avanti", "prosegui"}:
        return True
    if "analizza a fondo" in q and ("fascicolo" in q or "pratica" in q):
        return True
    if state.get("atto"):
        if _RILEGGI.fullmatch(q):
            return True
        if q in {"leggi tutto", "leggi il testo", "leggilo", "riassumilo"} | _DOMANDA_FONTE:
            return True
        if q in _CONTINUA_ATTO:
            return "pos" in state or "tema_atto" in state
        if tema_domanda(q) and not re.search(r"\b(?:agenda|studio|prossim\w+|fascicolo|pec|rg|cliente)\b", q):
            return True
    return bool(re.search(rf"\b(?:{TIPI}|atto|documento)\b", q) and
                re.search(r"\b(?:legg\w*|analizz\w*|esamina|riassum\w*|dice|prevede|stabilisce|dispone|contenuto|scritto|risulta|chiede)\b", q)
                and not re.search(r"\b(?:decreto legge|decreto legislativo|decreto ministeriale|articolo \d+|art \d+)\b", q))


def nomi_visibili(case):
    from web.services.preparazione_udienza_documenti import nomi_per_oggetto
    return nomi_per_oggetto(case)


def per_nome(docs, names, query):
    wanted = norm(query)
    if not wanted:
        raise Clarify("Mi indica il nome mostrato nella sezione Documenti?")
    exact = [d for d in docs if names[id(d)] == query]
    if not exact:
        exact = [d for d in docs if norm(names[id(d)]) == wanted]
    matches = exact or [d for d in docs if f" {wanted} " in f" {norm(names[id(d)])} "]
    if not matches:
        raise Clarify("Non trovo questo nome tra i documenti del fascicolo. Dica «documenti» per l’elenco.")
    if len(matches) > 1:
        options = []
        for n, doc in enumerate(docs, 1):
            if doc in matches:
                when = db.instant(doc.data_caricamento)
                date = when.strftime("%d/%m/%Y") if when else "data non indicata"
                options.append(f"Numero {n}, {names[id(doc)]}, {date}.")
                if len(options) == 3:
                    break
        raise Clarify(f"Trovo {len(matches)} corrispondenze. " + " ".join(options) +
                      " Quale leggo? Dica «leggi documento» e il numero.")
    return matches


def nome_richiesto(question):
    text = question.strip().rstrip("?!")
    text = re.sub(r"^(?:(?:buon ?giorno|buona ?sera|ciao|salve|lex|senti|per favore)[, !]+){1,4}",
                  "", text, flags=re.I)
    text = re.sub(r"^(?:no[, ]+)?(?:mi riferivo al|intendevo il|volevo dire il)\s+"
                  r"(?=(?:file|documento|atto)\s+)", "leggi il ", text, flags=re.I)
    for ending in ("qual è la fonte", "qual e la fonte", "per favore", "grazie"):
        if len(text) > len(ending) and text[-len(ending):].lower() == ending:
            prefix = text[:-len(ending)]
            if prefix[-1] in "., ":
                text = prefix.rstrip("., ")
            break
    verb = re.match(r"(?:(?:lex|per favore|mi|puoi)\s+){0,4}(?:leggi(?:mi)?|analizza|riassumi|esamina|cosa dice)\s+", text, re.I)
    rest = text[verb.end():] if verb else text
    doc = re.search(r"\b(?:documento|file|atto)\s+", rest, re.I)
    if doc:
        rest = rest[doc.end():]
    explicit = re.match(r"(?:dal nome|chiamato|intitolato|denominato)\s+", rest, re.I)
    if explicit and doc:
        rest = rest[explicit.end():]
    elif not verb:
        return ""
    if rest.startswith(("«", "“", '"')) and rest.rstrip(".").endswith(("»", "”", '"')):
        return rest.rstrip(".")[1:-1].strip()
    if re.fullmatch(r"[^/\\]{1,180}\.(?:pdf|docx|p7m|eml)(?:\.p7m)?\.?", rest, re.I):
        return rest.rstrip(".")
    if not doc:
        return ""
    if not explicit and re.fullmatch(r"(?:numero )?(?:\d+|uno|due|tre|quattro|cinque|sei|sette|otto|nove|dieci)"
                                     r"(?: .*)?|(?:del |nel |di |rg |r g ).*", norm(rest)):
        return ""
    return rest.strip()


_BUSTA_O_RICEVUTA = re.compile(r"\s*(?:COPIA NON CRITTOGRAFATA\b|DEPOSITO TELEMATICO\b|ACCETTAZIONE\s*:|CONSEGNA\s*:|"
                               r"AVVISO DI (?:NON |MANCATA )?\w+\s*:|POSTA CERTIFICATA\b)", re.IGNORECASE)


def documenti(case):
    return sorted((d for d in case.documenti if not getattr(d, "eliminato_il", "")),
                  key=lambda d: db.instant(d.data_caricamento) or datetime.min, reverse=True)


def testo(case, doc, name):
    from web.services.archivio_letture_runtime import _testo_nativo, _testo_ocr, testi_indice_archivio

    try:
        body = _testo_ocr(doc) if doc.hash_sha256 else ""
        origine = "ocr"
        if not body.strip():
            origine = "indice"
            body = testi_indice_archivio(case, documento_ids={str(doc.id)}).get(str(doc.id), "")
        if not body.strip() and 0 < doc.dimensione_bytes <= 4_000_000 and doc.nome.lower().endswith(".pdf"):
            origine = "pdf"
            body = _testo_nativo(case.id, doc)
        clean = " ".join(body.split())
        if len(clean) >= 30 and not clean.startswith(("PCTENC", "%PDF")):
            return origine, clean
    except (OSError, ValueError, LookupError):
        pass
    raise Clarify(f"Non ho testo leggibile e verificabile per {name}. Controlli il file o l’OCR.")


_PARTE = re.compile(
    r"\b(?:chiede(?:va)?|richiede(?:va)?|conclude(?:va)?|istanza di|voglia|si domanda|"
    r"si richiede|si chiede|conclusioni delle parti|ha chiesto|propone di)\b", re.I)
_ORDINE = r"dispone|ordina|decide|condanna|dichiara|accoglie|rigetta|revoca|fissa|anticipa|rinvia|differisce|sostituisce|assegna|concede|decreta"
_AUTORITA = r"(?:il giudice(?: del lavoro)?|il tribunale|la corte|il g\.?\s?d\.?\s?l\.?)"
_DISPOSITIVO = re.compile(
    rf"(?i:\b(?:p\W*q\W*m\b\.?|per questi motivi|{_AUTORITA}\s+(?:{_ORDINE})\b))"
    rf"|(?<!\w)(?:{_ORDINE.upper()})\b")
_FISSA_DISCORSIVO = re.compile(r"\bfissa(?=\s+(?:l[’'])?udienza\b)", re.I)
_PREMESSA_DECRETO = re.compile(
    rf"\b{_AUTORITA}\b[^;!?«»]{{0,110}}\b(?:letto|esaminato|visto) il ricorso"
    r"(?: introduttivo)?(?: depositato\b[^;!?«»]{0,90}?)?"
    r"(?:,\s*|\s+)(?:visti gli (?:artt?\.|articoli)\s+[\w., ()-]{1,90}\s+)?$", re.I)


# Solo un dispositivo del verbale con ancoraggio esplicito alla seduta
# corrente prevale su un provvedimento precedente richiamato nel testo.
_VERBALE_PRECEDENTE = re.compile(
    r"(?:^|[.!?;]\s+)con\s+(?:precedente\s+)?(?:decreto|ordinanza|sentenza|provvedimento)\s+del\b", re.I)
_RINVIO_RIFERITO = re.compile(
    r"\b(?:riferisce|riporta|ricorda|afferma|sostiene|richiama|precisa che|secondo la difesa|"
    r"se|ove|qualora|purché|a condizione|con (?:precedente )?(?:decreto|ordinanza|provvedimento) del)\b", re.I)
_VERBALE_ATTUALE = re.compile(
    rf"(?:^|[.!?;]\s+)((?:oggi|all[’']odierna udienza)\s+{_AUTORITA}"
    rf"(?:\s*,\s*(?:sentit[ei] le parti|udite le parti|sentiti i difensori)\s*,)?"
    rf"\s+(?:{_ORDINE})\b)", re.I)


def _dispositivo_verbale_richiamo(body):
    if not re.match(r"\s*verbale\b", body, re.I) or not _VERBALE_PRECEDENTE.search(body):
        return None
    markers = []
    for match in _VERBALE_ATTUALE.finditer(body):
        prefix = body[:match.start(1)]
        if (prefix.count("«") > prefix.count("»") or prefix.count("“") > prefix.count("”")
                or prefix.count('"') % 2):
            continue
        markers.append(match.start(1))
    if len(markers) != 1:
        return ""
    return _PARTE.split(body[markers[0]:], 1)[0]


def _titolo_fissazione(name, origin, warning, body):
    """Il nome integra la testata soltanto se il testo conferma l'origine giudiziaria."""
    if warning or origin == "ocr" or not re.match(r"^decreto (?:di )?fissazione\b", norm(name)):
        return False
    lead = re.split(r"\bil giudice\b", body[:350], maxsplit=1, flags=re.I)
    if len(lead) != 2 or not re.search(
            r"\btribunale\b[^;!?«»]{0,170}\b(?:sezione|sez|lavoro)\b", lead[0], re.I):
        return False
    return not re.search(
        r"\b(?:verbale|ordinanza|sentenza|ricorso|memoria|istanza|comparsa|citazione|bozza|"
        r"fac simile|schema|parte|difesa|allega|richiama|riporta|citato|riferisce|si legge)\b|[«»“”\"]",
        lead[0], re.I)


def dispositivo(body, *, fissazione=False):
    # Un atto di parte può anche citare integralmente un provvedimento precedente.
    heading = re.search(r"\b(?:ricorso|memoria|comparsa|citazione|istanza|sentenza|decreto|ordinanza|verbale|p\W*q\W*m|per questi motivi|il giudice|il tribunale|la corte)\b", body[:500], re.I)
    if heading and heading[0].lower() in {"ricorso", "memoria", "comparsa", "citazione", "istanza"}:
        return ""
    verbale = _dispositivo_verbale_richiamo(body)
    if verbale is not None:
        return verbale
    markers = list(_DISPOSITIVO.finditer(body))
    # Un verbo minuscolo isolato non basta a identificare una decisione.
    if not markers and (fissazione or re.search(r"\bdecreto\b", body[:300], re.I)):
        match = _FISSA_DISCORSIVO.search(body, 0, 700)
        if match:
            lead = body[:match.start()]
            # Appiattire solo i separatori fra le voci della premessa.
            # Usare gli offset originali per l'estratto e i controlli sulle citazioni.
            premessa = re.sub(r"[,;]\s*[-–—•−]?\s*(?=visti gli\b|$)", " ", lead, flags=re.I)
            if (_PREMESSA_DECRETO.search(premessa) and not _PARTE.search(lead)
                    and not _RINVIO_RIFERITO.search(lead)
                    and not re.search(r"\b(?:non|precedente|citato|allegato|riproduce|secondo|riportato|"
                                      r"legge|citazione|richiamato|chiedono|chiedeva|difesa|sostiene|riferito|"
                                      r"riportano|ipotizza|proposta|istanza|domanda|quando|qualora|già)\b", lead, re.I)):
                markers.append(match)
    for marker in sorted(markers, key=lambda m: not re.match(r"p\W*q\W*m|per questi motivi", m[0], re.I)):
        prefix = body[:marker.start()]
        if re.search(r"\b(?:rinvia|differisce|dispone|fissa)\b", marker[0], re.I):
            # Il punto interno a una data non separa il richiamo dal verbo.
            lead = re.split(r"[.!?;]\s+", prefix[-500:])[-1]
            if _RINVIO_RIFERITO.search(lead) or re.search(r"\bsi legge che\b", lead, re.I):
                continue
        if prefix.count("«") > prefix.count("»") or prefix.count("“") > prefix.count("”") or prefix.count('"') % 2:
            continue
        if re.search(r"\b(?:citato|riporta|testualmente|così recita|precedente|ai sensi|come segue)\b[^.]{0,100}$", prefix, re.I):
            continue
        if _PARTE.search(prefix) and not re.match(rf"p\W*q\W*m|per questi motivi|{_AUTORITA}\s", marker[0], re.I):
            if not re.search(r"\b(?:ritenuto|considerato|rilevato|osserva|visti?|esaminati?|sciogliendo)\b", _PARTE.split(prefix)[-1], re.I):
                continue
        if re.search(r"\b(?:chiede|richiede|voglia|istanza|si domanda)\b[^.]{0,80}$", prefix, re.I):
            continue
        section = _PARTE.split(body[marker.start():], 1)[0]
        if re.search(rf"\b(?:{_ORDINE})\b", section, re.I):
            return section
    return ""


_CONFINE_DISPOSITIVO = re.compile(
    r"(?<=;)\s+|(?<!L\.)(?<!l\.)(?<=[.!?])\s+(?=[A-ZÀ-Ü][a-zà-ù]{2,}\b|[A-ZÀ-Ü]{3,}\b|Si\s|(?:avverte|dispone|invita)\b)")
_RICHIAMO_STORICO = re.compile(
    r"\b(?:precedent[ei]\s+(?:provvediment[oi]|decret[oi]|ordinanz[ae]|sentenz[ae])|"
    r"(?:provvediment[oi]|decret[oi]|ordinanz[ae]|sentenz[ae])\s+precedent[ei]|"
    r"altr[oa]\s+(?:procedimento|fascicolo|causa)|"
    r"termine\s+(?:già\s+)?scaduto|"
    r"si\s+(?:cita|richiama|allega|riporta)\b)", re.I)
_ORDINE_INIZIALE = re.compile(rf"^(?:{_AUTORITA}\s+)?(?:{_ORDINE})\b", re.I)

_REVOCA_PRECEDENTE = re.compile(
    rf"^(?:(?:p\W*q\W*m\.?|per questi motivi)\s+)?(?:{_AUTORITA}\s+)?revoca\s+"
    r"(?:il|la)\s+precedente\s+(?:provvedimento|ordinanza|decreto|sentenza)\b"
    r"(?:(?![«“\"']).)*[.;]?$", re.I)


def _clausole_correnti(order, tema):
    clausole = []
    richiamo = False
    for clause in _CONFINE_DISPOSITIVO.split(order):
        if _RICHIAMO_STORICO.search(clause):
            # La revoca è una disposizione attuale; le date del provvedimento
            # revocato non sono però termini del nuovo atto.
            if tema == "decisione" and _REVOCA_PRECEDENTE.fullmatch(clause):
                clausole.append(clause)
                continue
            richiamo = True
            continue
        if not richiamo or _ORDINE_INIZIALE.match(clause):
            clausole.append(clause)
    if not any(re.search(rf"\b(?:{_ORDINE})\b", c, re.I) for c in clausole):
        return []
    return clausole


def _date_nel_passaggio(sample):
    months = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
    dates = []
    for day, month, year in re.findall(
            r"\b(\d{1,2})[./ -]+(\d{1,2}|" + "|".join(months) + r")[./ -]+(20\d\d)\b", sample.lower()):
        try:
            dates.append(datetime(int(year), int(month) if month.isdigit() else months.index(month)+1, int(day)).date())
        except ValueError:
            continue
    return dates


def _avviso_data(sample):
    """Distinguere una data storica da una futura senza generare scadenze."""
    dates = _date_nel_passaggio(sample)
    if dates and max(dates) < datetime.now(db.ROME).date():
        return "La data citata è già trascorsa. Per la prossima udienza occorre controllare gli atti successivi e l’agenda. "
    return ""


_FIRMA = re.compile(r"\b(?:firmato da\s*:|serial#\s*:|firma digitale di\s*:)", re.I)
_TESTATA_PAGINA = re.compile(
    r"^(?:verbale(?: di prima udienza| di udienza)?|ordinanza|sentenza|decreto) "
    r"n\. cronol\. \d{1,10}/\d{4} del \d{1,2}/\d{1,2}/\d{4} RG n\. \d{1,8}/\d{4}\b", re.I)
_FIRMA_PAGINA = re.compile(
    r"firmato da\s*:[^:]{1,160}\bemesso da\s*:[^:]{1,190}\bserial#\s*:\s*[a-f0-9]{1,128}\s+", re.I)


def _testo_prima_della_firma(body):
    """Prosegue solo con identica testata giudiziaria dopo la firma di pagina."""
    body = body.strip()
    header = _TESTATA_PAGINA.match(body)
    parts = []
    pos = 0
    while firma := _FIRMA.search(body, pos):
        parts.append(body[pos:firma.start()].strip())
        block = _FIRMA_PAGINA.match(body, firma.start())
        if not header or not block or not body.startswith(header[0], block.end()):
            break
        pos = block.end() + header.end()
        if pos == len(body) or not body[pos].isspace():
            break
    else:
        parts.append(body[pos:].strip())
    return " ".join(parts).strip()


_RICHIESTA = re.compile(r"\b(?:insist(?:e|ono)|chied(?:e|ono|eva)|richied(?:e|ono)|"
                        r"conclud(?:e|ono)|voglia|ha chiesto|si chiede)\b", re.I)
_RUOLO_PARTE = re.compile(r"\b(?:ricorrente|resistente|attore|attrice|convenuto|convenuta|appellante)\b", re.I)
_PARTE_NOMINATA = rf"(?:(?:il|la|l|alla|al|all|della|del|dell) )?(?:parte )?({_RUOLO_PARTE.pattern})"
_RETTIFICA_PARTE = re.compile(
    rf"non (?:intendevo )?{_PARTE_NOMINATA} (?:(?:ma|invece) )?(?:(?:intendevo|mi riferivo|volevo dire) )?{_PARTE_NOMINATA}")


def seguito_parte(q):
    cambio = _RETTIFICA_PARTE.fullmatch(q)
    if cambio and cambio[1] != cambio[2]:
        return "cosa ha chiesto " + cambio[2]
    domanda = r"(?:che cosa|cosa|cos) (?:voleva|chiedeva|ha chiesto)"
    chi = rf"(?:{_PARTE_NOMINATA}|l altra parte)"
    if re.fullmatch(rf"(?:{domanda} )?{chi}|{chi} {domanda}|(?:la )?(?:richiesta|istanza) {_PARTE_NOMINATA}", q):
        ruolo = _RUOLO_PARTE.search(q)
        return "cosa ha chiesto " + (ruolo[0] if ruolo else "l altra parte")
    return ""


_SOGGETTO = re.compile(
    r"(?:^|[.;:]\s+)((?:il|la) (?:ricorrente|resistente)|il convenuto|la convenuta|la parte(?: (?:attrice|convenuta|ricorrente|resistente))?"
    r"|l[’'](?:attore|attrice|appellante))\s+$", re.I)
_TERMINE_SEMPLICE = re.compile(
    r"(?:P\.Q\.M\. )?(?:Il giudice )?(?:(?:rigetta|respinge) la richiesta\. )?"
    r"(?:assegna|concede) (?:invece )?(?:un )?termine (?:di )?"
    rf"({NUMERO_GIORNI}) giorni\.?", re.I)


def _pagina_clausole(clauses, pagina):
    # Gli estratti lunghi restano contigui. Il segno iniziale distingue
    # il seguito di una frase da una nuova prescrizione autonoma.
    gruppo = 0
    result = ""
    for clause in clauses:
        if result and len(result) + len(clause) + 3 <= 690:
            result += " … " + clause
            continue
        if result:
            if gruppo == pagina:
                return result + " …"
            gruppo += 1
        start = 0
        while len(clause) - start > 690:
            end = clause.rfind(" ", start, start + 690)
            if end <= start:
                # Nessun punto di separazione sicuro (ad esempio testo OCR corrotto).
                return ""
            if gruppo == pagina:
                return ("… " if start else "") + clause[start:end] + " …"
            gruppo += 1
            start = end + 1
        result = ("… " if start else "") + clause[start:]
    return result if gruppo == pagina else ""


def _premessa_istanze(body, fissazione):
    order = dispositivo(body, fissazione=fissazione)
    return body[:body.rfind(order)] if order else body


def _altra_parte(body, fissazione, precedente):
    """Solo due istanze esplicite, una per ciascun ruolo contrapposto."""
    premessa = _premessa_istanze(_testo_prima_della_firma(body), fissazione)
    if not precedente or len(_RICHIESTA.findall(premessa)) != 2:
        return ""
    ruoli = set(_RUOLO_PARTE.findall(premessa.lower()))
    if len(ruoli) != 2 or precedente not in ruoli:
        return ""
    if ruoli != {"ricorrente", "resistente"} and not (
            ruoli & {"attore", "attrice"} and ruoli & {"convenuto", "convenuta"}):
        return ""
    if all(passaggio(body, "domande", fissazione=fissazione, parte=r) for r in ruoli):
        return (ruoli - {precedente}).pop()
    return ""


def passaggio(body, tema, *, pagina=0, fissazione=False, parte=""):
    body = _testo_prima_della_firma(body)
    body = re.sub(r"\s+Il giudice (?:dr\.|dott\.)[^.;]{1,90}$", "", body, flags=re.I).strip()

    if tema in {"domande", "autore"}:
        body = _premessa_istanze(body, fissazione)
        requests = list(_RICHIESTA.finditer(body))
        if parte:
            # Non scegliere l'ultima istanza né dedurre il ruolo dall'ordine delle parti.
            if re.search(r"[«»“”\"]", body):
                return ""
            starts = []
            offset = 0
            for request in requests:
                subject = _SOGGETTO.search(body, offset, request.start())
                offset = request.end()
                if subject and _RUOLO_PARTE.findall(subject[1].lower()) == [parte]:
                    starts.append(subject.start(1))
            if len(starts) != 1:
                return ""
            start = starts[0]
            stop = re.search(r";|[.](?=\s+[A-ZÀ-Ü]|$)", body[start:])
            excerpt = body[start:start+stop.end() if stop else None]
            if len(_RICHIESTA.findall(excerpt)) != 1 or len(excerpt) > 400:
                return ""
            return excerpt.strip()
        if len(requests) > 1:
            return ""
        if tema == "autore":
            if len(requests) != 1 or requests[0][0].lower() not in {"chiede", "richiede", "chiedeva", "ha chiesto"}:
                return ""
            subject = _SOGGETTO.search(body[:requests[0].start()])
            if not subject or re.search(r"[«»“”\"]", body):
                return ""
            start = subject.start(1)
        elif requests:
            start = requests[-1].start()
        if requests:
            stop = re.search(r"[.;](?=\s+[A-ZÀ-Ü]|$)", body[start:])
            return short(body[start:start+stop.end() if stop else None], 400)
        if not re.search(r"\b(?:istanza di|la parte domanda|il ricorrente domanda|conclusioni delle parti)\b", body, re.I):
            return ""
    if tema in {"udienza", "termini", "decisione"}:
        clauses = _clausole_correnti(dispositivo(body, fissazione=fissazione), tema)
        body = " ".join(clauses).strip()
        if not body:
            return ""
        if tema == "decisione":
            if len(body) <= 520:
                return body
            stop = body.rfind(";", 0, 520)
            return body[:stop+1] + " …" if stop > 30 else short(body, 520)
        # I dispositivi spesso elencano più prescrizioni prima del primo punto.
        hits = [c for c in clauses if re.search(TEMI[tema], c, re.I)]
        if tema == "termini" and _invito_orario(body):
            before = re.split(r"\binvita\b", body, maxsplit=1, flags=re.I)[0]
            assigned = re.search(r"\b(?:assegna|concede)\b[^;]{1,550}(?:;|$)", before, re.I)
            if assigned and re.search(TEMI[tema], assigned[0], re.I):
                return assigned[0]
            # L'invito da solo non prova che sia stato assegnato un termine.
            residual = _INVITO_CON_ORA.sub(" ", body)
            hits = [c for c in _CONFINE_DISPOSITIVO.split(residual) if re.search(TEMI[tema], c, re.I)]
        if tema == "termini":
            # Un invito può indicare una durata anche senza menzionare un'ora.
            # Non presentarla come termine assegnato, neppure in una frase mista.
            hits = [c for c in hits if not re.search(r"\binvita\b", c, re.I)]
            specific = [c for c in hits if re.search(r"\b(?:assegna|concede|entro|sino a\w*|fino a\w*|non oltre|giorni)\b", c, re.I)]
            hits = specific or hits
        if tema == "termini":
            return _pagina_clausole(hits, pagina)
        if not hits or len(hits[0]) > 700:
            return ""
        result = hits[0]
        for clause in hits[1:]:
            if len(result) + len(clause) > 690:
                return result + " …"
            result += " … " + clause
        return result
    matches = list(re.finditer(TEMI[tema], body, re.IGNORECASE))
    if not matches:
        return ""
    match = matches[-1] if tema in {"domande", "importi"} else matches[0]
    start = max(0, body.rfind(". ", 0, match.start()) + 2 if ". " in body[:match.start()] else 0)
    if match.start() - start > 100:
        start = body.rfind(" ", match.start() - 90, match.start()) + 1 or match.start()
    end = body.find(". ", match.end())
    sample = body[start:end+1 if end >= 0 else None]
    return ("… " if start else "") + short(sample, 330)


def seleziona(case, docs, pattern, letture, names):
    """Verifica anche le intestazioni recenti di PDF con nome opaco."""
    selected = []
    budget = 4
    for doc in docs:
        meta = names[id(doc)]
        if re.search(pattern, meta, re.IGNORECASE):
            selected.append(doc)
        elif budget and doc.nome.lower().endswith(".pdf") and not re.search(TIPI, meta, re.IGNORECASE):
            budget -= 1
            try:
                origin, body = testo(case, doc, names[id(doc)])
            except Clarify:
                continue
            heading = re.search(rf"\b({TIPI})\b", body[:500], re.IGNORECASE)
            if heading and re.fullmatch(pattern, heading[1], re.IGNORECASE):
                selected.append(doc)
                letture[doc.id] = (origin, body)
    return selected


def _rg_intestazione(text):
    # Solo RG espliciti in intestazione. Escludere date, norme e citazioni successive.
    header = re.split(r"\b(?:P\W*Q\W*M|dispone|fissa|assegna|ordina|premesso|ritenuto|letto|rilevato)\b",
                      text[:550], maxsplit=1, flags=re.I)[0]
    found = {f"{int(m[1])}/{m[2]}" for m in re.finditer(
        r"\b(?:r\s*\.?\s*g\s*\.?|registro generale)\s*(?:(?:n(?:umero)?\.?|[°º:])\s*)*"
        r"(\d{1,8})\s*[/\-]\s*((?:19|20)\d\d)\b", header, re.I)}
    found.update(f"{int(m[1])}/{m[2]}" for m in re.finditer(
        r"\bproc(?:edimento|\.)\s*n\s*[.°º:]?\s*(\d{1,8})\s*/\s*((?:19|20)\d\d)\s+"
        r"r\.?\s*g\.?(?:[a-z]{1,3})?\b", header, re.I))
    return found


def _prima_pagina(case, doc):
    from web.services.archivio_letture_runtime import _bytes_documento
    import fitz

    data = _bytes_documento(case.id, doc)
    if not data:
        return ""
    if not data.startswith(b"%PDF"):
        from pct.firme_cades import extract_signed_payload
        data = extract_signed_payload(data)
    if not data or not data.startswith(b"%PDF"):
        return ""
    with fitz.open(stream=data, filetype="pdf") as pdf:
        return pdf[0].get_text("text")[:1000] if len(pdf) else ""


def _ruoli_originale(case, doc):
    # Keep only the detected references. No PDF text or identifiers in the cache key.
    from flask import g, has_request_context

    digest = str(getattr(doc, "hash_sha256", "") or "")
    tenant = getattr(g.get("tenant"), "id", None) if has_request_context() else None
    if not tenant or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        return _rg_intestazione(_prima_pagina(case, doc))
    key = sha256(f"{tenant}:{case.id}:{doc.id}:{digest}".encode()).digest()
    records = _ruoli_cache.get(key)
    if records is None:
        records = frozenset(_rg_intestazione(_prima_pagina(case, doc)))
        if len(_ruoli_cache) >= 512:
            _ruoli_cache.clear()
        _ruoli_cache[key] = records
    return records


_ruoli_cache = {}


def controllo_ruolo(case, doc, name, body):
    if not getattr(case, "numero_rg", "") and not getattr(case, "anno_rg", None):
        return ""
    expected = reference(case)
    if not expected:
        return "Numero di ruolo non disponibile per il confronto."
    found = _rg_intestazione(body)
    if getattr(doc, "dimensione_bytes", 0) and name.lower().endswith((".pdf", ".p7m")):
        try:
            found.update(_ruoli_originale(case, doc))
        except Exception:
            if not found:
                return "Non ho potuto verificare l’intestazione dell’originale. Controlli il documento prima di usare i termini."
    if found - {expected}:
        return (f"Attenzione, numero di ruolo discordante. Il fascicolo è RG {expected}, ma nell’intestazione di «{name}» "
                f"leggo RG {', '.join(sorted(found))}. Non attribuisco decisioni o scadenze a questa pratica. "
                "Verifichi l’originale e il collegamento in agenda.")
    if not found:
        return "Non ho riscontrato il numero di ruolo nell’intestazione. Verifichi l’abbinamento all’originale."
    return ""


# Un invito può contenere un elenco separato da punti e virgola. Non oltrepassare
# un nuovo invito o una prescrizione autonoma per attribuirgli l'orario.
_INVITO_CON_ORA = re.compile(
    r"\binvita\b(?:(?!\b(?:invita|assegna|concede|ordina|dispone|fissa|manda|rinvia|revoca|avvisa)\b).){0,2300}?"
    r"\bentro\s+le\s+ore\s+((?:[01]?\d|2[0-3])[.:][0-5]\d)\b"
    r"(?:\s+del\s+giorno\s+di\s+scadenza)?", re.I | re.S)


def _invito_orario(order):
    match = _INVITO_CON_ORA.search(order)
    return match[1].replace(".", ":").zfill(5) if match else ""


def _passaggio_invito(body, *, fissazione=False):
    clauses = _clausole_correnti(dispositivo(_testo_prima_della_firma(body), fissazione=fissazione), "termini")
    order = " ".join(clauses)
    match = _INVITO_CON_ORA.search(order)
    if not match:
        return ""
    end = re.search(r"[.;](?=\s|$)", order[match.end():])
    excerpt = order[match.start():match.end() + (end.end() if end else 0)]
    if len(excerpt) <= 700:
        return excerpt
    # Una citazione abbreviata deve comunque mostrare il verbo e l'ora.
    if len(match[0]) <= 650:
        return match[0] + " …"
    return match[0][:140].rsplit(" ", 1)[0] + " … " + match[0][-420:].partition(" ")[2]


def _contenuto_invito(body, *, fissazione=False):
    """Una sola disposizione autonoma, senza integrare inviti ambigui o troncati."""
    order = dispositivo(_testo_prima_della_firma(body), fissazione=fissazione)
    if len(re.findall(r"\binvita\b", order, re.I)) != 1:
        return ""
    for clause in _clausole_correnti(order, "decisione"):
        if re.match(rf"^(?:{_AUTORITA}\s+)?invita\s+", clause, re.I):
            if (len(clause) > 420 or re.search(rf"\b(?:{_ORDINE})\b", clause, re.I)
                    or clause.endswith((":", ";", "…"))):
                return ""
            return clause
    return ""


def _ora_udienza(body, *, fissazione=False):
    """Accetta solo l'ora legata direttamente all'unica udienza disposta."""
    order = dispositivo(_testo_prima_della_firma(body), fissazione=fissazione)
    if re.search(r"\b(?:revoca|rettifica|salvo|qualora|annulla|sostituisce|se)\b", order, re.I):
        return "", ""
    clauses = _clausole_correnti(order, "udienza")
    hearings = [c for c in clauses if re.search(r"\b(?:fissa|anticipa|differisce|rinvia)\b", c, re.I)]
    if len(hearings) != 1:
        return "", ""
    clause = hearings[0]
    match = re.match(
        rf"^(?:p\W*q\W*m\.?\s+|per questi motivi\s+)?(?:{_AUTORITA}\s+)?"
        r"(?:fissa|anticipa|differisce|rinvia)\s+"
        r"(?:per (?:la (?:comparizione|discussione|trattazione)|il tentativo di conciliazione)"
        r"\b(?:(?!\budienza\b)[^\d.;!?]){0,100}?\s+)?"
        r"(?:(?:la |l[’']?)?udienza|all[’']udienza)\b"
        r".{0,120}?\b(?:ore|alle)\s+([01]?\d|2[0-3])[:.,]([0-5]\d)\b", clause, re.I)
    if not match or re.search(
            r"\b(?:entro|termine|note|deposit\w*|invita|non|precedente|istanza|chiede|richiede)\b", match[0], re.I):
        return "", ""
    # Un richiamo alla stessa udienza nelle istruzioni alle parti non
    # costituisce una seconda convocazione. Non ammettere nuove date o ore.
    tail = re.sub(r"\b(?:(?:all|dell|dall)[’']|(?:detta|predetta|suddetta|medesima|stessa|questa|tale) )"
                  r"udienza\b(?!\s+(?:del|di|successiva|seguente)\b)",
                  "", clause[match.end():], flags=re.I)
    tail = re.sub(r"\bdisponendo che l[’']udienza si (?=svolg\w*|terrà|tenga)", "", tail, flags=re.I)
    if re.search(r"\b(?:ore|alle(?! parti\b)|o|oppure|rettifica|udienza)\b|\b\d\d?[:.,/]\d\d\b", tail, re.I):
        return "", ""
    return f"{int(match[1]):02d}:{match[2]}", match[0]


def confronto_ora_agenda(state, *, fonte=False):
    """Confrontare solo l'atto appena letto e un'unica udienza dello stesso giorno."""
    from web.services.lex_colloquio_studio import _hearing_key, written_hearing

    book = state.get("sospeso") or {}
    key = state.get("hearing_key")
    if not key or not book.get("atto") or book.get("case") != state.get("case"):
        return None
    if not db.allowed("agenda.leggi") or not db.allowed("fascicoli.leggi"):
        raise PermissionError
    case = db.case_by_id(book["case"])
    if not case:
        raise PermissionError
    ref = reference(case)
    if not ref or state.get("hearing_refs") != [ref]:
        return None
    day = datetime.fromisoformat(key[0]).date()
    rows = [e for e in db.appointments(day, day, True)
            if e.data_ora_dt.date() == day and (e.id_fascicolo == case.id or rg(e.procedimento) == ref)]
    if len(rows) != 1:
        return None
    event = rows[0]
    if (event.id_fascicolo != case.id or rg(event.procedimento) != ref
            or _hearing_key(event) != key or written_hearing(event)):
        return None
    doc = next((d for d in documenti(case) if d.id == book["atto"]), None)
    if not doc:
        return None
    name = nomi_visibili(case)[id(doc)]
    origin, body = testo(case, doc, name)
    if (origin == "ocr" or sha256(body.encode()).hexdigest() != book.get("impronta")
            or controllo_ruolo(case, doc, name, body) or gruppo_rinvio(body, ref) is not None):
        return None
    hour, excerpt = _ora_udienza(body, fissazione=_titolo_fissazione(name, origin, "", body))
    slot = event.data_ora_dt.strftime("%H:%M")
    if not hour or slot == hour or _date_nel_passaggio(excerpt) != [day]:
        return None
    if fonte:
        text = f"Per il {day:%d/%m/%Y} l’agenda indica le {slot}. In «{name}» leggo «{excerpt}»."
    else:
        text = (f"Gli orari del {day:%d/%m/%Y} non coincidono. In agenda risultano le {slot}, "
                f"nel provvedimento le {hour}. Prima di confermare l’ora verifichiamo eventuali atti successivi.")
    return text, f"Agenda e {name}", dict(state, orari_diversi=True)


def _modalita_udienza(body, simple, *, fissazione=False):
    passo = passaggio(body, "udienza", fissazione=fissazione)
    historical = _avviso_data(passo) if passo else ""
    if historical:
        return historical + f"Il dispositivo riporta «{passo}»."
    if not passo:
        return "Da questo atto non riesco a stabilire come si svolge l’udienza. Controlliamo l’ultimo provvedimento?"
    # Non dedurre la sostituzione da una mera facoltà o da un termine per note.
    match = re.search(
        r"\bdispone (?:che )?(?:l[’']|la )udienza (?:già fissata )?(?:sia|venga|è) sostituita "
        r"(?:dal|con il|mediante il) deposito (?:di |delle )?note scritte\b", passo, re.I)
    clause = passo.split(";", 1)[0]
    if (match and match.end() <= len(clause)
            and not re.search(r"\b(?:salvo|condizion\w*|qualora|se|ove|in presenza)\b", clause, re.I)
            and not re.search(r"\b(?:revoca|rettifica|annulla|in presenza|comparizione personale)\b", dispositivo(body, fissazione=fissazione), re.I)):
        if simple:
            return ("Per quella specifica udienza il giudice prevede il deposito delle note al posto della comparizione. "
                    "Il termine va verificato separatamente.")
        return ("Il giudice ha sostituito l’udienza già fissata con il deposito di note scritte. "
                "Vuole che controlli anche il termine?" if "già fissata" in match[0].lower() else
                "Il giudice ha sostituito l’udienza con il deposito di note scritte. Vuole che controlli anche il termine?")
    return "Per la modalità dell’udienza posso riportarle questo passaggio del dispositivo: «" + passo + "»."


_RICHIESTA_RINVIO = re.compile(
    r"\b(?:provvedimento|ordinanza|decreto|verbale|atto) "
    r"(?:(?:di|del|sul|per il) (?:rinvio|differimento)\b|"
    r"(?:con cui |che )(?:il giudice )?(?:ha )?(?:rinvia|differisce|rinviato|differito)\b)")


def _disposizione_rinvio(case, doc, name, origin, body):
    """Non basta la parola rinvio nella motivazione o nel nome del documento."""
    expected = reference(case)
    if not expected or origin == "ocr" or controllo_ruolo(case, doc, name, body):
        return ""
    body = _testo_prima_della_firma(body)
    if re.search(r"\b(?:revoca|annulla|rettifica|sostituisce il precedente)\b", body, re.I):
        return ""
    group = gruppo_rinvio(body, expected)
    if group is not None:
        return "sono rinviati " + group if group else ""
    clauses = _clausole_correnti(dispositivo(body), "udienza")
    candidates = [c for c in clauses if re.match(
        rf"^(?:p\W*q\W*m\.?\s+|per questi motivi\s+)?(?:{_AUTORITA}\s+)?"
        r"(?:(?:rinvia|differisce)\s+(?:(?:la |l[’']?)?udienza\s+)?(?:al\b|alla\b|all[’'])"
        r"|dispone\s+il\s+(?:rinvio|differimento)\s+dell[’']udienza\b)", c, re.I)]
    if len(candidates) != 1 or len(candidates[0]) > 550:
        return ""
    if re.search(r"\b(?:salvo|se|ove|qualora|purché|a condizione|eventuale|subordinat\w*)\b", " ".join(clauses), re.I):
        return ""
    return candidates[0]


def _cerca_rinvio(case, docs, names, letture):
    # Limite esplicito per non avviare una lettura integrale dell'archivio.
    found = []
    for doc in docs[:5]:
        name = names[id(doc)]
        try:
            origin, body = letture.get(doc.id) or testo(case, doc, name)
        except Clarify:
            continue
        quote = _disposizione_rinvio(case, doc, name, origin, body)
        if quote:
            found.append((doc, name, origin, body, quote))
    if len(found) != 1:
        reason = ("Trovo più provvedimenti di rinvio." if found else
                  "Non ho potuto verificare il rinvio. Un decreto di fissazione da solo non lo dimostra.")
        if len(docs) > 5:
            reason += " Ho esaminato solo i cinque candidati più recenti."
        return reason + " Mi indica il nome del documento da controllare?", "", {
            "case": case.id, "atto_non_trovato": True, "rinvio_incerto": True}
    doc, name, origin, body, quote = found[0]
    avviso = "La data citata è già trascorsa. " if _avviso_data(quote) else ""
    return (f"In «{name}» leggo «{quote.rstrip('.')}». " + avviso
            + "Vuole che controlli la prossima udienza in agenda?",
            f"{label(case)} · {name} · {origin.upper()}",
            {"case": case.id, "atto": doc.id, "impronta": sha256(body.encode()).hexdigest(),
             "tema_atto": "udienza", "verifica_agenda": True})


def _pagina_termini(sample, pagina, after, source, intro, name=""):
    altri = sample.endswith(" …")
    after.update(tema_atto="termini", pagina_termini=pagina, altri_termini=altri)
    if name:
        title = f"In «{name}» leggo"
    elif sample.startswith("… "):
        title = "La frase prosegue così"
    elif re.match(r"avverte\b", sample, re.I):
        title = "Nelle avvertenze alle parti leggo"
    else:
        title = "Sul termine leggo" if not pagina else "Il passaggio successivo è"
    if pagina or name:
        intro += _avviso_data(sample)
    text = f"{intro}{title} «{sample}». Non ho calcolato una scadenza."
    if altri:
        text += " Ci sono altri passaggi sui termini. Dica «continua» per ascoltarli."
    return text, source, after


def leggi_atto(question, q, state, opened):
    if not db.allowed("fascicoli.leggi"):
        raise PermissionError
    requested = nome_richiesto(question)
    number = rg(question.split(requested, 1)[0]) if requested else rg(question)
    if number:
        answer, source, after = resolve("fascicolo RG " + number, {}, "")
        if not after.get("case"):
            return answer, source, after
        key = after["case"]
    else:
        key = state.get("case") or opened
        if not key or (not requested and re.search(r"\b(?:rg|r g|cliente|assistito|pratica di|fascicolo di)\b", q)):
            raise Clarify("Mi indica il numero di ruolo e l’anno del fascicolo?")
    case = db.case_by_id(key)
    if not case or (number and reference(case) != number):
        raise PermissionError
    offset = state.get("atti_offset", 0) if q in {"continua", "avanti", "prosegui"} else 0
    if offset:
        q = "analizza a fondo il fascicolo"
    docs = documenti(case)
    names = nomi_visibili(case)
    letture = {}
    reread = re.search(rf"\b({TIPI})\b", q) if _RILEGGI.fullmatch(q) else None
    if state.get("atto") and _RILEGGI.fullmatch(q):
        q = "leggi tutto"
    kind = re.search(rf"\b({TIPI})\b", q)
    for i, word in enumerate(("uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci"), 1):
        q = re.sub(rf"\b(documento|atto) (?:numero )?{word}\b", rf"\g<1> {i}", q)
    choice = re.search(r"\b(?:documento|atto) (?:numero )?(\d+)\b", q)
    same_act = re.search(rf"\bquest[oa] (?:{TIPI}|atto|documento)\b", q)
    previous = (state.get("atto") if "analizza a fondo" not in q and not number
                and (not kind or same_act) and not choice and "ultim" not in q else None)
    cerca_rinvio = not requested and not choice and _RICHIESTA_RINVIO.search(q)
    if requested:
        docs = per_nome(docs, names, requested)
        previous = None
        prefix = norm(question.split(requested, 1)[0])
        q = prefix if tema_domanda(prefix) else ("leggi" if re.search(r"\bleggi(?:mi)?\b", q) else "analizza")
    elif previous and not cerca_rinvio:
        docs = [d for d in docs if d.id == previous]
    elif choice:
        index = int(choice[1]) - 1
        docs = docs[index:index+1] if index >= 0 else []
    elif kind or cerca_rinvio or "analizza a fondo" in q:
        pattern = TIPI if not kind else ("decreto|ordinanza|sentenza|provvedimento" if kind[1] == "provvedimento" else kind[1])
        if cerca_rinvio and (not kind or kind[1] == "provvedimento"):
            pattern = "decreto|ordinanza|sentenza|provvedimento|verbale"
        docs = seleziona(case, docs, pattern, letture, names)
        # «Leggimi il ricorso» è l'atto, non il messaggio di posta con cui è stato depositato o notificato: buste e
        # ricevute si scelgono solo se con quel nome non c'è altro.
        atti = [d for d in docs if not _BUSTA_O_RICEVUTA.match(str(names.get(id(d)) or getattr(d, "nome", "")))
                and not str(getattr(d, "nome", "")).lower().endswith((".eml", ".msg"))]
        if atti and not cerca_rinvio:
            docs = atti
        if kind and not cerca_rinvio and len(docs) > 1 and not tema_domanda(q):
            # Lettura semplice («leggimi il ricorso»): l'atto che si chiama «Ricorso…» viene prima di quello che ha solo la parola nel nome («Autocertificazione
            # ricorso») e di quello riconosciuto dal testo (un'attestazione di conformità che elenca il ricorso).
            def rango(d):
                nome = norm(str(names.get(id(d)) or getattr(d, "nome", "")))
                if re.match(rf"(?:{pattern})\b", nome, re.IGNORECASE):
                    return 0
                return 1 if re.search(pattern, nome, re.IGNORECASE) else 2

            migliore = min(rango(d) for d in docs)
            docs = [d for d in docs if rango(d) == migliore]
    if cerca_rinvio:
        return _cerca_rinvio(case, docs, names, letture)
    if not docs:
        if previous:
            return "Il documento di prima non è più disponibile. Selezioni di nuovo l’atto.", "", {}
        raise Clarify("Non individuo l’atto richiesto. Dica «documenti» e poi «leggi documento» con il numero.")
    if "analizza a fondo" in q:
        if offset and state["elenco"] != sha256(str([d.id for d in docs]).encode()).hexdigest():
            raise Clarify("L’elenco è cambiato. Ripeta la richiesta di analisi.")
        return quadro_atti(case, docs, letture, names, offset)
    if len(docs) > 1 and kind and "ultim" not in q and tema_domanda(q) and not requested and not previous:
        topics = {"termini": "termini", "decisione": "dispositivo", "domande": "richieste",
                  "confronto": "confronta quanto chiesto e quanto deciso dal giudice"}
        topic = topics.get(tema_domanda(q), tema_domanda(q))
        options = " ".join(f"{i}. {short(names[id(item)], 95)}." for i, item in enumerate(docs[:3], 1))
        return ("Ci sono più atti. Quale controlliamo? " + options + " Mi basta il numero.",
                "Documenti del fascicolo", {"case": case.id, "opzioni_atto": [item.id for item in docs[:3]],
                                            "richiesta_atto": topic})
    doc = docs[0]
    name = names[id(doc)]
    origine, body = letture.get(doc.id) or testo(case, doc, names[id(doc)])
    if reread and not re.search(rf"\b{reread[1]}\b", body[:500], re.I) and not name.lower().startswith(reread[1]):
        raise Clarify(f"È aperto «{name}». Quale documento desidera rileggere? Mi indichi il nome o il numero.")
    digest = sha256(body.encode()).hexdigest()
    after = {"case": case.id, "atto": doc.id, "impronta": digest}
    source = f"{label(case)} · {name} · {origine.upper()}"
    warning = controllo_ruolo(case, doc, name, body)
    if warning.startswith("Attenzione"):
        return warning, source, {"case": case.id, "disputed": doc.id}
    intro = (warning + " " if warning else "") + f"Per {label(case)}, consulto {name}. "
    if previous and (tema_domanda(q) or ("pagina_termini" in state and q in _CONTINUA_ATTO | _DOMANDA_FONTE) or q in {
            "riepilogo atto corrente", "sintesi atto corrente", "autore della richiesta", "contenuto invito",
            "valore invito", "ora udienza mirata"}):
        intro = warning + " " if warning else ""
    if len(docs) > 1:
        intro += f"Fra {len(docs)} corrispondenze ho scelto il caricamento più recente. "
    if origine == "ocr":
        intro += "Testo OCR da confrontare con l’originale. "
    breve = q == "sintesi atto corrente"
    if breve:
        q = "riepilogo atto corrente"
    tema = tema_domanda(q)
    if previous and state.get("impronta") != digest:
        return "Il testo è cambiato. Selezioni di nuovo il documento.", "", {}
    fissazione = _titolo_fissazione(name, origine, warning, body)

    parte = state.get("parte_atto", "") if previous else ""
    if tema in {"domande", "confronto"} and q != "autore della richiesta":
        domanda = norm(question.split(requested, 1)[0] if requested else question)
        roles = set(_RUOLO_PARTE.findall(domanda))
        if re.search(r"\bnon (?:voglio sapere|mi interessa|intendevo)\b", domanda):
            return "Va bene, lascio da parte quella richiesta. Quale punto controlliamo?", source, after
        if re.search(r"\baltra parte\b", domanda):
            parte = _altra_parte(body, fissazione, parte) if origine != "ocr" and not roles else ""
            if not parte:
                return "Per evitare equivoci, mi indica il ruolo dell’altra parte?", source, after
        elif len(roles) > 1:
            return "Quale parte controlliamo per prima?", source, after
        elif roles:
            parte = roles.pop()
        elif re.search(r"\b(?:controparte|parti)\b", domanda):
            parte = ""
    if parte:
        after["parte_atto"] = parte

    def estrai(tema, *, pagina=0):
        if tema in {"domande", "autore"} and parte and origine == "ocr":
            return ""
        return passaggio(body, tema, pagina=pagina, fissazione=fissazione, parte=parte)

    if previous and "pagina_termini" in state and q in _CONTINUA_ATTO | _DOMANDA_FONTE:
        pagina = state["pagina_termini"]
        if q in _CONTINUA_ATTO:
            if not state.get("altri_termini"):
                return "Ho finito i passaggi sui termini. Posso rileggere il dispositivo.", source, after
            pagina += 1
        sample = estrai("termini", pagina=pagina)
        if not sample:
            return "Non riesco a isolare il passaggio successivo. Verifichiamo il testo integrale?", source, after
        return _pagina_termini(sample, pagina, after, source, intro, name if q in _DOMANDA_FONTE else "")
    if previous and (q == "ora udienza mirata" or (state.get("tema_atto") == "ora_udienza"
                     and (q in _DOMANDA_FONTE or q == "riepilogo atto corrente"))):
        hour, excerpt = "", ""
        if not warning and origine != "ocr" and gruppo_rinvio(body, reference(case)) is None:
            hour, excerpt = _ora_udienza(body, fissazione=fissazione)
        if not hour:
            return (intro + "Non riesco a isolare un orario certo dell’udienza. "
                    "Quale data vuole verificare?", source, after)
        after["tema_atto"] = "ora_udienza"
        if q in _DOMANDA_FONTE:
            return f"In «{name}» leggo «{excerpt}».", source, after
        past = " Questa data è già trascorsa." if _avviso_data(excerpt) else ""
        return f"Il provvedimento indica le {hour} per l’udienza.{past}", source, after
    if previous and (q in {"contenuto invito", "valore invito"} or (state.get("tema_atto") == "contenuto_invito"
                     and (q == "riepilogo atto corrente" or q in _DOMANDA_FONTE))):
        passage = ""
        if origine != "ocr" and gruppo_rinvio(body, reference(case)) is None:
            passage = _contenuto_invito(body, fissazione=fissazione)
        if not passage:
            return (intro + "Non riesco a isolare un invito univoco del giudice. "
                    "Controlliamo insieme il dispositivo?", source, after)
        after["tema_atto"] = "contenuto_invito"
        if q in _DOMANDA_FONTE:
            return intro + f"Nel documento «{name}» leggo «{passage}».", source, after
        if q == "riepilogo atto corrente":
            return intro + _avviso_data(passage) + f"È un invito. «{passage}»", source, after
        if q == "valore invito":
            return (intro + _avviso_data(passage) + f"Il giudice scrive «{passage}» "
                    "Da questa frase non posso stabilire se il termine sia perentorio.", source, after)
        return (intro + _avviso_data(passage) + f"Il giudice scrive «{passage}» "
                "Da questo invito, da solo, non ricavo una scadenza vincolante.", source, after)
    if requested and re.search(r"\bqual e la fonte$", norm(question)):
        return (warning + " " if warning else "") + f"La fonte è «{name}», nel fascicolo {label(case)}.", source, after
    if (tema in {"udienza", "termini", "decisione", "confronto"} or q in _DOMANDA_FONTE
            or q == "riepilogo atto corrente" or re.search(r"\b(?:riassum\w*|analizz\w*|esamina|dice|prevede)\b", q)):
        group = gruppo_rinvio(body, reference(case) if not warning else "")
        if group is not None:
            if not group or origine == "ocr":
                if q in _DOMANDA_FONTE:
                    return (f"La fonte è «{name}». Controlli dove compare il nostro RG negli elenchi "
                            "che precedono ciascun rinvio.", source, after)
                subject = "il termine per le note" if tema == "termini" else "la data del rinvio"
                return (intro + f"Non posso confermare {subject}. Il provvedimento riguarda più cause "
                        "e non riesco a verificare il gruppo del nostro RG. Controlliamo l’elenco nell’originale?",
                        source, after)
            if tema == "confronto":
                intro += "Questo passaggio riguarda il rinvio. Non lo uso per ricostruire la richiesta di parte. "
            plain = norm(question)
            if q in _DOMANDA_FONTE and re.search(r"\b(?:sicuro|sicura|confermi)\b", plain):
                after["tema_atto"] = state.get("tema_atto", "udienza")
                past = " La data è già trascorsa." if _avviso_data(group) else ""
                return ("Ho ricontrollato l’elenco dei procedimenti. Il nostro RG compare in un solo "
                        f"gruppo, quello con questa indicazione «{group}»." + past, source, after)
            explain = q in {"riepilogo atto corrente", "modalita udienza semplice"}
            if explain or (tema == "udienza" and state.get("tema_atto") == "udienza"
                           and re.search(r"\b(?:presenza|note scritte|modalita)\b", plain)):
                after["tema_atto"] = "udienza"
                notice = _avviso_data(group)
                in_person = "in presenza" in group.lower()
                if in_person:
                    if explain:
                        summary = ("L’atto divide le cause in gruppi. Il nostro è quello in presenza. "
                                   "Il passaggio sulle note scritte non appartiene a questo gruppo."
                                   if "note scritte" in body.lower() else
                                   "L’atto divide le cause in gruppi. Il nostro è quello in presenza.")
                    else:
                        summary = ("Era prevista la presenza in aula." if notice else
                                   "Il provvedimento indica la presenza in aula.")
                else:
                    summary = ("Il giudice ha indicato le note scritte per il nostro gruppo. "
                               "La data del rinvio e il termine per depositare sono indicati separatamente."
                               if explain else
                               "Per la nostra causa il giudice sostituisce l’udienza con il deposito di note scritte.")
                if notice and (explain or not in_person):
                    summary += " Si tratta di un rinvio passato."
                return summary, source, after
            if q in _DOMANDA_FONTE:
                intro = f"Nel documento «{name}», subito dopo l’elenco che comprende il nostro RG, leggo "
            else:
                if tema == "termini" and "note scritte" not in group.lower():
                    intro += ("Il termine per le note non compare nel nostro gruppo. "
                              "Non estendo alla pratica le indicazioni di un altro gruppo. ")
                    if _avviso_data(group):
                        intro += "La data del rinvio è già trascorsa. "
                else:
                    intro += _avviso_data(group)
                intro += "Per il nostro RG leggo "
            if q in _DOMANDA_FONTE:
                tema = state.get("tema_atto")
            after["tema_atto"] = tema if tema in {"udienza", "termini"} else "udienza"
            return intro + f"«sono rinviati {group}».", source, after
    if previous and q in {"modalita udienza", "modalita udienza semplice"}:
        answer = _modalita_udienza(body, q.endswith("semplice"), fissazione=fissazione)
        after["tema_atto"] = "udienza"
        if answer.endswith("anche il termine?"):
            after["offer"] = "termine_note"
        return intro + answer, source, after
    if previous and q == "autore della richiesta":
        excerpt = estrai("autore") if origine != "ocr" else ""
        if not excerpt:
            return ("Non posso attribuire con certezza la richiesta a una sola parte. "
                    "Quale passaggio dell’atto vuole verificare?", source, after)
        after["tema_atto"] = "autore"
        return intro + f"Il passaggio è questo. «{excerpt}»", source, after
    if previous and q == "riepilogo atto corrente":
        topic = state.get("tema_atto")
        if breve and topic == "confronto_esito":
            # Accorciare la cornice, mai le condizioni dell'istanza o del dispositivo.
            istanza, esito = estrai("domande"), estrai("decisione")
            if not istanza or not esito:
                return (intro + "Non riesco a riconfermare entrambi i passaggi. Quale rileggiamo?",
                        source, after)
            after["tema_atto"] = topic
            if parte and re.match(r"^(?:il giudice|il tribunale|la corte)\b", esito, re.I):
                return intro + _avviso_data(esito) + f"«{istanza}» «{esito}»", source, after
            return intro + _avviso_data(esito) + f"Richiesta «{istanza}» Decisione «{esito}»", source, after
        if not breve and origine != "ocr" and topic in {"decisione", "confronto", "termini"}:
            requested_days = re.fullmatch(
                rf"(.{{2,24}}) chiede (?:un )?termine di ({NUMERO_GIORNI}) giorni(?: per le note)?\.?",
                estrai("autore"), re.I)
            assigned_days = _TERMINE_SEMPLICE.fullmatch(estrai("decisione"))
            if requested_days and assigned_days:
                after["tema_atto"] = "decisione"
                return (intro + f"{requested_days[1]} ha chiesto {requested_days[2]} giorni. "
                        f"Il giudice ne ha assegnati {assigned_days[1]}.", source, after)
        if breve and topic in {"decisione", "termini", "domande", "autore"}:
            excerpt = estrai(topic)
            if excerpt:
                after["tema_atto"] = topic
                if topic in {"domande", "autore"}:
                    return intro + f"La richiesta è questa. «{excerpt}»", source, after
                if origine != "ocr" and topic == "decisione":
                    duration = _TERMINE_SEMPLICE.fullmatch(excerpt)
                    if duration:
                        return intro + f"Il giudice ha assegnato {duration[1]} giorni.", source, after
                return intro + _avviso_data(excerpt) + f"Nel dispositivo leggo «{excerpt}»", source, after
        if topic:
            after["tema_atto"] = topic
        parts = []
        seen = set()
        for topic, title in (("domande", "La parte ha chiesto"), ("decisione", "Il giudice ha disposto"),
                             ("udienza", "Udienza"), ("termini", "Termine")):
            excerpt = estrai(topic)
            if excerpt and not any(excerpt in item for item in seen):
                seen.add(excerpt)
                alert = "" if topic == "domande" else _avviso_data(excerpt)
                parts.append(f"{alert}{title}: «{excerpt}»")
        if not parts:
            return intro + "Non trovo passaggi sufficienti per un riepilogo affidabile.", source, after
        hour = _invito_orario(_passaggio_invito(body, fissazione=fissazione))
        if hour:
            parts.append(f"Le {hour} figurano nell’invito ai difensori.")
        return intro + " ".join(parts), source, after
    if previous and q in _DOMANDA_FONTE:
        last_topic = state.get("tema_atto")
        passage = estrai(last_topic) if last_topic in TEMI or last_topic == "autore" else ""
        if last_topic == "invito":
            passage = short(_passaggio_invito(body, fissazione=fissazione), 700)
        if last_topic in {"confronto", "confronto_esito"}:
            party, judge = estrai("domande"), estrai("decisione" if last_topic == "confronto_esito" else "termini")
            if party and judge:
                after["tema_atto"] = last_topic
                return (f"La fonte è «{name}». Per la richiesta leggo «{party}» e per il dispositivo «{judge}».",
                        source, after)
        answer = f"La fonte è «{name}», nello stesso fascicolo."
        if passage:
            answer += f" Il passaggio estratto è: «{passage}»."
        if "pos" in state:
            after["pos"] = state["pos"]
        if passage:
            after["tema_atto"] = last_topic
        return answer, source, after
    if tema == "confronto":
        esito = bool(_DOMANDA_DOPPIA.search(q))
        party, judge = estrai("domande"), estrai("decisione" if esito else "termini")
        if party and judge:
            if esito:
                after["tema_atto"] = "confronto_esito"
                return (intro + _avviso_data(judge) + f"Per la richiesta leggo «{party}» Nel dispositivo trovo «{judge}»",
                        source, after)
            after["tema_atto"] = "confronto"
            return (intro + _avviso_data(judge) + f"Richiesta della parte: «{party}». Dispositivo: «{judge}». "
                    "Riporto i passaggi senza calcolare la scadenza.", source, after)
        return (intro + "Non posso verificare entrambi i passaggi nello stesso atto. "
                "Quale vuole verificare per primo?", source, after)
    if tema:
        sample = estrai(tema)
        if tema in {"decisione", "termini", "udienza"}:
            hour = _invito_orario(_passaggio_invito(body, fissazione=fissazione))
            if hour and tema == "termini" and not sample:
                after["tema_atto"] = "invito"
                return (intro + f"Trovo le {hour} nell’invito ai difensori. "
                        "Da questo passaggio non posso confermare una scadenza vincolante.", source, after)
            if (hour and tema == "termini" and previous and q == "termine orario invito"
                    and re.match(r"(?:assegna|concede)\b", sample, re.I)
                    and not re.search(r"\b(?:or[ae]|entro le|\d{1,2}[:.]\d{2})\b", sample, re.I)):
                after["tema_atto"] = "invito"
                return (intro + _avviso_data(sample) + f"Le {hour} compaiono nell’invito ai difensori. "
                        f"Non posso confermare che quell’orario sia tassativo. Il giudice scrive «{sample}».",
                        source, after)
            if hour and sample and q != "termine rettifica":
                intro += (f"Le {hour} sono indicate nell’invito ai difensori. "
                          "Distinguo l’invito dal termine assegnato. ")
        if tema == "domande" and not sample:
            if parte:
                return (intro + f"Non trovo una richiesta che possa attribuire con certezza alla parte {parte}. "
                        "Quale passaggio dell’atto vuole controllare?", source, after)
            if len(_RICHIESTA.findall(_premessa_istanze(_testo_prima_della_firma(body), fissazione))) > 1:
                return (intro + "Trovo più richieste. Di quale parte parliamo?", source, after)
            return (intro + "Non trovo una richiesta esplicita di parte in questo testo. "
                    "Possiamo controllare il ricorso o la memoria.", source, after)
        if sample:
            after["tema_atto"] = tema
        if sample and tema in {"udienza", "termini", "decisione"}:
            intro += _avviso_data(sample)
        if sample and tema in {"udienza", "termini", "decisione"} and re.search(
                r"\b(?:gia|già) fissata|predetta udienza|suddetta udienza", body, re.IGNORECASE):
            intro += "L’atto richiama un’udienza già fissata. Per la data verifichi il provvedimento di fissazione e l’agenda. "

        if tema in {"decisione", "termini", "udienza"} and not sample:
            if tema == "termini":
                return (intro + "Non posso confermarlo. Nel dispositivo non individuo un termine certo. "
                        "Vuole controllare il passaggio sul deposito o quello sulla notifica?", source, after)
            return intro + "Non posso confermarlo dal dispositivo. Verifichi il provvedimento originale.", source, after
        if tema == "termini" and sample.endswith(" …"):
            return _pagina_termini(sample, 0, after, source, intro)
        if tema == "termini" and q == "termine rettifica":
            return intro + f"Per il termine, il giudice scrive «{sample}».", source, after
        if tema == "termini" and re.match(r"avverte\b", sample, re.I):
            return (intro + f"Nelle avvertenze alle parti leggo «{sample}». "
                    "Non ho calcolato una scadenza.", source, after)
        elif tema == "termini":
            intro += "Riporto il testo, senza calcolare la scadenza. "
        title = {"domande": "La richiesta di parte", "decisione": "La decisione del giudice",
                 "udienza": "Per l’udienza", "termini": "Il termine indicato"}.get(tema, tema)
        return intro + (f"{title}: «{sample}»" if sample else
                        f"Non trovo un passaggio esplicito su {tema}. Verifichi l’originale."), source, after
    if re.search(r"\b(?:riassum\w*|riassunto|sintesi|in breve|di cosa parla)\b", q):
        # Riassunto da avvocato: dati del fascicolo, fatti ancorati e passaggi letterali (lex_segretaria_documenti).
        from web.services.lex_segretaria_documenti import riassunto

        composto = riassunto(case, doc, name, body, origine, estrai)
        if composto:
            return composto, source, after
    if re.search(r"\b(?:analizz\w*|esamina|riassum\w*|dice|contenuto|prevede)\b", q):
        samples = []
        for tag in TEMI:
            sample = estrai(tag)
            if sample and not any(sample in s for s in samples):
                samples.append(f"{tag.capitalize()}: «{sample}»")
            if len(samples) == 3:
                break
        if samples:
            return intro + "Passaggi da verificare. " + " ".join(samples) + " Posso leggere il testo.", source, after
    start = state.get("pos", 0) if previous and q in _CONTINUA_ATTO else 0
    if start >= len(body):
        after["pos"] = len(body)
        return "Ho letto tutto il testo disponibile dello stesso documento.", source, after
    end = min(start + 490, len(body))
    sospesa = False
    if end < len(body):
        # La porzione si chiude a fine frase (poi a punto e virgola o due punti); allo spazio solo in mancanza, e in
        # quel caso la frase resta sospesa e lo si sente («…»), invece di attaccarla a «Mi dica continua».
        pause = [body.rfind(segno, start + 240, end + 1) for segno in (". ", "; ", ": ")]
        cut = max(pause)
        if cut > start:
            end = cut + 1
        else:
            cut = body.rfind(" ", start, end + 1)
            if cut > start:
                end = cut
            sospesa = True
    after["pos"] = end
    answer = ("Proseguo. " if start else intro) + body[start:end].strip() + ("…" if sospesa else "")
    return answer + (" Mi dica continua per il seguito." if end < len(body) else " Fine del testo disponibile."), source, after


def quadro_atti(case, docs, letture, names, offset=0):
    """Gruppi limitati e ripetibili, senza confondere le richieste con la decisione."""
    lines = []
    ids = {doc.id: n for n, doc in enumerate(documenti(case), 1)}
    sources = []
    for doc in docs[offset:offset+3]:
        title = f"Documento {ids[doc.id]}, {names[id(doc)]}"
        try:
            origin, body = letture.get(doc.id) or testo(case, doc, names[id(doc)])
        except Clarify:
            lines.append(title + ". Testo non disponibile.")
            continue
        warning = controllo_ruolo(case, doc, names[id(doc)], body)
        if warning.startswith("Attenzione"):
            lines.append(warning)
            continue
        if warning:
            title += ". " + warning
        sources.append(f"{ids[doc.id]} ({origin.upper()})")
        group = gruppo_rinvio(body, reference(case) if not warning else "")
        if group is not None:
            if not group or origin == "ocr":
                lines.append(title + ". Più gruppi di cause. Verifichi il gruppo del nostro RG nell’originale.")
            else:
                lines.append(title + ". " + _avviso_data(group) + f"Per il nostro RG leggo «sono rinviati {group}».")
            continue
        fissazione = _titolo_fissazione(names[id(doc)], origin, warning, body)
        samples = []
        for tag in ("decisione", "termini", "domande", "udienza", "motivazione", "importi"):
            sample = passaggio(body, tag, fissazione=fissazione)
            if sample and sample not in samples:
                samples.append(sample)
            if len(samples) == 2:
                break
        if not samples:
            samples.append(short(body, 250))
        lines.append(title + ". " + " ".join(f"«{s}»" for s in samples))
    after = {"case": case.id}
    if offset + 3 < len(docs):
        after.update(atti_offset=offset+3, elenco=sha256(str([d.id for d in docs]).encode()).hexdigest())
        lines.append("Dica continua per gli altri atti.")
    intro = f"Per {label(case)}, estratti in ordine di caricamento, dal più recente. "
    intro += "Verifichi gli originali, in particolare le date e le citazioni di altri atti. "
    return intro + " ".join(lines), "Fascicolo · " + (", ".join(sources) or "nessun testo leggibile"), after
