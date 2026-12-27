"""Operazioni dette a voce nel colloquio con Lex, eseguite solo con la conferma esplicita dell'avvocato.

Le operazioni le esegue Lex AI con i suoi comandi governati (permessi, controlli di sovrapposizione,
codice di conferma monouso con scadenza: ``lex/conferme_operazioni.py``). Qui si fanno due cose sole:

1. si traduce una richiesta parlata («fissami un appuntamento con Mario Rossi domani alle 16») nel
   comando scritto che Lex AI riconosce («crea un appuntamento “Incontro con Mario Rossi” il
   18/12/2026 alle 16:00; cliente <id>»), senza inventare dati: se manca il giorno o l'ora si chiede;
2. la proposta di Lex AI (scheda e pulsante «Conferma…») diventa una domanda a voce: il comando di
   conferma resta nel contesto firmato del colloquio e parte solo dopo un «sì» esplicito.
"""
from __future__ import annotations

import re
from datetime import date, datetime

_RICHIESTA = re.compile(
    r"\b(?:fiss|prenot|cre|mett|programm|segn|inser|aggiung|registr)\w*(?: in agenda)?\s+"
    r"(?:(?:mi|ci)\s+)?(?:un |una |un['’] ?)?(appuntamento|incontro|riunione|udienza|promemoria|consulenza|telefonata)\b(.*)",
    re.IGNORECASE)
_CODA_DEL_NOME = frozenset({"il", "lo", "la", "l", "per", "di", "del", "nel", "al", "alle", "a", "in", "entro", "giorno"})
_ORA = re.compile(r"\b(?:alle|ore|per le)\s+(\d{1,2})(?:(?:[:.]|\s+e\s+)(\d{1,2}))?\b", re.IGNORECASE)
_GIORNI = re.compile(r"\b(?:oggi|domani|dopodomani|luned[iì]|marted[iì]|mercoled[iì]|gioved[iì]|venerd[iì]|sabato|domenica|"
                     r"\d{1,2}(?:/\d{1,2}(?:/\d{2,4})?| (?:gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|"
                     r"settembre|ottobre|novembre|dicembre)))\b.*", re.IGNORECASE)


def risposta_conferma(q: str, tipo: str = "scrittura") -> str:
    """«si», «no», «ambigua» (assenso che non basta) oppure "" se la frase non risponde alla domanda di conferma.

    Le regole stanno in ``lex_segretaria_conferme``: invii ed eliminazioni vogliono la frase esplicita.
    """
    from web.services.lex_segretaria_conferme import risposta

    return risposta(q, tipo)


def comando_appuntamento(question: str, oggi: date) -> tuple[str, str]:
    """(comando per Lex AI, domanda di chiarimento). Uno dei due è vuoto; entrambi vuoti se non è un appuntamento."""
    from web.services.lex_colloquio_studio import Clarify, norm, period

    richiesta = _RICHIESTA.search(question)
    if not richiesta:
        return "", ""
    genere, resto = richiesta[1].lower(), richiesta[2]
    q = norm(resto)
    if not _GIORNI.search(resto):
        return "", "Per quale giorno lo fisso?"
    ora = _ORA.search(resto)
    if not ora:
        return "", "A che ora?"
    try:
        giorno, _ = period(q, oggi, "appuntamenti")
    except Clarify as exc:
        return "", str(exc)
    hh, mm = int(ora[1]), int(ora[2] or 0)
    if not (0 <= hh <= 23 and 0 <= mm <= 59) or giorno < oggi:
        return "", "Mi ripete giorno e ora? Non riesco a fissarli così."
    detto = _testo_detto(resto)
    titolo_detto = re.match(r"(?:con\s+)?(?:(?:il|come)\s+)?(?:titolo|oggetto|intitolato)\s*[:,]?\s+(.+)", detto, re.IGNORECASE)
    con = None if titolo_detto else re.search(r"\bcon\s+(.+)", resto, re.IGNORECASE)
    persona = ""
    if con:
        persona = _GIORNI.split(con[1])[0]
        persona = _ORA.split(persona)[0].strip(" ,.;")
        # «con Sara Spagnolo il 12 gennaio»: l'articolo o la preposizione della data non fanno parte del nome.
        # Parola per parola, non con un'espressione «(\s+parola)+$» che rallenta su molti spazi (CodeQL, 21/12/2026).
        parti = persona.split()
        while len(parti) > 1 and parti[-1].lower() in _CODA_DEL_NOME:
            parti.pop()
        persona = " ".join(parti).strip(" ,.;")
    etichetta = {"appuntamento": "Incontro", "consulenza": "Consulenza", "telefonata": "Telefonata",
                 "riunione": "Riunione", "incontro": "Incontro", "udienza": "Udienza", "promemoria": "Promemoria"}[genere]
    titolo = f"{etichetta} con {persona}" if persona else etichetta
    if titolo_detto or (detto and not con):
        # Il titolo è il testo detto dall'avvocato, così com'è: niente «Incontro con titolo …».
        titolo = (titolo_detto[1] if titolo_detto else detto).strip(" ,.;:«»“”\"")[:200]
    if len(titolo) < 4:
        return "", "Che titolo do all’appuntamento?"
    categoria = {"udienza": "un’udienza", "promemoria": "un promemoria"}.get(genere, "un appuntamento")
    comando = f"crea {categoria} “{titolo}” il {giorno:%d/%m/%Y} alle {hh:02d}:{mm:02d}"
    cliente = _cliente_unico(persona)
    if cliente:
        comando += f"; cliente {cliente}"
    return comando, ""


