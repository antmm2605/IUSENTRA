"""Client del modello piccolo che sceglie lo strumento (server llama.cpp con API OpenAI).

Il modello è un aiuto, non una fonte: risponde con la chiamata JSON degli strumenti e ogni chiamata passa poi dal
validatore (``lex.strumenti.validatore``). Se il server non risponde entro il tempo (4 s), risponde male o non è
configurato, il chiamante resta con le sole regole: ``ModelloNonDisponibile`` lo dice senza fermare Lex.

Riscaldamento: la prima chiamata a un server (o la prima dopo un ritardo) ha un limite più largo, 15 s, perché a server
appena avviato la prima risposta deve leggere tutte le istruzioni e supera i 4 s; ``riscalda`` fa la stessa chiamata di
prova all'avvio. Un ritardo non spegne il modello: la domanda seguente si ritenta subito, con il limite largo; solo
dopo 3 ritardi consecutivi, o se il server rifiuta la connessione (spento), non si interroga per un'attesa breve
(predefinita 10 s) che raddoppia fino a 60 s se le mancate risposte si ripetono. La prima risposta buona azzera tutto.
L'esclusione dopo un ritardo si conta in domande, non in secondi: una misura che fa molte domande in pochi secondi
non resta senza modello per un solo ritardo a freddo.

Quale modello: quello addestrato sulla scelta dello strumento, con le stesse istruzioni (la mappa degli strumenti e
``REGOLE``): ``~/modelli-prova/iusentra-lex-v2-strumenti.q4_k_m.gguf`` (QLoRA ``soup-strumenti-v2.yaml`` su
``addestramento/train.jsonl``, in ``~/iusentra-controlli/lex/strumenti/addestramento``). NON il classificatore
della porta 8097 (``iusentra-lex-classificatore``): è addestrato su un altro compito e su un'altra istruzione di sistema
(regola giuridica e lato della parte, ``{"regola": …}``) e serve la variante S degli strumenti legali, non questa scelta.
La v7 degli strumenti (``soup-strumenti-v7.yaml``) non è ancora stata addestrata.

Avvio del server (llama.cpp), su una porta sua (8095, la stessa di ``misura.py`` e di ``addestramento/lancia.sh``): il
modello deve rispondere senza ragionare, altrimenti scrive il ragionamento prima del JSON, supera i 4 s e Lex resta con
le regole. Va avviato con ``--reasoning off`` e con la cache dei prompt limitata (``--cache-ram 256``: senza limite il
server cresce fino a 8-9 GB di memoria)::

    llama-server --model ~/modelli-prova/iusentra-lex-v2-strumenti.q4_k_m.gguf --alias strumenti --host 127.0.0.1 \
      --port 8095 --ctx-size 4096 --parallel 1 --gpu-layers auto --fit on --reasoning off --cache-ram 256

Configurazione (variabili d'ambiente, tutte facoltative; senza URL il modello non si interroga):
- ``LEX_STRUMENTI_MODELLO_URL``: es. ``http://127.0.0.1:8095/v1``;
- ``LEX_STRUMENTI_MODELLO_NOME``: nome del modello servito (llama.cpp lo ignora se ne serve uno solo);
- ``LEX_STRUMENTI_MODELLO_TIMEOUT``: secondi, predefinito 4;
- ``LEX_STRUMENTI_MODELLO_RISCALDAMENTO``: secondi della prima chiamata (riscaldamento), predefinito 15;
- ``LEX_STRUMENTI_MODELLO_PAUSA``: secondi di attesa dopo una mancata risposta prima del nuovo tentativo, predefinito
  10 (raddoppia a ogni mancata risposta consecutiva, fino a 60).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from .mappa import per_il_modello

# Le stesse regole del prompt di addestramento (genera_dataset.istruzioni): il modello è stato addestrato su questo testo.
REGOLE = ('Regole: rispondi SOLO con JSON {"strumenti": [{"nome": ..., "parametri": {...}}]}, nell\'ordine in cui vanno usati; '
          "lista vuota se la domanda non chiede informazioni. Date in gg/mm/aaaa. Gli strumenti del fascicolo solo se c'è un "
          'fascicolo aperto ("fascicolo": "corrente"). Non inventare dati: metti nei parametri solo ciò che la domanda dice.')


class ModelloNonDisponibile(Exception):
    """Server spento, lento oltre il tempo massimo o risposta non leggibile: si resta con le regole."""


@lru_cache(maxsize=1)
def istruzioni() -> str:
    return per_il_modello() + "\n\n" + REGOLE


@dataclass(frozen=True)
class ConfigModello:
    url: str = ""
    nome: str = ""
    timeout: float = 4.0
    riscaldamento: float = 15.0  # limite della prima chiamata a freddo (e della prima dopo un ritardo)

    @classmethod
    def da_ambiente(cls) -> ConfigModello:
        def secondi(nome: str, predefinito: float) -> float:
            try:
                return float(os.environ.get(nome, str(predefinito)))
            except ValueError:
                return predefinito

        return cls(os.environ.get("LEX_STRUMENTI_MODELLO_URL", "").strip(), os.environ.get("LEX_STRUMENTI_MODELLO_NOME", "").strip(),
                   secondi("LEX_STRUMENTI_MODELLO_TIMEOUT", 4.0), secondi("LEX_STRUMENTI_MODELLO_RISCALDAMENTO", 15.0))

    @property
    def attivo(self) -> bool:
        return bool(self.url)


# Dopo una mancata risposta il server non si interroga per un'attesa breve, poi si riprova: Lex resta intanto con le
# sole regole senza far aspettare l'avvocato 4 secondi a ogni domanda (``LEX_STRUMENTI_MODELLO_PAUSA``, secondi,
# predefinito 10). Le mancate risposte consecutive raddoppiano l'attesa fino a ``PAUSA_MASSIMA``; una risposta la azzera.
PAUSA_PREDEFINITA = 10.0
PAUSA_MASSIMA = 60.0
RITARDI_PRIMA_DELLA_PAUSA = 3  # ritardi consecutivi (server acceso ma lento) prima dell'attesa in secondi
_FERMO_FINO_A: dict[str, float] = {}
_MANCATE: dict[str, int] = {}
_RITARDI: dict[str, int] = {}
_CALDI: set[str] = set()  # server che hanno già risposto: la chiamata ha il limite normale


def _pausa(mancate: int = 1) -> float:
    try:
        base = max(0.0, float(os.environ.get("LEX_STRUMENTI_MODELLO_PAUSA", str(PAUSA_PREDEFINITA))))
    except ValueError:
        base = PAUSA_PREDEFINITA
    return min(base * 2 ** max(0, mancate - 1), max(base, PAUSA_MASSIMA))


def _mancata_risposta(config: ConfigModello) -> None:
    """Server spento o risposta illeggibile: attesa in secondi prima del nuovo tentativo."""
    _MANCATE[config.url] = _MANCATE.get(config.url, 0) + 1
    _FERMO_FINO_A[config.url] = time.monotonic() + _pausa(_MANCATE[config.url])


def _ritardo(config: ConfigModello) -> None:
    """Server acceso ma lento (a freddo, o occupato dalla richiesta abbandonata): la domanda seguente si ritenta subito
    con il limite del riscaldamento; l'attesa in secondi solo dopo ``RITARDI_PRIMA_DELLA_PAUSA`` ritardi di fila."""
    _CALDI.discard(config.url)
    _RITARDI[config.url] = _RITARDI.get(config.url, 0) + 1
    if _RITARDI[config.url] >= RITARDI_PRIMA_DELLA_PAUSA:
        _mancata_risposta(config)


