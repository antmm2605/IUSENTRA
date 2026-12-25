"""Telefonata di prova con audio vero del 24/12/2026 (giro g2): Lex deve rispondere come una persona.

Difetti trovati parlando: «come va?» ignorato, «domani ho qualcosa di importante?» letto solo sugli appuntamenti
(e così taceva un appello in scadenza), «me lo ripeti?» non ripeteva, «il telefono è non registrato», e la
scadenza chiesta per nome detta con il titolo grezzo e «altre 23 scadenze con lo stesso nome».
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from pct.clienti import Cliente, TipoCliente
from tests.test_lex_colloquio_impegni_anagrafica import agenda  # noqa: F401
from tests.test_lex_segretaria_capacita import chiamata  # noqa: F401
from web.services import lex_colloquio_naturale as naturale
from web.services import lex_colloquio_seguiti as seguiti
from web.services import lex_colloquio_studio as studio


@pytest.fixture
def senza_modello(monkeypatch):
    monkeypatch.setattr(naturale, "attivo", lambda: False)


# ------------------------------------------------------------------ saluti
@pytest.mark.parametrize("frase", ["Buonasera Lex, come va?", "Buona sera, Lex, come va?", "buongiorno, come stai?"])
def test_saluto_con_come_va_risponde_bene_grazie(chiamata, senza_modello, frase):
    testo = chiamata.dico(frase)["text"]
    assert re.fullmatch(r"(Buongiorno|Buon pomeriggio|Buonasera), Avvocato Bianchi\. Bene, grazie\. Mi dica pure\.", testo)


@pytest.mark.parametrize("frase", ["come va?", "come stai Lex?", "tutto bene?"])
def test_come_va_senza_saluto(chiamata, senza_modello, frase):
    assert chiamata.dico(frase)["text"] == "Bene, grazie, Avvocato. Mi dica pure."


# ------------------------------------------------------------------ ripetere
@pytest.mark.parametrize("frase", ["Non ho capito bene, me lo ripeti?", "Ho capito... me lo ripeti.", "puoi ripetere?",
                                   "come hai detto?", "scusa, non ho sentito"])
def test_ripeti_ridice_l_ultima_risposta(chiamata, senza_modello, monkeypatch, frase):
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    prima = chiamata.dico("che impegni ho la prossima settimana")
    ancora = chiamata.dico(frase)
    assert ancora["text"] == prima["text"]
    assert ancora["voice"] == "Certo, le ripeto. " + prima["voice"]
    assert ancora["source"] == prima["source"]
    assert chiamata.dico("me lo ripeti ancora?")["text"] == prima["text"]


def test_ripeti_a_inizio_chiamata_non_inventa_una_ripetizione(chiamata, senza_modello):
    assert not chiamata.dico("me lo ripeti?").get("voice", "").startswith("Certo, le ripeto.")


# ------------------------------------------------------------------ «ho qualcosa domani?»
@pytest.mark.parametrize("frase", [
    "senti domani ho qualcosa di importante",
    "domani ho qualcosa",
    "sono libero domani",
    "c e qualcosa di urgente la prossima settimana",
    "ho qualcosa da fare la prossima settimana",
    "domani cosa ho",
])
def test_ho_qualcosa_vuol_dire_tutti_gli_impegni(frase):
    assert studio.topic(frase, None) == "impegni"


@pytest.mark.parametrize("frase", ["c e qualcosa di nuovo nel fascicolo rossi", "ci sono pec di oggi"])
def test_qualcosa_senza_tempo_non_diventa_agenda(frase):
    assert studio.topic(frase, None) != "impegni"


def test_seguito_della_settimana_dopo_ho_qualcosa_legge_anche_le_scadenze(agenda):
    testo, fonte, stato = studio.resolve("senti, domani ho qualcosa di importante?", {}, "")
    assert stato["topic"] == "impegni" and fonte == "Agenda e scadenziario"
    testo, _, _ = studio.resolve("È per la prossima settimana.", stato, "")
    assert testo.startswith("La prossima settimana ha 1 udienza, 1 appuntamento e 1 scadenza.")
    assert "termine perentorio" in testo


# ------------------------------------------------------------------ recapiti mancanti
def test_telefono_mancante_detto_in_italiano():
    cliente = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    testo = studio.describe_client(cliente, "mi dai il numero di telefono di mario rossi", True)
    assert testo == "Rossi Mario. Non ho un numero di telefono registrato."
    assert "non registrato" not in testo.lower()


# ------------------------------------------------------------------ la scadenza chiesta per nome
@pytest.fixture
def appelli(monkeypatch):
    oggi = datetime.now(studio.db.ROME).date()
    lunedi = oggi + timedelta(days=7 - oggi.weekday())
    titolo = "Appello (termine breve) — notifica ricevuta: sentenza"
    voci = [(oggi - timedelta(days=10), SimpleNamespace(titolo=titolo, perentorio=True, id_fascicolo="F0")),
            (lunedi, SimpleNamespace(titolo=titolo, perentorio=True, id_fascicolo="F1")),
            (lunedi + timedelta(days=40), SimpleNamespace(titolo=titolo, perentorio=True, id_fascicolo="F2"))]
    pratiche = {"F0": "Verdi contro Neri", "F1": "Rossi contro Bianchi", "F2": "Gialli contro Blu"}
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: voci)
    monkeypatch.setattr(studio.db, "case_by_id", lambda cid: SimpleNamespace(id=cid, titolo=pratiche[cid]))
    return lunedi


def test_scadenza_per_nome_e_la_prossima_detta_come_una_persona(appelli):
    testo, fonte, _ = seguiti._seguito_scadenza("quella dell appello quando scade esattamente", {})
    assert fonte == "Scadenziario"
    assert testo.startswith(f"Appello (termine breve) per la pratica Rossi contro Bianchi: scade il {appelli:%d/%m/%Y}")
    assert "termine perentorio" in testo
    assert "notifica ricevuta" not in testo and "stesso nome" not in testo
    assert testo.endswith("Con lo stesso titolo ce n’è un’altra, in un’altra pratica.")


def test_scadenza_per_nome_preferisce_quella_appena_detta(appelli):
    detta = appelli + timedelta(days=40)
    stato = {"storia": [["che scadenze ho", f"Il {detta:%d/%m/%Y} scade appello (termine breve) per Gialli."]]}
    testo, _, _ = seguiti._seguito_scadenza("quella dell appello quando scade", stato)
    assert testo.startswith(f"Appello (termine breve) per la pratica Gialli contro Blu: scade il {detta:%d/%m/%Y}")


# ------------------------------------------------------------------ la telefonata intera (giro g3 del 24/12/2026)
def test_telefonata_domani_ho_qualcosa_poi_la_prossima_settimana(chiamata, agenda, senza_modello):
    """«Senti, domani ho qualcosa di importante?» lo prendeva il gestore dell'agenda, che non guarda le scadenze e
    lasciava l'argomento «appuntamenti»: «E per la prossima settimana?» non trovava più la strada (18 s di attesa)."""
    primo = chiamata.dico("Senti, domani ho qualcosa di importante?")
    assert primo["source"] == "Agenda e scadenziario"
    secondo = chiamata.dico("È per la prossima settimana.")
    assert secondo["text"].startswith("La prossima settimana ha 1 udienza, 1 appuntamento e 1 scadenza.")