_DATA_DETTA = re.compile(
    r"(?:\b(?:il|lo|la|l['’]|per|di|del|nel|al|giorno|entro)\s+)*\b(?:oggi|domani|dopodomani|luned[iì]|marted[iì]|mercoled[iì]|"
    r"gioved[iì]|venerd[iì]|sabato|domenica|\d{1,2}(?:/\d{1,2}(?:/\d{2,4})?| (?:gennaio|febbraio|marzo|aprile|maggio|giugno|"
    r"luglio|agosto|settembre|ottobre|novembre|dicembre)(?: \d{4})?))\b(?:\s+prossim[oa])?", re.IGNORECASE)
_RIEMPITIVI = {"di", "del", "la", "il", "in", "mattina", "pomeriggio", "sera", "mattino", "prossimo", "prossima", "agenda", "e", "a"}


def _testo_detto(resto: str) -> str:
    """Ciò che resta della richiesta tolti giorno e ora: «… alle 16 PROVA COLLAUDO LEX» → «PROVA COLLAUDO LEX»."""
    testo = _ORA.sub(" ", _DATA_DETTA.sub(" ", resto))
    testo = re.sub(r"\s+", " ", testo).strip(" ,.;:")
    if not testo or all(p.casefold() in _RIEMPITIVI for p in re.findall(r"\w+", testo)):
        return ""
    # «in studio», «presso il tribunale», «per un’ora»: luogo o durata, non il titolo.
    if re.match(r"(?:in|presso|a|al|allo|alla|nel|nello|nella|per|da|dal|dalla|su|sul|sulla)\b", testo, re.IGNORECASE):
        return ""
    return testo


def _cliente_unico(persona: str) -> str:
    """ID del cliente visibile che corrisponde al nome detto, solo se è uno e uno solo."""
    from web import helpers
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_colloquio_studio import matches, norm

    parole = [w for w in norm(persona).split() if len(w) > 2 and w not in {"cliente", "signor", "signora", "dottor", "avvocato"}]
    if not parole or not db.allowed("clienti.leggi"):
        return ""
    candidati = [c for c in helpers.get_clienti().tutti() if matches(parole, c.nome_completo)]
    return candidati[0].id if len(candidati) == 1 else ""


def _valore_parlabile(valore: str) -> str:
    """Date ISO delle schede di Lex AI nella forma che lo strato voce sa dire («il 18/12/2026 alle 16:00»)."""
    try:
        quando = datetime.fromisoformat(valore)
    except ValueError:
        return valore
    return f"il {quando:%d/%m/%Y alle %H:%M}" if "T" in valore else f"il {quando:%d/%m/%Y}"


