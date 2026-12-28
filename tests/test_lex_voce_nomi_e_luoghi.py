"""Luoghi, uffici e sigle con la maiuscola non sono cognomi (banco del 28/12/2026).

«Mi è scaduto il permesso di soggiorno mentre ero al mio Paese» cercava una pratica dello studio: «Paese» sembrava il nome di
un cliente. Lo stesso accadeva con Milano, la Germania, la Soprintendenza o l'F24. I nomi delle persone restano nomi.
"""
from __future__ import annotations

import pytest

from tests.test_lex_segretaria_capacita import chiamata  # noqa: F401
from web.services.lex_voce_nomi import nome_detto

SENZA_PERSONE = [
    "Mi è scaduto il permesso di soggiorno mentre ero al mio Paese",
    "Mia moglie è scappata con i bambini in Germania",
    "Ho lavorato in tre Paesi diversi",
    "Mi spostano da Roma a Bologna da un giorno all'altro",
    "Lui vive a Torino e io a Reggio Calabria, dove si fa la causa?",
    "Devo andare al tribunale di New York per un'eredità",
    "Ho comprato casa a La Spezia e il tetto perde",
    "Ho una casa a Bari o Lecce, dove pago le tasse?",
    "Voglio far venire mia moglie dal Marocco",
    "Pacchi dalla Cina che non arrivano mai",
    "Lo zio che vive in America ci ha lasciato dei soldi",
    "La Soprintendenza ha detto di no ai lavori",
    "Ho sbagliato a pagare l'F24 delle tasse",
    "È arrivata la Guardia di Finanza in ditta",
    "Che differenza c'è tra S.r.l. e S.p.A.?",
    "Che cosa mi serve per fare un B&B?",
    "Mi sono sposato a Las Vegas, vale in Italia?",
    "Che cos'è la legge Pinto?",
    "Voglio fare causa al Ministero della Salute",
    "Mio marito è in Marina e nostro figlio è disabile grave",
    "Il TAR Lazio decide anche per i concorsi nazionali?",
    "Posso riaprire la causa dopo Strasburgo?",
    "Lo zio ha lasciato la casa di via Roma",
]
CON_UNA_PERSONA = [
    "Quando è la prossima udienza di Bianchi?",
    "Il telefono di Messina",
    "Ci sono novità sulla pratica Ferrara?",
    "Quanto mi deve ancora il cliente Milano?",
    "Dammi i recapiti della signora Genova",
    "La causa Francia a che punto è?",
    "Vorrei il telefono di Rossi che vive a Milano",
    "Che udienza ha il signor De Luca a Napoli?",
    "La causa di Ancona contro il condominio",
    "Mio cognato Greco è partito per la Francia",
    "Mia zia si chiama Marina",
]


@pytest.mark.parametrize("frase", SENZA_PERSONE)
def test_un_luogo_o_un_ufficio_non_e_un_cognome(frase):
    assert not nome_detto(frase)


@pytest.mark.parametrize("frase", CON_UNA_PERSONA)
def test_il_nome_di_una_persona_resta_un_nome(frase):
    assert nome_detto(frase)


def test_la_domanda_di_legge_con_un_luogo_non_cerca_una_pratica(chiamata):  # noqa: F811
    risposta = chiamata.dico("Mi è scaduto il permesso di soggiorno mentre ero al mio Paese")
    assert "pratica visibile" not in risposta["voice"]
    assert risposta["source"] == "Lex AI"
