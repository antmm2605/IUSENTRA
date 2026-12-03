"""Apre i controlli nativi per collegare e sottoscrivere calendari."""
from __future__ import annotations

import json
import re
import secrets
import time

from flask import g, url_for

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_RICHIESTA = re.compile(
    r'(?:collega|aggiungi|configura) (?:(?:un |il |una |la |l[’\'])?(?:account |calendario |sorgente )?)'
    r'(?P<tipo>google(?: calendar)?|microsoft(?: 365)?|outlook(?: / microsoft 365)?'
    r'|apple(?: icloud)?|icloud|caldav|webcal|ics|(?:ambiente )?prova locale|calendario di prova)'
    r'(?: (?:al|nello) studio)?', re.I,
)
_WEBCAL = re.compile(
    r'(?:collega|aggiungi) (?:il )?(?:calendario )?(?:webcal|ics) "(?P<nome>[^"\r\n]{1,120})"'
    r' con (?:link|url) (?P<url>(?:https?://|webcal://)[^\s"<>]{1,1800})', re.I,
)
_CONFERMA_WEBCAL = re.compile(r"conferma collegamento webcal ([a-f0-9]{24})", re.I)
_AMBITO_WEBCAL = "collega_calendario_webcal"
_CONFERMA_DEMO = re.compile(r"conferma collegamento calendario di prova ([a-f0-9]{24})", re.I)
_AMBITO_DEMO = "collega_calendario_demo"
_GENERICA = re.compile(
    r"(?:collega|aggiungi|configura) (?:un |il )?calendario(?: (?:remoto|esterno))?", re.I,
)
_LINK = re.compile(
    r"(?:copia|mostra|apri) (?:il |i )?link (?:webcal |ics )?"
    r"(?:(?:di |del |dell[’']|delle )?(?P<feed>agenda e scadenze|agenda|scadenze|calendario completo|calendario)"
    r"(?: (?:in|per) google calendar)?)", re.I,
)
_FEED = {
    "agenda": ("agenda", "Solo agenda"),
    "scadenze": ("scadenze", "Solo scadenze"),
    "agenda e scadenze": ("completo", "Agenda e scadenze"),
    "calendario completo": ("completo", "Agenda e scadenze"),
}
_FORNITORI = {
    "google": ("Google Calendar", "Completa l’autorizzazione con Google dalla pagina di IUSENTRA."),
    "microsoft": ("Outlook / Microsoft 365", "Completa l’autorizzazione con Microsoft dalla pagina di IUSENTRA."),
    "apple": ("Apple iCloud / CalDAV", "Inserisci i dati e la password per app nel modulo iCloud di IUSENTRA."),
    "webcal": ("WebCal / ICS", "Inserisci il link del calendario nel modulo IUSENTRA. La sorgente è in sola lettura."),
    "demo": ("Ambiente prova locale", "Apri il controllo per collegare il calendario dimostrativo di IUSENTRA."),
}


def collega_calendario_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _RICHIESTA.fullmatch(testo)
    link = _LINK.fullmatch(testo)
    webcal = _WEBCAL.fullmatch(question.strip())
    conferma_webcal = _CONFERMA_WEBCAL.fullmatch(testo)
    conferma_demo = _CONFERMA_DEMO.fullmatch(testo)
    if not (richiesta or link or conferma_demo or webcal or conferma_webcal or _GENERICA.fullmatch(testo)):
        return None

    def risposta(messaggio: str, scheda: dict | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="collega_calendario")
        if scheda is not None:
            payload["lex_unified_chat"] = {"engine": "Calendari IUSENTRA", "renderer_blocks": [scheda]}
        return payload

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("admin.configura"):
        return risposta("Il profilo attivo non consente di gestire le sottoscrizioni calendario dello studio.")
    base = url_for("impostazioni_calendario")
    if webcal or conferma_webcal:
        return _collega_webcal(utente, webcal, conferma_webcal, risposta)

    if conferma_demo:
        return _collega_demo(utente, conferma_demo[1].lower(), risposta)

    if link:
        feed = link["feed"].casefold()
        scelte = list(dict.fromkeys(_FEED.values())) if feed == "calendario" else [_FEED[feed]]
        istruzioni = "Apri il controllo di IUSENTRA per usare il link di sottoscrizione."
        if testo.casefold().endswith("google calendar"):
            scelte.append(("google", "Apri in Google Calendar"))
            istruzioni = "Copia il link del feed desiderato, poi incollalo nella pagina Aggiungi da URL di Google Calendar."
        scheda = _scheda("Link riservati in sola lettura", [])
        scheda["actions"] = [{"label": titolo, "href": f"{base}#link-calendario-{chiave}"}
                             for chiave, titolo in scelte]
        return risposta(istruzioni, scheda)

    tipo = None
    if richiesta:
        riferimento = richiesta["tipo"].casefold()
        if riferimento.startswith("google"):
            tipo = "google"
        elif riferimento.startswith(("outlook", "microsoft")):
            tipo = "microsoft"
        elif riferimento.startswith("apple") or riferimento in {"icloud", "caldav"}:
            tipo = "apple"
        elif riferimento in {"webcal", "ics"}:
            tipo = "webcal"
        else:
            tipo = "demo"

    if tipo == "demo":
        return _collega_demo(utente, "", risposta)

    if tipo in {"google", "microsoft"}:
        titolo = _FORNITORI[tipo][0]
        scheda = _scheda(titolo, [])
        scheda["actions"] = [{
            "label": "Autorizza il collegamento",
            "href": url_for("api_v1_react.calendari_avvio_collegamento", provider=tipo),
        }, {"label": "Apri configurazione calendario", "href": f"{base}#collega-calendario-{tipo}"}]
        return risposta("Apri l’autorizzazione e accedi al fornitore per scegliere l’account da collegare.", scheda)

    if tipo:
        titolo, messaggio = _FORNITORI[tipo]
        scheda = _scheda(titolo, [])
        scheda["actions"] = [{"label": f"Apri collegamento {titolo}", "href": f"{base}#collega-calendario-{tipo}"}]
        return risposta(messaggio, scheda)

    scheda = _scheda("Collega un calendario", [])
    scheda["actions"] = [{"label": titolo, "href": f"{base}#collega-calendario-{chiave}"}
                         for chiave, (titolo, _) in _FORNITORI.items()]
    return risposta("Scegli il fornitore per aprire il relativo controllo in IUSENTRA.", scheda)



