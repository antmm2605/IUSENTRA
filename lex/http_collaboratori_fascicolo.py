"""Lettura e gestione confermata dei collaboratori di fascicoli e cartelle cliente."""
from __future__ import annotations

import json
import re
import secrets
import time

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .fascicolo_accesso import fascicolo_accessibile
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "collaboratori_fascicolo"
_ID = r"([a-z0-9_-]{1,100})"
_OBIETTIVI = {
    "fascicolo": ("api_collaboratori_fascicolo", "api_condividi_fascicolo", "api_revoca_collaboratore_fascicolo"),
    "cartella cliente": ("api_condivisioni_cliente", "api_aggiungi_collaboratore", "api_revoca_collaboratore"),
}
_RISORSA = r"(fascicolo|cartella cliente) id " + _ID
_LEGGI = re.compile(
    r"(?:mostra(?:mi)?|leggi|elenca) (?:i )?collaboratori( disponibili)? (?:del|della|per il|per la) "
    + _RISORSA + r"[.!?]?", re.I,
)
_CONDIVIDI = re.compile(
    r"condividi (?:(?:il|la) )?" + _RISORSA + r" con (?:il )?collaboratore id " + _ID
    + r" con ruolo ([a-z_]{1,40})(?: fino al ([0-9]{4}-[0-9]{2}-[0-9]{2}))?[.!?]?", re.I,
)
_REVOCA = re.compile(
    r"revoca (?:l[’'])?accesso (?:al|alla) " + _RISORSA + r" al collaboratore id " + _ID + r"[.!?]?", re.I,
)
_CONFERMA = re.compile(r"conferma gestione collaboratore ([a-f0-9]{24})[.!?]?", re.I)


