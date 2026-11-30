"""Classificatore degli strumenti di Lex: primo segnale per la scelta della regola, mai fonte di norme o risposte.

Un modello piccolo (QLoRA della v1-punti, GGUF servito da llama.cpp) legge la domanda e propone lo strumento (id della
regola), il lato della parte assistita e una confidenza. Ogni uscita si controlla sul catalogo: id inesistente o lato non
ammesso per quella regola, e l'uscita si scarta come se il modello non avesse risposto. La precedenza è delle regole
deterministiche quando riconoscono con sicurezza; il modello interviene dove tacciono o sono incerte, e quando il lato
non si capisce; in disaccordo su strumenti diversi Lex chiede una precisazione (fattispecie.scegli_con_classificatore).
Norme, termini e testo della risposta non passano mai dal modello.

Acceso solo se è impostato LEX_CLASSIFICATORE_URL (per esempio http://127.0.0.1:8097/v1). Se il server non risponde
entro LEX_CLASSIFICATORE_TIMEOUT secondi (predefinito 2; alla prima chiamata e dopo un ritardo il limite largo di
attesa.py), o risponde in modo non valido, si torna alle sole regole per quella domanda.

Confidenza: è la probabilità che il modello assegna ai token dell'id della regola (dai logprobs di llama.cpp), non un
numero dichiarato dal modello; il campo «confidenza» della risposta JSON è solo di formato.
"""
from __future__ import annotations

import json
import logging
import math
import os
import urllib.error
import urllib.request

from dataclasses import dataclass, field
from functools import lru_cache

_log = logging.getLogger(__name__)

# Le stesse istruzioni dell'addestramento (~/iusentra-controlli/lex/classificatore/addestramento/prepara.py).
ISTRUZIONI = (
    "Sei il classificatore di Lex (IUSENTRA). Leggi la domanda e indica lo strumento giuridico (id della regola) "
    "e il lato della parte assistita (attivo = chi agisce, passivo = chi subisce l'iniziativa, null se non rileva). "
    "Rispondi solo con una riga JSON: {\"regola\": id, \"lato\": ..., \"confidenza\": \"alta\"}. "
    "Se la domanda è vaga, ambigua o fuori dalle materie: {\"regola\": null, \"precisazione\": domanda da fare, "
    "\"candidati\": [id possibili]}."
)

# Strumenti con lo stesso contenuto in due cataloghi (regole di lex-regole e schede per materia): per il classificatore
# sono la stessa scelta; vince la regola che le regole deterministiche riconoscono, e non si chiede mai di scegliere fra due
# voci dello stesso gruppo.
EQUIVALENTI: tuple[frozenset[str], ...] = tuple(frozenset(g) for g in (
    {"decreto_ingiuntivo", "mon_ricorso_credito"},
    {"opposizione_decreto_ingiuntivo", "mon_opposizione_di"},
    {"sequestro_conservativo", "cau_sequestro"},
    {"pignoramento_terzi", "es_pignoramento_terzi"},
    {"ricerca_beni", "es_ricerca_beni"},
    {"garanzia_conformita", "cons_garanzia"},
    {"consumatore", "cons_foro"},
    {"disconoscimento_paternita", "fam_disconoscimento"},
    {"ordini_protezione", "fam_ordini_protezione"},
    {"appello_lavoro", "lav_appello"},
    {"crediti_lavoro", "lav_crediti"},
    {"negoziazione_familiare", "fam_negoziazione"},
    {"modifica_condizioni", "fam_modifica_condizioni"},
    {"sinistro_stradale", "rc_sinistro"},
    {"restituzione_canone_non_registrato", "loc_canone_nero"},
    {"esecuzione_contro_pa", "pi_esecuzione_pa"},
    {"recesso_contratto", "con_recesso"},
))