def _iso(valore: str) -> str:
    """«21/12/2026 10:00» → «2026-12-21T10:00»; i valori già ISO o non data restano come sono."""
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})(?:[ T](\d{1,2}:\d{2}))?", valore.strip())
    if not m:
        return valore
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" + (f"T{m[4]}" if m[4] else "")


_PROMPT_DI_CONFERMA = re.compile(r"^(?:conferma|esegui decisione)\b.*\b[a-f0-9]{24}\b", re.IGNORECASE)


def _voci_di_azione(blocchi: list):
    """Pulsanti della risposta di Lex AI: quelli del blocco «actions» e quelli dentro le schede."""
    for blocco in blocchi or []:
        if not isinstance(blocco, dict):
            continue
        voci = blocco.get("items") if blocco.get("type") == "actions" else blocco.get("actions")
        for voce in voci or []:
            if isinstance(voce, dict) and voce.get("prompt"):
                yield voce


def proposta(blocchi: list) -> tuple[str, str, str]:
    """(riepilogo scritto, domanda parlata, comando di conferma) di una proposta di Lex AI, o tre vuoti.

    È una conferma ogni pulsante dichiarato ``requires_confirmation`` e ogni pulsante il cui comando porta il
    codice monouso di ``lex/conferme_operazioni.py`` (invio di messaggi, cestino, versioni, dati del fascicolo):
    nessuna scrittura proposta da Lex AI può sfuggire alla domanda a voce. Il comando restituito porta il tipo
    di rischio (invio, eliminazione, scrittura) usato da ``lex_segretaria_conferme``.
    """
    from web.services.lex_segretaria_conferme import ComandoDiConferma, frase_richiesta, tipo_di_operazione

    comando, etichetta = "", ""
    for voce in _voci_di_azione(blocchi):
        if voce.get("requires_confirmation") or _PROMPT_DI_CONFERMA.search(str(voce["prompt"])):
            comando, etichetta = str(voce["prompt"]), str(voce.get("label") or "")
    if not comando:
        return "", "", ""
    tipo = tipo_di_operazione(etichetta, comando)
    scheda = next((b for b in blocchi if isinstance(b, dict) and b.get("type") == "client_card"), {})
    titolo = str(scheda.get("title") or "").strip()
    campi = {str(c.get("label")): str(c.get("value")) for c in scheda.get("fields") or []
             if isinstance(c, dict) and c.get("value")}
    righe = [f"{k}: {_valore_parlabile(v) if k.startswith('Data') else v}" for k, v in campi.items()]
    richiesta = frase_richiesta(tipo)
    scritto = (f"Proposta: {titolo}. " if titolo else "Proposta pronta. ") + "; ".join(righe) + \
        (". Per procedere dica «sì, confermo»." if richiesta == "Confermo?" else f". {richiesta}")
    azione = etichetta.lower().replace("conferma ", "")
    nuova = next((v for k, v in campi.items() if "propost" in k.lower() or k.lower().startswith("nuova data")), "")
    quando = campi.get("Data e ora") or campi.get("Scadenza") or campi.get("Data") or ""
    dettagli = []
    for chiave in ("Cliente", "Fascicolo", "Luogo"):
        # «Fascicolo: Nessuno» è un campo vuoto della scheda: a voce non si dice «per Nessuno».
        if campi.get(chiave) and campi[chiave].strip().lower() not in {"nessuno", "nessuna", "-", "n.d.", "non indicato"}:
            dettagli.append(("con " if chiave == "Cliente" else ("per " if chiave == "Fascicolo" else "presso ")) + campi[chiave])
    nome = f"«{titolo}»" if titolo else "l’operazione"
    if gia := campi.get("Già in Agenda a quell’ora"):
        # Orario occupato: si dice con quale impegno e si chiede se fissarlo comunque (conferma esplicita come per ogni scrittura).
        return gia, gia, ComandoDiConferma(comando, tipo, f"Fisso comunque {nome}")

    def campo(*inizi: str) -> str:
        return next((v for k, v in campi.items() if k.lower().startswith(inizi)), "")

    nota, attuale, proposto = campo("nota da aggiungere", "testo da aggiungere"), campo("testo attuale"), campo("testo proposto")
    if tipo == "invio":
        # Prima di un invio si ripete tutto: a chi, con quale oggetto e con quale testo.
        cosa = next((c for c in ("PEC", "email", "SMS", "WhatsApp") if c.lower() in etichetta.lower()), "")
        cosa = {"PEC": "la PEC", "email": "l’email", "SMS": "l’SMS", "WhatsApp": "il messaggio WhatsApp"}.get(cosa, "il messaggio")
        destinatario = campo("destinatario", "a:", "cliente", "indirizzo") or titolo
        parlato = f"Sto per inviare {cosa}" + (f" a {destinatario}" if destinatario else "")
        for chiave, intro in (("oggetto", "oggetto"), ("testo", "testo"), ("messaggio", "testo")):
            if (valore := campo(chiave)) and valore not in parlato:
                parlato += f"; {intro}: {valore}"
    elif nota and titolo == "Le mie note":
        parlato = f"Aggiungo alle sue note: «{nota}»"
    elif campo("nota da eliminare"):
        parlato = f"Elimino dalle sue note: «{campo('nota da eliminare')}»"
    elif nota:
        parlato = f"Aggiungo alle note della pratica {titolo}: «{nota}»"
    elif campo("nuove note"):
        parlato = f"Sostituisco le note della pratica {titolo} con: «{campo('nuove note')}»"
    elif attuale and proposto and "correzione documento" in azione:
        from web.services.lex_segretaria_documenti import nome_umano

        parlato = (f"Nel documento «{nome_umano(titolo)}» sostituisco «{attuale}» con «{proposto}». "
                   "Salvo una nuova versione: l’originale resta nello storico del documento")
    elif attuale and proposto:
        parlato = (f"Nella bozza {nome} sostituisco «{attuale}» con «{proposto}». "
                   "La versione precedente resta nello storico del documento")
    elif "cestino" in azione:
        documento = campo("documento")
        if documento:
            from web.services.lex_segretaria_documenti import nome_umano

            nome = f"il documento «{nome_umano(documento)}»"
        parlato = f"Sposto nel cestino {nome}; resta recuperabile dal cestino della pratica"
    elif "definitivamente" in azione or "definitiva" in azione:
        parlato = f"Elimino definitivamente {nome}: non si potrà recuperare"
    elif "ripristino versione" in azione:
        parlato = f"Ripristino la versione indicata di {nome}. Il file attuale resta nello storico"
    elif "salvataggio" in azione or azione.startswith("salva"):
        parlato = f"Salvo nel fascicolo la bozza {nome}"
    elif "spostamento" in azione and nuova:
        parlato = f"Sposto {nome} a {_valore_parlabile(_iso(nuova))}"
    elif "completamento" in azione:
        parlato = f"Segno come completata {nome}" + (f", {', '.join(dettagli[1:2] or dettagli[:1])}" if dettagli else "")
    elif "eliminazione" in azione or "annullamento" in azione:
        parlato = f"Elimino {nome}"
    else:
        parlato = f"Ho preparato {nome}" + (f", {_valore_parlabile(_iso(quando))}" if quando else "") + \
            (", " + ", ".join(dettagli) if dettagli else "")
    cosa = parlato
    parlato += ". " + richiesta
    return scritto, parlato, ComandoDiConferma(comando, tipo, cosa)


