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


# --- Contesto Lex senza fascicolo: solo il cliente nominato per intero e solo se l'utente può vederlo (18/12/2026) ---

def _richiesta(monkeypatch, utente, condivisi=()):
    from flask import Flask, g

    from lex.context import anagrafica_context as anagrafica

    monkeypatch.setattr(anagrafica, "get_clienti", lambda: _GestoreClienti())
    app = Flask(__name__)
    app.extensions["core_runtime"] = {
        "get_condivisioni": lambda: SimpleNamespace(ids_clienti_accessibili=lambda _id: set(condivisi))}
    contesto = app.test_request_context("/api/assistente/chat")
    contesto.push()
    g.utente_corrente = utente
    return anagrafica, contesto


def _utente(*permessi):
    return SimpleNamespace(id="u1", ha_permesso=lambda nome: nome in permessi)


def test_cliente_nominato_per_intero_entra_nel_contesto_di_chi_puo_vederlo(monkeypatch):
    anagrafica, contesto = _richiesta(monkeypatch, _utente("clienti.leggi"))
    try:
        esito = anagrafica.load_anagrafica_context(question="mi dai i dati del cliente Giovanna Alessi")
        assert [c["id"] for c in esito["clienti"]] == ["c2"] and esito["soggetti"] == []
        # il solo cognome, una domanda generica o una domanda vuota non caricano nessuno
        for domanda in ("pratica Alessi", "come si calcola il contributo unificato?", ""):
            assert anagrafica.load_anagrafica_context(question=domanda)["clienti"] == []
    finally:
        contesto.pop()


def test_utente_senza_visibilita_che_nomina_un_cliente_non_riceve_nulla(monkeypatch):
    anagrafica, contesto = _richiesta(monkeypatch, _utente(), condivisi={"c1"})
    try:
        assert anagrafica.load_anagrafica_context(question="dati del cliente Giovanna Alessi")["clienti"] == []
        assert anagrafica.load_anagrafica_context(question="codice fiscale LSSGNN90E70L063G")["clienti"] == []
        # la cartella condivisa con lui resta consultabile
        assert [c["id"] for c in anagrafica.load_anagrafica_context(question="cliente Antonio Affinito")["clienti"]] == ["c1"]
    finally:
        contesto.pop()


def test_senza_utente_o_fuori_da_una_richiesta_nessun_cliente(monkeypatch):
    anagrafica, contesto = _richiesta(monkeypatch, None)
    try:
        assert anagrafica.load_anagrafica_context(question="dati del cliente Giovanna Alessi")["clienti"] == []
    finally:
        contesto.pop()
    assert anagrafica.load_anagrafica_context(question="dati del cliente Giovanna Alessi")["clienti"] == []
