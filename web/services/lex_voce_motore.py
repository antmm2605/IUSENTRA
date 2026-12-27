"""Il motore del modello della voce di Lex: dove gira, quando aspettarlo, quando caricarlo (24/12/2026).

Riformulare una risposta richiede un modello veloce. Il motore è il PC dello studio (scheda grafica, attraverso il
ponte privato di ``lex_pc_privato``) oppure l'Ollama dello stesso host; mai un servizio esterno, perché i dati dei
clienti non escono dallo studio (art. 5 GDPR, minimizzazione). Un motore lento non fa mai aspettare l'avvocato:
per quel solo motore si fa una pausa e Lex legge la frase dei dati, identica.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple

import requests

_log = logging.getLogger(__name__)
MODELLO_PREDEFINITO = "gemma3:4b"


def modello() -> str:
    return (os.getenv("PCT_LEX_VOCE_MODELLO", "").strip() or MODELLO_PREDEFINITO)


def _indirizzo() -> str:
    from lex.providers.ollama_provider import _resolve_runtime

    return str(_resolve_runtime().get("base_url") or "http://127.0.0.1:11434").rstrip("/")


def _acceso(nome: str) -> bool:
    return os.getenv(nome, "").strip().lower() in {"1", "true", "si", "sì", "yes", "on"}


def _keep_alive() -> str:
    return os.getenv("PCT_LEX_VOCE_KEEP_ALIVE", "").strip() or "30m"


class Motore(NamedTuple):
    """Dove gira il modello della voce: indirizzo, intestazioni, scheda grafica (None: si ricava dallo stato di
    Ollama), se è il ponte verso il PC dello studio."""
    base: str
    intestazioni: dict
    veloce: bool | None
    ponte: bool = False


# Riformulare una risposta intera richiede un modello veloce (scheda grafica). Sul server senza scheda grafica il
# modello scrive circa 7 parole al secondo e una risposta richiede 10-20 s (prova a voce in produzione del 24/12/2026).
# Il server usa quindi il PC dello studio (``lex_pc_privato``); con ``PCT_LEX_VOCE_SOLO_PC=1`` (produzione), se il PC
# non risponde Lex legge subito la frase dei dati, senza chiamare il motore lento e senza togliergli Lex AI dalla
# memoria. Per l'Ollama dello stesso host la scheda grafica si legge dallo stato dei modelli in memoria
# (``size_vram``), oppure si dichiara con ``PCT_LEX_VOCE_SCHEDA_GRAFICA`` (1 o 0).
ATTESA_VOCE_PREDEFINITA = 4.0
PAUSA_SE_LENTO = 900.0     # motore senza scheda grafica: per un quarto d'ora si legge la frase dei dati
PAUSA_SE_LENTO_PC = 60.0   # scheda grafica occupata o modello scarico: si riprova dopo un minuto, o appena caricato
_lento: dict[str, float] = {}
_scheda_vista: dict[str, bool] = {}  # motore -> scheda grafica vista nei modelli in memoria
_preparato_alle: dict[str, float] = {}  # motore -> ultima preparazione (ogni studio ha il proprio motore)
_in_corso: set[str] = set()  # motori con un lavoro in sottofondo già avviato
_blocco = threading.Lock()


def attesa_voce() -> float:
    try:
        return float(os.getenv("PCT_LEX_VOCE_PARLA_ATTESA", "") or ATTESA_VOCE_PREDEFINITA)
    except ValueError:
        return ATTESA_VOCE_PREDEFINITA


class Lento(Exception):
    """Il modello non ha risposto in tempo."""


def _scheda_dichiarata() -> bool | None:
    valore = os.getenv("PCT_LEX_VOCE_SCHEDA_GRAFICA", "").strip().lower()
    if valore in {"1", "true", "si", "sì", "yes", "on"}:
        return True
    if valore in {"0", "false", "no", "off"}:
        return False
    return None


def _destinazione() -> Motore | None:
    """Il PC dello studio se raggiungibile; altrimenti l'Ollama dello stesso host, salvo ``PCT_LEX_VOCE_SOLO_PC``."""
    from web.services.lex_pc_privato import disponibile

    pc = disponibile()
    if pc:
        return Motore(pc[0], pc[1], True, True)
    if _acceso("PCT_LEX_VOCE_SOLO_PC"):
        return None
    return Motore(_indirizzo(), {}, _scheda_dichiarata())


def _in_pausa(motore: Motore) -> bool:
    return time.monotonic() < _lento.get(motore.base, 0.0)


def scegli() -> Motore | None:
    """Il motore da usare in questo turno, oppure None (nessun motore, o motore in pausa perché lento)."""
    motore = _destinazione()
    return None if motore is None or _in_pausa(motore) else motore