def _risposta_ricevuta(config: ConfigModello) -> None:
    _MANCATE.pop(config.url, None)
    _RITARDI.pop(config.url, None)
    _FERMO_FINO_A.pop(config.url, None)
    _CALDI.add(config.url)


def _limite(config: ConfigModello) -> float:
    return config.timeout if config.url in _CALDI else max(config.timeout, config.riscaldamento)


def _e_un_ritardo(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError)


def in_pausa(config: ConfigModello) -> bool:
    return time.monotonic() < _FERMO_FINO_A.get(config.url, 0.0)


def riapri(config: ConfigModello | None = None) -> None:
    """Toglie la pausa (per le prove, o dopo aver riavviato il server)."""
    if config is None:
        _FERMO_FINO_A.clear()
        _MANCATE.clear()
        _RITARDI.clear()
        _CALDI.clear()
    else:
        _risposta_ricevuta(config)
        _CALDI.discard(config.url)


def riscalda(config: ConfigModello) -> bool:
    """Chiamata di prova all'avvio, con il limite largo: il server legge le istruzioni una volta e le tiene in cache, e
    la prima domanda vera risponde nel tempo normale. Vero se il server ha risposto."""
    if not config.attivo:
        return False
    try:
        chiedi("prova", False, config)
    except ModelloNonDisponibile:
        return False
    return True


def messaggio_utente(domanda: str, fascicolo_aperto: bool) -> str:
    return ("[fascicolo aperto] " if fascicolo_aperto else "") + domanda


def chiedi(domanda: str, fascicolo_aperto: bool, config: ConfigModello, *, schema: dict[str, Any] | None = None,
           nota: str = "") -> Any:
    """La lista ``strumenti`` proposta dal modello (non ancora validata). ``schema``: decodifica vincolata."""
    if not config.attivo:
        raise ModelloNonDisponibile("modello non configurato")
    if in_pausa(config):
        raise ModelloNonDisponibile("modello in pausa dopo una mancata risposta")
    utente = messaggio_utente(domanda, fascicolo_aperto) + (f"\n{nota}" if nota else "")
    # Niente ragionamento anche dalla richiesta (i template che lo prevedono lo leggono qui), oltre a ``--reasoning off``.
    corpo: dict[str, Any] = {"model": config.nome or "lex", "temperature": 0, "max_tokens": 400,
                             "chat_template_kwargs": {"enable_thinking": False},
                             "messages": [{"role": "system", "content": istruzioni()}, {"role": "user", "content": utente}]}
    if schema is not None:
        corpo["response_format"] = {"type": "json_schema", "json_schema": {"name": "strumenti", "strict": True, "schema": schema}}
    req = urllib.request.Request(config.url.rstrip("/") + "/chat/completions", data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=_limite(config)) as r:
            testo = json.loads(r.read())["choices"][0]["message"]["content"]
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        if _e_un_ritardo(exc):
            _ritardo(config)
        else:
            _mancata_risposta(config)
        raise ModelloNonDisponibile(f"{type(exc).__name__}: {exc}") from exc
    _risposta_ricevuta(config)
    inizio, fine = (testo or "").find("{"), (testo or "").rfind("}")
    try:
        risposta = json.loads(testo[inizio:fine + 1])
    except ValueError:
        return [{"__non_json__": (testo or "")[:200]}]
    return risposta.get("strumenti") if isinstance(risposta, dict) else risposta


__all__ = ["REGOLE", "ConfigModello", "ModelloNonDisponibile", "chiedi", "in_pausa", "istruzioni", "messaggio_utente", "riapri", "riscalda"]
