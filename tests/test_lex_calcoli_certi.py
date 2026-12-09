"""Lex usa i calcolatori di Strumenti legali collaudati sulla norma (V37)."""

from __future__ import annotations

import pytest

from lex.calcoli_certi import risposta_calcolatore
from lex.calcoli_certi.estrazione import estrai
from lex.calcoli_certi.presentazione import valore_leggibile
from lex.calcoli_certi.riconoscimento import SINONIMI, scegli_strumento
from lex.risposte_certe import risposta_certa
from pct.calcolatori.collaudo import CASI, collauda
from pct.calcolatori.metodi import TOOL_METHODS
from pct.calcolatori.schema import schema_calcolatore
from pct.strumenti_legali import GestioneStrumentiLegali


def test_ogni_caso_di_collaudo_coincide_con_la_norma():
    falliti = {tool: motivi for tool, motivi in collauda(GestioneStrumentiLegali()).items() if motivi}
    assert falliti == {}


def test_i_casi_e_i_sinonimi_riguardano_strumenti_esistenti():
    assert set(CASI) <= set(TOOL_METHODS)
    assert set(SINONIMI) <= set(TOOL_METHODS)
    for tool, casi in CASI.items():
        assert schema_calcolatore(tool), tool
        for caso in casi:
            assert caso.norma and caso.verificato_il and caso.attesi, (tool, caso.descrizione)


def test_interessi_legali_dalla_domanda_con_dettaglio_e_fonti():
    esito = risposta_certa("Calcola gli interessi legali su 10.000 euro dal 31/12/2023 al 31/12/2025")
    assert esito is not None and esito.tipo == "calcolatore:interessi"
    assert "€ 450,00" in esito.testo and "2,5%" in esito.testo and "€ 250,00" in esito.testo
    assert "Regime: **legali**" not in esito.testo
    assert esito.fonti


def test_dato_mancante_si_chiede_invece_di_supporlo():
    esito = risposta_certa("quanto sono gli interessi legali su un capitale di 5.000 euro?")
    assert esito is not None and esito.tipo == "calcolatore_dati_mancanti:interessi"
    assert "€" not in esito.testo.split("mi manca")[0]


def test_strumento_non_collaudato_non_da_numeri(monkeypatch):
    import lex.calcoli_certi as calcoli

    monkeypatch.setattr(calcoli, "_collaudati", lambda gestore: frozenset())
    esito = risposta_calcolatore("calcola gli interessi legali su 10.000 euro dal 01/01/2024 al 31/12/2024", GestioneStrumentiLegali)
    assert esito is not None and esito.tipo == "calcolatore_non_collaudato:interessi"
    assert "250" not in esito.testo and "/strumenti-legali/?tool=interessi" in esito.testo


@pytest.mark.parametrize("domanda", ["cosa prevede l'art. 1284 c.c.?", "spiegami gli interessi legali", "buongiorno"])
def test_senza_richiesta_di_calcolo_non_si_sceglie_un_calcolatore(domanda):
    titoli = {voce["id"]: voce["title"] for voce in GestioneStrumentiLegali.catalogo_moduli()}
    assert scegli_strumento(domanda, titoli) == ""


def test_il_regime_degli_interessi_non_indicato_si_chiede_non_si_suppone():
    """Collaudo in chat del 06/12/2026: il regime non riconosciuto ricadeva sulla prima opzione (interessi legali) anche
    quando la domanda chiedeva gli interessi del d.lgs. 231/2002. Ora il regime è una scelta decisiva: senza un nome o un
    sinonimo univoco resta fra le incerte e Lex lo chiede."""
    campi = schema_calcolatore("interessi")["campi"]
    dati = estrai("calcola gli interessi su 1.000 euro dal 01/01/2025 al 31/12/2025", campi)
    assert "int_tipo" not in dati.valori and dati.incerte and dati.incerte[0][0] == "int_tipo"
    assert dati.valori["int_capitale"] == "1000"
    assert dati.valori["int_data_inizio"] == "2025-01-01" and dati.valori["int_data_fine"] == "2025-12-31"
    assert not any("Regime" in i for i in dati.ipotesi)
    mora = estrai("calcola gli interessi di mora commerciale su 1.000 euro dal 01/01/2025 al 31/12/2025", campi)
    assert mora.valori["int_tipo"] == "mora_commerciale" and not mora.ipotesi and not mora.incerte
    legali = estrai("calcola gli interessi legali su 1.000 euro dal 01/01/2025 al 31/12/2025", campi)
    assert legali.valori["int_tipo"] == "legali" and not legali.incerte


