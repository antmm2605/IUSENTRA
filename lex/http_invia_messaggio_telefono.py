"""Conferma monouso dell'invio di messaggi tramite il canale nativo."""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import quote, urlencode

from .conferme_operazioni import TTL, crea_conferma, percorso_conferma
from .formatting.ui_payloads import direct_answer_payload
from .http_depositi_portale import _scheda

_AMBITO = "invio_messaggio_telefono"
_CONFERMA = re.compile(r"conferma invio messaggio (?:telefono|posta) ([a-f0-9]{24})[.!?]?", re.I)


def _risposta(question, testo, schede=(), azioni=()):
    payload = direct_answer_payload(question, testo, query_type=_AMBITO)
    blocchi = list(schede)
    if azioni:
        blocchi.append({"type": "actions", "items": list(azioni)})
    if blocchi:
        payload["lex_unified_chat"] = {"engine": "Comunicazioni IUSENTRA", "renderer_blocks": blocchi}
    return payload


def _prepara_invio(question, canale, cliente, recapito, corpo, fascicolo, *, oggetto=None):
    from flask import g, session

    dati = {
        "contesto": [str(g.utente_corrente.id), session.get("tenant_slug")], "creato": time.time(),
        "cliente": str(cliente.id), "nome": cliente.nome_completo, "recapito": recapito, "testo": corpo,
        "canale": canale, "fascicolo": str(fascicolo.id) if fascicolo else "", "oggetto": oggetto,
    }
    nonce = secrets.token_hex(12)
    crea_conferma(_AMBITO, nonce, dati)
    posta = oggetto is not None
    campi = [("Canale", canale), ("Indirizzo" if posta else "Numero", recapito), ("Oggetto", oggetto), ("Testo", corpo)]
    return _risposta(question, f"Verifica destinatario e testo prima di confermare l’invio {canale}.", [
        _scheda(cliente.nome_completo, campi),
    ], [{
        "label": f"Conferma invio {canale}",
        "prompt": f"Conferma invio messaggio {'posta' if posta else 'telefono'} {nonce}",
    }])


def prepara_invio_telefono(question, canale, cliente, telefono, corpo, fascicolo):
    return _prepara_invio(question, canale, cliente, telefono, corpo, fascicolo)


def prepara_invio_email(question, canale, cliente, recapito, oggetto, corpo, fascicolo):
    from web.blueprints.email_client import _is_legal_notification_subject

    if _is_legal_notification_subject(oggetto):
        return _risposta(question, "Per questo oggetto usa il percorso delle notifiche legali.", azioni=[
            {"label": "Apri Notifiche legali", "href": "/notifiche-legali"},
        ])
    return _prepara_invio(question, canale, cliente, recapito, corpo, fascicolo, oggetto=oggetto)


def _risultato_invio_email(question, dati):
    from flask import current_app

    pec = dati["canale"] == "PEC"
    endpoint = "email_client.scrivi" if pec else "email_ordinaria.scrivi"
    base = "/email" if pec else "/email-ordinaria"
    form = {"a": dati["recapito"], "oggetto": dati["oggetto"], "corpo": dati["testo"], "id_cliente": dati["cliente"]}
    esito = current_app.make_response(current_app.view_functions[endpoint](dati_operazione=form))
    risultato = esito.get_json(silent=True) or {}
    if risultato.get("local_signer_required"):
        frammento = urlencode(form)
        return _risposta(question, "Questa casella usa Local Signer. Completa l’invio dal compositore.", azioni=[
            {"label": "Apri il compositore con la bozza", "href": f"{base}/scrivi#lex-bozza?{frammento}"},
        ])
    if esito.status_code != 200 or not risultato.get("ok"):
        return _risposta(question, risultato.get("message") or "Il gestionale non ha confermato l’invio.")
    return _risposta(question, risultato["message"], azioni=[
        {"label": "Apri posta inviata", "href": f"{base}/?cartella=INVIATI"},
    ])


