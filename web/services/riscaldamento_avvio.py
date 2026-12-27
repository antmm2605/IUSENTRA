"""Riscaldamento in sfondo del worker web: prima risposta di Lex e prima apertura di un fascicolo non a freddo.

Collaudo del 19/12/2026 sull'8080: dopo un riavvio la prima risposta di Lex superava i 60 secondi e la prima
apertura di un fascicolo ne richiedeva 55-135, perché la prima richiesta caricava da sola i moduli di Lex,
l'intelligenza legale con le tabelle normative (``pct/normative_tables.py``) e gli archivi dello studio
(fascicoli, clienti, agenda, scadenziario) per il riepilogo dello studio
(``web/services/assistente_studio_context.py``).

Regole del riscaldamento:

- **leggero**: un solo thread demone a priorità bassa, un passo alla volta, con una pausa fra i passi; i worker
  dello stesso contenitore si riscaldano uno dopo l'altro (blocco di file), non tutti insieme; un tetto di tempo
  ferma i passi che restano (``IUSENTRA_RISCALDAMENTO_AVVIO_SECONDI``, 90 secondi);
- **a qualunque ora**: serve all'avvocato che apre lo studio, quindi parte a ogni avvio del worker web, anche di
  giorno; non è un lavoro dello scheduler e nel processo dello scheduler non parte;
- **solo ciò che farebbe la prima richiesta**: importa moduli e apre gli archivi con le stesse funzioni della
  prima domanda a Lex; non legge documenti, non chiama modelli e non avvia letture, cataloghi o presìdi;
- **mai bloccante**: nessuna richiesta lo aspetta. Una richiesta che arriva durante il riscaldamento attende al
  più il passo che usa la sua stessa risorsa (per esempio l'importazione di un modulo), non l'intero giro;
- **si spegne** con ``IUSENTRA_RISCALDAMENTO_AVVIO=0``.
"""
from __future__ import annotations

import importlib
import logging
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator

_log = logging.getLogger(__name__)

SECONDI_PREDEFINITI = 90.0
PAUSA_FRA_I_PASSI = 0.05
_SPENTO = {"0", "false", "no", "off"}
_AVVIATO = False
_STATO: dict[str, Any] = {"stato": "non_avviato", "tempi": {}}

# I moduli che la prima domanda a Lex e la prima apertura di un fascicolo importano al volo.
MODULI = (
    "web.services.assistente_studio_context",
    "web.services.lex_colloquio_studio",
    "web.services.lex_segretaria",
    "lex.orchestrator_http",
    "lex.harness.http",
    "pct.ragionamento",
    "web.services.ragionamento_raccolta",
    "web.services.react_fascicoli_bridge",
    "web.services.contributo_stato_runtime",
    "web.services.document_intelligence_readonly",
)


def stato() -> dict[str, Any]:
    """Per la diagnosi: ``non_avviato``, ``in_corso``, ``completato``, ``interrotto`` e i tempi dei passi."""
    return {"stato": _STATO["stato"], "tempi": dict(_STATO["tempi"])}


def _secondi() -> float:
    try:
        return max(1.0, float(os.getenv("IUSENTRA_RISCALDAMENTO_AVVIO_SECONDI", str(SECONDI_PREDEFINITI))))
    except ValueError:
        return SECONDI_PREDEFINITI


def _priorita_bassa() -> None:
    """Il thread del riscaldamento cede il processore alle richieste dell'avvocato (Linux: priorità per thread)."""
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
    except (AttributeError, OSError):
        pass


@contextmanager
def _turno(percorso: str | None) -> Iterator[None]:
    """Un worker alla volta: il secondo trova già in memoria i file aperti dal primo."""
    if not percorso:
        yield
        return
    try:
        import fcntl

        handle = open(percorso, "a+")  # noqa: SIM115 - resta aperto per tutta la durata del blocco
    except (ImportError, OSError):
        yield
        return
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            handle.close()


def _importa_moduli() -> None:
    for nome in MODULI:
        try:
            importlib.import_module(nome)
        except Exception:  # un modulo assente non ferma gli altri
            _log.debug("Riscaldamento: modulo %s non importato", nome, exc_info=True)
        time.sleep(0)


def _parlato() -> None:
    """Vocabolario, argomenti e pesi con cui Lex capisce una domanda detta a voce."""
    from lex.harness.preparazione import prepara

    prepara()


def _intelligenza_legale() -> None:
    from web.helpers import get_legal_intelligence

    intelligenza = get_legal_intelligence()
    intelligenza.statistiche_repository()


