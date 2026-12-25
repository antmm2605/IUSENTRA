"""Il PC dello studio come motore della voce di Lex, attraverso il ponte privato Tailscale (24/12/2026).

Il server non ha scheda grafica: il modello della voce vi scrive circa 7 parole al secondo, sul PC dello studio
risponde in 1-3 secondi. Il ponte (`deploy/private-lex/bridge.py`) ascolta solo sull'indirizzo Tailscale del PC,
accetta solo il server e la chiave privata già configurata per la stesura (`LLAMACPP_BASE_URL`,
`LLAMACPP_API_KEY`) e inoltra soltanto chat e generazione non streaming dei modelli ammessi.

Passano dal PC solo gli studi elencati in `PCT_LEX_PC_PRIVATO_STUDI`: il PC è dello studio e vi passano solo i suoi
dati, già replicati sul PC; per la voce gli altri studi ospitati sul server non lo usano mai. Senza elenco nessuno
studio passa dal PC. Il traffico resta fra i computer dello studio, cifrato da Tailscale. Questo filtro vale per la
voce; la stesura con llama.cpp (`LLAMACPP_ENABLED`, `LEX_STESURA_PROVIDER`) ha la propria configurazione.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
from urllib.parse import urlsplit

import requests

_log = logging.getLogger(__name__)
PORTA_PONTE = 8091
VALIDITA_STATO = 60.0
# Collegamento 1 s, risposta 1,5 s: la verifica gira in sottofondo, al più una volta al minuto.
ATTESA_VERIFICA = (1.0, 1.5)
_stato = {"fino": 0.0, "pronto": False, "giro": 0}
_blocco = threading.Lock()


def _studio_ammesso() -> bool:
    ammessi = {s.strip() for s in os.getenv("PCT_LEX_PC_PRIVATO_STUDI", "").split(",") if s.strip()}
    if not ammessi:
        return False
    from flask import g, has_app_context

    tenant = g.get("tenant") if has_app_context() else None  # fuori da una richiesta: nessuno studio
    return str(getattr(tenant, "slug", "") or "") in ammessi  # confronto esatto: uno studio quasi omonimo non passa


def ponte() -> tuple[str, dict[str, str]] | None:
    """Indirizzo e intestazioni del ponte verso il PC, se configurati e ammessi per lo studio corrente; altrimenti None.

    Non fa chiamate di rete: si usa dentro la richiesta, prima di passare il lavoro a un thread."""
    if os.getenv("PCT_LEX_PC_PRIVATO", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    chiave = os.getenv("LLAMACPP_API_KEY", "").strip()
    host = ""
    try:
        host = urlsplit(os.getenv("LLAMACPP_BASE_URL", "").strip()).hostname or ""
        privato = ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:  # indirizzo malformato: la voce resta sul server
        privato = False
    if not privato or len(chiave) < 32 or not _studio_ammesso():
        return None
    return f"http://{host}:{PORTA_PONTE}", {"Authorization": "Bearer " + chiave}


def _da_verificare() -> tuple[int, bool] | None:
    """Sotto il blocco: se l'esito è scaduto, lo prenota per un minuto (le altre richieste usano il precedente) e
    restituisce il giro e l'esito precedente; altrimenti None."""
    adesso = time.monotonic()
    if adesso < _stato["fino"]:
        return None
    _stato["fino"] = adesso + VALIDITA_STATO
    return _stato["giro"], _stato["pronto"]


def _verifica(dati: tuple[str, dict[str, str]], giro: int, precedente: bool) -> bool:
    try:
        codice = requests.get(f"{dati[0]}/api/version", headers=dati[1], timeout=ATTESA_VERIFICA).status_code
    except requests.RequestException:
        codice = 0
    pronto = codice in {200, 429}  # 429: il ponte è occupato, non spento
    with _blocco:
        if _stato["giro"] != giro:  # nel frattempo un errore di collegamento: vale quello, più recente
            return _stato["pronto"]
        _stato["pronto"] = pronto
    if pronto != precedente:
        _log.info("Motore della voce sul PC dello studio: %s", "raggiungibile" if pronto else "non raggiungibile")
    return pronto


def _in_sottofondo(funzione, *argomenti) -> None:
    threading.Thread(target=funzione, args=argomenti, name="lex-voce-pc", daemon=True).start()


def raggiungibile(dati: tuple[str, dict[str, str]]) -> bool:
    """Il PC ha risposto nell'ultimo minuto? Aspetta la verifica: solo per i lavori in sottofondo."""
    with _blocco:
        prenotata = _da_verificare()
        pronto = _stato["pronto"]
    return pronto if prenotata is None else _verifica(dati, *prenotata)


def disponibile() -> tuple[str, dict[str, str]] | None:
    """Il ponte, se configurato per lo studio corrente e il PC ha risposto all'ultima verifica; altrimenti None.

    Dentro la richiesta non aspetta mai la rete: se l'esito è scaduto la verifica parte in sottofondo e intanto vale
    l'esito precedente (la prima verifica la fa partire ``lex_voce_motore.prepara`` all'inizio della chiamata)."""
    dati = ponte()
    if dati is None:
        return None
    with _blocco:
        prenotata = _da_verificare()
    if prenotata is not None:
        _in_sottofondo(_verifica, dati, *prenotata)
    with _blocco:
        return dati if _stato["pronto"] else None


def segna_non_raggiungibile() -> None:
    """Un errore di collegamento: per un minuto il PC risulta spento."""
    with _blocco:
        _stato.update(fino=time.monotonic() + VALIDITA_STATO, pronto=False, giro=_stato["giro"] + 1)
