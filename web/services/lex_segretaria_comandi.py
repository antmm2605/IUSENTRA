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
    # «Prendi nota, comprare…» sentito «prendi nota a comprare…»: la «a» davanti all'infinito non è del testo.
    testo = re.sub(r"^\s*[:,;]?\s*(?:che dice|dicendo|scrivendo|con scritto|con testo|testo|che|di|a(?=\s\w{1,40}[aei]re\b))?\s*[:,]?\s*", "", resto,
                   count=1, flags=re.IGNORECASE)
    testo = _pulito(testo, 480)
    if len(testo) < 3:
        return _esito(chiarimento="Mi dica pure il testo della nota.", stato={"operazione": question[:240]})
    if detta and not chiave:
        return _esito(chiarimento="Di quale pratica parliamo? Mi dica il cliente o il numero di ruolo.",
                      stato={"operazione": question[:240]})
    if chiave:
        return _esito(f"aggiungi in chat la nota “{testo}” al fascicolo id {chiave}", aperto=chiave)
    # Nota non legata a una pratica: va nella raccolta personale dell'avvocato (lex/http_note_avvocato.py).
    return _esito(f"aggiungi alle mie note “{testo}”")


_LEGGI_NOTE = re.compile(r"(?:(?:mi )?(?:leggi\w*|mostra\w*|dimmi|dica|elenca\w*|rileggi\w*|quali sono|che|quali|quante) )?(?:le |sono le )?"
                         r"(?:mie |sue )?note(?: personali| generali)?(?: ho| ho preso| ci sono| che ho preso)?")
_ELIMINA_NOTA = re.compile(r"(?:elimina\w*|cancella\w*|togli\w*) (?:la |quella )?(?:mia )?(?:nota|appunto)(?: (?:sulle|sulla|sugli|sul|sui|su|della|delle|del|di|"
                           r"che dice|con scritto|numero)\b)? ?(.*)")