def equivalenti(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return a == b or any(a in g and b in g for g in EQUIVALENTI)


SOGLIA_ALTA = float(os.environ.get("LEX_CLASSIFICATORE_SOGLIA", "0.80"))
# Avvio a freddo, ritardi e pausa: attesa.py (limite largo alla prima chiamata, pausa solo dopo tre ritardi di fila o a
# server spento).
from .attesa import CLASSIFICATORE as _SERVIZIO  # noqa: E402


@dataclass(frozen=True)
class Esito:
    regola: str | None            # id della regola proposta; None = domanda vaga, ambigua o fuori materia
    lato: str | None              # "attivo", "passivo" o None
    confidenza: float             # 0..1, probabilità dei token dell'id
    candidati: tuple[str, ...] = field(default_factory=tuple)   # seconde scelte (id esistenti), in ordine
    precisazione: str = ""        # domanda di precisazione proposta dal modello (solo per regola None)

    @property
    def alta(self) -> bool:
        return self.regola is not None and self.confidenza >= SOGLIA_ALTA


def attivo() -> bool:
    return bool(os.environ.get("LEX_CLASSIFICATORE_URL", "").strip())


def _id_validi() -> frozenset[str]:
    from .fattispecie import REGOLE

    return frozenset(r[0] for r in REGOLE)


@lru_cache(maxsize=1)
def _lati() -> dict[str, str | None]:
    """Il lato ammesso per ogni regola, dal catalogo del significato (lo stesso dei dati di addestramento)."""
    from .significato import voci

    return {v.regola: v.lato for v in voci()}


def _gbnf_stringa(t: str) -> str:
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'


def grammatica(ammessi: tuple[str, ...] | None = None, con_negativo: bool = True) -> str:
    """Grammatica GBNF della risposta: solo gli id ammessi, ognuno con il suo lato del catalogo (decodifica vincolata:
    il modello non può scrivere un id inesistente né un lato non ammesso). Il formato è quello dell'addestramento."""
    lati = _lati()
    ids = [x for x in (ammessi or tuple(sorted(_id_validi()))) if x in lati]
    voce = []
    for x in ids:
        lato = "null" if lati[x] is None else f'"{lati[x]}"'
        voce.append(_gbnf_stringa(f'{x}", "lato": {lato}'))
    righe = ['root ::= pos' + (' | neg' if con_negativo else ''),
             'pos ::= "{\\"regola\\": \\"" rid ", \\"confidenza\\": \\"alta\\"}"',
             "rid ::= " + " | ".join(voce)]
    if con_negativo:
        righe += ['neg ::= "{\\"regola\\": null, \\"precisazione\\": \\"" testo "\\", \\"candidati\\": [" cand? "]}"',
                  'testo ::= ([^"\\\\\\n] | "\\\\" ["\\\\/bfnrtu])*',
                  'cand ::= cid (", " cid)?  (", " cid)?',
                  "cid ::= " + " | ".join(_gbnf_stringa(f'"{x}"') for x in ids)]
    return "\n".join(righe) + "\n"


def _chiama(url: str, testo: str, timeout: float, ammessi: tuple[str, ...] | None = None, contesto: str = "",
            con_negativo: bool = True) -> dict:
    sistema = ISTRUZIONI + (("\n" + contesto) if contesto else "")
    corpo = {"model": os.environ.get("LEX_CLASSIFICATORE_MODELLO", "classificatore"), "temperature": 0,
             "max_tokens": int(os.environ.get("LEX_CLASSIFICATORE_MAX_TOKEN", "96")),
             "logprobs": True, "top_logprobs": 5, "chat_template_kwargs": {"enable_thinking": False},
             "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": testo.strip()}]}
    if os.environ.get("LEX_CLASSIFICATORE_VINCOLATA", "1") == "1":
        corpo["grammar"] = grammatica(ammessi, con_negativo)
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=json.dumps(corpo).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _probabilita_e_alternative(contenuto: str, token: list[dict], validi: frozenset[str], regola: str | None):
    """Probabilità dei token che formano il valore di «regola» e le alternative al suo primo token."""
    if not token:
        return 1.0, []
    chiave = contenuto.find('"regola"')
    if chiave < 0:
        return 0.0, []
    dopo = contenuto.find(":", chiave) + 1
    while dopo < len(contenuto) and contenuto[dopo] in ' "':
        dopo += 1
    inizio = dopo
    fine = contenuto.find('"', inizio) if regola is not None else inizio + 4   # «null»
    if fine < 0:
        return 0.0, []
    somma, pos, primo, alternative = 0.0, 0, None, []
    for t in token:
        pezzo = t.get("token", "")
        a, b = pos, pos + len(pezzo)
        pos = b
        if b <= inizio or a >= fine:
            continue
        somma += float(t.get("logprob", 0.0))
        if primo is None:
            primo = t
            prefisso = contenuto[inizio:a] if a > inizio else ""
            for alt in t.get("top_logprobs") or []:
                pz = (prefisso + alt.get("token", "")).lstrip(' "')
                if not pz or alt.get("token") == pezzo:
                    continue
                if pz.startswith("null"):
                    continue
                vicini = sorted(v for v in validi if v.startswith(pz))
                if len(vicini) == 1 or (vicini and len(pz) >= 4 and len(vicini) <= 3):
                    alternative.append((math.exp(float(alt.get("logprob", -99))), vicini[0]))
    alternative.sort(reverse=True)
    return math.exp(somma), [v for _, v in alternative]


