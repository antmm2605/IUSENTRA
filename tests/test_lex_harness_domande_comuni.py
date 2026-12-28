"""Domande comuni dette a voce (prove del 26/12/2026): famiglia, vicinato, eredità, lavoro e costo del ricorso al TAR."""
from __future__ import annotations

import pytest

from tests.lex_materie_casi import controlla, risposta

CASI = [
    ("Che differenza c'è tra separazione e divorzio?", "fam_separazione_o_divorzio"),
    ("Mi spieghi la differenza fra essere separati e divorziati?", "fam_separazione_o_divorzio"),
    ("Il vicino ha costruito a un metro dal mio muro, che posso fare?", "prop_distanze_costruzioni"),
    ("A che distanza dal confine si può costruire?", "prop_distanze_costruzioni"),
    ("Come si divide l'eredità tra moglie e due figli?", "suc_quote_eredita"),
    ("Quanto spetta alla moglie se il marito muore senza testamento?", "suc_quote_eredita"),
    ("Mio padre è morto senza testamento: che quote spettano a mia madre e a noi tre figli?", "suc_quote_eredita"),
    ("Quanto costa fare un ricorso al TAR?", "amm_costo_ricorso_tar"),
    ("Quanto mi costa di tasse un ricorso al tribunale amministrativo?", "amm_costo_ricorso_tar"),
    ("Quanto si paga di contributo unificato al TAR?", "amm_costo_ricorso_tar"),
    ("Il datore non paga lo stipendio da tre mesi, il lavoratore può dimettersi per giusta causa?",
     "lav_dimissioni_giusta_causa"),
    ("Se mi dimetto per giusta causa ho diritto alla disoccupazione?", "lav_dimissioni_giusta_causa"),
    ("Come faccio a mandare via un inquilino che non paga?", "sfratto_morosita"),
]


@pytest.mark.parametrize("frase,regola", CASI)
def test_domanda_comune(frase, regola):
    controlla(frase, regola)


@pytest.mark.parametrize("frase,parole", [
    ("Che differenza c'è tra separazione e divorzio?", ("restano sposati", "scioglie", "sei mesi", "dodici mesi", "assegno")),
    ("Il vicino ha costruito a un metro dal mio muro, che posso fare?", ("tre metri", "regolament", "ripristino", "danno")),
    ("Come si divide l'eredità tra moglie e due figli?", ("un terzo", "due terzi", "parti uguali", "abitazione")),
    ("Quanto costa fare un ricorso al TAR?", ("650 euro", "300 euro", "1.800 euro")),
    ("Il datore non paga lo stipendio da tre mesi, il lavoratore può dimettersi per giusta causa?",
     ("senza preavviso", "indennità", "NASpI", "tredici settimane")),
])
def test_la_risposta_contiene_la_sostanza(frase, parole):
    testo = risposta(frase).testo
    for parola in parole:
        assert parola in testo, (parola, testo[:1500])


@pytest.mark.parametrize("frase,mai", [
    # Domande vicine che restano dello strumento che già le tratta.
    ("Mia moglie vuole la separazione e abbiamo un figlio di sei anni: come procediamo?", "fam_separazione_o_divorzio"),
    ("I coeredi non si accordano sulla divisione della casa: che facciamo?", "suc_quote_eredita"),
    ("Mio padre ha donato tutto a mio fratello e mi ha escluso dal testamento: posso agire?", "suc_quote_eredita"),
    ("Devo fare ricorso al TAR contro un diniego di permesso di costruire notificato il 10/11/2026", "amm_costo_ricorso_tar"),
    ("Il mio cliente è stato licenziato per giusta causa il 10/11/2026", "lav_dimissioni_giusta_causa"),
    ("Il condominio ha costruito un muro in cortile senza delibera", "prop_distanze_costruzioni"),
])
def test_non_prende_le_domande_vicine(frase, mai):
    r = risposta(frase)
    assert r is None or r.regola != mai, r.regola


def test_sono_riconosciute_come_domande_frequenti():
    from lex.harness.fattispecie.materia_domande_frequenti import domanda_frequente

    for frase, regola in CASI:
        assert regola == "sfratto_morosita" or domanda_frequente(frase), frase


@pytest.mark.parametrize("frase", [
    "Come faccio a mandare via un inquilino che non paga?",
    "L'inquilino non paga da quattro mesi, come lo sfratto?",
    "Voglio sfrattare un conduttore moroso",
])
def test_l_inquilino_moroso_e_lo_sfratto_senza_far_scegliere(frase):
    from lex.harness.nomi_espliciti import scelta_dal_nome

    assert scelta_dal_nome(["negoziazione_locazione_inadatta", "sfratto_morosita"], frase) == "sfratto_morosita"
