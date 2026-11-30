"""Contratto di input dei calcolatori modulari, dichiarato una volta sola.

Ogni voce descrive i campi che ``calcola()`` legge dal payload: nome, etichetta
in italiano, tipo di controllo e opzioni ammesse. La dichiarazione vive accanto
ai calcolatori perché è parte del loro contratto, non una scelta grafica: la
shell React la usa per costruire il modulo e il backend la usa per sapere quali
strumenti sa già rendere nel percorso React.
"""
from __future__ import annotations

from typing import Any, Dict, List

from pct.normative_tables import USURA_CATEGORIE_ETICHETTE

CampoSchema = Dict[str, Any]


def _numero(nome: str, etichetta: str, *, minimo: float = 0, passo: str = "0.01", aiuto: str = "") -> CampoSchema:
    return {"name": nome, "label": etichetta, "type": "number", "min": minimo, "step": passo, "help": aiuto}


def _intero(nome: str, etichetta: str, *, minimo: int = 0, massimo: int | None = None, aiuto: str = "") -> CampoSchema:
    campo: CampoSchema = {"name": nome, "label": etichetta, "type": "number", "min": minimo, "step": "1", "help": aiuto}
    if massimo is not None:
        campo["max"] = massimo
    return campo


def _scelta(nome: str, etichetta: str, opzioni: List[tuple[str, str]], *, aiuto: str = "") -> CampoSchema:
    return {
        "name": nome,
        "label": etichetta,
        "type": "select",
        "options": [{"value": valore, "label": testo} for valore, testo in opzioni],
        "help": aiuto,
    }


def _si_no(nome: str, etichetta: str, *, aiuto: str = "") -> CampoSchema:
    return _scelta(nome, etichetta, [("0", "No"), ("1", "Sì")], aiuto=aiuto)


def _quando(campo: CampoSchema, controllo: str, *valori: str) -> CampoSchema:
    """Il campo si mostra solo quando ``controllo`` ha uno dei valori indicati (vuoto = primo valore)."""
    return {**campo, "quando": {"campo": controllo, "valori": list(valori)}}


def _data(nome: str, etichetta: str, *, aiuto: str = "") -> CampoSchema:
    return {"name": nome, "label": etichetta, "type": "date", "help": aiuto}


def _testo(nome: str, etichetta: str, *, aiuto: str = "") -> CampoSchema:
    return {"name": nome, "label": etichetta, "type": "text", "help": aiuto}


def _righe(nome: str, etichetta: str, *, aiuto: str = "") -> CampoSchema:
    """Testo su più righe: una riga per voce, celle separate da «;»."""
    return {"name": nome, "label": etichetta, "type": "textarea", "help": aiuto}


def _dinamico(nome: str, etichetta: str, sorgente: str, *, aiuto: str = "") -> CampoSchema:
    """Select le cui opzioni vivono già nel dominio e vanno risolte a runtime.

    Congelarle qui creerebbe un secondo elenco da tenere allineato: la voce
    dichiara solo il nome della sorgente (``options_from``) e il bridge React la
    risolve chiamando il gestore, così cataloghi come le materie del D.M.
    55/2014 o le categorie del contributo unificato restano una fonte sola.
    """

    return {"name": nome, "label": etichetta, "type": "select", "options_from": sorgente, "help": aiuto}