def test_le_altre_scelte_non_indicate_restano_ipotesi_dichiarate():
    campi = schema_calcolatore("contributo_unificato")["campi"]
    dati = estrai("calcola il contributo unificato per una causa di valore 30.000 euro", campi)
    assert dati.valori["cu_grado"] == "primo_grado" and any("Grado" in i for i in dati.ipotesi) and not dati.incerte


def test_valori_in_formato_italiano():
    assert valore_leggibile("total_interest", 1234.5) == "€ 1.234,50"
    assert valore_leggibile("rate", 2.5) == "2,5%"
    assert valore_leggibile("start_date", "2024-01-31") == "31/01/2024"
    assert valore_leggibile("days", 366) == "366"
    assert valore_leggibile("totale_minuti", 151) == "151"
    assert valore_leggibile("spese_generali_percent", 15) == "15%"
    assert valore_leggibile("tariffa_oraria", 250) == "€ 250,00"


def test_date_eta_punti_e_giorni_nominati_vanno_al_campo_giusto():
    campi = schema_calcolatore("danno_biologico")["campi"]
    dati = estrai(
        "calcola il danno biologico: 10 punti, eta 30 anni, liquidazione 31/10/2026, sinistro del 05/03/2025, "
        "20 giorni di inabilita totale e 40 giorni di inabilita parziale",
        campi,
    )
    assert dati.valori["db_data_sinistro"] == "2025-03-05" and dati.valori["db_data_liquidazione"] == "2026-10-31"
    assert dati.valori["db_eta"] == "30" and dati.valori["db_perc_ip"] == "10"
    assert dati.valori["db_giorni_itt"] == "20" and dati.valori["db_giorni_itp"] == "40"


def test_numero_ambiguo_resta_al_calcolatore():
    campi = schema_calcolatore("danno_biologico")["campi"]
    dati = estrai("calcola il danno biologico, eta 30 o eta 40, 10 punti, 15 giorni", campi)
    assert "db_eta" not in dati.valori
    assert "db_giorni_itt" not in dati.valori and "db_giorni_itp" not in dati.valori


def test_lex_calcola_il_danno_biologico_con_la_tavola_vigente():
    esito = risposta_calcolatore(
        "calcola il danno biologico: persona di 7 anni di eta, 10 punti, sinistro 01/06/2026, liquidazione al 31/10/2026",
        GestioneStrumentiLegali,
    )
    assert esito is not None and esito.tipo == "calcolatore:danno_biologico"
    # cella dell'allegato II del D.M. 28/09/2026 (10 punti, 7 anni) e tabella 2.A
    assert "€ 26.468,00" in esito.testo and "Totale: **€ 32.026,00**" in esito.testo
    assert esito.testo.index("Totale") < esito.testo.index("Età")


def test_mesi_iniziale_e_finale_dalla_domanda():
    campi = schema_calcolatore("rivalutazione_istat")["campi"]
    dati = estrai("rivaluta 1.000 euro da gennaio 2020 a 01/2025", campi)
    assert (dati.valori["riv_anno_base"], dati.valori["riv_mese_base"]) == ("2020", "1")
    assert (dati.valori["riv_anno_fine"], dati.valori["riv_mese_fine"]) == ("2025", "1")
    assert "riv_mese_base" not in estrai("rivaluta 1.000 euro da gennaio 2020", campi).valori


def test_lex_calcola_il_credito_di_valore_con_gli_interessi_compensativi():
    esito = risposta_calcolatore(
        "calcola rivalutazione e interessi compensativi sul credito di valore di 10.000 euro "
        "da gennaio 2024 a gennaio 2025",
        GestioneStrumentiLegali,
    )
    assert esito is not None and esito.tipo == "calcolatore:maggior_danno"
    assert "€ 10.130,00" in esito.testo and "1224" in esito.testo


def test_lex_calcola_la_revoca_delle_dimissioni_dalla_domanda():
    from lex.risposte_certe import risposta_certa

    esito = risposta_certa("Calcola il termine per revocare le dimissioni telematiche trasmesse il 16/11/2026.")
    assert esito is not None
    assert esito.tipo == "calcolatore:revoca_dimissioni"
    assert "23/11/2026" in esito.testo