def _note_personali(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    """«Leggimi le mie note» ed «elimina la nota sulle marche»: la raccolta personale dell'avvocato."""
    from web.services import note_avvocato_runtime as note
    from web.services.lex_colloquio_studio import norm

    q = norm(question)
    leggi = _LEGGI_NOTE.fullmatch(q) and ("mie" in q.split() or q.startswith(("leggi", "rileggi", "mostra", "elenca")) or q == "note")
    elimina = _ELIMINA_NOTA.fullmatch(q) if not re.search(r"\b(?:pratica|fascicolo|causa)\b", q) else None
    if not (leggi or elimina):
        return None
    try:
        tutte = note.note_dell_utente(limite=200)
    except PermissionError:
        return _esito(chiarimento="Con il suo profilo non posso consultare le note.")
    except Exception:  # archivio non raggiungibile: lo si dice, senza inventare un elenco
        return _esito(chiarimento="In questo momento non riesco a leggere le sue note. Può riprovare tra poco.")
    if not tutte:
        return _esito(chiarimento="Non ha ancora note. Se vuole, mi dica «prendi nota» e il testo.")
    if leggi:
        from web.services.lex_segretaria import _quanti

        dette = tutte[:5]
        elenco = " ".join(f"{i}. {n.testo.rstrip('.')}, del {note.data_it(n.creata_il)[:10]}." for i, n in enumerate(dette, 1))
        resto = f" Le altre {len(tutte) - len(dette)} le trova nella pagina Le mie note dell’Agenda." if len(tutte) > len(dette) else ""
        return _esito(chiarimento=f"Ha {_quanti(len(tutte), 'nota', 'note')}. {elenco}{resto}", tipo="lettura")
    ordinali = {"prima": 0, "seconda": 1, "terza": 2, "quarta": 3, "quinta": 4, "ultima": 0, "1": 0, "2": 1, "3": 2, "4": 3, "5": 4}
    parole = [w for w in elimina[1].split() if len(w) > 2]
    if len(parole) == 1 and parole[0] in ordinali and len(tutte) > ordinali[parole[0]]:
        scelte = [tutte[ordinali[parole[0]]]]
    else:
        scelte = [n for n in tutte if parole and all(w in norm(n.testo).split() for w in parole)]
    if len(scelte) != 1:
        return _esito(chiarimento=("Quale nota elimino? Mi dica qualche parola del testo, oppure «la prima» dopo averle fatte leggere."
                                   if not scelte else f"Ci sono {len(scelte)} note con queste parole. Mi dica qualche parola in più."))
    return _esito(f"elimina la mia nota id {scelte[0].id}")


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
    # «…per il cliente (di questa pratica)», «…per il nostro assistito»: è il cliente del fascicolo, che il comando dice già.
    dettaglio = re.sub(r"(?:^|\s+)(?:per|del|dal|al)\s+(?:il\s+|la\s+)?(?:(?:mio|nostro|mia|nostra)\s+)?(?:cliente|assistit[oa])"
                       r"(?:\s+di)?\s*$", "", dettaglio, flags=re.IGNORECASE).strip(" ,")
    comando = f"Preparami {_articolo(atto)} {atto}" + (f" {dettaglio}" if dettaglio else "") + " per il cliente di questo fascicolo"
    esito = _esito(comando, aperto=chiave, stato={"case": chiave}, tipo="atto")
    esito["dettaglio"] = dettaglio  # si verifica dopo se è entrato nella bozza: se no, la segretaria lo dice
    return esito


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
    q = norm(question)
    if not bozze or not re.search(r"\bbozz[ae]\b", q):
        # Documento caricato (Word o testo) oppure nessuna bozza del software: correzione su una nuova versione.
        caricato = _correzione_documento(question, q, sostituzione, chiave, state, ci_sono_bozze=bool(bozze))
        if caricato is not None:
            return caricato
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
    nuovo = _accorda_iniziale(prima, nuovo)
    if not nuovo or "»" in prima or "»" in nuovo:
        return _esito(chiarimento="Mi ripete il testo corretto?", stato={"case": chiave})
    return _esito(f"sostituisci nella bozza dei prossimi passi id {bozza['documentoId']} del fascicolo id {chiave} "
                  f"il testo «{prima}» con «{nuovo}»", aperto=chiave, stato={"case": chiave})


def _accorda_iniziale(prima: str, nuovo: str) -> str:
    """A metà frase la maiuscola della dettatura si toglie, ma solo alla prima lettera e mai a sigle o parole in maiuscolo.

    «sostituisci dieci con Quindici» → «quindici»; «sostituisci bozza con PROVA» resta «PROVA», «INPS» resta «INPS».
    """
    parola = (nuovo.split() or [""])[0]
    if not prima[:1].islower() or not parola[:1].isupper():
        return nuovo
    if len(parola) > 1 and any(c.isupper() for c in parola[1:]):
        return nuovo  # sigla, parola tutta maiuscola o con maiuscole interne (PROVA, INPS, McDonald)
    return nuovo[:1].lower() + nuovo[1:]


_PAROLE_VUOTE = {"correggi", "corregga", "correggere", "sostituisci", "sostituire", "modifica", "cambia", "rettifica", "documento",
                 "documenti", "atto", "testo", "file", "nella", "nello", "nel", "della", "dello", "del", "questa", "questo", "pratica",
                 "fascicolo", "causa", "word", "parola", "parole", "frase", "favore", "puoi", "potresti", "caricato", "quello",
                 "quella", "bozza", "bozze"}


def _correzione_documento(question: str, q: str, sostituzione, chiave: str, state: dict, *, ci_sono_bozze: bool) -> dict | None:
    """Correzione di un documento caricato: sceglie il documento, verifica che si possa modificare, trova il passaggio."""
    from lex.http_correggi_documento import TESTO, WORD, e_firmato, testo_modificabile
    from web.services import lex_colloquio_fonti as db
    from web.services.archivio_letture_runtime import _bytes_documento
    from web.services.lex_colloquio_studio import norm
    from web.services.lex_lettura_atti import documenti, nomi_visibili
    from web.services.lex_segretaria_documenti import nome_umano

    pratica = db.case_by_id(chiave)
    if pratica is None:
        return _esito(chiarimento=NON_ACCESSIBILE)
    presenti = documenti(pratica)
    nomi = nomi_visibili(pratica)

    def nome(d) -> str:
        return str(nomi.get(id(d)) or getattr(d, "nome", "") or "")

    prima_del_verbo = q[:q.find(norm(sostituzione[0]).split(" ")[0])] if sostituzione else q
    parole = [w for w in prima_del_verbo.split() if len(w) > 3 and w not in _PAROLE_VUOTE]
    scelti = [d for d in presenti if parole and all(w in norm(nome(d)).split() for w in parole)]
    if not scelti and state.get("atto"):
        scelti = [d for d in presenti if str(d.id) == str(state["atto"])]
    correggibili = [d for d in presenti if str(getattr(d, "nome", "")).casefold().endswith(WORD + TESTO) and not e_firmato(d)]
    if not scelti:
        if parole and not ci_sono_bozze:
            return _esito(chiarimento="Non trovo un documento con questo nome nella pratica. Me lo dice come compare nella sezione "
                                      "Documenti?", stato={"case": chiave})
        if parole or (not correggibili and ci_sono_bozze):
            return None  # si parla di una bozza del software: prosegue la correzione delle bozze
        if not correggibili:
            return _esito(chiarimento=("In questa pratica non ci sono documenti Word o di testo né bozze che posso correggere. "
                                       "I PDF e gli atti firmati non si modificano: posso prepararle una bozza corretta da "
                                       "rivedere. Vuole?"), stato={"case": chiave})
        scelti = correggibili
    modificabili = [d for d in scelti if d in correggibili]
    if len(scelti) > 1 and not modificabili:
        firmati = any(e_firmato(d) for d in scelti)
        return _esito(chiarimento=("I documenti con questo nome sono " + ("atti firmati digitalmente o PDF" if firmati else "PDF") +
                                   ": non li modifico. Posso prepararle una bozza corretta da rivedere. Vuole?"), stato={"case": chiave})
    if modificabili:
        scelti = modificabili
    if len(scelti) > 1:
        elenco = "; ".join(f"{i}. {nome_umano(nome(d))}" for i, d in enumerate(scelti[:4], 1))
        return _esito(chiarimento=f"Quale documento correggo? {elenco}.", stato={"operazione": question[:240], "case": chiave})
    documento = scelti[0]
    detto_nome = nome_umano(nome(documento))
    if e_firmato(documento):
        return _esito(chiarimento=(f"«{detto_nome}» è firmato digitalmente: la firma attesta quel contenuto e non lo modifico. "
                                   "Posso prepararle una bozza corretta da rivedere e firmare di nuovo. Vuole?"), stato={"case": chiave})
    if not str(documento.nome).casefold().endswith(WORD + TESTO):
        return _esito(chiarimento=(f"«{detto_nome}» non è un documento Word o di testo: non lo modifico. "
                                   "Posso prepararle una bozza corretta da rivedere. Vuole?"), stato={"case": chiave})
    if not sostituzione:
        return _esito(chiarimento=f"In «{detto_nome}» che cosa sostituisco, e con che cosa? Per esempio: «sostituisci dieci giorni "
                                  "con quindici giorni».", stato={"operazione": question[:240], "case": chiave})
    dati = _bytes_documento(chiave, documento)
    if not dati or e_firmato(documento, dati):
        return _esito(chiarimento=f"Non posso modificare «{detto_nome}»: il file non è leggibile oppure è firmato.", stato={"case": chiave})
    try:
        testo = testo_modificabile(dati, documento.nome) or ""
    except Exception:  # file Word danneggiato o non leggibile: nessuna proposta
        testo = ""
    detto, nuovo = sostituzione[1].strip(" ,;:"), _pulito(sostituzione[2], 1000)
    nuovo = re.sub(r"\s+(?:nella|nel|della|del|sulla|sul)\s+(?:bozza|documento|atto|pratica|fascicolo)\b.*$", "", nuovo,
                   flags=re.IGNORECASE).strip()
    trovati = _passaggio(testo, detto)
    if not trovati:
        return _esito(chiarimento=f"In «{detto_nome}» non trovo «{detto}». Me lo ripete come è scritto nel testo?", stato={"case": chiave})
    if len(trovati) > 1:
        return _esito(chiarimento=f"«{detto}» compare {len(trovati)} volte nel documento. Mi dica qualche parola in più del "
                                  "passaggio da correggere.", stato={"case": chiave})
    prima = trovati[0]
    nuovo = _accorda_iniziale(prima, nuovo)
    if not nuovo or "»" in prima or "»" in nuovo:
        return _esito(chiarimento="Mi ripete il testo corretto?", stato={"case": chiave})
    return _esito(f"correggi nel documento id {documento.id} del fascicolo id {chiave} il testo «{prima}» con «{nuovo}»",
                  aperto=chiave, stato={"case": chiave})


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


# ---------------------------------------------------------------- eliminazione di un documento (cestino)
_ELIMINA_DOCUMENTO = re.compile(
    r"\b(?:elimin\w*|cancell\w*|cestin\w*|butt\w*|rimuov\w*|sposta\w*\s+nel\s+cestino)\s+(?:definitivamente\s+|per sempre\s+)?"
    r"(?:(?:il|lo|la|l['’]|quel(?:lo)?)\s*)?(?:documento|file|allegato)\b\s*(.*)$", re.IGNORECASE)
_PAROLE_NOME_VUOTE = {"il", "lo", "la", "le", "di", "del", "della", "dello", "alle", "alla", "allo", "nel", "nella", "dal",
                      "dalla", "per", "che", "questo", "questa", "pratica", "fascicolo", "documento", "file", "cestino", "favore"}


def _eliminazione_documento(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    """«Elimina il documento procura alle liti 20261220»: proposta di spostamento nel cestino del fascicolo aperto.

    Si usa la stessa via del pulsante «Sposta nel cestino» (``lex/http_cestino_documenti.py``: permessi del
    fascicolo, codice monouso di ``lex/conferme_operazioni.py``); il documento resta recuperabile dal cestino.
    A voce l'eliminazione parte solo con «confermo l'eliminazione» (``lex_segretaria_conferme``, tipo ELIMINAZIONE).
    """
    m = _ELIMINA_DOCUMENTO.search(question)
    if not m:
        return None
    if re.search(r"\bdefinitiv\w*|\bper sempre\b", question, re.IGNORECASE):
        return _esito(chiarimento="A voce non elimino documenti in modo definitivo: posso spostarlo nel cestino della pratica, "
                                  "da cui si può recuperare. L’eliminazione definitiva si fa dal cestino, nella sezione Documenti. "
                                  "Vuole che lo sposti nel cestino?")
    chiave, domanda, resto, _detta = _fascicolo(m[1], state, opened)
    if domanda:
        return _esito(chiarimento=domanda, stato={"operazione": question[:240]})
    if not chiave:
        return _esito(chiarimento="Di quale pratica è il documento da eliminare? Mi dica il cliente o il numero di ruolo.",
                      stato={"operazione": question[:240]})
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_colloquio_studio import norm
    from web.services.lex_lettura_atti import documenti, nomi_visibili
    from web.services.lex_segretaria_documenti import nome_umano

    pratica = db.case_by_id(chiave)
    if pratica is None:
        return _esito(chiarimento=NON_ACCESSIBILE)
    nomi = nomi_visibili(pratica)

    def nome(d) -> str:
        return str(nomi.get(id(d)) or getattr(d, "nome", "") or "")

    parole = [w for w in norm(resto).split() if w not in _PAROLE_NOME_VUOTE]
    if not parole:
        return _esito(chiarimento="Quale documento elimino? Me lo dica come compare nella sezione Documenti.",
                      stato={"operazione": question[:240], "case": chiave})
    scelti = [d for d in documenti(pratica) if all(w in norm(nome(d)).split() for w in parole)]
    if not scelti:
        return _esito(chiarimento=f"Nella pratica non trovo un documento «{resto.strip(' .')}». Me lo dice come compare nella "
                                  "sezione Documenti? Non ho eliminato nulla.", stato={"case": chiave})
    if len(scelti) > 1:
        elenco = "; ".join(f"{i}. {nome_umano(nome(d))}" for i, d in enumerate(scelti[:4], 1))
        return _esito(chiarimento=f"Ci sono {len(scelti)} documenti con questo nome: {elenco}. Quale elimino? "
                                  "Non ho eliminato nulla.", stato={"case": chiave})
    return _esito(f"sposta nel cestino il documento id {scelti[0].id}", aperto=chiave, stato={"case": chiave})


def comando_segretaria(question: str, state: dict, opened: str, oggi: date) -> dict | None:
    """Traduce la richiesta; None se non è una di queste. Il risultato ha comando, chiarimento, aperto, stato."""
    for traduttore in (lambda: atto_in_sospeso(question, state, opened, oggi), lambda: invio_della_bozza(question, state),
                       lambda: _note_personali(question, state, opened, oggi),
                       lambda: _eliminazione_documento(question, state, opened, oggi),
                       lambda: _correzione(question, state, opened, oggi), lambda: _nota(question, state, opened, oggi),
                       lambda: _atto(question, state, opened, oggi), lambda: _consultazione(question, state, opened, oggi),
                       lambda: _termine(question, state, opened, oggi)):
        esito = traduttore()
        if esito is not None:
            return esito
    return None