def esito_parlato(testo: str) -> str:
    """Esito di un'operazione confermata, detto in breve."""
    if re.search(r"aggiunto all’Agenda|aggiunto all'Agenda", testo):
        return "Fatto, l’ho inserito in agenda."
    if m := re.search(r"Ho registrato (?:(\d+) h)?\s*(?:(\d+) min)? in Ore lavorate", testo):
        ore, minuti = int(m[1] or 0), int(m[2] or 0)
        durata = " e ".join(x for x in ((f"{ore} {'ora' if ore == 1 else 'ore'}" if ore else ""),
                                         (f"{minuti} minuti" if minuti else "")) if x)
        return f"Fatto, ho registrato {durata} nel timesheet."
    return testo


# ---------------------------------------------------------------- compensi forensi (D.M. 55/2014, D.M. 147/2022)
# Domanda parlata → comando del calcolatore nativo di Lex AI (lex/http_compensi_forensi.py), che applica i parametri.
_COMPENSI = re.compile(r"\b(?:quanto (?:mi|ci|gli|le) spetta|quanto (?:posso|possiamo|devo) chiedere|quanto (?:chiedo|prendo|fatturo)|"
                       r"compens\w*|preventiv\w* (?:per|di) (?:una|un) (?:causa|giudizio|ricorso|decreto|procediment\w*|appello|separazione|divorzio)|parcella|notula|onorari\w*|parametri forensi)\b")