def test_lex_distingue_deposito_del_ricorso_e_impugnazione():
    from lex.risposte_certe import risposta_certa

    esito = risposta_certa("Entro quando deposito il ricorso per cassazione notificato il 05/11/2026?")
    assert esito is not None
    assert esito.tipo == "calcolatore:deposito_ricorso_cassazione"
    assert "25/11/2026" in esito.testo


@pytest.mark.parametrize("domanda", [
    "Entro quando deposito il controricorso in Cassazione per ricorso notificato il 05/11/2026?",
    "Entro quando deposito il controricorso al ricorso per Cassazione notificato il 05/11/2026?",
    "Il ricorso civile è stato notificato alla mia assistita il 05/11/2026. Entro quando va depositato il controricorso?",
])
def test_lex_distingue_controricorso_da_ricorso_e_deposito(domanda):
    esito = risposta_certa(domanda)
    assert esito is not None
    assert esito.tipo == "calcolatore:controricorso_cassazione"
    assert "15/12/2026" in esito.testo
    assert "370" in esito.testo


def test_lex_chiarisce_il_regime_della_garanzia():
    from lex.risposte_certe import risposta_certa

    esito = risposta_certa("Calcola la decadenza dell'azione di garanzia per vizi, consegna il 10/03/2026.")
    assert esito is not None
    assert esito.tipo == "calcolatore_dati_mancanti:garanzia_vizi_vendita"

@pytest.mark.parametrize("domanda", [
    "Sentenza civile del 05/11/2026. Entro quando propongo appello?",
    "Sentenza civile pubblicata il 02/11/2026; il 05/11/2026 ho ricevuto una PEC. Qual è la scadenza per ricorso in Cassazione?",
])
def test_termine_impugnazione_non_usa_date_senza_evento_univoco(domanda):
    risposta = risposta_certa(domanda)
    assert risposta is not None
    assert risposta.tipo == "impugnazione_data_da_chiarire"
    assert "Quale data indica la notificazione" in risposta.testo
    assert "Scadenza" not in risposta.testo

@pytest.mark.parametrize(("domanda", "strumento", "scadenza"), [
    ("Ho trasmesso le dimissioni telematiche lunedì 23/11/2026 in un rapporto privato ordinario. "
     "Ultimo giorno per revocarle?", "revoca_dimissioni", "30/11/2026"),
    ("La macchina è stata acquistata per l'attività da un'altra impresa. È stata consegnata il 09/11/2026; "
     "il vizio è stato scoperto il 16/11/2026. Entro quando denunciare in via ordinaria?",
     "garanzia_vizi_vendita", "24/11/2026"),
])
def test_lex_collega_date_a_eventi_espressi_in_linguaggio_naturale(domanda, strumento, scadenza):
    risposta = risposta_certa(domanda)
    assert risposta is not None
    assert risposta.tipo == "calcolatore:" + strumento
    assert scadenza in risposta.testo


def test_confronto_contributo_civile_precede_il_rito_di_cassazione():
    from lex.harness.http import payload_harness

    payload = payload_harness(
        "Per una controversia civile ordinaria di valore 42.350 euro, confronta il contributo "
        "unificato per il primo grado, l’appello e il ricorso per cassazione."
    )
    assert payload["lex_harness"]["rule"] == "contributo_unificato"
    for importo in ("518,00", "777,00", "1.036,00"):
        assert importo in str(payload)


def test_riparto_con_coniuge_e_figli_non_diventa_azione_di_riduzione():
    from lex.harness.http import payload_harness

    payload = payload_harness(
        "Successione legittima: il defunto lascia coniuge e due figli, senza testamento. "
        "Asse ereditario netto 180.000 euro. Indica per ciascuno quota e importo e distingui il diritto di abitazione."
    )
    assert payload["lex_harness"]["rule"] == "successione_legittima"
    assert "60.000,00" in str(payload)
    assert "Art. 540 c.c." in str(payload)


def test_scorporo_iva_dalla_domanda_della_chat():
    esito = risposta_certa("Scorpora IVA al 22% da un totale IVA inclusa di 1220 euro. Indica imponibile e IVA.")
    assert esito.tipo == "calcolatore:scorporo_iva"
    assert "1.000,00" in esito.testo
    assert "220,00" in esito.testo


