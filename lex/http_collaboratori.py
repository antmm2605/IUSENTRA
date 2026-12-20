"""Consultazione degli accessi condivisi di clienti e fascicoli."""
from __future__ import annotations

import re
from urllib.parse import quote, urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|quali sono)\s+(?:(?:i|gli|le)\s+)?"
    r"(?:collaboratori|accessi condivisi|condivisioni)\s+"
    r"(?:del (cliente|fascicolo)|della (cartella cliente|pratica))"
    r"(?:\s+(?!pagina\s+[1-9]\d{0,4}\s*[.!?]?\s*$)(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_CONDIVISIONE = re.compile(
    r"\s*condividi\s+(?:(?:il|la)\s+)?(cliente|cartella cliente|fascicolo|pratica)\s+(.+?)"
    r"\s+con\s+(.+?)\s+(?:con ruolo|come|in)\s+(lettura|scrittura|gestore)"
    r"(?:\s+fino al\s+(\d{4}-\d{2}-\d{2}))?\s*[.!?]?\s*$",
    re.I,
)
_REVOCA = re.compile(
    r"\s*revoca\s+(?:l['’])?accesso\s+di\s+(.+?)\s+(?:al|alla)\s+"
    r"(cliente|cartella cliente|fascicolo|pratica)\s+(.+?)\s*[.!?]?\s*$", re.I,
)
_PER_PAGINA = 8


