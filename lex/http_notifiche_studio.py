"""Lettura della sezione Notifiche e dei promemoria WhatsApp dello studio."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from flask import g

from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_STATO = re.compile(r"(?:mostra|leggi|consulta) (?:le )?impostazioni (?:delle )?notifiche", re.I)
_REGISTRO = re.compile(
    r'(?:mostra(?:mi)?|leggi|consulta|cerca(?:mi)?(?: nel)?) (?:il )?registro (?:delle )?notifiche(?: whatsapp)?'
    r'(?: per (?:il )?(?:cliente ["“«](?P<cliente>[^"“”«»\r\n]{1,120})["”»]'
    r'|numero (?P<numero>\+?[0-9][0-9(). -]{0,30})))?'
    r'(?: pagina (?P<pagina>[1-9][0-9]{0,5}))?', re.I,
)
_PROMEMORIA = re.compile(r"(?:mostra|leggi|consulta) (?:i )?promemoria whatsapp di domani", re.I)


def notifiche_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    stato = _STATO.fullmatch(testo)
    registro = _REGISTRO.fullmatch(testo)
    promemoria = _PROMEMORIA.fullmatch(testo)
    if not (stato or registro or promemoria):
        return None

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="notifiche_studio")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Notifiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare le notifiche.")
    admin = utente.ha_permesso("admin.configura")
    puo_promemoria = all(utente.ha_permesso(p) for p in ("messaggi.leggi", "agenda.leggi"))
    if registro and not admin:
        return risposta("Il profilo attivo non consente di consultare il registro delle notifiche dello studio.")
    if promemoria and not puo_promemoria:
        return risposta("Servono i permessi di lettura su Agenda e Comunicazioni.")

    from web.services.react_impostazioni_bridge import _gestore_config
    from web.services.react_impostazioni_notifications import (
        build_notifiche_payload, pagina_registro_notifiche,
    )
    from web.services.tenant_paths import TenantDataPathError

    fonte = {"type": "actions", "title": "Notifiche", "items": [
        {"label": "Apri Impostazioni notifiche", "href": "/impostazioni?tab=notifiche"},
    ]}
    if registro:
        cliente = (registro["cliente"] or "").strip()
        numero_cercato = (registro["numero"] or "").strip()
        if registro["cliente"] and not cliente:
            return risposta("Indica il nome del cliente da cercare nel registro.", [fonte])
        base = "Mostra il registro delle notifiche WhatsApp"
        if cliente:
            base += f' per cliente “{cliente}”'
        if numero_cercato:
            base += f" per numero {numero_cercato}"
        try:
            storico = pagina_registro_notifiche(int(registro["pagina"] or 1), cliente=cliente, numero=numero_cercato)
        except (TenantDataPathError, OSError, ValueError):
            return risposta("Il registro delle notifiche dello studio non è disponibile.", [fonte])
        schede = [_scheda(riga["tipo"] or "Notifica WhatsApp", [
            ("Cliente", riga["cliente"]), ("Numero", riga["numero"]), ("Data", riga["quando"]), ("Esito", riga["stato"]),
            ("Origine", riga["origine"]),
        ]) for riga in storico["righe"]]
        pagina, pagine = storico["pagina"], storico["pagine"]
        for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
            if 1 <= numero <= pagine:
                fonte["items"].append({
                    "label": etichetta, "prompt": f"{base} pagina {numero}",
                })
        intestazione = "Notifiche trovate" if cliente or numero_cercato else "Notifiche nel registro"
        return risposta(f"{intestazione}: {storico['totale']}. Pagina {pagina} di {pagine}.", [*schede, fonte])

    config = _gestore_config().config
    try:
        dati = build_notifiche_payload(config)
    except TenantDataPathError:
        return risposta("Le notifiche dello studio non sono disponibili.", [fonte])

    if promemoria:
        from web.helpers import get_agenda
        from web.services.agenda_accesso import appuntamento_visibile

        agenda = get_agenda()
        schede = []
        for riga in dati.get("appuntamenti_domani") or []:
            evento = agenda.get(riga["id"])
            if evento is None or not appuntamento_visibile(evento):
                continue
            scheda = _scheda(riga["titolo"], [
                ("Ora", riga["ora"]), ("Cliente", riga.get("cliente")), ("Luogo", riga.get("luogo")),
                ("Promemoria", "Numero disponibile" if riga.get("inviabile") else "Numero mancante"),
            ])
            if riga["inviabile"] and (admin or utente.ha_permesso("messaggi.scrivi")):
                scheda["actions"] = [{
                    "label": "Prepara il promemoria di questo appuntamento",
                    "prompt": f"Prepara il promemoria WhatsApp di domani per l’appuntamento ID {evento.id}",
                }]
            schede.append(scheda)
        if schede and (admin or utente.ha_permesso("messaggi.scrivi")):
            fonte["items"].append({
                "label": "Prepara i promemoria WhatsApp", "prompt": "Prepara l’invio dei promemoria WhatsApp di domani",
            })
        return risposta(f"Appuntamenti visibili di domani nel quadro promemoria: {len(schede)}.", [*schede, fonte])

    scheduler = config.scheduler
    canale = dati.get("channel") or {}
    from pct.notifiche_wa import ConfigWA

    wa = config.whatsapp
    configurazione_scheduler = ConfigWA(twilio_sid=wa.twilio_sid, twilio_token=wa.twilio_token,
                                        twilio_numero=wa.twilio_numero, callmebot_key=wa.callmebot_key)
    pronto = configurazione_scheduler.ha_twilio or configurazione_scheduler.ha_callmebot
    scheda = _scheda("WhatsApp e notifiche operative", [
        ("Canale WhatsApp", canale.get("label")), ("Promemoria automatici", "Abilitati" if scheduler.wa_reminder_abilitato else "Disabilitati"),
        ("Canale per l’invio programmato", "Configurato" if pronto else "Da configurare"),
        ("Orario promemoria", scheduler.wa_reminder_ora), ("Avvisi recenti non letti", dati.get("avvisi_operativi_non_letti")),
        ("Push per il profilo", "Abilitato" if dati.get("push_abilitato") else "Disabilitato"),
        ("Dispositivi registrati", dati.get("dispositivi_push_attivi")),
    ])
    fonte["items"].extend([
        {"label": "Apri il centro notifiche in Lex", "prompt": "Mostra il centro notifiche"},
        {"label": "Mostra preferenze push", "prompt": "Mostra le preferenze push"},
    ])
    fonte["items"].append({"label": "Mostra i miei avvisi operativi", "prompt": "Mostra i miei avvisi operativi"})
    if admin:
        comando = "Disabilita" if scheduler.wa_reminder_abilitato else "Abilita"
        fonte["items"].extend([
            {"label": "Mostra registro WhatsApp", "prompt": "Mostra il registro delle notifiche WhatsApp"},
            {"label": f"{comando} i promemoria automatici", "prompt": f"{comando} i promemoria WhatsApp automatici"},
        ])
    if puo_promemoria:
        fonte["items"].append({"label": "Mostra i promemoria di domani", "prompt": "Mostra i promemoria WhatsApp di domani"})
    return risposta(canale.get("detail") or "Ho recuperato le impostazioni delle notifiche.", [scheda, fonte])


_INVIA_PROMEMORIA = re.compile(r"(?:prepara l[’']invio dei|invia i) promemoria whatsapp di domani", re.I)
_INVIA_SINGOLO_PROMEMORIA = re.compile(
    r"(?:prepara|invia) (?:il )?promemoria whatsapp di domani per (?:l[’'])?appuntamento id ([a-z0-9_-]+)", re.I,
)
_CONFERMA_PROMEMORIA = re.compile(r"conferma promemoria whatsapp ([a-f0-9]{24})", re.I)
_AMBITO_PROMEMORIA = "promemoria_whatsapp"


def invia_promemoria_studio_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    richiesta = _INVIA_PROMEMORIA.fullmatch(testo)
    singolo = _INVIA_SINGOLO_PROMEMORIA.fullmatch(testo)
    conferma = _CONFERMA_PROMEMORIA.fullmatch(testo)
    if not (richiesta or singolo or conferma):
        return None

    import json
    import secrets
    import time
    from dataclasses import asdict
    from hashlib import sha256
    from types import SimpleNamespace

    from pct.notifiche_wa import pianifica_promemoria_domani
    from web.blueprints.api_v1_react import _tenant_runtime_label
    from web.helpers import get_agenda, get_clienti
    from web.services.agenda_accesso import appuntamento_visibile
    from web.services.react_impostazioni_bridge import _gestore_config
    from web.services.react_impostazioni_notifications import _config_wa, _log_path, _studio_nome, send_promemoria_domani
    from web.services.tenant_paths import TenantDataPathError

    from .conferme_operazioni import TTL, crea_conferma, percorso_conferma

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type=_AMBITO_PROMEMORIA)
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Notifiche IUSENTRA", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if (not utente or not utente.ha_permesso("agenda.leggi")
            or not any(utente.ha_permesso(p) for p in ("messaggi.scrivi", "admin.configura"))):
        return risposta("Servono il permesso di lettura dell’Agenda e quello d’invio delle notifiche.")

    identita = {"utente": str(utente.id), "studio": _tenant_runtime_label()}
    selezionato = singolo[1].casefold() if singolo else ""
    try:
        if conferma:
            percorso = percorso_conferma(_AMBITO_PROMEMORIA, conferma[1].lower())
            proposta = json.loads(percorso.read_text(encoding="utf-8"))
            if any(proposta.get(k) != v for k, v in identita.items()) or time.time() - proposta["creato"] > TTL:
                return risposta("La conferma non è più valida. Riapri la proposta.")

            selezionato = proposta.get("appuntamento", "")

        _log_path()
        config = _config_wa(_gestore_config().config)
        agenda = get_agenda()
        visibili = [
            evento for evento in agenda.tutti()
            if (not selezionato or str(evento.id).casefold() == selezionato) and appuntamento_visibile(evento)
        ]
        clienti = get_clienti()
        piano = pianifica_promemoria_domani(SimpleNamespace(tutti=lambda: visibili), clienti.get, _studio_nome())
        piano.sort(key=lambda riga: riga["id_appuntamento"])
        impronta = sha256(json.dumps([piano, asdict(config)], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if conferma:
            if impronta != proposta["impronta"]:
                return risposta("I destinatari, gli appuntamenti o il canale sono cambiati. Riapri la proposta.")
            percorso.unlink()
            esito = send_promemoria_domani(piano=piano, config=config)
            schede = []
            for notifica in esito.get("results") or []:
                risultato = notifica.get("esito") or {}
                esito_invio = risultato.get("ok")
                scheda = _scheda(notifica["cliente"], [
                    ("Esito", "Inviato" if esito_invio is True else "Da inviare su WhatsApp" if esito_invio is None else "Invio non riuscito"),
                ])
                link = risultato.get("wa_link") or ""
                if esito_invio is None and re.fullmatch(r"https://wa\.me/\d+\?text=[^\s]+", link):
                    scheda["actions"] = [{"label": "Apri WhatsApp per inviare", "href": link}]
                schede.append(scheda)
            return risposta(esito["message"], schede)
        if not piano:
            if selezionato:
                return risposta("L’appuntamento indicato non è disponibile per un promemoria WhatsApp di domani.")
            return risposta("Nessun appuntamento visibile di domani ha un numero WhatsApp disponibile.")

        nonce = secrets.token_hex(12)
        crea_conferma(_AMBITO_PROMEMORIA, nonce, {
            **identita, "creato": time.time(), "impronta": impronta, "appuntamento": selezionato,
        })
        automatico = config.ha_twilio or config.ha_callmebot
        scheda = _scheda("Promemoria WhatsApp di domani", [
            ("Appuntamenti selezionati", len(piano)), ("Modalità", "Invio automatico" if automatico else "Link per l’invio manuale"),
        ])
        scheda["actions"] = [{
            "label": "Conferma i promemoria", "kind": "mutation", "requires_confirmation": True,
            "prompt": f"Conferma promemoria WhatsApp {nonce}",
        }]
        schede = [_scheda(riga["cliente"], [("Messaggio", riga["messaggio"])]) for riga in piano]
        return risposta("Verifica i destinatari e i messaggi prima di confermare tutti i promemoria elencati.", [*schede, scheda])
    except FileNotFoundError:
        return risposta("La conferma non è più valida. Riapri la proposta.")
    except TenantDataPathError:
        return risposta("Il registro delle notifiche dello studio non è disponibile.")


_CENTRO = re.compile(
    r"(?:(?:mostra(?:mi)?|leggi|consulta) )(?P<tipo>(?:il )?centro notifiche|(?:i miei |gli )?avvisi operativi)"
    r"(?: (?P<stato>non lette|lette))?(?: pagina (?P<pagina>[1-9][0-9]{0,5}))?"
    r'(?: con filtro "(?P<filtro>[^"\r\n]{1,120})")?', re.I,
)
_LETTO = re.compile(r"(?:segna|marca) come lett[ao] (?:la )?notifica id ([a-z0-9_-]+)", re.I)
_TUTTE_LETTE = re.compile(r"(?:segna|marca) come lette tutte le (?:mie )?notifiche", re.I)
_PUSH = re.compile(r"(?:mostra|leggi|consulta) (?:le )?preferenze push", re.I)
_DISPOSITIVI_PUSH = re.compile(
    r"(?:mostra(?:mi)?|elenca|leggi|consulta) (?:i miei |i )?dispositivi push(?: attivi| registrati)?", re.I,
)
_AZIONE_PUSH = re.compile(
    r"(?:(?P<stato>attiva|disattiva) (?:le )?notifiche(?: push)? su questo dispositivo"
    r"|(?P<prova>invia) (?:una )?notifica push di (?:test|prova)(?: su questo dispositivo)?)", re.I,
)
_CONTROLLI_PUSH = {
    "attiva": ("attiva-push-dispositivo", "Apri Attiva notifiche"),
    "disattiva": ("disattiva-push-dispositivo", "Apri Disattiva notifiche"),
    "invia": ("prova-push-dispositivo", "Apri Invia notifica di test"),
}
_STATI_CENTRO = {"non lette": "unread", "lette": "read"}
_GUIDA_CENTRO = "/impostazioni?tab=notifiche"


def centro_notifiche_http_payload(question: str) -> dict | None:
    testo = question.strip().rstrip(".?!")
    centro = _CENTRO.fullmatch(testo)
    letto = _LETTO.fullmatch(testo)
    tutte_lette = _TUTTE_LETTE.fullmatch(testo)
    push = _PUSH.fullmatch(testo)
    azione_push = _AZIONE_PUSH.fullmatch(testo)
    dispositivi_push = _DISPOSITIVI_PUSH.fullmatch(testo)
    if not (centro or letto or tutte_lette or push or azione_push or dispositivi_push):
        return None

    from flask import current_app
    from web.blueprints import push_notifications, topbar
    from web.services.topbar_operational import TopbarApiError, notifications_payload

    def risposta(messaggio: str, blocchi: list[dict] | None = None) -> dict:
        payload = direct_answer_payload(question, messaggio, query_type="centro_notifiche")
        if blocchi:
            payload["lex_unified_chat"] = {"engine": "Centro notifiche", "renderer_blocks": blocchi}
        return payload

    utente = g.get("utente_corrente")
    if not utente:
        return risposta("Accedi allo studio per consultare le tue notifiche.")
    fonte = {"type": "actions", "title": "Centro notifiche", "items": [
        {"label": "Apri Impostazioni notifiche", "href": _GUIDA_CENTRO},
    ]}

    if dispositivi_push:
        from web.services.notifications_runtime import build_notification_service, current_tenant_id, current_user_id
        from web.services.react_impostazioni_notifications import _format_dt

        tenant_id, user_id = current_tenant_id(), current_user_id()
        if not tenant_id or not user_id:
            return risposta("Contesto utente non disponibile per i dispositivi push.")
        try:
            dispositivi = build_notification_service().repository.list_active_subscriptions(tenant_id, user_id)
        except Exception:
            current_app.logger.exception("Lettura dispositivi push Lex non riuscita")
            return risposta("I dispositivi push non sono disponibili in questo momento.", [fonte])
        schede = [_scheda(dispositivo.device_label or "Dispositivo senza nome", [
            ("Registrato il", _format_dt(dispositivo.created_at)),
            ("Ultima attività registrata", _format_dt(dispositivo.last_seen_at)),
        ]) for dispositivo in dispositivi]
        return risposta(f"Dispositivi push attivi del profilo: {len(schede)}.", [*schede, fonte])

    if azione_push:
        comando = (azione_push["stato"] or azione_push["prova"]).casefold()
        destinazione, etichetta = _CONTROLLI_PUSH[comando]
        fonte["items"] = [{"label": etichetta, "href": f"{_GUIDA_CENTRO}#{destinazione}"}]
        return risposta("Apri il controllo e completa l’operazione dal browser del dispositivo in uso.", [fonte])

    if push:
        esito = current_app.make_response(push_notifications.public_key()).get_json() or {}
        preferenze = esito.get("preferences")
        if not preferenze:
            return risposta(esito.get("message") or "Preferenze push non disponibili.", [fonte])
        scheda = _scheda("Preferenze push del profilo attivo", [
            ("Canale configurato", "Sì" if esito.get("configured") else "No"),
            ("Push per il profilo", "Abilitato" if preferenze.get("pushEnabled") else "Disabilitato"),
            ("Avvisi urgenti", "Sì" if preferenze.get("notifyUrgent") else "No"),
            ("Avvisi importanti", "Sì" if preferenze.get("notifyImportant") else "No"),
            ("Avvisi ordinari", "Sì" if preferenze.get("notifyNormal") else "No"),
        ])
        fonte["items"].append({"label": "Mostra i dispositivi push attivi", "prompt": "Mostra i miei dispositivi push attivi"})
        return risposta(esito.get("message") or "Ho recuperato le preferenze push attive.", [scheda, fonte])

    if letto or tutte_lette:
        risultato = topbar.api_notification_read(letto[1]) if letto else topbar.api_notifications_read_all()
        esito = current_app.make_response(risultato).get_json() or {}
        if not esito.get("ok"):
            return risposta(esito.get("message") or esito.get("errore") or "Presa visione non salvata.", [fonte])
        fonte["items"].append({"label": "Mostra le notifiche non lette", "prompt": "Mostra il centro notifiche non lette"})
        messaggio = "Notifica segnata come letta." if letto else "Le notifiche del profilo attivo sono state segnate come lette."
        return risposta(messaggio + f" Non lette: {esito['unreadCount']}.", [fonte])

    filtro = centro["filtro"] or ""
    stato = (centro["stato"] or "").casefold()
    try:
        esito = notifications_payload(utente, page=int(centro["pagina"] or 1),
                                     state=_STATI_CENTRO.get(stato, "all"), query=filtro)
    except TopbarApiError as exc:
        return risposta(str(exc), [fonte])
    blocchi = []
    for riga in esito["items"]:
        scheda = _scheda(riga["title"], [
            ("Dettaglio", riga.get("message")), ("Data", riga.get("createdAt")), ("Priorità", riga.get("priority")),
            ("Stato", "Letta" if riga["read"] else "Non letta"),
        ])
        scheda["actions"] = []
        href = riga.get("href") or ""
        if href.startswith("/") and not href.startswith("//") and not urlsplit(href).netloc and "\\" not in href:
            scheda["actions"].append({"label": "Apri il riferimento", "href": href})
        if not riga["read"] and re.fullmatch(r"[a-zA-Z0-9_-]+", riga["id"]):
            scheda["actions"].append({"label": "Segna come letta", "prompt": f"Segna come letta la notifica ID {riga['id']}"})
        blocchi.append(scheda)

    avvisi = "avvisi operativi" in centro["tipo"].casefold()
    elenco = "i miei avvisi operativi" if avvisi else "il centro notifiche"
    base = f"Mostra {elenco} {stato}".rstrip()
    suffisso = f' con filtro "{filtro}"' if filtro else ""
    pagina, totale = esito["page"], esito["pageCount"]
    for etichetta, numero in (("Pagina precedente", pagina - 1), ("Pagina successiva", pagina + 1)):
        if 1 <= numero <= totale:
            fonte["items"].append({"label": etichetta, "prompt": f"{base} pagina {numero}{suffisso}"})
    if esito["unreadCount"]:
        fonte["items"].append({"label": "Mostra le notifiche non lette", "prompt": "Mostra il centro notifiche non lette"})
    intestazione = "Avvisi operativi trovati" if avvisi else "Notifiche trovate"
    return risposta(f"{intestazione}: {esito['filteredCount']}. Non lette: {esito['unreadCount']}. Pagina {pagina} di {totale}.",
                    [*blocchi, fonte])