def test_telefonata_domani_libero_poi_la_prossima_settimana(chiamata, agenda, senza_modello, monkeypatch):
    monkeypatch.setattr(studio.db, "appointments", lambda start, end, udienze: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    primo = chiamata.dico("Sono libero domani?")
    assert primo["text"] == "Sì, domani non ha impegni in agenda né scadenze."
    secondo = chiamata.dico("E per la prossima settimana?")
    assert secondo["source"] == "Agenda e scadenziario"


# ------------------------------------------------------------------ una parola storpiata dal riconoscimento
def test_cliente_trovato_anche_con_una_parola_storpiata():
    """«Mi dai il numero…» trascritto «Comitne il numero…» (prova a voce del 24/12/2026): la parola che non è il nome di
    nessun cliente non deve far dire «non trovo un cliente»; con due parole sconosciute non si tira a indovinare."""
    clienti = [SimpleNamespace(nome_completo="Rossi Mario"), SimpleNamespace(nome_completo="Verdi Maria")]
    assert studio.clienti_nominati(["mario", "rossi"], clienti) == [clienti[0]]
    assert studio.clienti_nominati(["comitne", "mario", "rossi"], clienti) == [clienti[0]]
    assert studio.clienti_nominati(["comitne", "dimmelo", "rossi"], clienti) == []
    assert studio.clienti_nominati(["comitne"], clienti) == []
    assert studio.clienti_nominati(["comitne", "maria", "rossi"], clienti) == []   # nome e cognome di due clienti
    # «Mi dè il numero…»: «de» è anche l'inizio di un cognome («De Luca»), ma tolto lui il nome torna.
    con_de = [*clienti, SimpleNamespace(nome_completo="De Luca Anna")]
    assert studio.clienti_nominati(["de", "mario", "rossi"], con_de) == [clienti[0]]


@pytest.mark.parametrize("frase, correzione", [
    ("Scusa, aspetta, quella dell'appello, quando scade esattamente?", False),   # giro g3 del 24/12/2026
    ("Scusa, e domani?", False),
    ("Scusi un attimo, ci sono PEC nuove?", False),
    ("Scusa", True),
    ("Scusa, non quella", True),
    ("Scusa, intendevo la pratica 123 del 2026", True),
    ("Scusi, 123 del 2026", True),
    ("No, intendevo l'altra", True),
    ("123 del 2026", True),
])
def test_scusa_seguito_da_una_domanda_nuova_non_e_una_correzione(frase, correzione):
    assert studio._e_correzione(frase) is correzione


def test_domanda_nuova_detta_con_scusa_sopra_una_verifica_risponde(chiamata, agenda, senza_modello, monkeypatch):
    """Giro g3: «Scusa, aspetta, quella dell'appello…» detto mentre Lex verificava arriva senza contesto (il browser lo
    azzera) e con la domanda interrotta: deve rispondere sulla scadenza, non chiedere il numero di ruolo."""
    scadenza = SimpleNamespace(titolo="Appello (termine breve) — notifica ricevuta: sentenza", perentorio=True,
                               id_fascicolo="F1")
    lunedi = agenda.date()
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [(lunedi, scadenza)])
    esito = chiamata.dico("Scusa, aspetta, quella dell'appello, quando scade esattamente?",
                          interrupted="È per la prossima settimana.")
    assert esito["source"] == "Scadenziario"
    assert esito["text"].startswith(f"Appello (termine breve) per la pratica Rossi contro Bianchi: scade il {lunedi:%d/%m/%Y}")


