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
                                   "può ripetere più lentamente?", "cosa hai detto?",
                                   # Prova a voce del 26/12/2026: il riconoscimento ha scritto «ripeto» per «ripeti» e
                                   # la frase finiva a Lex AI, con la risposta dopo 60 secondi.
                                   "Me lo ripeto.", "me lo ripeto per favore"])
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
@pytest.mark.parametrize("frase", ["Grazie, ad dopo.", "grazie ad domani", "ok, ad presto", "Grazie a tutti, a dopo.", "Grazie legs, a dopo.", "Grazie di tutto, ci sentiamo domani.", "Ciao Lex, alla prossima."])
def test_congedo_sentito_con_ad_resta_un_congedo(chiamata, senza_modello, frase):
    risposta = chiamata.dico(frase)
    assert risposta["text"].startswith(("A dopo", "A domani")) and risposta.get("pause_voice") is True


@pytest.mark.parametrize("frase", ["Grazie, lei.", "Grazie, Lexa.", "Grazie mille, Alexa."])
def test_grazie_col_nome_sentito_male_resta_un_ringraziamento(chiamata, senza_modello, frase):
    """Telefonata del 27/12/2026: «Grazie Lex» detto sopra la voce, sentito «Grazie, lei.», riapriva l'agenda."""
    assert chiamata.dico(frase)["text"].startswith("È un piacere")


@pytest.mark.parametrize("frase", ["Buon pomeriggio.", "Buon pomeriggio Lex.", "Buongiorno Lex."])
def test_un_saluto_di_apertura_non_chiude_la_chiamata(chiamata, senza_modello, frase):
    risposta = chiamata.dico(frase)
    assert not risposta["text"].startswith(("A dopo", "A domani")) and not risposta.get("pause_voice")


def _detto(giorno):
    """«lunedì 28», oppure «domani» o «oggi» quando la prova gira di domenica o di lunedì."""
    return studio._giorno_parlato(giorno, datetime.now(studio.db.ROME).date())


@pytest.fixture
def lunedi_scade(monkeypatch):
    oggi = datetime.now(studio.db.ROME).date()
    lunedi = oggi + timedelta(days=-oggi.weekday() % 7)  # detto di lunedì, «lunedì» è oggi
    scadenza = SimpleNamespace(titolo="Appello (termine breve)", perentorio=True, id_fascicolo="")
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [(lunedi, scadenza)])
    return lunedi


def test_ho_tempo_lunedi_risponde_no_e_dice_il_giorno_una_volta(lunedi_scade):
    testo, _, _ = studio.resolve("e lunedì ho tempo?", {}, "")
    assert testo.startswith(f"No, {_detto(lunedi_scade)} ha 1 scadenza.")
    assert testo.count(_detto(lunedi_scade)) == 1, testo
    assert "Scade appello (termine breve), termine perentorio." in testo


def test_sono_impegnato_lunedi_risponde_si(lunedi_scade):
    assert studio.resolve("sono impegnato lunedì?", {}, "")[0].startswith(f"Sì, {_detto(lunedi_scade)} ha 1 scadenza.")


def test_lunedi_libero_risponde_si(lunedi_scade, monkeypatch):
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    assert studio.resolve("lunedì sono libero?", {}, "")[0].startswith(f"Sì, {_detto(lunedi_scade)} è libero:")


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


# ------------------------------------------------------------------ permesso dell'agenda (revisione di sicurezza)
def test_libero_senza_permesso_agenda_non_legge_l_agenda(chiamata, senza_modello, monkeypatch):
    """«Sono libero domani?» senza il permesso «agenda.leggi» non deve leggere né riassumere l'agenda."""
    from web.services import lex_colloquio_fonti as fonti
    from web.services import lex_colloquio_panoramica as panoramica

    lettura_vera = fonti.appointments
    monkeypatch.setattr(fonti, "allowed", lambda permesso: permesso != "agenda.leggi")
    with pytest.raises(PermissionError):                      # seconda difesa: la lettura stessa rifiuta
        list(lettura_vera(date.today(), date.today(), True))
    monkeypatch.setattr(panoramica.db, "allowed", lambda permesso: permesso != "agenda.leggi")
    monkeypatch.setattr(panoramica.db, "appointments",
                        lambda *_: pytest.fail("agenda letta senza il permesso «agenda.leggi»"))
    monkeypatch.setattr(studio.db, "deadlines", lambda *_: [])
    assert panoramica._agenda(studio.norm("sono libero domani?"), {}) is None
    risposta = chiamata.dico("sono libero domani?")
    # Senza l'agenda non si può dire «libero»: si dice quello che si è letto e che l'agenda non è consultabile.
    assert risposta["text"] == "Domani non ha scadenze. L’agenda non è consultabile con i permessi attuali."


