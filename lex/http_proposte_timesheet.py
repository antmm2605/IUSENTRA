"""Consultazione e decisione sulle proposte del tracking passivo."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicoli_per_riferimento
from .formatting.ui_payloads import direct_answer_payload

_LISTA = re.compile(
    r"\s*(?:elenca(?:mi)?|mostra(?:mi)?|quali sono)\s+(?:le\s+)?proposte (?:del\s+)?timesheet"
    r"(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?(?:\s+pagina ([1-9]\d{0,4}))?\s*[.!?]?\s*$", re.I,
)
_AZIONE = re.compile(
    r"\s*(esamina|conferma|scarta)\s+(?:la\s+)?proposta (?:del\s+)?timesheet\s+(.+?)"
    r"(?:\s+(?:del fascicolo|della pratica)\s+(.+?))?\s*[.!?]?\s*$", re.I,
)
_CONFERMA = re.compile(r"esegui decisione proposta timesheet ([a-f0-9]{24})", re.I)
_PERSONALIZZA = re.compile(
    r'(?:\s+con (\d{1,6}) minuti)?(?:\s+(descrizione|motivo)\s+["«“]([^"»”\n]+)["»”])?$', re.I,
)
_AMBITO = "decisione_proposta_timesheet"
_PER_PAGINA = 8


def proposte_timesheet_http_payload(question: str, fascicolo_id: str = "") -> dict | None:
    lista = _LISTA.fullmatch(question)
    azione = _AZIONE.fullmatch(question)
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (lista or azione or conferma):
        return None

    import json
    import secrets
    import time

    from flask import current_app, g, session
    from werkzeug.exceptions import HTTPException
    from pct.timesheet_sql_writer import TimesheetConflict
    from pct.formatting import format_date_it
    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_fascicoli, get_timesheet
    from web.services.react_timesheet_bridge import tracking_proposals_payload

    def risposta(testo: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, testo, query_type="proposte_timesheet")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Timesheet IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("agenda.leggi"):
        return risposta("Il profilo attivo non consente di consultare le proposte del Timesheet.")
    studio = session.get("tenant_slug")
    if conferma:
        from web.services.timesheet_proposte import definisci_proposta_timesheet

        if not utente.ha_permesso("fatturazione.scrivi"):
            return risposta("Il profilo attivo non consente di definire le proposte del Timesheet.")
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        try:
            scelta = json.loads(percorso.read_text(encoding="utf-8"))
            if (scelta["utente"] != str(utente.id) or scelta["studio"] != studio
                    or time.time() - scelta["creato"] > TTL):
                return risposta("La conferma non è più valida. Riapri la proposta.")
            percorso.unlink()
            esito = definisci_proposta_timesheet(
                scelta["id"], scelta["verbo"], scelta["dati"], get_timesheet(), get_fascicoli,
                audit=(current_app.extensions.get("core_runtime") or {}).get("audit"), attesa=scelta["attesa"],
            )
        except FileNotFoundError:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        except HTTPException:
            return risposta("La proposta non è più accessibile con il profilo attivo.")
        except TimesheetConflict:
            return risposta("La proposta è cambiata. Riaprila prima di confermare.")
        except Exception:
            current_app.logger.exception("Decisione proposta Timesheet tramite Lex non riuscita")
            return risposta("L’operazione non è stata confermata. Controlla Ore lavorate.")
        if scelta["verbo"] == "scarta":
            return risposta("Proposta scartata.")
        query = urlencode({"id_voce": esito["voce_timesheet_id"]})
        return risposta(f"Voce timesheet registrata: {esito['minuti']} minuti.", [
            {"type": "actions", "title": "Ore lavorate", "items": [
                {"label": "Apri la voce registrata", "href": f"/timesheet?{query}#voce-timesheet"},
            ]},
        ])

    verbo, titolo, riferimento = azione.groups() if azione else ("", "", lista[1])
    if verbo.casefold() in {"conferma", "scarta"} and not utente.ha_permesso("fatturazione.scrivi"):
        return risposta("Il profilo attivo non consente di definire le proposte del Timesheet.")

    gestore_fascicoli = get_fascicoli()
    pratica_id = ""
    if riferimento or fascicolo_id:
        if not utente.ha_permesso("fascicoli.leggi"):
            return risposta("Il profilo attivo non consente di consultare il fascicolo.")
        candidati = fascicoli_per_riferimento(gestore_fascicoli, (riferimento or "").strip(' “„”«»"'), fascicolo_id)
        if len(candidati) != 1:
            return risposta("Indica un solo fascicolo visibile, usando il titolo, l’ID o il RG con l’ufficio giudiziario.")
        pratica_id = candidati[0].id

    verbo = verbo.casefold()
    dati = {}
    if verbo in {"conferma", "scarta"}:
        modifica = _PERSONALIZZA.search(titolo)
        if modifica and modifica.group(0):
            minuti, campo, testo = modifica.groups()
            campo = campo.casefold() if campo else ""
            if ((verbo == "conferma" and (campo == "motivo" or minuti == "0"))
                    or (verbo == "scarta" and (minuti or campo == "descrizione"))):
                return risposta("Indica minuti positivi e descrizione per confermare, oppure un motivo per scartare.")
            if minuti:
                dati["minuti"] = int(minuti)
                if dati["minuti"] <= 0:
                    return risposta("Indica una durata superiore a zero.")
            if campo:
                dati[campo] = testo.strip()
            titolo = titolo[:modifica.start()]
    titolo = titolo.strip(' “„”«»"')
    id_proposta = titolo[3:].strip() if titolo.casefold().startswith("id ") else ""
    gestore = get_timesheet()
    if getattr(gestore, "_studio_db", None) is None:
        return risposta("Il registro SQL delle proposte non è disponibile nello studio attivo.")
    voci = tracking_proposals_payload(
        gestore, {}, gestore_fascicoli, utente, proposta_id=id_proposta, filtro_fascicolo=pratica_id, tutte=True,
    )
    if not voci and id_proposta and id_proposta.upper() != id_proposta:
        voci = tracking_proposals_payload(
            gestore, {}, gestore_fascicoli, utente, proposta_id=id_proposta.upper(), filtro_fascicolo=pratica_id, tutte=True,
        )
    if pratica_id:
        voci = [voce for voce in voci if voce["fascicoloId"] == pratica_id]
    if azione and not id_proposta:
        chiave = normalize_text(titolo)
        voci = [voce for voce in voci if chiave and normalize_text(voce["descrizione"]) == chiave]
    if not voci:
        return risposta("Non risultano proposte visibili in attesa di revisione per questa richiesta.")
    if azione and len(voci) != 1:
        return risposta("Più proposte corrispondono. Indica l’ID o il fascicolo con l’ufficio giudiziario.")

    pagina = int(lista[2] or 1) if lista else 1
    pagine = (len(voci) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"Le proposte sono disponibili in {pagine} pagine.")
    offset = (pagina - 1) * _PER_PAGINA
    blocchi = []
    collegamenti = []
    for voce in voci[offset:offset + _PER_PAGINA]:
        campi = [
            {"label": "Fascicolo", "value": voce["fascicoloLabel"]},
            {"label": "Data", "value": format_date_it(voce["data"])},
            {"label": "Orario", "value": f"{voce['oraInizio']}–{voce['oraFine']}"},
            {"label": "Operatore", "value": voce["username"]},
            {"label": "Minuti stimati", "value": str(voce["minuti"])},
            {"label": "ID proposta", "value": voce["id"]},
        ]
        blocchi.append({"type": "client_card", "title": voce["descrizione"], "fields": campi})
        parametri = urlencode({"id_proposta": voce["id"]})
        collegamenti.append({"label": f"Esamina · {voce['id']}", "href": f"/timesheet?{parametri}#proposta-timesheet"})
    if verbo in {"conferma", "scarta"}:
        voce = voci[0]
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "utente": str(utente.id), "studio": studio, "creato": time.time(),
            "id": voce["id"], "verbo": verbo, "dati": dati,
            "attesa": {
                "fascicolo_id": voce["fascicoloId"], "minuti": voce["minuti"],
                "descrizione": voce["descrizione"],
            },
        })
        if dati:
            etichette = {"minuti": "Minuti confermati", "descrizione": "Descrizione confermata", "motivo": "Motivo dello scarto"}
            blocchi[0]["fields"].extend({"label": etichette[campo], "value": str(valore)} for campo, valore in dati.items())
        collegamenti.insert(0, {
            "label": "Registra la voce proposta" if verbo == "conferma" else "Conferma lo scarto",
            "kind": "mutation", "requires_confirmation": True, "prompt": f"Esegui decisione proposta timesheet {nonce}",
        })
    blocchi.append({"type": "actions", "title": "Proposte", "items": collegamenti})
    testo = "Apri la proposta in Ore lavorate per verificarla." if azione else (
        f"Proposte Timesheet visibili {len(voci)}. Pagina {pagina} di {pagine}."
    )
    if verbo in {"conferma", "scarta"}:
        testo = "Controlla i dati e conferma la decisione sulla proposta."
    if pagina < pagine:
        testo += f" Per continuare, ripeti la richiesta con «pagina {pagina + 1}»."
    return risposta(testo, blocchi)