# ------------------------------------------------------------------ PEC dopo aver parlato di un cliente (giro g5)
@pytest.mark.parametrize("domanda", ["Ci sono PEC nuove oggi?", "Sono arrivate PEC stamattina?", "ci sono pec di oggi"])
def test_pec_nuove_riguardano_lo_studio_anche_dopo_un_cliente(monkeypatch, domanda):
    """Dopo il telefono di un cliente, «Ci sono PEC nuove oggi?» cercava il domicilio PEC del cliente."""
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "inbox", lambda *a, **k: ([], False))
    monkeypatch.setattr(studio.helpers, "get_clienti", lambda: pytest.fail("il cliente di prima non c'entra"))
    testo, fonte, _ = studio.resolve(domanda, {"client": "C1", "topic": "recapiti"}, "")
    assert fonte == "PEC ricevute" and "cliente" not in testo


def test_pec_del_cliente_restano_del_cliente(monkeypatch):
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "inbox", lambda *a, **k: ([], False))
    cliente = SimpleNamespace(id="C1", nome_completo="Rossi Mario", recapiti=SimpleNamespace(pec=""))
    monkeypatch.setattr(studio.helpers, "get_clienti", lambda: SimpleNamespace(get=lambda cid: cliente))
    with pytest.raises(studio.Clarify, match="Non trovo un indirizzo PEC per il cliente. Per la casella completa chieda"):
        studio.resolve("ci sono pec nuove da questo cliente?", {"client": "C1", "topic": "recapiti"}, "")