def _interpreta(risposta: dict) -> Esito | None:
    scelta = (risposta.get("choices") or [{}])[0]
    contenuto = ((scelta.get("message") or {}).get("content") or "").strip()
    i, j = contenuto.find("{"), contenuto.rfind("}")
    if i < 0 or j < i:
        return None
    try:
        dati = json.loads(contenuto[i:j + 1])
    except ValueError:
        return None
    validi = _id_validi()
    regola = dati.get("regola")
    if regola is not None and (not isinstance(regola, str) or regola not in validi):
        return None                                   # id inesistente: il modello ha sbagliato formato, decidono le regole
    lato = dati.get("lato") if dati.get("lato") in ("attivo", "passivo") else None
    if regola is not None and lato != _lati().get(regola):
        return None                                   # lato non ammesso per quella regola: uscita scartata
    token = ((scelta.get("logprobs") or {}).get("content")) or []
    prob, alternative = _probabilita_e_alternative(contenuto[i:j + 1], token, validi, regola)
    candidati = [c for c in (dati.get("candidati") or []) if isinstance(c, str) and c in validi]
    for a in alternative:
        if not equivalenti(a, regola) and not any(equivalenti(a, c) for c in candidati):
            candidati.append(a)
    return Esito(regola, lato, round(prob, 3), tuple(candidati[:3]), str(dati.get("precisazione") or "")[:500])


@lru_cache(maxsize=512)
def _classifica(testo: str, url: str, timeout: float, ammessi: tuple[str, ...] | None, contesto: str,
                con_negativo: bool) -> Esito | None:
    try:
        risposta = _chiama(url, testo, _SERVIZIO.limite(timeout), ammessi, contesto, con_negativo)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        _SERVIZIO.fallita(exc)
        _log.info("classificatore di Lex non disponibile (%s): restano le sole regole", exc)
        return None
    _SERVIZIO.riuscita()
    esito = _interpreta(risposta)
    if esito is not None and ammessi and esito.regola is not None and esito.regola not in ammessi:
        return None                                   # fuori dai candidati ammessi: uscita scartata
    return esito


def classifica(testo: str, ammessi: tuple[str, ...] | None = None, contesto: str = "",
               con_negativo: bool = True) -> Esito | None:
    """L'esito del classificatore, o None se è spento, non risponde o risponde in modo non valido.

    ammessi: se indicati, il modello sceglie solo fra questi id (varianti E e WM); contesto: testo aggiunto alle
    istruzioni (per esempio le schede candidate); con_negativo: se False la risposta «nessuna regola» non è ammessa."""
    url = os.environ.get("LEX_CLASSIFICATORE_URL", "").strip()
    if not url or not testo or not testo.strip() or _SERVIZIO.in_pausa():
        return None
    timeout = float(os.environ.get("LEX_CLASSIFICATORE_TIMEOUT", "2"))
    esito = _classifica(testo.strip(), url, timeout, tuple(ammessi) if ammessi else None, contesto, con_negativo)
    if esito is None and _SERVIZIO.ultimo_errore:
        _classifica.cache_clear()                     # l'errore di rete non resta in memoria come risposta
    return esito


def azzera() -> None:
    """Per i test: dimentica le risposte in memoria e la pausa dopo un errore."""
    _SERVIZIO.azzera()
    _classifica.cache_clear()