@pytest.mark.parametrize(("permesso", "lettura"), [
    ("scadenziario.leggi", lambda f: list(f.deadlines(date.today(), date.today(), "", ""))),
    ("messaggi.leggi", lambda f: f.inbox()),
])
def test_letture_del_colloquio_rifiutano_senza_permesso(monkeypatch, permesso, lettura):
    """Seconda difesa: anche una via nuova che dimentica il controllo non legge dati non consentiti."""
    from web.services import lex_colloquio_fonti as fonti

    monkeypatch.setattr(fonti, "allowed", lambda p: p != permesso)
    with pytest.raises(PermissionError):
        lettura(fonti)


# ------------------------------------------------------------------ intercalare isolato (telefonate h4-h6 e prova scritta)
@pytest.mark.parametrize(("frase", "attesa"), [
    ("Allora.", "Mi dica."), ("Ehm...", "Mi dica."), ("Senti", "Certo, la ascolto."), ("Dunque", "Mi dica."),
    ("Ecco", "Mi dica."), ("Allora, vediamo...", "Mi dica."), ("Senta, Lex", "Certo, la ascolto."),
])
def test_intercalare_isolato_riceve_mi_dica_subito(chiamata, monkeypatch, lunedi_scade, frase, attesa):
    """«Allora.» detto da solo (o rimasto dall'interruzione: l'eco attenua l'inizio della frase) andava a Lex AI:
    17-60 s e un testo fuori luogo. Una persona risponde «Mi dica» e non perde il filo."""
    from web.services import lex_colloquio_ponte as ponte

    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale, "parla", lambda *a, **k: None)
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: pytest.fail("un intercalare non va al modello"))
    monkeypatch.setattr(ponte, "risposta_di_lex", lambda *a, **k: pytest.fail("un intercalare non va a Lex AI"))
    monkeypatch.setattr(naturale, "capisci", lambda *a, **k: None)
    prima = chiamata.dico("e lunedì ho tempo?")
    risposta = chiamata.dico(frase)
    assert risposta["text"] == attesa and risposta.get("voice", attesa) == attesa
    assert risposta["context"] == prima["context"]
    assert chiamata.dico("me lo ripeti?")["text"] == prima["text"]


@pytest.mark.parametrize("frase", ["Allora domani ho udienze?", "Senti, e domani?", "Sì", "Lex, che impegni ho domani?",
                                   "Ecco, mi dica le scadenze di lunedì"])
def test_frase_con_contenuto_non_e_un_intercalare(frase):
    assert not studio._solo_intercalare(frase)


@pytest.mark.parametrize("stato", [{"conferma_lex": "x"}, {"atto": {"id": "d1"}}, {"pending": "fascicoli"}])
def test_intercalare_con_conferma_o_lettura_in_corso_resta_ai_suoi_gestori(stato):
    """«mh» davanti a una scrittura da confermare deve ricevere il richiamo alla conferma esplicita."""
    assert studio._solo_intercalare("mh", stato) == ""


