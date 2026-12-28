"""Termini di legge chiesti in generale durante la chiamata (prova del 26/12/2026 sui dati dello studio di prova).

«Che termine ho per opporre un decreto ingiuntivo?» rispondeva con una scadenza qualsiasi di un'altra pratica (nel
titolo c'era la parola «decreto»); «quanto tempo ho per fare appello?» elencava tutte le scadenze aperte. Un collega
risponde con la legge: la domanda è per Lex AI. Le scadenze dello studio restano allo scadenziario.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from lex.ambito_domande import termine_di_legge, termine_di_un_atto
from tests.test_lex_segretaria_capacita import chiamata  # noqa: F401
from web.services import lex_colloquio_naturale as naturale
from web.services import lex_colloquio_seguiti as seguiti
from web.services import lex_colloquio_studio as studio
from web.services.lex_voce_nomi import nome_detto

IN_GENERALE = [
    "Entro quando devo impugnare un licenziamento?",
    "Che termine ho per opporre un decreto ingiuntivo?",
    "Quanto tempo ho per fare appello?",
    "Quanti giorni ho per impugnare una multa?",
    "In quanto tempo si prescrive un credito di lavoro?",
    "Quali sono i termini per il ricorso in cassazione?",
    "Quanto tempo ha il mio cliente per presentare querela?",
    "Ho ricevuto un'ordinanza-ingiunzione del Garante notificata il 15/11/2026: entro quando faccio opposizione?",
]
DELLO_STUDIO = [
    "Che scadenze ho domani?",
    "Cosa mi scade la prossima settimana?",
    "Quanto tempo ho domani tra un'udienza e l'altra?",
    "Entro quando devo depositare le memorie di questa pratica?",
    "Quanto tempo ho ancora per l'appello della pratica RG 166/2026?",
    "Quanti giorni mancano all'appello?",
    "Quanto tempo ho libero oggi?",
]


@pytest.fixture
def scadenze(monkeypatch):
    oggi = datetime.now(studio.db.ROME).date()
    voci = [(oggi + timedelta(days=9), SimpleNamespace(
        titolo="Notificare ricorso e decreto di fissazione dell'udienza", perentorio=False, id_fascicolo="",
        descrizione="Cliente: ROSSI MARIO RG: 166/2026"))]
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda start, end, *_: [(d, i) for d, i in voci if start <= d <= end])
    return voci


@pytest.fixture
def modello_che_sbaglia(monkeypatch):
    """Il modello piccolo riporta la domanda di legge alle scadenze dello studio, come nella prova reale."""
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "parla", lambda *a, **k: None)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: "che scadenze ho")


@pytest.mark.parametrize("frase", IN_GENERALE)
def test_termine_chiesto_in_generale(frase):
    assert termine_di_legge(frase)


@pytest.mark.parametrize("frase", DELLO_STUDIO)
def test_termine_dello_studio(frase):
    assert not termine_di_legge(frase)


@pytest.mark.parametrize("frase", IN_GENERALE)
def test_il_termine_di_legge_lo_dice_lex_ai(chiamata, modello_che_sbaglia, scadenze, frase):
    risposta = chiamata.dico(frase)
    assert risposta["source"] == "Lex AI" and "166/2026" not in risposta["text"], risposta


def test_scadenza_con_lo_stesso_atto_resta_allo_scadenziario(chiamata, modello_che_sbaglia, scadenze):
    oggi = scadenze[0][0]
    scadenze.append((oggi, SimpleNamespace(titolo="Appello (termine breve)", perentorio=True, id_fascicolo="",
                                           descrizione="RG: 12/2025")))
    risposta = chiamata.dico("Quando scade il termine per l'appello?")
    assert risposta["source"] == "Scadenziario" and "Appello (termine breve)" in risposta["text"], risposta


def test_senza_una_scadenza_di_quell_atto_risponde_la_legge(chiamata, modello_che_sbaglia, scadenze):
    """«Decreto» da solo non basta: la scadenza trovata riguardava la notifica di un ricorso, non l'opposizione."""
    domanda = "Quando scade il termine per l'opposizione a decreto ingiuntivo?"
    assert termine_di_un_atto(domanda) and seguiti._seguito_scadenza(studio.norm(domanda), {}) is None
    risposta = chiamata.dico(domanda)
    assert risposta["source"] == "Lex AI", risposta


def test_scadenza_con_piu_parole_in_comune_vince(scadenze):
    oggi = scadenze[0][0]
    scadenze.append((oggi + timedelta(days=20), SimpleNamespace(
        titolo="Opposizione a decreto ingiuntivo", perentorio=True, id_fascicolo="", descrizione="RG: 12/2025")))
    testo, _, _ = seguiti._seguito_scadenza(studio.norm("Quando scade l'opposizione a decreto ingiuntivo?"), {})
    assert testo.startswith("Opposizione a decreto ingiuntivo"), testo


# ------------------------------------------------------------------ «leggimi il resto» quando è già stato detto tutto
@pytest.mark.parametrize("frase", [
    "Il titolo esecutivo non è stato notificato prima del precetto: il pignoramento è nullo?",
    "Posso licenziare un dipendente in malattia?",
    "Gli eredi devono pagare i debiti del padre?",
    "Il risarcimento del danno da provvedimento illegittimo si può chiedere senza l'azione di annullamento?",
])
def test_domanda_di_diritto_frequente_non_diventa_una_ricerca_nello_studio(chiamata, modello_che_sbaglia, scadenze, frase):
    """«…non è stato notificato…» faceva chiedere «di quale pratica parliamo?» (prova del 26/12/2026)."""
    assert chiamata.dico(frase)["source"] == "Lex AI"


@pytest.mark.parametrize("frase", ["leggimi il resto", "sì, leggimi il resto", "continua", "vai avanti"])
def test_quando_non_c_e_altro_lex_lo_dice(chiamata, modello_che_sbaglia, scadenze, frase):
    """Prova del 26/12/2026: senza un seguito Lex cercava per mezzo minuto o leggeva le scadenze della settimana."""
    prima = chiamata.dico("Quanto tempo ho per fare appello?")
    risposta = chiamata.dico(frase)
    assert risposta["text"].startswith("Non c’è altro"), risposta["text"]
    # Il discorso resta quello di prima: «me lo ripeti?» ridice la risposta, non questa frase.
    assert prima["text"] in chiamata.dico("me lo ripeti?")["text"]


def test_il_seguito_di_un_elenco_resta_disponibile():
    for chiave in ("more", "lettura", "atto", "atti_offset", "norma", "resto", "offerta", "pending"):
        assert not studio._niente_altro("continua", {chiave: "x", "ultima": {"voce": "a"}}), chiave
    assert not studio._niente_altro("sì", {"ultima": {"voce": "a"}})
    assert not studio._niente_altro("leggimi la PEC del tribunale", {"ultima": {"voce": "a"}})


def test_un_ufficio_con_la_maiuscola_non_e_il_nome_di_un_cliente():
    assert not nome_detto("Entro quando faccio opposizione all'ordinanza del Garante?")
    assert not nome_detto("In quanto tempo si prescrive il TFR?")
    assert not nome_detto("Le dimissioni per giusta causa danno diritto alla NASpI?")
    assert not nome_detto("Il socio di una SpA può recedere?")
    assert nome_detto("Quanto tempo ho per l'appello di Bianchi?")