def test_scorporo_iva_chiede_aliquota_se_manca():
    esito = risposta_certa("Scorpora IVA da 1220 euro.")
    assert esito.tipo == "calcolatore_dati_mancanti:scorporo_iva"


@pytest.mark.parametrize(("domanda", "tipo"), [
    ("Conta i giorni tra il 01/01/2026 e il 01/02/2026.", "calcolatore:conta_giorni"),
    ("Conta i giorni tra il 31/02/2026 e il 01/03/2026.", "calcolatore_dati_mancanti:conta_giorni"),
])
def test_conteggio_giorni_in_chat(domanda, tipo):
    esito = risposta_certa(domanda)
    assert esito.tipo == tipo
    if tipo == "calcolatore:conta_giorni":
        assert "Giorni: **31**" in esito.testo
        assert "Giorni contando entrambe le date: **32**" in esito.testo


@pytest.mark.parametrize(("domanda", "quota"), [
    ("Calcola il 15% di 200 euro.", "30,00"),
    ("Quanto fa il 2,5 per cento di € 2.400?", "60,00"),
])
def test_percentuale_di_un_importo_in_chat(domanda, quota):
    esito = risposta_certa(domanda)
    assert esito.tipo == "calcolatore:percentuali"
    assert f"Quota: **€ {quota}**" in esito.testo


@pytest.mark.parametrize(("relazione", "grado"), [("zio e nipote", 3), ("nonna e nipote", 2)])
def test_parentela_tipica_non_chiede_il_computo_manuale(relazione, grado):
    esito = risposta_certa(f"Calcola il grado di parentela tra {relazione}.")
    assert esito.tipo == "calcolatore:grado_parentela"
    assert f"Grado: **{grado}**" in esito.testo


def test_riesame_della_custodia_eseguita_in_carcere():
    esito = risposta_certa(
        "Calcola il termine per proporre riesame della custodia cautelare in carcere eseguita il 05/11/2026."
    )
    assert esito.tipo == "calcolatore:custodia_cautelare"
    assert "Riesame entra: **16/11/2026**" in esito.testo


def test_compenso_a_tempo_distingue_durata_dalla_soglia():
    esito = risposta_certa(
        "Calcola il compenso a tempo a 250 euro all’ora per 2 ore e 31 minuti, "
        "contando un’ora intera per la frazione oltre 30 minuti. Aggiungi il 15% di spese generali."
    )
    assert esito.tipo == "calcolatore:compenso_a_tempo"
    assert "€ 750,00" in esito.testo
    assert "€ 862,50" in esito.testo


def test_vacazioni_ctu_senza_accessori_dalla_chat():
    esito = risposta_certa("Calcola il compenso del CTU per 3 vacazioni, senza spese, IVA o contributi.")
    assert esito.tipo == "calcolatore:ctu"
    assert "€ 44,04" in esito.testo


def test_rivalutazione_foi_non_devia_sulla_locazione():
    from lex.harness.http import payload_harness

    domanda = (
        "Calcola la rivalutazione ISTAT con indice FOI su 10000 euro da aprile 2024 ad aprile 2025. "
        "Indica gli indici di partenza e arrivo."
    )
    esito = risposta_certa(domanda)
    payload = payload_harness(domanda, risposta_certa=lambda q: risposta_certa(q).testo)
    assert payload["lex_harness"]["rule"] == "motori_certi"
    assert "Indice base: **119,3**" in esito.testo
    assert "Indice fine: **121,3**" in esito.testo
    assert "€ 10.170,00" in esito.testo


def test_simulazione_pignoramento_stipendio_dalla_chat():
    esito = risposta_certa(
        "Simula il pignoramento ordinario presso il datore di lavoro di uno stipendio netto mensile "
        "di 1800 euro, senza altri pignoramenti o cessioni. Indica la quota mensile."
    )
    assert esito.tipo == "calcolatore:pignoramento"
    assert "Quota massima: **€ 360,00**" in esito.testo


def test_riparto_millesimale_dalla_chat_distingue_pesi_e_importi():
    esito = risposta_certa(
        "Calcola il riparto delle spese condominiali di 1000 euro per millesimi: "
        "A: 120; B: 250; C: 630. Indica gli importi."
    )
    assert esito.tipo == "calcolatore:riparto_spese"
    assert "Nome A, Quota 120, Incidenza 12%, Importo € 120,00" in esito.testo
    assert "Nome C, Quota 630, Incidenza 63%, Importo € 630,00" in esito.testo

