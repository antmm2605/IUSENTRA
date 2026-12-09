"""Riservatezza: una domanda generica non deve mai mostrare dati di clienti.

Difetto del collaudo in chat del 07/12 (Q48, Q49, Q119, Q125, W34, F37): sulle
domande fuori ambito, sul menu o giuridiche non riconosciute Lex mostrava come
«fonti interne verificate» nomi e codici fiscali dei primi clienti in
anagrafica, per un ripiego sui primi otto clienti.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from web.services import assistente_studio_context as ctx


def _cliente(idx, cognome, nome, cf, *, ragione="", tipo="PERSONA_FISICA"):
    nome_completo = ragione if ragione else f"{cognome} {nome}"
    return SimpleNamespace(
        id=f"c{idx}",
        cognome=cognome,
        nome=nome,
        ragione_sociale=ragione,
        nome_completo=nome_completo,
        codice_fiscale=cf,
        partita_iva="",
        avvocato_referente="",
        tipo=SimpleNamespace(value=tipo),
        stato=SimpleNamespace(value="ATTIVO"),
        recapiti=SimpleNamespace(email="", pec="", telefono=""),
    )


_CLIENTI = [
    _cliente(1, "Affinito", "Antonio", "FFNNTN86S10A512G"),
    _cliente(2, "Alessi", "Giovanna", "LSSGNN90E70L063G"),
    _cliente(3, "Alfano", "Giuseppe", "LFNGPP88D17I356K"),
    _cliente(4, "Amato", "Francesca Nunzia", "MTAFNC91M67D086Z"),
    _cliente(5, "", "", "01234567890", ragione="Edilnova Costruzioni S.r.l.", tipo="PERSONA_GIURIDICA"),
]


class _GestoreClienti:
    def tutti(self):
        return list(_CLIENTI)

    def statistiche(self):
        return {"totale": len(_CLIENTI), "con_procedimenti_attivi": 2}

    def cerca(self, testo=""):
        t = (testo or "").lower()
        return [c for c in _CLIENTI if t and (t in c.nome_completo.lower() or t in c.codice_fiscale.lower())]


@pytest.fixture(autouse=True)
def _anagrafica_finta(monkeypatch):
    monkeypatch.setattr(ctx, "get_clienti", lambda: _GestoreClienti())


def _testo(lines, sources):
    return " ".join(lines) + " " + " ".join(f"{s.get('citation','')} {s.get('text','')} {s.get('title','')}" for s in sources)


DOMANDE_GENERICHE = [
    "Scrivimi la ricetta della carbonara",
    "A cosa serve la voce di menu Comunicazioni?",
    "Differenza fra regolamento e direttiva UE",
    "Una direttiva non recepita non può mai essere invocata da un privato contro lo Stato?",
    "Che tempo fa domani a Napoli?",
    "Come si calcola il termine per l'appello?",
    "Quali clienti abbiamo?",
    "Mostrami l'anagrafica",
    "ciao",
    "",
]


@pytest.mark.parametrize("domanda", DOMANDE_GENERICHE)
def test_domanda_generica_non_mostra_dati_di_clienti(domanda):
    lines, sources = ctx._clienti_lines(domanda)
    testo = _testo(lines, sources)
    assert sources == []
    for cliente in _CLIENTI:
        assert cliente.codice_fiscale not in testo
        assert cliente.nome_completo not in testo
        if cliente.cognome:
            assert cliente.cognome not in testo


@pytest.mark.parametrize(
    "domanda,atteso",
    [
        ("Che fascicoli ha Alessi Giovanna?", "Alessi Giovanna"),
        ("Giovanna Alessi ha pagato l'acconto?", "Alessi Giovanna"),
        ("Situazione del cliente Alfano", "Alfano Giuseppe"),
        ("Dati del cliente con CF FFNNTN86S10A512G", "Affinito Antonio"),
        ("Pratiche aperte per Edilnova Costruzioni", "Edilnova Costruzioni S.r.l."),
    ],
)
def test_domanda_su_un_cliente_mostra_solo_quel_cliente(domanda, atteso):
    lines, sources = ctx._clienti_lines(domanda)
    titoli = [s.get("title") for s in sources]
    assert titoli == [atteso]


def test_cognome_da_solo_senza_contesto_di_cliente_non_basta():
    # «Amato» è anche una parola comune: senza nome o riferimento a un
    # cliente/fascicolo non si mostra nessuna anagrafica.
    _lines, sources = ctx._clienti_lines("Il bene amato dal legislatore è la certezza")
    assert sources == []


def test_contesto_lex_senza_fascicolo_non_carica_anagrafiche(monkeypatch):
    from lex.context import anagrafica_context

    monkeypatch.setattr(anagrafica_context, "get_clienti", lambda: _GestoreClienti())
    monkeypatch.setattr(
        anagrafica_context,
        "get_soggetti",
        lambda: SimpleNamespace(tutti=lambda: list(_CLIENTI)),
    )
    assert anagrafica_context.load_anagrafica_context(pratica_id="") == {"clienti": [], "soggetti": []}
