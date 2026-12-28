"""Gli argomenti a lotti: domande dei clienti con la risposta già scritta e le parole della norma vigente.

Richiesta dell'avvocato del 26/12/2026: portare gli argomenti da 932 ad almeno 4.000. Qui un argomento è solo testo
(``dati/argomenti/*.txt``), senza espressioni da riconoscere: lo sceglie il modello di decisione, che impara dai racconti
scritti sotto ogni argomento. Nessuna parola può quindi far scattare per errore la risposta sbagliata.

Formato, una riga per ogni parte::

    @ ar_pugno | penale | figlio che ha picchiato un compagno
    + Una frase della risposta. {cp:582 parole della norma} {cc:2048 altre parole}
    > un consiglio pratico
    ? primo dato da chiedere; secondo dato
    ~ un modo di raccontarlo | un altro modo
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .fattispecie.domanda_generale import generale
from .fattispecie.schede import Punto, R, Scheda, p

CARTELLA = Path(__file__).with_name("dati") / "argomenti"
_NORMA = re.compile(r"\{([a-z0-9_]+:[a-z0-9]+) ([^{}]+)\}")


@dataclass
class _Lettura:
    regola: str
    materia: str
    nome: str
    frasi: list[Punto] = field(default_factory=list)
    consigli: list[str] = field(default_factory=list)
    dati: list[str] = field(default_factory=list)
    racconti: list[str] = field(default_factory=list)

    def scheda(self) -> Scheda:
        # Il segnale è il nome intero: la scheda si apre solo se scelta, mai per una parola trovata nella frase.
        return generale(self.regola, self.materia, self.nome, (re.escape(self.nome),), self.frasi[:2],
                        resto=tuple(self.frasi[2:]), dati=tuple(self.dati), consigli=tuple(self.consigli))


def _punto(riga: str) -> Punto:
    norme = [R(chiave, parole.strip()) for chiave, parole in _NORMA.findall(riga)]
    testo = _NORMA.sub("", riga).strip()
    if not norme or "{" in testo:
        raise ValueError(f"Frase senza norma leggibile: {riga[:80]}")
    return p(testo, *norme)


def leggi(testo: str) -> list[_Lettura]:
    """Gli argomenti di un lotto; una riga che non si capisce ferma la lettura, non si salta."""
    trovati: list[_Lettura] = []
    for riga in filter(None, (r.strip() for r in testo.splitlines())):
        segno, resto = riga[0], riga[1:].strip()
        if segno == "#":
            continue
        if segno == "@":
            regola, materia, nome = (x.strip() for x in resto.split("|"))
            trovati.append(_Lettura(regola, materia, nome))
        elif segno == "+":
            trovati[-1].frasi.append(_punto(resto))
        elif segno == ">":
            trovati[-1].consigli.append(resto)
        elif segno == "?":
            trovati[-1].dati += [x.strip() for x in resto.split(";") if x.strip()]
        elif segno == "~":
            trovati[-1].racconti += [x.strip() for x in resto.split("|") if x.strip()]
        else:
            raise ValueError(f"Riga non prevista: {riga[:80]}")
    return trovati


@lru_cache(maxsize=1)
def _letti() -> tuple[_Lettura, ...]:
    return tuple(a for f in sorted(CARTELLA.glob("*.txt")) for a in leggi(f.read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def schede() -> dict[str, Scheda]:
    return {a.regola: a.scheda() for a in _letti()}


@lru_cache(maxsize=1)
def _per_nome() -> dict[str, str]:
    from .norme import piano

    return {piano(s.nome): regola for regola, s in schede().items()}


def racconti() -> list[tuple[str, str]]:
    """(frase, regola): il nome dell'argomento, chiesto come definizione, e i modi di raccontarlo."""
    return [(t, a.regola) for a in _letti() for t in (a.nome, f"Che cos'è {a.nome}?", *a.racconti)]


def nome(regola: str) -> str | None:
    scheda = schede().get(regola)
    return scheda.nome if scheda else None


def regola_del_nome(nome_piano: str) -> str | None:
    """L'argomento con quel nome, già in minuscolo e senza accenti."""
    return _per_nome().get(nome_piano)


_CHIEDE_IL_NOME = re.compile(r"^(?:(?:che )?cos e|cosa (?:e|significa|si intende per)|parlami di|mi parli di|spiegami|mi spieghi) (?:(?:il|lo|la|l|i|gli|le) )?")


def chiesto(domanda: str) -> str | None:
    """L'argomento scelto fra le proposte («… (strumento: nome)») o chiesto con il suo nome intero («che cos'è l'eredità
    senza eredi?»): si apre quello, anche se una parola del nome appartiene a un'altra scheda (27/12/2026)."""
    from .norme import piano

    if scelto := re.search(r"\(strumento: *(.+)\)\s*$", domanda):
        return regola_del_nome(piano(scelto[1]))
    detto = " ".join(re.sub(r"[^a-z0-9 ]+", " ", piano(domanda)).split())
    return _per_nome_detto().get(_CHIEDE_IL_NOME.sub("", detto))


@lru_cache(maxsize=1)
def _per_nome_detto() -> dict[str, str]:
    """I nomi come si dicono a voce, senza segni; anche senza l'articolo iniziale, che la domanda perde («la ditta chiede…»)."""
    detti = {" ".join(re.sub(r"[^a-z0-9 ]+", " ", n).split()): regola for n, regola in _per_nome().items()}
    return {**{re.sub(r"^(?:il|lo|la|l|i|gli|le) ", "", n): regola for n, regola in detti.items()}, **detti}


def regola_harness(regola: str):
    scheda = schede().get(regola)
    return scheda.regola_harness() if scheda else None
