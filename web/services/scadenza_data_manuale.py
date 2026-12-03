"""Verifica della proposta di modifica della sola data manuale."""
from __future__ import annotations

import hashlib
import json

from pct.scadenziario import Scadenza, StatoTermine


def revisione_data_manuale(scadenza: Scadenza | None) -> str:
    if scadenza is None or scadenza.stato not in {StatoTermine.APERTO, StatoTermine.SCADUTO}:
        return ""
    if scadenza.ha_calcolo_avanzato or scadenza.source_event_at:
        return ""
    return revisione_scadenza(scadenza)


def revisione_scadenza(scadenza: Scadenza) -> str:
    contenuto = json.dumps(scadenza.to_dict(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(contenuto.encode("utf-8")).hexdigest()
