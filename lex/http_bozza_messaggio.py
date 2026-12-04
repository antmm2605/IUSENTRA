"""Compila il compositore nativo con un destinatario dell'anagrafica."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_INIZIO = re.compile(r"\s*(?:prepara(?:mi)?|componi|scrivi(?:mi)?|redigi)\s+(?:(?:un|una)\s+)?(?:bozza\s+(?:di\s+)?)?(pec|email(?: ordinaria)?|sms|whatsapp)\b", re.I)
_INVIA = re.compile(r"\s*invia(?: in chat)?\s+(?:(?:un|una)\s+)?(?:messaggio\s+)?(sms|whatsapp|pec|email(?: ordinaria)?)\b", re.I)
_TESTO = r'(?:"([^"\r\n]+)"|“([^”\r\n]+)”|«([^»\r\n]+)»)'
_DETTAGLI = re.compile(
    r"(?:\s+(?:al|per il|per la) cliente\s+(.+?))?"
    r"(?:\s+(?:nel|del|per il) fascicolo\s+(.+?))?"
    r"\s+(?:con\s+)?oggetto\s+" + _TESTO +
    r"(?:\s+(?:con\s+)?(?:testo|messaggio|corpo)\s+" + _TESTO + r")?\s*[.!?]?\s*$",
    re.I,
)
_DETTAGLI_TELEFONO = re.compile(
    r"(?:(?:\s+(?:al|per il|per la) cliente\s+(.+?)))?"
    r"(?:\s+(?:nel|del|per il) fascicolo\s+(.+?))?"
    r"\s+(?:con\s+)?(?:testo|messaggio)\s+" + _TESTO + r"\s*[.!?]?\s*$",
    re.I,
)
_TELEFONO = re.compile(r"\+?[0-9][0-9() .-]{4,24}[0-9]")
_INDIRIZZO = re.compile(r"[^\s,;<>@]+@[^\s,;<>@]+\.[^\s,;<>@]+")


def telefono_del_cliente(cliente) -> str:
    recapiti = cliente.recapiti
    return str(getattr(recapiti, "cellulare", "") or getattr(recapiti, "telefono", "") or "").strip()


def bozza_messaggio_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    invio = _INVIA.match(question)
    inizio = invio or _INIZIO.match(question)
    if not inizio:
        return None

    from flask import g
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli
    from web.services.clienti_visibilita import loader_clienti_visibili

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="bozza_messaggio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.scrivi"):
        return risposta("Il profilo attivo non consente di comporre messaggi.")
    canale_richiesto = inizio[1].casefold()
    via_telefono = canale_richiesto in {"sms", "whatsapp"}
    dettagli = (_DETTAGLI_TELEFONO if via_telefono else _DETTAGLI).fullmatch(question[inizio.end():])
    if not dettagli:
        if via_telefono:
            return risposta("Indica il cliente o il fascicolo e il testo del messaggio tra virgolette.")
        return risposta("Indica il cliente o il fascicolo e l’oggetto tra virgolette. Per esempio «Prepara una PEC al cliente Mario Rossi oggetto “Aggiornamento pratica” testo “La contatterò domani”».")
    nome, pratica, *campi = dettagli.groups()
    oggetto = "" if via_telefono else next((valore.strip() for valore in campi[:3] if valore), "")
    corpo = next((valore.strip() for valore in (campi if via_telefono else campi[3:]) if valore), "")
    if via_telefono and (not corpo or len(corpo) > 3000):
        return risposta("Indica un testo da 1 a 3000 caratteri.")
    if not via_telefono and (not oggetto or len(oggetto) > 250 or len(corpo) > 3000):
        return risposta("Indica un oggetto da 1 a 250 caratteri e un testo di massimo 3000 caratteri.")
    if not (nome or pratica or fascicolo_id):
        return risposta("Indica il cliente destinatario o il fascicolo a cui è collegato.")
    clienti = loader_clienti_visibili(get_clienti)()
    fascicolo = None
    if pratica or (fascicolo_id and not nome):
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        riferimento = (pratica or "").strip(' “„”«»"')
        fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id)
        if len(fascicoli) != 1:
            return risposta("Indica il titolo, il numero interno o l’ID di un solo fascicolo visibile.")
        fascicolo = fascicoli[0]
    if nome:
        candidati = clienti_per_riferimento(list(clienti.tutti(stato=None)), normalize_text(nome))
        if fascicolo:
            candidati = [voce for voce in candidati if voce.id == fascicolo.id_cliente]
        if len(candidati) != 1:
            return risposta("Indica il nominativo completo o il codice fiscale di un solo cliente visibile collegato al fascicolo, se indicato.")
        cliente = candidati[0]
    else:
        cliente = clienti.get(fascicolo.id_cliente) if fascicolo and fascicolo.id_cliente else None
        if not cliente:
            return risposta("Il fascicolo non ha un cliente visibile collegato da usare come destinatario.")

    if via_telefono:
        canale = "SMS" if canale_richiesto == "sms" else "WhatsApp"
        telefono = telefono_del_cliente(cliente)
        cifre = re.sub(r"\D", "", telefono)
        if not _TELEFONO.fullmatch(telefono) or not 6 <= len(cifre) <= 15:
            return risposta(f"Nell’anagrafica di {cliente.nome_completo} manca un numero valido per {canale}.")
        if invio:
            from .http_invia_messaggio_telefono import prepara_invio_telefono

            return prepara_invio_telefono(question, canale, cliente, telefono, corpo, fascicolo)
        parametri = urlencode({"canale": canale.upper(), "id_cliente": cliente.id})
        frammento = urlencode({"id_cliente": cliente.id, "canale": canale.upper(), "telefono": telefono, "testo": corpo})
        azioni = [{"label": f"Apri il compositore {canale}", "href": f"/messaggi/nuovo?{parametri}#lex-bozza?{frammento}"}]
        if fascicolo:
            azioni.append({"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}"})
        return risposta(f"Bozza {canale} per {cliente.nome_completo}. Puoi rivederla nel compositore.", [
            {"type": "actions", "title": "Bozza del messaggio", "items": azioni},
        ])

    pec = inizio[1].casefold() == "pec"
    canale = "PEC" if pec else "email ordinaria"
    recapito = str(getattr(cliente.recapiti, "pec" if pec else "email", "") or "").strip()
    if not _INDIRIZZO.fullmatch(recapito):
        return risposta(f"Nell’anagrafica di {cliente.nome_completo} manca un indirizzo valido per {canale}.")
    frammento = urlencode({"a": recapito, "oggetto": oggetto, "corpo": corpo, "id_cliente": cliente.id})
    percorso = "/email/scrivi" if pec else "/email-ordinaria/scrivi"
    if invio:
        from .http_invia_messaggio_telefono import prepara_invio_email

        return prepara_invio_email(question, canale, cliente, recapito, oggetto, corpo, fascicolo)
    azioni = [{"label": f"Apri il compositore {canale}", "href": f"{percorso}#lex-bozza?{frammento}"}]
    if fascicolo:
        azioni.append({"label": "Apri il fascicolo", "href": f"/fascicoli/{quote(str(fascicolo.id), safe='')}"})
    return risposta(f"Ho preparato la bozza per {cliente.nome_completo} con l’indirizzo {canale} registrato. Apri il compositore per rivederla.", [
        {"type": "actions", "title": "Bozza del messaggio", "items": azioni},
    ])
