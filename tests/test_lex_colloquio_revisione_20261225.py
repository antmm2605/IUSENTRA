"""Revisione indipendente del 25/12/2026 sulle correzioni della telefonata di Lex: casi limite trovati e corretti.

Ogni prova riproduce un difetto segnalato: «sono libero domani?» detto dentro una pratica, «né scadenze» senza il
permesso dello scadenziario, «ho tempo domani?», ripetizioni scattate su domande vere, date che si contengono
(«2 gennaio» in «12 gennaio»), giorni presi dalla domanda, nomi ridotti di un'altra persona.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from tests.test_lex_segretaria_capacita import chiamata  # noqa: F401
from web.services import lex_colloquio_naturale as naturale
from web.services import lex_colloquio_panoramica as panoramica
from web.services import lex_colloquio_seguiti as seguiti
from web.services import lex_colloquio_studio as studio


@pytest.fixture
def senza_modello(monkeypatch):
    monkeypatch.setattr(naturale, "attivo", lambda: False)


@pytest.fixture
def domani_scade_altrove(monkeypatch):
    """Domani scade un termine nella pratica F2; si sta parlando della pratica F1."""
    domani = datetime.now(studio.db.ROME).date() + timedelta(days=1)
    scadenza = SimpleNamespace(titolo="Deposito memoria", perentorio=True, id_fascicolo="F2")
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda start, end, fid="", cid="": [(domani, scadenza)] if fid in ("", "F2") else [])
    monkeypatch.setattr(studio.db, "case_by_id", lambda cid: SimpleNamespace(id=cid, titolo="Verdi contro Neri", numero="",
                                                                             id_cliente="", rg=""))
    return domani


# ------------------------------------------------------------------ 1. «sono libero domani?» dentro una pratica
@pytest.mark.parametrize("frase", ["Sono libero domani?", "sono libera domani", "domani sono impegnato?", "ho tempo domani?"])
def test_libero_domani_guarda_tutto_lo_studio_anche_dentro_una_pratica(domani_scade_altrove, frase):
    testo, _, stato = studio.resolve(frase, {"case": "F1", "topic": "fascicoli"}, "")
    assert "deposito memoria" in testo.lower() and "libero" not in testo.lower()
    assert stato.get("topic") == "impegni"


# ------------------------------------------------------------------ 2. «né scadenze» solo con lo scadenziario
def test_ne_scadenze_detto_solo_a_chi_legge_lo_scadenziario(monkeypatch):
    monkeypatch.setattr(studio.db, "allowed", lambda permesso: permesso != "scadenziario.leggi")
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: pytest.fail("lo scadenziario non si legge senza permesso"))
    testo, fonte, _ = panoramica._agenda("sono libero domani", {})
    assert testo == "Sì, domani non ha impegni in agenda." and fonte == "Agenda"


# ------------------------------------------------------------------ 3. le stesse forme nei due gestori
@pytest.mark.parametrize("frase", ["ho tempo domani", "sono disponibile domani", "domani ho impegni", "sono libero domani",
                                   "siamo disponibili lunedi", "domani sono libera"])
def test_forme_della_disponibilita_sono_sempre_impegni(frase):
    assert studio.topic(frase, "pec") == "impegni"
    assert studio.topic(frase, None) == "impegni"


# ------------------------------------------------------------------ 4. ripetere solo quando si chiede di ripetere
@pytest.mark.parametrize("frase", ["mi ripeti il numero di telefono di Rossi?", "non ho capito, chi è il giudice?",
                                   "non ho capito, cosa devo fare domani?", "ridimmi l'indirizzo email di Bianchi",
                                   "ripeti quando scade l'appello", "non ho sentito l'orario dell'udienza"])
def test_domanda_vera_con_ripeti_non_ridice_la_risposta_precedente(frase):
    assert not studio._chiede_di_ripetere(frase)


@pytest.mark.parametrize("frase", ["Non ho capito bene, me lo ripeti?", "puoi ripetere?", "come hai detto?",
                                   "scusa, non ho sentito", "ripeti l'ultima risposta", "me lo puoi ripetere per favore",
                                   "può ripetere più lentamente?", "cosa hai detto?"])
def test_richiesta_di_ripetere_riconosciuta(frase):
    assert studio._chiede_di_ripetere(frase)


def test_ripetizione_di_una_risposta_lunga_lo_dice():
    lunga = "Prima parte della risposta. " * 80
    ultima = studio._ultima_risposta(lunga, lunga, "Fascicoli")
    assert ultima["tagliata"] is True and ultima["testo"].endswith("Il resto è nella risposta precedente.")
    assert len(ultima["voce"]) <= studio.ULTIMA_CARATTERI and ultima["voce"].endswith("risposta.")
    breve = studio._ultima_risposta("Domani è libero.", "Domani è libero.", "Agenda")
    assert "tagliata" not in breve and breve["testo"] == "Domani è libero."


# ------------------------------------------------------------------ 5. date che si contengono
def test_scadenza_nominata_non_confonde_2_gennaio_con_12_gennaio():
    anno = datetime.now(studio.db.ROME).year + 1
    voci = [(date(anno, 1, 2), SimpleNamespace(titolo="Appello", id_fascicolo="F1")),
            (date(anno, 1, 12), SimpleNamespace(titolo="Appello", id_fascicolo="F2"))]
    stato = {"storia": [["che scadenze ho", "Il 12 gennaio scade l'appello."]]}
    assert seguiti._scadenza_indicata(voci, date(anno - 1, 12, 25), stato)[0] == date(anno, 1, 12)


def test_stessa_pratica_detta_solo_se_la_pratica_e_nota(monkeypatch):
    oggi = datetime.now(studio.db.ROME).date()
    voci = [(oggi + timedelta(days=3), SimpleNamespace(titolo="Appello", perentorio=False, id_fascicolo="")),
            (oggi + timedelta(days=9), SimpleNamespace(titolo="Appello", perentorio=False, id_fascicolo=""))]
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: voci)
    testo, _, _ = seguiti._seguito_scadenza("quella dell appello quando scade", {})
    assert "stessa pratica" not in testo and testo.endswith("Con lo stesso titolo ce n’è un’altra.")


# ------------------------------------------------------------------ 6. giorni detti dalla voce
def test_giorno_della_domanda_non_autorizza_la_voce():
    dati = "La prossima settimana ha 1 scadenza. Lunedì 28, scade appello, termine perentorio."
    assert not naturale._fedele("Domani scade appello, termine perentorio.", dati, "ho qualcosa domani o nei prossimi giorni?")


def test_domani_ammesso_se_la_data_dei_dati_e_domani(monkeypatch):
    dati = "Appello: scade il 28/12/2026, termine perentorio."
    monkeypatch.setattr(naturale, "_oggi", lambda: date(2026, 12, 27))
    assert naturale._fedele("Domani scade l'appello, termine perentorio.", dati, "quando scade?")
    monkeypatch.setattr(naturale, "_oggi", lambda: date(2026, 12, 25))
    assert not naturale._fedele("Domani scade l'appello, termine perentorio.", dati, "quando scade?")


def test_giorni_scambiati_fra_due_scadenze_non_passano():
    dati = "Lunedì 28 scade l'appello; martedì 29 scade il ricorso."
    assert naturale._fedele("Lunedì 28 scade l'appello e martedì 29 il ricorso.", dati, "che scadenze ho")
    assert not naturale._fedele("Martedì 28 scade l'appello e lunedì 29 il ricorso.", dati, "che scadenze ho")


# ------------------------------------------------------------------ 7. novità di una pratica non sono impegni
@pytest.mark.parametrize("frase", ["c e niente di nuovo sulla pratica rossi oggi", "ci sono novita oggi sulla causa bianchi",
                                   "c e qualcosa di nuovo oggi nel fascicolo verdi"])
def test_novita_della_pratica_non_diventano_agenda(frase):
    assert studio.topic(frase, None) != "impegni"


# ------------------------------------------------------------------ 10-11. nomi di persona
def test_nome_ridotto_vicino_al_nome_si_conferma():
    """«Gian Mario Rossi» non è un cliente: togliendo «gian» si arriva a Rossi Mario, un'altra persona."""
    rossi = SimpleNamespace(id="C1", nome_completo="Rossi Mario")
    assert studio.cliente_detto(["gian", "mario", "rossi"], [rossi], "telefono di gian mario rossi") == ([rossi], True)
    # La parola storpiata lontana dal nome («Comitne il numero…») non è parte del nome: nessuna conferma.
    assert studio.cliente_detto(["comitne", "mario", "rossi"], [rossi],
                                "comitne il numero di telefono di mario rossi") == ([rossi], False)
    assert studio.cliente_detto(["mario", "rossi"], [rossi], "telefono di mario rossi") == ([rossi], False)


