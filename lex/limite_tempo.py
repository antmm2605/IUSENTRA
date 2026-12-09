"""Limite di tempo e di carico lato server per una richiesta a Lex.

Con il worker gthread un thread bloccato (archivio lento, disco saturo) restava occupato fino a 7 minuti. Il calcolo
della risposta gira in un esecutore dedicato e limitato:
- dopo ``LEX_RICHIESTA_SECONDI`` (60 s) la richiesta riceve un messaggio chiaro e il thread del server torna libero;
- i posti dell'esecutore sono contati da un semaforo (``LEX_RICHIESTE_PARALLELE``, 4) acquisito senza attesa e
  rilasciato quando il calcolo finisce davvero: un calcolo scaduto continua a occupare il suo posto finché termina,
  quindi i calcoli in sfondo non possono superare il limite;
- ogni utente o sessione ha al massimo ``LEX_RICHIESTE_PER_UTENTE`` (2) calcoli in corso: un solo utente non riempie
  il pool;
- il testo in ingresso oltre ``LEX_TESTO_MASSIMO`` (20.000 caratteri) non si elabora: un calcolo non può crescere con
  l'ingresso oltre quel limite;
- Lex risponde sempre (06/12/2026): una richiesta che trova i posti occupati **attende** fino a ``LEX_ATTESA_POSTO``
  secondi (20) invece di essere respinta subito, e una richiesta scaduta **libera subito il posto dell'utente**: il
  calcolo che prosegue in sfondo occupa solo il suo posto dell'esecutore. Prima un calcolo scaduto teneva occupato il
  posto dell'utente fino alla fine, e con il disco lento l'avvocato riceveva «Hai già altre richieste in corso» a ogni
  domanda successiva.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as _Scaduto
from typing import Any, Callable

_log = logging.getLogger(__name__)
_PARALLELE = int(os.environ.get("LEX_RICHIESTE_PARALLELE", "4"))
_PER_UTENTE = int(os.environ.get("LEX_RICHIESTE_PER_UTENTE", "2"))
TESTO_MASSIMO = int(os.environ.get("LEX_TESTO_MASSIMO", "20000"))
_ESECUTORE = ThreadPoolExecutor(max_workers=_PARALLELE, thread_name_prefix="lex-richiesta")
_POSTI = threading.BoundedSemaphore(_PARALLELE)
_ATTESA = float(os.environ.get("LEX_ATTESA_POSTO", "20"))
_UTENTI: dict[str, int] = {}
_BLOCCO_UTENTI = threading.Condition()

MESSAGGIO_TEMPO = ("**Lex non ha completato la risposta entro {secondi} secondi.**\n- Il sistema è sotto carico o un archivio "
                   "consultato non risponde. La richiesta è stata interrotta per non bloccare l'applicazione: riprova fra "
                   "qualche minuto. Nessun atto è stato salvato, firmato o inviato.")
MESSAGGIO_PIENO = ("**Lex è occupato da altre richieste.**\n- Riprova fra qualche istante. Nessun atto è stato salvato, firmato "
                   "o inviato.")
MESSAGGIO_UTENTE = ("**Hai già altre richieste a Lex in corso.**\n- Attendi che finiscano prima di inviarne un'altra. Nessun "
                    "atto è stato salvato, firmato o inviato.")
MESSAGGIO_LUNGO = ("**Il testo inviato a Lex è troppo lungo ({lunghezza} caratteri, massimo {massimo}).**\n- Riassumi i fatti "
                   "essenziali o allega i documenti al fascicolo: Lex li legge dal fascicolo.")


def risposta_messaggio(testo: str, motivo: str):
    from flask import Response

    payload = {"ok": False, "query_type": "lex_limite_tempo", "answer": testo, "sources": [], "citations": [],
               "confidence": 0.0, "confidence_label": "bassa", "confidence_reason": motivo, "disable_exports": True}

    def genera():
        yield f"data: {json.dumps({'payload': payload})}\n\n"
        yield "data: [DONE]\n\n"

    return Response(genera(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def lunghezza_ingresso(dati: dict[str, Any]) -> int:
    """Caratteri del testo inviato a Lex: domanda e contenuti dei messaggi."""
    totale = len(str((dati or {}).get("question") or ""))
    for m in (dati or {}).get("messages") or []:
        if isinstance(m, dict):
            totale += len(str(m.get("content") or ""))
    return totale


def limita_cronologia_chat(dati: dict[str, Any]) -> dict[str, Any]:
    """Conserva i turni più recenti entro il limite senza tagliare la domanda."""
    messaggi = dati.get("messages")
    if not isinstance(messaggi, list) or lunghezza_ingresso(dati) <= TESTO_MASSIMO:
        return dati
    resto = TESTO_MASSIMO - len(str(dati.get("question") or ""))
    inizio = len(messaggi)
    for indice in range(len(messaggi) - 1, -1, -1):
        m = messaggi[indice]
        if not isinstance(m, dict):
            continue
        resto -= len(str(m.get("content") or ""))
        if resto < 0:
            break
        if m.get("role") == "user":
            inizio = indice
    if inizio == len(messaggi) and any(isinstance(m, dict) and m.get("role") == "user" for m in messaggi):
        # Mantiene il normale errore quando eccede la domanda corrente.
        return dati
    return {**dati, "messages": messaggi[inizio:]}


def _prendi_utente(chiave: str, attesa: float = 0.0) -> bool:
    """Prende un posto dell'utente, attendendo fino a ``attesa`` secondi che uno si liberi."""
    with _BLOCCO_UTENTI:
        if not _BLOCCO_UTENTI.wait_for(lambda: _UTENTI.get(chiave, 0) < _PER_UTENTE, timeout=max(0.0, attesa)):
            return False
        _UTENTI[chiave] = _UTENTI.get(chiave, 0) + 1
        return True


