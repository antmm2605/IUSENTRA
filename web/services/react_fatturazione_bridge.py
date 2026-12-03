"""Bridge operativo per le superfici React di fatturazione."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Callable
from urllib.parse import urlencode

from pct.fatturazione import ParcellaConcurrentUpdate, VoceParcella, parcella_revision
from pct.formatting import format_euro_it
from web.services.react_fatturazione_archive_actions import (
    build_react_fatturazione_detail_payload,
    cancel_react_fatturazione_document,
    mark_react_fatturazione_paid,
    update_react_fatturazione_status,
)


_TOP_LEVEL_FIELDS = {
    "id_fattura_collegata",
    "revisione_fattura_collegata",
    "id_cliente",
    "id_fascicolo",
    "data_emissione",
    "data_scadenza",
    "voci",
    "note",
    "opzioni_fiscali",
    "from_cliente",
    "origine",
    "id_preventivo",
    "id_pratica",
    "area_pratica",
    "procedura_operativa_codice",
    "tipo_compenso",
    "tipo_procedimento",
    "valore_controversia",
    "complessita",
    "log_calcolo",
    "percentuale_spese_generali",
    "metodo_pagamento",
    "sdi_identificativo",
    "sdi_stato",
    "sdi_canale",
    "sdi_data_invio",
    "sdi_data_esito",
    "sdi_ricevuta",
    "sdi_note",
    "dati_personalizzati",
}
_FISCAL_OPTION_FIELDS = {"applica_iva", "applica_cassa", "applica_ritenuta", "applica_bollo"}
_VOICE_FIELDS = {"descrizione", "quantita", "prezzo_unitario", "tipo"}
_CANONICAL_AMOUNT_FIELDS = {
    "totale",
    "totale_documento",
    "totale_fattura",
    "iva",
    "cassa",
    "cassa_forense",
    "ritenuta",
    "netto",
    "netto_a_pagare",
    "imponibile",
    "base_iva",
    "bollo",
}
_NO_VAT_REGIMES = {"RF19", "RF02"}

FATTURAPA_OFFICIAL_SOURCES = (
    {
        "id": "fatturapa_specifiche_formato",
        "authority": "FatturaPA",
        "label": "Specifiche tecniche formato FatturaPA 1.3.1",
        "url": "https://www.fatturapa.gov.it/export/documenti/Specifiche_tecniche_del_formato_FatturaPA_V1.3.1.pdf",
        "localPath": "docs/specs/ministero/fonti_ufficiali/2026-06-02/fatturapa-specifiche-formato-v1-3-1.pdf",
    },
    {
        "id": "fatturapa_sdi_trasmissione",
        "authority": "FatturaPA",
        "label": "Specifiche trasmissione verso Sistema di Interscambio",
        "url": "https://www.fatturapa.gov.it/export/fatturazione/sdi/ws/trasmissione/v1.1/SDICoop_trasmissione_v1.1.pdf",
        "localPath": "docs/specs/ministero/fonti_ufficiali/2026-06-02/fatturapa-sdicoop-trasmissione-v1-1.pdf",
    },
    {
        "id": "agenzia_entrate_guida_fe",
        "authority": "Agenzia delle Entrate",
        "label": "Guida alla fatturazione elettronica e ricevute SdI",
        "url": "https://www1.agenziaentrate.gov.it/web_app_entrate/fatturazione_elettronica.html",
        "localPath": "docs/specs/ministero/fonti_ufficiali/2026-06-02/agenzia-entrate-guida-fatturazione-elettronica.html",
    },
)

SDI_WORKFLOW = (
    {
        "id": "xml_fatturapa",
        "label": "Prepara XML FatturaPA",
        "message": "Il documento XML deve rispettare le specifiche FatturaPA prima dell'invio.",
        "tone": "info",
    },
    {
        "id": "canale_accreditato",
        "label": "Invia tramite canale accreditato",
        "message": "L'invio automatico richiede canale SdI accreditato o intermediario configurato; in assenza del canale il software non simula l'invio.",
        "tone": "warning",
    },
    {
        "id": "identificativo_sdi",
        "label": "Registra identificativo SdI",
        "message": "Dopo la trasmissione va annotato l'identificativo assegnato dal Sistema di Interscambio.",
        "tone": "info",
    },
    {
        "id": "monitoraggio_ricevute",
        "label": "Controlla ricevute",
        "message": "La guida Agenzia Entrate indica il monitoraggio dei file trasmessi per scarto, consegna o impossibilità di recapito.",
        "tone": "info",
    },
    {
        "id": "esito_fiscale",
        "label": "Classifica l'esito",
        "message": "Scarto: fattura non emessa. Consegna o impossibilità di recapito: fattura emessa, con documento disponibile al destinatario.",
        "tone": "success",
    },
)

SDI_STATUS_LABELS = {
    "": ("Da registrare", "warning", "XML disponibile; invio ed esito SdI devono essere registrati."),
    "PREPARATA": ("Preparata", "warning", "XML preparato; invio SdI non ancora registrato."),
    "INVIATA": ("Inviata", "info", "Invio registrato; attendere ricevuta SdI."),
    "CONSEGNATA": ("Consegnata", "success", "Ricevuta di consegna registrata."),
    "MANCATA_CONSEGNA": ("Mancata consegna", "warning", "Ricevuta di impossibilità di recapito registrata."),
    "SCARTATA": ("Scartata", "danger", "Ricevuta di scarto: la fattura risulta non emessa e va corretta/ritrasmessa."),
    "DECORRENZA_TERMINI": ("Decorrenza termini", "info", "Esito registrato per decorrenza termini."),
}

SDI_CHANNEL_CONFIG_KEYS = {
    "SDI_CANALE_ACCREDITATO",
    "SDI_INTERMEDIARIO",
    "FATTURAPA_INTERMEDIARIO",
    "FATTURAPA_SDI_CANALE",
    "FATTURAPA_SDI_ENDPOINT",
    "FATTURAPA_SDI_INDIRIZZO_SERVIZIO",
}


def build_fatturazione_runtime_config(
    studio_config: Any,
    pagamenti_config: Any | None = None,
    fatturazione_defaults: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Appiattisce solo la configurazione del tenant autenticato per fatturazione."""

    studio = getattr(studio_config, "studio", None)
    sdi = getattr(studio_config, "sdi", None)
    fatturazione = getattr(studio_config, "fatturazione", None)
    bonifico = getattr(pagamenti_config, "bonifico", None)

    def attr(source: Any, name: str) -> str:
        return _text(getattr(source, name, "")) if source is not None else ""

    studio_name = attr(studio, "nome")
    beneficiary = attr(bonifico, "intestazione") or studio_name or attr(studio, "avvocato")
    iban = attr(studio, "iban") or attr(bonifico, "iban")
    bank = attr(studio, "banca") or attr(bonifico, "banca")
    sdi_mode = attr(sdi, "modalita").lower()
    channel_code = attr(sdi, "codice_canale")
    intermediary = attr(sdi, "nome_intermediario")
    endpoint = attr(sdi, "endpoint_trasmissione")
    bic_swift = _text(
        attr(studio, "bic_swift") or attr(fatturazione, "bic_swift"),
        limit=11,
    ).upper()
    defaults = dict(fatturazione_defaults or {})
    if not defaults:
        defaults = {
            "regime_fiscale": attr(fatturazione, "regime_fiscale") or "RF01",
            "applica_iva": bool(getattr(fatturazione, "applica_iva", True)),
            "applica_cassa": bool(getattr(fatturazione, "applica_cassa", True)),
            "applica_ritenuta": bool(getattr(fatturazione, "applica_ritenuta", False)),
            "applica_bollo": bool(getattr(fatturazione, "applica_bollo", False)),
            "aliquota_iva": float(getattr(fatturazione, "aliquota_iva", 22.0) or 22.0),
            "percentuale_spese_generali": float(getattr(fatturazione, "percentuale_spese_generali", 15.0) or 0.0),
            "metodo_pagamento": attr(fatturazione, "metodo_pagamento") or "Bonifico",
            "giorni_scadenza": int(getattr(fatturazione, "giorni_scadenza", 30) or 0),
        }
    defaults["bic_swift"] = bic_swift

    from pct.studio_address import compose_studio_address

    studio_cap = _resolve_italian_cap(
        attr(studio, "cap"),
        attr(studio, "indirizzo"),
        attr(studio, "city"),
        attr(studio, "province"),
    )
    studio_address = compose_studio_address(
        indirizzo=attr(studio, "indirizzo"),
        cap=studio_cap,
        city=attr(studio, "city"),
        province=attr(studio, "province"),
    )

    return {
        "STUDIO_NOME": studio_name,
        "STUDIO_AVVOCATO": attr(studio, "avvocato"),
        "STUDIO_PIVA": attr(studio, "piva"),
        "STUDIO_CF": attr(studio, "cf"),
        "STUDIO_INDIRIZZO": attr(studio, "indirizzo"),
        "STUDIO_INDIRIZZO_COMPLETO": studio_address,
        "STUDIO_CAP": studio_cap,
        "STUDIO_CITY": attr(studio, "city"),
        "STUDIO_PROVINCE": attr(studio, "province"),
        "STUDIO_TELEFONO": attr(studio, "telefono"),
        "STUDIO_EMAIL": attr(studio, "email"),
        "STUDIO_IBAN": iban,
        "STUDIO_BANCA": bank,
        "STUDIO_BENEFICIARIO": beneficiary,
        "STUDIO_BIC_SWIFT": bic_swift,
        "SDI_CANALE_ACCREDITATO": channel_code if sdi_mode == "canale_accreditato" else "",
        "SDI_INTERMEDIARIO": intermediary if sdi_mode == "intermediario" else "",
        "FATTURAPA_INTERMEDIARIO": intermediary,
        "FATTURAPA_SDI_CANALE": channel_code,
        "FATTURAPA_SDI_ENDPOINT": endpoint,
        "FATTURAZIONE_DEFAULTS": defaults,
    }


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _text(value: Any, *, limit: int | None = None) -> str:
    raw = str(value or "").strip()
    return raw[:limit] if limit else raw


def _enum(value: Any) -> str:
    return _text(getattr(value, "value", value))


def _money(value: Any) -> str:
    return format_euro_it(value)


