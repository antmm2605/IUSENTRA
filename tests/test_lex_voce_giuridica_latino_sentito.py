"""Latino detto a voce e trascritto come suona: trascrizioni reali del riconoscimento, raccolte il 27/12/2026."""
from __future__ import annotations

import pytest

from lex.voce_giuridica import latino_sentito

# Parole che il vocabolario italiano del sistema conosce, fra quelle usate qui sotto (nei test il vocabolario può mancare).
_ITALIANE = set("""coupon leggendo colpa incontrando notizia pericolo negozio precetto sopra mutuo distacco lavoratore giusta causa
    referendum accesso prestito pensione diritti secondo persona incidente belli questo fatti anche dopo male mano militari dire
    che per con una uno del dei gli""".split())


@pytest.fixture(autouse=True)
def vocabolario(monkeypatch):
    from legal_ocr.lessico import italiano

    monkeypatch.setattr(italiano, "conosce", lambda parola: parola in _ITALIANE)
    monkeypatch.setattr(italiano, "vocabolario_completo", lambda: True)


@pytest.mark.parametrize(("sentito", "locuzione"), [
    ("Che cosa vuol dire colpa incontrando?", "culpa in contrahendo"),
    ("Che cosa vuol dire fumos boni iuris?", "fumus boni iuris"),
    ("Che cosa vuol dire notizia e criminis?", "notitia criminis"),
    ("Che cosa vuol dire PACTASUN CERVANDA?", "pacta sunt servanda"),
    ("Che cosa vuol dire nebbissinide?", "ne bis in idem"),
    ("Che cosa vuol dire moroxorio?", "more uxorio"),
    ("Che cosa significa inadimplenti non est adimplennum?", "inadimplenti non est adimplendum"),
])
def test_il_suono_porta_alla_locuzione(sentito, locuzione):
    assert locuzione in latino_sentito.significato_chiesto(sentito)


@pytest.mark.parametrize("sentito, locuzione", [
    ("È pericolo memora che cosa significa?", "Che cosa significa periculum in mora?"),
    ("E colpa incontrando che cosa vuol dire?", "Che cosa vuol dire culpa in contrahendo?"),
    ("Pericolo memora, cosa vuol dire?", "Che cosa vuol dire periculum in mora?"),
])
def test_il_latino_prima_della_domanda(sentito, locuzione):
    """Telefonata del 27/12/2026: «E periculum in mora che cosa significa?», con la locuzione detta per prima."""
    assert latino_sentito.significato_chiesto(sentito) == locuzione


@pytest.mark.parametrize("domanda", [
    "E il mutuo che cosa significa?", "La clausola penale che cosa vuol dire?", "Mi hanno notificato un precetto, che cosa significa?",
    "Il giudice ha rinviato la causa: che cosa significa?", "È arrivata una lettera del comune, cosa vuol dire?",
])
def test_la_domanda_italiana_in_coda_resta(domanda):
    assert latino_sentito.significato_chiesto(domanda) == domanda


@pytest.mark.parametrize("domanda", [
    "Che cosa vuol dire precetto?", "Che cosa vuol dire pensione?", "Che cosa vuol dire il mutuo?", "Che cosa vuol dire giusta causa?",
    "Che cosa vuol dire distacco del lavoratore?", "Che cosa vuol dire NASpI?", "Che cosa vuol dire mobbing?",
    "Che cosa vuol dire azione surrogatoria?", "Che cosa vuol dire interdittiva?",
    "Ho comprato un negozio e secondo me c'è un vizio.", "Ho avuto un incidente in moto.",
])
def test_le_parole_italiane_restano(domanda):
    assert latino_sentito.significato_chiesto(domanda) == domanda


def test_senza_vocabolario_si_e_piu_prudenti(monkeypatch):
    from legal_ocr.lessico import italiano

    monkeypatch.setattr(italiano, "vocabolario_completo", lambda: False)
    assert latino_sentito.significato_chiesto("Che cosa vuol dire bullizzato?") == "Che cosa vuol dire bullizzato?"