def _rilascia_utente(chiave: str) -> None:
    with _BLOCCO_UTENTI:
        resto = _UTENTI.get(chiave, 1) - 1
        if resto > 0:
            _UTENTI[chiave] = resto
        else:
            _UTENTI.pop(chiave, None)
        _BLOCCO_UTENTI.notify_all()


def _materializza(risposta: Any) -> Any:
    """Una risposta in streaming si consuma qui, nel thread del calcolo e nel suo contesto di richiesta.

    Il generatore di ``stream_with_context`` creato nel thread dell'esecutore conserva il contesto copiato: consumato
    poi dal thread del server lo rimetteva in cima e ne eseguiva di nuovo la chiusura (teardown ripetuti, connessioni
    SQLite chiuse da un thread diverso, ``LookupError`` sul contesto con il client di prova). Consumarlo qui fa anche
    rientrare la generazione del testo nel tempo massimo, che altrimenti proseguiva dopo la risposta.
    """
    from flask import Response

    if not isinstance(risposta, Response) or not risposta.is_streamed:
        return risposta
    try:
        corpo = b"".join(parte if isinstance(parte, bytes) else str(parte).encode("utf-8") for parte in risposta.response)
    finally:
        risposta.close()
    intestazioni = [(nome, valore) for nome, valore in risposta.headers.items()
                    if nome.lower() not in {"content-length", "transfer-encoding"}]
    return Response(corpo, status=risposta.status_code, headers=intestazioni)


def con_limite(calcolo: Callable[[], Any], *, secondi: float | None = None, chiave: str = "", dati: dict | None = None):
    """Esegue ``calcolo`` nel contesto della richiesta corrente, entro tempo, posti e lunghezza massimi."""
    from flask import copy_current_request_context, g

    secondi = float(os.environ.get("LEX_RICHIESTA_SECONDI", "60")) if secondi is None else secondi
    if dati is not None and lunghezza_ingresso(dati) > TESTO_MASSIMO:
        return risposta_messaggio(MESSAGGIO_LUNGO.format(lunghezza=lunghezza_ingresso(dati), massimo=TESTO_MASSIMO),
                                  "testo oltre il massimo")
    chiave = chiave or "anonimo"
    attesa = _ATTESA
    inizio = time.monotonic()
    if not _prendi_utente(chiave, attesa):
        return risposta_messaggio(MESSAGGIO_UTENTE, "richieste dell'utente già in corso")
    resto_attesa = max(0.0, attesa - (time.monotonic() - inizio))
    preso = _POSTI.acquire(timeout=resto_attesa) if resto_attesa > 0 else _POSTI.acquire(blocking=False)
    if not preso:
        _rilascia_utente(chiave)
        return risposta_messaggio(MESSAGGIO_PIENO, "esecutore di Lex pieno")
    stato_g = dict(vars(g))

    @copy_current_request_context
    def esegui():
        for nome, valore in stato_g.items():
            setattr(g, nome, valore)
        return _materializza(calcolo())

    una_volta = threading.Lock()

    def libera_utente():
        # Una sola volta: alla scadenza della richiesta oppure alla fine del calcolo, quale arriva prima.
        if una_volta.acquire(blocking=False):
            _rilascia_utente(chiave)

    def finito(_):
        _POSTI.release()
        libera_utente()

    try:
        futuro = _ESECUTORE.submit(esegui)
    except Exception:
        finito(None)
        raise
    futuro.add_done_callback(finito)
    try:
        return futuro.result(timeout=secondi)
    except _Scaduto:
        libera_utente()  # il calcolo prosegue in sfondo sul suo posto dell'esecutore, l'utente può già chiedere altro
        _log.warning("Lex: richiesta oltre %.0f s, risposta di cortesia (il calcolo termina in sfondo)", secondi)
        return risposta_messaggio(MESSAGGIO_TEMPO.format(secondi=int(secondi)), f"oltre {int(secondi)} s")