def test_le_sillabe_e_le_date_non_scelgono_le_opzioni_si_no():
    campi = [{"name": "ergastolo", "label": "Ergastolo", "type": "select",
              "options": [{"value": "0", "label": "No"}, {"value": "1", "label": "Sì"}]}]
    dati = estrai("Fatto del 01/06/2020, senza sospensioni.", campi)
    assert dati.valori["ergastolo"] == "0"
    assert dati.ipotesi == ["Ergastolo: No"]
    esplicito = estrai("Ergastolo: sì.", campi)
    assert esplicito.valori["ergastolo"] == "1"
    assert esplicito.ipotesi == []


@pytest.mark.parametrize(("domanda", "strumento", "risultato"), [
    ("Mostra la tabella dei tassi di interesse legale per il 2025", "tabella_tassi", "Interesse legale 2025"),
    ("Mostra la tabella degli indici ISTAT FOI di gennaio 2025", "tabella_istat", "Mese 1, Indice 120,9"),
    ("Calcola il danno da perdita parentale: genitore, vittima di 38 anni, superstite di 60 anni, "
     "conviventi, 1 altri superstiti, relazione molto intensa", "danno_parentale", "Punti totali: **94**"),
    ("Calcola il mantenimento dei figli: redditi mensili netti A 2.400 euro, B 1.600 euro; "
     "spese ordinarie mensili del figlio pagate da A 200 euro, da B 300 euro", "assegno_mantenimento",
     "Quota reddituale A percentuale: **60%**"),
    ("Calcola la lite temeraria: compenso difensivo ipotizzato 4.000 euro; danno documentato 500 euro; "
     "voce: spese di trasferimento; prova: ricevuta; nesso: udienza", "lite_temeraria",
     "Importo danni inclusi documentati: **€ 500,00**"),
    ("Calcola l’improcedibilità in appello: fatto del 12/03/2022, sentenza del 06/04/2025 con motivazione "
     "contestuale, impugnazione del 12/04/2025, senza proroghe o sospensioni", "improcedibilita_penale", "24 mesi"),
    ("Calcola l’indennità di licenziamento per mancato preavviso di 3 mensilità con retribuzione "
     "mensile di 2.000 euro", "indennita_licenziamento", "Importo: **€ 6.000,00**"),
    ("Calcola la durata massima della custodia cautelare per un delitto punito con massimo 5 anni di reclusione, "
     "custodia iniziata il 02/04/2025, fase indagini preliminari", "custodia_durata", "Scadenza fase: **02/07/2025**"),
    ("Calcola il termine per appello penale della sentenza con motivazione contestuale, "
     "pronunciata il 05/05/2025, con imputato presente", "termini_penali", "Scadenza: **20/05/2025**"),
])
def test_lex_risponde_con_i_dati_dei_calcolatori_specialistici(domanda, strumento, risultato):
    esito = risposta_certa(domanda)
    assert esito is not None and esito.tipo == f"calcolatore:{strumento}"
    assert f"/strumenti-legali/?tool={strumento}" in esito.testo
    assert risultato in esito.testo