_PROCEDIMENTI = [  # (parole dette, codice del catalogo, area del catalogo) — dal più specifico al più generico
    (r"opposizione (?:a|al) decreto ingiuntivo.*giudice di pace", "civile_opposizione_monitorio_gdp", "Civile di cognizione"),
    (r"opposizione (?:a|al) decreto ingiuntivo", "civile_opposizione_monitorio", "Civile di cognizione"),
    (r"decreto ingiuntivo|monitorio|ingiunzione", "civile_monitorio", "Civile di cognizione"),
    (r"sfratto|locazion", "civile_convalida_sfratto", "Civile di cognizione"),
    (r"risarcimento.*giudice di pace", "civile_risarcimento_danni_gdp", "Civile di cognizione"),
    (r"appello.*giudice di pace", "civile_appello_da_gdp", "Civile di cognizione"),
    (r"giudice di pace", "civile_gdp", "Civile di cognizione"),
    (r"licenziament", "lavoro_licenziamento", "Controversie di lavoro"),
    (r"appello.*lavoro|lavoro.*appello", "lavoro_appello", "Controversie di lavoro"),
    (r"\blavoro\b|differenze retributive", "lavoro_primo_grado", "Controversie di lavoro"),
    (r"previdenz|inps|assistenzial", "previdenza_giudiziale", "Previdenza e assistenza"),
    (r"consiglio di stato", "amministrativo_cds", "Amministrativo / TAR-CdS"),
    (r"\btar\b|amministrativ", "amministrativo_tar", "Amministrativo / TAR-CdS"),
    (r"tributar|\bcgt\b|accertamento", "tributario_primo_grado", "Tributario / CGT"),
    (r"appello penale|penale.*appello", "penale_appello", "Penale"),
    (r"penal", "penale_primo_grado", "Penale"),
    (r"precetto", "esecuzione_precetto", "Esecuzione mobiliare"),
    (r"presso terzi", "esecuzione_presso_terzi", "Esecuzione mobiliare"),
    (r"esecuzione immobiliare|pignoramento immobiliare", "esecuzione_immobiliare", "Esecuzione immobiliare"),
    (r"esecuzion|pignorament", "esecuzione_mobiliare", "Esecuzione mobiliare"),
    (r"mediazion", "mediazione_adr", "Mediazione (D.Lgs. 28/2010)"),
    (r"negoziazion", "negoziazione_adr", "Negoziazione Assistita (D.L. 132/2014)"),
    (r"diffida|messa in mora", "stragiud_diffida", "Stragiudiziale / Consulenza"),
    (r"parere|consulenza", "stragiud_consulenza", "Stragiudiziale / Consulenza"),
    (r"cassazione", "civile_cassazione", "Civile di cognizione"),
    (r"appello", "civile_appello", "Civile di cognizione"),
    (r"risarcimento", "civile_risarcimento_danni", "Civile di cognizione"),
]
_UNITA = {"un": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9}
_DECINE = {"venti": 20, "trenta": 30, "quaranta": 40, "cinquanta": 50, "sessanta": 60, "settanta": 70, "ottanta": 80, "novanta": 90}
_NUMERI = {  # «ottomila», «venticinquemila», «centoventimila»: le somme come si dicono a voce
    **_UNITA, **_DECINE, "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13, "quattordici": 14, "quindici": 15, "sedici": 16,
    "diciassette": 17, "diciotto": 18, "diciannove": 19,
    **{(decina[:-1] if u in {"un", "otto"} else decina) + u: d + n for decina, d in _DECINE.items() for u, n in _UNITA.items()}}
