"""Al telefono con l'avvocato si dà del Lei: nessuna frase mista, su nessun testo delle schede di legge."""
from __future__ import annotations

import re

import pytest

from lex.harness import argomenti
from lex.harness.fattispecie.materia_base import SCHEDE
from web.services import lex_voce_lei_parole as parole
from web.services.lex_voce_lei import del_lei

_TU_RIMASTO = re.compile(
    r"\b(?:tu|ti|te|tuo|tua|tuoi|tue|hai|puoi|devi|vuoi|fai|vai|sai|scrivi|chiedi|raccogli|tieni|perdi|ricevi|avevi|potevi|eri)\b"
    r"|\b\w{3,}(?:[ai]r|[^es]er)ti\b"
    # Gli argomenti aggiunti il 28/12/2026: «se vendi», «quando prendi», «segnalalo».
    rf"|\b(?:se|quando|mentre|appena|finché)(?: non)?(?: lo| ne| ci)? (?:{'|'.join([*parole.VERBI, *parole.DOPO_SE])})\b"
    rf"|\b(?:{'|'.join(parole.CON_PRONOME)})\b", re.IGNORECASE)
_PAROLE = {"parti", "certi", "aperti", "coperti", "referti"}


def _testi():
    for scheda in (*SCHEDE, *argomenti.schede().values()):
        for punto in (*scheda.conclusione, *scheda.inquadramento):
            yield scheda.regola, punto.testo
        for nota in (*scheda.avvertenze, *scheda.dubbi):
            yield scheda.regola, str(nota)


def test_nessuna_scheda_resta_con_il_tu():
    rimasti = [(regola, m[0]) for regola, testo in _testi() for m in _TU_RIMASTO.finditer(re.sub(r"«[^»]*»", "", del_lei(testo)))
               if m[0].lower() not in _PAROLE]
    assert not rimasti, rimasti[:10]


@pytest.mark.parametrize(("scritto", "detto"), [
    ("Se l'errore è dell'INPS, e tu non hai nascosto nulla, non devi restituirli.", "Se l'errore è dell'INPS, e lei non ha nascosto nulla, non deve restituirli."),
    ("Devi costituirti con un avvocato.", "Deve costituirsi con un avvocato."),
    ("Non possono licenziarti perché sei malato.", "Non possono licenziarla perché è malato."),
    ("Non pagare, perché di solito chiedono ancora: scrivi subito al Garante e fatti aiutare.", "Non paghi, perché di solito chiedono ancora: scriva subito al Garante e si faccia aiutare."),
    ("Il datore deve dirtelo e può togliertelo.", "Il datore deve dirglielo e può toglierglielo."),
    ("Se ti hanno ingannato hai un anno.", "Se l’hanno ingannato ha un anno."),
    ("Se causi un incidente rischi una multa.", "Se causa un incidente rischia una multa."),
    ("Se prendi la disoccupazione può spettarti la maternità.", "Se prende la disoccupazione può spettarle la maternità."),
    ("Se vendi prima di cinque anni paghi; se poi non compri, no.", "Se vende prima di cinque anni paga; se poi non compra, no."),
    ("Se il cane morde segnalalo e chiedilo per iscritto.", "Se il cane morde lo segnali e lo chieda per iscritto."),
    ("Prima di firmare chiedi al Comune la destinazione.", "Prima di firmare chieda al Comune la destinazione."),
    ("Se chiedi troppo, devi dire che lavoro fai.", "Se chiede troppo, deve dire che lavoro fa."),
    ("Chi non cita i testimoni perde la prova.", "Chi non cita i testimoni perde la prova."),
    ("Consiglio operativo: Non fermarti al difetto di consegna.", "Consiglio operativo: Non si fermi al difetto di consegna."),
    ("Comunicalo e paga con bonifico.", "Lo comunichi e paghi con bonifico."),
    ("Se sei un erede, agisci subito con i lavori fatti.", "Se è un erede, agisca subito con i lavori fatti."),
    ("La reclusione va da sei a dodici anni, se sei mesi non bastano.", "La reclusione va da sei a dodici anni, se sei mesi non bastano."),
    ("Se il negozio non ti ha informato, non può toglierti niente.", "Se il negozio non l’ha informato, non può toglierle niente."),
    ("Se ti trasferisci, iscriviti subito.", "Se si trasferisce, si iscriva subito."),
    ("Dopo sessanta giorni sei libero di fare causa.", "Dopo sessanta giorni è libero di fare causa."),
    ("Chi controlla i lavori deve dire chi sei tu.", "Chi controlla i lavori deve dire chi è lei."),
])
def test_il_tu_diventa_lei(scritto, detto):
    assert del_lei(scritto) == detto


@pytest.mark.parametrize("testo", [
    "Il giudice esamina gli atti, controlla le notifiche e verifica la competenza.",
    "Domani ha sei udienze, sei minuti di pausa e sei avvocati da chiamare.",
    "Non pagare le tasse è reato solo sopra certe soglie.",
    "La notifica conta anche se la parte non si è presentata.",
    "Gli animali vivi sono compresi, e i rischi passano alla consegna.",
    "L'oggetto del messaggio è «Hai vinto: scrivi subito».",
    "Il sequestro blocca i beni prima che arrivi la sentenza.",
])
def test_quello_che_non_e_un_tu_resta_com_e(testo):
    assert del_lei(testo) == testo