def test_nome_ridotto_chiede_conferma_e_il_si_risponde(chiamata, senza_modello, monkeypatch):
    from pct.clienti import Cliente, TipoCliente

    rossi = Cliente(id="C1", tipo=TipoCliente.PERSONA_FISICA, nome="Mario", cognome="Rossi")
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.helpers, "get_clienti", lambda: SimpleNamespace(tutti=lambda: [rossi], get=lambda cid: rossi))
    domanda = chiamata.dico("mi dai il telefono di Gian Mario Rossi?")
    assert domanda["text"] == "Intende Rossi Mario? Mi dica sì, oppure nome e cognome."
    assert chiamata.dico("sì")["text"].startswith("Rossi Mario.")


def test_libero_come_nome_di_persona_si_cerca():
    assert "libero" in studio.search_terms("telefono di libero rossi")


# ------------------------------------------------------------------ telefonata h2 del 25/12/2026
@pytest.mark.parametrize("frase", ["Grazie, ad dopo.", "grazie ad domani", "ok, ad presto"])
def test_congedo_sentito_con_ad_resta_un_congedo(chiamata, senza_modello, frase):
    risposta = chiamata.dico(frase)
    assert risposta["text"].startswith(("A dopo", "A domani")) and risposta.get("pause_voice") is True


