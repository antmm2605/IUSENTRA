"""Riscossione, registro e successioni, sanzioni e redditi: norme di oggi fino al 31/12/2026, testi unici dal 1° gennaio
2027 (d.lgs. 173/2024, 174/2024, 175/2024, 33/2025, 123/2025, 10/2026, 117/2026). Fonte: Normattiva, 26/12/2026."""
from __future__ import annotations

import re
from datetime import date

import pytest

from lex.harness import rispondi
from lex.harness.argomenti import _NORMA, CARTELLA
from lex.harness.modello import Rif
from lex.harness.norme import ISTANTANEA, NORME, contiene
from lex.harness.norme_materie import ATTI as TUTTI
from lex.harness.vigenza_differita import _DECORRENZE, CORRISPONDENZE, PAROLE_NUOVE, PARZIALI, _nuovo
from lex.harness.vigenza_tributaria import TAVOLA
from lex.harness.vigenza_tributaria import nuovo as nel_testo_unico
from lex.normativa.abrogazioni_differite import _indice, chiave, nota

pytestmark = pytest.mark.skipif(not ISTANTANEA.is_file(), reason="istantanea delle norme non generata")
PRIMA, DOPO = date(2026, 12, 28), date(2027, 1, 4)
# Articoli che il testo unico riscrive senza che l'indice ufficiale ne indichi il nuovo: lo dice la sua intestazione.
DALL_INTESTAZIONE = {"dpr602:48bis": "articolo 48-bis"}


def _atto(sigla: str) -> tuple[str, str]:
    """Data e numero dell'atto («1973-09-29», «602») dalla sua URN."""
    return re.search(r":(\d{4}-\d{2}-\d{2});(\d+)", TUTTI[sigla][2]).groups()


def _chiedi(domanda: str, giorno: date):
    r = rispondi(domanda, oggi=giorno)
    assert r is not None and not r.affermazioni_tolte and not r.citazioni_non_verificate, domanda
    return r


@pytest.mark.parametrize("vecchia", sorted(CORRISPONDENZE))
def test_le_corrispondenze_sono_quelle_dell_indice_ufficiale(vecchia):
    sigla, articolo = vecchia.split(":")
    atto, articolo = _atto(sigla), re.sub(r"^(\d+)([a-z]+)", r"\1-\2", articolo)
    voce = nota(*atto, articolo, oggi=PRIMA)
    assert voce and voce["dal"] == "2027-01-01"
    # Un articolo con commi abrogati da testi unici diversi («altre») tiene le corrispondenze di ciascuno.
    voci = _indice()["voci"]
    ufficiale = voci.get(chiave(*atto, articolo)) or voci[chiave(*atto, "*")]
    corrispondenti = {x for v in (ufficiale, *ufficiale.get("altre", ())) for x in v["corrispondenti"]}
    for nuova in CORRISPONDENZE[vecchia]:
        if vecchia in DALL_INTESTAZIONE:
            assert contiene(nuova, DALL_INTESTAZIONE[vecchia])
        else:
            assert f"art. {nuova.split(':')[1]}" in corrispondenti, (vecchia, corrispondenti)
        assert nuova in NORME
        assert contiene(f"{nuova.split(':')[0]}:{_DECORRENZE[nuova.split(':')[0]]}", "1° gennaio 2027")
    assert bool(voce["parziale"]) == (vecchia in PARZIALI)


def test_processo_tributario_stesse_corrispondenze():
    for vecchio, nuovo in TAVOLA.items():
        assert nota("1992-12-31", "546", vecchio, oggi=PRIMA)["corrispondenti"] == [f"art. {nuovo}"]


def test_le_parole_nuove_si_leggono_nei_testi_unici():
    for (vecchia, _), parole in PAROLE_NUOVE.items():
        assert any(contiene(nuova, parole) for nuova in CORRISPONDENZE[vecchia]), (vecchia, parole)


CASI = [
    ("L'Agenzia della riscossione può pignorare la prima casa?", "art. 76 d.P.R. 602/1973", "art. 177 d.lgs. 33/2025"),
    ("Entro quando si presenta la dichiarazione di successione?", "art. 31 d.lgs. 346/1990", "art. 116 d.lgs. 123/2025"),
    ("Quando scatta il carcere per evasione fiscale?", "d.lgs. 74/2000", "d.lgs. 173/2024"),
    ("Come si scaricano le spese mediche?", "art. 15 d.P.R. 917/1986", "art. 14 d.lgs. 117/2026"),
    ("Mi hanno contestato lo scontrino mancante", "art. 6 d.lgs. 471/1997", "art. 31 d.lgs. 173/2024"),
]


@pytest.mark.parametrize("domanda, vecchia, nuova", CASI)
def test_prima_del_2027_cita_la_norma_in_vigore_e_avverte(domanda, vecchia, nuova):
    testo = _chiedi(domanda, PRIMA).testo
    assert vecchia in testo and nuova in testo and "Dal 1° gennaio 2027" in testo


@pytest.mark.parametrize("domanda, vecchia, nuova", CASI)
def test_dal_2027_cita_il_testo_unico(domanda, vecchia, nuova):
    testo = _chiedi(domanda, DOPO).testo
    assert nuova in testo and vecchia not in testo
    assert "non è verificata" not in testo


def test_decreto_74_abrogato_salvo_gli_articoli_21bis_e_21ter():
    assert nota("2000-03-10", "74", "2", oggi=DOPO)["corrispondenti"] == ["art. 74"]
    assert "d.lgs. 14 novembre 2024, n. 175" in nota("2000-03-10", "74", "21-bis", oggi=DOPO)["testo"]


def _citati_dagli_argomenti():
    """Ogni frase di legge degli argomenti: (file, articolo, parole citate)."""
    for lotto in sorted(CARTELLA.glob("*.txt")):
        for articolo, parole in _NORMA.findall(lotto.read_text(encoding="utf-8")):
            yield lotto.stem, articolo, parole.strip()


def test_nessun_argomento_cita_nel_2027_un_articolo_abrogato():
    """Caso del 28/12/2026: dal 1° gennaio gli argomenti su fisco e cartelle avrebbero citato articoli abrogati."""
    manca = []
    for lotto, articolo, parole in _citati_dagli_argomenti():
        sigla, numero = articolo.split(":")
        if ";" not in TUTTI.get(sigla, ("", "", ""))[2]:
            continue
        voce = nota(*_atto(sigla), re.sub(r"^(\d+)([a-z]+)", r"\1-\2", numero), oggi=PRIMA)
        if not voce or voce["parziale"]:
            continue
        if sigla == "dlgs546":
            nuovo = nel_testo_unico(numero, parole)
        else:
            nuovo = articolo in CORRISPONDENZE and _nuovo(Rif(articolo, parole))
        if not nuovo:
            manca.append((lotto, articolo, parole))
    assert not manca, manca
