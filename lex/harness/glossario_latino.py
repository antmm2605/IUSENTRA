"""Glossario del latino giuridico: traduzione, significato nel diritto e norma che esprime la regola.

Richiesta dell'avvocato del 27/12/2026: Lex deve sapere il latino dei giuristi, non solo pronunciarlo. Le voci sono in
``dati/latino.txt`` e coprono tutte le locuzioni del dizionario della voce; le parole della norma sono controllate sul
testo vigente (``tests/test_lex_harness_glossario_latino.py``). Si risponde solo a chi chiede il significato: chi racconta
un caso usando il latino passa agli argomenti, come sempre.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .norme import piano, testo_norma

FILE = Path(__file__).with_name("dati") / "latino.txt"
_NORMA = re.compile(r"\{([a-z0-9_]+:[a-z0-9]+) ([^{}]+)\}")
_PREMESSA = r"(?:(?:il|la|lo|l|un|una|i|le|gli)\s+)?(?:(?:locuzione|espressione|formula|frase|parola|termine|principio|brocardo|detto|regola)\s+(?:latin[ao]\s+)?(?:(?:del|della|di|dello|dell)\s+)?(?:(?:il|la|lo|l)\s+)?)?"
_CODA = r"(?:\s+(?:in\s+(?:latino|italiano|diritto|giurisprudenza|parole\s+semplici)|nel\s+(?:diritto|processo|linguaggio\s+giuridico)|per\s+favore))*"
_SIGNIFICATO = re.compile(
    r"\b(?:vuol(?:e)?\s+dire|significa(?:to\s+(?:di|del|della|dell))?|si\s+intende\s+(?:per|con)|intendi(?:amo)?\s+(?:per|con)"
    r"|tradu(?:ci|zione)(?:mi)?(?:\s+(?:di|del|della))?|(?P<cose>(?:cos|cosa|che\s+cos|che\s+cosa|chi)\s+(?:e|sono)|spiega(?:mi)?|definizione\s+di|definisci))\s+"
    + _PREMESSA + r"(?P<voce>.+?)" + _CODA + r"$")
_IN_FONDO = re.compile(r"^(?:e\s+)?" + _PREMESSA + r"(?P<voce>.+?)\s+(?:che\s+cosa|cosa|che)\s+(?:vuol\s+dire|vuole\s+dire|significa|e)$")
_DIFFERENZA = re.compile(r"\bdifferenza\s+(?:c\s+e\s+)?(?:tra|fra)\s+" + _PREMESSA + r"(?P<una>.+?)\s+(?:e|ed)\s+" + _PREMESSA + r"(?P<altra>.+?)$")

_CHIEDE_SENSO = re.compile(r"\b(?:vuol(?:e)?\s+dire|significa|si\s+intende|differenza\s+(?:c\s+e\s+)?(?:tra|fra))\s+(?P<resto>.+)$")
# Latino entrato nella lingua di tutti i giorni: chi lo usa racconta un caso, non chiede che cosa vuol dire.
_COMUNI = frozenset("""una tantum;pro quota;pro rata;pro indiviso;in itinere;more uxorio;in absentia;ab intestato;ante causam;ipso iure;bona fide
    mala fide;in solidum;ius soli;ius sanguinis;ad litem;ad acta;de cuius;ad processum;ad causam;a quo;ad quem;in limine""".replace("\n", ";").replace("    ", "").split(";"))


@dataclass(frozen=True)
class Locuzione:
    forma: str
    alla_lettera: str
    significato: str
    norme: tuple[tuple[str, str], ...]


def _chiave(testo: str) -> str:
    """«Conditio juris» e «condicio iuris» sono la stessa voce."""
    piatto = " ".join(re.sub(r"[^a-z ]", " ", piano(testo)).split())
    return re.sub(r"\bj", "i", piatto).replace("conditio", "condicio").replace("ae", "e").replace("oe", "e").replace("j", "i")


@lru_cache(maxsize=1)
def voci() -> dict[str, Locuzione]:
    trovate: dict[str, Locuzione] = {}
    for riga in FILE.read_text(encoding="utf-8").splitlines():
        if not riga.strip() or riga.startswith("#"):
            continue
        forme, traduzioni, significato, *norme = (x.strip() for x in riga.split(" | "))
        elenco, alla_lettera = [f.strip() for f in forme.split(";")], [t.strip() for t in traduzioni.split(";")]
        for i, forma in enumerate(elenco):
            sua = alla_lettera[i] if len(alla_lettera) == len(elenco) else " o ".join(alla_lettera)
            trovate.setdefault(_chiave(forma), Locuzione(forma, sua, significato, tuple(_NORMA.findall(norme[0])) if norme else ()))
    return trovate


def _trova(detto: str) -> Locuzione | None:
    chiave = _chiave(detto)
    return voci().get(chiave) or voci().get(re.sub(r"^(?:il|lo|la|l|un|una|i|le|gli)\s+", "", chiave))


@lru_cache(maxsize=1)
def _nomi_degli_argomenti() -> frozenset[str]:
    from .fattispecie.materia_base import SCHEDE

    return frozenset(_chiave(s.nome) for s in SCHEDE)


def _dentro(testo: str) -> tuple[Locuzione, ...]:
    """Le locuzioni di più parole usate nel testo, dalla più lunga; quelle della lingua comune no."""
    resto, trovate = f" {_chiave(testo)} ", []
    for chiave in sorted((k for k in voci() if " " in k and k not in _COMUNI), key=len, reverse=True):
        if (dove := resto.find(f" {chiave} ")) >= 0:
            trovate.append((dove, voci()[chiave]))
            resto = resto.replace(f" {chiave} ", " " + "·" * len(chiave) + " ")
    return tuple(v for _, v in sorted(trovate, key=lambda t: t[0]))[:3]


def al_posto_della_scelta(domanda: str):
    """Lex non è sicura dell'argomento, ma l'avvocato ha usato una locuzione che ha la sua norma («ha deciso ultra petita»):
    il significato con la norma vale più di una scelta fra argomenti vicini."""
    return _risposta(tuple(v for v in _dentro(" ".join(re.sub(r"[^a-z ]", " ", piano(domanda)).split())) if v.norme))


def chieste(domanda: str) -> tuple[Locuzione, ...]:
    """Le locuzioni di cui la domanda chiede il significato; nessuna se la domanda chiede altro."""
    testo = " ".join(re.sub(r"[^a-z ]", " ", piano(domanda)).split())
    if len(testo) > 160:
        return ()
    if m := _DIFFERENZA.search(testo):
        due = (_trova(m["una"]), _trova(m["altra"]))
        if all(due):
            return due  # type: ignore[return-value]
    if m := _SIGNIFICATO.search(testo):
        trovata = _trova(m["voce"])
        # «Che cos'è …?» con un argomento che porta quel nome: risponde l'argomento, più completo del glossario.
        if trovata:
            return () if m["cose"] and _chiave(trovata.forma) in _nomi_degli_argomenti() else (trovata,)
    if m := _IN_FONDO.match(testo):
        trovata = _trova(m["voce"])
        return (trovata,) if trovata else ()
    # «Che cosa significa inaudita altera parte e quando si può chiedere?»: la locuzione è dentro una domanda più lunga.
    if (m := _CHIEDE_SENSO.search(testo)) and (dentro := _dentro(m["resto"])):
        return dentro
    # La sola locuzione, senza altro: «Solve et repete?».
    sola = voci().get(_chiave(testo)) if len(testo.split()) > 1 else None
    return (sola,) if sola else ()


def _frase(voce: Locuzione, citazioni: str) -> str:
    forma = voce.forma[0].upper() + voce.forma[1:]
    return f"«{forma}» alla lettera vuol dire «{voce.alla_lettera}». {voce.significato}{citazioni}"


def rispondi(domanda: str):
    """Risposta immediata col significato della locuzione, o None se la domanda non chiede un significato."""
    return _risposta(chieste(domanda))


def _risposta(trovate: tuple[Locuzione, ...]):
    from . import RispostaHarness

    if not trovate:
        return None
    righe, fonti, norme = [], [], []
    for voce in trovate:
        lette = [(chiave, n) for chiave, _ in voce.norme if (n := testo_norma(chiave)) and n.vigente]
        righe.append(_frase(voce, f" ({', '.join(n.citazione for _, n in lette)})." if lette else ""))
        righe[-1] = re.sub(r"\.( \([^()]*\)\.)$", r"\1", righe[-1])
        for chiave, n in lette:
            if chiave not in norme:
                norme.append(chiave)
                fonti.append({"title": f"Normattiva — {n.citazione}", "url": n.url})
    return RispostaHarness("\n\n".join(righe), "definizione", "glossario_latino", 0.95, fonti=fonti, norme_verificate=norme,
                           registro={"rule": "glossario_latino", "locuzioni": [v.forma for v in trovate]})