# ------------------------------------------------------------------ scadenze: parole vuote e copie da più ricevute PEC
@pytest.fixture
def appello_da_tre_ricevute(monkeypatch):
    """La notifica della sentenza a tre destinatari genera tre ricevute PEC e tre scadenze identiche (dati del PC dello
    studio, 25/12/2026), più un appello di un'altra pratica e un'impugnazione «della sentenza» fra sei mesi."""
    oggi = datetime.now(studio.db.ROME).date()
    lunedi = oggi + timedelta(days=7 - oggi.weekday())
    copia = dict(titolo="Appello (termine breve) — notifica ricevuta: sentenza", perentorio=True, id_fascicolo="",
                 descrizione="Cliente: ROSSI MARIO Evento: sentenza RG: 166/2026")
    voci = [(lunedi, SimpleNamespace(**copia)) for _ in range(3)]
    voci.append((lunedi + timedelta(days=7), SimpleNamespace(**dict(copia, descrizione="Cliente: VERDI ANNA RG: 12/2025"))))
    voci.append((oggi + timedelta(days=160), SimpleNamespace(titolo="Impugnazione della sentenza", perentorio=True,
                                                           id_fascicolo="", descrizione="RG: 519/2025")))
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda start, end, *_: [(d, i) for d, i in voci if start <= d <= end])
    return lunedi


@pytest.mark.parametrize("frase", ["scadenze della prossima settimana", "le scadenze della settimana prossima",
                                   "quali scadenze ci sono nella prossima settimana?"])
def test_parole_vuote_non_scelgono_una_scadenza_per_titolo(appello_da_tre_ricevute, frase):
    """«Scadenze della prossima settimana» rispondeva con l'impugnazione «della sentenza» fra sei mesi."""
    assert seguiti._seguito_scadenza(studio.norm(frase), {}) is None
    testo, _, _ = studio.resolve(frase, {}, "")
    assert "519/2025" not in testo


def test_la_stessa_scadenza_da_tre_ricevute_si_dice_una_volta(appello_da_tre_ricevute):
    testo, _, _ = seguiti._seguito_scadenza(studio.norm("quella dell'appello quando scade?"), {})
    assert testo.count("Appello (termine breve)") == 1
    # Le tre copie sono una scadenza sola: resta solo l'appello dell'altra pratica, la settimana dopo.
    assert "Con lo stesso titolo ce n’è un’altra, in un’altra pratica." in testo, testo


def test_elenco_delle_scadenze_senza_copie_e_con_la_pratica(appello_da_tre_ricevute):
    testo, _, _ = studio.resolve(f"scadenze del {appello_da_tre_ricevute:%d/%m/%Y}", {}, "")
    assert testo.count("Appello (termine breve)") == 1, testo
    assert "per Rossi Mario, RG 166/2026" in testo
    assert "notifica ricevuta" not in testo


# ------------------------------------------------------------------ periodi detti con due date
OGGI_25 = date(2026, 12, 25)


@pytest.mark.parametrize(("frase", "attesa"), [
    ("che impegni ho dal 04/01/2027 al 10/01/2027?", (date(2027, 1, 4), date(2027, 1, 10))),
    ("scadenze dal 28/12/2026 al 3/1/2027", (date(2026, 12, 28), date(2027, 1, 3))),
    ("udienze dal 4 gennaio al 10 gennaio", (date(2027, 1, 4), date(2027, 1, 10))),
    ("udienze dal 28 dicembre al 6 gennaio", (date(2026, 12, 28), date(2027, 1, 6))),
    ("scadenze fra il 4 gennaio 2027 e il 15 gennaio 2027", (date(2027, 1, 4), date(2027, 1, 15))),
    ("scadenze fino al 10 gennaio", (OGGI_25, date(2027, 1, 10))),
    ("udienze del 04/01/2027", (date(2027, 1, 4), date(2027, 1, 4))),
])
def test_periodo_con_due_date(frase, attesa):
    """«Dal 04/01/2027 al 10/01/2027» era letto come il solo 4 gennaio (prova scritta del 25/12/2026)."""
    assert studio.period(studio.norm(frase), OGGI_25, "impegni") == attesa


def test_periodo_rovesciato_chiede_di_ripetere():
    with pytest.raises(studio.Clarify):
        studio.period(studio.norm("udienze dal 10/01/2027 al 04/01/2027"), OGGI_25, "udienze")