def collaboratori_fascicolo_http_payload(
    question: str, *, domanda_originale: str = "", link_pannello: str = "",
) -> dict | None:
    lettura = _LEGGI.fullmatch(question.strip())
    condivisione = _CONDIVIDI.fullmatch(question.strip())
    revoca = _REVOCA.fullmatch(question.strip())
    conferma = _CONFERMA.fullmatch(question.strip())
    if not (lettura or condivisione or revoca or conferma):
        return None

    from datetime import date, datetime
    from flask import current_app, g, session
    from pct.sync import FileLock
    from web.bootstrap.collaboratori_fascicolo_api import ROME_TZ
    from web.services.clienti_visibilita import cliente_visibile

    def risposta(testo, schede=(), azioni=()):
        payload = direct_answer_payload(domanda_originale or question, testo, query_type=_AMBITO)
        blocchi = list(schede)
        if azioni:
            blocchi.append({"type": "actions", "items": list(azioni)})
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Collaboratori IUSENTRA", "renderer_blocks": blocchi}
        return payload

    def nativo(endpoint, fid, *args, **kwargs):
        return current_app.make_response(current_app.view_functions[endpoint](fid, *args, **kwargs))

    utente = g.get("utente_corrente")
    if utente is None:
        return risposta("Accedi allo studio per gestire i collaboratori.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return risposta("La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return risposta("La conferma non è valida per la sessione attiva.")
            tipo = dati.get("tipo", "fascicolo")
            fid = dati["fascicolo"]
        elif lettura:
            tipo, fid = lettura[2].casefold(), lettura[3]
        else:
            operazione = condivisione or revoca
            tipo, fid = operazione[1].casefold(), operazione[2]
        cartella = tipo == "cartella cliente"
        endpoint_leggi, endpoint_condividi, endpoint_revoca = _OBIETTIVI[tipo]
        if not (cliente_visibile(fid) if cartella else fascicolo_accessibile(fid)):
            return risposta(f"Risorsa {tipo} non accessibile nello studio attivo.")
        risposta_ui = nativo(endpoint_leggi, fid)
        if risposta_ui.status_code != 200:
            return risposta("I collaboratori non sono accessibili al profilo attivo.")
        corrente = risposta_ui.get_json()
        titolo = corrente["client"]["name"] if cartella else corrente["matter"]["title"]
        link = (
            {"label": "Apri collaboratori della cartella", "href": f"/clienti/{fid}/collaboratori"}
            if cartella else {"label": "Apri fascicolo", "href": f"/fascicoli/{fid}"}
        )
        accessi = {riga["idUser"]: riga for riga in corrente["collaborators"]}
        disponibili = {riga["id"]: riga for riga in corrente["availableUsers"]}
        puo_gestire = corrente["permissions"]["canManage"]
        if lettura:
            if lettura[1]:
                if not puo_gestire:
                    return risposta("Il profilo attivo non consente di consultare i collaboratori disponibili.")
                schede = [_scheda(riga["name"], [("ID collaboratore", ident), ("Username", riga.get("username"))])
                          for ident, riga in disponibili.items()]
                return risposta(f"{titolo}. Collaboratori disponibili: {len(schede)}.", schede, [link])
            schede = [_scheda(riga["name"], [
                ("ID collaboratore", ident), ("Ruolo", riga["roleLabel"]), ("Scadenza", riga["deadlineLabel"]),
            ]) for ident, riga in accessi.items()]
            return risposta(f"{titolo}. Collaboratori: {len(schede)}.", schede, [link])

        if not puo_gestire:
            return risposta("Il profilo attivo non consente di gestire questi collaboratori.")
        ident = dati["collaboratore"] if conferma else (condivisione or revoca)[3]
        rimuovi = dati["revoca"] if conferma else bool(revoca)
        voce = accessi.get(ident) if rimuovi else disponibili.get(ident)
        if not voce:
            return risposta("L’accesso da revocare o il collaboratore da aggiungere non è disponibile.")
        if conferma:
            with FileLock(str(percorso.with_name(f"{tipo.replace(' ', '-')}-{fid}"))):
                if not percorso.exists():
                    return risposta("La conferma non è più disponibile.")
                lettura_corrente = nativo(endpoint_leggi, fid)
                if lettura_corrente.status_code != 200:
                    return risposta("I collaboratori non sono più accessibili al profilo attivo.")
                aggiornato = lettura_corrente.get_json()
                titolo_corrente = aggiornato["client"]["name"] if cartella else aggiornato["matter"]["title"]
                chiave_elenco, chiave_id = ("collaborators", "idUser") if rimuovi else ("availableUsers", "id")
                voce_corrente = next((riga for riga in aggiornato[chiave_elenco] if riga[chiave_id] == ident), None)
                if not aggiornato["permissions"]["canManage"] or voce_corrente != dati["voce"] or titolo_corrente != dati["titolo"]:
                    return risposta("La risorsa o il collaboratore è cambiato. Riapri la proposta.")
                if rimuovi:
                    esito = nativo(endpoint_revoca, fid, ident)
                else:
                    esito = nativo(endpoint_condividi, fid, dati_operazione=dati["parametri"])
                risultato = esito.get_json() or {}
                if esito.status_code >= 300:
                    return risposta(risultato.get("errore") or "Il gestionale ha rifiutato l’operazione.")
                percorso.unlink(missing_ok=True)
            return risposta(risultato["messaggio"], azioni=[link])

        ruoli = {riga["value"]: riga["label"] for riga in corrente["roleOptions"]}
        ruolo = voce["role"] if revoca else condivisione[4].upper()
        scadenza = voce["deadline"] if revoca else condivisione[5] or ""
        if ruolo not in ruoli:
            return risposta("Ruolo non valido. Usa " + ", ".join(ruoli) + ".")
        if condivisione and scadenza:
            try:
                if date.fromisoformat(scadenza) < datetime.now(ROME_TZ).date():
                    return risposta("La scadenza non può essere nel passato.")
            except ValueError:
                return risposta("La scadenza non è valida.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO, nonce, {
            "contesto": contesto, "creato": time.time(), "fascicolo": fid, "tipo": tipo, "titolo": titolo,
            "collaboratore": ident, "voce": voce, "revoca": rimuovi,
            "parametri": {"id_utente": ident, "ruolo": ruolo, "data_scadenza": scadenza},
        })
        azione = "revoca" if rimuovi else "condivisione"
        messaggio = f"Verifica i dati prima di confermare la {azione}."
        if cartella:
            messaggio += " Se il collaboratore ha un indirizzo email, IUSENTRA gli invia una notifica."
        azioni = [{
            "label": f"Conferma {azione}", "prompt": f"Conferma gestione collaboratore {nonce}",
            "kind": "mutation", "requires_confirmation": True,
        }]
        if link_pannello:
            azioni.append({"label": "Verifica nel pannello", "href": link_pannello})
        return risposta(messaggio, [
            _scheda(titolo, [
                ("ID cartella cliente" if cartella else "ID fascicolo", fid), ("Collaboratore", voce["name"]), ("ID collaboratore", ident),
                ("Ruolo", ruoli[ruolo]), ("Scadenza", scadenza or "Nessuna"),
            ]),
        ], azioni)
    except Exception:
        current_app.logger.exception("Operazione Lex sui collaboratori del fascicolo non riuscita")
        return risposta("Operazione interrotta. Verifica gli accessi al fascicolo prima di riprovare.")
