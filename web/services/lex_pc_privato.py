"""Il PC dello studio come motore della voce di Lex, attraverso il ponte privato Tailscale (24/12/2026).

Il server non ha scheda grafica: il modello della voce vi scrive circa 7 parole al secondo, sul PC dello studio
risponde in 1-3 secondi. Il ponte (`deploy/private-lex/bridge.py`) ascolta solo sull'indirizzo Tailscale del PC,
accetta solo il server e la chiave privata già configurata per la stesura (`LLAMACPP_BASE_URL`,
`LLAMACPP_API_KEY`) e inoltra soltanto chat e generazione non streaming dei modelli ammessi. Se il PC è spento o
non risponde, la voce torna sul motore del server: la conversazione non si ferma mai. Il traffico resta fra i
computer dello studio, cifrato da Tailscale.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import time
from urllib.parse import urlsplit

import requests

_log = logging.getLogger(__name__)
PORTA_PONTE = 8091
VALIDITA_STATO = 60.0
_stato = {"fino": 0.0, "pronto": False}


def ponte() -> tuple[str, dict[str, str]] | None:
    """Indirizzo e intestazioni del ponte verso il PC, se configurato; None altrimenti."""
    if os.getenv("PCT_LEX_PC_PRIVATO", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    chiave = os.getenv("LLAMACPP_API_KEY", "").strip()
    host = urlsplit(os.getenv("LLAMACPP_BASE_URL", "").strip()).hostname or ""
    try:
        privato = ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        privato = False
    if not privato or len(chiave) < 32:
        return None
    return f"http://{host}:{PORTA_PONTE}", {"Authorization": "Bearer " + chiave}


def disponibile() -> tuple[str, dict[str, str]] | None:
    """Il ponte, se il PC ha risposto nell'ultimo minuto (controllo da 1,5 s al più una volta al minuto)."""
    dati = ponte()
    if dati is None:
        return None
    adesso = time.monotonic()
    if adesso >= _stato["fino"]:
        try:
            pronto = requests.get(f"{dati[0]}/api/version", headers=dati[1], timeout=1.5).status_code == 200
        except requests.RequestException:
            pronto = False
        if pronto != _stato["pronto"]:
            _log.info("Motore della voce sul PC dello studio: %s", "raggiungibile" if pronto else "non raggiungibile")
        _stato.update(fino=adesso + VALIDITA_STATO, pronto=pronto)
    return dati if _stato["pronto"] else None


def segna_non_raggiungibile() -> None:
    """Un errore di collegamento: per un minuto si usa il motore del server."""
    _stato.update(fino=time.monotonic() + VALIDITA_STATO, pronto=False)
