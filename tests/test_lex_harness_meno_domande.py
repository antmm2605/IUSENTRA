"""Modalità S con meno domande (26/11/2026): conferma del classificatore fuori dai gemelli, due scelte invece di tre,
querela accanto all'azione civile, «di che cosa si tratta» per le domande vaghe, scelte assurde tolte dall'ambito.

Vicini e classificatore sono finti (l'esito è scritto nel test): si prova la logica, non i modelli. Frasi scritte per
queste prove; nessuna viene dai banchi del valutatore.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from lex.harness import classificatore, decisione, querela, rispondi, vicini
from lex.harness.ambito import compatibili, esclusa_dal_testo, materie_possibili
from lex.harness.comprensione import comprendi
from lex.harness.fatti import leggi_fatti
from lex.harness.fattispecie import scegli_scelta
from lex.harness.normalizzazione import normalizza_richiesta

RACCONTO = ("Mio zio è mancato a marzo e ha lasciato solo debiti con la banca e con il fisco. Io e mia sorella non "
            "abbiamo toccato niente di suo e non vogliamo trovarci a pagare noi: come ci tuteliamo?")
CAPARRA = "Il venditore non si è presentato al rogito e avevamo dato 15.000 euro di caparra confirmatoria: che facciamo?"


@pytest.fixture
def finti(monkeypatch):
    """finti.vicini(prima, confidenza, [(candidato, quota), …]) e finti.classificatore(regola, confidenza) (None = muto)."""
    stato: dict = {"vicini": None, "classificatore": None, "chiamate": 0}

    class Finti:
        @staticmethod
        def vicini(regola, confidenza=0.9, candidati=()):
            stato["vicini"] = vicini.EsitoVicini(regola, None, confidenza, tuple(x for x, _ in candidati), 0.8,
                                                 tuple(q for _, q in candidati))

        @staticmethod
        def classificatore(regola, confidenza=0.9, muto=False):
            stato["classificatore"] = None if muto else classificatore.Esito(regola, None, confidenza)

        chiamate = property(lambda self: stato["chiamate"])

    def classifica(testo, **_k):
        stato["chiamate"] += 1
        return stato["classificatore"]

    monkeypatch.setenv("LEX_RICONOSCIMENTO", "S")
    monkeypatch.setattr(decisione, "decidi", lambda domanda: None)  # la modalità S si prova da sola
    for v in ("LEX_SICURA_GEMELLI", "LEX_SICURA_CLASSIFICATORE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("LEX_WIKI_INDICE", "")
    monkeypatch.setattr(vicini, "riconosci", lambda testo: stato["vicini"])
    monkeypatch.setattr(vicini, "conosce", lambda regola: True)  # i vicini sono finti: l'indice del PC non conta
    monkeypatch.setattr(classificatore, "classifica", classifica)
    return Finti()


def _scelta(testo: str, variante: str | None = None):
    return scegli_scelta(comprendi(testo), leggi_fatti(normalizza_richiesta(testo)), variante)


def _regole(testo: str):
    s = _scelta(testo, "R")
    return s.regola[0] if s.regola else None


# ------------------------------------------------------------------ 1. conferma del classificatore, fuori dai gemelli
def test_vicini_poco_sicuri_decide_solo_se_il_classificatore_indica_la_stessa_regola(finti):
    assert _regole(RACCONTO) is None
    finti.vicini("suc_rinuncia_eredita", 0.41, [("crisi_esdebitazione", 0.3), ("suc_petizione_eredita", 0.25)])
    finti.classificatore("suc_rinuncia_eredita", 0.8)
    s = _scelta(RACCONTO)
    # Il modello conferma ma non decide da solo (nessun segnale forte): la sua regola è la prima scelta.
    assert s.regola is None and s.precisazione[0] == "suc_rinuncia_eredita"
    # Il classificatore indica un altro strumento: Lex chiede, come prima.
    finti.classificatore("crisi_esdebitazione", 0.9)
    s = _scelta(RACCONTO)
    assert s.regola is None and s.precisazione[0] == "suc_rinuncia_eredita" and s.fonte == "vicini"
    # Stessa regola ma con confidenza sotto la soglia: non basta.
    finti.classificatore("suc_rinuncia_eredita", 0.2)
    assert _scelta(RACCONTO).regola is None


def test_classificatore_che_non_risponde_si_chiede_come_prima(finti):
    finti.vicini("suc_rinuncia_eredita", 0.41, [("crisi_esdebitazione", 0.3), ("suc_petizione_eredita", 0.25)])
    finti.classificatore(None, muto=True)
    s = _scelta(RACCONTO)
    assert s.regola is None and len(s.precisazione) == 3 and s.fonte == "vicini"


def test_classificatore_spento_dalla_variabile_non_viene_chiamato(finti, monkeypatch):
    monkeypatch.setenv("LEX_SICURA_CLASSIFICATORE", "0")
    finti.vicini("suc_rinuncia_eredita", 0.41, [("crisi_esdebitazione", 0.3)])
    finti.classificatore("suc_rinuncia_eredita", 0.95)
    assert _scelta(RACCONTO).regola is None and finti.chiamate == 0


def test_sui_gemelli_si_chiede_sempre_anche_se_il_classificatore_conferma(finti):
    # Rinuncia e beneficio d'inventario sono gemelli (effetti opposti).
    finti.vicini("suc_rinuncia_eredita", 0.45, [("suc_beneficio_inventario", 0.3)])
    finti.classificatore("suc_rinuncia_eredita", 0.99)
    s = _scelta(RACCONTO)
    assert s.regola is None and s.fonte == "vicini: gemelli"
    assert set(s.precisazione) == {"suc_rinuncia_eredita", "suc_beneficio_inventario"} and finti.chiamate == 0
    # Gemelli fra il primo vicino e la regola riconosciuta dalle regole (decreto ingiuntivo / opposizione).
    testo = "Ho ricevuto un decreto ingiuntivo di 9.000 euro per fatture che contesto: voglio fare opposizione."
    finti.vicini("decreto_ingiuntivo", 0.6, [("cons_recesso", 0.1)])
    finti.classificatore("decreto_ingiuntivo", 0.99)
    s = _scelta(testo)
    assert s.regola is None and s.fonte == "vicini: gemelli"


def test_disaccordo_fra_vicini_e_regole_decide_il_primo_vicino_solo_con_la_conferma(finti):
    assert _regole(CAPARRA) == "caparra_confirmatoria"
    finti.vicini("con_risarcimento_inadempimento", 0.7, [("cons_recesso", 0.06)])
    finti.classificatore("con_risarcimento_inadempimento", 0.85)
    s = _scelta(CAPARRA)
    assert s.regola is None and s.precisazione[0] == "con_risarcimento_inadempimento"
    # Il classificatore sta con le regole e non con il primo vicino: restano due voci contro una, si chiede fra le due.
    finti.classificatore("caparra_confirmatoria", 0.9)
    s = _scelta(CAPARRA)
    assert s.regola is None and s.fonte == "vicini: disaccordo con le regole"
    assert set(s.precisazione) == {"con_risarcimento_inadempimento", "caparra_confirmatoria"}


def test_la_conferma_non_vale_per_un_processo_che_il_testo_esclude(finti):
    testo = ("La corte d'appello ha confermato la condanna della mia cliente a restituire la caparra di 20.000 euro: "
             "vorremmo sapere se conviene insistere e con quale rimedio.")
    finti.vicini("pen_cassazione", 0.45, [("civ_cassazione", 0.3)])
    finti.classificatore("pen_cassazione", 0.95)
    s = _scelta(testo)
    assert s.regola is None and "pen_cassazione" not in s.precisazione[:1]


def test_la_conferma_non_vale_per_le_domande_di_termine(finti):
    # Una domanda di termine in cui regole e vicini sono in disaccordo: il termine sbagliato è l'errore più grave, si chiede.
    testo = "Qual è il termine per rinunciare all'eredità dello zio morto il 10/03/2026?"
    assert comprendi(testo).tipo == "termine" and _regole(testo) == "suc_rinuncia_eredita"
    finti.vicini("crisi_esdebitazione", 0.7, [("cons_recesso", 0.06)])
    finti.classificatore("crisi_esdebitazione", 0.95)
    s = _scelta(testo)
    # Dal 09/12/2026 lo strumento scritto dall'avvocato («rinunciare all'eredità») scioglie il disaccordo; il
    # classificatore resta escluso dalle domande di termine.
    assert s.regola[0] == "suc_rinuncia_eredita" and s.fonte == "vicini+nome scritto" and finti.chiamate == 0
    vago = "Qual è il termine per l'eredità dello zio morto il 10/03/2026?"
    if _regole(vago):
        assert _scelta(vago).regola is None


# ------------------------------------------------------------------ 2. due scelte invece di tre
def test_due_scelte_quando_la_terza_pesa_molto_meno(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("suc_rinuncia_eredita", 0.44, [("crisi_esdebitazione", 0.36), ("suc_petizione_eredita", 0.08)])
    s = _scelta(RACCONTO)
    assert s.regola is None and s.precisazione == ("suc_rinuncia_eredita", "crisi_esdebitazione")
    # Terza vicina alle prime due: resta.
    finti.vicini("suc_rinuncia_eredita", 0.36, [("crisi_esdebitazione", 0.3), ("suc_petizione_eredita", 0.28)])
    assert len(_scelta(RACCONTO).precisazione) == 3


def test_la_regola_delle_regole_e_la_coppia_di_gemelli_non_si_tolgono_mai(finti):
    finti.classificatore(None, muto=True)
    # Disaccordo: la regola riconosciuta dalle regole non ha voti fra i vicini, ma resta fra le due scelte.
    finti.vicini("con_risarcimento_inadempimento", 0.8, [("cons_recesso", 0.06)])
    s = _scelta(CAPARRA)
    assert set(s.precisazione) == {"con_risarcimento_inadempimento", "caparra_confirmatoria"}
    # Gemelli: il gemello con pochi voti resta; il terzo, molto meno votato del primo, si toglie.
    finti.vicini("suc_rinuncia_eredita", 0.8, [("suc_beneficio_inventario", 0.08), ("crisi_esdebitazione", 0.07)])
    s = _scelta(RACCONTO)
    assert set(s.precisazione) == {"suc_rinuncia_eredita", "suc_beneficio_inventario"}


# ------------------------------------------------------------------ 3. querela accanto all'azione civile
DIFFAMATO = "Un ex collega ha scritto su Facebook che sono un ladro e che ho rubato in azienda. Voglio chiedere i danni."


def test_diffamazione_la_risposta_civile_propone_la_querela_con_i_tre_mesi(finti):
    finti.vicini("rc_diffamazione", 0.8, [("pen_parte_civile", 0.07)])
    r = rispondi(DIFFAMATO)
    assert r is not None and r.regola == "rc_diffamazione"
    t = r.testo
    assert "Querela" in t and "tre mesi" in t and "art. 124 c.p." in t and "art. 597 c.p." in t
    assert "cp:124" in r.norme_verificate and "cp:597" in r.norme_verificate
    # La querela è nei termini, prima della prescrizione civile, e fra le cose da fare.
    assert t.index("Querela") < t.index("Prescrizione in cinque anni")
    assert "Decidere subito con il cliente se proporre querela" in t


def test_diffamazione_nella_domanda_di_precisazione_la_querela_e_fra_le_scelte(finti):
    testo = "Il vicino mi ha diffamato nella chat del condominio davanti a quaranta persone: come mi tutelo?"
    finti.classificatore(None, muto=True)
    finti.vicini("difesa_condominio", 0.3, [("lite_condominio", 0.25), ("rc_diffamazione", 0.2)])
    s = _scelta(testo)
    assert s.regola is None and "pen_querela" in s.precisazione and "rc_diffamazione" in s.precisazione
    r = rispondi(testo)
    assert r.regola == "chiarimento_strumento" and "tre mesi" in r.testo and "art. 124 c.p." in r.testo


@pytest.mark.parametrize("testo,atteso", [
    (DIFFAMATO, querela.DIFFAMAZIONE),
    ("Una recensione falsa su Google dice che nel mio ristorante serviamo cibo scaduto.", querela.DIFFAMAZIONE),
    ("Mi hanno truffato con un falso annuncio: ho pagato 800 euro e la merce non è arrivata.", querela.ALTRO_REATO),
    ("Il mio ex socio si è tenuto i soldi della cassa: appropriazione indebita?", querela.ALTRO_REATO),
    # Termine speciale (sei o dodici mesi): mai i tre mesi.
    ("La mia ex mi perseguita da mesi con telefonate e appostamenti: è stalking, chiedo i danni.", querela.TERMINE_SPECIALE),
    # Chi scrive è l'accusato: a lui non si propone di querelare.
    ("Mi hanno querelato per diffamazione per un post su Facebook: come mi difendo?", None),
    ("Il mio assistito è imputato per truffa e vuole patteggiare.", None),
    ("Condannato a otto mesi per lesioni: entro quando l'appello?", None),
    # La querela c'è già.
    ("Ho presentato querela per lesioni contro il vicino ma voglio ritirarla.", None),
    ("Il fornitore non ha consegnato la merce pagata: voglio risolvere il contratto.", None),
])
def test_quando_il_fatto_e_un_reato_a_querela(testo, atteso):
    assert querela.reato_a_querela(testo) == atteso


@pytest.mark.parametrize("testo,norma,termine", [
    ("La mia ex mi perseguita da mesi con telefonate e appostamenti, è stalking: voglio i danni.", "art. 612-bis c.p.", "sei mesi"),
    ("Il mio ex ha fatto girare in chat le mie foto intime senza consenso: voglio essere risarcita.", "art. 612-ter c.p.", "sei mesi"),
    ("La cliente ha subito una violenza sessuale da un collega e vuole chiedere i danni.", "art. 609-septies c.p.", "dodici mesi"),
])
def test_reato_con_termine_speciale_il_termine_giusto_con_la_sua_norma(testo, norma, termine):
    from lex.harness.controllo import verifica_analisi
    from lex.harness.modello import Analisi

    a = Analisi("con_risarcimento_inadempimento", "contratti")
    assert querela.accanto(a, testo)
    punto = a.termini[0]
    assert termine in punto.testo and "non quello ordinario di tre mesi" in punto.testo
    # Le parole della norma sono nel testo vigente dell'archivio: l'affermazione supera il controllo.
    esito = verifica_analisi(a)
    assert punto.verificato and punto.rif[0].chiave in esito.norme_verificate and not esito.affermazioni_tolte
    nota = querela.nota(testo)
    assert termine in nota and norma in nota and "entro tre mesi" not in nota
    assert termine in a.cosa_fare[0] and "contare i tre mesi" not in a.cosa_fare[0]


def test_regole_gia_penali_nessuna_aggiunta_sulla_querela():
    from lex.harness.modello import Analisi

    b = Analisi("pen_querela", "penale")
    assert not querela.accanto(b, DIFFAMATO) and not b.termini


# ------------------------------------------------------------------ 4. domande vaghe: di che cosa si tratta
def test_domanda_generica_con_vicini_incerti_si_chiede_la_materia_non_tre_regole(finti):
    finti.classificatore(None, 0.99)                    # «nessuna regola» per il classificatore
    finti.vicini("pen_opposizione_archiviazione", 0.37, [("mon_opposizione_di", 0.14), ("rilascio", 0.08)])
    s = _scelta("Stamattina mi hanno notificato qualcosa, che faccio?")
    assert s.regola is None and not s.precisazione and s.materie and s.fonte == "vicini: domanda vaga"
    r = rispondi("Stamattina mi hanno notificato qualcosa, che faccio?")
    assert r.regola == "chiarimento_materie" and "Di che cosa si tratta?" in r.testo and "art." not in r.testo


def test_domanda_lunga_ma_vaga_per_il_classificatore_si_chiede_la_materia(finti):
    testo = ("Buongiorno avvocato, le scrivo perché da qualche tempo ho una situazione che non mi fa dormire e vorrei capire "
             "se posso fare qualcosa oppure se devo lasciar perdere, mi dica lei come muovermi.")
    finti.vicini("str_parere", 0.3, [("con_risarcimento_inadempimento", 0.2)])
    finti.classificatore(None, 0.95)
    s = _scelta(testo)
    assert s.regola is None and s.materie and not s.precisazione
    # Senza classificatore la stessa domanda riceve le scelte dei vicini, come prima.
    finti.classificatore(None, muto=True)
    assert _scelta(testo).precisazione


def test_le_materie_possibili_partono_dalle_parole_del_testo():
    m = materie_possibili("Ho un problema con il mio datore di lavoro, cosa posso fare?")
    assert m[0].startswith("lavoro") and 2 <= len(m) <= 5
    m = materie_possibili("Mi serve un consiglio.", ["pen_querela", "sfratto_morosita"])
    assert any(x.startswith("penale") for x in m) and any(x.startswith("locazioni") for x in m)
    assert len(materie_possibili("Aiuto.")) == 5


# ------------------------------------------------------------------ 5. scelte assurde: il processo escluso dal testo
CIVILE = ("Sentenza del tribunale che respinge la nostra richiesta di danni per l'acqua filtrata dal piano di sopra, "
          "notificata il 3 novembre: entro quando possiamo fare appello?")
PENALE = "Il mio assistito è stato condannato a otto mesi di reclusione per lesioni. Entro quando va proposto l'appello?"
TRIBUTARIO = "La CGT di primo grado ha rigettato il nostro ricorso sull'intimazione di pagamento: quale impugnazione e in che tempi?"


@pytest.mark.parametrize("regola,testo,esclusa", [
    ("pen_appello", CIVILE, True), ("appello_tributario", CIVILE, True), ("appello_lavoro", CIVILE, True),
    ("civ_appello", CIVILE, False), ("cau_reclamo", CIVILE, False),
    ("civ_appello", PENALE, True), ("appello_lavoro", PENALE, True), ("appello_tributario", PENALE, True),
    ("pen_appello", PENALE, False), ("impugnazione_penale", PENALE, False),
    ("lav_appello", TRIBUTARIO, True), ("pen_cassazione", TRIBUTARIO, True), ("mon_opposizione_di", TRIBUTARIO, True),
    ("appello_tributario", TRIBUTARIO, False), ("ricorso_tributario", TRIBUTARIO, False),
    # Nel dubbio la regola resta: domanda senza parole di alcun processo.
    ("pen_appello", "Si può fare impugnazione?", False), ("civ_appello", "Si può fare impugnazione?", False),
    # Il penale con una domanda civile (parte civile, danni in euro) non esclude le regole civili.
    ("civ_appello", "L'imputato è stato condannato anche a risarcire 20.000 euro alla parte civile: appello sul capo civile?", False),
    # La querela resta una scelta per chi racconta un reato senza parole di processo.
    ("pen_querela", "Mi hanno truffato online, ho pagato 800 euro e la merce non è arrivata.", False),
])
def test_processo_escluso_dal_testo(regola, testo, esclusa):
    assert esclusa_dal_testo(regola, testo) is esclusa


def test_le_scelte_restano_almeno_due():
    assert compatibili(["civ_appello", "pen_appello", "appello_tributario"], CIVILE) == ["civ_appello", "pen_appello"]
    assert compatibili(["civ_appello", "cau_reclamo", "pen_appello"], CIVILE) == ["civ_appello", "cau_reclamo"]


def test_nella_precisazione_di_una_causa_civile_non_ci_sono_impugnazioni_penali_o_tributarie(finti):
    finti.classificatore("civ_appello", 0.95)          # sui gemelli non conta: si chiede comunque
    finti.vicini("civ_appello", 0.41, [("appello_lavoro", 0.15), ("appello_tributario", 0.08), ("pen_appello", 0.07)])
    s = _scelta(CIVILE)
    # «fare appello» con parole del processo civile (danni, sentenza notificata): decide lo strumento scritto.
    assert s.regola[0] == "civ_appello" and s.fonte == "vicini+nome scritto"
    # Senza parole del rito si chiede, e fra le scelte non ci sono impugnazioni penali o tributarie.
    s = _scelta("Sentenza del tribunale del 3 novembre: entro quando possiamo fare appello?")
    assert s.regola is None and "civ_appello" in s.precisazione
    assert not {"appello_tributario", "impugnazione_penale"} & set(s.precisazione)
    # Processo penale: mai l'appello civile o del lavoro fra le scelte.
    finti.vicini("pen_appello", 0.5, [("impugnazione_penale", 0.3), ("appello_lavoro", 0.1)])
    s = _scelta(PENALE)
    # Chi scrive difende un imputato: l'appello del lavoro esce dai candidati e resta l'appello penale.
    if s.regola is not None:
        assert s.regola[0] in {"pen_appello", "impugnazione_penale"}
    else:
        assert set(s.precisazione) <= {"pen_appello", "impugnazione_penale", "pen_cassazione", "pen_riesame"}


# ------------------------------------------------------------------ 5-bis. regole corrette per le categorie confuse
@pytest.mark.parametrize("testo,attesa", [
    # impugnazioni civili e penali
    (PENALE, {"pen_appello", "impugnazione_penale", None}),
    ("Sentenza del giudice di pace che ci condanna a pagare 3.200 euro per un sinistro: come si impugna e davanti a chi?", {"civ_appello"}),
    # comparsa di risposta, non la citazione né il monitorio
    ("Siamo stati citati in giudizio da un ex socio per la restituzione di un prestito. Devo preparare la difesa: termini.", {"comparsa_risposta"}),
    ("Convenuta in giudizio con citazione notificata il 10 ottobre per vizi della merce: vogliamo proporre domanda riconvenzionale.", {"comparsa_risposta"}),
    ("Dobbiamo citare in giudizio il costruttore per i difetti della casa: cosa deve contenere l'atto di citazione?", {"civ_citazione"}),
    ("Mi è arrivato un decreto ingiuntivo per 9.000 euro di fatture che contesto. Che cosa posso fare e entro quando?",
     {"opposizione_decreto_ingiuntivo", "mon_opposizione_di"}),
    # precetto, pignoramento e opposizioni
    ("L'atto di pignoramento è stato notificato con errori nell'indicazione dei beni e senza gli avvertimenti di legge. "
     "Posso contestarne la regolarità formale?", {"opposizione_atti_esecutivi"}),
    ("L'esecuzione è già iniziata con il pignoramento dello stipendio del mio cliente, ma il titolo è una sentenza poi "
     "riformata in appello. Come fermo tutto?", {"es_opposizione_esecuzione"}),
    ("Mi hanno pignorato la pensione: possono prendermela tutta?", {"pignoramento_terzi", "es_pignoramento_terzi"}),
    # tributario dal lato del contribuente
    ("L'avviso di accertamento contiene un errore evidente: hanno contato due volte lo stesso reddito. Posso chiedere "
     "all'ufficio di annullarlo senza fare causa?", {"trib_autotutela"}),
    ("Abbiamo fatto ricorso contro l'avviso di accertamento ma intanto la riscossione va avanti: come blocco il pagamento "
     "in attesa della sentenza?", {"sospensione_tributaria"}),
    # annullamento, appalto, privacy, riti penali, successioni
    ("Mia madre, anziana, ha firmato la vendita della casa sotto le minacce del nipote. Come si toglie di mezzo quel contratto?",
     {"con_annullamento"}),
    ("Il promittente venditore si rifiuta di venire dal notaio per il definitivo, e io ho già pagato metà del prezzo.",
     {"con_esecuzione_2932", None}),
    ("L'impresa ha rifatto il tetto del capannone a maggio, ora ci piove dentro e abbiamo scoperto il difetto da una settimana. Che cosa dobbiamo fare?",
     {"vizi_appalto"}),
    ("Il Garante ha sanzionato la società cliente con un'ordinanza da 50.000 euro per il trattamento dei dati. Come ci opponiamo?",
     {"priv_ricorso_giudice"}),
    ("Il mio assistito è imputato per furto aggravato e vuole chiudere subito con una pena concordata con il pubblico ministero.",
     {"pen_patteggiamento"}),
    ("Il cliente imputato vuole essere giudicato allo stato degli atti, con lo sconto di un terzo della pena.", {"pen_abbreviato"}),
    ("Mio padre è morto il mese scorso lasciando più debiti che beni. Non voglio pagare i suoi debiti: come faccio?",
     {"suc_rinuncia_eredita", "suc_beneficio_inventario", None}),
    ("Mio fratello occupa da solo la casa ereditata da nostra madre e non vuole né vendere né pagarmi la mia quota.", {"suc_divisione"}),
    # cose in custodia (art. 2051 c.c.): «pagarmi» non è «armi» (attività pericolose)
    ("Una lastra di ghiaccio caduta dal tetto del capannone vicino ha danneggiato la mia auto: il proprietario deve pagarmi?",
     {"rc_cose_in_custodia"}),
])
def test_regole_delle_categorie_confuse(testo, attesa):
    assert _regole(testo) in attesa


def test_lastra_di_ghiaccio_dal_tetto_la_custodia_e_fra_le_scelte(finti):
    testo = "Una lastra di ghiaccio caduta dal tetto del capannone vicino ha danneggiato la mia auto: il proprietario deve pagarmi?"
    finti.classificatore(None, muto=True)
    # I vicini veri mettono davanti la difesa del responsabile del sinistro: la custodia resta fra le scelte.
    finti.vicini("sinistro_responsabile", 0.4, [("rc_sinistro", 0.2), ("rc_attivita_pericolose", 0.1)])
    s = _scelta(testo)
    assert s.regola is None and "rc_cose_in_custodia" in s.precisazione
    # Se anche il classificatore indica il sinistro si chiede lo stesso? No: decide solo con la conferma sul primo vicino,
    # e qui il classificatore vero indica la custodia: si chiede fra le scelte.
    finti.classificatore("rc_cose_in_custodia", 0.9)
    assert "rc_cose_in_custodia" in _scelta(testo).precisazione


# ------------------------------------------------------------------ esempi aggiunti all'indice dei vicini
def _script():
    percorso = Path(__file__).resolve().parents[1] / "scripts" / "aggiungi_esempi_vicini.py"
    spec = importlib.util.spec_from_file_location("aggiungi_esempi_vicini", percorso)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_esempi_aggiunti_hanno_regole_del_catalogo_e_il_loro_lato():
    from lex.harness.significato import voci

    esempi = _script().leggi_esempi()
    lati = {v.regola: v.lato for v in voci()}
    assert len(esempi) >= 100 and all(e["lato"] == lati.get(e["regola"]) for e in esempi)
    regole = {e["regola"] for e in esempi}
    assert {"civ_appello", "pen_appello", "comparsa_risposta", "opposizione_precetto", "appello_tributario", "con_annullamento",
            "vizi_appalto", "rc_cose_in_custodia", "priv_ricorso_giudice", "pen_patteggiamento", "rc_diffamazione"} <= regole


def test_esempio_con_regola_inesistente_e_rifiutato(tmp_path):
    f = tmp_path / "esempi.jsonl"
    f.write_text('{"testo": "Una domanda abbastanza lunga da essere un esempio valido.", "regola": "non_esiste"}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        _script().leggi_esempi(f)


# ------------------------------------------------------------------ querela chiesta in modo esplicito (28/11/2026)
@pytest.mark.parametrize("testo", [
    "Voglio sporgere querela per diffamazione contro un ex collega che mi ha dato del ladro su Facebook.",
    "Posso denunciare per diffamazione chi ha scritto una recensione falsa sul mio ristorante?",
    "Mi hanno diffamato su un blog, voglio fare querela e poi chiedere anche i danni.",
    "Devo preparare una querela per diffamazione aggravata a mezzo social per la mia assistita.",
])
def test_querela_per_diffamazione_chiesta_vince_la_querela_con_i_tre_mesi(testo, finti):
    assert _regole(testo) in ("pen_querela", "termine_querela")
    finti.vicini("pen_querela", 0.6, [("rc_diffamazione", 0.2)])
    r = rispondi(testo)
    assert r is not None and r.regola in ("pen_querela", "termine_querela", "pen_diffamazione_internet") and "tre mesi" in r.testo


def test_chi_chiede_solo_i_danni_resta_alla_regola_civile_e_chi_e_querelato_non_querela():
    assert _regole(DIFFAMATO) == "rc_diffamazione"
    assert _regole("Mi hanno querelato per diffamazione per un post su Facebook: come mi difendo?") != "pen_querela"


def test_se_resta_la_regola_civile_il_termine_della_querela_va_in_testa():
    from lex.harness.modello import Analisi, Punto

    testo = "Mi hanno diffamato su un blog: voglio querelare l'autore e chiedere i danni."
    a = Analisi("rc_diffamazione", "responsabilità civile")
    a.conclusione = [Punto("Il fatto illecito obbliga al risarcimento.")]
    a.termini = [Punto("Prescrizione in cinque anni.")]
    assert querela.accanto(a, testo)
    assert a.conclusione[0].testo.startswith("Querela") and "tre mesi" in a.conclusione[0].testo
    assert len(a.termini) == 1                         # non ripetuta nei termini
    # Senza la richiesta esplicita resta nei termini, prima della prescrizione.
    b = Analisi("rc_diffamazione", "responsabilità civile")
    b.termini = [Punto("Prescrizione in cinque anni.")]
    assert querela.accanto(b, DIFFAMATO) and b.termini[0].testo.startswith("Querela") and not b.conclusione


# ------------------------------------------------------------------ domande brevi che nominano un istituto
def test_domanda_breve_che_nomina_un_istituto_ha_almeno_le_scelte(finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])     # gli esempi vicini sono domande vaghe
    for testo, attesa in (("Appello civile, termini?", "civ_appello"), ("Appello civile.", "civ_appello"),
                          ("Opposizione al precetto.", "opposizione_precetto"),
                          ("Decreto ingiuntivo su fatture.", "decreto_ingiuntivo")):
        s = _scelta(testo)
        assert s.regola is None and attesa in s.precisazione and not s.materie, testo
        assert s.fonte == "vicini: istituto nominato" and 2 <= len(s.precisazione) <= 3
    # L'appello civile nominato non porta con sé l'appello penale.
    assert "pen_appello" not in _scelta("Appello civile, termini?").precisazione
    r = rispondi("Appello civile.")
    assert r is not None and r.regola == "chiarimento_strumento" and "appello civile" in r.testo.lower()


def test_istituto_nominato_per_impostazione_non_decide_propone_le_scelte(finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    for testo, attesa in (("Usucapione di un terreno.", "dr_usucapione"), ("Messa alla prova.", "pen_messa_alla_prova"),
                          ("Ex commerciante, liquidazione controllata dei beni.", "crisi_liquidazione_controllata")):
        s = _scelta(testo)
        assert s.regola is None and attesa in s.precisazione, testo


def test_istituto_nominato_con_decide_brevi_acceso_decide_solo_col_nome_proprio(finti, monkeypatch):
    from lex.harness import riconoscimento

    monkeypatch.setattr(riconoscimento, "DECIDE_BREVI", True)
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    for testo, attesa in (("Usucapione di un terreno.", "dr_usucapione"), ("Messa alla prova.", "pen_messa_alla_prova")):
        s = _scelta(testo)
        assert s.regola is not None and s.regola[0] == attesa and s.fonte == "nome dell'istituto+regole", testo


@pytest.mark.parametrize("testo", ["Mi serve una mano.", "Ho un problema con un contratto, mi può aiutare?",
                                   "Stamattina mi hanno notificato qualcosa, che faccio?", "Devo oppormi, mi aiuta?", "Si può fare impugnazione?"])
def test_domanda_davvero_vaga_resta_di_che_cosa_si_tratta(testo, finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    s = _scelta(testo)
    assert s.regola is None and not s.precisazione and s.materie


# ------------------------------------------------------------------ tributario dal lato del contribuente
AVVISO = "L'ufficio ha rifiutato l'autotutela sull'avviso di accertamento IMU: posso impugnare il rifiuto?"


@pytest.mark.parametrize("regola,testo,esclusa", [
    ("priv_ricorso_giudice", AVVISO, True), ("ricorso_tar", AVVISO, True), ("civ_appello", AVVISO, True),
    ("con_annullamento", AVVISO, True), ("silenzio", AVVISO, True),
    ("trib_autotutela", AVVISO, False), ("ricorso_tributario", AVVISO, False), ("sospensione_tributaria", AVVISO, False),
    # Restano le regole non tributarie di cui il testo ha una parola propria.
    ("es_opposizione_esecuzione", "Cartella di pagamento e poi pignoramento del conto dall'agente della riscossione.", False),
    ("suc_rinuncia_eredita", "Avviso di accertamento intestato a mio padre defunto: rinuncio all'eredità?", False),
    ("ricorso_tar", "Avviso di accertamento TARI e regolamento comunale impugnato al TAR.", False),
])
def test_tributario_evidente_restano_solo_i_rimedi_tributari(regola, testo, esclusa):
    assert esclusa_dal_testo(regola, testo) is esclusa


def test_appello_tributario_la_seconda_scelta_e_il_ricorso_tributario_non_l_appello_civile(finti):
    testo = "Abbiamo perso davanti alla corte di giustizia tributaria di primo grado sull'avviso IRES: come si fa l'appello?"
    finti.classificatore("appello_tributario", 0.95)
    finti.vicini("appello_tributario", 0.89, [("civ_appello", 0.08)])
    s = _scelta(testo)
    # Grado e rito scritti («appello» dopo la corte di giustizia tributaria di primo grado): decide il nome scritto.
    assert s.regola[0] == "appello_tributario" and s.fonte == "vicini+nome scritto"
    vago = "Abbiamo perso sull'avviso IRES: che cosa possiamo fare e in che tempi?"
    finti.vicini("appello_tributario", 0.89, [("ricorso_tributario", 0.08)])
    assert _scelta(vago).regola is None or _scelta(vago).regola[0] != "appello_tributario"


# ------------------------------------------------------------------ querela chiesta raccontando il fatto (28/11)
@pytest.mark.parametrize("testo", [
    "Nel gruppo del calcetto un compagno ha scritto a tutti che rubo i soldi della cassa comune: voglio che sia punito.",
    "Il mio ex datore di lavoro va dicendo ai fornitori che sono un truffatore. Voglio farlo condannare.",
    "Una cliente ha pubblicato su Facebook che il mio studio ruba i dati dei pazienti: voglio che risponda penalmente.",
    "Mio cugino mi ha preso a pugni al matrimonio, ho il certificato medico: voglio che finisca sotto processo.",
])
def test_querela_raccontata_senza_nominarla_decide_la_querela(testo, finti):
    finti.classificatore("rc_diffamazione", 0.9)
    finti.vicini("rc_diffamazione", 0.9, [("pen_querela", 0.05)])
    s = _scelta(testo)
    assert s.regola is not None and s.regola[0] == "pen_querela" and s.fonte == "querela dal racconto", testo


@pytest.mark.parametrize("testo", [
    # Solo i danni: resta la regola civile.
    "Un sito ha scritto che il mio albergo ha le cimici, è falso: voglio solo il risarcimento dei danni, niente penale.",
    # Chi scrive è l'accusato: mai la querela.
    "Mi hanno denunciato per diffamazione per un post su un ristorante: rischio di essere condannato?",
    # Condanna a pagare: è civile.
    "Il vicino ha scritto a tutti nel gruppo che sono un ladro: voglio farlo condannare a risarcirmi.",
])
def test_querela_non_decisa_per_chi_chiede_i_danni_o_e_accusato(testo):
    assert not querela.da_proporre(testo)


def test_perseguito_penalmente_non_e_stalking():
    assert querela.reato_a_querela("Una vicina scrive sui social che sono un ladro: voglio che sia perseguita penalmente.") \
        == querela.DIFFAMAZIONE
    assert querela.reato_a_querela("Il mio ex mi perseguita da mesi sotto casa e al lavoro.") == querela.TERMINE_SPECIALE


def test_querela_per_atti_persecutori_ha_sei_mesi_non_tre():
    r = rispondi("Il mio ex compagno mi perseguita da mesi con messaggi e appostamenti: voglio querelarlo, entro quando?")
    assert r is not None and "sei mesi" in r.testo
    assert "querela entro" not in r.testo.lower() or "sei mesi" in r.testo


# ------------------------------------------------------------------ appunti telegrafici con gli articoli (28/11)
from lex.harness import articoli  # noqa: E402


@pytest.mark.parametrize("testo,attesa", [
    ("Sentenza di primo grado del tribunale civile, art. 342 c.p.c., motivi specifici, 30 gg dalla notifica.", "civ_appello"),
    ("Urgenza, art. 700 cpc: banca blocca il conto senza motivo, stipendi non pagati.", "cau_700"),
    ("Sovraindebitato, artt. 268-277 CCII, nessuna impresa, beni da liquidare.", "crisi_liquidazione_controllata"),
    ("Ordinanza cautelare di rigetto, art. 669-terdecies c.p.c., quindici giorni.", "cau_reclamo"),
    ("Contribuente, istanza ex art. 47 d.lgs. 546/1992 in pendenza del ricorso.", "sospensione_tributaria"),
    ("Errore materiale nell'avviso, art. 10-quater l. 212/2000.", "trib_autotutela"),
])
def test_articoli_citati_indicano_il_rimedio(testo, attesa):
    assert attesa in articoli.regole_citate(testo)


@pytest.mark.parametrize("testo", [
    "Pagati 700 euro di acconto all'idraulico, lavoro mai fatto.",
    "Sentenza n. 342/2025 del tribunale di Bari.",
    "Il 268 di via Roma è il civico del condominio.",
])
def test_numeri_che_non_sono_articoli_non_contano(testo):
    assert articoli.regole_citate(testo) == []


def test_reclamo_prevale_sul_700_che_impugna():
    assert [r for r, _ in articoli.rimedi_citati("Rigettato il ricorso ex 700 cpc, reclamo art. 669-terdecies cpc.")] \
        == ["cau_reclamo"]


def test_appunto_con_articolo_e_domanda_vaga_ha_l_articolo_in_testa(finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    s = _scelta("Corte d'appello, sentenza notificata il 3/11, art. 360 n. 3 c.p.c., 60 gg.")
    assert s.fonte == "articoli citati" and not s.materie
    assert (s.regola is not None and s.regola[0] == "civ_cassazione") or s.precisazione[0] == "civ_cassazione"


def test_atto_di_partenza_citato_con_un_atto_ricevuto_non_decide(finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    s = _scelta("Notificato decreto ex art. 633 c.p.c. per fatture contestate.")
    assert s.regola is None or s.regola[0] != "mon_ricorso_credito"


def test_articolo_diverso_dalla_regola_decisa_fa_chiedere(finti):
    finti.classificatore("civ_appello", 0.95)
    finti.vicini("civ_appello", 0.95, [])
    s = _scelta("Sentenza della corte d'appello di Napoli, art. 360 c.p.c., violazione di legge.")
    assert s.regola is None or s.regola[0] == "civ_cassazione"
    if s.regola is None:
        assert "civ_cassazione" in s.precisazione


# ------------------------------------------------------------------ tributario telegrafico (28/11)
@pytest.mark.parametrize("testo", [
    "AdE, avviso IRPEF 2022, sospensione ex art. 47 in CGT1.",
    "Autotutela obbligatoria, doppia imposizione, atto impositivo del 2023.",
    "Reclamo-mediazione su atto notificato nel 2023.",
    "Accertamento IVA 2021, 60 gg per il ricorso.",
])
def test_tributario_telegrafico_esclude_i_rimedi_non_tributari(testo):
    for regola in ("civ_appello", "ricorso_tar", "amm_sospensiva", "priv_ricorso_giudice", "con_annullamento"):
        assert esclusa_dal_testo(regola, testo), (regola, testo)
    assert not esclusa_dal_testo("sospensione_tributaria", testo) or "sospensione" not in testo.lower()


@pytest.mark.parametrize("regola,testo", [
    ("amm_sospensiva", "Esclusione dalla gara del Comune, sospensiva al TAR, art. 55 c.p.a."),
    ("civ_appello", "Appello civile, sospensione dell'esecutività ex art. 283 c.p.c."),
    ("ricorso_tar", "Annullamento d'ufficio del permesso di costruire, art. 21-nonies l. 241/1990: ricorso al TAR."),
])
def test_sospensione_e_autotutela_fuori_dal_tributario_restano(regola, testo):
    assert not esclusa_dal_testo(regola, testo)


# ------------------------------------------------------------------ spegnimento delle decisioni sulle domande brevi
def test_decide_brevi_spento_per_impostazione(monkeypatch):
    import importlib

    from lex.harness import riconoscimento

    monkeypatch.delenv("LEX_S_DECIDE_BREVI", raising=False)
    assert importlib.reload(riconoscimento).DECIDE_BREVI is False
    monkeypatch.setenv("LEX_S_DECIDE_BREVI", "1")
    assert importlib.reload(riconoscimento).DECIDE_BREVI is True
    monkeypatch.delenv("LEX_S_DECIDE_BREVI")
    importlib.reload(riconoscimento)


def test_decide_brevi_spento_propone_le_scelte(finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    s = _scelta("Messa alla prova.")
    assert s.regola is None and "pen_messa_alla_prova" in s.precisazione


def test_articolo_negato_o_nei_fatti_non_conta():
    assert articoli.regole_citate("Il cliente non vuole l'esecuzione in forma specifica ex 2932 c.c.: vuole il doppio.") == []
    assert articoli.regole_citate("Richiesta dell'avvocato: che azione proponiamo? Fatti del fascicolo: diffida ex art. 1454 "
                                  "c.c. inviata il 3/3, ricorso ex art. 700 c.p.c. già rigettato.") == []


# ------------------------------------------------------------------ 28/11 sera: negazione, nomi generici, lato
from lex.harness.riconoscimento import lato_scritto, nome_proprio  # noqa: E402


@pytest.mark.parametrize("testo", [
    "Un ex collega mi ha diffamato su Facebook: non voglio denunciarlo, voglio solo essere risarcito.",
    "Recensione falsa e offensiva sul mio negozio: niente denuncia, chiedo i danni.",
    "Mi ha dato del ladro nel gruppo del condominio: voglio i danni, non la querela.",
    "Post denigratorio sulla mia ditta: querela no, solo il risarcimento.",
    "Articolo diffamatorio contro di me: lasciamo stare il penale, voglio che mi paghi i danni.",
])
def test_chi_non_vuole_la_denuncia_ha_il_rimedio_civile_non_la_querela(testo, finti):
    finti.classificatore("pen_querela", 0.95)
    finti.vicini("pen_querela", 0.95, [])
    s = _scelta(testo)
    assert querela.solo_civile(testo) and not querela.da_proporre(testo)
    assert s.regola is not None and s.regola[0] == "rc_diffamazione", (testo, s)
    assert "pen_querela" not in s.precisazione


def test_rimedio_civile_con_la_nota_del_termine_della_querela():
    from lex.harness.modello import Analisi

    testo = "Mi ha diffamato su Instagram: non voglio denunciarlo, voglio solo i danni."
    a = Analisi("rc_diffamazione", "responsabilità civile")
    assert querela.accanto(a, testo)
    assert any("tre mesi" in p.testo for p in a.termini) and not any("querela" in p.testo.lower() for p in a.conclusione)


@pytest.mark.parametrize("testo", [
    # Dubbio, non rifiuto: resta la querela chiesta con la punizione.
    "Mi ha dato del ladro nel gruppo, non so se denunciare: voglio che sia punito.",
    # «Non ho ancora fatto denuncia» è un fatto, non un rifiuto.
    "Non ho ancora fatto denuncia: il vicino ha scritto a tutti che sono un truffatore, voglio che sia punito.",
    # «Impunito» non è una negazione del penale.
    "Ha scritto su Facebook che sono un ladro: non voglio che resti impunito.",
])
def test_casi_vicini_alla_negazione_restano_querela(testo):
    assert not querela.solo_civile(testo)


@pytest.mark.parametrize("testo", ["Recupero del credito.", "Recupero crediti, come si fa?", "Una causa di lavoro.",
                                   "Risarcimento danni.", "Consulenza su un contratto."])
def test_nome_generico_di_attivita_resta_domanda_vaga(testo, finti):
    finti.classificatore(None, muto=True)
    finti.vicini(None, 0.7, [("str_parere", 0.1)])
    s = _scelta(testo)
    assert s.regola is None and s.fonte != "vicini: istituto nominato" and s.fonte != "nome dell'istituto+regole", testo


@pytest.mark.parametrize("regola,testo,atteso", [
    ("opposizione_precetto", "Opposizione al precetto.", True), ("decreto_ingiuntivo", "Decreto ingiuntivo su fatture.", True),
    ("civ_appello", "Appello civile, termini?", True), ("pen_messa_alla_prova", "Messa alla prova.", True),
    ("mon_ricorso_credito", "Recupero del credito.", False), ("decreto_ingiuntivo", "Recupero del credito.", False),
    ("lav_crediti", "Una causa di lavoro.", False),
])
def test_nome_proprio_dell_istituto(regola, testo, atteso):
    assert nome_proprio(regola, testo) is atteso


@pytest.mark.parametrize("regola,testo,atteso", [
    ("decreto_ingiuntivo", "Decreto ingiuntivo su fatture.", False), ("sfratto_morosita", "Convalida di sfratto per morosità, come funziona?", False),
    ("termini_precetto", "Precetto, termini?", False),
    ("opposizione_precetto", "Opposizione al precetto.", True), ("decreto_ingiuntivo", "Ricorso per decreto ingiuntivo su fatture.", True),
    ("decreto_ingiuntivo", "Ho ricevuto un decreto ingiuntivo.", True), ("pen_messa_alla_prova", "Messa alla prova.", True),
])
def test_lato_scritto_nel_testo_o_nel_nome(regola, testo, atteso):
    assert lato_scritto(regola, testo) is atteso


@pytest.mark.parametrize("testo,lati", [
    ("Decreto ingiuntivo su fatture.", {"decreto_ingiuntivo", "opposizione_decreto_ingiuntivo"}),
    ("Convalida di sfratto per morosità, come funziona?", {"sfratto_morosita", "sanatoria_morosita"}),
])
def test_istituto_nominato_senza_lato_propone_entrambi_i_lati(testo, lati, finti, monkeypatch):
    from lex.harness import riconoscimento

    for acceso in (False, True):
        monkeypatch.setattr(riconoscimento, "DECIDE_BREVI", acceso)
        finti.classificatore(None, muto=True)
        finti.vicini(None, 0.7, [("str_parere", 0.1)])
        s = _scelta(testo)
        assert s.regola is None and lati <= set(s.precisazione), (testo, acceso, s)


def test_decisione_breve_senza_lato_diventa_domanda_con_i_due_lati(finti):
    finti.classificatore("sfratto_morosita", 0.95)
    finti.vicini("sfratto_morosita", 0.95, [])
    s = _scelta("Sfratto per morosità, che si fa?")
    assert s.regola is None and {"sfratto_morosita", "sanatoria_morosita"} <= set(s.precisazione)
    # Con il lato scritto resta la decisione.
    s = _scelta("Sono il locatore: sfratto per morosità, che si fa?")
    assert s.regola is not None and s.regola[0] == "sfratto_morosita"


def test_scelte_su_un_nome_senza_lato_comprendono_l_altro_lato(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("pignoramento_terzi", 0.6, [("es_pignoramento_mobiliare", 0.3)])
    s = _scelta("Pignoramento presso terzi, come funziona?")
    assert s.regola is None and "pignoramento_terzi" in s.precisazione
    assert any(x in s.precisazione for x in ("es_opposizione_esecuzione", "opposizione_atti_esecutivi",
                                             "es_opposizione_terzo", "es_conversione_pignoramento"))


def test_solo_danni_toglie_ogni_rimedio_penale_dalle_scelte(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("rc_diffamazione", 0.5, [("pen_parte_civile", 0.4)])
    s = _scelta("Su un blog mi hanno dato del truffatore: senza denunciare nessuno, quanto posso chiedere di danni?")
    assert s.regola is not None and s.regola[0] == "rc_diffamazione"


# ------------------------------------------------------------------ la negazione toglie solo la querela (29/11)
# Struttura: la negazione esclude dal riconoscimento solo le regole della querela e della denuncia e la scelta si
# rifà con le stesse voci; nessun elenco di formule degli altri strumenti penali.
REMISSIONE = ("Ho querelato il vicino per diffamazione, ora abbiamo fatto pace: non voglio più la querela, vorrei "
              "chiudere la faccenda.")
ARCHIVIAZIONE = ("Il PM vuole chiudere il fascicolo sulle minacce che ho subito: niente nuova denuncia, ma non deve "
                 "finire nel nulla.")
SOLO_DANNI = "Un ex collega mi ha diffamato su un forum: non voglio denunciarlo, solo i danni."
IMPUTATO = ("Sono accusato di un furto in un negozio, incensurato: non voglio denunce né processo, preferisco fare "
            "lavori utili e chiudere.")


@pytest.mark.parametrize("testo,attesa", [(REMISSIONE, "pen_remissione_querela"),
                                          (ARCHIVIAZIONE, "pen_opposizione_archiviazione")])
def test_tolta_la_querela_decide_l_altro_strumento_penale(testo, attesa, finti):
    finti.classificatore(attesa, 0.95)
    finti.vicini("pen_querela", 0.6, [(attesa, 0.3), ("rc_diffamazione", 0.05)])
    s = _scelta(testo)
    assert (s.regola is not None and s.regola[0] == attesa) or (s.precisazione and s.precisazione[0] == attesa), s
    assert not s.chiedi_fatti and "pen_querela" not in s.precisazione


@pytest.mark.parametrize("testo,attesa", [(REMISSIONE, "pen_remissione_querela"),
                                          (ARCHIVIAZIONE, "pen_opposizione_archiviazione")])
def test_tolta_la_querela_l_altro_strumento_resta_fra_le_scelte(testo, attesa, finti):
    finti.classificatore(None, muto=True)
    finti.vicini(attesa, 0.4, [("pen_querela", 0.35), ("pen_parte_civile", 0.2)])
    s = _scelta(testo)
    assert (s.regola is not None and s.regola[0] == attesa) or attesa in s.precisazione, s
    assert "pen_querela" not in s.precisazione and not (s.chiedi_fatti and not s.precisazione)


def test_solo_danni_resta_civile_anche_con_strumenti_penali_vicini(finti):
    finti.classificatore("pen_querela", 0.95)
    finti.vicini("pen_querela", 0.6, [("rc_diffamazione", 0.3)])
    s = _scelta(SOLO_DANNI)
    assert s.regola is not None and s.regola[0] == "rc_diffamazione"


def test_imputato_la_negazione_non_scatta(finti):
    from lex.harness import querela as q

    assert q.solo_civile(normalizza_richiesta(IMPUTATO)) and not q.persona_offesa(IMPUTATO)
    finti.classificatore("pen_messa_alla_prova", 0.95)
    finti.vicini("pen_messa_alla_prova", 0.9, [("pen_querela", 0.05)])
    s = _scelta(IMPUTATO)
    # Senza il nome dello strumento non si decide (segnale forte), ma la messa alla prova è la prima scelta e la
    # querela non compare: il lato è quello dell'imputato.
    scelte = list(s.precisazione) + ([s.regola[0]] if s.regola else [])
    assert scelte[0] == "pen_messa_alla_prova" and "pen_querela" not in scelte


def test_imputato_con_vicini_sulla_querela_non_va_in_chiedo_i_fatti(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("pen_messa_alla_prova", 0.5, [("pen_querela", 0.3), ("pen_patteggiamento", 0.15)])
    s = _scelta(IMPUTATO)
    assert (s.regola is not None and s.regola[0] == "pen_messa_alla_prova") or "pen_messa_alla_prova" in s.precisazione


@pytest.mark.parametrize("testo,offesa", [
    (SOLO_DANNI, True), (REMISSIONE, True), (ARCHIVIAZIONE, True),
    (IMPUTATO, False), ("Mi hanno denunciato per lesioni: non voglio un processo, come mi difendo?", False),
])
def test_persona_offesa_o_accusato(testo, offesa):
    assert querela.persona_offesa(testo) is offesa


@pytest.mark.parametrize("testo", [
    "Il mio assistito è stato diffamato su un blog: non vuole querelare, chiede solo i danni.",
    "Voglio che sia processato, ma niente denuncia nuova: quella fatta basta.",
])
def test_persona_offesa_anche_quando_l_avvocato_scrive_o_si_parla_di_processo(testo):
    assert querela.persona_offesa(testo)


# ------------------------------------------------------------------ riti e difese dell'imputato (29/11)
from lex.harness.ambito import parla_l_accusato  # noqa: E402

TACCHEGGIO = ("All'uscita del negozio di scarpe la sicurezza mi ha fermato con un paio di calzini non pagati, mai avuto "
              "problemi con la giustizia: rischio il processo?")
LITE = "Il mio vicino mi ha denunciato dopo una discussione sul cancello: dice che l'ho minacciato. Come mi difendo?"


def test_chi_e_accusato_non_riceve_strumenti_civili_o_della_vittima(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("cons_pratiche_scorrette", 0.5, [("pen_messa_alla_prova", 0.2), ("cons_garanzia", 0.1)])
    s = _scelta(TACCHEGGIO)
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "pen_messa_alla_prova" in scelte and not {"cons_pratiche_scorrette", "cons_garanzia"} & scelte, s


def test_lite_da_denunciato_non_e_un_ordine_di_protezione(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("fam_ordini_protezione", 0.6, [("pen_querela", 0.2), ("pen_difesa_querelato", 0.1)])
    s = _scelta(LITE)
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "pen_difesa_querelato" in scelte and not {"fam_ordini_protezione", "pen_querela"} & scelte, s
    assert not s.chiedi_fatti or s.precisazione


def test_accusato_senza_candidati_penali_riceve_comunque_le_scelte_della_difesa(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("cons_pratiche_scorrette", 0.9, [("cons_garanzia", 0.05)])
    s = _scelta(TACCHEGGIO)
    assert s.regola is None and s.precisazione and all(x.startswith("pen_") for x in s.precisazione), s


def test_la_vittima_non_riceve_gli_strumenti_della_difesa(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("pen_messa_alla_prova", 0.5, [("pen_parte_civile", 0.3), ("pen_riesame", 0.1), ("pen_querela", 0.08)])
    s = _scelta("Uscendo dalla posta mi hanno scippato la borsa, il ragazzo è già sotto processo: posso riavere i soldi?")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "pen_parte_civile" in scelte and not {"pen_messa_alla_prova", "pen_riesame"} & scelte, s


@pytest.mark.parametrize("testo,accusato", [
    (TACCHEGGIO, True),        # «mi ha fermato», «rischio il processo»
    (LITE, True),
    ("La persona che mi aveva querelato ora vuole ritirare tutto se le chiedo scusa.", True),
    ("Sono sottoposto a indagini per un incidente in cantiere.", True),
    ("Mi hanno notificato una condanna senza udienza per guida in stato di ebbrezza.", True),
    ("Il fornitore non ha consegnato e la produzione si è fermata: quali danni chiediamo?", False),
    ("Come difendermi dal decreto ingiuntivo per fatture che contesto?", False),
    ("Ho querelato il vicino per diffamazione e ora voglio ritirare la querela.", False),
])
def test_chi_scrive_e_accusato(testo, accusato):
    assert parla_l_accusato(testo) is accusato


@pytest.mark.parametrize("testo,attesa", [
    ("Contravvenzione punita con la sola ammenda per rifiuti abbandonati: posso fare oblazione?", "pen_oblazione"),
    ("Imputato per un fatto di particolare tenuità ex art. 131-bis c.p.: si può chiedere l'archiviazione?", "pen_tenuita"),
    ("Querela per danneggiamento: il mio cliente vuole estinguere il reato con condotte riparatorie, art. 162-ter.",
     "pen_condotte_riparatorie"),
    ("Mi è stato notificato un decreto penale di condanna: come faccio opposizione?", "pen_opposizione_decreto_penale"),
    ("Mi hanno querelato per diffamazione dopo una recensione: come mi difendo?", "pen_difesa_querelato"),
])
def test_regole_dei_riti_della_difesa(testo, attesa):
    assert _regole(testo) == attesa


def test_le_nuove_regole_della_difesa_citano_solo_norme_lette():
    from lex.harness.controllo import verifica_analisi
    from lex.harness.riconoscimento import _per_nome

    for regola in ("pen_oblazione", "pen_tenuita", "pen_condotte_riparatorie", "pen_difesa_querelato",
                   "pen_opposizione_decreto_penale"):
        a = _per_nome()[regola][2](comprendi(LITE), leggi_fatti(LITE))
        e = verifica_analisi(a)
        assert not e.affermazioni_tolte and not e.citazioni_non_verificate, regola


def test_condotte_riparatorie_escludono_gli_atti_persecutori():
    from lex.harness.riconoscimento import _per_nome

    a = _per_nome()["pen_condotte_riparatorie"][2](comprendi(LITE), leggi_fatti(LITE))
    assert any("atti persecutori" in p.testo for p in a.conclusione)


def test_decreto_penale_quindici_giorni():
    r = rispondi("Mi è stato notificato un decreto penale di condanna per guida in stato di ebbrezza: come faccio opposizione?")
    assert r is not None and "quindici giorni" in r.testo and "461" in r.testo


@pytest.mark.parametrize("testo,accusato", [
    ("Un giornale online ha pubblicato che il mio cliente è indagato per usura, notizia falsa: vogliamo i danni.", False),
    ("Il mio ex va dicendo in giro che sono stato arrestato per droga: voglio che paghi.", False),
    ("Una signora sostiene che l'ho offesa in ascensore e ha fatto querela contro di me: da dove comincio?", True),
])
def test_frase_riferita_sul_conto_di_chi_scrive_non_e_un_accusa(testo, accusato):
    assert parla_l_accusato(testo) is accusato


def test_atto_ricevuto_con_scritto_che_sono_indagato_resta_un_accusa():
    assert parla_l_accusato("I carabinieri mi hanno dato un foglio con scritto che sono sottoposto a indagini per minacce.")


@pytest.mark.parametrize("testo,accusato", [
    ("La società convenuta è stata condannata dal tribunale civile a pagare 80.000 euro: vogliamo appellare.", False),
    ("Mio fratello è stato condannato a otto mesi per furto: si può fare appello?", True),
])
def test_condanna_a_pagare_non_e_penale(testo, accusato):
    assert parla_l_accusato(testo) is accusato


# ------------------------------------------------------------------ lato: la vittima che nomina l'imputato (29/11)
from lex.harness.ambito import si_presenta_vittima  # noqa: E402

DANNEGGIATO = ("Il ciclista che mi ha buttato giù dal motorino ora è imputato: voglio entrare nel suo processo e farmi "
               "rimborsare le spese mediche.")


@pytest.mark.parametrize("testo,vittima", [
    (DANNEGGIATO, True),
    ("Sono la danneggiata e voglio costituirmi parte civile contro l'imputato per il furto in negozio.", True),
    ("L'indagato per la truffa sul mio conto mi offre i soldi se ritiro la querela.", True),
    ("Ho presentato denuncia contro il mio ex socio, ora è indagato: che succede adesso?", True),
    ("Il mio cliente è imputato per lesioni e la parte civile chiede 20.000 euro.", False),
    ("Mi hanno querelato e la persona offesa vuole i danni: come mi difendo?", False),
    ("L'imputato mi ha citato come testimone nel suo processo: devo andare?", False),
])
def test_chi_si_presenta_come_vittima(testo, vittima):
    assert si_presenta_vittima(testo) is vittima


def test_la_parte_civile_che_nomina_l_imputato_non_riceve_la_difesa(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("pen_condotte_riparatorie", 0.4, [("pen_parte_civile", 0.3), ("pen_messa_alla_prova", 0.2)])
    s = _scelta(DANNEGGIATO)
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "pen_parte_civile" in scelte and not {"pen_condotte_riparatorie", "pen_messa_alla_prova"} & scelte, s


def test_fra_le_scelte_della_persona_offesa_non_c_e_la_difesa(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("pen_opposizione_archiviazione", 0.4, [("pen_difesa_querelato", 0.35), ("pen_tenuita", 0.1)])
    s = _scelta("Avviso di richiesta di archiviazione: che si fa?")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "pen_opposizione_archiviazione" in scelte and not {"pen_difesa_querelato", "pen_tenuita"} & scelte, s


@pytest.mark.parametrize("testo,attesa", [("Revocazione per errore di fatto: i termini?", "civ_revocazione"),
                                          ("Opposizione di terzo contro una sentenza civile.", "civ_opposizione_terzo")])
def test_impugnazione_civile_nominata_non_riceve_solo_scelte_penali(testo, attesa, finti):
    finti.classificatore("impugnazione_penale", 0.9)
    finti.vicini("impugnazione_penale", 0.5, [(attesa, 0.3), ("pen_appello", 0.1)])
    s = _scelta(testo)
    scelte = list(s.precisazione) + ([s.regola[0]] if s.regola else [])
    assert attesa in scelte and not all(x.startswith("pen_") or x == "impugnazione_penale" for x in scelte), s


def test_vittima_che_chiede_i_soldi_nel_processo_ha_la_parte_civile_fra_le_scelte(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("rc_sinistro", 0.5, [("sinistro_responsabile", 0.3)])
    s = _scelta(DANNEGGIATO)
    assert (s.regola is not None and s.regola[0] == "pen_parte_civile") or "pen_parte_civile" in s.precisazione, s


@pytest.mark.parametrize("regola,testo,atteso", [
    ("civ_revocazione", "Revocazione per errore di fatto, i termini?", True),
    ("mon_ricorso_credito", "Recupero del credito.", False),
])
def test_nome_proprio_con_parole_generiche_facoltative(regola, testo, atteso):
    assert nome_proprio(regola, testo) is atteso


# ------------------------------------------------------------------ negazione strutturale (30/11)
from lex.harness.fatti import leggi_fatti as _leggi  # noqa: E402
from lex.harness.riconoscimento import _esclusi_dal_testo  # noqa: E402


def _esclusi(testo: str) -> set[str]:
    return set(_esclusi_dal_testo(_leggi(normalizza_richiesta(testo)))) - {"pen_parte_civile"}


@pytest.mark.parametrize("testo,escluso", [
    ("Non voglio impugnare il licenziamento, chiedo solo le differenze retributive.", "impugnazione_licenziamento"),
    ("Nessun licenziamento, mi sono dimesso io: posso avere gli arretrati?", "impugnazione_licenziamento"),
    ("Non mi interessa la rateizzazione della cartella, voglio contestarla.", "trib_rateizzazione"),
    ("Non mi interessa la definizione agevolata, voglio fare ricorso contro l'avviso.", "trib_definizione_agevolata"),
    ("Mi hanno diffamato su un forum: voglio i danni, non la querela.", "pen_querela"),
    ("Non è un incidente stradale: sono scivolato in una buca del marciapiede.", "rc_sinistro"),
    ("Nessun ricorso al TAR, preferisco il ricorso straordinario.", "ricorso_tar"),
    ("Voglio andare dal giudice di pace, non dal prefetto, per la multa per eccesso di velocità.", "cds_prefetto"),
])
def test_istituto_negato_esce_dai_candidati(testo, escluso):
    assert escluso in _esclusi(testo)


@pytest.mark.parametrize("testo,restano", [
    # Negazione di un fatto, non di un istituto: il TFR resta.
    ("Il datore non mi ha pagato il TFR: cosa faccio?", {"lav_tfr", "crediti_lavoro"}),
    # «Non è venuta» non qualifica la mediazione.
    ("La controparte non è venuta al primo incontro di mediazione: quali conseguenze?", {"str_mediazione"}),
    # Istituto nominato anche fuori dal tratto negato, con un nome altrettanto preciso.
    ("Voglio andare dal giudice di pace, non dal prefetto, per la multa per eccesso di velocità.", {"opposizione_verbale_cds"}),
    # Il licenziamento affermato resta.
    ("Mi hanno licenziato con una lettera di due righe e voglio contestarlo: che termini ho?", {"impugnazione_licenziamento"}),
    # Il ricorso straordinario affermato resta.
    ("Nessun ricorso al TAR, preferisco il ricorso straordinario.", {"ricorso_straordinario"}),
])
def test_istituti_non_negati_restano(testo, restano):
    assert not restano & _esclusi(testo)


def test_licenziamento_negato_lascia_i_crediti_di_lavoro(finti):
    finti.classificatore("impugnazione_licenziamento", 0.9)
    finti.vicini("impugnazione_licenziamento", 0.9, [("crediti_lavoro", 0.05)])
    s = _scelta("Mi hanno licenziato ma non voglio impugnare il licenziamento: voglio solo le tre buste paga arretrate.")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "impugnazione_licenziamento" not in scelte and scelte & {"crediti_lavoro", "lav_crediti"}, s


def test_parte_civile_solo_con_un_procedimento_in_corso():
    assert "pen_parte_civile" in set(_esclusi_dal_testo(_leggi("Il vicino mi ha rotto il vetro dell'auto: come mi faccio pagare?")))
    assert "pen_parte_civile" not in set(_esclusi_dal_testo(_leggi("C'è già il processo contro chi mi ha investito: "
                                                                    "posso chiedere lì i danni?")))


def test_atto_notificato_il_ricorso_viene_prima_dell_autotutela(finti):
    finti.classificatore("trib_autotutela", 0.9)
    finti.vicini("trib_autotutela", 0.9, [])
    s = _scelta("Mi hanno notificato ieri un avviso di accertamento IRPEF con un errore evidente: cosa faccio?")
    assert s.regola is None and s.precisazione[0] == "ricorso_tributario" and "trib_autotutela" in s.precisazione
    s = _scelta("L'avviso IMU è ormai definitivo, non ho fatto ricorso in tempo: posso chiedere l'annullamento al Comune?")
    # Atto definitivo: il ricorso non viene prima; l'autotutela è la prima scelta (senza segnale forte non si decide).
    assert (s.regola is not None and s.regola[0] == "trib_autotutela") or s.precisazione[0] == "trib_autotutela"


def test_condominio_non_va_nelle_societa():
    assert {"soc_impugnazione_delibere", "soc_responsabilita_amministratori"} <= set(_esclusi_dal_testo(_leggi(
        "L'amministratore del condominio non fa il rendiconto: posso chiederne la revoca al giudice?")))
    assert not {"soc_responsabilita_amministratori"} & set(_esclusi_dal_testo(_leggi(
        "Sono socio di una srl e l'amministratore ha svuotato i conti del condominio che gestiva la società.")))


@pytest.mark.parametrize("testo,attesa", [
    ("Sono in affitto e mi trasferisco per lavoro: posso lasciare la casa prima della scadenza?", "loc_recesso_conduttore"),
    ("Sono operaio con debiti tra prestiti e carte, nessuna ditta: posso pagare una parte ogni mese con lo stipendio?",
     "crisi_ristrutturazione_consumatore"),
])
def test_rimedio_speciale_prevale_sul_generico(testo, attesa):
    assert _regole(testo) == attesa


def test_consumatore_con_reddito_prima_la_ristrutturazione(finti):
    finti.classificatore("crisi_esdebitazione", 0.9)
    finti.vicini("crisi_esdebitazione", 0.9, [])
    s = _scelta("Pensionata con due prestiti che non riesco più a pagare: con la pensione posso pagare qualcosa ogni mese?")
    assert s.regola is None and s.precisazione[0] == "crisi_ristrutturazione_consumatore"


# ------------------------------------------------------------------ ritocchi finali (30/11)
def test_domanda_respinta_dall_inps_prima_il_ricorso_giudiziale(finti):
    finti.classificatore("prev_ricorso_amministrativo", 0.9)
    finti.vicini("prev_ricorso_amministrativo", 0.6, [("prev_atp_obbligatorio", 0.3)])
    s = _scelta("L'INPS mi ha respinto la domanda di pensione di reversibilità: adesso voglio andare dal giudice.")
    assert s.regola is None and s.precisazione[0] == "prev_ricorso_giudiziale"


def test_canoni_dopo_che_l_inquilino_se_ne_e_andato_decreto_ingiuntivo(finti):
    finti.classificatore("sfratto_morosita", 0.9)
    finti.vicini("sfratto_morosita", 0.6, [("opposizione_convalida", 0.2)])
    s = _scelta("L'inquilino ha già riconsegnato le chiavi ma ci deve cinque mensilità: non ci interessa lo sfratto, "
                "vogliamo i canoni arretrati.")
    assert s.regola is not None and s.regola[0] == "decreto_ingiuntivo"
    # Chi scrive è l'inquilino: il decreto ingiuntivo non è il suo strumento.
    s = _scelta("Ho già lasciato l'appartamento e il proprietario mi chiede i canoni arretrati che secondo me non devo.")
    assert s.regola is None or s.regola[0] != "decreto_ingiuntivo"


def test_autore_preso_dai_carabinieri_e_un_procedimento_in_corso():
    assert "pen_parte_civile" not in set(_esclusi_dal_testo(_leggi(
        "Mi hanno strappato la collana e i carabinieri l'hanno preso: posso riavere il valore?")))


# ------------------------------------------------------------------ scelte di un solo processo e di un solo lato (29/11)
@pytest.mark.parametrize("testo,civile", [
    ("Dopo la sentenza civile abbiamo trovato un documento decisivo: si può chiedere la revocazione?", "civ_revocazione"),
    ("La corte d'appello ci ha dato torto sul confine: vogliamo andare in cassazione civile.", "civ_cassazione"),
    ("Il costruttore è stato condannato a rifare il tetto e non si muove: come si esegue l'obbligo di fare?",
     "es_obblighi_fare"),
])
def test_impugnazioni_civili_e_obbligo_di_fare_senza_scelte_penali(testo, civile, finti):
    finti.classificatore(None, muto=True)
    finti.vicini(civile, 0.45, [("pen_appello", 0.3), ("impugnazione_penale", 0.15)])
    s = _scelta(testo)
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert civile in scelte and not {"pen_appello", "impugnazione_penale"} & scelte, s


def test_impugnazione_di_processo_non_detto_resta_ambigua(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("civ_cassazione", 0.5, [("pen_cassazione", 0.3), ("civ_appello", 0.1)])
    s = _scelta("Abbiamo perso in secondo grado e vogliamo continuare: entro quando e a chi?")
    assert s.regola is None and {"civ_cassazione", "pen_cassazione"} <= set(s.precisazione)


@pytest.mark.parametrize("testo", [
    "Il querelante dice che ritira la querela se gli do 2.000 euro: io sono il querelato, mi conviene?",
    "Mi hanno querelato per un messaggio offensivo: voglio risarcire la vicina prima del processo, il reato si estingue?",
])
def test_all_imputato_niente_strumenti_della_persona_offesa(testo, finti):
    finti.classificatore("pen_remissione_querela", 0.9)
    finti.vicini("pen_remissione_querela", 0.5, [("pen_querela", 0.3), ("pen_condotte_riparatorie", 0.15)])
    s = _scelta(testo)
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert not {"pen_remissione_querela", "pen_querela", "pen_parte_civile"} & scelte, s
    assert scelte & {"pen_condotte_riparatorie", "pen_difesa_querelato"}, s


def test_condanna_a_fare_e_civile_condanna_a_mesi_e_penale():
    assert not parla_l_accusato("Il costruttore è stato condannato a rifare l'impermeabilizzazione.")
    assert parla_l_accusato("Mio fratello è stato condannato a otto mesi per furto: si può fare appello?")


def test_accusa_informale_detta_falsa_non_e_un_accusa_penale():
    from lex.harness.ambito import accusato_in_prima_persona

    assert not accusato_in_prima_persona("Un collega mi ha accusato davanti a tutti di aver rubato, accusa infondata.")
    assert accusato_in_prima_persona("Mi hanno accusato di furto e mi è arrivato l'avviso di garanzia.")


# ------------------------------------------------------------------ tappa 3: fatto negato, previdenza, materia (29/11)
@pytest.mark.parametrize("testo,escluso", [
    ("Mi hanno spostato a mansioni inferiori senza licenziamento: posso chiedere il risarcimento?", True),
    ("Non mi hanno licenziato, ma mi lasciano senza incarichi da mesi: è demansionamento?", True),
    ("Mi hanno licenziato senza preavviso e senza motivazione: entro quando lo contesto?", False),
    ("Non sono stato licenziato per giusta causa ma per motivo economico: posso contestarlo?", False),
])
def test_fatto_negato_esclude_il_rimedio_che_lo_presuppone(testo, escluso):
    assert ("impugnazione_licenziamento" in _esclusi(testo)) is escluso


def test_senza_preavviso_non_esclude_il_recesso():
    assert "con_recesso" not in _esclusi("Il fornitore ha receduto dal contratto senza preavviso: è legittimo?")


def test_previdenza_senza_datore_esclude_il_ricorso_di_lavoro_generico():
    assert {"lav_ricorso_414", "crediti_lavoro"} <= _esclusi(
        "L'INPS mi ha rifiutato la pensione di reversibilità: posso fare causa e cosa devo fare prima?")
    assert not {"lav_ricorso_414", "crediti_lavoro"} & _esclusi(
        "Il datore non mi versa i contributi INPS e mi paga lo stipendio in ritardo: come recupero tutto?")


def test_alla_persona_offesa_mai_gli_strumenti_della_difesa(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("pen_querela", 0.4, [("pen_tenuita", 0.3), ("pen_condotte_riparatorie", 0.2)])
    s = _scelta("Il vicino mi ha minacciato sul pianerottolo davanti a testimoni: cosa posso fare contro di lui?")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert not {"pen_tenuita", "pen_condotte_riparatorie"} & scelte, s


@pytest.mark.parametrize("testo,prima,estranee", [
    ("Durante l'intervento in ospedale mi hanno lesionato un nervo: come chiedo i danni alla struttura?",
     "rc_responsabilita_sanitaria", {"ricorso_tar", "ordinanza_ingiunzione"}),
    ("Il padrone di casa non mi restituisce il deposito cauzionale di tre mensilità: come lo riavo?",
     "causa_locazione", {"ban_usura"}),
])
def test_scelte_fuori_materia_tolte(testo, prima, estranee, finti):
    finti.classificatore(None, muto=True)
    finti.vicini(prima, 0.4, [(x, 0.25) for x in sorted(estranee)])
    s = _scelta(testo)
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert not estranee & scelte, s


def test_appello_tributario_senza_scelte_penali(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("appello_tributario", 0.45, [("pen_appello", 0.3), ("impugnazione_penale", 0.2)])
    s = _scelta("Appello contro la sentenza della corte di giustizia tributaria sull'avviso IMU: entro quanti giorni?")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "appello_tributario" in scelte and not {"pen_appello", "impugnazione_penale"} & scelte, s


# ------------------------------------------------------------------ tappa 4: lato prima, segnale forte, fase (30/11)
from lex.harness import scelte_sicure  # noqa: E402


@pytest.mark.parametrize("testo,vietati,ammessi", [
    ("La sentenza mi condanna a demolire la tettoia: voglio fare appello, entro quando?",
     {"es_obblighi_fare"}, {"civ_appello"}),
    ("Sono il querelato: la vicina dice che l'ho offesa in chat, come mi difendo?",
     {"pen_querela", "termine_querela"}, {"pen_difesa_querelato"}),
    ("C'è già il processo contro chi mi ha investito, la prima udienza è a marzo: voglio i danni lì.",
     {"pen_querela", "termine_querela"}, {"pen_parte_civile"}),
    ("Mi hanno citato in giudizio per un debito che non ho: come mi costituisco?", {"civ_citazione"}, {"comparsa_risposta"}),
    ("Il vicino mi ha fatto causa chiedendo la reintegrazione nel possesso del passaggio: cosa rispondo?",
     {"pos_reintegrazione"}, set()),
])
def test_il_lato_prima_di_tutto(testo, vietati, ammessi):
    from lex.harness.riconoscimento import _per_nome

    v = scelte_sicure.lati_vietati(testo, _per_nome())
    assert vietati <= v and not ammessi & v, sorted(v)


def test_il_creditore_condannato_terzo_non_e_il_condannato():
    from lex.harness.riconoscimento import _per_nome

    assert "es_obblighi_fare" not in scelte_sicure.lati_vietati(
        "Il costruttore è stato condannato a rifare il tetto e non si muove: come lo obbligo?", _per_nome())


def test_opposizione_all_esecuzione_non_riceve_i_pignoramenti_del_creditore(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("es_opposizione_esecuzione", 0.4, [("es_pignoramento_mobiliare", 0.3), ("pignoramento_terzi", 0.2)])
    s = _scelta("Mi hanno pignorato il conto per un debito già pagato: come mi oppongo?")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert not {"es_pignoramento_mobiliare", "pignoramento_terzi"} & scelte, s


def test_senza_segnale_forte_si_propongono_le_scelte(finti):
    finti.classificatore("lav_mobbing_demansionamento", 0.9)
    finti.vicini("lav_mobbing_demansionamento", 0.9, [("crediti_lavoro", 0.05)])
    s = _scelta("Con il mio capo il rapporto è pessimo da mesi, mi tratta male: cosa posso fare?")
    assert s.regola is None


def test_domanda_vaga_non_si_decide_mai(finti):
    finti.classificatore("lav_mobbing_demansionamento", 0.9)
    finti.vicini("lav_mobbing_demansionamento", 0.95, [])
    s = _scelta("Problemi con il capo, che faccio?")
    assert s.regola is None and (s.chiedi_fatti or s.materie or s.precisazione)


def test_con_il_nome_proprio_si_decide(finti):
    finti.classificatore("pen_messa_alla_prova", 0.9)
    finti.vicini("pen_messa_alla_prova", 0.9, [])
    s = _scelta("Il mio cliente, imputato di furto, può chiedere la messa alla prova? Quali requisiti?")
    assert s.regola is not None and s.regola[0] == "pen_messa_alla_prova"


def test_non_chiedo_la_proprieta_porta_al_possesso(finti):
    finti.classificatore("dr_usucapione", 0.9)
    finti.vicini("dr_usucapione", 0.6, [("pos_reintegrazione", 0.3)])
    s = _scelta("Non chiedo la proprietà del cortile: il vicino ha cambiato la serratura del cancello e non posso più "
                "entrare, lo usavo da vent'anni.")
    scelte = set(s.precisazione) | ({s.regola[0]} if s.regola else set())
    assert "dr_usucapione" not in scelte and "pos_reintegrazione" in scelte, s


def test_sentenza_penale_definitiva_niente_appello_ne_cassazione():
    assert {"pen_appello", "pen_cassazione"} <= scelte_sicure.fasi_escluse(
        "A mio cognato hanno notificato l'ordine di esecuzione della pena dopo la sentenza irrevocabile: che strade restano?")
    assert not scelte_sicure.fasi_escluse("Il tribunale ha inflitto a mio cognato otto mesi in primo grado: c'è ancora l'appello?")


@pytest.mark.parametrize("regola,prima,testo,fuori", [
    ("pen_appello", "esecuzione_contro_pa", "Il Comune non paga la sentenza che lo condanna a pagarmi 8.000 euro.", True),
    ("civ_cassazione", "pen_cassazione", "Il mio assistito è stato condannato in appello per truffa: ricorso?", True),
    ("pen_cassazione", "civ_cassazione", "Abbiamo perso anche in secondo grado: entro quando si ricorre?", False),
])
def test_scelte_nello_stesso_rito(regola, prima, testo, fuori):
    assert scelte_sicure.fuori_rito(regola, prima, testo) is fuori


def test_la_domanda_di_scelta_voluta_non_diventa_una_norma_per_rubrica(finti):
    from lex.harness.http import payload_harness

    finti.classificatore(None, muto=True)
    finti.vicini("impugnazione_delibera", 0.5, [("difesa_condominio", 0.3)])
    p = payload_harness("Termine per impugnare una delibera condominiale per un condomino assente?")
    assert p is not None and "1109" not in str(p.get("answer"))


def test_mai_una_scelta_sola_con_il_lato_scritto_si_decide_quella(finti):
    finti.classificatore(None, muto=True)
    finti.vicini("locatore_canone_nero", 0.5, [("restituzione_canone_non_registrato", 0.4)])
    s = _scelta("Sono l'ex inquilino: pagavo in nero 200 euro al mese oltre il canone registrato, voglio indietro le somme.")
    assert s.regola is not None and s.regola[0] == "restituzione_canone_non_registrato", s
    assert not s.precisazione or len(s.precisazione) >= 2
