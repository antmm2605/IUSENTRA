import pytest
from lex.harness.fattispecie.monitorio import giorni_opposizione
from lex.harness.http import payload_harness
from lex.risposte_certe import risposta_certa


def certa(domanda):
    risposta = risposta_certa(domanda)
    return risposta.testo if risposta else ""


@pytest.mark.parametrize(("frase", "giorni"), [
    ("Il decreto stabilisce quindici giorni per opporsi.", 15),
    ("Il provvedimento concede 25 giorni.", 25),
    ("Nel decreto per opporsi risultano ventotto giorni.", 28),
    ("Nel provvedimento leggo entro trentuno giorni è possibile opporsi.", 31),
    ("Il decreto fissa ventitré giorni.", 23),
])
def test_opposizione_durata_documentale(frase, giorni):
    assert giorni_opposizione(frase) == (giorni, True)


def test_durata_presente_ma_non_attribuita_al_decreto():
    assert giorni_opposizione("Dicono che posso proporre opposizione entro 25 giorni.") == (None, False)
    assert giorni_opposizione("Il decreto non stabilisce un termine di 25 giorni.") == (None, False)


def test_calcolo_usa_durata_del_provvedimento():
    q = ("Opposizione a decreto ingiuntivo: il decreto è stato notificato il 10 novembre 2026. "
         "Il provvedimento concede quindici giorni per opporsi. Entro quando?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "25/11/2026" in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_opposizione_usa_testo_archiviato_come_fonte(monkeypatch):
    from dataclasses import replace
    from lex.harness.fattispecie import monitorio

    fonte = monitorio.testo_norma("cpc:641")
    assert fonte is not None
    fonte_modificata = replace(fonte, testo=fonte.testo.replace(
        "nel termine di quaranta giorni", "nel termine di trentacinque giorni", 1,
    ))
    monkeypatch.setattr(monitorio, "testo_norma", lambda _chiave: fonte_modificata)
    assert monitorio.giorni_opposizione("Decreto ingiuntivo: qual è il termine?") == (35, False)


def test_opposizione_blocca_calcolo_senza_fonte_locale(monkeypatch):
    from lex.harness.fattispecie import monitorio

    monkeypatch.setattr(monitorio, "testo_norma", lambda _chiave: None)
    q = "Opposizione a decreto ingiuntivo notificato il 10/11/2026. Qual è la scadenza?"
    diretta = risposta_certa(q)
    assert "non è verificabile nell'archivio locale" in diretta.testo
    assert "40 giorni" not in diretta.testo
    assert "21/12/2026" not in diretta.testo


@pytest.mark.parametrize(("residenza", "tempo", "atteso"), [
    ("in Italia", "", (40, False)),
    ("in un altro Stato UE", "", (50, False)),
    ("fuori dall'UE", "", (60, False)),
    ("in un altro Stato UE", "Il decreto fissa 25 giorni.", (25, True)),
    ("fuori dall'UE", "Il decreto fissa 90 giorni.", (90, True)),
    ("in Italia", "Il decreto fissa 90 giorni.", (None, False)),
    ("in un altro Stato UE", "Il decreto fissa 15 giorni.", (None, False)),
    ("fuori dall'UE", "Il decreto fissa 20 giorni.", (None, False)),
    ("all'estero", "", (None, False)),
    ("in Italia o risiede fuori dall'UE", "", (None, False)),
    ("in un altro Stato UE", "Il decreto ha indicato un termine diverso.", (None, False)),
])
def test_termine_per_residenza(residenza, tempo, atteso):
    assert giorni_opposizione(f"L'intimato risiede {residenza}. {tempo}") == atteso


def test_residenza_creditore_non_applicata_al_debitore():
    assert giorni_opposizione("Il creditore risiede in Germania. L'intimato risiede in Italia.") == (40, False)
    assert giorni_opposizione("Come creditore, risiedo in Germania. Quando scade per il debitore?") == (None, False)


def test_clausola_non_decifrata_non_diventa_termine_ordinario():
    q = "Il decreto, quanto alla possibilità di opporsi, riporta una frase che contiene quindici giorni."
    assert giorni_opposizione(q) == (None, False)


@pytest.mark.parametrize(("residenza", "scadenza"), [
    ("in un altro Stato UE", "30/12/2026"),
    ("fuori dall'UE", "11/01/2027"),
])
def test_calcolo_usa_residenza_dell_intimato(residenza, scadenza):
    q = ("Opposizione a decreto ingiuntivo: il decreto è stato notificato il 10 novembre 2026. "
         f"L'intimato risiede {residenza}. Entro quando?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert scadenza in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_durata_concessa_nel_dispositivo():
    testo = "Il dispositivo concede all'intimato ventiquattro giorni per proporre opposizione."
    assert giorni_opposizione(testo) == (24, True)


def test_termine_monitorio_diretto_con_residenza_e_data():
    q = ("Quanti giorni ha per opporsi? Il decreto ingiuntivo risulta notificato il 10 novembre 2026. "
         "Il debitore è residente in Germania.")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "30/12/2026" in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_termine_monitorio_non_prevale_su_precetto():
    from lex.risposte_certe import risposta_termine_opposizione
    q = "Dopo un decreto ingiuntivo ho ricevuto il precetto. Qual è il termine per l'opposizione al precetto?"
    assert risposta_termine_opposizione(q) is None


@pytest.mark.parametrize(("frase", "giorno"), [
    ("Il 10 novembre 2026 mi hanno notificato il decreto ingiuntivo.", "2026-11-10"),
    ("2026-11-10 - notificato il decreto ingiuntivo.", "2026-11-10"),
    ("Decreto ingiuntivo n. 12/2026 notificato via PEC il 10/11/2026.", "2026-11-10"),
    ("Opposizione a decreto ingiuntivo. Notifica del decreto per il notificante il 10/11/2026. "
     "Notifica perfezionata per il destinatario il 12/11/2026.", "2026-11-12"),
    ("Opposizione a decreto ingiuntivo. Notifica del decreto al destinatario il 10/11/2026. "
     "Notifica del decreto al destinatario il 12/11/2026.", None),
])
def test_data_monitoria_ancorata_all_evento(frase, giorno):
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import data_notifica_opposizione
    data = data_notifica_opposizione(leggi_fatti(frase))
    assert (data.isoformat() if data else None) == giorno


def test_data_monitoria_copia_informale_non_e_notifica():
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import data_notifica_opposizione
    assert data_notifica_opposizione(leggi_fatti("Ho ricevuto il decreto ingiuntivo il 10/11/2026.")) is None


def test_data_monitoria_e_durata_nel_dispositivo():
    q = ("Il dispositivo del decreto ingiuntivo dispone che l'opposizione va proposta nel termine di ventisei giorni. "
         "Il 10 novembre 2026 mi hanno notificato il decreto ingiuntivo. Entro quando oppormi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "07/12/2026" in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_termine_monitorio_non_aggancia_decreto_penale():
    from lex.risposte_certe import risposta_termine_opposizione
    q = "Entro quanti giorni si propone opposizione a un decreto penale di condanna, non a un decreto ingiuntivo?"
    assert risposta_termine_opposizione(q) is None


def test_termine_monitorio_giudizio_gia_pendente():
    q = ("L'opposizione a decreto ingiuntivo è già stata depositata. Il decreto era stato notificato "
         "il 10 novembre 2026. Qual è la prossima scadenza per il creditore opposto?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "L'opposizione risulta già introdotta" in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_data_monitoria_cronologia_con_destinatario_interposto():
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import data_notifica_opposizione
    f = leggi_fatti("20/10/2026 - viene notificato al debitore presso la sua sede il decreto ingiuntivo.")
    assert data_notifica_opposizione(f).isoformat() == "2026-10-20"


def test_data_monitoria_destinatario_indicato_prima_della_data():
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import data_notifica_opposizione
    f = leggi_fatti("Il decreto ingiuntivo è stato notificato a Mario Rossi il 10/11/2026, con consegna attestata via PEC.")
    assert data_notifica_opposizione(f).isoformat() == "2026-11-10"


@pytest.mark.parametrize("formula", [
    "La notifica rituale del decreto ingiuntivo è avvenuta il 10/11/2026.",
    "La notifica valida del decreto si perfeziona per l'intimata il 10/11/2026.",
    "Il debitore ha ricevuto la notifica valida del decreto ingiuntivo il 10/11/2026.",
    "Il decreto ingiuntivo è stato notificato validamente via PEC al destinatario il 10/11/2026.",
])
def test_data_monitoria_qualificazioni_di_ritualita(formula):
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import data_notifica_opposizione
    data = data_notifica_opposizione(leggi_fatti(formula))
    assert data is not None
    assert data.isoformat() == "2026-11-10"


def test_termine_monitorio_residenza_fuori_ue_con_apostrofo():
    q = "Opposizione a decreto ingiuntivo: qual è il termine? Residenza: fuori dall'UE."
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "60 giorni (Stato extra UE)" in p["answer"]
    assert "40 giorni (Italia)" not in p["answer"]


@pytest.mark.parametrize(("formula", "attesa"), [
    ("Notifica del decreto ingiuntivo (rituale e provata): per la destinataria, 10 novembre 2026.", "2026-11-10"),
    ("Decreto ingiuntivo notificato a me personalmente: 10 novembre 2026.", "2026-11-10"),
    ("Il decreto ingiuntivo non risulta notificato al destinatario il 10 novembre 2026.", None),
    ("Decreto ingiuntivo emesso il 10 novembre 2026. La notifica rituale non risulta documentata.", None),
])
def test_data_monitoria_clausola_con_data_unica(formula, attesa):
    from lex.harness.fatti import leggi_fatti
    from lex.harness.fattispecie.monitorio import data_notifica_opposizione
    data = data_notifica_opposizione(leggi_fatti(formula))
    assert (data.isoformat() if data else None) == attesa


def test_termine_monitorio_fascicolo_usa_decreto_e_isola_date_discordanti():
    from datetime import date
    from pct.procedura_fasi.monitorio import stato_monitorio
    documenti = [{"id": "D", "nome": "decreto.pdf", "etichetta": "Decreto ingiuntivo"}]
    contesto = {"oggetto_id": "D", "verifica": "verificata"}
    notifica = {**contesto, "campo": "notifica", "contesto": "decreto ingiuntivo notificato al debitore"}
    fonti = [
        {**contesto, "campo": "provvedimento", "valore": "2026-11-05", "contesto": "Il decreto fissa venti giorni per opporsi."},
        {**notifica, "valore": "2026-11-10"},
        {**notifica, "valore": "2026-11-11", "contesto": "Notificato un precetto"},
    ]
    stato = stato_monitorio(documenti, fonti, oggi=date(2026, 11, 12), cliente_ricorrente=False)
    assert stato.opposizione_fino_al == date(2026, 11, 30)
    fonti.append({**notifica, "valore": "2026-11-12"})
    stato = stato_monitorio(documenti, fonti, oggi=date(2026, 11, 12), cliente_ricorrente=False)
    assert stato.notificato_il is None
    assert stato.opposizione_fino_al is None
    assert any("Verificare il termine" in passo["azione"] for passo in stato.passi)


@pytest.mark.parametrize("formula", [
    "Il giudice ha accordato diciassette giorni per proporre opposizione.",
    "Nel decreto è riportato: «Entro diciassette giorni è ammessa opposizione».",
])
def test_termine_monitorio_scritto_nella_clausola_o_concesso_dal_giudice(formula):
    assert giorni_opposizione(formula) == (17, True)


def test_termine_monitorio_durata_non_attribuibile_niente_ordinario():
    assert giorni_opposizione("Mi hanno indicato diciassette giorni, ma non ne ho il documento.") == (None, False)


def test_termine_monitorio_durata_del_pagamento_ingiunto():
    assert giorni_opposizione("Il decreto ingiunge il pagamento di €1.500, oltre spese, entro trenta giorni.") == (30, True)


def test_termine_monitorio_creditore_ha_ricevuto_la_citazione():
    q = ("Sul decreto ingiuntivo, come creditore opposto ho ricevuto la citazione in opposizione. "
         "Quando devo costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "L'opposizione risulta già introdotta" in p["answer"]
    assert "Per il creditore opposto" in p["answer"]


def test_termine_monitorio_citazione_ipotetica_non_pendente():
    from lex.harness.fattispecie.monitorio import opposizione_gia_introdotta
    assert not opposizione_gia_introdotta(
        "Ho un decreto ingiuntivo. Se ho ricevuto la citazione in opposizione, da quando decorre il termine?"
    )


def test_termine_monitorio_richiesta_al_plurale_su_giudizio_introdotto():
    q = "Il debitore ha promosso opposizione al decreto ingiuntivo. Quali sono i termini per costituirmi?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "L'opposizione risulta già introdotta" in p["answer"]


@pytest.mark.parametrize("atto", ["decreto penale di condanna", "ordinanza-ingiunzione sanzionatoria"])
def test_termine_monitorio_opposizione_concorrente_non_pendente(atto):
    from lex.harness.fattispecie.monitorio import opposizione_gia_introdotta
    q = f"Ho già proposto opposizione a {atto}, non a un decreto ingiuntivo. Qual è la prossima scadenza?"
    assert not opposizione_gia_introdotta(q)
    p = payload_harness(q, risposta_certa=certa)
    assert p is None or "L'opposizione risulta già introdotta" not in p["answer"]


def test_termine_monitorio_soggetto_passivo_atto_ricevuto():
    q = "Decreto ingiuntivo: l'atto di opposizione mi è stato notificato. Come devo procedere?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "L'opposizione risulta già introdotta" in p["answer"]


def test_termine_monitorio_calcola_costituzione_opposto_rito_ordinario():
    q = ("Decreto ingiuntivo: come creditore opposto ho ricevuto la citazione in opposizione. "
         "Rito ordinario. Udienza di comparizione fissata nella citazione il 21/04/2027. "
         "Quando devo costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 166 c.p.c." in p["answer"]
    assert "09/02/2027" in p["answer"] and "10/02/2027" in p["answer"]


def test_termine_monitorio_non_calcola_costituzione_con_rito_ignoto():
    q = ("Decreto ingiuntivo: come creditore opposto ho ricevuto la citazione in opposizione. "
         "Udienza fissata nella citazione il 21/04/2027. Quando devo costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "servono il rito" in p["answer"]
    assert "09/02/2027" not in p["answer"]


def test_termine_monitorio_comparsa_gia_depositata_non_ricalcola_costituzione():
    q = ("Decreto ingiuntivo: il debitore ha depositato opposizione. Sono il creditore opposto "
         "e mi sono già costituito. Rito ordinario. Udienza fissata nella citazione il 21/04/2027. "
         "Qual è la scadenza per la prima memoria?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" not in p["answer"]


def test_termine_monitorio_citazione_con_udienza_anteposta_e_assente_rinvio():
    q = ("Decreto ingiuntivo: sono il creditore opposto e ho ricevuto l'atto introduttivo dell'opposizione. "
         "Il procedimento segue l'ordinario di cognizione. Nella citazione è indicata per il 21 aprile 2027 l'udienza. "
         "Non è stata differita. Entro quando devo costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" in p["answer"] and "10/02/2027" in p["answer"]


def test_termine_monitorio_citazione_con_rinvio_non_usa_data_originaria():
    q = ("Decreto ingiuntivo: il creditore opposto ha ricevuto la citazione in opposizione. Rito ordinario. "
         "Udienza nella citazione il 21 aprile 2027. C'è un rinvio dell'udienza. Entro quando devo costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" not in p["answer"]


def test_termine_monitorio_creditrice_nel_procedimento_ordinario():
    q = ("Decreto ingiuntivo: sono la creditrice opposta e ho ricevuto la notifica della citazione in opposizione. "
         "Il procedimento ordinario ha udienza indicata nella citazione il 21 aprile 2027. "
         "Qual è la scadenza per depositare la comparsa di risposta?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" in p["answer"] and "10/02/2027" in p["answer"]


def test_termine_monitorio_procedimento_con_copula_e_costituzione_al_passivo():
    q = ("Decreto ingiuntivo: creditrice opposta, ricevuta la citazione proposta dal debitore in opposizione. "
         "Il procedimento è ordinario. La citazione indica come udienza il 21 aprile 2027. "
         "Entro quale data deve essere costituita la parte opposta?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" in p["answer"] and "10/02/2027" in p["answer"]


def test_termine_monitorio_citazione_ricevuta_dalla_creditrice_opposta():
    q = ("Decreto ingiuntivo: creditrice opposta, ricevuta oggi la citazione. Il procedimento è ordinario. "
         "La citazione indica come udienza il 21 aprile 2027. Qual è la scadenza per costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" in p["answer"] and "10/02/2027" in p["answer"]


def test_termine_monitorio_citazione_non_ricevuta_non_calcola_costituzione():
    q = ("Decreto ingiuntivo: creditrice opposta, non ho ricevuto la citazione. Il procedimento è ordinario. "
         "La citazione indica come udienza il 21 aprile 2027. In astratto qual è la scadenza per costituirmi?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "09/02/2027" not in p["answer"]


def test_termine_monitorio_tardiva_precetto_non_fa_decorrere_diecigiorni():
    from lex.harness.fattispecie.materia_esecuzione_monitorio import OPPOSIZIONE_TARDIVA
    assert all("precetto" not in scadenza.evento for scadenza in OPPOSIZIONE_TARDIVA.scadenze)
    q = "Opposizione tardiva a decreto ingiuntivo: il precetto è stato notificato il 10/11/2026. Entro quando?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "20/11/2026" not in p["answer"]


def test_termine_monitorio_sospensione_disposta_non_chiede_nuova_istanza():
    q = ("Nel giudizio di opposizione a decreto ingiuntivo il giudice ha sospeso "
         "l'esecuzione provvisoria. Quali effetti ha sul giudizio?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "Il giudizio di opposizione prosegue" in p["answer"]
    assert any("649" in f["title"] for f in p["sources"])


def test_termine_monitorio_richiesta_esecutorieta_per_mancata_opposizione():
    q = ("Il decreto ingiuntivo è stato notificato. È scaduto il termine senza alcuna opposizione. "
         "Come chiedo l'esecutorietà?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 647 c.p.c." in p["answer"]
    assert "giudice che ha pronunciato il decreto" in p["answer"]


def test_termine_monitorio_scelte_incompatibili_non_proposte():
    from lex.harness.fattispecie.monitorio import regole_incompatibili_monitorio
    esecuzione = "Opposizione al precetto ex art. 615: il titolo è un decreto ingiuntivo."
    assert "mon_opposizione_di" in regole_incompatibili_monitorio(esecuzione)
    termine = "Rito del lavoro: entro quanto posso proporre opposizione al decreto ingiuntivo?"
    escluse = regole_incompatibili_monitorio(termine)
    assert {"pen_abbreviato", "lav_ricorso_414", "decreto_ingiuntivo"} <= escluse


def test_termine_monitorio_sospensione_ipotetica_non_diventa_provvedimento():
    from lex.harness.fattispecie.monitorio import esito_fase_monitoria
    q = "Se il giudice ha sospeso l'esecuzione provvisoria in opposizione a decreto ingiuntivo, quali sarebbero gli effetti?"
    assert esito_fase_monitoria(q) is None


def test_termine_monitorio_sospensione_disposta_anche_con_decreto_sottinteso():
    q = "Nel giudizio di opposizione il giudice ha sospeso l'esecuzione provvisoria del decreto. Quali effetti?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "Il giudizio di opposizione prosegue" in p["answer"]


def test_termine_monitorio_richiesta_esecutorieta_con_decreto_sottinteso():
    q = "Il decreto è stato notificato. È scaduto il termine senza alcuna opposizione. Come chiedo l'esecutorietà?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 647 c.p.c." in p["answer"]


def test_termine_monitorio_diritto_di_procedere_e_opposizione_615():
    q = "Contesto il diritto di procedere con opposizione al precetto, il titolo è un decreto ingiuntivo. Qual è la forma?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 615 c.p.c." in p["answer"]
    assert "venti giorni" not in p["answer"]


def test_termine_monitorio_precetto_per_credito_pagato_non_vizio_formale():
    q = ("Titolo decreto ingiuntivo. Ho ricevuto solo il precetto. Il debito era già pagato e non deduco vizi formali. "
         "Voglio proporre opposizione al precetto: qual è la forma?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 615 c.p.c." in p["answer"]
    assert "con citazione" in p["answer"]
    assert "venti giorni" not in p["answer"]


def test_termine_monitorio_abbreviato_senza_durata_non_diventa_ordinario():
    q = "Mi hanno notificato il decreto ingiuntivo il 10 novembre 2026. C'è un termine abbreviato: qual è la scadenza?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "numero di giorni esattamente indicato nel decreto" in p["answer"]
    assert "21/12/2026" not in p["answer"]


def test_termine_monitorio_decreto_non_identificato_chiede_il_tipo():
    q = "Il decreto è stato notificato. Entro quando posso oppormi?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "che tipo di decreto" in p["answer"]


def test_termine_monitorio_precetto_per_estinzione_del_debito_per_pagamento():
    q = ("Ho ricevuto solo il precetto. Contesto l'estinzione del debito per intervenuto pagamento, "
         "senza sollevare vizi formali. È opposizione al precetto e chiedo quale forma.")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 615 c.p.c." in p["answer"]
    assert "con citazione" in p["answer"]


def test_termine_monitorio_giudizio_pendente_non_chiede_un_nuovo_decreto():
    from lex.harness.fattispecie.monitorio import chiede_termine_decreto_non_identificato
    q = "Dopo il decreto, ho già proposto opposizione. Qual è il termine della prossima memoria?"
    assert not chiede_termine_decreto_non_identificato(q)


def test_termine_monitorio_esclude_abbreviato_penale_su_decreto_civile_esplicito():
    from lex.harness.fattispecie.monitorio import regole_incompatibili_monitorio
    q = "Mi è arrivato un decreto ingiuntivo: il giudice ha abbreviato la finestra, cosa posso fare?"
    assert "pen_abbreviato" in regole_incompatibili_monitorio(q)


def test_termine_monitorio_giudice_ha_abbreviato_la_finestra():
    q = "Mi è arrivato un decreto ingiuntivo: il giudice ha abbreviato la finestra, cosa posso fare?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "numero di giorni esattamente indicato nel decreto" in p["answer"]


def test_termine_monitorio_sola_forma_del_precetto_applica_617():
    q = "Il precetto è fondato su un decreto ingiuntivo. Intendo contestare solo la forma del precetto. Come si procede?"
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "art. 617 c.p.c." in p["answer"]
    assert "venti giorni" in p["answer"]


def test_termine_monitorio_ultimo_giorno_dopo_pec_con_comune_italiano():
    q = ("Il decreto ingiuntivo è stato notificato via PEC il 10 novembre 2026. "
         "Il debitore risiede a Firenze. Fino a quando corre il termine?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "21/12/2026" in p["answer"]
    assert "40 giorni (Italia)" in p["answer"]


def test_termine_monitorio_residenza_ue_con_precetto_negato():
    q = ("Decreto ingiuntivo: il debitore risiede in Francia e non ha ricevuto alcun precetto. "
         "Entro quanti giorni può proporre opposizione?")
    p = payload_harness(q, risposta_certa=certa)
    assert p is not None
    assert "50 giorni (altro Stato UE)" in p["answer"]
    assert "40 giorni (Italia)" not in p["answer"]


@pytest.mark.parametrize("fatti", [
    "Ho notificato la citazione con cui contesto il decreto.",
    "Notificata e iscritta a ruolo l'opposizione. La costituzione è già avvenuta.",
])
def test_termine_monitorio_prossimo_deposito_dopo_citazione_o_iscrizione(fatti):
    p = payload_harness(fatti + " Qual è il prossimo deposito e come trovo il termine?", risposta_certa=certa)
    assert p is not None
    assert "L'opposizione risulta già introdotta" in p["answer"]