# ------------------------------------------------------------------ nessuna offerta che non si possa mantenere
def test_impegni_con_sole_scadenze_non_offrono_un_dettaglio_inesistente(lunedi_scade):
    """«Vuole che le apra le scadenze nel dettaglio?» non aveva seguito: al «sì» Lex rispondeva «Non avevamo ancora
    scelto cosa controllare» (prova scritta del 25/12/2026)."""
    testo, _, _ = studio.resolve("che impegni ho la prossima settimana?", {}, "")
    assert "?" not in testo, testo


@pytest.mark.parametrize(("dati", "detta", "attesa"), [
    ("Domani ha 1 udienza. Domani alle 09:30, udienza RG 12/2026, Tribunale di Bari.",
     "Domani ha un'udienza alle 09:30 al Tribunale di Bari, RG 12/2026. Vuole che le prepari il riepilogo della pratica?",
     "Domani ha un'udienza alle 09:30 al Tribunale di Bari, RG 12/2026."),
    ("Domani ha 6 udienze. Domani alle 09:30, udienza RG 12/2026, Tribunale di Bari. Ce ne sono altri 5: vuole che continui?",
     "Domani ha sei udienze: la prima alle 09:30 al Tribunale di Bari, RG 12/2026. Ce ne sono altre cinque, continuo?",
     "Domani ha sei udienze: la prima alle 09:30 al Tribunale di Bari, RG 12/2026. Ce ne sono altri 5: vuole che continui?"),
])
def test_la_voce_non_aggiunge_offerte_che_non_sono_nei_dati(chiamata, monkeypatch, dati, detta, attesa):
    """Il modello imitava l'esempio («Vuole che le prepari il riepilogo della pratica?»): un'offerta che il colloquio non
    sa mantenere. Restano solo le domande dei dati, dette come nei dati."""
    monkeypatch.setattr(naturale, "attivo", lambda: True)
    monkeypatch.setattr(naturale.motori, "scegli", lambda: naturale.motori.Motore("http://ollama:11434", {}, True))
    monkeypatch.setattr(naturale.motori, "chiama", lambda *a, **k: detta)
    assert naturale.parla("che impegni ho domani?", dati, []) == attesa
    assert "riepilogo della pratica" not in naturale._PARLA


def test_domanda_a_meta_dei_dati_lascia_la_voce_com_e():
    dati = "Quale PEC le leggo? Quella del 12/12/2026 o quella del 13/12/2026."
    voce = "Quale vuole che le legga? Quella del 12 dicembre o quella del 13 dicembre."
    assert naturale._domande_dei_dati(voce, dati) == voce


def test_offerta_dei_dati_tolta_dalla_voce_si_rimette():
    dati = "Domani ha 6 udienze. Domani alle 09:30, udienza RG 12/2026. Ce ne sono altri 5: vuole che continui?"
    voce = "Domani ha sei udienze: la prima alle 09:30, RG 12/2026."
    assert naturale._domande_dei_dati(voce, dati) == voce + " Ce ne sono altri 5: vuole che continui?"


def test_ultima_domanda_dei_dati_in_tempo_lineare():
    """CodeQL py/polynomial-redos (CI del 25/12/2026): cercare l'ultima domanda con «[^.?!]*\\?» su dati che
    contengono testo dell'utente impiegava un tempo quadratico (molti spazi prima di un punto). Ora è lineare."""
    import time

    dati = "Nota: " + " " * 60000 + ". Vuole che continui?"
    voce = "Ecco la nota."
    inizio = time.perf_counter()
    assert naturale._domande_dei_dati(voce, dati) == "Ecco la nota. Vuole che continui?"
    assert time.perf_counter() - inizio < 0.5
    assert naturale._domande_dei_dati("Va bene.", "A? B?") == "Va bene. B?"


# ------------------------------------------------------------------ «vuole che continui?» → «sì»
@pytest.fixture
def otto_scadenze(monkeypatch):
    oggi = datetime.now(studio.db.ROME).date()
    voci = [(oggi + timedelta(days=2 + n), SimpleNamespace(titolo=f"Deposito memoria {n + 1}", perentorio=False,
                                                           id_fascicolo="", descrizione=f"RG: {100 + n}/2026"))
            for n in range(8)]
    monkeypatch.setattr(studio.db, "allowed", lambda *_: True)
    monkeypatch.setattr(studio.db, "appointments", lambda *_: [])
    monkeypatch.setattr(studio.db, "deadlines", lambda start, end, *_: [(d, i) for d, i in voci if start <= d <= end])
    return voci