def _in_memoria(motore: Motore) -> list[dict] | None:
    """I modelli in memoria secondo Ollama (``/api/ps``); None se il motore non risponde o risponde con un errore."""
    try:
        risposta = requests.get(f"{motore.base}/api/ps", headers=motore.intestazioni, timeout=(1.0, 1.5))
        risposta.raise_for_status()
        dati = risposta.json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(dati, dict):
        return None
    return [m for m in dati.get("models") or [] if isinstance(m, dict)]


def _caricato(motore: Motore, modelli: list[dict] | None = None) -> bool | None:
    """Il modello della voce è già in memoria? None se il motore non risponde o risponde con un errore."""
    modelli = _in_memoria(motore) if modelli is None else modelli
    if modelli is None:
        return None
    return any(str(m.get("name") or m.get("model")) == modello() for m in modelli)


def _con_scheda(motore: Motore, modelli: list[dict], *, nel_dubbio: bool) -> bool:
    """Il motore usa la scheda grafica? Dichiarato, oppure letto dai modelli in memoria; ``nel_dubbio`` se è vuota."""
    if motore.veloce is not None:
        return motore.veloce
    if not modelli:
        # Memoria vuota (Ollama scarica i modelli dopo un periodo senza chiamate): vale quanto visto l'ultima volta,
        # anche prima di un riavvio dell'app; mai visto, ``nel_dubbio``: caricare non toglie nulla a nessuno.
        vista = _scheda_vista.get(motore.base)
        vista = _scheda_ricordata(motore.base) if vista is None else vista
        return nel_dubbio if vista is None else vista
    vista = any(_numero(m.get("size_vram")) > 0 for m in modelli)
    if _scheda_vista.get(motore.base) is not vista:
        _scheda_vista[motore.base] = vista
        _ricorda_scheda(motore.base, vista)
    return vista


# Quanto visto della scheda grafica resta anche dopo un riavvio dell'app e vale per tutti i processi: dopo il riavvio
# Ollama era scarico e, senza ricordo, il modello della voce non si precaricava (prova a voce del 25/12/2026: 12,8 s
# per il primo seguito). Contiene solo indirizzi dei motori e un sì o un no.
_FILE_SCHEDA = Path(tempfile.gettempdir()) / "iusentra-lex-voce-scheda.json"


