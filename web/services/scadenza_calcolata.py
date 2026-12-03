"""Campi persistenti prodotti dal calcolatore dello Scadenziario."""
from __future__ import annotations

import json

from pct.scadenziario import PRESET_TERMINI

_CAMPI_CALCOLO = (
    "judicial_office_id", "judicial_office_name", "judicial_office_type", "judicial_office_city",
    "judicial_office_patron_name", "judicial_office_patron_day", "judicial_office_patron_month",
    "judicial_office_operating_mode", "judicial_office_source_url", "judicial_office_verified_at",
    "operational_lead_business_days", "october_observance_blocks",
)


def dati_scadenza_calcolata(calcolo: dict, descrizione: str) -> dict:
    risultato = calcolo["result"]
    preset = PRESET_TERMINI.get(calcolo["preset_key"], {})
    return {
        **{campo: calcolo[campo] for campo in _CAMPI_CALCOLO},
        "data_scadenza": risultato.legal_due_at[:10],
        "descrizione": " ".join(parte for parte in (descrizione, risultato.nota_scadenza_di_legge()) if parte),
        "data_decorrenza": calcolo["source_event_at"][:10],
        "source_event_type": preset.get("source_event_type", "") if calcolo["preset_key"] else "evento",
        "source_event_at": calcolo["source_event_at"],
        "deadline_profile_code": calcolo["profile"].code,
        "raw_due_at": risultato.raw_due_at,
        "legal_due_at": risultato.legal_due_at,
        "operational_due_at": risultato.operational_due_at or "",
        "office_mode_on_legal_due_date": risultato.office_mode_on_legal_due_date,
        "trace_json": json.dumps(risultato.trace, ensure_ascii=False),
    }