@pytest.mark.parametrize("si", ["sì", "sì grazie", "continua", "vai avanti", "certo"])
def test_si_dopo_vuole_che_continui_prosegue_gli_impegni(chiamata, senza_modello, otto_scadenze, si):
    """«Ce ne sono altri 13: vuole che continui?» → «sì» rispondeva «Non avevamo ancora scelto cosa controllare»."""
    prima = chiamata.dico("che impegni ho nei prossimi 15 giorni?")
    assert prima["text"].endswith("Ce ne sono altri 3: vuole che continui?"), prima["text"]
    assert "deposito memoria 5" in prima["text"] and "deposito memoria 6" not in prima["text"]
    seguito = chiamata.dico(si)
    assert seguito["text"].startswith("Proseguo."), seguito["text"]
    assert all(f"deposito memoria {n}" in seguito["text"] for n in (6, 7, 8))
    assert "deposito memoria 5" not in seguito["text"] and "?" not in seguito["text"]


def test_no_dopo_vuole_che_continui_chiude_con_garbo(chiamata, senza_modello, otto_scadenze):
    chiamata.dico("che impegni ho nei prossimi 15 giorni?")
    assert chiamata.dico("no grazie")["text"] == "Va bene. Mi dica pure se le serve altro."


@pytest.mark.parametrize(("frase", "attesa"), [
    ("che impegni ho nei prossimi 15 giorni?", (OGGI_25, date(2027, 1, 9))),
    ("scadenze dei prossimi 30 giorni", (OGGI_25, date(2027, 1, 24))),
    ("udienze di questo mese", (OGGI_25, date(2026, 12, 31))),
    ("che udienze ho il mese prossimo?", (date(2027, 1, 1), date(2027, 1, 31))),
    ("che scadenze ho a gennaio?", (date(2027, 1, 1), date(2027, 1, 31))),
    ("udienze di febbraio 2027", (date(2027, 2, 1), date(2027, 2, 28))),
])
def test_periodi_detti_al_telefono(frase, attesa):
    assert studio.period(studio.norm(frase), OGGI_25, "impegni") == attesa


def test_nessuna_offerta_di_annotare_senza_seguito():
    """«Vuole che glielo annoti per verificarlo?» non aveva seguito al «sì»: la voce dice solo che il dato manca."""
    from web.services.lex_voce_naturale import lex_parlato

    detta = lex_parlato("Non ho trovato dati reali sufficienti per rispondere.", OGGI_25)
    assert detta == "Su questo nel gestionale non trovo dati registrati."


# ------------------------------------------------------------------ «Pronto?» a metà telefonata, «Un attimo», «Dica»
@pytest.mark.parametrize(("frase", "attesa"), [
    ("pronto", "Sì, la sento, Avvocato. Mi dica pure."), ("mi senti", "Sì, la sento, Avvocato. Mi dica pure."),
    ("pronto mi sente", "Sì, la sento, Avvocato. Mi dica pure."), ("ci sei", "Sì, sono qui, Avvocato. Mi dica pure."),
    ("lex", "Sì, Avvocato, mi dica."),
])
def test_a_meta_telefonata_pronto_non_risaluta(frase, attesa):
    """Dopo le prime risposte «Pronto?» o «Mi senti?» non ricevono un nuovo «Buongiorno» (telefonata del 25/12/2026)."""
    from flask import Flask, g
    from web.services import lex_segretaria as segretaria

    with Flask(__name__).test_request_context("/"):
        g.utente_corrente = SimpleNamespace(id="u1", username="avv", nome_completo="Mario Rossi", ruolo="AVVOCATO",
                                            ha_permesso=lambda p: True)
        assert segretaria.risposta_al_saluto(frase, in_corso=True) == attesa
        assert segretaria.risposta_al_saluto("buongiorno", in_corso=True).startswith(("Buongiorno", "Buon pomeriggio", "Buonasera"))


