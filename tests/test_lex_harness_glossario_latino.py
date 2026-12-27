"""Glossario del latino giuridico: copertura, norme vigenti, domande riconosciute e domande lasciate agli argomenti."""
from __future__ import annotations

import re

import pytest

from lex.harness import glossario_latino as g
from lex.harness import norme as archivio


def _solo_lettere(testo: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]", " ", archivio.piano(testo).replace("'", " ")).split())


def test_ogni_locuzione_che_lex_pronuncia_ha_il_suo_significato():
    from lex.voce_giuridica import dizionario

    assert [v["scritto"] for v in dizionario.latino() if g._chiave(v["scritto"]) not in g.voci()] == []


def test_le_parole_citate_sono_nella_norma_vigente():
    sbagliate = []
    for voce in g.voci().values():
        for chiave, parole in voce.norme:
            norma = archivio.testo_norma(chiave)
            if not norma or not norma.vigente or not norma.url or _solo_lettere(parole) not in _solo_lettere(norma.testo):
                sbagliate.append((voce.forma, chiave, parole))
    assert sbagliate == []


@pytest.mark.parametrize(("domanda", "forma"), [
    ("Che cosa vuol dire solve et repete?", "solve et repete"),
    ("che significa fumus boni juris", "fumus boni iuris"),
    ("Qual è il significato di «periculum in mora»?", "periculum in mora"),
    ("Mi traduci in dubio pro reo?", "in dubio pro reo"),
    ("Cosa vuol dire la locuzione latina quoad effectum?", "quoad effectum"),
    ("Che cos'è il principio del favor rei?", "favor rei"),
    ("Conditio sine qua non che cosa significa?", "condicio sine qua non"),
    ("Solve et repete?", "solve et repete"),
    ("Chi è il de cuius?", "de cuius"),
    ("Che cosa si intende per iuris tantum nel diritto?", "iuris tantum"),
])
def test_domande_sul_significato(domanda, forma):
    assert [v.forma for v in g.chieste(domanda)] == [forma]


def test_differenza_fra_due_locuzioni():
    r = g.rispondi("Che differenza c'è tra ex tunc ed ex nunc?")
    assert "«Ex tunc»" in r.testo and "«Ex nunc»" in r.testo and "cc:1458" in r.norme_verificate


@pytest.mark.parametrize("domanda", [
    "Il mio inquilino non paga, posso chiedere la risoluzione ex tunc?",
    "Ho i presupposti del fumus boni iuris per un sequestro sui beni del debitore?",
    "Che cosa vuol dire precetto?",
    "Che cos'è la separazione dei beni?",
    "Che differenza c'è tra separazione e divorzio?",
    "Contra?",
    "Che cosa vuol dire che il de cuius ha lasciato debiti?",
    "Che differenza c'è tra premio una tantum e tredicesima?",
])
def test_chi_non_chiede_il_significato_non_riceve_il_glossario(domanda):
    assert g.chieste(domanda) == ()


@pytest.mark.parametrize("domanda, forme", [
    ("Che cosa significa inaudita altera parte e quando si può chiedere?", ["inaudita altera parte"]),
    ("Che cosa vuol dire che il giudice ha rinviato sine die la mia causa?", ["sine die"]),
    ("Cosa vuol dire che l'attore agisce iure proprio e iure hereditatis?", ["iure proprio", "iure hereditatis"]),
])
def test_la_locuzione_dentro_una_domanda_piu_lunga(domanda, forme):
    assert [v.forma for v in g.chieste(domanda)] == forme


def test_al_posto_di_una_scelta_incerta_spiega_la_locuzione_con_la_norma():
    from lex.harness import rispondi

    r = rispondi("Il giudice ha deciso ultra petita: che cosa posso fare?")
    assert r.regola == "glossario_latino" and "cpc:112" in r.norme_verificate
    assert g.al_posto_della_scelta("Il de cuius ha lasciato debiti, che cosa faccio?") is None


def test_la_risposta_arriva_dal_percorso_completo():
    from lex.harness import rispondi
    from lex.harness.http import payload_harness

    for domanda in ("Che cosa vuol dire culpa in eligendo?", "Che significa in dubio pro reo?"):
        r = rispondi(domanda)
        assert r is not None and r.regola == "glossario_latino" and r.fonti and r.fonti[0]["url"].startswith("https://")
        assert "alla lettera vuol dire" in payload_harness(domanda)["answer"]


def test_le_risposte_danno_del_lei():
    for voce in g.voci().values():
        assert not re.search(r"\b(?:tu|tuo|tua|tuoi|tue|ti)\b", voce.significato), voce.forma