def _letti() -> dict:
    try:
        dati = json.loads(_FILE_SCHEDA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dati if isinstance(dati, dict) else {}


def _scheda_ricordata(base: str) -> bool | None:
    valore = _letti().get(base)
    return valore if isinstance(valore, bool) else None


def _ricorda_scheda(base: str, vista: bool) -> None:
    with _blocco:
        dati = _letti()
        if dati.get(base) is vista:
            return
        dati[base] = vista
        provvisorio = _FILE_SCHEDA.with_name(f"{_FILE_SCHEDA.name}.{os.getpid()}.tmp")
        try:
            provvisorio.write_text(json.dumps(dati), encoding="utf-8")
            os.replace(provvisorio, _FILE_SCHEDA)
        except OSError as exc:
            _log.warning("Scheda grafica della voce non ricordata (%s)", type(exc).__name__)


def _numero(valore) -> int:
    try:
        return int(valore or 0)
    except (TypeError, ValueError):
        return 0


def _carica(motore: Motore) -> bool:
    """Carica il modello della voce (in un thread: chi interrompe la richiesta annullerebbe il caricamento)."""
    try:
        risposta = requests.post(f"{motore.base}/api/generate", headers=motore.intestazioni, timeout=180,
                                 json={"model": modello(), "stream": False, "keep_alive": _keep_alive()})
        risposta.raise_for_status()
        return True
    except requests.RequestException as exc:
        _log.warning("Modello della voce non caricato (%s)", type(exc).__name__)
        return False


def _in_sottofondo(funzione, base: str, *argomenti) -> None:
    """Un solo lavoro in sottofondo per motore: più turni lenti non avviano più caricamenti, che occuperebbero i posti
    del ponte e farebbero rispondere «occupato» alla voce fino alla fine."""
    with _blocco:
        if base in _in_corso:
            return
        _in_corso.add(base)

    def lavoro():
        try:
            funzione(*argomenti)
        finally:
            with _blocco:
                _in_corso.discard(base)

    threading.Thread(target=lavoro, name="lex-voce", daemon=True).start()


def _prepara_motore(motore: Motore) -> None:
    """Carica il modello della voce se è scarico e il motore ha certamente la scheda grafica."""
    modelli = _in_memoria(motore)
    if modelli is None:
        return
    con_scheda = _con_scheda(motore, modelli, nel_dubbio=False)  # sempre: così la scheda vista resta nota
    if con_scheda and _caricato(motore, modelli) is False:
        _carica(motore)


def _prepara_pc(dati) -> None:
    from web.services.lex_pc_privato import raggiungibile

    motore = Motore(dati[0], dati[1], True, True)
    if raggiungibile(dati) and not _in_pausa(motore):
        _prepara_motore(motore)


def _legge_una_parola() -> None:
    from lex.harness import vicini

    try:
        vicini.embed(["pronto"], timeout=20.0)
    except Exception as exc:  # senza, decidono le regole
        _log.info("Riconoscimento del significato non pronto (%s)", type(exc).__name__)


def prepara_significati() -> None:
    """Il modello che riconosce l'argomento, piccolo, pronto prima della domanda: da scarico costa oltre un secondo."""
    if _tocca("significati"):
        _in_sottofondo(_legge_una_parola, "significati")


def _tocca(chiave: str) -> bool:
    """True al più ogni 30 s per la stessa preparazione."""
    with _blocco:
        adesso = time.monotonic()
        if adesso - _preparato_alle.get(chiave, -1e9) < 30:
            return False
        _preparato_alle[chiave] = adesso
        return True


def prepara() -> None:
    """All'inizio di ogni turno, senza far aspettare l'avvocato: se il motore con scheda grafica ha il modello della voce
    scarico, lo carica in sottofondo (al più ogni 30 s per motore). Le verifiche di rete girano tutte nel thread."""
    from web.services.lex_pc_privato import ponte

    dati = ponte()  # nessuna chiamata di rete: legge solo configurazione e studio della richiesta
    if dati is None and (_acceso("PCT_LEX_VOCE_SOLO_PC") or _scheda_dichiarata() is False):
        return
    base = dati[0] if dati is not None else _indirizzo()
    if not _tocca(base):
        return
    if dati is not None:
        _in_sottofondo(_prepara_pc, base, dati)
    else:
        _in_sottofondo(_prepara_motore, base, Motore(base, {}, _scheda_dichiarata()))


def _dopo_il_ritardo(motore: Motore) -> None:
    """In sottofondo, dopo una risposta in ritardo: con la scheda grafica si carica il modello se era scarico e, appena
    pronto, la voce riprende; senza scheda grafica la pausa diventa di un quarto d'ora e nulla si carica."""
    modelli = _in_memoria(motore)
    if modelli is None:
        return
    if not _con_scheda(motore, modelli, nel_dubbio=True):
        _lento[motore.base] = time.monotonic() + PAUSA_SE_LENTO
        _log.info("Voce naturale di Lex sospesa per %d minuti: il modello è troppo lento", PAUSA_SE_LENTO // 60)
        return
    if _caricato(motore, modelli) is False and _carica(motore):
        _lento.pop(motore.base, None)


def rallentato(motore: Motore) -> None:
    """Il motore non ha risposto in tempo: pausa subito per quel solo motore, il resto si decide in sottofondo."""
    if motore.veloce is False:
        _lento[motore.base] = time.monotonic() + PAUSA_SE_LENTO
        _log.info("Voce naturale di Lex sospesa per %d minuti: il modello è troppo lento", PAUSA_SE_LENTO // 60)
        return
    _lento[motore.base] = time.monotonic() + PAUSA_SE_LENTO_PC
    _in_sottofondo(_dopo_il_ritardo, motore.base, motore)


def chiama(messaggi: list[dict[str, str]], *, massimo: int, attesa: float, motore: Motore,
           temperatura: float = 0.3) -> str | None:
    """Una risposta del modello, o None se non arriva: la conversazione non si blocca mai. ``Lento`` se scade il tempo."""
    try:
        risposta = requests.post(f"{motore.base}/api/chat", headers=motore.intestazioni, timeout=(1.5, attesa), json={
            "model": modello(), "messages": messaggi, "stream": False, "keep_alive": _keep_alive(),
            "options": {"temperature": temperatura, "num_predict": massimo},
        })
        risposta.raise_for_status()
        dati = risposta.json()
        messaggio = dati.get("message") if isinstance(dati, dict) else None
        return str((messaggio or {}).get("content") or "").strip() or None
    except requests.ConnectionError as exc:  # anche ConnectTimeout: il motore non risponde, non è lento
        _log.warning("Voce naturale di Lex non disponibile (%s)", type(exc).__name__)
        if motore.ponte:
            from web.services.lex_pc_privato import segna_non_raggiungibile

            segna_non_raggiungibile()
        return None
    except requests.Timeout as exc:
        _log.warning("Voce naturale di Lex non disponibile (%s)", type(exc).__name__)
        raise Lento from exc
    except (requests.RequestException, ValueError, AttributeError) as exc:
        _log.warning("Voce naturale di Lex non disponibile (%s)", type(exc).__name__)
        return None