def _collega_demo(utente, nonce: str, risposta):
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.services.react_impostazioni_calendar import connect_demo_calendar_account, list_calendar_accounts_payload

    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    if not nonce:
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_DEMO, nonce, {**identita, "creato": time.time()})
        scheda = _scheda("Calendario di prova locale", [("Fornitore", "Ambiente prova IUSENTRA")])
        scheda["actions"] = [{
            "label": "Conferma collegamento", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma collegamento calendario di prova {nonce}",
        }]
        return risposta("Conferma per collegare il calendario dimostrativo dello studio.", scheda)

    percorso = percorso_conferma(_AMBITO_DEMO, nonce)
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        percorso.unlink()
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")

    esistente = next((account for account in list_calendar_accounts_payload().get("accounts", [])
                     if account.get("provider") == "demo" and account.get("status") == "active"), None)
    if esistente:
        account = esistente
        messaggio = "Il calendario di prova locale è già collegato."
    else:
        esito = connect_demo_calendar_account()
        if not esito.get("ok"):
            return risposta(esito.get("message") or "Collegamento non completato.")
        account = esito["account"]
        messaggio = esito["message"]
    scheda = _scheda("Calendario di prova locale", [("ID account", account.get("id"))])
    scheda["actions"] = [{"label": "Mostra i calendari collegati", "prompt": "Mostra i calendari collegati"}]
    if re.fullmatch(r"[a-zA-Z0-9_-]+", str(account.get("id") or "")):
        scheda["actions"].append({
            "label": "Prepara sincronizzazione", "prompt": f"Sincronizza account calendario ID {account['id']}",
        })
    return risposta(messaggio, scheda)


def _collega_webcal(utente, richiesta, conferma, risposta):
    from urllib.parse import urlsplit

    from pct.prima_nota_transition import prima_nota_source_lock
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.helpers import get_calendar_sync
    from web.services.react_impostazioni_calendar import (
        _cal_token_dir, _validate_calendar_url, connect_webcal_calendar_account,
    )

    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    if not conferma:
        try:
            sorgente = _validate_calendar_url(richiesta["url"])
            url = urlsplit(sorgente)
            if url.username or url.password or url.fragment:
                return risposta("Inserisci un link WebCal o ICS senza credenziali nell’indirizzo o frammenti.")
        except ValueError:
            return risposta("Il link WebCal o ICS non è valido o non è consentito.")
        nome = richiesta["nome"].strip()
        if not nome:
            return risposta("Indica il nome del calendario tra virgolette.")
        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_WEBCAL, nonce, {
            **identita, "creato": time.time(), "nome": nome, "sorgente": sorgente,
        })
        scheda = _scheda(nome, [("Fornitore", url.hostname), ("Direzione", "Sola lettura dal calendario esterno")])
        scheda["actions"] = [{
            "label": "Conferma collegamento WebCal", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma collegamento WebCal {nonce}",
        }]
        return risposta("Verifica il calendario prima di collegarlo allo studio. IUSENTRA controllerà la sorgente dopo la conferma.", scheda)

    percorso = percorso_conferma(_AMBITO_WEBCAL, conferma[1].lower())
    try:
        proposta = json.loads(percorso.read_text(encoding="utf-8"))
        if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
            return risposta("La conferma non è più valida. Riapri la proposta.")
        percorso.unlink()
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")

    from pathlib import Path

    try:
        with prima_nota_source_lock(Path(_cal_token_dir()) / ".calendar-profile-state"):
            manager = get_calendar_sync()
            esistente = next((profilo for profilo in manager.list_profiles()
                              if profilo.get("source_url") == proposta["sorgente"]), None)
            if esistente:
                return risposta("La sorgente WebCal risulta già collegata allo studio.")
            esito = connect_webcal_calendar_account(
                payload={"nome": proposta["nome"], "source_url": proposta["sorgente"]}, get_calendar_sync=lambda: manager,
            )
    except (ValueError, OSError, RuntimeError):
        return risposta("La sorgente del calendario non è raggiungibile o non è leggibile.")
    if not esito.get("ok"):
        return risposta(esito.get("message") or "Collegamento WebCal non completato.")
    scheda = _scheda(proposta["nome"], [("Direzione", "Sola lettura dal calendario esterno")])
    scheda["actions"] = [{"label": "Mostra i calendari collegati", "prompt": "Mostra i calendari collegati"}]
    return risposta(esito["message"], scheda)