@pytest.mark.parametrize(("strumento", "domanda", "campi", "incompleta"), [
    (
        "prestazione_occasionale",
        "Calcola il netto della prestazione occasionale di 400 euro con committente sostituto d'imposta",
        {"occ_compenso": 400, "occ_sostituto": "1"},
        "Calcola il netto della prestazione occasionale di 400 euro",
    ),
    (
        "imu",
        "Calcola l'IMU della seconda casa A/2 con rendita catastale di 450 euro, aliquota comunale del 1,06%, quota del 50%, per 8 mesi",
        {"imu_gruppo": "a_non_a10", "imu_rendita": 450, "imu_aliquota": "1.06", "imu_quota": "50",
         "imu_mesi": "8", "imu_abitazione_principale": "0"},
        "Calcola l'IMU della seconda casa A/2 con rendita catastale di 450 euro",
    ),
    (
        "imposte_successione",
        "Calcola l'imposta di successione con coniuge unico erede, quota netta di 1.200.000 euro, senza immobili",
        {"succ_quota": 1200000, "succ_rapporto": "coniuge_linea_retta", "succ_valore_immobili": "0"},
        "Calcola l'imposta di successione per un coniuge beneficiario",
    ),
    (
        "usufrutto",
        "Calcola l'usufrutto vitalizio e la nuda proprietà di un immobile di 170.000 euro, usufruttuario di 68 anni, quota del 50%",
        {"usu_valore_piena": 170000, "usu_eta": "68", "usu_quota_perc": 50},
        "Calcola l'usufrutto vitalizio e la nuda proprietà per un immobile di 170.000 euro",
    ),
    (
        "acconto_imposte",
        "Calcola l'acconto IRPEF per un contribuente non soggetto ISA con rigo differenza di 840 euro",
        {"acc_rigo_differenza": 840, "acc_imposta": "irpef", "acc_isa": "0"},
        "Calcola l'acconto IRPEF con rigo differenza di 840 euro",
    ),
    (
        "prescrizione_penale",
        "Calcola la prescrizione penale di un delitto con pena massima di 8 anni consumato il 16/09/2020 senza sospensioni o interruzioni",
        {"presc_data_fatto": "2020-09-16", "presc_massimo_edittale_anni": "8", "presc_ergastolo": "0",
         "presc_contravvenzione": "0", "presc_raddoppio": "0", "presc_giorni_sospensione": "0",
         "presc_coeff_interruzione": "1"},
        "Calcola la prescrizione penale di un delitto consumato il 16/09/2020",
    ),
    (
        "canone_locazione",
        "Calcola l'adeguamento del canone di locazione mensile di 850 euro al 75% da gennaio 2024 a gennaio 2025",
        {"loc_canone": 850, "loc_perc_adeguamento": 75, "loc_anno_base": "2024", "loc_mese_base": "1",
         "loc_anno_fine": "2025", "loc_mese_fine": "1"},
        "Calcola l'adeguamento del canone di locazione mensile di 850 euro da gennaio 2024 a gennaio 2025",
    ),
    (
        "onorari_forensi",
        "Calcola gli onorari forensi medi per una causa civile di 2800 euro davanti al giudice di pace, per tutte le fasi",
        {"onorari_valore": 2800, "onorari_materia": "CIVILE_COGN", "onorari_grado": "GIUDICE_DI_PACE",
         "onorari_complessita": "media", "onorari_includi_spese_generali": "1"},
        "Calcola gli onorari forensi medi per una causa civile davanti al giudice di pace, per tutte le fasi",
    ),
    (
        "patrocinio_spese_stato",
        "Verifica il patrocinio a spese dello Stato per reddito imponibile di 8000 euro nel processo civile al 31/01/2026 "
        "senza familiari conviventi",
        {"pat_processo": "civile", "pat_reddito_richiedente": 8000, "pat_redditi_conviventi": "0",
         "pat_familiari_conviventi": "0", "pat_data_riferimento": "2026-01-31"},
        "Verifica il patrocinio a spese dello Stato per reddito imponibile di 8000 euro nel processo civile",
    ),
    (
        "taeg",
        "Calcola il TAEG di un finanziamento da 12000 euro al TAN del 6%, in un anno con 12 rate mensili, "
        "senza spese iniziali, periodiche o per rata",
        {"taeg_capitale": 12000, "taeg_tan": "6", "taeg_durata_anni": 1, "taeg_rate_anno": 12,
         "taeg_spese_iniziali": 0, "taeg_spese_rata": 0, "taeg_spese_annue": 0},
        "Calcola il TAEG di un finanziamento da 12000 euro al TAN del 6%, in un anno con 10 rate mensili, "
        "senza spese iniziali, periodiche o per rata",
    ),
], ids=["occasionale", "imu", "successione", "usufrutto", "acconto", "prescrizione",
        "canone", "onorari", "patrocinio", "taeg"])
def test_lex_dati_da_domanda_e_risultato_del_calcolatore_nativo(strumento, domanda, campi, incompleta):
    from lex.calcoli_certi.presentazione import righe_sintetiche

    gestore = GestioneStrumentiLegali()
    risultato = getattr(gestore, TOOL_METHODS[strumento])(campi)
    attese = [riga for riga in righe_sintetiche(risultato) if riga.strip()]
    assert attese
    esito = risposta_certa(domanda)
    assert esito is not None and esito.tipo == f"calcolatore:{strumento}"
    assert all(riga in esito.testo for riga in attese)
    mancano_dati = risposta_certa(incompleta)
    assert mancano_dati is not None and mancano_dati.tipo == f"calcolatore_dati_mancanti:{strumento}"