def conferma_invio_telefono_http_payload(question: str) -> dict | None:
    conferma = _CONFERMA.fullmatch(question.strip())
    if not conferma:
        return None

    from flask import current_app, g, session
    from pct.messaggi import StatoMessaggio
    from pct.notifiche_wa import safe_wa_link
    from pct.sync import FileLock
    from web.helpers import get_clienti, get_fascicoli, get_messaggi
    from web.services.clienti_visibilita import cliente_visibile

    from .fascicolo_accesso import fascicolo_accessibile
    from .http_bozza_messaggio import telefono_del_cliente

    utente = g.get("utente_corrente")
    if not utente or not utente.ha_permesso("messaggi.scrivi"):
        return _risposta(question, "Il profilo attivo non consente di inviare messaggi.")
    contesto = [str(utente.id), session.get("tenant_slug")]
    try:
        percorso = percorso_conferma(_AMBITO, conferma[1].casefold())
        with FileLock(str(percorso)):
            try:
                dati = json.loads(percorso.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return _risposta(question, "La conferma non è più disponibile.")
            if dati["contesto"] != contesto or time.time() - dati["creato"] > TTL:
                return _risposta(question, "La conferma non è valida per la sessione attiva.")
            cid, fid = dati["cliente"], dati["fascicolo"]
            cliente = get_clienti().get(cid) if cliente_visibile(cid) else None
            posta = dati.get("oggetto") is not None
            atteso = dati.get("recapito", dati.get("telefono"))
            if cliente is None:
                return _risposta(question, "Il destinatario non è più visibile.")
            if posta:
                campo = "pec" if dati["canale"] == "PEC" else "email"
                recapito = str(getattr(cliente.recapiti, campo, "") or "").strip()
            else:
                recapito = telefono_del_cliente(cliente)
            if cliente.nome_completo != dati["nome"] or recapito != atteso:
                return _risposta(question, "Il destinatario o il recapito è cambiato. Riapri la proposta.")
            if fid:
                if not utente.ha_permesso("fascicoli.leggi") or not fascicolo_accessibile(fid):
                    return _risposta(question, "Il fascicolo indicato non è più visibile.")
                fascicolo = get_fascicoli().get(fid)
                if fascicolo is None or str(fascicolo.id_cliente) != cid:
                    return _risposta(question, "Il cliente collegato al fascicolo è cambiato. Riapri la proposta.")
            if posta:
                percorso.unlink()
                return _risultato_invio_email(question, dati)
            gestore = get_messaggi()
            invia = gestore.invia_sms if dati["canale"] == "SMS" else gestore.invia_whatsapp
            percorso.unlink()
            esito = invia(
                telefono=recapito, testo=dati["testo"], id_cliente=cid,
                nome_destinatario=dati["nome"], id_fascicolo=fid,
            )

        azioni = []
        if utente.ha_permesso("messaggi.leggi"):
            azioni.append({"label": "Apri lo storico del messaggio", "href": f"/messaggi/{quote(str(esito.id), safe='')}"})
        if dati["canale"] == "WhatsApp" and (link := safe_wa_link(esito.sid_esterno)):
            azioni.append({"label": "Apri WhatsApp Web per inviare", "href": link})
            return _risposta(question, "Messaggio preparato. Completa l’invio in WhatsApp Web.", azioni=azioni)
        if esito.stato in {StatoMessaggio.INVIATO, StatoMessaggio.CONSEGNATO, StatoMessaggio.LETTO}:
            return _risposta(question, f"Messaggio {dati['canale']} inviato.", azioni=azioni)
        if esito.stato == StatoMessaggio.FALLITO:
            return _risposta(question, f"Invio {dati['canale']} non riuscito. L’esito è registrato nello storico.", azioni=azioni)
        return _risposta(question, f"Il canale {dati['canale']} non ha confermato l’invio.", azioni=azioni)
    except Exception:
        current_app.logger.exception("Invio Lex del messaggio telefonico non completato")
        return _risposta(question, "Esito dell’invio non disponibile. Controlla lo storico prima di riprovare.")
