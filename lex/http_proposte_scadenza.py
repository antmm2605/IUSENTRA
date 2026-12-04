"""Consultazione e apertura della coda di proposte dello Scadenziario."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlencode

from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|quali sono)\s+(?:le\s+)?proposte di scadenza"
    r"(?:\s+(in attesa|decorse|da confermare))?"
    r"(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?"
    r"(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$", re.I,
)
_AZIONE = re.compile(
    r"\s*(esamina|conferma|scarta|chiudi)\s+(?:la\s+)?proposta di scadenza\s+(.+?)"
    r"(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s*[.!?]?\s*$", re.I,
)
_PER_PAGINA = 8
_TERMINE_DECORSO = "Il termine proposto è già decorso. Puoi riesaminarlo con «Esamina la proposta di scadenza»."


def proposte_scadenza_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    lista = _LISTA.fullmatch(question)
    azione = _AZIONE.fullmatch(question)
    if not (lista or azione):
        return None

    from flask import g
    from pct.template_atti_lex_service import normalize_text
    from web.blueprints.api_v1_react import _tenant_cfg_value, _tenant_runtime_label
    from web.helpers import get_fascicoli, get_scadenziario
    from web.services.react_scadenziario_bridge import build_react_scadenziario_payload
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="proposte_scadenza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("scadenziario.leggi"):
        return risposta("Il profilo attivo non consente di consultare lo Scadenziario.")
    verbo, titolo, riferimento = azione.groups() if azione else ("", "", lista[2])
    if verbo.casefold() in {"conferma", "scarta", "chiudi"} and not utente.ha_permesso("scadenziario.scrivi"):
        return risposta("Il profilo attivo non consente di aggiornare le proposte di scadenza.")

    gestore_fascicoli = get_fascicoli()
    pratica_id = ""
    if riferimento or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(
            gestore_fascicoli, (riferimento or "").strip(' “„”«»"'), fascicolo_id,
        )
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica_id = candidati[0].id

    db_pec = Path(_tenant_cfg_value("EMAIL_CASELLA_DB", "./email/casella.json")).parent / "pec_audit.sqlite"
    dati = build_react_scadenziario_payload(
        gestione_scadenziario=get_scadenziario(), gestione_fascicoli=gestore_fascicoli,
        query_args={"calcolatore": "0"}, pec_audit_db=str(db_pec), tenant_id=_tenant_runtime_label(),
        proposta_visibile=lambda item: (not pratica_id or item.id_fascicolo == pratica_id)
        and proposta_scadenza_visibile(item),
    )
    aperte = [(riga, "proposte") for riga in dati["draftProposals"]]
    decorse = [(riga, "proposte-decorse") for riga in dati["expiredProposals"]["items"]]
    filtro = (lista[1] or "").casefold() if lista else ""
    voci = decorse if filtro == "decorse" else aperte if filtro else [*aperte, *decorse]
    if azione:
        titolo = titolo.strip(' “„”«»"')
        if titolo.casefold().startswith("id "):
            voci = [(riga, gruppo) for riga, gruppo in voci if riga["id"] == titolo[3:].strip()]
        else:
            chiave = normalize_text(titolo)
            voci = [(riga, gruppo) for riga, gruppo in voci if chiave and normalize_text(riga["title"]) == chiave]
        if len(voci) > 1:
            return risposta("Più proposte corrispondono. Indica l’ID o il fascicolo con l’ufficio giudiziario.")

    if not voci:
        return risposta("Non risultano proposte visibili con questo riferimento.")
    if azione and verbo.casefold() == "conferma" and voci[0][1] == "proposte-decorse":
        return risposta(_TERMINE_DECORSO)
    if azione and verbo.casefold() in {"conferma", "scarta"}:
        return decidi_proposta_scadenza_http_payload(question, scelta=(verbo.casefold(), voci[0][0]["id"]))

    pagina = int(lista[3] or 1) if lista else 1
    pagine = (len(voci) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Le proposte sono disponibili in {pagine} pagine.")
    offset = (pagina - 1) * _PER_PAGINA
    blocchi = []
    collegamenti = []
    for riga, gruppo in voci[offset:offset + _PER_PAGINA]:
        campi = [{"label": label, "value": riga[key]} for key, label in (
            ("dateLabel", "Data proposta"), ("statusLabel", "Stato"),
            ("fascicoloLabel", "Fascicolo"), ("officeLabel", "Ufficio giudiziario"),
            ("sourceOriginLabel", "Provenienza"), ("sourceDocumentName", "Documento"),
            ("sourceSnippet", "Estratto"), ("verificationNote", "Verifica"),
        ) if riga.get(key)]
        blocchi.append({"type": "client_card", "title": riga["title"], "fields": campi})
        parametri = urlencode({"proposta_id": riga["id"]})
        collegamenti.append({"label": f"Esamina · {riga['title']}", "href": f"/scadenziario?{parametri}#{gruppo}"})
    blocchi.append({"type": "actions", "title": "Coda proposte", "items": collegamenti})
    testo = "Apri la proposta e verifica la fonte nel pannello dello Scadenziario." if azione else (
        f"Proposte visibili {len(voci)}. Pagina {pagina} di {pagine}."
    )
    if pagina < pagine:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, blocchi)


_MODIFICA_ID = re.compile(
    r'(conferma|scarta) (?:la )?proposta di scadenza id ([a-z0-9_-]+)(?: motivo "([^"]{1,500})")?', re.I,
)
_CONFERMA_MODIFICA = re.compile(r"conferma decisione proposta scadenza ([a-f0-9]{24})", re.I)


def decidi_proposta_scadenza_http_payload(question: str, *, scelta: tuple[str, str] | None = None) -> dict | None:
    testo = question.strip().rstrip(".?!")
    modifica = _MODIFICA_ID.fullmatch(testo)
    conferma = _CONFERMA_MODIFICA.fullmatch(testo)
    if not (modifica or conferma or scelta):
        return None

    import json
    import secrets
    import time
    from hashlib import sha256

    from flask import current_app, g
    from pct.agenda_lavorazione import e_bozza
    from pct.proposte_decorse import AZIONABILE, classifica
    from web.helpers import get_fascicoli, get_scadenziario
    from web.services.registro_letture_runtime import tenant_corrente
    from web.services.scadenza_proposta_accesso import proposta_scadenza_visibile
    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
    from .http_depositi_portale import _scheda

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="decisione_proposta_scadenza")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Scadenziario IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not all(utente.ha_permesso(p) for p in ("scadenziario.leggi", "scadenziario.scrivi")):
        return risposta("Il profilo attivo non consente di aggiornare le proposte di scadenza.")
    ambito = "decisione_proposta_scadenza"
    if conferma:
        percorso = percorso_conferma(ambito, conferma[1].lower())
        try:
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if (proposta["utente"] != str(utente.id) or proposta["studio"] != tenant_corrente()
                    or time.time() - proposta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        azione, identificativo, motivo = proposta["azione"], proposta["id"], proposta["motivo"]
    elif scelta:
        azione, identificativo = scelta
        motivo = ""
    else:
        azione, identificativo, motivo = modifica[1].casefold(), modifica[2], (modifica[3] or "").strip()
    scadenza = get_scadenziario().get(identificativo)
    if not scadenza or not e_bozza(scadenza) or not proposta_scadenza_visibile(scadenza, get_fascicoli):
        return risposta("Nessuna proposta in bozza consultabile con questo riferimento.")
    if azione == "conferma" and classifica(scadenza) != AZIONABILE:
        return risposta(_TERMINE_DECORSO)
    revisione = sha256(json.dumps(scadenza.to_dict(), sort_keys=True).encode()).hexdigest()
    if conferma:
        if proposta["revisione"] != revisione:
            return risposta("La proposta è cambiata. Riesaminala prima di confermare.")
        if azione == "scarta":
            vista = current_app.view_functions["scarta_proposta_scadenza"]
            risultato = vista(scadenza.id, motivo_lex=motivo)
        else:
            vista = current_app.view_functions["conferma_proposta_scadenza"]
            risultato = vista(scadenza.id)
        esito = current_app.make_response(risultato).get_json(silent=True) or {}
        return risposta(esito.get("message") or "Decisione sulla proposta non completata.")

    nonce = secrets.token_hex(12)
    crea_conferma(ambito, nonce, {
        "creato": time.time(), "utente": str(utente.id), "studio": tenant_corrente(),
        "id": scadenza.id, "azione": azione, "motivo": motivo, "revisione": revisione,
    })
    scheda = _scheda(scadenza.titolo, [
        ("ID proposta", scadenza.id), ("Data proposta", scadenza.data_scadenza),
        ("Decisione", "Scarto" if azione == "scarta" else "Conferma"), ("Motivo", motivo),
    ])
    scheda["actions"] = [{
        "label": "Conferma la decisione", "kind": "mutation", "requires_confirmation": True,
        "prompt": f"Conferma decisione proposta scadenza {nonce}",
    }]
    return risposta("Verifica la proposta prima di registrare la decisione.", [scheda])
