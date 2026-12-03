"""Payload e azioni React per la scheda Notifiche nelle impostazioni."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from flask import current_app, g
from pct.registro_notifiche_whatsapp import aggiungi_al_registro_whatsapp, leggi_registro_whatsapp
from web.services.tenant_api_auth import api_key_valid_for_request


def _text(value: Any, fallback: str = "") -> str:
    return str(value if value is not None else fallback).strip()


def _api_key_valida() -> bool:
    return api_key_valid_for_request()


def _can(permission: str) -> bool:
    if _api_key_valida():
        return True
    user = g.get("utente_corrente")
    checker = getattr(user, "ha_permesso", None)
    return bool(callable(checker) and checker(permission))


def _studio_nome() -> str:
    return _text(current_app.config.get("STUDIO_NOME"), "Studio Legale") or "Studio Legale"


def _log_path() -> Path:
    from web.services.tenant_paths import tenant_data_path

    return Path(tenant_data_path("NOTIFICHE_LOG", "./notifiche/log.json", require_tenant=True))


def _leggi_log() -> list[dict[str, Any]]:
    return leggi_registro_whatsapp(_log_path())


def _scrivi_log(entry: dict[str, Any]) -> None:
    aggiungi_al_registro_whatsapp(_log_path(), [entry])


def _format_dt(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    try:
        parsed = datetime.fromisoformat(raw)
        return parsed.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return raw[:19].replace("T", " ")


def _config_wa(studio_cfg: Any | None = None):
    from pct.notifiche_wa import ConfigWA

    whatsapp = getattr(studio_cfg, "whatsapp", None)
    return ConfigWA(
        twilio_sid=_text(getattr(whatsapp, "twilio_sid", "") or current_app.config.get("TWILIO_SID", "")),
        twilio_token=_text(getattr(whatsapp, "twilio_token", "") or current_app.config.get("TWILIO_TOKEN", "")),
        twilio_numero=_text(getattr(whatsapp, "twilio_numero", "") or current_app.config.get("TWILIO_NUMERO", "")),
        callmebot_key=_text(getattr(whatsapp, "callmebot_key", "") or current_app.config.get("CALLMEBOT_KEY", "")),
    )


def _clienti():
    from web.helpers import get_clienti

    return get_clienti()


def _agenda():
    from web.helpers import get_agenda

    return get_agenda()


def _cliente_payload(cliente: Any) -> dict[str, str]:
    numero = _text(getattr(getattr(cliente, "recapiti", None), "cellulare", ""))
    return {
        "id": _text(getattr(cliente, "id", "")),
        "nome": _text(getattr(cliente, "nome_completo", "")),
        "numero": numero,
        "email": _text(getattr(getattr(cliente, "recapiti", None), "email", "")),
    }


def _domani_payload(clienti_by_id: dict[str, Any]) -> list[dict[str, Any]]:
    from pct.notifiche_wa import appuntamento_da_ricordare

    domani = date.today() + timedelta(days=1)
    rows: list[dict[str, Any]] = []
    try:
        appointments = _agenda().tutti()
    except Exception as exc:
        current_app.logger.warning("Agenda notifiche React non disponibile: %s", exc)
        return rows
    for item in appointments:
        if not appuntamento_da_ricordare(item, domani):
            continue
        data_ora = item.data_ora_dt
        cliente = clienti_by_id.get(_text(getattr(item, "id_cliente", "")))
        numero = _text(getattr(getattr(cliente, "recapiti", None), "cellulare", "")) if cliente else ""
        rows.append(
            {
                "id": _text(getattr(item, "id", "")),
                "titolo": _text(getattr(item, "titolo", "")),
                "ora": data_ora.strftime("%H:%M"),
                "luogo": _text(getattr(item, "luogo", "")),
                "cliente": _text(getattr(cliente, "nome_completo", "")) if cliente else _text(getattr(item, "cliente", "")),
                "id_cliente": _text(getattr(item, "id_cliente", "")),
                "numero": numero,
                "inviabile": bool(numero),
            }
        )
    return rows


def _chiave_numero_registro(numero: Any) -> str:
    cifre = re.sub(r"[+().\s-]", "", _text(numero))
    if not re.fullmatch(r"[0-9]+", cifre):
        return ""
    return cifre.removeprefix("00")


def pagina_registro_notifiche(pagina: int = 1, *, cliente: str = "", numero: str = "") -> dict[str, Any]:
    voci = [(indice, riga) for indice, riga in enumerate(_leggi_log()) if isinstance(riga, dict)]
    if cliente:
        from pct.template_atti_lex_service import normalize_text

        nome = normalize_text(cliente)
        voci = [(indice, riga) for indice, riga in voci
                if nome and f" {nome} " in f" {normalize_text(riga.get('cliente'))} "]
    if numero:
        telefono = _chiave_numero_registro(numero)
        voci = [(indice, riga) for indice, riga in voci
                if telefono and _chiave_numero_registro(riga.get("numero")) == telefono]
    dimensione = 30
    totale = len(voci)
    pagine = max(1, (totale + dimensione - 1) // dimensione)
    pagina = min(max(pagina, 1), pagine)
    inizio = (pagina - 1) * dimensione
    rows = []
    for index, row in voci[inizio:inizio + dimensione]:
        esito = row.get("esito") if isinstance(row.get("esito"), dict) else {}
        ok = esito.get("ok") if isinstance(esito, dict) else None
        rows.append(
            {
                "id": f"notifica-{index}",
                "quando": _format_dt(row.get("ts")),
                "origine": "Pianificazione automatica" if row.get("origine") == "scheduler" else "",
                "tipo": _text(row.get("tipo")),
                "cliente": _text(row.get("cliente")),
                "numero": _text(row.get("numero")),
                "stato": "inviata" if ok is True else "link pronto" if ok is None else "da verificare",
            }
        )
    return {"righe": rows, "totale": totale, "pagina": pagina, "pagine": pagine}


def _avvisi_operativi_payload() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    try:
        from web.services.notifications_runtime import (
            build_notification_service,
            current_tenant_id,
            current_user_id,
        )

        tenant_id = current_tenant_id()
        user_id = current_user_id()
        if not user_id:
            return [], {"totale": 0, "non_letti": 0, "dispositivi_attivi": 0, "push_abilitato": False}
        service = build_notification_service()
        prima_pagina = service.repository.notification_page(tenant_id, user_id)
        subscriptions = service.repository.list_active_subscriptions(tenant_id, user_id)
        preferences = service.preferences(tenant_id, user_id)
        rows = [
            {
                "id": _text(record.id),
                "titolo": _text(record.title, "Avviso operativo"),
                "messaggio": _text(record.body),
                "tipo": _text(record.type, "operativo"),
                "priorita": _text(record.priority, "normal"),
                "href": _text(record.href),
                "quando": _format_dt(record.created_at),
                "letto": bool(record.read_at),
            }
            for record in prima_pagina["records"]
        ]
        return rows, {
            "totale": prima_pagina["totalCount"],
            "non_letti": prima_pagina["unreadCount"],
            "dispositivi_attivi": len(subscriptions),
            "push_abilitato": bool(preferences.push_enabled),
        }
    except Exception as exc:
        current_app.logger.warning("Avvisi operativi notifiche non disponibili: %s", exc)
        return [], {
            "totale": 0,
            "non_letti": 0,
            "dispositivi_attivi": 0,
            "push_abilitato": False,
            "errore": "Avvisi operativi non disponibili in questo momento.",
        }


def build_notifiche_payload(studio_cfg: Any | None = None) -> dict[str, Any]:
    config = _config_wa(studio_cfg)
    try:
        clienti = _clienti().tutti()
    except Exception as exc:
        current_app.logger.warning("Clienti notifiche React non disponibili: %s", exc)
        clienti = []
    clienti_con_numero = [_cliente_payload(cliente) for cliente in clienti if _cliente_payload(cliente)["numero"]]
    clienti_by_id = {_text(getattr(cliente, "id", "")): cliente for cliente in clienti}
    appuntamenti = _domani_payload(clienti_by_id)
    registro = pagina_registro_notifiche()
    avvisi_operativi, avvisi_summary = _avvisi_operativi_payload()
    automatico = bool(config.ha_twilio or config.ha_callmebot)
    return {
        "available": True,
        "can_send": _can("messaggi.scrivi") or _can("admin.configura"),
        "channel": {
            "automatico": automatico,
            "label": "Invio automatico attivo" if automatico else "Invio manuale WhatsApp disponibile",
            "detail": "I messaggi possono partire dal gestionale." if automatico else "Il gestionale prepara il messaggio e apre WhatsApp per l'invio.",
        },
        "clienti": clienti_con_numero[:300],
        "clienti_totali": len(clienti),
        "clienti_con_numero": len(clienti_con_numero),
        "appuntamenti_domani": appuntamenti,
        "appuntamenti_inviabili": sum(1 for item in appuntamenti if item.get("inviabile")),
        "registro": registro["righe"],
        "registro_totale": registro["totale"],
        "avvisi_operativi": avvisi_operativi,
        "avvisi_operativi_totale": avvisi_summary.get("totale", 0),
        "avvisi_operativi_non_letti": avvisi_summary.get("non_letti", 0),
        "dispositivi_push_attivi": avvisi_summary.get("dispositivi_attivi", 0),
        "push_abilitato": avvisi_summary.get("push_abilitato", False),
        "avvisi_operativi_errore": avvisi_summary.get("errore", ""),
        "quick_texts": [
            "Le ricordiamo l'appuntamento fissato con lo studio.",
            "La documentazione richiesta e' disponibile per la consultazione.",
            "Lo studio resta a disposizione per eventuali chiarimenti.",
        ],
    }


def _resolve_cliente(payload: dict[str, Any]) -> tuple[Any | None, str]:
    id_cliente = _text(payload.get("id_cliente"))
    numero = _text(payload.get("numero"))
    cliente = _clienti().get(id_cliente) if id_cliente else None
    if cliente:
        numero = _text(getattr(getattr(cliente, "recapiti", None), "cellulare", "")) or numero
    return cliente, numero


def _build_message(cliente: Any | None, testo: str) -> str:
    from pct.notifiche_wa import msg_libero

    nome = _text(getattr(cliente, "nome_completo", ""), "Cliente")
    return msg_libero(nome, testo, _studio_nome())


def prepare_notifica_link(payload: dict[str, Any]) -> dict[str, Any]:
    if not (_can("messaggi.scrivi") or _can("admin.configura")):
        return {"ok": False, "message": "Permesso richiesto per preparare il messaggio."}
    from pct.notifiche_wa import wa_link

    data = payload or {}
    testo = _text(data.get("testo"))
    cliente, numero = _resolve_cliente(data)
    if not numero or not testo:
        return {"ok": False, "message": "Seleziona un cliente con numero WhatsApp e scrivi il messaggio."}
    return {
        "ok": True,
        "link": wa_link(numero, _build_message(cliente, testo)),
        "message": "Link WhatsApp pronto.",
    }


def send_notifica(payload: dict[str, Any]) -> dict[str, Any]:
    if not (_can("messaggi.scrivi") or _can("admin.configura")):
        return {"ok": False, "message": "Permesso richiesto per inviare notifiche."}
    from pct.notifiche_wa import invia_messaggio

    data = payload or {}
    testo = _text(data.get("testo"))
    cliente, numero = _resolve_cliente(data)
    if not cliente or not numero or not testo:
        return {"ok": False, "message": "Seleziona un cliente con numero WhatsApp e scrivi il messaggio."}
    messaggio = _build_message(cliente, testo)
    esito = invia_messaggio(numero, messaggio, _config_wa())
    _scrivi_log(
        {
            "ts": datetime.now().isoformat(),
            "tipo": "messaggio_cliente",
            "cliente": _text(getattr(cliente, "nome_completo", "")),
            "numero": numero,
            "esito": esito,
            "utente": _text(getattr(g.get("utente_corrente"), "username", "")),
        }
    )
    ok = esito.get("ok")
    if ok is True:
        message = "Messaggio inviato."
    elif ok is None:
        message = "Link WhatsApp pronto per l'invio manuale."
    else:
        message = "Invio non completato. Controlla il canale WhatsApp."
    return {"ok": ok is not False, "message": message, "link": esito.get("wa_link", ""), "payload": build_notifiche_payload()}


def send_promemoria_domani(*, piano: list[dict] | None = None, config=None) -> dict[str, Any]:
    if not (_can("messaggi.scrivi") or _can("admin.configura")):
        return {"ok": False, "message": "Permesso richiesto per inviare promemoria."}
    from pct.notifiche_wa import invia_promemoria_pianificati, promemoria_appuntamenti_di_domani

    if piano is None:
        risultati = promemoria_appuntamenti_di_domani(
            agenda=_agenda(), get_cliente_fn=_clienti().get, config=_config_wa(), studio_nome=_studio_nome(),
        )
    else:
        risultati = invia_promemoria_pianificati(piano, config)
    for item in risultati:
        _scrivi_log(
            {
                "ts": datetime.now().isoformat(),
                "tipo": "promemoria_appuntamento",
                "cliente": _text(item.get("cliente")),
                "numero": _text(item.get("numero")),
                "esito": item.get("esito") if isinstance(item.get("esito"), dict) else {},
                "utente": _text(getattr(g.get("utente_corrente"), "username", "system"), "system"),
            }
        )
    automatici = sum(1 for item in risultati if (item.get("esito") or {}).get("ok") is True)
    if not risultati:
        message = "Nessun appuntamento di domani ha un numero WhatsApp utilizzabile."
    elif automatici == len(risultati):
        message = f"Promemoria inviati: {automatici}."
    else:
        message = f"Promemoria preparati: {len(risultati)}. Controlla il registro per completare gli invii manuali."
    return {"ok": True, "message": message, "results": risultati, "payload": build_notifiche_payload()}
