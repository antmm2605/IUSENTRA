"""Gli argomenti a lotti (``lex/harness/dati/argomenti``): formato, norme alla lettera, apertura per nome (27/12/2026)."""
from __future__ import annotations

import pytest

from lex.harness import argomenti, decisione, giudice, rispondi, vicini, voci_vicine
from scripts import controlla_argomenti

_LOTTO = """
# commento
@ ar_prova | civile | nome della prova
+ Prima frase. {cc:2043 Qualunque fatto doloso o colposo}
> Un consiglio.
? primo dato; secondo dato
~ Racconto uno | Racconto due
"""


@pytest.fixture(autouse=True)
def _pulito():
    vicini.azzera()
    decisione._ultime.clear()
    giudice.registra(None)
    yield
    decisione._ultime.clear()


def test_i_lotti_non_hanno_errori(capsys):
    """Norme esistenti, vigenti e citate alla lettera, almeno otto racconti per argomento, niente doppioni."""
    esito = controlla_argomenti.main([])
    assert esito == 0, capsys.readouterr().out[-3000:]


def test_un_lotto_si_legge_riga_per_riga():
    (uno,) = argomenti.leggi(_LOTTO)
    assert (uno.regola, uno.materia, uno.nome) == ("ar_prova", "civile", "nome della prova")
    assert uno.racconti == ["Racconto uno", "Racconto due"] and uno.dati == ["primo dato", "secondo dato"]
    assert uno.frasi[0].testo == "Prima frase." and uno.frasi[0].rif[0].chiave == "cc:2043"


@pytest.mark.parametrize("riga", ["+ Una frase senza norma.", "= segno sconosciuto", "+ Parentesi rotta {cc:2043"])
def test_una_riga_che_non_si_capisce_ferma_la_lettura(riga):
    with pytest.raises(ValueError):
        argomenti.leggi(f"@ ar_x | civile | nome\n{riga}")


def test_ogni_argomento_si_apre_scelto_o_chiesto_per_nome():
    """La voce proposta («intende questo o quello?») e «che cos'è …?» aprono quell'argomento, anche quando una parola del
    nome appartiene a un'altra scheda: 70 su 364 finivano altrove (27/12/2026)."""
    for regola, scheda in argomenti.schede().items():
        assert argomenti.chiesto(voci_vicine._scelta("Mi serve", regola)["domanda"]) == regola
        assert argomenti.chiesto(f"Che cos'è {scheda.nome}?") == regola
    assert argomenti.chiesto("La mia palestra ha chiuso") is None


@pytest.mark.parametrize(("domanda", "regola"), [
    ("Che cos'è palestra, scuola o negozio chiuso con l'abbonamento già pagato?", "ar_palestra_chiusa"),
    ("Mi serve (strumento: sigilli rotti o tolti)", "ar_violazione_sigilli"),
    ("Parlami di divorzio o matrimonio fatto all'estero", "ar_divorzio_estero"),
])
def test_la_risposta_e_quella_dell_argomento_con_le_norme(domanda, regola):
    risposta = rispondi(domanda)
    assert risposta is not None and risposta.regola == regola and risposta.norme_verificate


def test_i_numeri_si_leggono_in_lettere_e_in_cifre():
    assert controlla_argomenti.in_lettere(1978) == "millenovecentosettantotto"
    assert controlla_argomenti.numeri("Da ventotto giorni a tremilacinquecento euro") == {28, 3500}
    assert controlla_argomenti.numeri("euro 5.000,00 e 48 mesi") == {5000, 48}
