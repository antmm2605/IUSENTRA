"""Lettura del riepilogo Cartelle condivise nel perimetro del profilo attivo."""
from __future__ import annotations

import re

from .formatting.ui_payloads import direct_answer_payload

_RICHIESTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|consulta|leggi|quali sono)\s+"
    r"(?:(?:le|i|gli|il)\s+)?"
    r"(riepilogo (?:delle )?cartelle condivise|cartelle condivise|cartelle gestite|cartelle ricevute|"
    r"fascicoli condivisi|fascicoli ricevuti|accessi condivisi|accessi scaduti|accessi in scadenza|link temporanei attivi)"
    r"(?:\s+(?:per|cercando)\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$",
    re.I,
)
_PER_PAGINA = 8


def cartelle_condivise_http_payload(question: str) -> dict | None:
    match = _RICHIESTA.fullmatch(question)
    if not match:
        return None

    from flask import current_app, g
    from pct.template_atti_lex_service import normalize_text
    from web.bootstrap.collaboratori_fascicolo_api import puo_gestire_collaboratori_fascicolo
    from web.helpers import get_clienti, get_fascicoli
    from web.services.react_condivisioni_bridge import build_react_condivisioni_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="cartelle_condivise")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Cartelle condivise IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare le condivisioni.")
    carica = (current_app.extensions.get("core_runtime") or {}).get("get_condivisioni")
    if not callable(carica):
        return risposta("Il registro delle condivisioni dello studio non è disponibile.")
    try:
        dati = build_react_condivisioni_payload(
            get_condivisioni=carica, get_clienti=get_clienti, get_fascicoli=get_fascicoli, current_user=utente,
        )
    except Exception:
        current_app.logger.exception("Lettura della pagina Cartelle condivise tramite Lex non riuscita")
        return risposta("Il registro delle condivisioni dello studio non è disponibile.")

    vista, filtro, pagina_raw = match.groups()
    vista = vista.casefold()
    filtro = normalize_text(filtro or "")
    stats = dati["stats"]
    fonte = {"type": "actions", "title": "Fonte", "items": [
        {"label": "Apri Cartelle condivise", "href": "/cartelle-condivise"},
    ]}
    if vista.startswith("riepilogo"):
        campi = [{"label": label, "value": str(stats[key])} for key, label in (
            ("sharedFolders", "Cartelle condivise"), ("sharedMatters", "Fascicoli condivisi"),
            ("totalAccesses", "Accessi totali"), ("expiredAccesses", "Scaduti"),
            ("expiring7Days", "In scadenza entro 7 giorni"), ("activeTemporaryLinks", "Link temporanei attivi"),
        )]
        for opzione in dati["roleOptions"]:
            campi.append({"label": opzione["label"], "value": str(stats["perRole"].get(opzione["value"], 0))})
        return risposta("Riepilogo delle condivisioni visibili al profilo attivo.", [
            {"type": "client_card", "title": "Condivisioni", "fields": campi}, fonte,
        ])

    gestore = dati["mode"] == "gestore"
    ricevute = vista in {"cartelle ricevute", "fascicoli ricevuti"} or not gestore
    if vista in {"cartelle gestite", "link temporanei attivi"} and not gestore:
        return risposta("Al profilo attivo sono disponibili le condivisioni ricevute.", [fonte])

    cartelle = dati["receivedFolders" if ricevute else "managedFolders"]
    fascicoli = dati["receivedMatters" if ricevute or not utente.ha_permesso("fascicoli.leggi") else "managedMatters"]
    voci = []
    if not vista.startswith("fascicoli"):
        for cartella in cartelle:
            if vista == "link temporanei attivi":
                voci.extend((cartella["client"]["name"], "Link temporaneo", {**link, "idCliente": cartella["client"]["id"]}, cartella["manageHref"])
                            for link in cartella.get("activeLinks", []))
                continue
            accessi = [cartella["access"]] if ricevute else cartella["accesses"]
            voci.extend((cartella["client"]["name"], "Cartella cliente", {**accesso, "idCliente": cartella["client"]["id"]}, cartella["openHref"])
                        for accesso in accessi)
            if vista in {"cartelle condivise", "cartelle gestite"} and not accessi:
                voci.extend((cartella["client"]["name"], "Link temporaneo", {**link, "idCliente": cartella["client"]["id"]}, cartella["manageHref"])
                            for link in cartella.get("activeLinks", []))
    if vista.startswith(("fascicoli", "accessi")):
        for fascicolo in fascicoli:
            accessi = fascicolo.get("accesses") or ([fascicolo["access"]] if fascicolo.get("access") else [])
            voci.extend((
                fascicolo["title"], "Fascicolo",
                {**accesso, "cliente": fascicolo["client"]["name"], "numero": fascicolo["number"], "idFascicolo": fascicolo["id"]},
                fascicolo["href"],
            ) for accesso in accessi)
    if vista == "accessi scaduti":
        voci = [voce for voce in voci if voce[2].get("expired")]
    if vista == "accessi in scadenza":
        voci = [voce for voce in voci if voce[2].get("expiring")]
    if filtro:
        termini = filtro.split()

        def corrisponde(titolo, voce):
            testo = normalize_text(" ".join((
                titolo, voce.get("name", ""), voce.get("username", ""), voce.get("description", ""),
                voce.get("cliente", ""), voce.get("numero", ""), voce.get("roleLabel", ""), voce.get("notes", ""),
                voce.get("idUser", ""), voce.get("sharedBy", ""), ", ".join(voce.get("tags", [])),
            )))
            return all(termine in testo for termine in termini)

        voci = [voce for voce in voci if corrisponde(voce[0], voce[2])]

    if not voci:
        return risposta("Nessuna condivisione visibile corrisponde alla richiesta.", [fonte])
    pagina = int(pagina_raw or 1)
    pagine = (len(voci) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Le condivisioni corrispondenti sono disponibili in {pagine} pagine.", [fonte])
    primo = (pagina - 1) * _PER_PAGINA
    blocchi = []
    azioni = {}
    for titolo, categoria, voce, href in voci[primo:primo + _PER_PAGINA]:
        campi = [{"label": label, "value": voce[key]} for key, label in (
            ("cliente", "Cliente"), ("numero", "Numero fascicolo"),
            ("name", "Collaboratore"), ("username", "Username"), ("roleLabel", "Ruolo"),
            ("sharedBy", "Condiviso da"), ("sharedAtLabel", "Data condivisione"), ("createdBy", "Creato da"), ("deadlineLabel", "Scadenza"),
            ("expiresLabel", "Scadenza"), ("description", "Descrizione"), ("notes", "Note"),
        ) if voce.get(key)]
        if voce.get("tags"):
            campi.append({"label": "Tag", "value": ", ".join(voce["tags"])})
        if voce.get("expired"):
            campi.append({"label": "Stato", "value": "Scaduto"})
        elif voce.get("expiring"):
            campi.append({"label": "Stato", "value": "In scadenza"})
        scheda = {"type": "client_card", "title": titolo, "subtitle": categoria, "fields": campi}
        if categoria == "Link temporaneo":
            campi.append({"label": "Uso", "value": "Monouso" if voce["oneShot"] else "Riutilizzabile"})
            if voce.get("id") and voce.get("idCliente"):
                campi.extend([{"label": "ID link", "value": voce["id"]}, {"label": "ID cartella", "value": voce["idCliente"]}])
                scheda["actions"] = [{
                    "label": "Prepara revoca link",
                    "prompt": f"Revoca il link temporaneo id {voce['id']} della cartella cliente id {voce['idCliente']}",
                }]
        if categoria == "Fascicolo":
            fid = voce["idFascicolo"]
            if puo_gestire_collaboratori_fascicolo(utente, fid, carica):
                scheda["actions"] = [{"label": "Mostra i collaboratori",
                                     "prompt": f"Mostra i collaboratori del fascicolo id {fid}"}]
        elif categoria == "Cartella cliente" and gestore and not ricevute:
            fid = voce["idCliente"]
            scheda["actions"] = [{"label": "Mostra i collaboratori",
                                 "prompt": f"Mostra i collaboratori della cartella cliente id {fid}"}]
        blocchi.append(scheda)
        if href and not voce.get("expired"):
            azioni[href] = {"label": f"Apri · {titolo}", "href": href}
    fonte["items"].extend(azioni.values())
    testo = f"Condivisioni trovate {len(voci)}. Pagina {pagina} di {pagine}."
    richiesta = f"Mostra {vista}"
    if match[2]:
        richiesta += f" per {match[2]}"
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= pagine:
            fonte["items"].append({"label": etichetta, "prompt": f"{richiesta} pagina {numero}"})
    return risposta(testo, [*blocchi, fonte])