def _date_label(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    try:
        parsed = date.fromisoformat(raw[:10])
        return parsed.strftime("%d/%m/%Y")
    except ValueError:
        return raw[:10]


def _status_tone(status: str) -> str:
    return {
        "PAGATA": "success",
        "EMESSA": "primary",
        "SCADUTA": "danger",
        "ANNULLATA": "neutral",
        "BOZZA": "warning",
    }.get(status.upper(), "neutral")


# Origine della proforma mostrata nell'elenco. Le bozze automatiche del presidio economico
# riportano un importo lordo indicativo senza IVA, Cassa e spese generali impostate.
_PROFORMA_SOURCE_LABELS = {
    "lex_ai_sentenza_tribunale": "Sentenza Lex AI",
    "presidio_economico_fascicolo_definito": "Bozza automatica · fiscalità da completare",
}


def _status_label(status: str) -> str:
    return {
        "PAGATA": "Pagata",
        "EMESSA": "Emessa",
        "SCADUTA": "Scaduta",
        "ANNULLATA": "Annullata",
        "BOZZA": "Bozza",
    }.get(status.upper(), status or "Non indicato")


def _sdi_channel_configured(config: dict[str, Any] | None) -> bool:
    if not isinstance(config, dict):
        return False
    return any(_text(config.get(key)) for key in SDI_CHANNEL_CONFIG_KEYS)


def _sdi_status_payload(parcella: Any) -> dict[str, Any]:
    if _is_proforma(parcella):
        return {
            "sdiState": "",
            "sdiStateLabel": "",
            "sdiStateTone": "neutral",
            "sdiStatusMessage": "XML e invio SdI saranno disponibili dopo la conferma della proforma.",
            "sdiIdentifier": "",
            "sdiChannel": "",
            "sdiSentAt": "",
            "sdiSentLabel": "",
            "sdiOutcomeAt": "",
            "sdiOutcomeLabel": "",
            "sdiReceipt": "",
            "sdiNote": "",
        }
    raw_status = _text(getattr(parcella, "sdi_stato", "")).upper()
    label, tone, message = SDI_STATUS_LABELS.get(raw_status, (raw_status or "Da registrare", "neutral", "Stato SdI da verificare."))
    return {
        "sdiState": raw_status,
        "sdiStateLabel": label,
        "sdiStateTone": tone,
        "sdiStatusMessage": message,
        "sdiIdentifier": _text(getattr(parcella, "sdi_identificativo", "")),
        "sdiChannel": _text(getattr(parcella, "sdi_canale", "")),
        "sdiSentAt": _text(getattr(parcella, "sdi_data_invio", "")),
        "sdiSentLabel": _date_label(getattr(parcella, "sdi_data_invio", "")),
        "sdiOutcomeAt": _text(getattr(parcella, "sdi_data_esito", "")),
        "sdiOutcomeLabel": _date_label(getattr(parcella, "sdi_data_esito", "")),
        "sdiReceipt": _text(getattr(parcella, "sdi_ricevuta", "")),
        "sdiNote": _text(getattr(parcella, "sdi_note", "")),
    }


def _document_payload(parcella: Any) -> dict[str, Any]:
    data = getattr(parcella, "dati_personalizzati", {}) or {}
    if not isinstance(data, dict):
        return {}
    document = data.get("document")
    return document if isinstance(document, dict) else {}


def _is_proforma(parcella: Any) -> bool:
    return _text(_document_payload(parcella).get("documento_operativo")).upper() == "PROFORMA"


def fattura_collegabile(parcella: Any) -> bool:
    if parcella is None or _is_proforma(parcella):
        return False
    documento = _document_payload(parcella)
    return (
        _enum(getattr(parcella, "stato", "")) in {"EMESSA", "PAGATA", "SCADUTA"}
        and _text(documento.get("documento_operativo")).upper() != "NOTA_CREDITO"
        and _text(documento.get("tipo_documento")).upper() != "TD04"
        and 1 <= len(_text(getattr(parcella, "numero", ""))) <= 20
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", _text(getattr(parcella, "data_emissione", ""))) is not None
    )


def _document_kind_label(parcella: Any) -> str:
    if _is_proforma(parcella):
        return "Proforma"
    document = _document_payload(parcella)
    return _text(document.get("tipo_documento_label")) or "Fattura"


def _metric(mid: str, label: str, value: Any, note: str, tone: str) -> dict[str, Any]:
    return {"id": mid, "label": label, "value": value, "note": note, "tone": tone}


def _item(iid: str, label: str, value: Any, note: str = "", tone: str = "neutral") -> dict[str, Any]:
    return {"id": iid, "label": label, "value": value, "note": note, "tone": tone}


def _section(sid: str, title: str, kind: str, items: list[dict[str, Any]], empty: str) -> dict[str, Any]:
    return {"id": sid, "title": title, "kind": kind, "items": items, "emptyMessage": empty}


def _action(aid: str, label: str, href: str, tone: str = "neutral") -> dict[str, Any]:
    return {"id": aid, "label": label, "href": href, "method": "GET", "tone": tone}


def _option(value: Any, label: str, description: str = "") -> dict[str, Any]:
    return {
        "value": _text(value),
        "label": label,
        "description": description,
        "enabled": True,
    }


def _safe_all(loader: Callable[[], Any], method: str, warnings: list[dict[str, str]], label: str) -> list[Any]:
    try:
        manager = loader()
        func = getattr(manager, method, None)
        if callable(func):
            return list(func())
    except Exception as exc:
        warnings.append({
            "code": f"{label}_non_disponibile",
            "message": f"Sorgente {label} non disponibile: {type(exc).__name__}.",
        })
    return []


def _can(user: Any, permission: str) -> bool:
    checker = getattr(user, "ha_permesso", None)
    return bool(user and callable(checker) and checker(permission))


def _client_label(cliente: Any) -> str:
    return (
        _text(getattr(cliente, "nome_completo", ""))
        or _text(getattr(cliente, "denominazione", ""))
        or _text(getattr(cliente, "nome", ""))
        or "Cliente non indicato"
    )


def _case_label(fascicolo: Any) -> str:
    title = _text(getattr(fascicolo, "titolo", "")) or _text(getattr(fascicolo, "oggetto", ""))
    rg = _case_rg_value(fascicolo)
    if title and rg:
        return f"{title} - RG {rg}"
    return title or rg or "Pratica senza titolo"


def _case_reference(fascicolo: Any, fallback_id: str = "") -> str:
    fid = _text(getattr(fascicolo, "id", "") or fallback_id)
    rg = _case_rg_value(fascicolo)
    title = _text(getattr(fascicolo, "titolo", "") or getattr(fascicolo, "oggetto", ""), limit=120)
    parts = [part for part in (fid, f"RG {rg}" if rg else "", title) if part]
    return " - ".join(parts)


def _case_rg_value(fascicolo: Any) -> str:
    full = _text(getattr(fascicolo, "rg_completo", ""))
    if full.casefold().startswith("rg "):
        full = full[3:].strip()
    if full:
        return full
    rg = _text(getattr(fascicolo, "numero_rg", ""))
    if rg.casefold().startswith("rg "):
        rg = rg[3:].strip()
    anno = _text(getattr(fascicolo, "anno_rg", ""))
    if rg and anno and "/" not in rg:
        return f"{rg}/{anno}"
    return rg


def _client_option(cliente: Any) -> dict[str, Any]:
    cid = _text(getattr(cliente, "id", ""))
    fiscal = _text(getattr(cliente, "codice_fiscale", "")) or _text(getattr(cliente, "partita_iva", ""))
    return {
        "id": cid,
        "value": cid,
        "label": _client_label(cliente),
        "description": fiscal,
    }


def _matter_option(fascicolo: Any) -> dict[str, Any]:
    fid = _text(getattr(fascicolo, "id", ""))
    return {
        "id": fid,
        "value": fid,
        "idCliente": _text(getattr(fascicolo, "id_cliente", "")),
        "label": _case_label(fascicolo),
        "description": _case_rg_value(fascicolo),
    }


def _digits(value: Any, *, limit: int | None = None) -> str:
    digits = "".join(ch for ch in _text(value) if ch.isdigit())
    return digits[:limit] if limit else digits


def _country_code(value: Any) -> str:
    raw = _text(value).upper()
    if not raw or raw in {"IT", "ITALIA"}:
        return "IT"
    return raw[:2] if len(raw) >= 2 else "IT"


@lru_cache(maxsize=512)
def _cap_from_comune(comune: str, provincia: str) -> str:
    if not comune:
        return ""
    try:
        from pct.territorio_italia import normalize_comune_key, search_comuni

        comune_key = normalize_comune_key(comune)
        province_key = _text(provincia, limit=2).upper()
        matches = search_comuni(comune, limit=20)
        exact = [
            item
            for item in matches
            if normalize_comune_key(item.nome) == comune_key
            and (not province_key or item.sigla_provincia.upper() == province_key)
        ]
        candidate = exact[0] if exact else next(
            (item for item in matches if not province_key or item.sigla_provincia.upper() == province_key),
            None,
        )
        return _text(candidate.cap[0], limit=5) if candidate and candidate.cap else ""
    except Exception:
        return ""


def _resolve_italian_cap(explicit: Any, address: Any, comune: Any, provincia: Any) -> str:
    cap = _digits(explicit, limit=5)
    if len(cap) == 5:
        return cap
    match = re.search(r"(?<!\d)(\d{5})(?!\d)", _text(address))
    if match:
        return match.group(1)
    return _cap_from_comune(_text(comune, limit=80), _text(provincia, limit=2).upper())


def _address_parts(value: Any) -> tuple[str, str, str, str]:
    if not value:
        return "", "", "", "IT"
    return (
        _text(getattr(value, "via", ""), limit=120),
        _text(getattr(value, "cap", ""), limit=5),
        _text(getattr(value, "comune", ""), limit=80),
        _text(getattr(value, "provincia", ""), limit=2).upper(),
    )


def _address_line(value: Any) -> str:
    if not value:
        return ""
    via = _text(getattr(value, "via", ""), limit=120)
    civico = _text(getattr(value, "civico", ""), limit=20)
    return " ".join(part for part in (via, civico) if part).strip()


def _client_address(cliente: Any) -> Any:
    tipo = _enum(getattr(cliente, "tipo", ""))
    if tipo == "PERSONA_GIURIDICA":
        return getattr(cliente, "indirizzo_sede_legale", None) or getattr(cliente, "indirizzo_domicilio", None)
    return getattr(cliente, "indirizzo_residenza", None) or getattr(cliente, "indirizzo_domicilio", None)


def _client_profile(cliente: Any) -> dict[str, Any]:
    recapiti = getattr(cliente, "recapiti", None)
    address = _client_address(cliente)
    via, cap, comune, provincia = _address_parts(address)
    cap = _resolve_italian_cap(cap, _text(str(address), limit=240) if address else via, comune, provincia)
    is_company = _enum(getattr(cliente, "tipo", "")) == "PERSONA_GIURIDICA"
    denominazione = _text(getattr(cliente, "ragione_sociale", ""), limit=80) if is_company else ""
    nome = _text(getattr(cliente, "nome", ""), limit=60)
    cognome = _text(getattr(cliente, "cognome", ""), limit=60)
    return {
        "id": _text(getattr(cliente, "id", "")),
        "partita_iva": _text(getattr(cliente, "partita_iva", ""), limit=16),
        "codice_fiscale": _text(getattr(cliente, "codice_fiscale", ""), limit=16),
        "nome_denominazione": denominazione or nome,
        "denominazione": denominazione,
        "nome": nome,
        "cognome": cognome,
        "indirizzo": _address_line(address),
        "indirizzo_completo": _text(str(address), limit=240) if address else "",
        "cap": cap,
        "citta": comune,
        "provincia": provincia,
        "nazione": _country_code(getattr(address, "nazione", "")),
        "pec": _text(getattr(recapiti, "pec", ""), limit=256),
        "email": _text(getattr(recapiti, "email", ""), limit=256),
        "telefono": _text(getattr(recapiti, "telefono", "") or getattr(recapiti, "cellulare", ""), limit=32),
    }


def _matter_profile(fascicolo: Any) -> dict[str, Any]:
    return {
        "id": _text(getattr(fascicolo, "id", "")),
        "titolo": _case_label(fascicolo),
        "numero_rg": _text(_case_rg_value(fascicolo), limit=80),
        "tribunale": _text(getattr(fascicolo, "tribunale", ""), limit=120),
        "giudice": _text(getattr(fascicolo, "giudice", ""), limit=120),
        "oggetto": _text(getattr(fascicolo, "oggetto", ""), limit=240),
    }


def _studio_profile(config: dict[str, Any] | None) -> dict[str, Any]:
    cfg = config or {}
    name = _text(cfg.get("STUDIO_NOME"), limit=80)
    avvocato = _text(cfg.get("STUDIO_AVVOCATO"), limit=120)
    first_name = ""
    last_name = ""
    if avvocato:
        raw_parts = [part for part in avvocato.replace(",", " ").split() if part]
        title_tokens = {
            "avv",
            "avv.",
            "avvocato",
            "avvocata",
            "studio",
            "associato",
            "associati",
        }
        parts = [part for part in raw_parts if part.casefold() not in title_tokens]
        if len(parts) >= 2:
            first_name = " ".join(parts[:-1])[:60]
            last_name = parts[-1][:60]
        elif parts:
            first_name = parts[0][:60]
    city = _text(cfg.get("STUDIO_CITY"), limit=80)
    province = _text(cfg.get("STUDIO_PROVINCE"), limit=2).upper()
    indirizzo = _text(cfg.get("STUDIO_INDIRIZZO_VIA") or cfg.get("STUDIO_INDIRIZZO"), limit=120)
    cap = _resolve_italian_cap(cfg.get("STUDIO_CAP"), indirizzo, city, province)
    from pct.studio_address import compose_studio_address

    indirizzo_completo = _text(cfg.get("STUDIO_INDIRIZZO_COMPLETO"), limit=240) or compose_studio_address(
        indirizzo=indirizzo,
        cap=cap,
        city=city,
        province=province,
    )
    uses_denominazione = bool(name)
    return {
        "nome_denominazione": name if uses_denominazione else (first_name or avvocato or "Studio legale"),
        "denominazione": name if uses_denominazione else "",
        "nome": "" if uses_denominazione else first_name,
        "cognome": "" if uses_denominazione else last_name,
        "indirizzo": indirizzo,
        "indirizzo_completo": indirizzo_completo,
        "cap": cap,
        "citta": city,
        "provincia": province,
        "partita_iva": _text(cfg.get("STUDIO_PIVA"), limit=16),
        "codice_fiscale": _text(cfg.get("STUDIO_CF"), limit=16),
        "telefono": _text(cfg.get("STUDIO_TELEFONO"), limit=32),
        "email": _text(cfg.get("STUDIO_EMAIL"), limit=256),
        "iban": _text(cfg.get("STUDIO_IBAN"), limit=34),
        "istituto_finanziario": _text(cfg.get("STUDIO_BANCA"), limit=120),
        "bic_swift": _text(cfg.get("STUDIO_BIC_SWIFT"), limit=11).upper(),
        "beneficiario": _text(cfg.get("STUDIO_BENEFICIARIO"), limit=120) or name or avvocato,
    }


def _suggest_submission_code(number: str) -> str:
    if not number:
        return ""
    from pct.fattura_pa import progressivo_file_fattura_pa
    return progressivo_file_fattura_pa(number)


def _deep_text_map(value: Any, *, limit: int = 256) -> Any:
    if isinstance(value, dict):
        return {str(key): _deep_text_map(raw, limit=limit) for key, raw in value.items()}
    if isinstance(value, list):
        return [_deep_text_map(raw, limit=limit) for raw in value]
    if isinstance(value, bool):
        return value
    if value is None:
        return ""
    return _text(value, limit=limit)


def _default_personalized_data(
    *,
    config: dict[str, Any] | None,
    cliente: Any | None,
    fascicolo: Any | None,
    defaults: dict[str, Any],
    next_number: str,
) -> dict[str, Any]:
    studio = _studio_profile(config)
    recipient = _client_profile(cliente) if cliente else {
        "id": "",
        "partita_iva": "",
        "codice_fiscale": "",
        "nome_denominazione": "",
        "denominazione": "",
        "nome": "",
        "cognome": "",
        "indirizzo": "",
        "indirizzo_completo": "",
        "cap": "",
        "citta": "",
        "provincia": "",
        "nazione": "IT",
        "pec": "",
        "email": "",
        "telefono": "",
    }
    fascicolo_label = _case_label(fascicolo) if fascicolo else ""
    causale = _text(defaults.get("note"), limit=2000) or fascicolo_label
    regime = _text(defaults.get("regime_fiscale")).upper() or "RF01"
    regime_labels = {"RF01": "Regime ordinario", "RF02": "Contribuenti minimi", "RF19": "Regime forfettario"}
    payment_method = _text(defaults.get("metodo_pagamento")) or "Bonifico"
    payment_codes = {
        "Bonifico": "MP05",
        "Contanti": "MP01",
        "Assegno": "MP02",
        "Carta di credito": "MP08",
        "PayPal": "MP08",
    }
    payment_code = payment_codes.get(payment_method, "MP05")
    return {
        "transmission": {
            "identificativo_fiscale": studio.get("codice_fiscale") or studio.get("partita_iva") or "",
            "codice_invio": _suggest_submission_code(next_number),
            "telefono": studio.get("telefono", ""),
            "email": studio.get("email", ""),
        },
        "studio": studio,
        "recipient": {
            **recipient,
            "codice_destinatario": "0000000",
        },
        "document": {
            "tipo_documento": "TD01",
            "tipo_documento_label": "Fattura",
            "documento_operativo": "FATTURA",
            "numero_documento": next_number,
            "data_documento": defaults.get("data_emissione", ""),
            "causale_oggetto": causale,
            "regime_fiscale": regime,
            "regime_fiscale_label": regime_labels.get(regime, "Regime ordinario"),
            "esigibilita_iva": "I",
            "esigibilita_iva_label": "Immediata",
            "cassa_previdenziale": "TC01",
            "cassa_previdenziale_label": "Avvocati",
            "percentuale_spese_generali": _text(defaults.get("percentuale_spese_generali")),
            "aliquota_iva": _text(defaults.get("aliquota_iva") or "22"),
            "fascicolo_label": fascicolo_label,
        },
        "payment": {
            "modalita_pagamento": payment_code,
            "modalita_pagamento_label": payment_method,
            "modalita_pagamento_codice": payment_code,
            "beneficiario": studio.get("beneficiario") or studio.get("nome_denominazione", ""),
            "istituto_finanziario": studio.get("istituto_finanziario", ""),
            "iban": studio.get("iban", ""),
            "bic_swift": studio.get("bic_swift", ""),
            "data_decorrenza": defaults.get("data_scadenza", ""),
            "giorni_termini": _text(defaults.get("giorni_scadenza")),
            "importo_pagamento": "",
        },
    }


FILTRI_ARCHIVIO_FATTURAZIONE = ("id_cliente", "id_fascicolo", "anno_documenti", "data_da", "data_a", "stato", "tipo_documento")


def href_export_fatturazione(filtri: dict[str, Any]) -> str:
    query = urlencode({chiave: filtri[chiave] for chiave in FILTRI_ARCHIVIO_FATTURAZIONE if filtri.get(chiave)})
    return "/export/fatturazione.csv" + ("?" + query if query else "")


def filtra_documenti_archivio(parcelle: list[Any], filtri: dict[str, Any]) -> list[Any]:
    cliente = _text(filtri.get("id_cliente"))
    fascicolo = _text(filtri.get("id_fascicolo") or filtri.get("fascicolo"))
    anno = _text(filtri.get("anno_documenti"))
    stato = _text(filtri.get("stato")).upper()
    tipo = _text(filtri.get("tipo_documento")).lower()
    dal = _text(filtri.get("data_da"))
    al = _text(filtri.get("data_a"))
    return [
        item for item in parcelle
        if (not cliente or _text(getattr(item, "id_cliente", "")) == cliente)
        and (not fascicolo or _text(getattr(item, "id_fascicolo", "")) == fascicolo)
        and (not anno or _text(getattr(item, "data_emissione", ""))[:4] == anno)
        and (not dal or _text(getattr(item, "data_emissione", ""))[:10] >= dal)
        and (not al or _text(getattr(item, "data_emissione", ""))[:10] <= al)
        and (not stato or _enum(getattr(item, "stato", "")) == stato)
        and (not tipo or tipo in {"fattura", "proforma"} and _is_proforma(item) == (tipo == "proforma"))
    ]


def documenti_archivio_visibili(parcelle, filtri, *, clienti, carica_fascicolo):
    richiesto = _text(filtri.get("id_fascicolo"))
    fascicoli = {}
    documenti = []
    for documento in filtra_documenti_archivio(parcelle, filtri):
        if documento.id_cliente and documento.id_cliente not in clienti:
            continue
        fid = documento.id_fascicolo
        if richiesto and fid != richiesto:
            continue
        if fid:
            if carica_fascicolo is None:
                continue
            if fid not in fascicoli:
                fascicoli[fid] = carica_fascicolo(fid)
            fascicolo = fascicoli[fid]
            if not fascicolo or (fascicolo.id_cliente and fascicolo.id_cliente != documento.id_cliente):
                continue
        documenti.append(documento)
    return documenti, fascicoli


def _invoice_record(parcella: Any, clienti: dict[str, Any], fascicoli: dict[str, Any]) -> dict[str, Any]:
    pid = _text(getattr(parcella, "id", ""))
    status = _enum(getattr(parcella, "stato", ""))
    id_cliente = _text(getattr(parcella, "id_cliente", ""))
    id_fascicolo = _text(getattr(parcella, "id_fascicolo", ""))
    fascicolo = fascicoli.get(id_fascicolo)
    record = {
        "id": pid,
        "revision": parcella_revision(parcella) if callable(getattr(parcella, "to_dict", None)) else "",
        "number": _text(getattr(parcella, "numero_visibile", "") or getattr(parcella, "numero", "")) or pid,
        "customerName": _client_label(clienti.get(id_cliente)),
        "caseId": id_fascicolo,
        "caseReference": _case_reference(fascicolo, id_fascicolo) if id_fascicolo else "",
        "caseRg": _case_rg_value(fascicolo) if fascicolo else "",
        "caseTitle": _case_label(fascicolo) if id_fascicolo and fascicolo else "",
        "amountDisplay": _money(getattr(parcella, "totale", 0)),
        "issuedAt": _date_label(getattr(parcella, "data_emissione", "")),
        "dueAt": _date_label(getattr(parcella, "data_scadenza", "")),
        "paidAt": _date_label(getattr(parcella, "data_pagamento", "")),
        "state": status,
        "stateLabel": _status_label(status),
        "stateTone": _status_tone(status),
        "isProforma": _is_proforma(parcella),
        "documentKindLabel": _document_kind_label(parcella),
        "proformaSourceLabel": _PROFORMA_SOURCE_LABELS.get(_text(getattr(parcella, "origine", "")), ""),
        "paymentMethod": _text(getattr(parcella, "metodo_pagamento", "")),
        "bankTransferReceived": False,
        "detailHref": f"/fatturazione?id_documento={pid}" if pid else "",
        "pdfHref": f"/fatturazione/{pid}/pdf" if pid else "",
        "xmlHref": f"/fatturazione/{pid}/xml" if pid and not _is_proforma(parcella) else "",
    }
    balance = getattr(parcella, '_incassi_projection', None)
    if isinstance(balance, dict):
        record['bankTransferReceived'] = balance['status'] in {'OPEN', 'PARTIAL', 'PAID'} and any(
            row['direction'] == 1 and row['method'] == 'banca' and not row['reversed']
            for row in balance['receipts'])
        record.update(receiptStatus=balance['status'],
            receivedDisplay='Da riscontrare' if balance['paid_cents'] is None else _money(balance['paid_cents'] / 100),
            residualDisplay='Da riscontrare' if balance['residual_cents'] is None else _money(balance['residual_cents'] / 100))
    record.update(_sdi_status_payload(parcella))
    return record


def _created_item(parcella: Any) -> dict[str, Any]:
    pid = _text(getattr(parcella, "id", ""))
    status = _enum(getattr(parcella, "stato", ""))
    item = {
        "id": pid,
        "revision": parcella_revision(parcella) if callable(getattr(parcella, "to_dict", None)) else "",
        "number": _text(getattr(parcella, "numero_visibile", "") or getattr(parcella, "numero", "")) or pid,
        "amountDisplay": _money(getattr(parcella, "totale", 0)),
        "issuedAt": _date_label(getattr(parcella, "data_emissione", "")),
        "dueAt": _date_label(getattr(parcella, "data_scadenza", "")),
        "state": status,
        "stateLabel": _status_label(status),
        "stateTone": _status_tone(status),
        "isProforma": _is_proforma(parcella),
        "documentKindLabel": _document_kind_label(parcella),
    }
    item.update(_sdi_status_payload(parcella))
    return item


def _technical_archive_writes() -> str:
    return "legacy_" + "routes"


def _contracts(route: str) -> dict[str, Any]:
    if route == "/fatturazione/nuova":
        return {
            "mock_fallback": False,
            "writes": "json_api",
            "route_owner": "react_shell",
            "operational": True,
            "canonical_calculation": "backend",
            "legacy_contract": "artifacts/react-migration/legacy-contracts/fatturazione__nuova.json",
        }
    return {
        "mock_fallback": False,
        "writes": "json_api",
        "route_owner": "react_shell",
        "operational": True,
        "canonical_calculation": "backend",
        "document_generation": "backend_legacy",
        "legacy_contract": "artifacts/react-migration/legacy-contracts/fatturazione.json",
    }


def _hidden_defaults(query: dict[str, Any] | None, preventivo: Any | None) -> dict[str, str]:
    args = query or {}
    hidden = {
        "id_fattura_collegata": _text(args.get("id_fattura_collegata")),
        "revisione_fattura_collegata": _text(args.get("revisione_fattura_collegata")),
        "from_cliente": _text(args.get("from_cliente")),
        "origine": _text(args.get("origine")) or ("preventivo" if preventivo else ""),
        "id_preventivo": _text(args.get("id_preventivo") or getattr(preventivo, "id", "")),
        "id_pratica": _text(args.get("id_pratica") or getattr(preventivo, "id_pratica", "")),
        "area_pratica": _text(args.get("area_pratica") or getattr(preventivo, "area_pratica", "")),
        "procedura_operativa_codice": _text(args.get("procedura_operativa_codice")),
        "tipo_compenso": _text(args.get("tipo_compenso") or getattr(preventivo, "tipo_compenso", "")),
        "tipo_procedimento": _text(args.get("tipo_procedimento") or getattr(preventivo, "tipo_procedimento", "")),
        "valore_controversia": _text(args.get("valore_controversia") or getattr(preventivo, "valore_controversia", "")),
        "complessita": _text(args.get("complessita") or getattr(preventivo, "complessita", "")),
        "log_calcolo": _text(args.get("log_calcolo") or getattr(preventivo, "log_calcolo", "")),
    }
    return {key: value for key, value in hidden.items() if value}


def _initial_voices(query: dict[str, Any] | None) -> list[dict[str, str]]:
    args = query or {}
    raw_rows = _text(args.get("voci_json"))
    rows: list[dict[str, str]] = []
    if raw_rows:
        try:
            parsed = json.loads(raw_rows)
        except (TypeError, ValueError, json.JSONDecodeError):
            parsed = []
        if isinstance(parsed, list):
            for item in parsed:
                if not isinstance(item, dict):
                    continue
                description = _text(item.get("descrizione"), limit=240)
                if not description:
                    continue
                rows.append({
                    "descrizione": description,
                    "quantita": _text(item.get("quantita")) or "1",
                    "prezzo_unitario": _text(item.get("prezzo_unitario") or item.get("importo")),
                    "tipo": _text(item.get("tipo")) or "ONORARIO",
                })
    if rows:
        return rows
    return [{
        "descrizione": _text(args.get("descrizione"), limit=240),
        "quantita": _text(args.get("quantita")) or "1",
        "prezzo_unitario": _text(args.get("importo")),
        "tipo": _text(args.get("tipo")) or "ONORARIO",
    }]


def _bool_from_query(args: dict[str, Any], name: str, default: bool) -> bool:
    if name not in args:
        return default
    return _text(args.get(name)).lower() not in {"0", "false", "no", "off"}


def _get_preventivo(get_preventivi: Callable[[], Any] | None, query: dict[str, Any] | None) -> Any | None:
    if not get_preventivi:
        return None
    preventivo_id = _text((query or {}).get("id_preventivo"))
    if not preventivo_id:
        return None
    try:
        manager = get_preventivi()
        getter = getattr(manager, "get_preventivo", None)
        if callable(getter):
            return getter(preventivo_id)
    except Exception:
        return None
    return None


def _voci_da_preventivo(preventivo: Any) -> list[dict[str, str]]:
    from pct.preventivi import TipoVoce

    return [
        {"descrizione": voce.descrizione, "quantita": "1",
         "prezzo_unitario": f"{voce.importo:.2f}", "tipo": "ONORARIO" if voce.tipo == TipoVoce.ONORARIO else "SPESE"}
        for voce in preventivo.voci
    ]


def _new_form_payload(
    *,
    clienti: list[Any],
    fascicoli: list[Any],
    query: dict[str, Any] | None,
    preventivo: Any | None,
    current_user: Any,
    config: dict[str, Any] | None,
    next_number: str,
) -> dict[str, Any]:
    args = query or {}
    billing_defaults = dict((config or {}).get("FATTURAZIONE_DEFAULTS") or {})
    today = date.today()
    try:
        due_days = min(max(int(billing_defaults.get("giorni_scadenza", 30)), 0), 365)
    except (TypeError, ValueError):
        due_days = 30
    due = today + timedelta(days=due_days)
    id_cliente = _text(getattr(preventivo, "id_cliente", "") if preventivo else args.get("id_cliente") or args.get("from_cliente"))
    id_fascicolo = _text(getattr(preventivo, "id_fascicolo", "") if preventivo else args.get("id_fascicolo"))
    clienti_map = {_text(getattr(cliente, "id", "")): cliente for cliente in clienti}
    fascicoli_map = {_text(getattr(fascicolo, "id", "")): fascicolo for fascicolo in fascicoli}
    defaults = {
        "id_cliente": id_cliente,
        "id_fascicolo": id_fascicolo,
        "data_emissione": today.isoformat(),
        "data_scadenza": due.isoformat(),
        "note": _text(args.get("note") or getattr(preventivo, "note", ""), limit=2000),
        "voci": (_voci_da_preventivo(preventivo) if preventivo else []) or _initial_voices(query),
        "opzioni_fiscali": {
            "applica_iva": _bool_from_query(args, "applica_iva", getattr(preventivo, "applica_iva", billing_defaults.get("applica_iva", True))),
            "applica_cassa": _bool_from_query(args, "applica_cassa", getattr(preventivo, "applica_cassa", billing_defaults.get("applica_cassa", True))),
            "applica_ritenuta": _bool_from_query(args, "applica_ritenuta", bool(billing_defaults.get("applica_ritenuta", False))),
            "applica_bollo": _bool_from_query(args, "applica_bollo", bool(billing_defaults.get("applica_bollo", False))),
        },
        "percentuale_spese_generali": _text(args.get("percentuale_spese_generali") or billing_defaults.get("percentuale_spese_generali") or "0", limit=6),
        "metodo_pagamento": _text(args.get("metodo_pagamento") or billing_defaults.get("metodo_pagamento") or "Bonifico", limit=60),
        "regime_fiscale": _text(billing_defaults.get("regime_fiscale") or "RF01", limit=8).upper(),
        "giorni_scadenza": str(due_days),
        "hidden": _hidden_defaults(query, preventivo),
    }
    defaults["dati_personalizzati"] = _default_personalized_data(
        config=config,
        cliente=clienti_map.get(id_cliente),
        fascicolo=fascicoli_map.get(id_fascicolo),
        defaults=defaults,
        next_number=next_number,
    )
    requested_operation = _text(args.get("documento_operativo"), limit=24).upper()
    operation_was_requested = requested_operation in {"PROFORMA", "FATTURA", "NOTA_CREDITO"}
    if not operation_was_requested:
        requested_operation = "FATTURA"
    operation_types = {
        "PROFORMA": ("TD01", "Proforma"),
        "FATTURA": ("TD01", "Fattura"),
        "NOTA_CREDITO": ("TD04", "Nota di credito"),
    }
    document = defaults["dati_personalizzati"]["document"]
    document["documento_operativo"] = requested_operation
    document["tipo_documento"], document["tipo_documento_label"] = operation_types[requested_operation]
    operation_label = operation_types[requested_operation][1]
    return {
        "id": "nuova_parcella",
        "title": f"Nuova {operation_label.lower()}" if operation_was_requested else "Nuovo documento economico",
        "description": "Proforma, fattura e nota di credito usano i dati dello studio autenticato e del cliente selezionato.",
        "readHref": "/api/v1/ui/fatturazione/nuova",
        "saveHref": "/api/v1/ui/fatturazione/nuova",
        "submitLabel": f"Crea {operation_label.lower()}" if operation_was_requested else "Crea parcella",
        "enabled": _can(current_user, "fatturazione.scrivi"),
        "defaults": defaults,
        "hidden": defaults["hidden"],
    }


def _fiscal_options(defaults: dict[str, Any]) -> list[dict[str, Any]]:
    opts = defaults.get("opzioni_fiscali", {}) if isinstance(defaults, dict) else {}
    labels = {
        "applica_cassa": "Cassa Forense",
        "applica_iva": "IVA",
        "applica_ritenuta": "Ritenuta d'acconto",
        "applica_bollo": "Bollo",
    }
    return [
        {
            "name": name,
            "label": label,
            "default": bool(opts.get(name)),
            "description": "Opzione usata dai servizi per il calcolo definitivo.",
        }
        for name, label in labels.items()
    ]


def _actions_for(route: str, current_user: Any, query: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if route == "/fatturazione/nuova":
        return [
            {"id": "save", "label": "Crea documento", "href": "/api/v1/ui/fatturazione/nuova", "method": "POST", "tone": "primary", "enabled": _can(current_user, "fatturazione.scrivi")},
            {"id": "archive", "label": "Archivio fatturazione", "href": "/fatturazione", "method": "GET", "tone": "neutral", "enabled": True},
        ]
    return [
        _action("nuova", "Nuova proforma", "/fatturazione/nuova?documento_operativo=PROFORMA", "primary"),
        _action("export", "Esporta CSV", href_export_fatturazione(query or {}), "neutral"),
    ]


def _filtro_fascicolo(query: dict[str, Any], fascicoli: dict[str, Any]) -> dict[str, str] | None:
    """Il filtro «solo questo fascicolo» richiesto con ``?id_fascicolo=``: vale solo per un fascicolo dello studio."""
    richiesto = _text(query.get("id_fascicolo") or query.get("fascicolo"))
    fascicolo = fascicoli.get(richiesto) if richiesto else None
    if fascicolo is None:
        return None
    return {"id": richiesto, "etichetta": _case_label(fascicolo) or richiesto, "rimuoviHref": "/fatturazione"}


def build_react_fatturazione_payload(
    *,
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    get_preventivi: Callable[[], Any] | None = None,
    current_user: Any = None,
    query: dict[str, Any] | None = None,
    route: str = "/fatturazione",
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    warnings: list[dict[str, str]] = [
        {
            "code": "documenti_presidiati",
            "message": "PDF, XML ed export restano nei percorsi auditabili; stato e dettaglio sintetico sono consultabili dalla pagina.",
        },
        {
            "code": "calcolo_presidiato",
            "message": "La pagina non determina totali fiscali definitivi: il risultato finale resta nel modulo fatturazione.",
        },
    ]
    if route == "/fatturazione/nuova" and not _can(current_user, "fatturazione.scrivi"):
        warnings.append({
            "code": "permesso_creazione_mancante",
            "message": "L'utente corrente può consultare la pagina ma non creare parcelle.",
        })

    raw_query = query if isinstance(query, dict) else {}
    try:
        anno = int(_text(raw_query.get("anno") or raw_query.get("year")) or date.today().year)
    except ValueError:
        anno = date.today().year
        warnings.append({"code": "anno_non_valido", "message": "Anno fatturazione non valido: uso l'anno corrente."})
    if anno < 2000 or anno > 2100:
        anno = date.today().year
        warnings.append({"code": "anno_non_valido", "message": "Anno fatturazione fuori intervallo: uso l'anno corrente."})
    stats: dict[str, Any] = {}
    financial_available = True
    parcelle: list[Any] = []
    next_number = f"{anno}/001"
    numbering: dict[str, Any] = {
        "anno": anno,
        "ultimoNumeroConfigurato": 0,
        "ultimoNumeroEsistente": 0,
        "prossimoNumero": next_number,
        "updatedAt": "",
        "updatedBy": "",
    }
    try:
        manager = get_fatturazione()
        parcelle = list(manager.tutte()) if callable(getattr(manager, "tutte", None)) else []
        stats = manager.statistiche(anno) if callable(getattr(manager, "statistiche", None)) else {}
        crediti = manager.crediti_aperti() if callable(getattr(manager, "crediti_aperti", None)) else {}
        if crediti:
            # I crediti aperti non si azzerano col cambio d'anno: stessa misura di Panoramica e Incassi.
            stats = {**stats, "da_incassare": crediti.get("non_scaduto", 0), "scaduto": crediti.get("scaduto", 0)}
        numbering_loader = getattr(manager, "carica_numerazione", None)
        if callable(numbering_loader):
            loaded_numbering = numbering_loader(anno)
            if isinstance(loaded_numbering, dict):
                numbering.update(loaded_numbering)
                next_number = _text(numbering.get("prossimoNumero")) or next_number
        else:
            next_builder = getattr(manager, "_prossimo_numero", None)
            if callable(next_builder):
                next_number = _text(next_builder(anno))
                numbering["prossimoNumero"] = next_number
    except Exception as exc:
        financial_available = False
        warnings.append({
            "code": "fatturazione_non_disponibile",
            "message": f"Archivio fatturazione non disponibile: {type(exc).__name__}.",
        })

    clienti_list = _safe_all(get_clienti, "tutti", warnings, "clienti")
    fascicoli_list = _safe_all(get_fascicoli, "tutti", warnings, "fascicoli")
    preventivo = _get_preventivo(get_preventivi, query)
    clienti = {_text(getattr(cliente, "id", "")): cliente for cliente in clienti_list}
    fascicoli = {_text(getattr(fascicolo, "id", "")): fascicolo for fascicolo in fascicoli_list}
    studio = _studio_profile(config)
    if not (studio.get("partita_iva") or studio.get("codice_fiscale")):
        warnings.append({
            "code": "studio_fiscale_incompleto",
            "message": "Completa partita IVA o codice fiscale dello studio per avere la precompilazione completa del documento.",
        })
    sdi_configured = _sdi_channel_configured(config)
    if not sdi_configured:
        warnings.append({
            "code": "sdi_canale_non_configurato",
            "message": (
                "Invio automatico SdI non configurato: IUSENTRA prepara XML FatturaPA e registra identificativo/esiti; "
                "la trasmissione deve avvenire tramite portale, canale accreditato o intermediario."
            ),
        })
    records = []
    archivio = filtra_documenti_archivio(parcelle, raw_query) if route == "/fatturazione" else parcelle
    for item in archivio:
        record = _invoice_record(item, clienti, fascicoli)
        status = record["state"]
        same_year = _text(getattr(item, "data_emissione", "")).startswith(str(anno))
        memberships = []
        if same_year and status not in {"BOZZA", "ANNULLATA"}:
            memberships.append("fatturato")
        from pct.parcella_incassi_views import invoice_cash_year
        if invoice_cash_year(item, anno):
            memberships.append("incassato")
        if status == "EMESSA":
            memberships.append("da_incassare")
        if status == "SCADUTA":
            memberships.append("scaduto")
        record["metricFilters"] = memberships
        records.append(record)
    filtro_fascicolo = _filtro_fascicolo(raw_query, fascicoli) if route == "/fatturazione" else None
    if filtro_fascicolo:
        warnings.append({"code": "filtro_fascicolo", "message": (
            f"Sono mostrati solo i documenti economici del fascicolo {filtro_fascicolo['etichetta']}: "
            "i totali in alto restano quelli dello studio.")})
    if route == "/fatturazione" and (raw_query.get("id_fascicolo") or raw_query.get("fascicolo")) and not filtro_fascicolo:
        warnings.append({"code": "filtro_documenti", "message": "Il riferimento al fascicolo non è presente nell’elenco corrente."})
    if route == "/fatturazione" and any(raw_query.get(chiave) for chiave in FILTRI_ARCHIVIO_FATTURAZIONE if chiave != "id_fascicolo"):
        warnings.append({"code": "filtro_documenti", "message": "Elenco filtrato dalla richiesta. I totali in alto restano quelli dello studio."})
    state_items: list[dict[str, Any]] = []
    for code in ("BOZZA", "EMESSA", "PAGATA", "SCADUTA", "ANNULLATA"):
        count = len([record for record in records if record["state"] == code])
        state_items.append(_item(code.lower(), _status_label(code), count, "Conteggio archivio corrente", _status_tone(code)))

    if route == "/fatturazione/nuova" and raw_query.get("id_fattura_collegata"):
        origine_id = _text(raw_query["id_fattura_collegata"])
        origine = next((p for p in parcelle if _text(getattr(p, "id", "")) == origine_id), None)
        if fattura_collegabile(origine) and _text(raw_query.get("revisione_fattura_collegata")) == parcella_revision(origine):
            query = {
                **raw_query, "documento_operativo": "NOTA_CREDITO", "id_cliente": origine.id_cliente,
                "id_fascicolo": origine.id_fascicolo or "",
                "note": f"Riferimento fattura {origine.numero} del {_date_label(origine.data_emissione)}",
            }
    form = _new_form_payload(
        clienti=clienti_list,
        fascicoli=fascicoli_list,
        query=query,
        preventivo=preventivo,
        current_user=current_user,
        config=config,
        next_number=next_number,
    )
    defaults = form["defaults"]
    payload = {
        "ok": True,
        "source": "repository_reali",
        "generated_at": _iso_now(),
        "contracts": _contracts(route),
        "form": form,
        "clients": [_client_option(cliente) for cliente in clienti_list],
        "matters": [_matter_option(fascicolo) for fascicolo in fascicoli_list],
        "clientProfiles": {cid: _client_profile(cliente) for cid, cliente in clienti.items() if cid},
        "matterProfiles": {fid: _matter_profile(fascicolo) for fid, fascicolo in fascicoli.items() if fid},
        "studioProfile": studio,
        "officialSources": list(FATTURAPA_OFFICIAL_SOURCES),
        "sdiWorkflow": list(SDI_WORKFLOW),
        "sdiChannel": {
            "configured": sdi_configured,
            "label": "Canale SdI configurato" if sdi_configured else "Canale SdI non configurato",
            "message": (
                "Invio automatico disponibile solo con configurazione reale di canale/intermediario."
                if sdi_configured
                else "Il software non invia al Sistema di Interscambio senza canale accreditato o intermediario configurato."
            ),
        },
        "nextNumber": next_number,
        "numbering": numbering,
        "defaults": defaults,
        "fiscal_options": _fiscal_options(defaults),
        "actions": _actions_for(route, current_user, raw_query),
        "warnings": warnings,
        "metrics": [
            _metric("fatturato", "Fatturato anno", _money(stats.get("fatturato_lordo", 0)) if financial_available else "Da riscontrare", f"Anno {stats.get('anno', anno)}", "primary"),
            _metric("incassato", "Incassato", _money(stats.get("incassato", 0)) if financial_available else "Da riscontrare", f"Incassi registrati nel {stats.get('anno', anno)}", "success"),
            _metric("da_incassare", "Da incassare", _money(stats.get("da_incassare", 0)) if financial_available else "Da riscontrare", "Parcelle emesse, non ancora scadute (tutti gli anni)", "warning"),
            _metric("scaduto", "Scaduto", _money(stats.get("scaduto", 0)) if financial_available else "Da riscontrare", "Parcelle scadute e non pagate (tutti gli anni)", "danger" if stats.get("scaduto", 0) else "neutral"),
        ],
        "sections": [
            _section("stati", "Stato parcelle", "distribution", state_items, "Nessuna parcella nell'archivio."),
            _section(
                "funzioni_presidiate",
                "Funzioni conservate",
                "presidi",
                [
                    _item("dettaglio", "Dettaglio parcella", "consultabile", "Sintesi sicura letta dal servizio", "info"),
                    _item("pdf", "PDF", "presidiato", "Generazione e download restano nel percorso dedicato", "warning"),
                    _item("xml", "XML FatturaPA", "presidiato", "Produzione XML nel percorso dedicato", "warning"),
                    _item("export", "Export CSV", "presidiato", "Download servito dal percorso di esportazione", "warning"),
                ],
                "Nessuna funzione presidiata rilevata.",
            ),
            _section(
                "sdi_monitoraggio",
                "Invio e monitoraggio SdI",
                "presidio fonte ufficiale",
                [
                    _item("canale", "Canale SdI", "configurato" if sdi_configured else "da configurare", "Invio automatico solo con canale accreditato o intermediario", "success" if sdi_configured else "warning"),
                    _item("xml", "XML FatturaPA", "preparabile", "Formato verificato su specifiche FatturaPA salvate", "info"),
                    _item("ricevute", "Ricevute SdI", "da registrare", "Scarto, consegna o impossibilità di recapito governano lo stato fiscale", "warning"),
                ],
                "Nessun presidio SdI disponibile.",
            ),
        ],
        "records": records,
        "documents": records,
        "filtroFascicolo": filtro_fascicolo,
        "statuses": [
            {"value": code, "label": _status_label(code), "tone": _status_tone(code)}
            for code in ("BOZZA", "EMESSA", "PAGATA", "SCADUTA", "ANNULLATA")
        ],
        "permissions": {
            "canCreate": _can(current_user, "fatturazione.scrivi"),
            "canUpdateStatus": _can(current_user, "fatturazione.scrivi"),
            "canConfigureNumbering": _can(current_user, "fatturazione.scrivi"),
            "canArchive": False,
            "canCancel": _can(current_user, "fatturazione.scrivi"),
            "canMarkPaid": _can(current_user, "fatturazione.scrivi"),
            "canDownloadPdf": True,
            "canDownloadXml": True,
            "canExport": True,
        },
        "forms": [form],
    }
    return payload


def _error_contract(route: str) -> dict[str, Any]:
    return _contracts(route)


def build_react_fatturazione_error_payload(
    message: str = "Fatturazione non disponibile.",
    *,
    route: str = "/fatturazione",
) -> dict[str, Any]:
    form = _new_form_payload(clienti=[], fascicoli=[], query={}, preventivo=None, current_user=None, config=None, next_number="")
    return {
        "ok": False,
        "source": "errore_controllato",
        "generated_at": _iso_now(),
        "contracts": _error_contract(route),
        "form": form,
        "clients": [],
        "matters": [],
        "officialSources": list(FATTURAPA_OFFICIAL_SOURCES),
        "sdiWorkflow": list(SDI_WORKFLOW),
        "sdiChannel": {
            "configured": False,
            "label": "Canale SdI non configurato",
            "message": "Invio automatico disponibile solo con canale accreditato o intermediario configurato.",
        },
        "numbering": {
            "anno": date.today().year,
            "ultimoNumeroConfigurato": 0,
            "ultimoNumeroEsistente": 0,
            "prossimoNumero": "",
            "updatedAt": "",
            "updatedBy": "",
        },
        "defaults": form["defaults"],
        "fiscal_options": _fiscal_options(form["defaults"]),
        "metrics": [],
        "sections": [],
        "records": [],
        "actions": _actions_for(route, None),
        "forms": [],
        "warnings": [{"code": "fatturazione_errore_controllato", "message": message}],
    }


def update_react_fatturazione_numbering(
    *,
    get_fatturazione: Callable[[], Any],
    current_user: Any,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {
            "ok": False,
            "message": "Permesso fatturazione.scrivi richiesto.",
            "errors": {"permission": "Operazione non autorizzata."},
            "numbering": None,
        }, 403
    errors: dict[str, str] = {}
    try:
        anno = int(_text(payload.get("anno") or payload.get("year")) or date.today().year)
    except ValueError:
        errors["anno"] = "Anno non valido."
        anno = date.today().year
    try:
        ultimo = int(_text(payload.get("ultimoNumeroUsato") or payload.get("ultimo_numero_usato") or payload.get("lastNumberUsed")) or "0")
    except ValueError:
        errors["ultimoNumeroUsato"] = "Inserisci un numero intero."
        ultimo = 0
    if anno < 2000 or anno > 2100:
        errors["anno"] = "Anno non valido."
    if ultimo < 0:
        errors["ultimoNumeroUsato"] = "Il numero non può essere negativo."
    if errors:
        return {"ok": False, "message": "Controlla la numerazione.", "errors": errors, "numbering": None}, 400
    try:
        manager = get_fatturazione()
        configurator = getattr(manager, "configura_numerazione", None)
        if not callable(configurator):
            raise RuntimeError("Configurazione numerazione non disponibile.")
        revisione = _text(payload.get("expected_revision"))
        numbering = configurator(
            anno,
            ultimo,
            updated_by=_text(getattr(current_user, "username", "") or getattr(current_user, "id", "")),
            **({"expected_revision": revisione} if revisione else {}),
        )
    except ParcellaConcurrentUpdate as exc:
        return {"ok": False, "message": str(exc), "errors": {"revision": str(exc)}, "numbering": None}, 409
    except ValueError as exc:
        return {"ok": False, "message": _text(exc) or "Numerazione non valida.", "errors": {"payload": _text(exc)}, "numbering": None}, 400
    except Exception as exc:
        return {"ok": False, "message": "Numerazione non salvata.", "errors": {"server": str(exc)}, "numbering": None}, 500
    return {
        "ok": True,
        "message": "Numerazione fatture aggiornata.",
        "errors": {},
        "numbering": numbering,
    }, 200


def _as_date(value: Any, field: str, errors: dict[str, str], *, required: bool) -> str:
    raw = _text(value)
    if not raw:
        if required:
            errors[field] = "Campo obbligatorio."
        return ""
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        errors[field] = "Usa il formato AAAA-MM-GG."
        return ""


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return _text(value).lower() in {"1", "true", "si", "yes", "on"}


def _as_number(value: Any, field: str, errors: dict[str, str], *, minimum: float, default: float) -> float:
    raw = _text(value)
    if not raw:
        return default
    try:
        parsed = float(raw.replace(",", "."))
    except ValueError:
        errors[field] = "Inserisci un numero valido."
        return default
    if parsed < minimum:
        errors[field] = f"Il valore minimo e' {minimum:g}."
        return default
    return parsed


def _unknown_fields(payload: dict[str, Any], allowed: set[str]) -> set[str]:
    return {key for key in payload if key not in allowed}


def _regime_blocks_vat(dati_personalizzati: dict[str, Any]) -> bool:
    if not isinstance(dati_personalizzati, dict):
        return False
    document = dati_personalizzati.get("document")
    if not isinstance(document, dict):
        return False
    regime = _text(document.get("regime_fiscale"), limit=8).upper()
    return regime in _NO_VAT_REGIMES


def _reject_canonical_fields(payload: dict[str, Any], errors: dict[str, str], prefix: str = "") -> None:
    for field in sorted(_CANONICAL_AMOUNT_FIELDS & set(payload.keys())):
        key = f"{prefix}{field}" if prefix else field
        errors[key] = "Importo calcolato non accettato dalla pagina."


def _validate_voices(raw_voices: Any, errors: dict[str, str]) -> list[VoceParcella]:
    if not isinstance(raw_voices, list):
        errors["voci"] = "Aggiungi almeno una voce."
        return []
    voices: list[VoceParcella] = []
    for index, raw_item in enumerate(raw_voices):
        field_prefix = f"voci.{index}."
        if not isinstance(raw_item, dict):
            errors[f"voci.{index}"] = "Voce non valida."
            continue
        unknown = _unknown_fields(raw_item, _VOICE_FIELDS)
        if unknown:
            errors[f"voci.{index}"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
        _reject_canonical_fields(raw_item, errors, prefix=field_prefix)
        description = _text(raw_item.get("descrizione"), limit=240)
        if not description:
            errors[f"{field_prefix}descrizione"] = "Descrizione obbligatoria."
        quantity = _as_number(raw_item.get("quantita"), f"{field_prefix}quantita", errors, minimum=0.01, default=1.0)
        unit_price = _as_number(raw_item.get("prezzo_unitario"), f"{field_prefix}prezzo_unitario", errors, minimum=0.0, default=0.0)
        raw_type = _text(raw_item.get("tipo") or "ONORARIO", limit=40)
        if raw_type and raw_type not in {"ONORARIO", "SPESE", "ANTICIPO", "ALTRO"}:
            errors[f"{field_prefix}tipo"] = "Tipo voce non consentito."
        if description:
            voices.append(VoceParcella(descrizione=description, quantita=quantity, prezzo_unitario=unit_price, tipo=raw_type or "ONORARIO"))
    if not voices and "voci" not in errors:
        errors["voci"] = "Aggiungi almeno una voce valida."
    return voices


def _sanitize_personalized_data(raw_value: Any, errors: dict[str, str]) -> dict[str, Any]:
    if raw_value in (None, ""):
        return {}
    if not isinstance(raw_value, dict):
        errors["dati_personalizzati"] = "La scheda personalizzata non e' valida."
        return {}
    allowed = {"transmission", "studio", "recipient", "document", "payment"}
    unknown = _unknown_fields(raw_value, allowed)
    if unknown:
        errors["dati_personalizzati"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
    return {
        section: _deep_text_map(raw_value.get(section), limit=512) if isinstance(raw_value.get(section), dict) else {}
        for section in allowed
    }


def _normalise_iban(value: Any) -> str:
    return "".join(character for character in _text(value).upper() if character.isalnum())[:34]


def _iban_is_valid(value: str) -> bool:
    iban = _normalise_iban(value)
    if len(iban) < 15 or len(iban) > 34 or not iban[:2].isalpha() or not iban[2:4].isdigit():
        return False
    rearranged = iban[4:] + iban[:4]
    numeric = "".join(str(ord(character) - 55) if character.isalpha() else character for character in rearranged)
    remainder = 0
    for character in numeric:
        remainder = (remainder * 10 + int(character)) % 97
    return remainder == 1


def _canonical_personalized_data(
    data: dict[str, Any],
    config: dict[str, Any],
    errors: dict[str, str],
) -> dict[str, Any]:
    canonical = {section: dict(data.get(section) or {}) for section in ("transmission", "studio", "recipient", "document", "payment")}
    studio = _studio_profile(config)
    if not _text(studio.get("nome_denominazione")):
        errors["studio.nome_denominazione"] = "Completa il nome dello studio nelle impostazioni."
    if not (_text(studio.get("partita_iva")) or _text(studio.get("codice_fiscale"))):
        errors["studio.identificativo_fiscale"] = "Completa partita IVA o codice fiscale dello studio nelle impostazioni."

    canonical["studio"] = studio
    transmission = canonical["transmission"]
    transmission.update({
        "identificativo_fiscale": studio.get("codice_fiscale") or studio.get("partita_iva") or "",
        "telefono": studio.get("telefono") or "",
        "email": studio.get("email") or "",
    })

    document = canonical["document"]
    operation = _text(document.get("documento_operativo")).upper()
    if not operation:
        operation = "NOTA_CREDITO" if _text(document.get("tipo_documento")).upper() == "TD04" else "FATTURA"
    document_types = {
        "PROFORMA": ("TD01", "Proforma"),
        "FATTURA": ("TD01", "Fattura"),
        "NOTA_CREDITO": ("TD04", "Nota di credito"),
    }
    if operation not in document_types:
        errors["dati_personalizzati.document.documento_operativo"] = "Seleziona Proforma, Fattura o Nota di credito."
        operation = "PROFORMA"
    document["documento_operativo"] = operation
    document["tipo_documento"], document["tipo_documento_label"] = document_types[operation]

    payment = canonical["payment"]
    payment_label = _text(payment.get("modalita_pagamento_label") or payment.get("modalita_pagamento"))
    payment_code = _text(payment.get("modalita_pagamento_codice")).upper()
    is_bank_transfer = payment_code == "MP05" or "bonifico" in payment_label.casefold()
    if is_bank_transfer:
        iban = _normalise_iban(studio.get("iban"))
        if not iban:
            errors["dati_personalizzati.payment.iban"] = "Inserisci l’IBAN dello studio prima di creare il documento."
        elif not _iban_is_valid(iban):
            errors["dati_personalizzati.payment.iban"] = "L’IBAN dello studio non è valido."
        payment.update({
            "beneficiario": studio.get("beneficiario") or studio.get("nome_denominazione") or "",
            "istituto_finanziario": studio.get("istituto_finanziario") or "",
            "iban": iban,
            "bic_swift": studio.get("bic_swift") or "",
        })
    else:
        payment["iban"] = ""
    return canonical


def _validate_payload(
    payload: dict[str, Any],
    *,
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}
    unknown = _unknown_fields(payload, _TOP_LEVEL_FIELDS)
    if unknown:
        errors["payload"] = "Campi non consentiti: " + ", ".join(sorted(unknown))
    _reject_canonical_fields(payload, errors)

    id_cliente = _text(payload.get("id_cliente"))
    id_fascicolo = _text(payload.get("id_fascicolo"))
    if not id_cliente:
        errors["id_cliente"] = "Seleziona un cliente."
    try:
        cliente = get_clienti().get(id_cliente) if id_cliente else None
    except Exception:
        cliente = None
    if id_cliente and not cliente:
        errors["id_cliente"] = "Cliente non trovato."

    fascicolo = None
    if id_fascicolo:
        try:
            fascicolo = get_fascicoli().get(id_fascicolo)
        except Exception:
            fascicolo = None
        if not fascicolo:
            errors["id_fascicolo"] = "Fascicolo non trovato."
        elif _text(getattr(fascicolo, "id_cliente", "")) and _text(getattr(fascicolo, "id_cliente", "")) != id_cliente:
            errors["id_fascicolo"] = "Il fascicolo non appartiene al cliente selezionato."

    issued_at = _as_date(payload.get("data_emissione"), "data_emissione", errors, required=True)
    due_at = _as_date(payload.get("data_scadenza"), "data_scadenza", errors, required=True)
    if issued_at and due_at and due_at < issued_at:
        errors["data_scadenza"] = "La scadenza non può precedere la data di emissione."

    raw_options = payload.get("opzioni_fiscali") or {}
    if not isinstance(raw_options, dict):
        errors["opzioni_fiscali"] = "Opzioni fiscali non valide."
        raw_options = {}
    option_unknown = _unknown_fields(raw_options, _FISCAL_OPTION_FIELDS)
    if option_unknown:
        errors["opzioni_fiscali"] = "Campi non consentiti: " + ", ".join(sorted(option_unknown))
    _reject_canonical_fields(raw_options, errors, prefix="opzioni_fiscali.")

    voices = _validate_voices(payload.get("voci"), errors)
    percentuale_spese_generali = _as_number(
        payload.get("percentuale_spese_generali"),
        "percentuale_spese_generali",
        errors,
        minimum=0.0,
        default=0.0,
    )
    if percentuale_spese_generali > 100:
        errors["percentuale_spese_generali"] = "Inserisci una percentuale compresa tra 0 e 100."
    dati_personalizzati = _sanitize_personalized_data(payload.get("dati_personalizzati"), errors)
    value_controversy = _as_number(
        payload.get("valore_controversia"),
        "valore_controversia",
        errors,
        minimum=0.0,
        default=0.0,
    )
    validated = {
        "id_cliente": id_cliente,
        "id_fascicolo": id_fascicolo or None,
        "data_emissione": issued_at,
        "data_scadenza": due_at,
        "voci": voices,
        "note": _text(payload.get("note"), limit=2000),
        "applica_iva": _as_bool(raw_options.get("applica_iva"), True),
        "applica_cassa": _as_bool(raw_options.get("applica_cassa"), True),
        "applica_ritenuta": _as_bool(raw_options.get("applica_ritenuta"), False),
        # Senza spunta vale la regola di legge (art. 13 Tariffa all. A D.P.R. 642/1972).
        "applica_bollo": True if _as_bool(raw_options.get("applica_bollo"), False) else None,
        "percentuale_spese_generali": percentuale_spese_generali,
        "metodo_pagamento": _text(payload.get("metodo_pagamento"), limit=60),
        "sdi_identificativo": _text(payload.get("sdi_identificativo"), limit=120),
        "sdi_stato": _text(payload.get("sdi_stato"), limit=40).upper(),
        "sdi_canale": _text(payload.get("sdi_canale"), limit=120),
        "sdi_data_invio": _text(payload.get("sdi_data_invio"), limit=40),
        "sdi_data_esito": _text(payload.get("sdi_data_esito"), limit=40),
        "sdi_ricevuta": _text(payload.get("sdi_ricevuta"), limit=120),
        "sdi_note": _text(payload.get("sdi_note"), limit=500),
        "dati_personalizzati": dati_personalizzati,
        "from_cliente": _text(payload.get("from_cliente")),
        "origine": _text(payload.get("origine"), limit=80),
        "id_preventivo": _text(payload.get("id_preventivo")) or None,
        "id_pratica": _text(payload.get("id_pratica")),
        "area_pratica": _text(payload.get("area_pratica"), limit=120),
        "procedura_operativa_codice": _text(payload.get("procedura_operativa_codice"), limit=120),
        "tipo_compenso": _text(payload.get("tipo_compenso"), limit=120),
        "tipo_procedimento": _text(payload.get("tipo_procedimento"), limit=120),
        "valore_controversia": value_controversy,
        "complessita": _text(payload.get("complessita"), limit=80),
        "log_calcolo": _text(payload.get("log_calcolo")) or None,
    }
    if _regime_blocks_vat(dati_personalizzati):
        validated["applica_iva"] = False
    return validated, errors


def _audit_create(get_utenti: Callable[[], Any], current_user: Any, parcella: Any, ip_address: str) -> None:
    try:
        manager = get_utenti()
        registrar = getattr(manager, "registra_evento", None)
        if not callable(registrar):
            return
        registrar(
            "fatturazione.crea",
            id_utente=_text(getattr(current_user, "id", "")),
            username=_text(getattr(current_user, "username", "")),
            risorsa_tipo="parcella",
            risorsa_id=_text(getattr(parcella, "id", "")),
            dettagli=(
                f"numero={_text(getattr(parcella, 'numero', ''))}; "
                f"cliente={_text(getattr(parcella, 'id_cliente', ''))}; "
                "origine=react_operational_full"
            ),
            ip=ip_address,
            esito="OK",
        )
    except Exception:
        return


def create_react_fattura(
    *,
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    get_utenti: Callable[[], Any],
    get_preventivi: Callable[[], Any] | None,
    current_user: Any,
    payload: dict[str, Any],
    config: dict[str, Any],
    ip_address: str = "",
) -> tuple[dict[str, Any], int]:
    if not _can(current_user, "fatturazione.scrivi"):
        return {
            "ok": False,
            "message": "Permesso fatturazione.scrivi richiesto.",
            "errors": {"permission": "Operazione non autorizzata."},
            "item": None,
        }, 403

    validated, errors = _validate_payload(payload, get_clienti=get_clienti, get_fascicoli=get_fascicoli)
    # La validazione strutturale non conosce il tenant. Ricostruisce quindi qui
    # l'identita' canonica dello studio autenticato e ignora eventuali dati
    # fiscali dello studio inviati dal browser.
    tenant_errors: dict[str, str] = {}
    validated["dati_personalizzati"] = _canonical_personalized_data(
        validated.get("dati_personalizzati") or {},
        config,
        tenant_errors,
    )
    errors.update(tenant_errors)
    if errors:
        return {
            "ok": False,
            "message": "Controlla i campi evidenziati.",
            "errors": errors,
            "item": None,
        }, 400

    preventivo = _get_preventivo(get_preventivi, validated)
    if validated["id_preventivo"] and (
        preventivo is None or preventivo.id_cliente != validated["id_cliente"]
        or (preventivo.id_fascicolo or None) != validated["id_fascicolo"]
    ):
        return {"ok": False, "message": "Verifica il preventivo di origine.",
                "errors": {"id_preventivo": "Il preventivo non corrisponde a cliente e fascicolo."}, "item": None}, 400
    log_calcolo = validated["log_calcolo"] or _text(getattr(preventivo, "log_calcolo", "")) or None
    try:
        manager = get_fatturazione()
        origine_id = _text(payload.get("id_fattura_collegata"))
        revisione_origine = _text(payload.get("revisione_fattura_collegata"))
        if origine_id or revisione_origine:
            origine = manager.get(origine_id) if origine_id else None
            documento = validated["dati_personalizzati"]["document"]
            if (documento.get("documento_operativo") != "NOTA_CREDITO" or not fattura_collegabile(origine)
                    or origine.id_cliente != validated["id_cliente"]
                    or (origine.id_fascicolo or None) != validated["id_fascicolo"]
                    or revisione_origine != parcella_revision(origine)):
                return {"ok": False, "message": "Verifica la fattura originaria e riapri la bozza.",
                        "errors": {"id_fattura_collegata": "Fattura non corrispondente o modificata."}, "item": None}, 409
            documento["fattura_collegata"] = {
                "id": origine.id, "numero": origine.numero, "data": origine.data_emissione[:10],
            }
        parcella = manager.crea(
            id_cliente=validated["id_cliente"],
            voci=validated["voci"],
            creato_da=_text(getattr(current_user, "username", "")),
            id_fascicolo=validated["id_fascicolo"],
            data_emissione=validated["data_emissione"],
            data_scadenza=validated["data_scadenza"],
            applica_iva=validated["applica_iva"],
            applica_cassa=validated["applica_cassa"],
            applica_ritenuta=validated["applica_ritenuta"],
            applica_bollo=validated["applica_bollo"],
            percentuale_spese_generali=validated["percentuale_spese_generali"],
            note=validated["note"],
            origine=validated["origine"],
            id_preventivo=validated["id_preventivo"],
            id_pratica=validated["id_pratica"],
            area_pratica=validated["area_pratica"],
            procedura_operativa_codice=validated["procedura_operativa_codice"],
            tipo_compenso=validated["tipo_compenso"],
            tipo_procedimento=validated["tipo_procedimento"],
            valore_controversia=validated["valore_controversia"],
            complessita=validated["complessita"],
            log_calcolo=log_calcolo,
            studio_piva=_text(validated["dati_personalizzati"]["studio"].get("partita_iva")),
            studio_cf=_text(validated["dati_personalizzati"]["studio"].get("codice_fiscale")),
            studio_indirizzo=_text(validated["dati_personalizzati"]["studio"].get("indirizzo_completo") or validated["dati_personalizzati"]["studio"].get("indirizzo")),
            studio_iban=_text(validated["dati_personalizzati"]["payment"].get("iban")),
            sdi_identificativo=validated["sdi_identificativo"],
            sdi_stato=validated["sdi_stato"],
            sdi_canale=validated["sdi_canale"],
            sdi_data_invio=validated["sdi_data_invio"],
            sdi_data_esito=validated["sdi_data_esito"],
            sdi_ricevuta=validated["sdi_ricevuta"],
            sdi_note=validated["sdi_note"],
            metodo_pagamento=validated["metodo_pagamento"],
            dati_personalizzati=validated["dati_personalizzati"],
        )
    except ValueError as exc:
        return {
            "ok": False,
            "message": "Creazione non completata.",
            "errors": {"payload": _text(exc) or "Dati non validi."},
            "item": None,
        }, 400
    except Exception:
        return {
            "ok": False,
            "message": "Salvataggio non completato. Nessun documento è stato registrato.",
            "errors": {"server": "L’archivio dello studio non è scrivibile."},
            "item": None,
        }, 500

    persisted = manager.get(_text(getattr(parcella, "id", "")))
    if persisted is None:
        return {
            "ok": False,
            "message": "Salvataggio non verificato. Nessun documento è stato registrato.",
            "errors": {"server": "Verifica di persistenza non superata."},
            "item": None,
        }, 500
    parcella = persisted

    _audit_create(get_utenti, current_user, parcella, ip_address)
    redirect_href = (
        f"/clienti/{validated['from_cliente']}" if validated["from_cliente"]
        else f"/fatturazione?id_documento={_text(getattr(parcella, 'id', ''))}"
    )
    document_label = _document_kind_label(parcella)
    return {
        "ok": True,
        "message": f"{document_label} {_text(getattr(parcella, 'numero', ''))} creata.",
        "errors": {},
        "item": _created_item(parcella),
        "redirect_href": redirect_href,
    }, 200


def create_react_fascicolo_proforma(
    *,
    get_fatturazione: Callable[[], Any],
    get_clienti: Callable[[], Any],
    get_fascicoli: Callable[[], Any],
    get_utenti: Callable[[], Any],
    get_preventivi: Callable[[], Any] | None,
    current_user: Any,
    fascicolo: Any,
    amount: float,
    amount_source: str,
    config: dict[str, Any],
    ip_address: str = "",
    esborsi_inclusi: float = 0,
) -> tuple[dict[str, Any], int]:
    """Crea una proforma canonica dal controllo economico del fascicolo."""

    if not _can(current_user, "fatturazione.scrivi"):
        return {
            "ok": False,
            "message": "Permesso fatturazione.scrivi richiesto.",
            "errors": {"permission": "Operazione non autorizzata."},
            "item": None,
        }, 403

    fid = _text(getattr(fascicolo, "id", ""))
    id_cliente = _text(getattr(fascicolo, "id_cliente", ""))
    if not fid or not id_cliente:
        return {
            "ok": False,
            "message": "Completa il cliente del fascicolo prima di generare la proforma.",
            "errors": {"fascicolo": "Cliente del fascicolo mancante."},
            "item": None,
        }, 400
    if amount <= 0:
        return {
            "ok": False,
            "message": "Inserisci un importo Parcella maggiore di zero.",
            "errors": {"importo": "Importo Parcella obbligatorio."},
            "item": None,
        }, 400

    try:
        manager = get_fatturazione()
        existing = [
            item
            for item in list(manager.per_fascicolo(fid))
            if _enum(getattr(item, "stato", "")).upper() != "ANNULLATA"
        ]
    except Exception:
        return {
            "ok": False,
            "message": "Archivio fatturazione non disponibile.",
            "errors": {"archive": "Impossibile verificare i documenti economici del fascicolo."},
            "item": None,
        }, 500

    existing_proforma = next((item for item in existing if _is_proforma(item)), None)
    if existing_proforma is not None:
        existing_item = _created_item(existing_proforma)
        document_id = _text(existing_item.get("id"))
        return {
            "ok": True,
            "existing": True,
            "message": f"Proforma {existing_item.get('number') or ''} già presente: la apro senza crearne un'altra.",
            "errors": {},
            "item": existing_item,
            "redirect_href": f"/fatturazione?id_documento={document_id}",
        }, 200
    if existing:
        existing_item = _created_item(existing[0])
        document_id = _text(existing_item.get("id"))
        return {
            "ok": False,
            "existing": True,
            "message": "Il fascicolo ha già un documento fiscale attivo: non è stata creata una proforma duplicata.",
            "errors": {"duplicate": "Apri il documento economico già presente."},
            "item": existing_item,
            "redirect_href": f"/fatturazione?id_documento={document_id}",
        }, 409

    try:
        cliente = get_clienti().get(id_cliente)
    except Exception:
        cliente = None
    if cliente is None:
        return {
            "ok": False,
            "message": "Cliente del fascicolo non trovato.",
            "errors": {"id_cliente": "Il cliente collegato non è disponibile nello studio."},
            "item": None,
        }, 400

    today = date.today()
    try:
        numbering_loader = getattr(manager, "carica_numerazione", None)
        if callable(numbering_loader):
            next_number = _text(numbering_loader(today.year).get("prossimoNumero"))
        else:
            next_number = _text(manager._prossimo_numero(today.year))
    except Exception:
        next_number = f"{today.year}/001"

    title = (
        _text(getattr(fascicolo, "titolo", ""), limit=160)
        or _text(getattr(fascicolo, "oggetto", ""), limit=160)
        or _case_rg_value(fascicolo)
        or fid
    )
    source = _text(amount_source, limit=120) or "importo Parcella confermato dall’avvocato"
    query = {
        "id_cliente": id_cliente,
        "id_fascicolo": fid,
        "descrizione": f"Compenso professionale - {title}",
        "quantita": "1",
        "importo": f"{amount:.2f}",
        "tipo": "ONORARIO",
        "note": (
            f"Bozza proforma generata dal controllo economico del fascicolo. "
            f"Base di calcolo: {source}."
        ),
        "origine": "controllo_economico_fascicolo",
        "tipo_compenso": "Compenso professionale",
        "tipo_procedimento": _text(getattr(fascicolo, "tipo_procedimento", ""), limit=120),
        "valore_controversia": _text(getattr(fascicolo, "valore_causa", ""), limit=40),
    }
    if esborsi_inclusi:
        compensi = round(amount - esborsi_inclusi, 2)
        voci = [
            {"descrizione": "Compensi liquidati in sentenza", "prezzo_unitario": compensi, "tipo": "ONORARIO"},
            {"descrizione": "Esborsi inclusi nella liquidazione", "prezzo_unitario": esborsi_inclusi, "tipo": "ANTICIPO"},
        ]
        query["voci_json"] = json.dumps([voce for voce in voci if voce["prezzo_unitario"] > 0])
    defaults = _new_form_payload(
        clienti=[cliente],
        fascicoli=[fascicolo],
        query=query,
        preventivo=None,
        current_user=current_user,
        config=config,
        next_number=next_number,
    )["defaults"]
    # I default includono impostazioni di presentazione: il salvataggio usa il contratto canonico.
    payload = {key: value for key, value in defaults.items() if key in _TOP_LEVEL_FIELDS}
    payload.update(defaults.get("hidden") or {})
    personalized = dict(payload.get("dati_personalizzati") or {})
    document = dict(personalized.get("document") or {})
    document.update({
        "documento_operativo": "PROFORMA",
        "tipo_documento": "TD01",
        "tipo_documento_label": "Proforma",
        "causale_oggetto": f"Proforma - {title}",
        "revisione_avvocato_richiesta": True,
    })
    personalized["document"] = document
    payload["dati_personalizzati"] = personalized

    result, status = create_react_fattura(
        get_fatturazione=get_fatturazione,
        get_clienti=get_clienti,
        get_fascicoli=get_fascicoli,
        get_utenti=get_utenti,
        get_preventivi=get_preventivi,
        current_user=current_user,
        payload=payload,
        config=config,
        ip_address=ip_address,
    )
    if result.get("ok"):
        result["existing"] = False
        result["message"] = f"{result.get('message') or 'Proforma creata'} Controlla il riepilogo prima dell’emissione."
    return result, status