SCHEMI_CALCOLATORI: Dict[str, Dict[str, Any]] = {
    "uffici_competenti": {
        "azione": "Cerca uffici",
        "campi": [
            _testo("comune", "Comune", aiuto="Indica il Comune per trovare gli uffici giudiziari competenti."),
            _si_no(
                "includi_speciali",
                "Includi uffici specializzati",
                aiuto="Comprende anche gli uffici con competenza distrettuale o speciale.",
            ),
        ],
    },
    "pena_riti_alternativi": {
        "azione": "Calcola pena",
        "campi": [
            _intero("pena_anni", "Pena base — anni"),
            _intero("pena_mesi", "Mesi", massimo=11),
            _intero("pena_giorni", "Giorni", massimo=29),
            _scelta("pena_tipo_reato", "Tipo di reato", [("delitto", "Delitto"), ("contravvenzione", "Contravvenzione")]),
            _intero("pena_eta_imputato", "Età imputato", massimo=120, aiuto="Incide sui limiti della sospensione condizionale (art. 163 c.p.)."),
            _scelta(
                "pena_rito",
                "Rito",
                [
                    ("ordinario", "Rito ordinario"),
                    ("abbreviato", "Giudizio abbreviato (art. 442 c.p.p.)"),
                    ("patteggiamento", "Pena su richiesta (art. 444 c.p.p.)"),
                ],
            ),
            _scelta(
                "pena_frazione_patteggiamento",
                "Diminuzione concordata",
                [("un_terzo", "Un terzo (massima)"), ("un_quarto", "Un quarto"), ("un_quinto", "Un quinto")],
                aiuto="Rilevante solo con il patteggiamento.",
            ),
            _si_no("pena_attenuanti_generiche", "Attenuanti generiche (art. 62-bis c.p.)"),
            _intero("pena_reati_satellite", "Reati satellite"),
            _intero("pena_aumento_per_reato_giorni", "Aumento per reato (giorni)"),
            _si_no("pena_recidiva_reiterata", "Recidiva reiterata"),
            _si_no("pena_mancata_impugnazione", "Mancata impugnazione", aiuto="Ulteriore sesto ex art. 442, comma 2-bis, c.p.p."),
        ],
    },
    "indennita_mediazione": {
        "azione": "Calcola indennità",
        "campi": [
            _numero("med_valore", "Valore della lite"),
            _scelta("med_valore_tipo", "Tipo di valore", [("determinato", "Determinato"), ("indeterminabile", "Indeterminabile")]),
            _scelta(
                "med_regime",
                "Regime",
                [("volontaria", "Volontaria"), ("obbligatoria_demandata", "Obbligatoria o demandata")],
            ),
            _scelta(
                "med_esito",
                "Esito",
                [
                    ("primo_incontro_senza_accordo", "Primo incontro senza accordo"),
                    ("primo_incontro_con_accordo", "Primo incontro con accordo"),
                    ("incontri_successivi_senza_accordo", "Incontri successivi senza accordo"),
                    ("incontri_successivi_con_accordo", "Incontri successivi con accordo"),
                ],
            ),
            _si_no("med_art31", "Maggiorazione art. 31, comma 3"),
        ],
    },
    "quote_riserva": {
        "azione": "Calcola riserva",
        "campi": [
            _numero("ris_patrimonio", "Patrimonio relitto"),
            _numero("ris_debiti", "Debiti"),
            _numero("ris_donazioni", "Donazioni (donatum)"),
            _si_no("ris_coniuge", "Coniuge"),
            _intero("ris_figli", "Numero figli"),
            _si_no("ris_ascendenti", "Ascendenti"),
        ],
    },
    "usufrutto": {
        "azione": "Calcola valore",
        "campi": [
            _numero("usu_valore_piena", "Valore della piena proprietà"),
            _intero("usu_eta", "Età dell'usufruttuario", massimo=120),
            _numero("usu_quota_perc", "Quota in percentuale", passo="0.01", aiuto="Lasciare 100 per l'intera proprietà."),
        ],
    },
    "maggior_danno": {
        "azione": "Calcola maggior danno",
        "campi": [
            _numero("md_importo", "Importo del credito"),
            # Le basi sono quelle che il calcolatore implementa davvero: le due
            # voci precedenti («rivalutato», «nominale») non erano riconosciute e
            # rendevano lo strumento inutilizzabile dalla pagina React.
            # L'indice non e' una scelta: l'art. 1224, comma 2, c.c. si misura sul
            # FOI, e il calcolatore lo impone.
            _scelta("md_base_interessi", "Base degli interessi", [
                ("rivalutato_annuale", "Capitale rivalutato anno per anno (Cass. S.U. 1712/1995)"),
                ("semisomma", "Semisomma tra capitale originario e capitale rivalutato"),
                ("originario", "Capitale originario"),
            ]),
            _intero("md_anno_base", "Anno iniziale", minimo=1947),
            _intero("md_mese_base", "Mese iniziale", minimo=1, massimo=12),
            _intero("md_anno_fine", "Anno finale", minimo=1947),
            _intero("md_mese_fine", "Mese finale", minimo=1, massimo=12),
        ],
    },
    "interessi_acconti": {
        "azione": "Calcola interessi",
        "campi": [
            _scelta("acc_tipo", "Tipo di interessi", [("legali", "Legali"), ("mora_commerciale", "Mora commerciale"), ("legali_1284_4", "Dalla domanda giudiziale: saggio D.Lgs. 231/2002 (art. 1284, c. 4, c.c.)")], aiuto="Con l'art. 1284, c. 4, la data iniziale è quella della domanda giudiziale."),
            _numero("acc_capitale", "Capitale"),
            _data("acc_data_inizio", "Data iniziale"),
            _data("acc_data_fine", "Data finale"),
            _righe("acc_acconti", "Acconti", aiuto="Una riga per acconto: data e importo, ad esempio 12/03/2025 1500,00"),
        ],
    },
    "assegno_mantenimento": {
        "azione": "Prepara la stima motivata",
        "campi": [
            _scelta("man_percorso", "Percorso", [
                ("figli", "Mantenimento dei figli (art. 337-ter c.c.)"),
                ("separazione", "Coniuge nella separazione (art. 156 c.c.)"),
                ("divorzio", "Assegno divorzile (art. 5, c. 6, L. 898/1970)"),
            ]),
            _quando(_numero("mf_reddito_a", "Reddito netto mensile del genitore A (con le entrate ricorrenti)"), "man_percorso", "figli"),
            _quando(_numero("mf_reddito_b", "Reddito netto mensile del genitore B (con le entrate ricorrenti)"), "man_percorso", "figli"),
            _quando(_righe("mf_voci", "Bilancio del figlio, una voce per riga",
                           aiuto="descrizione; importo o intervallo (es. 800-1000); ordinaria o straordinaria; A, B o entrambi; documento"),
                    "man_percorso", "figli"),
            _quando(_numero("mf_assegno_unico", "Assegno unico mensile (registrato a parte)"), "man_percorso", "figli"),
            _quando(_scelta("mf_assegno_unico_percettore", "Chi percepisce l'assegno unico", [("", "Non indicato"), ("A", "Genitore A"), ("B", "Genitore B")]), "man_percorso", "figli"),
            _quando(_testo("mf_patrimonio", "Patrimonio e disponibilità abitative (descrizione, senza redditi presunti)"), "man_percorso", "figli"),
            _quando(_testo("mf_val_permanenza", "Valutazione: tempi di permanenza presso ciascun genitore"), "man_percorso", "figli"),
            _quando(_testo("mf_val_abitazione", "Valutazione: situazione abitativa"), "man_percorso", "figli"),
            _quando(_testo("mf_val_cura", "Valutazione: compiti domestici e di cura"), "man_percorso", "figli"),
            _quando(_testo("mf_val_esigenze", "Valutazione: esigenze attuali e specifiche del figlio"), "man_percorso", "figli"),
            _quando(_testo("mf_val_tenore", "Valutazione: tenore di vita in costanza di convivenza"), "man_percorso", "figli"),
            _quando(_si_no("mf_validata", "Proposta validata dall'avvocato"), "man_percorso", "figli"),
            _quando(_testo("mf_motivazione", "Motivazione dell'avvocato"), "man_percorso", "figli"),
            _quando(_scelta("mc_addebito", "Separazione addebitabile al richiedente", [("da_accertare", "Da accertare"), ("no", "No"), ("si", "Sì")]), "man_percorso", "separazione"),
            _quando(_testo("mc_fabbisogno", "Fabbisogno mensile assunto nel modello (importo o intervallo)",
                           aiuto="Ricostruito sul tenore di vita (separazione) o sui mezzi adeguati (divorzio); es. 1300-1500"),
                    "man_percorso", "separazione", "divorzio"),
            _quando(_numero("mc_risorse_richiedente", "Risorse mensili del richiedente"), "man_percorso", "separazione", "divorzio"),
            _quando(_numero("mc_reddito_altro", "Reddito mensile dell'altro coniuge"), "man_percorso", "separazione", "divorzio"),
            _quando(_testo("mc_val_tenore", "Valutazione: tenore di vita matrimoniale e prova"), "man_percorso", "separazione"),
            _quando(_testo("mc_val_capacita", "Valutazione: capacità lavorativa del richiedente"), "man_percorso", "separazione"),
            _quando(_testo("mc_val_circostanze", "Valutazione: altre circostanze e redditi dell'obbligato"), "man_percorso", "separazione"),
            _quando(_intero("mc_durata_matrimonio", "Durata del matrimonio in anni (registrata, senza coefficiente)"), "man_percorso", "divorzio"),
            _quando(_testo("mc_val_condizioni", "Valutazione: condizioni dei coniugi ed età"), "man_percorso", "divorzio"),
            _quando(_testo("mc_val_contributo", "Valutazione: contributo alla famiglia e al patrimonio"), "man_percorso", "divorzio"),
            _quando(_testo("mc_val_prospettive", "Valutazione: prospettive reddituali e rinunce professionali"), "man_percorso", "divorzio"),
            _quando(_testo("mc_val_ragioni", "Valutazione: ragioni della decisione"), "man_percorso", "divorzio"),
            _quando(_righe("mc_compensative", "Componente compensativa, una voce per riga",
                           aiuto="descrizione; importo mensile proposto o intervallo; prova"), "man_percorso", "divorzio"),
            _quando(_si_no("mc_validata", "Proposta validata dall'avvocato"), "man_percorso", "separazione", "divorzio"),
            _quando(_testo("mc_motivazione", "Motivazione dell'avvocato"), "man_percorso", "separazione", "divorzio"),
        ],
    },
    "danno_parentale": {
        "azione": "Calcola danno",
        "campi": [
            _scelta(
                "dp_categoria",
                "Rapporto con la vittima",
                [
                    ("nucleo_primario", "Genitore, figlio, coniuge, unito civilmente o convivente"),
                    ("fratello_nipote", "Fratello, sorella, nonno o nipote"),
                ],
                aiuto="Le due tabelle milanesi hanno valore punto, punti attribuibili e tetto diversi.",
            ),
            _intero("dp_eta_vittima", "Età della vittima primaria", massimo=120),
            _intero("dp_eta_congiunto", "Età del congiunto superstite", massimo=120),
            _scelta(
                "dp_convivenza",
                "Convivenza",
                [
                    ("convivenza", "Conviventi"),
                    ("convivenza_oltre_30_anni", "Conviventi da oltre 30 anni (solo fratelli e nipoti)"),
                    ("convivenza_oltre_40_anni", "Conviventi da oltre 40 anni (solo fratelli e nipoti)"),
                    ("stesso_stabile", "Stesso stabile o complesso condominiale"),
                    ("nessuna", "Nessuna convivenza"),
                ],
            ),
            _intero(
                "dp_superstiti",
                "Altri congiunti superstiti",
                massimo=20,
                aiuto="Parametro D: 0 superstiti valgono il punteggio pieno, oltre tre non danno punti.",
            ),
            _scelta(
                "dp_qualita_relazione",
                "Qualità e intensità della relazione",
                [
                    ("massima", "Massima — relazione quotidiana e dipendenza"),
                    ("molto_intensa", "Molto intensa — condivisione giornaliera"),
                    ("intensa", "Intensa — condivisione abituale"),
                    ("ordinaria", "Sporadica — frequentazione e condivisione occasionali"),
                    ("debole", "Debole — contatti rari"),
                    ("assente", "Assente o conflittuale"),
                ],
                aiuto="Parametro E, rimesso all'apprezzamento del giudice fino al massimo dei punti.",
            ),
        ],
    },
    "consenso_informato": {
        "azione": "Calcola danno",
        "campi": [
            _scelta(
                "ci_fascia",
                "Gravità della lesione del diritto",
                [
                    ("lieve", "Lieve — 1.162 / 4.649 €"),
                    ("media", "Media — 4.650 / 10.460 €"),
                    ("grave", "Grave — 10.461 / 23.245 €"),
                    ("eccezionale", "Eccezionale — oltre 23.246 €"),
                ],
                aiuto="Le quattro fasce dell'Osservatorio di Milano su un campione di 102 sentenze.",
            ),
            _numero(
                "ci_posizione",
                "Posizione nella fascia %",
                aiuto="0 sul minimo della fascia, 100 sul massimo.",
            ),
            _numero(
                "ci_importo_eccezionale",
                "Importo per la fascia eccezionale",
                aiuto="Solo per la fascia eccezionale, che non ha tetto tabellare.",
            ),
            _si_no("ci_trattamento_estetico", "Trattamento di tipo estetico"),
        ],
    },
    "diffamazione": {
        "azione": "Calcola danno",
        "campi": [
            _scelta(
                "df_fascia",
                "Gravità della diffamazione",
                [
                    ("tenue", "Tenue — 1.175 / 11.750 €"),
                    ("modesta", "Modesta — 11.750 / 23.498 €"),
                    ("media", "Media — 23.498 / 35.247 €"),
                    ("elevata", "Elevata — 35.247 / 58.745 €"),
                    ("eccezionale", "Eccezionale — oltre 58.745 €"),
                ],
                aiuto="Le cinque fasce dell'Osservatorio di Milano su 89 sentenze.",
            ),
            _numero("df_posizione", "Posizione nella fascia %", aiuto="0 sul minimo della fascia, 100 sul massimo."),
            _numero(
                "df_importo_eccezionale",
                "Importo per la fascia eccezionale",
                aiuto="Solo per la fascia eccezionale, che non ha tetto tabellare.",
            ),
            _si_no(
                "df_riparazione",
                "Calcola la riparazione pecuniaria",
                aiuto="Art. 12 L. 47/1948: da un ottavo a un terzo del danno liquidato.",
            ),
        ],
    },
    "capitalizzazione_rendita": {
        "azione": "Calcola capitale",
        "campi": [
            _scelta("cr_sesso", "Sesso del danneggiato", [("maschi", "Uomo"), ("femmine", "Donna")],
                    aiuto="La tabella è distinta perché cambia la sopravvivenza attesa."),
            _intero("cr_eta", "Età del danneggiato", massimo=100),
            _numero("cr_reddito", "Reddito annuo perduto"),
            _intero(
                "cr_eta_finale",
                "Età finale del periodo",
                massimo=110,
                aiuto="Per esempio l'età pensionabile o quella della presumibile indipendenza economica.",
            ),
            _intero("cr_anni", "Anni di perdita", aiuto="Da compilare solo se non si indica l'età finale."),
            _numero(
                "cr_quota_perc",
                "Quota da risarcire %",
                aiuto="Percentuale di invalidità lavorativa o quota di sostegno perduta. Vuoto significa 100%.",
            ),
        ],
    },
    "lite_temeraria": {
        "azione": "Prepara il prospetto",
        "campi": [
            _scelta("lt_presupposti", "Presupposti dell'abuso (non la sola soccombenza)", [
                ("da_verificare", "Da verificare"), ("sussistono", "Sussistono (mala fede o colpa grave)"), ("non_sussistono", "Non sussistono"),
            ]),
            _data("lt_data_instaurazione", "Data di instaurazione del procedimento", aiuto="Per il comma 4: procedimenti instaurati dopo il 28/02/2023."),
            _scelta("lt_metodo", "Metodo per il comma 3", [("osservatorio_milano_2024", "Osservatorio di Milano 2024 (compenso × 0,5 / 1 / 1,5)"), ("nessuno", "Nessuna stima del comma 3")]),
            _numero("lt_compenso", "Compenso difensivo di riferimento",
                    aiuto="Solo il compenso di avvocato, senza rimborso forfettario e accessori."),
            _scelta("lt_compenso_origine", "Origine del compenso", [("liquidato", "Liquidato nel provvedimento"), ("ipotizzato", "Ipotizzato per la simulazione")]),
            _intero("lt_parti", "Parti vittoriose abusate", minimo=1),
            _si_no("lt_valore_elevato", "Indice: valore della causa"),
            _si_no("lt_processo_lungo", "Indice: durata del processo"),
            _si_no("lt_piu_parti", "Indice: più parti vittoriose abusate"),
            _si_no("lt_dolo", "Indice: intensità dell'elemento soggettivo"),
            _si_no("lt_affaticamento", "Indice: affaticamento della parte abusata"),
            _scelta("lt_scenario", "Scenario scelto dall'avvocato", [("", "Non scelto"), ("ridotto", "Ridotto (× 0,5)"), ("base", "Base (× 1)"), ("elevato", "Elevato (× 1,5)")]),
            _righe("lt_danni", "Danni dei commi 1 e 2, una voce per riga",
                   aiuto="descrizione; importo o «non quantificabile»; metodo; prova; collegamento con la condotta; incluso, escluso o da verificare"),
            _si_no("lt_validata", "Proposta validata dall'avvocato"),
            _testo("lt_motivazione", "Motivazione dell'avvocato"),
        ],
    },
    "danno_premorienza": {
        "azione": "Calcola danno",
        "campi": [
            _intero("pm_perc_ip", "Invalidità permanente %", minimo=1, massimo=100),
            _data("pm_data_lesione", "Data dell'evento lesivo"),
            _data("pm_data_decesso", "Data del decesso"),
            _intero(
                "pm_anni",
                "Anni di sopravvivenza",
                aiuto="Da compilare solo se non si indicano le due date. Ogni anno iniziato conta per intero.",
            ),
            _numero("pm_personalizzazione", "Personalizzazione %"),
        ],
    },
    "danno_terminale": {
        "azione": "Calcola danno",
        "campi": [
            _data("dt_data_lesione", "Data delle lesioni"),
            _data("dt_data_decesso", "Data del decesso"),
            _intero("dt_giorni", "Giorni di sopravvivenza", aiuto="Da compilare solo se non si indicano le due date."),
            _numero(
                "dt_importo_primi_tre",
                "Importo equitativo per i primi tre giorni",
                aiuto="Vuoto significa il massimo tabellare. Non è personalizzabile.",
            ),
            _numero("dt_personalizzazione", "Personalizzazione % (massimo sconvolgimento)"),
        ],
    },
    "crediti_lavoro": {
        "azione": "Calcola rivalutazione e interessi",
        "campi": [
            _numero("lav_importo", "Credito di lavoro maturato"),
            _data("lav_data_maturazione", "Maturazione del diritto", aiuto="Decorrenza imposta dall'art. 429, comma 3, c.p.c."),
            _data("lav_data_liquidazione", "Liquidazione o pagamento"),
            _scelta(
                "lav_regime",
                "Regime del rapporto",
                [("privato", "Lavoro privato"), ("pubblico", "Pubblico impiego")],
                aiuto="Nel pubblico impiego rivalutazione e interessi non sono cumulabili (art. 22, comma 36, L. 724/1994).",
            ),
            _scelta(
                "lav_tipo_indice",
                "Indice ISTAT",
                [("foi", "FOI (al netto dei tabacchi)")],
                aiuto="Art. 429, comma 3, c.p.c. e art. 150 disp. att. c.p.c. rinviano al FOI.",
            ),
            _scelta(
                "lav_base_interessi",
                "Base degli interessi",
                [
                    ("rivalutato_progressivo", "Capitale progressivamente rivalutato"),
                    ("semisomma", "Semisomma"),
                    ("originario", "Capitale originario"),
                ],
            ),
        ],
    },
    "contributo_unificato": {
        "azione": "Calcola contributo",
        "campi": [
            _dinamico("cu_categoria", "Tipologia di procedimento", "contributo_unificato_categorie"),
            _scelta("cu_grado", "Grado", [("primo_grado", "Primo grado"), ("appello", "Appello"), ("cassazione", "Cassazione")]),
            _dinamico("cu_valore_tipo", "Tipo di valore", "contributo_unificato_valore"),
            _numero("cu_valore", "Valore della causa"),
            _si_no("cu_anticipazione_forfettaria", "Anticipazione forfettaria"),
            _intero("cu_numero_parti_ricorrenti", "Parti ricorrenti", minimo=1),
            _si_no("cu_sezione_specializzata_impresa", "Sezione specializzata impresa"),
            _si_no("cu_dati_obbligatori_mancanti", "Dati obbligatori mancanti", aiuto="Comporta l'aumento ex art. 13, comma 3-bis, D.P.R. 115/2002."),
        ],
    },
    "interessi": {
        "azione": "Calcola interessi",
        "campi": [
            _scelta("int_tipo", "Regime", [
                ("legali", "Interessi legali (art. 1284, c. 1, c.c.)"),
                ("legali_1284_4", "Legali e, dalla domanda giudiziale, saggio D.Lgs. 231/2002 (art. 1284, c. 4, c.c.)"),
                ("mora_commerciale", "Mora commerciale D.Lgs. 231/2002"),
                ("convenzionale", "Tasso convenzionale pattuito (art. 1284, c. 3, c.c.)"),
            ]),
            _numero("int_capitale", "Capitale"),
            _data("int_data_inizio", "Dal", aiuto="Il giorno iniziale non si computa: gli interessi maturano dal giorno dopo."),
            _data("int_data_fine", "Al"),
            _quando(_data("int_data_domanda", "Data della domanda giudiziale",
                          aiuto="Notifica della citazione o deposito del ricorso: da qui il saggio del D.Lgs. 231/2002."),
                    "int_tipo", "legali_1284_4"),
            _quando(_numero("int_tasso", "Tasso annuo pattuito %"), "int_tipo", "convenzionale"),
            _quando(_data("int_data_contratto", "Data del contratto",
                          aiuto="Per i contratti anteriori al 01/01/2013 la maggiorazione resta di 7 punti (art. 3 D.Lgs. 192/2012)."),
                    "int_tipo", "mora_commerciale"),
        ],
    },
    "nota_credito": {
        "azione": "Genera nota",
        "campi": [
            _testo("note_tribunale", "Tribunale o ufficio"),
            _testo("note_rg", "R.G."),
            _testo("note_creditore", "Creditore"),
            _testo("note_debitore", "Debitore"),
            _testo("note_titolo", "Titolo o oggetto"),
            _numero("note_capitale", "Capitale"),
            _scelta("note_interessi_tipo", "Interessi", [("legali", "Legali"), ("mora_commerciale", "Mora D.Lgs. 231/2002"), ("manuale", "Manuale")]),
            _numero("note_interessi_manual", "Interessi indicati manualmente"),
            _data("note_data_inizio", "Decorrenza"),
            _data("note_data_fine", "Fino al"),
            _numero("note_spese_vive", "Spese vive"),
            _numero("note_compensi", "Compensi"),
            _numero("note_cpa_perc", "CPA %"),
            _numero("note_iva_perc", "IVA %"),
            _numero("note_acconti", "Acconti"),
            _testo("note_luogo", "Luogo"),
            _data("note_data", "Data"),
            _testo("note_avvocato", "Difensore"),
        ],
    },
    "pignoramento": {
        "azione": "Simula quota",
        "campi": [
            _scelta("pig_tipo_reddito", "Reddito", [("stipendio", "Stipendio"), ("pensione", "Pensione")]),
            _scelta("pig_tipo_credito", "Tipo di credito", [("ordinario", "Ordinario"), ("esattoriale", "Esattoriale"), ("alimentare", "Alimentare")]),
            _numero("pig_importo_netto", "Netto mensile"),
            _numero("pig_aliquota_alimentare", "Aliquota credito alimentare %"),
        ],
    },
    "ctu": {
        "azione": "Calcola compenso",
        "campi": [
            _scelta("ctu_modalita", "Modalità", [("vacazioni", "Vacazioni"), ("manuale", "Onorario manuale")]),
            _numero("ctu_ore", "Ore", passo="0.25"),
            _intero("ctu_vacazioni", "Vacazioni"),
            _numero("ctu_onorario", "Onorario"),
            _numero("ctu_spese", "Spese documentate"),
            _numero("ctu_cpa_perc", "CPA %"),
            _numero("ctu_iva_perc", "IVA %"),
        ],
    },
    "rivalutazione_istat": {
        "azione": "Rivaluta importo",
        "campi": [
            _numero("riv_importo", "Importo"),
            _scelta(
                "riv_tipo",
                "Indice ISTAT",
                [("foi", "FOI (al netto dei tabacchi)")],
                aiuto="È l'indice prescritto dall'art. 81 L. 392/1978 e richiamato per la rivalutazione dei crediti.",
            ),
            _intero("riv_anno_base", "Anno base", minimo=1947),
            _intero("riv_mese_base", "Mese base", minimo=1, massimo=12),
            _intero("riv_anno_fine", "Anno finale (vuoto: ultimo indice pubblicato)", minimo=1947),
            _intero("riv_mese_fine", "Mese finale", minimo=1, massimo=12),
        ],
    },
    "canone_locazione": {
        "azione": "Aggiorna canone",
        "campi": [
            _numero("loc_canone", "Canone mensile"),
            _intero("loc_perc_adeguamento", "Percentuale applicata", minimo=1, massimo=100, aiuto="75% è il limite dell'art. 32 L. 392/1978 (uso diverso); nell'abitativo vale quanto pattuito."),
            _intero("loc_anno_base", "Anno base", minimo=1947),
            _intero("loc_mese_base", "Mese base", minimo=1, massimo=12),
            _intero("loc_anno_fine", "Anno di aggiornamento", minimo=1947),
            _intero("loc_mese_fine", "Mese di aggiornamento", minimo=1, massimo=12),
        ],
    },
    "usura": {
        "azione": "Verifica soglia",
        "campi": [
            _numero("usura_tasso", "Tasso applicato %"),
            _scelta(
                "usura_categoria",
                "Categoria",
                list(USURA_CATEGORIE_ETICHETTE.items()),
            ),
            _data("usura_data", "Data dell'operazione"),
        ],
    },
    "contributi_cassa_forense": {
        "azione": "Calcola contributi",
        "campi": [
            _intero("cf_anno", "Anno di competenza", minimo=2025,
                    aiuto="Dal 2025 (Regolamento unico della previdenza forense in vigore dal 01/01/2025)."),
            _numero("cf_reddito", "Reddito netto professionale (IRPEF)"),
            _numero("cf_compensi", "Volume d'affari IVA",
                    aiuto="In regime fiscale agevolato: totale lordo fatturato (art. 31, c. 2, Regolamento unico)."),
            _scelta(
                "cf_posizione",
                "Posizione contributiva",
                [
                    ("ordinaria", "Iscritto alla Cassa (minimi interi)"),
                    ("agevolata", "Primi 6 anni, iscritto prima dei 35 anni (minimi ridotti alla metà)"),
                    ("pensionato", "Pensionato di vecchiaia iscritto all'Albo"),
                ],
                aiuto="Art. 37, cc. 2-3, e art. 30, c. 3, Regolamento unico della previdenza forense.",
            ),
        ],
    },
    "prescrizione": {
        "azione": "Calcola scadenza",
        "campi": [
            _scelta(
                "presc_tipo",
                "Tipologia",
                [
                    ("ordinaria_10", "Ordinaria — 10 anni"),
                    ("quinquennale_5", "Quinquennale — 5 anni"),
                    ("extracontrattuale_5", "Extracontrattuale — 5 anni"),
                    ("cambiari_3", "Cambiali e assegni — 3 anni"),
                    ("assicurazioni_2", "Assicurazioni — 2 anni"),
                    ("breve_1", "Breve — 1 anno"),
                ],
            ),
            _data("presc_data_decorrenza", "Data di decorrenza"),
            _data("presc_atto_interruttivo", "Atto interruttivo"),
            _testo("presc_descrizione", "Descrizione della pratica o del credito"),
        ],
    },
    "danno_biologico": {
        "azione": "Calcola danno",
        "campi": [
            _scelta(
                "db_ambito",
                "Ambito del danno",
                [
                    ("circolazione", "Circolazione di veicoli a motore o natanti"),
                    ("sanitaria", "Responsabilità sanitaria"),
                    ("civile", "Altra responsabilità civile"),
                ],
                aiuto="Determina se si applicano le tabelle di legge (artt. 138 e 139 cod. ass.) o le tabelle milanesi.",
            ),
            _data(
                "db_data_sinistro",
                "Data del sinistro",
                aiuto="Obbligatoria: la tabella unica nazionale vale solo per i sinistri dal 5 marzo 2025.",
            ),
            _data(
                "db_data_liquidazione",
                "Data di liquidazione",
                aiuto="Determina il decreto ministeriale applicabile. Vuota significa oggi.",
            ),
            _intero("db_eta", "Età", minimo=0, massimo=120, aiuto="Età della persona lesa alla data del sinistro."),
            _intero("db_perc_ip", "Invalidità permanente %", minimo=0, massimo=100),
            _intero("db_giorni_itt", "Giorni di inabilità totale"),
            _intero("db_giorni_itp", "Giorni di inabilità parziale"),
            _scelta("db_perc_itp", "Percentuale ITP", [("25", "25%"), ("50", "50%"), ("75", "75%")]),
            _scelta(
                "db_morale_livello",
                "Danno morale (tabella unica nazionale)",
                [
                    ("minimo", "Incremento minimo"),
                    ("medio", "Incremento medio"),
                    ("massimo", "Incremento massimo"),
                    ("nessuno", "Nessun incremento"),
                ],
                aiuto="Tavola 2 del D.P.R. 12/2025. Nelle tabelle milanesi la sofferenza è già compresa nel valore del punto.",
            ),
            _numero("db_personalizzazione", "Personalizzazione %"),
        ],
    },
    "imposta_registro": {
        "azione": "Calcola imposta",
        "campi": [
            _scelta(
                "reg_tipo_atto",
                "Tipo di atto",
                [
                    ("sentenza_condanna", "Sentenza di condanna"),
                    ("sentenza_immobili", "Sentenza su trasferimento immobili"),
                    ("decreto_ingiuntivo", "Decreto ingiuntivo"),
                    ("decreto_ingiuntivo_definitivo", "Decreto ingiuntivo definitivo"),
                    ("verbale_conciliazione", "Verbale di conciliazione"),
                    ("lodo_arbitrale", "Lodo arbitrale"),
                    ("sentenza_separazione", "Separazione o divorzio"),
                ],
            ),
            _numero("reg_valore", "Valore dell'atto"),
            _intero("reg_parti", "Numero di parti", minimo=1),
        ],
    },
    "tfr": {
        "azione": "Calcola TFR",
        "campi": [
            _numero("tfr_retribuzione_annua", "Retribuzione annua lorda",
                    aiuto="Retribuzione utile ai fini del TFR (art. 2120, comma 2, c.c.)."),
            _data("tfr_data_assunzione", "Data di assunzione",
                  aiuto="Con le date la rivalutazione usa gli indici ISTAT FOI ufficiali anno per anno."),
            _data("tfr_data_cessazione", "Data di cessazione"),
            _intero("tfr_anni_servizio", "Anni di servizio", aiuto="Solo se non indichi le date."),
            _intero("tfr_mesi_servizio", "Mesi di servizio", massimo=11),
            _numero("tfr_inflazione_perc", "Inflazione ipotetica %",
                    aiuto="Usata solo senza date o per i mesi il cui indice ISTAT non è ancora pubblicato."),
            _si_no("tfr_trattenuta_050", "Detrai lo 0,50% (art. 3, c. 15, L. 297/1982)"),
            _numero("tfr_anticipazioni", "Anticipazioni erogate"),
            _numero("tfr_montante_pregresso", "Montante pregresso da rivalutare"),
        ],
    },
    "onorari_forensi": {
        "azione": "Calcola onorari",
        "campi": [
            _dinamico("onorari_materia", "Materia", "onorari_materie"),
            _dinamico("onorari_grado", "Grado", "onorari_gradi"),
            _numero("onorari_valore", "Valore della controversia"),
            _dinamico("onorari_complessita", "Complessità", "onorari_complessita"),
            _si_no("onorari_bonus_telematico", "Bonus telematico"),
            _scelta("onorari_includi_spese_generali", "Spese generali", [("1", "Includi"), ("0", "Escludi")]),
            _si_no("onorari_cliente_qualificato", "Cliente soggetto a equo compenso"),
            _si_no("onorari_convenzione_predisposta_avvocato", "Accordo predisposto dallo studio"),
            _si_no("onorari_equo_compenso_verificato", "Equo compenso verificato"),
            _si_no("onorari_informativa_scritta", "Informativa scritta"),
        ],
    },
    "custodia_cautelare": {
        "azione": "Calcola termini",
        "campi": [
            _scelta("custodia_tipo_misura", "Tipo di misura", [("carcere", "Custodia in carcere"), ("domiciliari", "Arresti domiciliari"), ("altro", "Altra misura")]),
            _data("custodia_data_esecuzione", "Data di esecuzione"),
            _data("custodia_data_istanza_riesame", "Data istanza di riesame"),
            _data("custodia_data_decisione_riesame", "Data decisione del riesame"),
        ],
    },
    "perfezionamento_notifica": {
        "azione": "Calcola perfezionamento",
        "campi": [
            _scelta("not_canale", "Canale di notificazione", [
                ("pec", "PEC o recapito certificato (art. 3-bis L. 53/1994)"),
                ("posta", "Servizio postale tramite ufficiale giudiziario"),
                ("art140", "Irreperibilita' relativa — art. 140 c.p.c."),
                ("art143", "Residenza e domicilio sconosciuti — art. 143 c.p.c."),
                ("mani", "Consegna a mani — artt. 138-139 c.p.c."),
            ], aiuto="Il perfezionamento cambia con il canale: la regola applicata e' quella del canale scelto."),
            _data("not_data_invio", "Data di invio o delle formalita'", aiuto="PEC: data della ricevuta di accettazione. Posta: consegna del plico all'ufficiale giudiziario. Artt. 140 e 143: data delle formalita'."),
            _testo("not_ora_invio", "Ora della ricevuta di accettazione", aiuto="Formato 24 ore, ad esempio 21:35. Solo per la notifica PEC."),
            _data("not_data_consegna", "Data di consegna o ricezione", aiuto="PEC: data della ricevuta di avvenuta consegna. Posta: data risultante dall'avviso di ricevimento."),
            _testo("not_ora_consegna", "Ora della ricevuta di avvenuta consegna", aiuto="Formato 24 ore. Fra le 21 e le 7 il perfezionamento per il destinatario slitta alle 7 (art. 147, comma 3, c.p.c.)."),
            _scelta("not_esito_posta", "Esito della notifica postale", [
                ("consegnato", "Piego consegnato"),
                ("giacenza", "Piego non consegnato: compiuta giacenza"),
            ], aiuto="Solo per la notifica a mezzo posta."),
            _data("not_data_avviso", "Spedizione della raccomandata di avviso", aiuto="Compiuta giacenza e art. 140 c.p.c.: i dieci giorni decorrono da questa data."),
            _data("not_data_ritiro", "Data di ritiro del piego", aiuto="Se anteriore alla compiuta giacenza prevale il ritiro (art. 8, comma 5, L. 890/1982)."),
            _intero("not_termine_durata", "Termine da calcolare", aiuto="Facoltativo: durata del termine che decorre dal perfezionamento per il destinatario."),
            _scelta("not_termine_unita", "Unita' del termine", [("giorni", "Giorni"), ("mesi", "Mesi")]),
            _scelta("not_sospensione_feriale", "Sospensione feriale", [
                ("applica", "Applica la sospensione dal 1 al 31 agosto"),
                ("esclusa", "Esclusa (art. 3 L. 742/1969)"),
            ]),
        ],
    },
    "valore_causa": {
        "azione": "Determina valore",
        "campi": [
            _scelta("val_criterio", "Criterio di determinazione", [
                ("somma_mobili", "Somma di danaro o beni mobili — art. 14 c.p.c."),
                ("quote_obbligazione", "Quote di un'obbligazione — art. 11 c.p.c."),
                ("rapporto_obbligatorio", "Rapporto obbligatorio in contestazione — art. 12 c.p.c."),
                ("divisione", "Divisione — art. 12, terzo comma, c.p.c."),
                ("alimenti", "Prestazioni alimentari periodiche — art. 13, primo comma, c.p.c."),
                ("rendita_perpetua", "Rendita perpetua — art. 13, secondo comma, c.p.c."),
                ("rendita_temporanea", "Rendita temporanea o vitalizia — art. 13, secondo comma, c.p.c."),
                ("immobile", "Beni immobili — art. 15 c.p.c."),
                ("opposizione_esecuzione", "Opposizione all'esecuzione — art. 17 c.p.c."),
                ("opposizione_terzo", "Opposizione di terzo (art. 619 c.p.c.) — art. 17 c.p.c."),
                ("distribuzione", "Controversia in sede di distribuzione — art. 17 c.p.c."),
            ]),
            _numero("val_importo", "Importo di riferimento", aiuto="Capitale, massa attiva, credito, annualita' della rendita o rendita catastale secondo il criterio scelto."),
            _intero("val_annualita", "Annualita' domandate", aiuto="Solo per rendite temporanee o vitalizie: l'art. 13 c.p.c. le cumula fino a dieci."),
            _scelta("val_diritto", "Diritto sull'immobile", [
                ("proprieta", "Proprieta' — moltiplicatore 200"),
                ("usufrutto", "Usufrutto, uso, abitazione, nuda proprieta', enfiteusi — moltiplicatore 100"),
                ("servitu", "Servitu' (fondo servente) — moltiplicatore 50"),
            ], aiuto="Solo per le cause su beni immobili."),
            _numero("val_altre_domande", "Altre domande contro la medesima persona", aiuto="Art. 10, secondo comma, c.p.c.: si sommano nello stesso processo."),
            _numero("val_interessi_scaduti", "Interessi scaduti anteriori alla domanda"),
            _numero("val_spese_danni", "Spese e danni anteriori alla domanda"),
        ],
    },
    "procedibilita_adr": {
        "azione": "Verifica procedibilita'",
        "campi": [
            _scelta("adr_materia", "Materia della controversia", [
                ("condominio", "Condominio"),
                ("diritti_reali", "Diritti reali"),
                ("divisione", "Divisione"),
                ("successioni", "Successioni ereditarie"),
                ("patti_famiglia", "Patti di famiglia"),
                ("locazione", "Locazione"),
                ("comodato", "Comodato"),
                ("affitto_aziende", "Affitto di aziende"),
                ("responsabilita_medica", "Responsabilita' medica e sanitaria"),
                ("diffamazione", "Diffamazione con la stampa o altro mezzo di pubblicita'"),
                ("contratti_assicurativi", "Contratti assicurativi"),
                ("contratti_bancari", "Contratti bancari"),
                ("contratti_finanziari", "Contratti finanziari"),
                ("associazione_partecipazione", "Associazione in partecipazione"),
                ("consorzio", "Consorzio"),
                ("franchising", "Franchising"),
                ("opera", "Contratto d'opera"),
                ("rete", "Contratto di rete"),
                ("somministrazione", "Somministrazione"),
                ("societa_persone", "Societa' di persone"),
                ("subfornitura", "Subfornitura"),
                ("circolazione", "Danno da circolazione di veicoli e natanti"),
                ("pagamento_somme", "Domanda di pagamento di somme"),
                ("altra", "Altra materia"),
            ]),
            _scelta("adr_procedimento", "Procedimento", [
                ("ordinario", "Giudizio ordinario di cognizione"),
                ("ingiunzione", "Ingiunzione, inclusa l'opposizione"),
                ("sfratto", "Convalida di licenza o sfratto"),
                ("ctp_696bis", "Consulenza tecnica preventiva (art. 696-bis c.p.c.)"),
                ("possessorio", "Procedimento possessorio"),
                ("opposizione_esecutiva", "Opposizione o incidente di cognizione nell'esecuzione"),
                ("camera_consiglio", "Procedimento in camera di consiglio"),
                ("azione_civile_penale", "Azione civile nel processo penale"),
                ("inibitoria_consumo", "Azione inibitoria del codice del consumo"),
            ]),
            _numero("adr_valore", "Importo domandato", aiuto="Serve per la soglia di cinquantamila euro della negoziazione assistita."),
            _si_no("adr_consumatore", "Contratto fra professionista e consumatore", aiuto="Se si', la negoziazione assistita obbligatoria non si applica (art. 3, comma 1, D.L. 132/2014)."),
            _data("adr_data_avvio", "Deposito della domanda o ricezione dell'invito", aiuto="Facoltativo: da qui si ricavano i termini del procedimento."),
        ],
    },
    "termini_penali": {
        "azione": "Calcola termine",
        "campi": [
            _scelta("tp_atto", "Atto", [
                ("impugnazione_sentenza", "Appello o ricorso per cassazione contro la sentenza (art. 585)"),
                ("opposizione_decreto_penale", "Opposizione al decreto penale di condanna (art. 461)"),
                ("riesame_personale", "Riesame di misura coercitiva (art. 309)"),
                ("appello_cautelare", "Appello cautelare (artt. 310 e 322-bis)"),
                ("ricorso_cautelare", "Ricorso per cassazione in materia cautelare (art. 311)"),
                ("riesame_reale", "Riesame di sequestro o misura reale (art. 324)"),
                ("memorie_415bis", "Memorie dopo l'avviso di conclusione indagini (art. 415-bis)"),
                ("opposizione_archiviazione", "Opposizione alla richiesta di archiviazione (art. 408)"),
                ("motivi_nuovi", "Motivi nuovi (art. 585 c. 4)"),
            ]),
            _data("tp_data_evento", "Data di partenza", aiuto="Pronuncia, lettura, notificazione, esecuzione o udienza, secondo l'atto scelto."),
            _quando(_scelta("tp_motivazione", "Deposito della motivazione", [
                ("quindici_giorni", "Entro 15 giorni (art. 544 c. 2): 30 giorni per impugnare"),
                ("contestuale", "Contestuale, letta in udienza (art. 544 c. 1): 15 giorni"),
                ("termine_giudice", "Termine fissato dal giudice fino a 90 giorni (art. 544 c. 3): 45 giorni"),
                ("camera_consiglio", "Provvedimento in camera di consiglio: 15 giorni dall'avviso di deposito"),
            ]), "tp_atto", "impugnazione_sentenza"),
            _quando(_intero("tp_giorni_deposito", "Giorni fissati dal giudice per la motivazione", massimo=90, aiuto="Termine dell'art. 544 c. 3."), "tp_motivazione", "termine_giudice"),
            _quando(_data("tp_data_avviso_deposito", "Avviso di deposito della sentenza depositata in ritardo", aiuto="Art. 548 c. 2: se c'è, il termine decorre da qui."), "tp_atto", "impugnazione_sentenza"),
            _quando(_si_no("tp_assente", "Imputato giudicato in assenza", aiuto="+15 giorni per l'impugnazione del difensore (art. 585 c. 1-bis)."), "tp_atto", "impugnazione_sentenza"),
            _quando(_si_no("tp_violenza_persona", "Delitto con violenza alla persona o furto in abitazione", aiuto="Opposizione all'archiviazione: 30 giorni (art. 408 c. 3-bis)."), "tp_atto", "opposizione_archiviazione"),
            _si_no("tp_detenuto_rinuncia", "Imputato in custodia che rinuncia alla sospensione feriale"),
            _si_no("tp_criminalita_organizzata", "Reato di criminalità organizzata", aiuto="La sospensione feriale non opera (art. 2 L. 742/1969)."),
            _si_no("tp_urgenza", "Urgenza dichiarata dal giudice"),
        ],
    },
    "indagini_preliminari": {
        "azione": "Calcola termini",
        "campi": [
            _data("ind_data_iscrizione", "Iscrizione del nome nel registro (art. 335)"),
            _scelta("ind_tipo", "Reato", [("delitto", "Delitto"), ("contravvenzione", "Contravvenzione"), ("delitto_407", "Delitto dell'art. 407 c. 2")]),
            _si_no("ind_proroga", "Proroga concessa (art. 406)"),
            _data("ind_data_avviso_415bis", "Notifica dell'avviso di conclusione indagini", aiuto="Facoltativo (art. 415-bis)."),
            _si_no("tp_detenuto_rinuncia", "Indagato in custodia che rinuncia alla sospensione feriale"),
            _si_no("tp_criminalita_organizzata", "Reato di criminalità organizzata"),
        ],
    },
    "custodia_durata": {
        "azione": "Calcola durata",
        "campi": [
            _scelta("cus_fase", "Fase", [
                ("indagini", "Indagini (lett. a)"),
                ("giudizio", "Giudizio di primo grado (lett. b)"),
                ("abbreviato", "Giudizio abbreviato (lett. b-bis)"),
                ("appello", "Dopo la condanna di primo grado (lett. c)"),
                ("cassazione", "Dopo la condanna in appello (lett. d)"),
            ]),
            _data("cus_data_inizio_fase", "Inizio della fase", aiuto="Esecuzione, provvedimento che dispone il giudizio, ordinanza di abbreviato o sentenza di condanna."),
            _data("cus_data_inizio_esecuzione", "Inizio dell'esecuzione della custodia", aiuto="Per la durata complessiva (art. 303 c. 4)."),
            _intero("cus_pena_massima_anni", "Pena massima prevista dalla legge — anni"),
            _intero("cus_pena_massima_mesi", "Mesi", massimo=11),
            _si_no("cus_ergastolo", "Delitto punito con l'ergastolo"),
            _si_no("cus_delitto_407", "Delitto dell'art. 407 c. 2 lett. a)"),
            _quando(_intero("cus_condanna_anni", "Pena inflitta — anni"), "cus_fase", "appello", "cassazione"),
            _quando(_intero("cus_condanna_mesi", "Mesi", massimo=11), "cus_fase", "appello", "cassazione"),
            _quando(_si_no("cus_condanna_ergastolo", "Condanna all'ergastolo"), "cus_fase", "appello", "cassazione"),
        ],
    },
    "improcedibilita_penale": {
        "azione": "Calcola termine",
        "campi": [
            _data("imp_data_fatto", "Data del fatto", aiuto="Si applica ai reati commessi dal 1° gennaio 2020."),
            _scelta("imp_grado", "Giudizio", [("appello", "Appello"), ("cassazione", "Cassazione")]),
            _data("imp_data_pronuncia", "Data della sentenza impugnata"),
            _intero("imp_giorni_motivazione", "Giorni per la motivazione (0 se contestuale)", massimo=90),
            _data("imp_data_impugnazione", "Data dell'impugnazione", aiuto="Entro il 31/12/2024: 3 anni in appello e 18 mesi in cassazione."),
            _si_no("imp_atti_pervenuti_prima", "Atti già pervenuti al giudice il 19/10/2021"),
            _intero("imp_proroghe_mesi", "Proroghe disposte (mesi)"),
            _intero("imp_giorni_sospensione", "Giorni di sospensione (art. 344-bis c. 6)"),
        ],
    },
    "prescrizione_penale": {
        "azione": "Calcola termine",
        "campi": [
            _data("presc_data_fatto", "Data del fatto", aiuto="Consumazione del reato; per il tentativo l'ultimo atto, per il permanente la cessazione (art. 158 c.p.)."),
            _si_no("presc_ergastolo", "Reato punito con l'ergastolo", aiuto="La prescrizione non estingue i reati puniti con l'ergastolo (art. 157, ultimo comma, c.p.)."),
            _intero("presc_massimo_edittale_anni", "Massimo edittale — anni"),
            _intero("presc_massimo_edittale_mesi", "Mesi", massimo=11),
            _si_no("presc_contravvenzione", "Contravvenzione"),
            _si_no("presc_raddoppio", "Termini raddoppiati", aiuto="Art. 157, commi 6 e 7, c.p.: reati per i quali il termine e' raddoppiato."),
            _scelta("presc_interruzione", "Aumento massimo per interruzione (art. 161 c. 2)", [
                ("quarto", "Un quarto"),
                ("meta", "Metà: recidiva aggravata o reati contro la P.A. richiamati"),
                ("due_terzi", "Due terzi: recidiva reiterata"),
                ("doppio", "Doppio: delinquente abituale o professionale"),
                ("nessun_limite", "Nessun limite: art. 51 c. 3-bis e 3-quater c.p.p."),
            ]),
            _intero("presc_giorni_sospensione", "Giorni di sospensione (art. 159 c. 1)"),
            _data("presc_data_sentenza_primo_grado", "Sentenza di primo grado", aiuto="Reati dal 1/1/2020: la prescrizione si ferma qui (art. 161-bis c.p.)."),
            _data("presc_scadenza_motivazione_primo", "Scadenza del termine per la motivazione della condanna di primo grado", aiuto="Reati dal 3/8/2017 al 31/12/2019 (L. 103/2017)."),
            _data("presc_dispositivo_appello", "Dispositivo della sentenza di appello"),
            _data("presc_scadenza_motivazione_appello", "Scadenza del termine per la motivazione della condanna in appello"),
            _data("presc_dispositivo_cassazione", "Dispositivo della sentenza di cassazione"),
        ],
    },
    "successione_legittima": {
        "azione": "Calcola quote",
        "campi": [
            _numero("successione_asse", "Asse ereditario"),
            _si_no("successione_coniuge", "Coniuge"),
            _intero("successione_figli", "Figli"),
            _intero("successione_ascendenti", "Ascendenti"),
            _intero("successione_fratelli", "Fratelli"),
        ],
    },
    "cedolare_secca": {
        "azione": "Calcola imposta",
        "campi": [
            _numero("cedolare_canone_annuo", "Canone annuo"),
            _scelta("cedolare_aliquota", "Aliquota", [("21", "21%"), ("10", "10%")]),
            _intero("cedolare_annualita", "Annualità", minimo=1),
        ],
    },
    "indennita_licenziamento": {
        "azione": "Calcola indennità",
        "campi": [
            _numero("lic_retribuzione_mensile", "Retribuzione mensile"),
            _intero("lic_anni_servizio", "Anni di servizio"),
            _intero("lic_mesi_servizio", "Mesi di servizio", massimo=11),
            _scelta("lic_regime", "Regime", [("jobs_act", "Tutele crescenti"), ("piccola_impresa", "Piccola impresa"), ("preavviso", "Preavviso")]),
            _numero("lic_mensilita_preavviso", "Mensilità di preavviso", passo="0.5"),
        ],
    },
    "patrocinio_spese_stato": {
        "azione": "Verifica ammissibilità",
        "campi": [
            _scelta(
                "pat_processo",
                "Tipo di processo",
                [
                    ("civile", "Civile, amministrativo, contabile o tributario"),
                    ("penale", "Penale"),
                ],
                aiuto="Nel penale i limiti sono elevati per ogni familiare convivente (art. 92 D.P.R. 115/2002).",
            ),
            _numero("pat_reddito_richiedente", "Reddito imponibile del richiedente"),
            _numero(
                "pat_redditi_conviventi",
                "Redditi dei familiari conviventi",
                aiuto="Somma dei redditi degli altri componenti del nucleo convivente (art. 76, comma 2).",
            ),
            _intero("pat_familiari_conviventi", "Familiari conviventi", aiuto="Numero di conviventi oltre al richiedente."),
            _si_no(
                "pat_solo_reddito_personale",
                "Solo reddito personale",
                aiuto="Diritti della personalità o conflitto di interessi con i conviventi (art. 76, comma 4).",
            ),
            _data("pat_data_riferimento", "Data di riferimento", aiuto="La soglia cambia con i decreti di adeguamento biennale."),
        ],
    },
    "competenza_valore": {
        "azione": "Individua il giudice",
        "campi": [
            _scelta(
                "comp_materia",
                "Tipo di causa",
                [
                    ("beni_mobili", "Cause relative a beni mobili"),
                    ("danno_circolazione", "Danno da circolazione di veicoli e natanti"),
                    ("lavoro_previdenza", "Lavoro o previdenza, anche TFR (giudice del lavoro a ogni valore)"),
                    ("opposizione_decreto_ingiuntivo", "Opposizione a decreto ingiuntivo, anche tardiva (art. 645)"),
                ],
            ),
            _numero("comp_valore", "Valore della causa", aiuto="Determinato secondo gli artt. 10 e seguenti c.p.c."),
            _data(
                "comp_data_introduzione",
                "Instaurazione del procedimento",
                aiuto="Le soglie elevate valgono per i procedimenti instaurati dopo il 28 febbraio 2023.",
            ),
        ],
    },
    "termini_processuali": {
        "azione": "Calcola scadenza",
        "campi": [
            _dinamico("term_modello", "Modello di termine", "termini_processuali_modelli"),
            _data("term_data_evento", "Data dell'evento", aiuto="Notifica, deposito o udienza a seconda del modello."),
            _si_no(
                "term_urgente",
                "Materia urgente",
                aiuto="Esclude la sospensione feriale dal 1 al 31 agosto (L. 742/1969).",
            ),
            _si_no(
                "term_materia_lavoro",
                "Controversia di lavoro o di previdenza",
                aiuto="Artt. 409 e 442 c.p.c.: la sospensione feriale non si applica (art. 3 L. 742/1969).",
            ),
            _intero(
                "term_valore_personalizzato",
                "Durata personalizzata",
                aiuto="Lascia vuoto o 0 per usare la durata del modello.",
            ),
            _testo("term_riferimento", "Riferimento di pratica", aiuto="R.G. o riferimento interno, riportato nell'esito."),
        ],
    },
    "impugnazioni": {
        "azione": "Calcola i termini",
        "campi": [
            _scelta(
                "imp_mezzo",
                "Mezzo di impugnazione",
                [("appello", "Appello"), ("cassazione", "Ricorso per cassazione")],
            ),
            _data("imp_data_pubblicazione", "Pubblicazione della sentenza", aiuto="Deposito: dies a quo del termine lungo (art. 327 c.p.c.)."),
            _data("imp_data_notificazione", "Notificazione della sentenza", aiuto="Lascia vuoto se la sentenza non è stata notificata."),
            _scelta(
                "imp_sospensione_feriale",
                "Sospensione feriale",
                [("applica", "Si applica"), ("esclusa", "Esclusa (art. 3 L. 742/1969)")],
                aiuto="Esclusa nelle controversie degli artt. 429 e 459 c.p.c.",
            ),
            _testo("imp_riferimento", "Riferimento di pratica"),
        ],
    },
    "ravvedimento_operoso": {
        "azione": "Calcola il ravvedimento",
        "campi": [
            _scelta(
                "rav_tipo_violazione",
                "Tipo di violazione",
                [
                    ("omesso_versamento", "Omesso o tardivo versamento"),
                    ("altra_violazione", "Altra violazione (sanzione minima nota)"),
                ],
            ),
            _numero("rav_imposta", "Imposta o tributo dovuto"),
            _numero("rav_sanzione_minima", "Sanzione minima edittale", aiuto="Solo per le violazioni diverse dall'omesso versamento."),
            _data("rav_data_scadenza", "Scadenza originaria", aiuto="Determina anche il regime sanzionatorio applicabile."),
            _data("rav_data_versamento", "Data di regolarizzazione"),
            _scelta(
                "rav_evento",
                "Evento del procedimento",
                [
                    ("nessuno", "Nessuno: vale il criterio temporale"),
                    ("dopo_pvc", "Dopo processo verbale di constatazione"),
                    ("dopo_schema_atto", "Dopo comunicazione dello schema di atto"),
                    ("dopo_schema_atto_su_pvc", "Dopo schema di atto su violazione constatata"),
                ],
                aiuto="Le ultime due ipotesi valgono per le violazioni dal 1 settembre 2024.",
            ),
        ],
    },
    "compenso_a_tempo": {
        "azione": "Calcola compenso",
        "campi": [
            _numero("cat_tariffa_oraria", "Tariffa oraria", aiuto="Parametro indicativo art. 22-bis D.M. 55/2014: 200-500 euro/ora."),
            _numero("cat_ore", "Ore", passo="0.25"),
            _intero("cat_minuti", "Minuti aggiuntivi", massimo=59),
            _scelta(
                "cat_criterio",
                "Criterio di arrotondamento",
                [
                    ("ora_frazione_oltre_30", "Ora intera oltre 30 minuti"),
                    ("effettivo_minuti", "Tempo effettivo al minuto"),
                    ("scatti_15", "Scatti di 15 minuti"),
                    ("scatti_30", "Scatti di 30 minuti"),
                ],
            ),
            _numero("cat_massimale_ore", "Massimale ore pattuito", passo="0.25"),
            _numero("cat_soglia_ore", "Soglia di preapprovazione", passo="0.25"),
            _numero("cat_spese_generali_percent", "Spese generali %", passo="0.5"),
        ],
    },
    "piano_ammortamento": {
        "azione": "Crea piano",
        "campi": [
            _numero("amm_capitale", "Capitale"),
            _numero("amm_tasso_annuo", "Tasso annuo %"),
            _intero("amm_durata_anni", "Durata in anni", minimo=1),
            _scelta("amm_rate_anno", "Rate per anno", [("12", "12"), ("6", "6"), ("4", "4"), ("2", "2"), ("1", "1")]),
            _scelta("amm_tipo", "Metodo", [("francese", "Francese"), ("italiano", "Italiano")]),
            _data("amm_data_prima_rata", "Prima rata"),
        ],
    },
    "conta_giorni": {
        "azione": "Conta i giorni",
        "campi": [
            _data("giorni_data_inizio", "Data iniziale"),
            _data(
                "giorni_data_fine",
                "Data finale",
                aiuto="Conteggio di calendario: per i termini processuali usare il modulo dedicato.",
            ),
        ],
    },
    "scorporo_iva": {
        "azione": "Calcola",
        "campi": [
            _scelta("iva_verso", "Operazione", [("scorporo", "Scorporo dal lordo"), ("aggiunta", "Aggiunta al netto")]),
            _numero("iva_importo", "Importo"),
            _scelta(
                "iva_aliquota",
                "Aliquota",
                [("4", "4%"), ("5", "5%"), ("10", "10%"), ("22", "22%")],
                aiuto="Aliquote vigenti ex D.P.R. 633/1972.",
            ),
        ],
    },
    "percentuali": {
        "azione": "Calcola",
        "campi": [
            _numero("perc_base", "Importo base"),
            _numero("perc_percento", "Percentuale", aiuto="Compila per ottenere la quota (X% della base)."),
            _numero("perc_parte", "Parte", aiuto="Compila per ottenere incidenza e variazione rispetto alla base."),
        ],
    },
    "codice_fiscale": {
        "azione": "Calcola o decodifica",
        "campi": [
            _testo(
                "cf_codice",
                "Codice fiscale da decodificare",
                aiuto="Se compilato decodifica il codice; lascia vuoto per calcolarlo dai dati anagrafici.",
            ),
            _testo("cf_cognome", "Cognome"),
            _testo("cf_nome", "Nome"),
            _scelta("cf_sesso", "Sesso", [("M", "M"), ("F", "F")]),
            _data("cf_data_nascita", "Data di nascita"),
            _testo("cf_luogo", "Comune di nascita"),
            _testo("cf_provincia", "Provincia (sigla)"),
        ],
    },
    "tabella_istat": {
        "azione": "Mostra la tabella",
        "campi": [
            _scelta(
                "istat_tipo",
                "Indice",
                [("FOI", "FOI (famiglie operai e impiegati)")],
            ),
            _intero("istat_anni", "Anni da mostrare", minimo=1, massimo=15),
            _intero("istat_anno_fine", "Fino all'anno (vuoto: ultimo pubblicato)", minimo=1947, massimo=2100),
        ],
    },
    "tabella_tassi": {
        "azione": "Mostra le tabelle",
        "campi": [
            _scelta(
                "tassi_vista",
                "Tabelle da mostrare",
                [
                    ("entrambe", "Legali e moratori"),
                    ("legali", "Solo interessi legali (art. 1284 c.c.)"),
                    ("moratori", "Solo mora commerciale (D.Lgs. 231/2002)"),
                ],
            ),
        ],
    },
    "taeg": {
        "azione": "Calcola TAEG",
        "campi": [
            _numero("taeg_capitale", "Capitale finanziato"),
            _numero("taeg_tan", "TAN %"),
            _intero("taeg_durata_anni", "Durata in anni", minimo=1, massimo=50),
            _scelta("taeg_rate_anno", "Rate per anno", [("12", "12"), ("6", "6"), ("4", "4"), ("2", "2"), ("1", "1")]),
            _numero("taeg_spese_iniziali", "Spese iniziali", aiuto="Istruttoria, perizia, imposta sostitutiva e altri costi trattenuti all'erogazione (le imposte note al finanziatore entrano nel TAEG)."),
            _numero("taeg_spese_rata", "Spese per rata", aiuto="Es. commissione di incasso rata."),
            _numero("taeg_spese_annue", "Spese annue ricorrenti", aiuto="Es. polizza obbligatoria annua."),
        ],
    },
    "surroga": {
        "azione": "Confronta i piani",
        "campi": [
            _numero("sur_debito_residuo", "Debito residuo"),
            _numero("sur_tan_attuale", "TAN attuale %"),
            _intero("sur_anni_residui", "Anni residui", minimo=1, massimo=50),
            _numero("sur_tan_nuovo", "TAN offerta %"),
            _intero("sur_anni_nuovi", "Durata nuova (anni)", minimo=0, massimo=50, aiuto="Lascia 0 per mantenere la durata residua."),
            _scelta("sur_rate_anno", "Rate per anno", [("12", "12"), ("6", "6"), ("4", "4"), ("2", "2"), ("1", "1")]),
        ],
    },
    "rivalutazione_media": {
        "azione": "Rivaluta su media annua",
        "campi": [
            _numero("rivm_importo", "Importo da rivalutare"),
            _intero("rivm_anno_base", "Anno di partenza", minimo=1948),
            _intero("rivm_anno_target", "Anno di arrivo", minimo=1948),
            _scelta("rivm_tipo", "Indice", [("FOI", "FOI (famiglie operai e impiegati)")]),
        ],
    },
    "rendimento_bot": {
        "azione": "Calcola rendimento",
        "campi": [
            _numero("bot_prezzo", "Prezzo di acquisto (per 100)", aiuto="Dalla nota di eseguito, es. 98,45."),
            _intero("bot_giorni", "Giorni alla scadenza", minimo=1, massimo=730),
            _numero("bot_nominale", "Valore nominale", aiuto="Importo nominale sottoscritto (default 100)."),
            _numero("bot_commissioni", "Commissioni (per 100)", aiuto="Commissioni bancarie riferite a 100 di nominale."),
        ],
    },
    "pronti_contro_termine": {
        "azione": "Calcola rendimento",
        "campi": [
            _numero("pct_prezzo_pronti", "Prezzo a pronti"),
            _numero("pct_prezzo_termine", "Prezzo a termine"),
            _intero("pct_giorni", "Durata in giorni", minimo=1, massimo=730),
        ],
    },
    "grado_parentela": {
        "azione": "Calcola il grado",
        "campi": [
            _scelta(
                "par_relazione",
                "Relazione",
                [
                    ("manuale", "Computo manuale per generazioni"),
                    ("genitore_figlio", "Genitore e figlio"),
                    ("nonno_nipote", "Nonno e nipote (di figlio)"),
                    ("bisnonno_pronipote", "Bisnonno e pronipote"),
                    ("fratelli", "Fratelli / sorelle"),
                    ("zio_nipote", "Zio e nipote (di fratello)"),
                    ("cugini", "Cugini (figli di fratelli)"),
                    ("prozio_pronipote", "Prozio e pronipote"),
                    ("cugini_secondi", "Cugini di secondo grado"),
                    ("figlio_cugino", "Uno e il figlio del proprio cugino"),
                ],
            ),
            _scelta("par_linea", "Linea (solo computo manuale)", [("collaterale", "Collaterale"), ("retta", "Retta")]),
            _intero("par_generazioni_su", "Generazioni primo ramo", massimo=10, aiuto="Dal primo parente allo stipite comune (manuale)."),
            _intero("par_generazioni_giu", "Generazioni secondo ramo", massimo=10, aiuto="Dallo stipite comune al secondo parente (manuale)."),
            _si_no("par_affinita", "Rapporto di affinità (art. 78 c.c.)"),
        ],
    },
    "reversibilita": {
        "azione": "Calcola la reversibilità",
        "campi": [
            _numero("rev_pensione_annua", "Pensione annua del dante causa"),
            _si_no("rev_coniuge", "Coniuge superstite"),
            _intero("rev_figli", "Figli aventi diritto", massimo=15),
            _intero("rev_genitori", "Genitori (nei casi di legge)", massimo=2),
            _intero("rev_fratelli", "Fratelli/sorelle (nei casi di legge)", massimo=15),
            _numero("rev_reddito_beneficiario", "Reddito annuo del beneficiario"),
            _numero("rev_trattamento_minimo", "Trattamento minimo INPS annuo", aiuto="13 volte l'importo mensile FPLD al 1° gennaio (comunicato INPS): serve solo per la verifica del cumulo."),
            _si_no("rev_figli_tutelati", "Figli minori, studenti o inabili nel nucleo"),
        ],
    },
    "imposte_successione": {
        "azione": "Calcola le imposte",
        "campi": [
            _numero("succ_quota", "Quota devoluta al beneficiario"),
            _scelta(
                "succ_rapporto",
                "Rapporto col defunto",
                [
                    ("coniuge_linea_retta", "Coniuge o parente in linea retta"),
                    ("fratello_sorella", "Fratello o sorella"),
                    ("parente_4_affine_3", "Altro parente fino al 4° / affine fino al 3°"),
                    ("altro", "Altro soggetto"),
                ],
            ),
            _si_no("succ_handicap", "Beneficiario con handicap grave (L. 104/1992)"),
            _numero("succ_valore_immobili", "Valore immobili nella quota"),
            _si_no("succ_prima_casa", "Requisiti prima casa sugli immobili"),
        ],
    },
    "valore_catastale": {
        "azione": "Calcola il valore",
        "campi": [
            _numero("cat_rendita", "Rendita catastale (non rivalutata)"),
            _scelta(
                "cat_gruppo",
                "Tipologia",
                [
                    ("abitazione_prima_casa", "Abitazione prima casa"),
                    ("abitazione_altri", "Gruppo A (escl. A/10) e C (escl. C/1)"),
                    ("gruppo_b", "Gruppo B"),
                    ("a10_gruppo_d", "A/10 e gruppo D"),
                    ("c1_gruppo_e", "C/1 e gruppo E"),
                ],
            ),
            _scelta(
                "cat_ambito",
                "Ambito",
                [("registro", "Registro / atti onerosi"), ("successione", "Successioni e donazioni")],
                aiuto="Rileva per il gruppo B: moltiplicatore 168 al registro, 140 nelle successioni.",
            ),
        ],
    },
    "imu": {
        "azione": "Calcola IMU",
        "campi": [
            _numero("imu_rendita", "Rendita catastale (non rivalutata)"),
            _scelta(
                "imu_gruppo",
                "Categoria",
                [
                    ("a_non_a10", "Gruppo A escluso A/10 (abitazioni)"),
                    ("c2_c6_c7", "C/2, C/6, C/7"),
                    ("gruppo_b", "Gruppo B"),
                    ("c3_c4_c5", "C/3, C/4, C/5"),
                    ("a10", "A/10 (uffici)"),
                    ("d5", "D/5 (banche e assicurazioni)"),
                    ("gruppo_d", "Gruppo D escluso D/5"),
                    ("c1", "C/1 (negozi)"),
                ],
            ),
            _numero("imu_aliquota", "Aliquota comunale %", aiuto="Es. 0,86: verificare la delibera del Comune sul sito del MEF."),
            _si_no("imu_abitazione_principale", "Abitazione principale"),
            _si_no("imu_lusso", "Categoria di lusso (A/1, A/8, A/9)"),
            _intero("imu_mesi", "Mesi di possesso", minimo=1, massimo=12),
            _numero("imu_quota", "Quota di possesso %"),
            _intero("imu_residenti", "Contitolari residenti", minimo=1, massimo=20, aiuto="Per la detrazione abitazione di lusso: ripartita in parti uguali tra i residenti."),
        ],
    },
    "imposte_compravendita": {
        "azione": "Calcola le imposte",
        "campi": [
            _scelta("comp_regime", "Regime", [("privato", "Cessione da privato"), ("iva", "Cessione soggetta a IVA")]),
            _numero("comp_prezzo", "Prezzo di compravendita"),
            _numero("comp_valore_catastale", "Valore catastale (prezzo-valore)", aiuto="Solo cessioni da privato di abitazioni: se 0 si tassa il prezzo."),
            _si_no("comp_prima_casa", "Agevolazione prima casa"),
            _si_no("comp_lusso", "Categoria di lusso (A/1, A/8, A/9)"),
        ],
    },
    "riparto_spese": {
        "azione": "Ripartisci",
        "campi": [
            _numero("rip_importo", "Importo da ripartire"),
            _scelta(
                "rip_criterio",
                "Criterio",
                [
                    ("millesimi", "Millesimi di proprietà (art. 1123 c.c.)"),
                    ("persone", "Numero di persone (utenze)"),
                    ("giorni", "Giorni di occupazione (utenze)"),
                ],
            ),
            _testo("rip_quote", "Quote", aiuto="Una per riga o separate da «;», formato nome: valore (es. Interno 1: 120; Interno 2: 250)."),
        ],
    },
    "categorie_catastali": {
        "azione": "Mostra le categorie",
        "campi": [
            _scelta(
                "catcat_gruppo",
                "Gruppo",
                [
                    ("TUTTI", "Tutti i gruppi"),
                    ("A", "A — Abitazioni e uffici"),
                    ("B", "B — Edifici collettivi"),
                    ("C", "C — Commerciale e pertinenze"),
                    ("D", "D — Immobili speciali produttivi"),
                    ("E", "E — Immobili particolari"),
                    ("F", "F — Entità urbane"),
                ],
            ),
        ],
    },
    "irpef": {
        "azione": "Calcola IRPEF lorda",
        "campi": [
            _numero("irpef_reddito", "Reddito imponibile"),
            _scelta("irpef_anno", "Anno d'imposta", [("2026", "2026"), ("2025", "2025"), ("2024", "2024")]),
        ],
    },
    "acconto_imposte": {
        "azione": "Calcola acconto",
        "campi": [
            _numero("acc_rigo_differenza", "Rigo differenza (imposta anno precedente)"),
            _scelta("acc_imposta", "Imposta", [("irpef", "IRPEF"), ("cedolare", "Cedolare secca")]),
            _si_no("acc_isa", "Soggetto ISA o forfettario", aiuto="Due rate del 50% ex art. 58 D.L. 124/2019."),
        ],
    },
    "rateazione_imposte": {
        "azione": "Genera il piano",
        "campi": [
            _numero("rate_importo", "Importo da rateizzare"),
            _intero("rate_numero", "Numero di rate", minimo=2, massimo=7),
        ],
    },
    "detrazioni_familiari": {
        "azione": "Calcola le detrazioni",
        "campi": [
            _numero("detfam_reddito", "Reddito complessivo"),
            _si_no("detfam_coniuge", "Coniuge a carico"),
            _intero("detfam_figli", "Figli a carico 21-30 anni", massimo=15, aiuto="Sotto i 21 anni opera l'assegno unico, non la detrazione."),
            _intero("detfam_figli_totali", "Figli a carico totali (anche under 21)", massimo=20, aiuto="Serve solo per la soglia di degressione (+15.000 per figlio oltre il primo); se vuoto usa i figli 21-30."),
            _intero("detfam_altri", "Ascendenti conviventi a carico", massimo=10),
        ],
    },
    "detrazioni_reddito": {
        "azione": "Calcola la detrazione",
        "campi": [
            _numero("detred_reddito", "Reddito complessivo"),
            _scelta(
                "detred_tipo",
                "Tipo di reddito",
                [
                    ("dipendente", "Lavoro dipendente"),
                    ("pensione", "Pensione"),
                    ("assegno_coniuge", "Assegno periodico dal coniuge"),
                    ("altri_redditi", "Autonomo, assimilati e altri redditi"),
                ],
            ),
            _si_no("detred_determinato", "Contratto a tempo determinato", aiuto="Rileva solo per il minimo del lavoro dipendente."),
            _numero("detred_reddito_dipendente", "Reddito di solo lavoro dipendente", aiuto="Per somma integrativa L. 207/2024: se vuoto usa il reddito complessivo."),
        ],
    },
    "detrazione_canone": {
        "azione": "Calcola la detrazione",
        "campi": [
            _numero("detcan_reddito", "Reddito complessivo"),
            _scelta(
                "detcan_tipo",
                "Tipologia",
                [
                    ("ordinario", "Contratto ordinario"),
                    ("concordato", "Canone concordato 3+2"),
                    ("giovani", "Giovani 20-31 anni (primi 4 anni)"),
                    ("trasferimento_lavoro", "Lavoratore trasferito"),
                ],
            ),
            _numero("detcan_canone", "Canone annuo", aiuto="Serve solo per la detrazione giovani (20% del canone fino a 2.000 euro)."),
        ],
    },
    "regime_forfettario": {
        "azione": "Calcola l'imposta",
        "campi": [
            _numero("forf_ricavi", "Ricavi o compensi incassati"),
            _scelta(
                "forf_gruppo",
                "Gruppo ATECO",
                [
                    ("professionali", "Attività professionali e sanitarie — 78%"),
                    ("altri_servizi", "Altre attività economiche — 67%"),
                    ("intermediari", "Intermediari del commercio — 62%"),
                    ("ambulante_altri", "Ambulanti altri prodotti — 54%"),
                    ("commercio", "Commercio ingrosso e dettaglio — 40%"),
                    ("alimentari", "Industrie alimentari e bevande — 40%"),
                    ("ambulante_alimentari", "Ambulanti alimentari — 40%"),
                    ("alloggio_ristorazione", "Alloggio e ristorazione — 40%"),
                    ("costruzioni", "Costruzioni e immobiliari — 86%"),
                ],
            ),
            _numero("forf_contributi", "Contributi previdenziali versati"),
            _si_no("forf_startup", "Nuova attività (primi 5 anni)", aiuto="Aliquota 5% alle condizioni dell'art. 1, c. 65, L. 190/2014."),
        ],
    },
    "fattura_agente": {
        "azione": "Calcola la fattura",
        "campi": [
            _numero("age_provvigioni", "Provvigioni imponibili"),
            _si_no("age_collaboratori", "Avvalimento continuativo di collaboratori", aiuto="Riduce la base della ritenuta dal 50% al 20% delle provvigioni. Aliquota fissa al primo scaglione IRPEF (23%) per legge."),
        ],
    },
    "prestazione_occasionale": {
        "azione": "Calcola la ricevuta",
        "campi": [
            _numero("occ_compenso", "Compenso lordo"),
            _numero("occ_rimborsi", "Rimborsi spese"),
            _si_no("occ_anticipazioni", "Rimborsi = anticipazioni documentate in nome e per conto", aiuto="Solo in questo caso i rimborsi restano fuori dalla base della ritenuta (R.M. 49/E/2013)."),
            _si_no("occ_sostituto", "Committente sostituto d'imposta", aiuto="Se impresa o professionista: ritenuta 20%; se privato: nessuna ritenuta."),
        ],
    },
    "impugnazione_licenziamento": {
        "azione": "Calcola i termini",
        "campi": [
            _data("lic_imp_data_comunicazione", "Ricezione della comunicazione scritta del licenziamento",
                  aiuto="Consegna della lettera o ricevuta di consegna della PEC: da qui decorrono i 60 giorni."),
            _data("lic_imp_data_motivi", "Ricezione dei motivi, se comunicati dopo", aiuto="Lascia vuoto se i motivi erano nella lettera."),
            _data("lic_imp_data_impugnazione", "Spedizione dell'impugnazione stragiudiziale",
                  aiuto="Da qui i 180 giorni per il ricorso o la richiesta di conciliazione. Vuoto se non ancora impugnato."),
            _data("lic_imp_data_rifiuto", "Rifiuto o mancato accordo sulla conciliazione", aiuto="Da qui i 60 giorni per depositare il ricorso."),
            _si_no("lic_imp_incapacita", "Lavoratore incapace di intendere o di volere",
                   aiuto="Alla ricezione o durante i 60 giorni: termine unico di 240 giorni (Corte cost. 111/2025)."),
            _testo("lic_imp_riferimento", "Riferimento di pratica"),
        ],
    },
    "revoca_dimissioni": {
        "azione": "Calcola il termine",
        "campi": [
            _scelta("dim_atto", "Atto trasmesso", [("dimissioni", "Dimissioni"), ("risoluzione_consensuale", "Risoluzione consensuale")]),
            _data("dim_data_trasmissione", "Trasmissione del modulo telematico", aiuto="Data indicata nella ricevuta del Ministero del lavoro."),
            _scelta(
                "dim_esclusione",
                "Caso particolare",
                [
                    ("nessuna", "Nessuno: procedura telematica ordinaria"),
                    ("lavoro_domestico", "Lavoro domestico"),
                    ("sede_protetta", "Sede protetta o commissione di certificazione"),
                    ("pubblica_amministrazione", "Dipendente pubblico"),
                    ("genitore_convalida", "Gravidanza o figlio nei primi tre anni (convalida)"),
                    ("assenza_ingiustificata", "Risoluzione per assenza ingiustificata"),
                ],
                aiuto="Nei casi particolari la revoca telematica dell'art. 26 non si applica.",
            ),
        ],
    },
    "deposito_ricorso_cassazione": {
        "azione": "Calcola il termine",
        "campi": [
            _data("cass_dep_notifica_1", "Notificazione del ricorso", aiuto="Perfezionamento per il destinatario."),
            _data("cass_dep_notifica_2", "Altra notificazione", aiuto="Se le parti intimate sono più di una."),
            _data("cass_dep_notifica_3", "Altra notificazione"),
            _scelta(
                "cass_dep_sospensione_feriale",
                "Sospensione feriale",
                [("applica", "Si applica"), ("esclusa", "Esclusa (art. 3 L. 742/1969)")],
                aiuto="Esclusa nelle controversie di lavoro e previdenza.",
            ),
        ],
    },
    "controricorso_cassazione": {
        "azione": "Calcola il termine",
        "campi": [
            _data("cass_contr_notifica", "Notificazione del ricorso ricevuta", aiuto="Perfezionamento per il tuo assistito."),
            _scelta(
                "cass_contr_sospensione_feriale",
                "Sospensione feriale",
                [("applica", "Si applica"), ("esclusa", "Esclusa (art. 3 L. 742/1969)")],
                aiuto="Esclusa nelle controversie di lavoro e previdenza.",
            ),
        ],
    },
    "garanzia_vizi_vendita": {
        "azione": "Calcola i termini",
        "campi": [
            _scelta(
                "gv_regime",
                "Tipo di vendita",
                [("codice_civile", "Fra privati o fra imprese (art. 1495 c.c.)"), ("consumatore", "Consumatore che compra da un professionista")],
            ),
            _data("gv_data_consegna", "Consegna del bene"),
            _quando(_data("gv_data_scoperta", "Scoperta del vizio", aiuto="Da qui gli otto giorni per denunciarlo."), "gv_regime", "codice_civile"),
            _quando(_intero("gv_giorni_denuncia_pattuiti", "Termine di denuncia diverso (giorni)", minimo=0, massimo=3650,
                            aiuto="Solo se fissato dalle parti o da una legge speciale; vuoto = 8 giorni."), "gv_regime", "codice_civile"),
            _quando(_data("gv_data_contratto", "Conclusione del contratto", aiuto="Decide il testo del codice del consumo applicabile."), "gv_regime", "consumatore"),
            _quando(_si_no("gv_riparazione", "Il venditore ha riparato il bene", aiuto="Contratti dal 31/07/2026: responsabilità estesa di 12 mesi."), "gv_regime", "consumatore"),
            _quando(_si_no("gv_bene_usato", "Bene usato"), "gv_regime", "consumatore"),
            _quando(_intero("gv_mesi_responsabilita_pattuiti", "Responsabilità ridotta pattuita (mesi)", minimo=0, massimo=24,
                            aiuto="Solo beni usati, minimo 12; vuoto = 24."), "gv_bene_usato", "1"),
            _quando(_intero("gv_mesi_prescrizione_pattuiti", "Prescrizione ridotta pattuita (mesi)", minimo=0, massimo=26,
                            aiuto="Solo beni usati, minimo 12; vuoto = 26."), "gv_bene_usato", "1"),
        ],
    },
    "indennita_occupazione": {
        "azione": "Calcola l'indennità",
        "campi": [
            _numero("locc_canone_mensile", "Corrispettivo mensile convenuto", aiuto="L'ultimo canone dovuto, con gli aggiornamenti."),
            _data("locc_data_inizio_mora", "Inizio della mora nella restituzione", aiuto="Di regola il giorno dopo la cessazione del contratto."),
            _data("locc_data_riconsegna", "Riconsegna dell'immobile", aiuto="Vuoto se non ancora restituito: il calcolo arriva a oggi."),
            _numero("locc_importi_versati", "Somme già versate per l'occupazione"),
        ],
    },
    "revocatoria_ordinaria": {
        "azione": "Calcola la prescrizione",
        "campi": [
            _data("rev_data_atto", "Data dell'atto di disposizione"),
            _data("rev_data_trascrizione", "Trascrizione dell'atto", aiuto="Per gli atti soggetti a pubblicità la prescrizione decorre da qui."),
            _data("rev_data_notifica_domanda", "Notificazione della citazione in revocatoria", aiuto="Vuoto se la causa non è ancora iniziata."),
            _si_no("rev_atto_gratuito_registrato", "Atto gratuito su beni registrati, successivo al credito",
                   aiuto="Pignoramento diretto entro un anno dalla trascrizione (art. 2929-bis c.c.)."),
        ],
    },
}


def schema_calcolatore(tool_id: str) -> Dict[str, Any] | None:
    return SCHEMI_CALCOLATORI.get(str(tool_id or "").strip())


def strumenti_con_schema() -> List[str]:
    return sorted(SCHEMI_CALCOLATORI)