_NUMERI |= {"cento" + nome: 100 + n for nome, n in tuple(_NUMERI.items())}
_NUMERI |= {"cento": 100, **{u + "cento": 100 * n for u, n in _UNITA.items() if n > 1}}


def _valore(q: str) -> int:
    """Valore della controversia detto a voce: «50.000 euro», «50 mila», «cinquantamila», «un milione»."""
    if m := re.search(r"\b(\d{1,3}(?:[. ]\d{3})+|\d+)(?:,\d+)?\s*(mila|milioni|milione|k)?\b", q):
        numero = int(re.sub(r"[. ]", "", m[1]))
        moltiplicatore = {"mila": 1000, "k": 1000, "milione": 1_000_000, "milioni": 1_000_000}.get(m[2] or "", 1)
        return numero * moltiplicatore
    if m := re.search(r"\b(" + "|".join(sorted(_NUMERI, key=len, reverse=True)) + r")\s?(mila|milioni|milione)\b", q):
        return _NUMERI[m[1]] * (1000 if m[2] == "mila" else 1_000_000)
    if re.search(r"\b(?:mille|un milione)\b", q):
        return 1_000_000 if "milione" in q else 1000
    return 0


def comando_compensi(question: str) -> tuple[str, str]:
    """(comando per il calcolatore dei compensi, domanda di chiarimento). Entrambi vuoti se non si chiede il compenso."""
    from web.services.lex_colloquio_studio import norm

    q = norm(question)
    if not _COMPENSI.search(q):
        return "", ""
    valore = _valore(q)
    if not valore:
        return "", "Qual è il valore della causa?"
    codice, area = "civile_cognizione_primo_grado", "Civile di cognizione"
    for parole, voce, ambito in _PROCEDIMENTI:
        if re.search(parole, q):
            codice, area = voce, ambito
            break
    comando = f"calcola i compensi forensi; area={area}; procedimento={codice}; valore={valore}"
    if m := re.search(r"\bcomplessita (molto alta|alta|media|bassa)\b", q):
        comando += f"; complessità={m[1]}"
    return comando, ""


def solo_totale(detto: str) -> str:
    """«E con cassa forense e IVA?»: del calcolo già detto si ridice soltanto il totale."""
    trovato = re.search(r"con (?:CPA|cassa forense) e IVA il totale è (.+?)\.(?=\s|$)", str(detto or ""))
    return f"Con cassa forense e IVA il totale è {trovato[1]}." if trovato else str(detto or "")


def risultato(blocchi: list) -> tuple[str, str]:
    """(dati scritti, sintesi parlata) delle schede di risultato di Lex AI (calcoli, consultazioni)."""
    schede = [b for b in blocchi or [] if isinstance(b, dict) and b.get("type") == "client_card" and b.get("fields")]
    if not schede:
        return "", ""
    campi = {str(c.get("label")): str(c.get("value")) for c in schede[0]["fields"] if isinstance(c, dict) and c.get("value")}
    righe = [f"{k}: {v}" for k, v in campi.items()]
    parlato = ""
    if "compens" in str(schede[0].get("title", "")).lower() and campi.get("Imponibile complessivo"):
        regola = campi.get("Regola", "")
        regola = regola[:1].lower() + regola[1:]
        grado = campi.get("Grado", "")
        scaglione = campi.get("Scaglione", "").replace("Da ", "da ").replace(" a ", " a ")
        complessita = campi.get("Complessità", "").lower()
        parlato = ("Secondo i parametri forensi" + (f", per {regola}" if regola else "")
                   + (f" davanti al {grado}" if grado and grado.lower() not in regola else "")
                   + (f", scaglione {scaglione}" if scaglione else "")
                   + (f", complessità {complessita}" if complessita else "")
                   + f", il compenso è di {campi['Imponibile complessivo']}, spese generali comprese")
        if campi.get("Totale fattura teorica"):
            parlato += f"; con CPA e IVA il totale è {campi['Totale fattura teorica']}"
        parlato += (". Sono i valori medi: posso ricalcolarlo con un’altra complessità." if complessita == "media"
                    else ". Posso ricalcolarlo con un’altra complessità.")
    return "; ".join(righe[:14]) + ".", parlato
