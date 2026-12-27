"""Il giudice dell'argomento: un modello locale conferma, fra poche voci già trovate, di che cosa parla chi racconta.

La somiglianza di significato mette la voce giusta fra le prime tre 93 volte su 100, ma la prima in testa è quella giusta
solo 7 su 10 (prova del 26/12/2026, 180 racconti mai visti). Quando il modello, leggendo la frase, sceglie la stessa voce
che la somiglianza mette in testa, è giusta 19 volte su 20. Il modello non scrive nulla di diritto: risponde con un
numero, e la risposta esce comunque dalla voce con le sue norme. Se tace o sceglie un'altra voce, Lex chiede.

Prima ancora dice se la frase racconta un problema da avvocato o un fatto di tutti i giorni («mio figlio ha preso un bel
voto a scuola» somiglia alle voci sulla scuola): su 188 problemi ne perde 2, su 30 fatti quotidiani ne scambia 3.

Chi ha un modello veloce (il colloquio a voce) lo registra con ``registra``; senza, si decide con la sola somiglianza.
Mai un servizio esterno: la frase può contenere dati dell'assistito (art. 5 GDPR).

``pesi`` è la seconda lettura del modello di decisione (``decisione``): non un numero solo, ma quanto il modello crede a
ciascuna voce. Con due storie simili accanto a ognuna delle nove voci, su 476 frasi mai viste e 1.296 argomenti la voce
giusta è fra le prime tre 94 volte su 100, e quando la certezza è alta la prima è giusta 99 volte su 100 (27/12/2026).
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence

NESSUNA = -1
Chiamata = Callable[[str], "str | None"]
_log = logging.getLogger(__name__)
Misura = Callable[[str, int], "list[float] | None"]
_chiamata: Chiamata | None = None
_misura: Misura | None = None
_detto: dict[str, str] = {}  # ultime decisioni: nello stesso turno la stessa domanda si fa una volta sola


def registra(chiamata: Chiamata | None, misura: Misura | None = None) -> None:
    """``chiamata(richiesta)`` restituisce il testo del modello, ``misura(richiesta, n)`` i logaritmi delle probabilità
    delle cifre da 0 a n; None se il modello non c'è o è lento."""
    global _chiamata, _misura
    _chiamata, _misura = chiamata, misura
    _detto.clear()


def richiesta(domanda: str, nomi: Sequence[str]) -> str:
    voci = "\n".join(f"{i}. {nome}" for i, nome in enumerate(nomi, 1))
    return (f"Un cliente racconta al telefono allo studio legale: «{' '.join(domanda.split())[:400]}»\n"
            "Di quale argomento di diritto si tratta? Conta il problema che il cliente vuole risolvere, non le parole uguali.\n"
            f"{voci}\n0. nessuno di questi\nRispondi solo con il numero.")


def _risposta(chiave: str) -> str | None:
    """Il testo del modello, chiesto una volta sola per la stessa richiesta; None se il modello non risponde."""
    if _chiamata is None:
        return None
    if chiave in _detto:
        return _detto[chiave]
    try:
        testo = str(_chiamata(chiave) or "").strip()
    except Exception as exc:  # il giudice è un aiuto: senza di lui decide la somiglianza
        _log.warning("giudice dell'argomento non disponibile: %s", type(exc).__name__)
        return None
    if not testo:
        return None
    if len(_detto) >= 64:
        _detto.clear()
    _detto[chiave] = testo
    return testo


def problema_da_avvocato(domanda: str) -> bool | None:
    """La frase racconta un problema per cui può servire un avvocato; None se il modello non risponde."""
    testo = _risposta(f"Frase detta al telefono: «{' '.join(domanda.split())[:400]}»\nChi parla ha un problema o un danno per cui "
                      "può servire un avvocato? Rispondi solo SI o NO.")
    trovato = re.match(r"\W*(s[iì]|no)\b", (testo or "").lower())
    return None if not trovato else trovato[1] != "no"


def scelta(domanda: str, nomi: Sequence[str]) -> int | None:
    """La posizione della voce scelta in ``nomi``, ``NESSUNA`` se per il modello non è nessuna; None se non risponde."""
    if not nomi:
        return None
    trovato = re.match(r"\D{0,3}(\d)\b", _risposta(richiesta(domanda, nomi)) or "")
    if not trovato or int(trovato[1]) > len(nomi):
        return None
    return int(trovato[1]) - 1 if int(trovato[1]) else NESSUNA


def _voce(nome: str, storie: Sequence[str]) -> str:
    return f"{nome} (per esempio: {' '.join(f'«{s}»' for s in storie)})" if storie else nome


def pesi(domanda: str, casi: Sequence[tuple[str, Sequence[str]]]) -> list[float] | None:
    """Quanto il modello crede a «nessuno di questi» (posto 0) e a ciascuna voce; ``casi``: (nome, storie simili), dalla più
    probabile. Al modello si leggono al contrario, la più probabile per ultima: su 476 frasi mai viste sbaglia meno che
    nell'ordine naturale e quanto leggendole nei due ordini, che costa il doppio (27/12/2026)."""
    if _misura is None or not casi:
        return None
    try:
        valori = _misura(richiesta(domanda, [_voce(nome, storie) for nome, storie in reversed(casi)]), len(casi))
    except Exception as exc:  # senza la seconda lettura decide la prima
        _log.warning("seconda lettura dell'argomento non disponibile: %s", type(exc).__name__)
        return None
    return [valori[0], *valori[:0:-1]] if valori is not None and len(valori) == len(casi) + 1 else None
