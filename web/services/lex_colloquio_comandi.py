"""Comandi detti a voce → comandi governati di Lex AI (scadenze, appuntamenti, attività, messaggi e PEC).

Una persona dice «spostami l'appuntamento con Rossi a lunedì alle 10» o «segnami una scadenza per il
deposito della memoria entro il 15 gennaio nella pratica Edilsud»; i comandi di Lex AI vogliono date
``gg/mm/aaaa``, orari ``hh:mm`` e titoli fra virgolette. Qui si fa solo la traduzione: permessi, verifiche e
conferma monouso restano dei comandi di Lex AI (``lex/http_crea_scadenza.py``, ``http_completa_scadenza.py``,
``http_sposta_appuntamento.py``, ``http_nuova_attivita.py``, ``http_bozza_messaggio.py``). Se manca un dato si
chiede; nulla viene inventato. I messaggi e le PEC si preparano sempre come bozza: l'invio è un comando a parte.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

_MESI = "gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre"
_GIORNO = (r"(?:oggi|domani|dopodomani|(?:luned|marted|mercoled|gioved|venerd)[iì]|sabato|domenica|"
           rf"(?:il |lo |l['’])?\d{{1,2}}(?:/\d{{1,2}}/\d{{4}}| (?:{_MESI})(?: \d{{4}})?)|tra \d{{1,3}} giorni)"
           r"(?: prossim[oa])?")
_ORA = re.compile(r"\b(?:alle|ore)\s+(\d{1,2})(?:(?:[:.]|\s+e\s+)(\d{1,2}))?\b", re.IGNORECASE)
_PRATICA = r"(?:(?:per|nella|nel|della|del|sulla|sul)\s+(?:la\s+|il\s+)?(?:pratica|fascicolo|causa)\s+)"
_VERBO_SCADENZA = r"(?:crea|aggiungi|registra|segna|metti|inserisci|annota)\w*"
# Solo l'ordine di depositare («deposita la memoria»), non le domande («cosa manca per depositare?»).
_DEPOSITO = re.compile(r"^(?:(?:ok|allora|lex|per favore|puoi|potresti)\s+)*(?:deposita(?:mi|lo|la|li)?|fai il deposito|"
                       r"invia il deposito|manda il deposito|procedi (?:con|al) (?:il )?deposito)\b",
                       re.IGNORECASE)


def _data(testo: str, oggi: date) -> date | None:
    from web.services.lex_colloquio_studio import Clarify, norm, period

    q = norm(testo)
    if m := re.search(r"\btra (\d{1,3}) giorni\b", q):
        return oggi + timedelta(days=int(m[1]))
    if m := re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", testo):
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    if not re.search(_GIORNO.replace("[iì]", "i"), q):
        return None
    try:
        giorno, fine = period(q, oggi, "scadenze")
    except Clarify:
        return None
    if giorno != fine:
        return None
    # «il 15 gennaio» detto a dicembre è il prossimo gennaio, non quello passato.
    if giorno < oggi and not re.search(r"\b(?:19|20)\d\d\b", q) and not re.search(r"\b(?:ieri|scors)", q):
        try:
            giorno = giorno.replace(year=giorno.year + 1)
        except ValueError:
            return None
    return giorno


def _ora(testo: str) -> str:
    m = _ORA.search(testo)
    if not m:
        return ""
    hh, mm = int(m[1]), int(m[2] or 0)
    return f"{hh:02d}:{mm:02d}" if 0 <= hh <= 23 and 0 <= mm <= 59 else ""


def _titolo(testo: str) -> str:
    testo = testo.strip(" ,.;:")
    while (nuovo := re.sub(r"^(?:per|di|del|della|dello|il|la|lo|i|gli|le|l['’]\s*|che)\s+(?=\S)|^l['’]\s*(?=\S)", "", testo, count=1,
                           flags=re.IGNORECASE)) != testo:
        testo = nuovo
    return testo[:1].upper() + testo[1:]


def fascicolo_unico(nome: str) -> tuple[str, str]:
    """(ID del fascicolo visibile detto per nome, domanda se sono più d'uno o nessuno)."""
    from web.services import lex_colloquio_fonti as db
    from web.services.lex_colloquio_studio import IGNORED, label, matches, norm, short

    ordinali = {"prima": 0, "primo": 0, "seconda": 1, "secondo": 1, "terza": 2, "terzo": 2}
    scelta = next((i for w, i in ordinali.items() if w in norm(nome).split()), None)
    parole = [w for w in norm(nome).split() if len(w) > 1 and w not in IGNORED and w not in ordinali
              and w not in {"quella", "quello", "intendo", "si"}]
    if not parole:
        return "", "Di quale pratica parliamo?"
    candidati = db.cases(parole[0])
    trovati = [f for f in candidati if matches(parole, f"{f.titolo} {f.nome_cliente} {f.controparte} {f.numero}")]
    if not trovati and len(parole) > 1:  # «Edilsud quella dell'appalto»: il nome resta il primo, il resto restringe
        trovati = [f for f in candidati if matches(parole[:1], f"{f.titolo} {f.nome_cliente} {f.controparte}")]
        trovati = [f for f in trovati if any(w in norm(f.titolo).split() for w in parole[1:])] or trovati
    if scelta is not None and len(trovati) > scelta:
        return trovati[scelta].id, ""
    if len(trovati) == 1:
        return trovati[0].id, ""
    if not trovati:
        return "", f"Non trovo una pratica «{nome}». Mi dice il cliente o il numero di ruolo?"
    elenco = "; ".join(f"{i}. {short(label(f), 80)}" for i, f in enumerate(trovati[:3], 1))
    return "", f"Ci sono più pratiche {nome}: {elenco}. Quale intende?"


def _crea_scadenza(question: str, oggi: date):
    m = re.search(_VERBO_SCADENZA + r"\s+(?:mi\s+)?(?:una\s+)?scadenza\s+(.+)", question, re.IGNORECASE)
    if not m:
        return None
    resto = m[1]
    pratica = re.search(_PRATICA + r"(.+?)\s*[.!?]?$", resto, re.IGNORECASE)
    if pratica:
        resto = resto[:pratica.start()].strip()
    quando = re.search(r"\s+(?:per|entro|il|al|a)\s+(" + _GIORNO + r")\b.*$", resto, re.IGNORECASE)
    if not quando:
        return "", "Per quale data la segno?"
    giorno = _data(quando[1], oggi)
    titolo = _titolo(resto[:quando.start()])
    if not giorno:
        return "", "Mi ripete la data? Non riesco a segnarla così."
    if len(titolo) < 4:
        return "", "Come chiamo la scadenza?"
    comando = f"crea una scadenza “{titolo}” per il {giorno:%d/%m/%Y}"
    if not pratica:
        return comando, ""
    chiave, domanda = fascicolo_unico(pratica[1])
    return (comando + f"; fascicolo {chiave}", "") if chiave else ("", domanda)


def _sposta(question: str, oggi: date):
    m = re.search(r"\b(?:sposta|rinvia|riprogramma|anticipa|posticipa)\w*\s+(?:l['’]\s*|la\s+|il\s+)?"
                  r"(appuntamento|scadenza|riunione|incontro)\s+(.+?)\s+(?:a|al|alla|per)\s+(" + _GIORNO + r".*)$",
                  question, re.IGNORECASE)
    if not m:
        return None
    giorno = _data(m[3], oggi)
    if not giorno:
        return "", "A quale giorno lo sposto?"
    cosa = m[2].strip(" ,.;:") if m[1].lower() != "scadenza" else _titolo(m[2])
    if m[1].lower() == "scadenza":
        return f"sposta la scadenza {cosa} al {giorno:%d/%m/%Y}", ""
    ora = _ora(m[3])
    return f"sposta l’appuntamento {cosa} al {giorno:%d/%m/%Y}" + (f" alle {ora}" if ora else ""), ""


def _attivita(question: str, oggi: date):
    m = re.search(r"\b(?:registra|aggiungi|annota|segna)\w*\s+(?:un['’]\s*|una\s+)?attivit[àa]\s+(.+)", question, re.IGNORECASE)
    if not m:
        return None
    resto = m[1]
    pratica = re.search(_PRATICA + r"(.+?)(?=\s+(?:" + _GIORNO + r")\b|\s*[:,]|$)", resto, re.IGNORECASE)
    if not pratica:
        return "", "In quale pratica la registro?"
    giorno = _data(resto, oggi) or oggi
    titolo = re.split(r"\s*[:,]\s*|\s+(?:titolo|con titolo|cioè)\s+", resto[pratica.end():], maxsplit=1)
    titolo = _titolo(titolo[-1]) if titolo and titolo[-1].strip() else ""
    titolo = re.sub(r"^(?:" + _GIORNO + r")\s*", "", titolo, flags=re.IGNORECASE).strip()
    if len(titolo) < 4:
        return "", "Che attività registro?"
    chiave, domanda = fascicolo_unico(pratica[1])
    if not chiave:
        return "", domanda
    return f"registra un’attività nel fascicolo {chiave} il {giorno:%d/%m/%Y} titolo “{_titolo(titolo)}”", ""


def _messaggio(question: str):
    m = re.search(r"\b(?:prepar|scriv|mand|invi|redig|compon)\w*\s+(?:mi\s+)?(?:una?\s+)?(?:bozza\s+(?:di\s+)?)?"
                  r"(pec|email|e-mail|mail|sms|whatsapp)\s+(.+)", question, re.IGNORECASE)
    if not m:
        return None
    canale = {"mail": "email", "e-mail": "email"}.get(m[1].lower(), m[1].lower())
    resto = m[2]
    # «al cliente», «al nostro cliente», «al cliente della pratica»: è il cliente del fascicolo aperto, non un nome da cercare.
    del_fascicolo = re.match(r"(?:al|alla|per il|per la|a)\s+(?:nostr[oa]\s+|mi[oa]\s+)?client[ei]"
                             r"(?:\s+(?:del|della|di questo|di questa|dello)\s+(?:fascicolo|pratica|causa))?"
                             r"(?=\s+(?:con|oggetto|testo|dicendo|scrivendo|per dire|che|e)\b|\s*[,.]|\s*$)", resto, re.IGNORECASE)
    cliente = None if del_fascicolo else re.match(
        r"(?:ad|all['’]|a|al|alla|per)\s*(?:cliente\s+|signor[ae]?\s+)?(.+?)(?=\s+(?:con oggetto|oggetto|per dire|"
        r"dicendo|scrivendo|con testo|testo|che)\b|$)", resto, re.IGNORECASE)
    if not (cliente or del_fascicolo):
        return "", "A chi la mando?"
    oggetto = re.search(r"\b(?:con oggetto|oggetto)\s+(.+?)(?=\s+(?:e|con)?\s*(?:testo|dicendo|scrivendo|per dire)\b|$)",
                        resto, re.IGNORECASE)
    testo = re.search(r"\b(?:testo|dicendo|scrivendo|per dire|che)\s+(.+)$", resto, re.IGNORECASE)
    if canale in {"pec", "email"} and not oggetto:
        return "", "Che oggetto metto?"
    if not testo and canale in {"sms", "whatsapp"}:
        return "", "Cosa scrivo nel messaggio?"
    comando = f"prepara una bozza {canale}" + (f" al cliente {cliente[1].strip()}" if cliente else "")
    if oggetto:
        comando += f" oggetto “{_titolo(oggetto[1])}”"
    if testo:
        corpo = re.sub(r"^che\s+", "", testo[1].strip(" ,.;:"), flags=re.IGNORECASE)
        comando += f" testo “{corpo[:1].upper() + corpo[1:]}”"
    return comando, ""


def deposito_a_voce(question: str) -> str:
    """Il deposito telematico richiede la firma digitale dell'avvocato: a voce si indica dove farlo."""
    if not _DEPOSITO.search(question):
        return ""
    return ("Il deposito telematico va firmato digitalmente da lei: lo prepara dalla sezione Deposito del fascicolo, "
            "dove controllo busta, firme e allegati prima dell’invio. Vuole intanto che le dica lo stato dei depositi della pratica?")


def comando_parlato(question: str, oggi: date) -> tuple[str, str]:
    """(comando per Lex AI, domanda di chiarimento) per una richiesta di operazione detta a voce; ("", "") se non è una."""
    for traduttore in (lambda: _sposta(question, oggi), lambda: _crea_scadenza(question, oggi),
                       lambda: _attivita(question, oggi), lambda: _messaggio(question)):
        esito = traduttore()
        if esito is not None:
            return esito
    return "", ""


_QUANTITA = {"un": 1, "una": 1, "mezz": 0.5, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8,
             "dieci": 10, "quindici": 15, "venti": 20, "trenta": 30, "quaranta": 40, "quarantacinque": 45}


def ore_a_voce(question: str) -> tuple[str, str] | None:
    """«Registra due ore di studio sulla pratica Rossi» → (domanda di conferma, comando del timesheet di Lex AI).

    Base: il timesheet dello studio (pct/timesheet.py) e il comando governato di Lex AI
    (lex/http_ore_lavorate.registra_ore_lavorate_http_payload). Nulla si scrive senza il «sì» dell'avvocato.
    """
    from web.services.lex_colloquio_studio import label, norm, short

    q = norm(question)
    m = re.search(r"\b(?:registra\w*|segna\w*|aggiungi\w*|metti\w*)\s+(\d+|[a-z]+)\s*(?:ora|ore|minuti)?\s*"
                  r"(?:e (?:mezza|mezzo))?\s*(ora|ore|minuti)\b(?: e (mezza|mezzo))?\s*(?:di |per )?(.*)$", q)
    if not m:
        return None
    numero = float(m[1]) if m[1].isdigit() else _QUANTITA.get(m[1])
    if numero is None:
        return "Quante ore devo registrare?", ""
    minuti = int(numero * (60 if m[2].startswith("or") else 1) + (30 if m[3] else 0))
    resto = m[4]
    pratica = re.search(r"\b(?:sulla|sul|nella|nel|per la|per il) (?:pratica|fascicolo|causa) (.+)$", resto)
    descrizione = (resto[:pratica.start()] if pratica else resto).strip() or "attività"
    giorno = "ieri" if re.search(r"\bieri\b", descrizione) else "oggi"
    descrizione = re.sub(r"\b(?:oggi|ieri)\b", "", descrizione).strip(" ,") or "attività"
    comando = f"registra {minuti} minuti per «{descrizione[:1].upper() + descrizione[1:]}» {giorno}"
    dove = ""
    if pratica:
        chiave, domanda = fascicolo_unico(pratica[1])
        if domanda:
            return domanda, ""
        from web.services import lex_colloquio_fonti as db

        fascicolo = db.case_by_id(chiave)
        comando += f" nel fascicolo {chiave}"
        dove = f" sulla pratica {short(label(fascicolo), 90)}" if fascicolo else ""
    durata = (f"{minuti // 60} {'ora' if minuti // 60 == 1 else 'ore'}" if minuti >= 60 else "") + \
        (f"{' e ' if minuti >= 60 else ''}{minuti % 60} minuti" if minuti % 60 else "")
    return f"Registro {durata} di {descrizione}{dove}, con data {giorno}. Confermo?", comando
