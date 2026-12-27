"""Sigle dello studio sentite male dal riconoscimento vocale (prova con audio vero del 27/12/2026)."""
import pytest

from lex.voce_giuridica import domanda_da_parlato


@pytest.mark.parametrize("sentito,atteso", [
    ("Scusa, aspetta. Il ricorso al TR entro quanti giorni si notifica?", "ricorso al TAR entro"),
    ("Posso ricorrere al DR contro il comune?", "ricorrere al TAR contro"),
    ("Che cos'è l'NASP?", "Che cos'è la NASpI?"),
    ("Che cos'è la NASP?", "Che cos'è la NASpI?"),
    ("Mi hanno chiesto l'IMO.", "chiesto l'IMU"),
    ("Il DURK è scaduto.", "Il DURC è scaduto"),
    ("Linz mi ha chiesto i soldi indietro.", "L'INPS mi ha chiesto"),
    ("Ho fatto ricorso all'acedo.", "ricorso alla CEDU"),
])
def test_la_sigla_sentita_male_torna_quella_detta(sentito, atteso):
    assert atteso in domanda_da_parlato(sentito)


@pytest.mark.parametrize("frase", [
    "Il DR Rossi ha firmato il certificato",
    "Che cos'è la NASpI?",
    "Vado a Linz per lavoro",
    "Il ricorso al TAR",
    "In primis e poi l'imo della valle",
])
def test_le_parole_giuste_restano(frase):
    uscita = domanda_da_parlato(frase)
    if "DR" in frase or "Linz" in frase:
        assert "TAR" not in uscita and "INPS" not in uscita
    else:
        assert "NASpIpI" not in uscita and "TAAR" not in uscita and ("valle" not in frase or "IMU" not in uscita)