def collaboratori_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    condivisione = _CONDIVISIONE.fullmatch(question)
    revoca = _REVOCA.fullmatch(question)
    if not (match or condivisione or revoca):
        return None

    from flask import current_app, g
    from pct.condivisione import RuoloCondivisione
    from pct.template_atti_lex_service import clienti_per_riferimento, normalize_text
    from web.helpers import get_clienti, get_fascicoli, get_utenti
    from web.services.clienti_visibilita import cliente_visibile, loader_clienti_visibili
    from web.services.react_condivisioni_bridge import build_client_collaborators_payload, build_matter_collaborators_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="collaboratori")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Condivisioni IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Acceda allo studio per consultare le condivisioni.")
    persona = ruolo = scadenza = ""
    if condivisione:
        categoria, riferimento, persona, ruolo, scadenza = condivisione.groups()
        pagina_raw = None
    elif revoca:
        persona, categoria, riferimento = revoca.groups()
        pagina_raw = None
    else:
        maschile, femminile, riferimento, pagina_raw = match.groups()
        categoria = maschile or femminile
    riferimento = (riferimento or "").strip(' “„”«»"')
    per_fascicolo = categoria.casefold() in {"fascicolo", "pratica"}
    if not riferimento and not (per_fascicolo and fascicolo_id):
        return risposta("Indichi il cliente o il fascicolo di cui vuole consultare le condivisioni.")
    runtime = current_app.extensions.get("core_runtime") or {}
    carica_condivisioni = runtime.get("get_condivisioni")
    if not callable(carica_condivisioni):
        return risposta("Il registro delle condivisioni non è disponibile.")
    try:
        condivisioni = carica_condivisioni()
        if per_fascicolo:
            def accessibile(fascicolo):
                if condivisioni.ha_accesso_fascicolo(utente.id, fascicolo.id, RuoloCondivisione.GESTORE):
                    return True
                return utente.ha_permesso("fascicoli.scrivi") and (
                    not fascicolo.id_cliente or cliente_visibile(fascicolo.id_cliente)
                )
            fascicoli = fascicoli_per_riferimento(get_fascicoli(), riferimento, fascicolo_id, visibilita=accessibile)
            if len(fascicoli) != 1:
                return risposta("Indichi un solo fascicolo di cui può gestire i collaboratori.")
            fascicolo = fascicoli[0]
            dati = build_matter_collaborators_payload(
                fascicolo=fascicolo, get_condivisioni=lambda: condivisioni, get_utenti=get_utenti, current_user=utente,
            )
            titolo = dati["matter"]["title"]
            href = f"/fascicoli/{quote(str(fascicolo.id), safe='')}#collaboratori-fascicolo"
        else:
            clienti = loader_clienti_visibili(get_clienti)().tutti(stato=None)
            candidati = clienti_per_riferimento(list(clienti), normalize_text(riferimento))
            if len(candidati) != 1:
                return risposta("Indica il nome completo o il codice fiscale di un solo cliente visibile.")
            cliente = candidati[0]
            dati = build_client_collaborators_payload(
                cliente=cliente, get_condivisioni=lambda: condivisioni, get_utenti=get_utenti, current_user=utente,
            )
            titolo = dati["client"]["name"]
            href = f"/clienti/{quote(str(cliente.id), safe='')}/collaboratori"
    except Exception:
        current_app.logger.exception("Lettura dei collaboratori tramite Lex non riuscita")
        return risposta("Le condivisioni richieste non sono disponibili in questa richiesta.")

    if condivisione or revoca:
        if not dati["permissions"]["canManage"]:
            return risposta("Il profilo attivo non consente di gestire questi collaboratori.")
        candidati = dati["availableUsers"] if condivisione else dati["collaborators"]
        identita = normalize_text(persona)
        persone = [voce for voce in candidati
                   if identita and identita in {normalize_text(voce["username"]), normalize_text(voce["name"])}]
        if len(persone) != 1:
            return risposta("Indica lo username di un solo collaboratore disponibile per questa operazione.")
        destinatario = persone[0]
        ambito_id = dati["matter" if per_fascicolo else "client"]["id"]
        params = {"lex_collaboratore": destinatario.get("id") or destinatario["idUser"], "lex_ambito": ambito_id}
        if condivisione:
            params.update(lex_accesso=ruolo.upper(), lex_scadenza=scadenza or "")
        else:
            params.update(lex_revoca=destinatario["sharedAt"])
        percorso, separatore, sezione = href.partition("#")
        link = f"{percorso}?{urlencode(params)}{separatore}{sezione}"
        from .http_collaboratori_fascicolo import collaboratori_fascicolo_http_payload

        tipo = "fascicolo" if per_fascicolo else "cartella cliente"
        ident = params["lex_collaboratore"]
        if condivisione:
            comando = f"Condividi {tipo} ID {ambito_id} con il collaboratore ID {ident} con ruolo {ruolo}"
            if scadenza:
                comando += f" fino al {scadenza}"
        else:
            preposizione = "al" if per_fascicolo else "alla"
            comando = f"Revoca l’accesso {preposizione} {tipo} ID {ambito_id} al collaboratore ID {ident}"
        proposta = collaboratori_fascicolo_http_payload(comando, domanda_originale=question, link_pannello=link)
        if proposta is not None:
            return proposta
        return risposta("Verifica l’accesso dal pannello Collaboratori.", [{
            "type": "actions", "title": "Collaboratori", "items": [{"label": "Verifica nel pannello", "href": link}],
        }])

    fonte = {"type": "actions", "title": "Fonte", "items": [{"label": "Apri Collaboratori", "href": href}]}
    collaboratori = dati["collaborators"]
    if not collaboratori:
        return risposta(f"Non risultano collaboratori registrati per «{titolo}».", [fonte])
    pagina = int(pagina_raw or 1)
    totale = (len(collaboratori) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > totale:
        return risposta(f"I collaboratori sono disponibili in {totale} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    for voce in collaboratori[primo:primo + _PER_PAGINA]:
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("username", "Username"), ("roleLabel", "Accesso"), ("sharedBy", "Condiviso da"),
            ("sharedAtLabel", "Condiviso il"), ("deadlineLabel", "Scadenza"), ("notes", "Note"),
        ) if voce.get(key)]
        if voce["expired"]:
            campi.append({"label": "Stato", "value": "Scaduto"})
        elif voce["expiring"]:
            campi.append({"label": "Stato", "value": "In scadenza"})
        blocchi.append({"type": "client_card", "title": voce["name"], "fields": campi})
    testo = f"Collaboratori registrati {len(collaboratori)} per «{titolo}». Pagina {pagina} di {totale}."
    ambito = f"del fascicolo ID {fascicolo.id}" if per_fascicolo else f"della cartella cliente ID {cliente.id}"
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= totale:
            fonte["items"].append({
                "label": etichetta, "prompt": f"Mostra i collaboratori {ambito} pagina {numero}",
            })
    return risposta(testo, [*blocchi, fonte])
