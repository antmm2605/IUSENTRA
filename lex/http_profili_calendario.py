"""Lettura di configurazioni, sincronizzazioni e conflitti del calendario dello studio."""
from __future__ import annotations

import re

from flask import g, url_for

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:mostra(?:mi)?|elenca|leggi|consulta) (?:i |le |gli |lo |la )?'
    r'(?P<tipo>calendari collegati|profili(?: del)? calendario|stato(?: del)? calendario'
    r'|(?:cronologia (?:dei )?)?conflitt[io] (?:del )?calendario|sincronizzazioni (?:del )?calendario|cronologia (?:delle )?sincronizzazioni (?:del )?calendario)'
    r'(?: (?P<nome>"[^"\r\n]+"|“[^”\r\n]+”|«[^»\r\n]+»|id [a-z0-9_-]+))?'
    r'(?: (?:per )?stato (?P<stato>completate|non riuscite|in attesa|in corso|aperti|risolti|ignorati))?'
    r'(?: pagina (?P<pagina>[1-9]\d{0,3}))?', re.I,
)
_PER_PAGINA = 8


def profili_calendario_http_payload(question: str) -> dict | None:
    richiesta = _RICHIESTA.fullmatch(question.strip().rstrip(".?!"))
    if not richiesta:
        return None

    from pct.template_atti_lex_service import normalize_text
    from web.helpers import get_calendar_sync
    from web.services.react_impostazioni_calendar import (
        _engine_payload, _profile, cronologia_conflitti_calendario, cronologia_sincronizzazioni_calendario,
    )

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="profili_calendario")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di consultare le impostazioni del calendario.")

    tipo = richiesta["tipo"].casefold()
    riferimento = (richiesta["nome"] or "").strip(' “„”«»"')
    pagina = int(richiesta["pagina"] or 1)
    fonte = {"type": "actions", "title": "Impostazioni calendario", "items": [
        {"label": "Apri impostazioni calendario", "href": url_for("impostazioni_calendario")},
    ]}

    cronologia = "sincronizzazioni" in tipo
    conflitti = "conflitt" in tipo
    filtro = (richiesta["stato"] or "").casefold()
    if filtro and not (cronologia or conflitti):
        return risposta("Il filtro per esito si applica a conflitti e sincronizzazioni.", [fonte])
    if conflitti:
        stati = {"aperti": "open", "risolti": "resolved", "ignorati": "ignored"}
        if filtro and filtro not in stati:
            return risposta("Per i conflitti indica lo stato aperti, risolti o ignorati.", [fonte])
        if riferimento and not riferimento.lower().startswith("id "):
            return risposta("Per consultare un conflitto specifico indica il suo ID.", [fonte])
        id_conflitto = riferimento[3:].strip().lower() if riferimento else ""
        predefinito = "" if tipo.startswith("cronologia") or id_conflitto else "open"
        storico = cronologia_conflitti_calendario(stato=stati.get(filtro, predefinito), riferimento=id_conflitto)
        etichette_stato = {"open": "Aperto", "resolved": "Risolto", "ignored": "Ignorato"}
        esiti = {"use_local": "Usa IUSENTRA", "use_remote": "Usa calendario esterno",
                 "ignore": "Ignora", "merge_manual": "Verifica manuale"}
        blocchi = [_scheda(conflitto["conflict_label"], [
            ("ID conflitto", conflitto["id"]), ("Fornitore", conflitto["provider_label"]),
            ("Voce in IUSENTRA", conflitto["local_summary"]["title"]),
            ("Data in IUSENTRA", conflitto["local_summary"]["when"]),
            ("Voce sul calendario", conflitto["remote_summary"]["title"]),
            ("Data sul calendario", conflitto["remote_summary"]["when"]),
            ("Stato", etichette_stato.get(conflitto["status"], "Da verificare")),
            ("Decisione registrata", esiti.get(conflitto["resolution"])),
            ("Rilevato il", conflitto["created_at"]), ("Chiuso il", conflitto["resolved_at"]),
        ]) for conflitto in storico]
        titolo = "Conflitti aperti" if stati.get(filtro, predefinito) == "open" else "Cronologia dei conflitti"
    elif cronologia:
        storico, account = cronologia_sincronizzazioni_calendario()
        stato = {"completate": "success", "non riuscite": "failed", "in attesa": "queued", "in corso": "running"}
        if filtro and filtro not in stato:
            return risposta("Per le sincronizzazioni indica lo stato completate, non riuscite, in attesa o in corso.", [fonte])
        if filtro:
            esito = stato[filtro]
            storico = [voce for voce in storico if voce["status"] == esito]
        if riferimento:
            if riferimento.lower().startswith("id "):
                cercato = riferimento[3:].strip().casefold()
                storico = [voce for voce in storico
                           if cercato in {voce["id"].casefold(), voce["account_id"].casefold()}]
            else:
                cercato = normalize_text(riferimento)
                account_trovati = {chiave for chiave, nome in account.items() if normalize_text(nome) == cercato}
                if len(account_trovati) > 1:
                    return risposta("Più account hanno questo nome. Indica l’ID dell’account.", [fonte])
                storico = [voce for voce in storico if voce["account_id"] in account_trovati]
        blocchi = [_scheda(voce["status_label"], [
            ("Account", account.get(voce["account_id"])), ("ID account", voce["account_id"]),
            ("ID sincronizzazione", voce["id"]), ("Aggiornata il", voce["updated_at"]), ("Tentativi", voce["attempts"]),
            ("Errore", "Errore registrato nelle impostazioni" if voce["error"] else ""),
        ]) for voce in storico]
        titolo = "Cronologia delle sincronizzazioni" if tipo.startswith("cronologia") else "Sincronizzazioni recenti"
    else:
        profili = [_profile(profilo) for profilo in get_calendar_sync().list_profiles()]
        collegati = _engine_payload()["connected_calendars"]
        if riferimento:
            per_id = riferimento.lower().startswith("id ")
            cercato = riferimento[3:].strip().casefold() if per_id else normalize_text(riferimento)

            def corrisponde(voce: dict, nome: str) -> bool:
                return voce["id"].casefold() == cercato if per_id else normalize_text(voce[nome]) == cercato

            profili = [voce for voce in profili if corrisponde(voce, "nome")]
            collegati = [voce for voce in collegati if corrisponde(voce, "name")]
            if len(profili) + len(collegati) > 1:
                return risposta("Più calendari hanno questo nome. Consulta l’elenco e indica l’ID del calendario.", [fonte])
            if not (profili or collegati):
                return risposta("Il calendario richiesto non è presente nelle impostazioni dello studio.", [fonte])
        blocchi = [_scheda(voce["nome"], [
            ("Profilo", "Sorgente ICS"), ("ID profilo", voce["id"]), ("Fornitore", voce["provider_label"]),
            ("Attivazione", "Attivo" if voce["enabled"] else "In pausa"),
            ("Esito", voce["status_label"]), ("Ultima sincronizzazione", voce["last_sync_at"]),
            ("Creati", voce["created"]), ("Aggiornati", voce["updated"]),
            ("Saltati", voce["skipped"]), ("Conflitti", voce["conflicts"]),
        ]) for voce in profili]
        blocchi.extend(_scheda(voce["name"], [
            ("Profilo", "Calendario collegato"), ("ID calendario", voce["id"]),
            ("Account", voce["account"]), ("Fornitore", voce["provider_label"]),
            ("Stato", voce["status_label"]), ("Ultima sincronizzazione", voce["last_sync_at"]),
            ("Direzione", voce["direction_label"]), ("Riservatezza", voce["privacy_label"]),
            ("Ruolo", voce["role_label"]),
            ("Errore", "Errore registrato nelle impostazioni" if voce["last_error"] else ""),
        ]) for voce in collegati)
        titolo = "Calendari registrati"

    if not blocchi:
        return risposta(f"{titolo}. Nessuna voce disponibile.", [fonte])
    pagine = (len(blocchi) + _PER_PAGINA - 1) // _PER_PAGINA
    if pagina > pagine:
        return risposta(f"L’elenco è disponibile in {pagine} pagine.", [fonte])
    comando = re.sub(r" pagina [1-9]\d{0,3}$", "", richiesta[0], flags=re.I)
    if pagina > 1:
        fonte["items"].append({"label": "Pagina precedente", "prompt": f"{comando} pagina {pagina - 1}"})
    if pagina < pagine:
        fonte["items"].append({"label": "Pagina successiva", "prompt": f"{comando} pagina {pagina + 1}"})
    inizio = (pagina - 1) * _PER_PAGINA
    return risposta(f"{titolo}. Pagina {pagina} di {pagine}.", [*blocchi[inizio:inizio + _PER_PAGINA], fonte])