def _archivi_dello_studio() -> None:
    from web.helpers import get_agenda, get_clienti, get_fascicoli, get_scadenziario

    get_fascicoli().tutti(archiviati=True)
    time.sleep(0)
    get_clienti().tutti()
    time.sleep(0)
    get_agenda().tutti()
    time.sleep(0)
    get_scadenziario().tutte()


PASSI_DELLO_STUDIO: tuple[tuple[str, Callable[[], None]], ...] = (
    ("intelligenza_legale", _intelligenza_legale),
    ("archivi_dello_studio", _archivi_dello_studio),
)


def _studi(app: Any) -> list[tuple[Any, Any]]:
    """Gli studi attivi con il loro gestore; elenco vuoto nelle installazioni con un solo studio."""
    if not app.config.get("MULTI_TENANT"):
        return []
    from pct.tenant import GestioneTenant, StatoTenant

    manager = GestioneTenant(registry_path=app.config["TENANTS_REGISTRY"])
    return [(manager, studio) for studio in manager.lista() if getattr(studio, "stato", "") != StatoTenant.SOSPESO]


def riscalda(app: Any = None, *, passi_studio: Iterable[tuple[str, Callable[[], None]]] | None = None,
             secondi: float | None = None, orologio: Callable[[], float] = time.monotonic,
             pausa: float = PAUSA_FRA_I_PASSI) -> dict[str, Any]:
    """Esegue i passi uno alla volta entro il tetto di tempo; restituisce stato e tempi (anche parziali)."""
    inizio = orologio()
    limite = inizio + (secondi if secondi is not None else _secondi())
    tempi: dict[str, float] = {}
    passi = tuple(passi_studio) if passi_studio is not None else PASSI_DELLO_STUDIO
    completo = True

    def passo(nome: str, lavoro: Callable[[], None]) -> bool:
        if orologio() >= limite:
            return False
        avvio = orologio()
        try:
            lavoro()
        except Exception:  # un archivio non disponibile non ferma gli altri passi né il worker
            _log.warning("Riscaldamento all'avvio: passo «%s» non completato", nome, exc_info=True)
            tempi[nome + ":errore"] = round(orologio() - avvio, 3)
        else:
            tempi[nome] = round(orologio() - avvio, 3)
        if pausa:
            time.sleep(pausa)
        return True

    _STATO.update(stato="in_corso", tempi=tempi)
    completo = passo("moduli", _importa_moduli)
    if completo and app is not None and hasattr(app, "test_request_context"):
        completo = passo("parlato", _parlato)
        try:
            studi = _studi(app)
        except Exception:
            _log.warning("Riscaldamento all'avvio: elenco degli studi non disponibile", exc_info=True)
            studi = []
        if studi:
            from web.services.fascicoli_presidi_runtime import _attach_tenant_context

            for manager, studio in studi:
                slug = str(getattr(studio, "slug", "") or "studio")
                # Un contesto per studio, chiuso a fine studio: archivi e connessioni non restano aperti.
                with app.app_context(), app.test_request_context("/__riscaldamento"):
                    _attach_tenant_context(manager, studio)
                    for nome, lavoro in passi:
                        completo = passo(f"{slug}:{nome}", lavoro) and completo
                if not completo:
                    break
        else:
            with app.app_context(), app.test_request_context("/__riscaldamento"):
                for nome, lavoro in passi:
                    completo = passo(nome, lavoro) and completo
    tempi["totale"] = round(orologio() - inizio, 3)
    _STATO.update(stato="completato" if completo else "interrotto", tempi=tempi)
    _log.info("Riscaldamento all'avvio %s: %s", _STATO["stato"], tempi)
    return stato()


def riscalda_in_sfondo(app: Any = None, *, blocco: str | None = "/tmp/iusentra-riscaldamento-avvio.lock") -> threading.Thread | None:
    """Thread demone, una volta per processo (gunicorn ``post_worker_init``); mai nello scheduler o nei test."""
    global _AVVIATO
    if _AVVIATO or str(os.getenv("IUSENTRA_RISCALDAMENTO_AVVIO", "1")).strip().lower() in _SPENTO:
        return None
    config = dict(getattr(app, "config", None) or {})
    if config.get("PCT_SCHEDULER_WORKER") or config.get("SCHEDULER_ONLY") or config.get("TESTING"):
        return None
    _AVVIATO = True

    def lavoro() -> None:
        _priorita_bassa()
        try:
            with _turno(blocco):
                riscalda(app)
        except Exception:
            _STATO["stato"] = "interrotto"
            _log.warning("Riscaldamento all'avvio non completato", exc_info=True)

    filo = threading.Thread(target=lavoro, name="riscaldamento-avvio", daemon=True)
    filo.start()
    return filo


__all__ = ["MODULI", "PASSI_DELLO_STUDIO", "riscalda", "riscalda_in_sfondo", "stato"]