@pytest.fixture
def lunedi_scade(monkeypatch):
    oggi = datetime.now(studio.db.ROME).date()
    lunedi = oggi + timedelta(days=7 - oggi.weekday())
    scadenza = SimpleNamespace(titolo="Appello (termine breve)", perentorio=True, id_fascicolo="")
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [(lunedi, scadenza)])
    return lunedi


def test_ho_tempo_lunedi_risponde_no_e_dice_il_giorno_una_volta(lunedi_scade):
    testo, _, _ = studio.resolve("e lunedì ho tempo?", {}, "")
    assert testo.startswith(f"No, lunedì {lunedi_scade.day} ha 1 scadenza.")
    assert testo.count(f"{lunedi_scade.day}") == 1, testo
    assert "Scade appello (termine breve), termine perentorio." in testo


def test_sono_impegnato_lunedi_risponde_si(lunedi_scade):
    assert studio.resolve("sono impegnato lunedì?", {}, "")[0].startswith(f"Sì, lunedì {lunedi_scade.day} ha 1 scadenza.")


def test_lunedi_libero_risponde_si(lunedi_scade, monkeypatch):
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    assert studio.resolve("lunedì sono libero?", {}, "")[0].startswith(f"Sì, lunedì {lunedi_scade.day} è libero:")


def test_avvocato_da_solo_in_apertura_si_toglie():
    assert naturale._senza_attacco("Avvocato. Lunedì 28 scade l'appello.") == "Lunedì 28 scade l'appello."
    assert naturale._senza_attacco("Avvocato, lunedì 28 scade l'appello.") == "Avvocato, lunedì 28 scade l'appello."


# ------------------------------------------------------------------ frase storpiata dal riconoscimento (h3)
def test_frase_storpiata_chiede_di_ripetere_subito_e_tiene_il_filo(chiamata, monkeypatch, lunedi_scade):
    """«Puoi ripetere, per favore?» detto sopra la voce di Lex è arrivato «Fori P3, per favore.»: andava a Lex AI e
    dopo 28 s rispondeva «la richiesta richiede una verifica aggiuntiva». Una persona dice subito che non ha capito."""
    from web.services import lex_colloquio_ponte as ponte

    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "parla", lambda *a, **k: None)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: "NON CAPITO")
    monkeypatch.setattr(ponte, "risposta_di_lex", lambda *a, **k: pytest.fail("una frase senza senso non va a Lex AI"))
    prima = chiamata.dico("e lunedì ho tempo?")
    storpiata = chiamata.dico("Fori P3, per favore.")
    assert storpiata["text"] == "Scusi, non ho capito bene. Può ripetere?"
    assert storpiata["context"] == prima["context"]               # il filo resta: «me lo ripeti?» funziona ancora
    assert chiamata.dico("me lo ripeti?")["text"] == prima["text"]


def test_capisci_distingue_non_capito_da_nessuna(monkeypatch):
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: "NON CAPITO")
    assert naturale.capisci("Fori P3, per favore.", []) == naturale.NON_CAPITA
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: "NESSUNA")
    assert naturale.capisci("come si calcola il termine per l'appello?", []) is None


@pytest.mark.parametrize("frase", ["come si calcola il termine per l'appello?", "quanti giorni ha il termine per l'appello?",
                                   "cosa prevede la legge sul termine dell'appello?"])
def test_domanda_di_diritto_sul_termine_non_e_una_scadenza_della_pratica(chiamata, senza_modello, monkeypatch, frase):
    voci = [(datetime.now(studio.db.ROME).date() + timedelta(days=3),
             SimpleNamespace(titolo="Appello (termine breve)", perentorio=True, id_fascicolo=""))]
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: voci)
    assert seguiti._seguito_scadenza(studio.norm(frase), {}) is None
    assert studio._MATERIE_LEX_AI.search(studio.norm(frase))   # la risposta è di Lex AI, con le fonti
    if frase.startswith("come"):
        assert chiamata.dico(frase)["source"] == "Lex AI"