def test_a_chiamata_avviata_il_saluto_non_ripete_il_cognome():
    """Prova a voce del 25/12/2026, giro h10: all'apertura «Buonasera, Avvocato Rossi. Come posso esserle utile?», poi
    al «Buongiorno Lex» dell'avvocato di nuovo «Buonasera, Avvocato Rossi. Mi dica pure.»: al telefono una persona
    non ripete il cognome dopo pochi secondi. Il cognome resta nel primo saluto e nella risposta fuori chiamata."""
    from datetime import datetime as dt
    from zoneinfo import ZoneInfo

    from flask import Flask, g
    from web.services import lex_segretaria as segretaria

    sera = dt(2026, 12, 25, 21, 40, tzinfo=ZoneInfo("Europe/Rome"))
    with Flask(__name__).test_request_context("/"):
        g.utente_corrente = SimpleNamespace(id="u1", username="avv", nome_completo="Mario Rossi", ruolo="AVVOCATO",
                                            ha_permesso=lambda p: True)
        assert segretaria.risposta_al_saluto("buongiorno lex", sera, in_corso=True) == "Buonasera, Avvocato. Mi dica pure."
        assert segretaria.risposta_al_saluto("buonasera come va", sera, in_corso=True) == \
            "Buonasera, Avvocato. Bene, grazie. Mi dica pure."
        assert segretaria.risposta_al_saluto("buongiorno lex", sera) == "Buonasera, Avvocato Rossi. Mi dica pure."
        g.utente_corrente = SimpleNamespace(id="u2", username="seg", nome_completo="Anna Bianchi", ruolo="SEGRETERIA",
                                            ha_permesso=lambda p: True)
        assert segretaria.risposta_al_saluto("buongiorno lex", sera, in_corso=True) == "Buonasera. Mi dica pure."


@pytest.mark.parametrize(("frase", "attesa"), [
    ("un attimo", "Certo, faccia con calma."), ("aspetta un momento", "Certo, faccia con calma."),
    ("senti", "Certo, la ascolto."), ("ti spiego meglio", "Prego, la ascolto."),
])
def test_pausa_detta_come_una_persona(frase, attesa):
    from web.services.lex_filo_dialogo import _scambio_breve

    assert _scambio_breve(studio.norm(frase), {})[0] == attesa


def test_elenchi_chiedono_continua_dando_del_lei():
    import inspect

    assert "Di’ “continua”" not in inspect.getsource(studio)
    assert studio._CONTINUA == " Dica “continua” per proseguire."


@pytest.mark.parametrize("frase", ["ne parliamo dopo", "aspetta un momento per favore", "non adesso ne parliamo dopo",
                                   "lasciami spiegare", "torno subito"])
def test_pause_non_vanno_al_modello(frase):
    """«Ne parliamo dopo» detto al telefono finiva al modello, che lo leggeva come «la giornata di oggi» (25/12/2026)."""
    from web.services import lex_segretaria as segretaria

    assert studio._da_capire(frase, {}, segretaria) is False


# ------------------------------------------------------------------ si dà del lei (prova del 25/12/2026, sera)
@pytest.mark.parametrize("voce", ["La prossima settimana avete una scadenza.", "Lunedì 28 hai una scadenza.",
                                  "Nella vostra agenda lunedì 28 c'è una scadenza."])
def test_la_riformulazione_che_non_da_del_lei_si_scarta(voce):
    """«Mi ricordi cosa devo fare la settimana dopo?» → «La prossima settimana avete una scadenza»: la segretaria dà
    del lei; con «voi» o «tu» resta la frase dei dati."""
    dati = "La prossima settimana ha 1 scadenza. Lunedì 28, scade appello."
    assert not naturale._fedele(voce, dati, "Mi ricordi cosa devo fare la settimana dopo?")
    assert naturale._fedele("La prossima settimana ha una scadenza: lunedì 28 scade l'appello.", dati,
                            "Mi ricordi cosa devo fare la settimana dopo?")
