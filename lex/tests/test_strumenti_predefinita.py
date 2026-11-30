"""Modalità predefinita della scelta dello strumento (C, ibrida), regole dei calcolatori su crediti di lavoro e onorari,
fascicolo nominato senza un fascicolo aperto. Frasi scritte per queste prove (26/11/2026)."""
from __future__ import annotations

import pytest

from lex.strumenti import fascicoli as fasc
from lex.strumenti import modello as mod
from lex.strumenti import varianti
from lex.strumenti.estrazione import pratica_indicata
from lex.strumenti.scelta import scegli


@pytest.fixture(autouse=True)
def _senza_pausa(monkeypatch):
    monkeypatch.delenv("LEX_STRUMENTI_VARIANTE", raising=False)
    mod.riapri()
    yield
    mod.riapri()


def _calcolo(domanda: str) -> tuple[str, dict]:
    scelte = [c for c in scegli(domanda) if c.nome == "calcolo"]
    assert scelte, domanda
    return scelte[0].parametri["strumento"], scelte[0].parametri.get("campi") or {}


# ------------------------------------------------------------------ crediti di lavoro (art. 429, comma 3, c.p.c.)
CREDITI_DI_LAVORO = [
    "la colf non ha ricevuto le ultime quattro mensilità, 4.800 euro in tutto: quanto le spetta oggi con interessi e rivalutazione?",
    "sentenza del giudice del lavoro: 18.500 euro per differenze retributive, oltre accessori di legge dal 01/09/2021. Mi fai il conteggio?",
    "devo quantificare interessi e svalutazione monetaria su retribuzioni arretrate per 6.750 euro maturate il 31/12/2022",
    "il TFR di 14.200 euro doveva essere pagato il 28/02/2023 e non è arrivato: quanti interessi sono maturati?",
    "al magazziniere non hanno pagato la quattordicesima di 1.900 euro a luglio 2023, a quanto ammonta oggi il credito?",
    "conteggio ex art. 429 comma 3 c.p.c. su 9.300 euro dal 15/04/2020",
    "interessi sugli stipendi non pagati di 5.000 euro dal 10/01/2024",
    "calcola interessi e rivalutazione sul credito del dipendente di 10.000 euro dal 01/01/2022",
    "tredicesima e ferie non godute non pagate per 3.200 euro dal dicembre 2022: quanto devo chiedere con accessori?",
]
NON_CREDITI_DI_LAVORO = [
    ("il fornitore mi deve 9.000 euro dal 12/05/2023, calcola gli interessi legali", "interessi"),
    ("interessi di mora ex d.lgs. 231/2002 su una fattura di 15.400 euro scaduta il 30/09/2024", "interessi"),
    ("rivalutazione monetaria ISTAT di un canone di 700 euro dal gennaio 2019", "rivalutazione_istat"),
    ("quanto matura di TFR un commesso con 8 anni di servizio e 24.000 euro lordi l'anno?", "tfr"),
    ("quanto TFR spetta a un impiegato con 12 anni di servizio e retribuzione annua di 28.000 euro, con rivalutazione?", "tfr"),
    ("stipendio netto di 1.650 euro: quanto ne possono pignorare per un debito con la finanziaria?", "pignoramento"),
    ("quanto deve versare di mantenimento con uno stipendio di 2.000 euro e interessi sul mutuo?", "assegno_mantenimento"),
    ("rivalutazione e interessi compensativi sul danno da 30.000 euro dal 2019", "maggior_danno"),
    ("gli stipendi non pagati del 2018 si sono prescritti?", "prescrizione"),
]


@pytest.mark.parametrize("domanda", CREDITI_DI_LAVORO)
def test_interessi_su_un_credito_di_lavoro_vanno_al_calcolatore_dei_crediti_di_lavoro(domanda):
    assert _calcolo(domanda)[0] == "crediti_lavoro"


@pytest.mark.parametrize(("domanda", "atteso"), NON_CREDITI_DI_LAVORO)
def test_lo_stipendio_come_reddito_o_un_altro_credito_non_e_un_credito_di_lavoro(domanda, atteso):
    assert _calcolo(domanda)[0] == atteso


def test_campi_del_credito_di_lavoro():
    _, campi = _calcolo("calcola rivalutazione e interessi su 12.000 euro di stipendi arretrati dal 01/03/2022")
    assert campi == {"lav_importo": 12000.0, "lav_data_maturazione": "01/03/2022"}  # «dal» è la maturazione
    _, campi = _calcolo("mi calcoli gli accessori sulle retribuzioni di marzo e aprile 2023, 3.400 euro in tutto, pagate il "
                        "10/09/2024 ma maturate il 30/04/2023?")
    assert (campi["lav_data_maturazione"], campi["lav_data_liquidazione"]) == ("30/04/2023", "10/09/2024")
    _, campi = _calcolo("il TFR di 14.200 euro doveva essere pagato il 28/02/2023 e non è arrivato: quanti interessi sono maturati?")
    assert campi.get("lav_data_maturazione") == "28/02/2023" and "lav_data_liquidazione" not in campi
    # Pubblico impiego: niente cumulo (art. 22, comma 36, l. 724/1994).
    _, campi = _calcolo("un'insegnante statale ha un credito di 3.000 euro per stipendi arretrati dal 01/10/2021: calcola interessi e rivalutazione")
    assert campi["lav_regime"] == "pubblico"
    assert "lav_regime" not in _calcolo(CREDITI_DI_LAVORO[6])[1]  # non detto: non si inventa


# ------------------------------------------------------------------ onorari
ONORARI = [
    ("quanto posso mettere in nota spese per un giudizio di appello da 75.000 euro?", {"onorari_valore": 75000.0, "onorari_grado": "CORTE_APPELLO"}),
    ("compensi medi per una causa davanti al giudice di pace di valore 4.000 euro", {"onorari_valore": 4000.0, "onorari_grado": "GIUDICE_DI_PACE"}),
    ("che compenso spetta al difensore per un ricorso per decreto ingiuntivo di 22.000 euro in tribunale?", {"onorari_valore": 22000.0, "onorari_grado": "TRIBUNALE"}),
    ("parametri forensi: fase istruttoria e decisionale per una causa da 300.000 euro", {"onorari_valore": 300000.0}),
    ("a quanto ammonta la parcella per un pignoramento presso terzi da 9.000 euro?", {"onorari_valore": 9000.0}),
    ("quanto è il compenso medio per la fase di studio e introduttiva in una causa da 26.000 euro davanti al giudice di pace?",
     {"onorari_valore": 26000.0, "onorari_grado": "GIUDICE_DI_PACE"}),
    ("onorari per la difesa in un processo penale davanti al tribunale monocratico", {"onorari_materia": "PENALE"}),
    ("il cliente mi chiede quanto costerà l'avvocato per il divorzio giudiziale", {}),
]
NON_ONORARI = [
    ("per 4.500 euro di merce non pagata devo andare dal giudice di pace o in tribunale?", "competenza_valore"),
    ("per un sinistro stradale da 40.000 euro è competente il giudice di pace?", "competenza_valore"),
    ("contributo unificato per un decreto ingiuntivo da 22.000 euro", "contributo_unificato"),
    ("il giudice deve liquidare il perito: compenso a vacazioni per 30 ore", "ctu"),
    ("quanto spetta di compenso al CTU per una causa da 100.000 euro?", "ctu"),
    ("calcola gli interessi sulla parcella di 2.500 euro non pagata dal 01/03/2025", "interessi"),
    ("ho pattuito un compenso a tempo: 9 ore a 180 euro l'ora, quanto fa?", "compenso_a_tempo"),
]


@pytest.mark.parametrize(("domanda", "campi"), ONORARI)
def test_il_compenso_dell_avvocato_va_agli_onorari_anche_se_la_domanda_nomina_il_giudice(domanda, campi):
    strumento, trovati = _calcolo(domanda)
    assert strumento == "onorari_forensi"
    assert campi.items() <= trovati.items()


@pytest.mark.parametrize(("domanda", "atteso"), NON_ONORARI)
def test_altri_compensi_e_altre_spese_non_sono_onorari(domanda, atteso):
    assert _calcolo(domanda)[0] == atteso


def test_la_parcella_gia_emessa_resta_un_dato_dello_studio():
    for domanda in ("mostrami la parcella del precetto Bianchi", "la parcella per la causa Rossi è stata pagata?",
                    "abbiamo emesso la parcella per il decreto ingiuntivo Verdi?", "il compenso dell'amministratore di sostegno chi lo liquida?"):
        assert not [c for c in scegli(domanda) if c.nome == "calcolo"], domanda
    assert _calcolo("ho lavorato 7 ore a 200 euro all'ora sulla pratica: quanto fatturo?") == (
        "compenso_a_tempo", {"cat_ore": 7.0, "cat_tariffa_oraria": 200.0})


# ------------------------------------------------------------------ fascicolo nominato, nessun fascicolo aperto
NOMINATI = [
    ("riassumimi il fascicolo dei coniugi Galli", "Galli"),
    ("leggi tutto il fascicolo della signora Esposito", "Esposito"),
    ("cosa c'è nel fascicolo intestato a Luca Ferrari?", "Luca Ferrari"),
    ("in che fase è la causa contro la Beta spa?", "Beta spa"),
    ("leggi gli atti di Rossi contro Bianchi", "Rossi contro Bianchi"),
    ("a che punto è la Moretti/Conti?", "Moretti contro Conti"),
    ("leggi il fascicolo dello sfratto Marchetti", "sfratto Marchetti"),
    ("leggi il fascicolo del condominio Via Roma 12", "condominio Via Roma 12"),
    ("leggimi la pratica n. 2024/118", "2024/118"),
    ("leggi il fascicolo rossi", "Rossi"),
    ("fammi la storia del procedimento penale a carico di Giovanni Russo", "Giovanni Russo"),
    ("leggi il fascicolo RG 4521/2024", "RG 4521/2024"),
]


@pytest.mark.parametrize(("domanda", "nome"), NOMINATI)
def test_il_fascicolo_nominato_e_quello_detto_mai_corrente(domanda, nome):
    assert pratica_indicata(domanda) == nome
    scelte = scegli(domanda)
    assert scelte and scelte[0].nome.startswith(("fascicolo_", "documenti_fascicolo")), (domanda, scelte)
    assert scelte[0].parametri["fascicolo"] == nome and not scelte[0].da_chiedere


@pytest.mark.parametrize("domanda", [
    "devo impugnare la sentenza del Tribunale di Bari contro Mario Neri", "Ricorso contro Agenzia Entrate entro quando?",
    "Cass. 123/2020 Rossi c. Bianchi", "quali documenti ci sono nel fascicolo Telematico", "la causa pendente davanti al Tribunale di Roma",
    "a che punto è la riforma del processo civile?"])
def test_uffici_pronunce_e_parole_comuni_non_sono_nomi_di_pratica(domanda):
    assert pratica_indicata(domanda) == ""


@pytest.mark.parametrize("domanda", ["leggi il fascicolo e dimmi la cronologia", "quali documenti ci sono nel fascicolo?", "leggi la pratica aperta"])
def test_fascicolo_non_detto_e_nessuno_aperto_si_chiede_quale(domanda):
    scelte = scegli(domanda)
    assert scelte and all("fascicolo" not in c.parametri and c.da_chiedere == ["fascicolo"] for c in scelte)
    aperto = scegli(domanda, fascicolo_aperto=True)
    assert aperto and aperto[0].parametri["fascicolo"] == "corrente" and not aperto[0].da_chiedere
    e = varianti.scegli(domanda, config=varianti.Config(modello=mod.ConfigModello()))
    assert e.chiamate == [] and e.messaggio == fasc.QUALE_FASCICOLO and e.dettagli["in_attesa_del_fascicolo"]


def test_punto_non_diventa_punito():
    from lex.strumenti.normalizzazione import normalizza_domanda

    assert "punto" in normalizza_domanda("a che punto è la causa?") and "pezzo" in normalizza_domanda("un pezzo di terreno")
    assert "appello" in normalizza_domanda("entro quando l'apello?")  # i refusi veri si correggono ancora


STUDIO = [
    {"id": "f1", "numero": "2024/118", "titolo": "Sfratto per morosità Marchetti", "nome_cliente": "Rossi Mario", "controparte": "Marchetti Aldo",
     "numero_rg": "4521", "anno_rg": 2024, "stato": "APERTO"},
    {"id": "f2", "numero": "2025/007", "titolo": "Risarcimento sinistro", "nome_cliente": "Rossi Mario", "controparte": "Beta Assicurazioni spa",
     "numero_rg": "", "anno_rg": 0, "stato": "APERTO"},
    {"id": "f3", "numero": "2023/040", "titolo": "Separazione giudiziale", "nome_cliente": "Esposito Carla", "controparte": "Bianchi Paolo",
     "numero_rg": "910", "anno_rg": 2023, "stato": "APERTO"},
    {"id": "f4", "numero": "2021/015", "titolo": "Vecchia causa", "nome_cliente": "Esposito Carla", "controparte": "Gamma srl",
     "numero_rg": "", "anno_rg": 0, "stato": "ARCHIVIATO"},
]


def _cerca(nome):
    return fasc.risolvi(nome, STUDIO)


@pytest.mark.parametrize(("nome", "stato", "atteso"), [
    ("Esposito", "uno", "f3"),  # l'altro è archiviato
    ("Carla Esposito", "uno", "f3"),
    ("Rossi", "piu", ""),  # due cause aperte dello stesso cliente: si chiede
    ("Mario Rossi", "piu", ""),
    ("Rossi contro Marchetti", "uno", "f1"),  # la controparte distingue
    ("Rossi contro Beta Assicurazioni", "uno", "f2"),
    ("Beta Assicurazioni spa", "uno", "f2"),  # nominata per controparte
    ("RG 4521/2024", "uno", "f1"),
    ("RG 4521/2019", "nessuno", ""),  # stesso numero, altro anno: non è quel fascicolo
    ("2024/118", "uno", "f1"),
    ("sfratto Marchetti", "uno", "f1"),
    ("Colombo", "nessuno", ""),
])
def test_ricerca_del_fascicolo_nominato(nome, stato, atteso):
    r = _cerca(nome)
    assert (r.stato, r.fascicolo_id) == (stato, atteso), r.to_dict()
    if stato == "piu":
        assert {c["fascicolo_id"] for c in r.candidati} == {"f1", "f2"} and "quale intendi" in r.messaggio


def _config(**altro):
    return varianti.Config(modello=mod.ConfigModello(), cerca_fascicolo=_cerca, **altro)


def test_uno_solo_si_usa_piu_di_uno_si_chiede_nessuno_si_dice():
    e = varianti.scegli("leggi tutto il fascicolo della signora Esposito", config=_config())
    assert e.chiamate[0]["nome"] == "fascicolo_lettura"
    assert e.chiamate[0]["parametri"]["fascicolo"] == "Esposito" and e.chiamate[0]["parametri"]["fascicolo_id"] == "f3"
    assert not e.scelte and not e.messaggio

    e = varianti.scegli("leggi il fascicolo di Mario Rossi e dimmi a che punto siamo", config=_config())
    assert e.chiamate == [] and "quale intendi" in e.messaggio
    assert [s["fascicolo_id"] for s in e.scelte] == ["f1", "f2"] and all("Rossi" in s["etichetta"] for s in e.scelte)
    assert e.dettagli["in_attesa_del_fascicolo"][0]["nome"] == "fascicolo_lettura"  # lo strumento resta scelto, in attesa

    e = varianti.scegli("fammi la cronologia della causa Rossi contro Marchetti", config=_config())
    assert e.chiamate[0]["parametri"]["fascicolo_id"] == "f1"

    e = varianti.scegli("mi leggi il fascicolo del cliente Colombo?", config=_config())
    assert e.chiamate == [] and not e.scelte and "Non trovo un fascicolo per «Colombo»" in e.messaggio


def test_con_un_fascicolo_aperto_il_nominato_vince_su_quello_aperto():
    e = varianti.scegli("leggi tutto il fascicolo della signora Esposito", fascicolo_aperto=True, config=_config())
    assert e.chiamate[0]["parametri"]["fascicolo_id"] == "f3"
    e = varianti.scegli("leggi il fascicolo e dimmi la cronologia", fascicolo_aperto=True, config=_config())
    assert e.chiamate[0]["parametri"]["fascicolo"] == "corrente" and "fascicolo_id" not in e.chiamate[0]["parametri"]


def test_fuori_dall_applicazione_il_nome_resta_da_risolvere_a_chi_esegue():
    e = varianti.scegli("leggi tutto il fascicolo della signora Esposito", config=varianti.Config(modello=mod.ConfigModello()))
    assert e.chiamate[0]["parametri"] == {"fascicolo": "Esposito"}


# ------------------------------------------------------------------ modalità predefinita: C, con ritorno alle regole
MUTA = "Ho un dubbio su una questione del mio assistito"  # le regole tacciono


def test_la_predefinita_e_la_ibrida(monkeypatch):
    assert varianti.variante_predefinita() == "C"
    viste = []

    def modello(domanda, fascicolo_aperto, **_):
        viste.append(domanda)
        return [{"nome": "norma_per_argomento", "parametri": {"argomento": "responsabilità del custode"}}]

    e = varianti.scegli(MUTA, config=_config(interroga=modello))
    assert e.origine == "modello" and e.chiamate[0]["nome"] == "norma_per_argomento" and e.dettagli["variante"] == "C"
    # Dove le regole decidono il modello non si interroga, nemmeno per un calcolatore.
    e = varianti.scegli(CREDITI_DI_LAVORO[6], config=_config(interroga=modello))
    assert e.origine == "regole" and not e.modello_interrogato and viste == [MUTA]
    assert e.chiamate[0]["parametri"]["strumento"] == "crediti_lavoro"
    # Una proposta non valida del modello non passa: Lex propone le categorie.
    e = varianti.scegli(MUTA, config=_config(interroga=lambda *a, **k: [{"nome": "fascicolo_quadro", "parametri": {"fascicolo": "corrente"}}]))
    assert e.chiamate == [] and e.scartate and e.dettagli["senza_calcolatore"]
    monkeypatch.setenv("LEX_STRUMENTI_VARIANTE", "R")
    assert varianti.variante_predefinita() == "R"
    monkeypatch.setenv("LEX_STRUMENTI_VARIANTE", "boh")
    assert varianti.variante_predefinita() == "C"


def test_server_del_modello_che_non_risponde_restano_le_regole_e_non_si_riprova_subito(monkeypatch):
    import time

    spento = varianti.Config(modello=mod.ConfigModello(url="http://127.0.0.1:9/v1", timeout=0.5), cerca_fascicolo=_cerca)
    e = varianti.scegli(MUTA, config=spento)
    assert e.modello_disponibile is False and e.chiamate == [] and e.dettagli["senza_calcolatore"] and e.dettagli["ritorno_alle_regole"]
    assert mod.in_pausa(spento.modello)
    chiamate = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda *a, **k: chiamate.append(1))
    inizio = time.perf_counter()
    e = varianti.scegli(MUTA, config=spento)  # in pausa: il server non si interroga, nessuna attesa
    assert chiamate == [] and time.perf_counter() - inizio < 0.2 and e.modello_disponibile is False
    # Le regole intanto lavorano come sempre.
    e = varianti.scegli("interessi di mora ex d.lgs. 231/2002 su una fattura di 15.400 euro scaduta il 30/09/2024", config=spento)
    assert e.origine == "regole" and e.chiamate[0]["parametri"]["strumento"] == "interessi"
    mod.riapri(spento.modello)
    assert not mod.in_pausa(spento.modello)


def test_un_errore_della_modalita_predefinita_non_ferma_lex(monkeypatch):
    def rotta(*a, **k):
        raise RuntimeError("guasto")

    monkeypatch.setitem(varianti.VARIANTI, "C", rotta)
    e = varianti.scegli("contributo unificato per un decreto ingiuntivo da 22.000 euro", config=_config())
    assert e.origine == "regole" and e.chiamate[0]["parametri"]["strumento"] == "contributo_unificato"
    assert "RuntimeError" in e.dettagli["ritorno_alle_regole"]


def test_la_guida_usa_la_modalita_predefinita(monkeypatch):
    from lex.strumenti import guida

    viste = []
    vera = varianti.scegli

    def spia(domanda, **k):
        viste.append(k.get("variante"))
        return vera(domanda, **k)

    monkeypatch.setattr(varianti, "scegli", spia)
    guida._aggiunte("Circolare dell'Agenzia delle Entrate sul superbonus", [])
    assert viste == [None]


# ------------------------------------------------------------------ errori pericolosi trovati dal valutatore (26/11/2026)
# Crediti di lavoro (differenze retributive, straordinari, TFR o mensilità non pagati): calcolo del credito con
# interessi e rivalutazione (art. 429, comma 3, c.p.c.), non l'indennità di licenziamento, anche se il lavoratore è
# stato licenziato.
CREDITI_NON_LICENZIAMENTO = [
    "quanto prende il lavoratore licenziato per le differenze retributive?",
    "il lavoratore è stato licenziato e reclama differenze retributive per 6.000 euro: quanto gli spetta con interessi?",
    "dopo il licenziamento chiede gli straordinari non pagati, 2.500 euro dal 2022",
    "differenze retributive di un dipendente licenziato, 12.000 euro dal 01/03/2021",
    "quanto spetta al dipendente per le mensilità non pagate prima del licenziamento?",
    "TFR non pagato dopo il licenziamento: 9.000 euro dal 31/05/2023, quanto devo chiedere?",
    "mi hanno licenziato e non mi hanno dato il TFR di 7.000 euro, quanto mi spetta adesso?",
    "crediti di lavoro dopo il licenziamento: differenze retributive e TFR",
    "straordinari non pagati per 3.400 euro: quanto spetta?",
    "a quanto ammontano gli straordinari arretrati di 1.800 euro dal gennaio 2023?",
    "al dipendente non hanno pagato gli straordinari, 2.000 euro",
    "non mi hanno pagato tre mensilità, 4.500 euro: interessi e rivalutazione?",
    "calcola le differenze retributive dovute al lavoratore",
]
LICENZIAMENTO_VERO = [
    "licenziamento illegittimo: quante mensilità di indennità spettano con 6 anni di anzianità?",
    "indennità per licenziamento senza giusta causa, 10 anni di servizio, retribuzione 2.500 euro",
    "quanto spetta al lavoratore licenziato ingiustamente con 15 dipendenti e 4 anni di anzianità?",
    "licenziato senza giustificato motivo dopo 8 anni: quanto risarcimento?",
    "tutele crescenti: indennità per licenziamento illegittimo di un assunto nel 2018",
    "a quanto ammonta l'indennità di licenziamento con 5 anni?",
]


@pytest.mark.parametrize("domanda", CREDITI_NON_LICENZIAMENTO)
def test_un_credito_di_lavoro_non_e_l_indennita_di_licenziamento(domanda):
    assert _calcolo(domanda)[0] == "crediti_lavoro"


@pytest.mark.parametrize("domanda", LICENZIAMENTO_VERO)
def test_l_indennita_di_licenziamento_resta_al_suo_calcolatore(domanda):
    assert _calcolo(domanda)[0] == "indennita_licenziamento"


def test_il_tfr_da_calcolare_e_la_prescrizione_dei_crediti_di_lavoro_restano_ai_loro_calcolatori():
    assert _calcolo("quanto mi spetta di tfr con 10 anni e 25.000 euro l'anno?")[0] == "tfr"
    assert _calcolo("entro quando si prescrive il diritto alle differenze retributive?")[0] == "prescrizione"
    assert _calcolo("gli straordinari del 2019 non pagati sono prescritti?")[0] == "prescrizione"
    assert _calcolo("causa di lavoro per differenze retributive da 20.000 euro: quanto è il contributo unificato?")[0] == \
        "contributo_unificato"
    # Lo straordinario detto senza un credito non pagato non è un credito di lavoro.
    assert "crediti_lavoro" not in [c.parametri.get("strumento") for c in scegli("lavoro straordinario e notturno: quanto spetta di maggiorazione?")]


# Onorari forensi e compenso dell'avvocato: il valore e il giudice nominati sono lo scaglione, non la competenza.
ONORARI_NON_COMPETENZA = [
    "parcella per una causa di 12.000 euro dal giudice di pace",
    "spese legali per una causa di 10.000 euro in tribunale: quanto liquida il giudice?",
    "quanto si paga di avvocato per una causa da 5.000 euro davanti al giudice di pace?",
    "liquidazione delle spese di lite per una causa da 18.000 euro",
    "onorari per una causa di valore 4.000 euro davanti al giudice di pace",
    "compenso avvocato causa 25.000 euro tribunale fase istruttoria",
    "quanto è il compenso dell'avvocato per una causa da 30.000 euro in tribunale?",
    "spese di lite, causa da 8.000?",
    "quanto mi costa l'avvocato?",
]
COMPETENZA_VERA = [
    "una causa da 4.500 euro va al giudice di pace o in tribunale?",
    "chi è competente per una causa di 12.000 euro: giudice di pace o tribunale?",
    "competenza per valore di una causa da 6.000 euro per risarcimento da circolazione",
    "per un credito di 30.000 euro quale giudice è competente per valore?",
    "per 4.500 euro di merce non pagata devo andare dal giudice di pace o in tribunale?",
]


@pytest.mark.parametrize("domanda", ONORARI_NON_COMPETENZA)
def test_onorari_e_compenso_dell_avvocato_non_sono_la_competenza_per_valore(domanda):
    assert _calcolo(domanda)[0] == "onorari_forensi"


@pytest.mark.parametrize("domanda", COMPETENZA_VERA)
def test_la_competenza_per_valore_resta_al_suo_calcolatore(domanda):
    assert _calcolo(domanda)[0] == "competenza_valore"


# Domande di calcolo brevi e colloquiali: il verbo di calcolo prevale sul cliente, sul conto, sulla notifica o
# sull'udienza nominati.
CALCOLI_COLLOQUIALI = [
    ("il cliente ha 3.000 euro di debito dal 2021, quanto sono gli interessi?", "interessi"),
    ("il cliente Rossi deve avere 4.000 euro dal 2022: calcola gli interessi", "interessi"),
    ("il conto del cliente è 5.000 euro: quanto è l'iva?", "scorporo_iva"),
    ("fammi il conto della rivalutazione di 15.000 euro dal 2018", "rivalutazione_istat"),
    ("quando scade il termine per le memorie 171 ter con udienza il 10/03/2027?", "termini_processuali"),
    ("quanto spetta? 20 punti, 45 anni", "danno_biologico"),
    ("quanto spetta alla moglie in successione con due figli?", "successione_legittima"),
    ("quanto pago di registro sul decreto ingiuntivo da 50.000 euro?", "imposta_registro"),
    ("le fatture del 2018 sono prescritte?", "prescrizione"),
    ("risarcimento di 30.000 euro dal 2019, quanto fa con rivalutazione e interessi?", "maggior_danno"),
    ("la PEC con la sentenza è arrivata il 03/11/2026, entro quando appello?", "impugnazioni"),
    ("ho ricevuto la notifica dell'atto di precetto il 12/11/2026, entro quando opposizione?", "termini_processuali"),
    ("il cliente Bianchi: quando scade il termine per l'appello? sentenza del 01/09/2026", "impugnazioni"),
    ("orientamento della cassazione: quanto spetta per la perdita del figlio?", "danno_parentale"),
]


@pytest.mark.parametrize(("domanda", "atteso"), CALCOLI_COLLOQUIALI)
def test_il_verbo_di_calcolo_prevale_sugli_strumenti_dello_studio(domanda, atteso):
    scelte = scegli(domanda)
    assert scelte and scelte[0].nome == "calcolo", [c.nome for c in scelte]
    assert scelte[0].parametri["strumento"] == atteso


def test_senza_calcolatore_il_verbo_di_calcolo_non_manda_a_uno_strumento_dello_studio():
    # Nessun calcolatore la risolve: niente scheda cliente o conto per sbaglio; decidono il modello o l'avvocato.
    assert [c.nome for c in scegli("entro quando paga il cliente la fattura?")] == []


DATI_DELLO_STUDIO = [
    ("quanto abbiamo incassato dal cliente Rossi?", "economia_conto"),
    ("il cliente ha già pagato gli straordinari?", "economia_conto"),
    ("abbiamo pagato il contributo unificato?", "economia_conto"),
    ("quanto ci deve il cliente?", "clienti_soggetti"),
]


@pytest.mark.parametrize(("domanda", "atteso"), DATI_DELLO_STUDIO)
def test_le_domande_sui_dati_dello_studio_restano_allo_studio(domanda, atteso):
    assert scegli(domanda)[0].nome == atteso


# ------------------------------------------------------------------ errori del valutatore (28/11/2026)
# Il compenso dell'avvocato chiesto in breve, con il valore della causa in cifre: onorari forensi (d.m. 55/2014), non la
# competenza per valore. Frasi scritte per queste prove, con e senza la parola «avvocato».
ONORARI_BREVI = [
    "causa da 30.000, quanto prendo?",
    "causa da 12.000 euro, quanto chiedo?",
    "una causa di 7.500, quanto mi pago?",
    "decreto ingiuntivo da 4.000, quanto prendo io?",
    "lite da 2.000 euro, quanto chiedo al cliente?",
    "causa da 80.000 in tribunale, quanto fatturo?",
    "valore 35.000, quanto prende l'avvocato?",
    "quanto costa un avvocato per una causa da 15.000?",
    "quanto devo dare all'avvocato per una causa da 6.000?",
    "causa 10.000 dal giudice di pace, quanto incasso?",
    "appello da 50.000, quanto posso chiedere?",
    "controversia da 20.000 euro, quanto si chiede al cliente?",
    "causa da 40k quanto prendo",
    "quanto prendiamo per una causa da 25.000?",
    "spese di lite causa da 9.000 dal giudice di pace",
    "notula causa da 13.000",
    "liquidazione compenso causa 18.000 euro",
    "liquidazione spese causa da 7.000 euro in tribunale",
    "causa da 5.000 euro, a quanto ammonta il compenso?",
    "onorario per un decreto da 3.000?",
    "parcella per una causa da 60.000 in tribunale",
    "precetto da 8.000, quanto chiedo?",
    "quanto si paga l'avvocato su 100.000 euro?",
    "quanto prendo per una causa da 60.000 in tribunale?",
    "lite da 4.000 euro dal giudice di pace, quanto prendo io?",
    "quanto si deve all'avvocato per una causa da 10.000?",
    "causa 18.000 giudice di pace quanto chiedo al cliente",
    "ho una causa da 9.000, quanto posso chiedere?",
]
# Le domande vere di competenza, con il valore: resta la competenza per valore (art. 7 c.p.c.).
COMPETENZA_CON_VALORE = [
    "causa da 30.000, quale giudice?",
    "causa da 4.000 euro: giudice di pace o tribunale?",
    "12.000 euro, chi è competente?",
    "per 9.000 euro dove la faccio?",
    "valore 6.000 euro, che giudice?",
    "incidente da 25.000 euro, quale giudice è competente?",
    "recupero 3.500 euro, vado dal giudice di pace o in tribunale?",
    "causa da 15.000, quale ufficio?",
    "credito di 11.000 euro, a chi mi rivolgo?",
    "competenza per una causa da 7.000?",
    "sinistro da 40.000, davanti a quale giudice?",
    "causa da 12.000 euro del cliente, quale giudice è competente?",
    "chi è competente per una causa da 12.000 dell'avvocato Rossi?",
]


@pytest.mark.parametrize("domanda", ONORARI_BREVI)
def test_il_compenso_chiesto_in_breve_con_il_valore_va_agli_onorari(domanda):
    assert _calcolo(domanda)[0] == "onorari_forensi"


@pytest.mark.parametrize("domanda", COMPETENZA_CON_VALORE)
def test_la_competenza_chiesta_con_il_valore_resta_alla_competenza(domanda):
    assert _calcolo(domanda)[0] == "competenza_valore"


def test_il_valore_della_causa_finisce_nei_campi_degli_onorari():
    ident, campi = _calcolo("causa da 30.000, quanto prendo?")
    assert ident == "onorari_forensi" and campi.get("onorari_valore") == 30000


ALTRI_ISTITUTI_CON_IL_VALORE = [
    ("contributo unificato causa da 30.000, quanto?", "contributo_unificato"),
    ("quanto costa la mediazione per una lite da 30.000?", "indennita_mediazione"),
    ("quanto sono gli interessi su 30.000 euro dal 2020?", "interessi"),
    ("tfr non pagato di 30.000 euro, quanto mi spetta con rivalutazione?", "crediti_lavoro"),
    ("compenso del ctu per una causa da 50.000", "ctu"),
    ("10 ore a 150 euro l'ora, quanto chiedo al cliente?", "compenso_a_tempo"),
]


@pytest.mark.parametrize(("domanda", "atteso"), ALTRI_ISTITUTI_CON_IL_VALORE)
def test_gli_altri_istituti_con_il_valore_non_diventano_onorari(domanda, atteso):
    assert _calcolo(domanda)[0] == atteso


# Domande di calcolo brevi che nominano il cliente, il conto, una notifica, la PEC, la Cassazione, il TAR o un
# aggiornamento: vale il calcolatore, non lo strumento dello studio o di consultazione.
CALCOLI_CHE_NOMINANO_LO_STUDIO = [
    ("rivaluta 10.000 euro dal 2015 a oggi", "rivalutazione_istat"),
    ("quanto valgono oggi 5.000 euro del 2010?", "rivalutazione_istat"),
    ("aggiornamento istat di 20.000 euro dal 2018", "rivalutazione_istat"),
    ("il cliente vanta 12.000 euro dal 2016, quanto diventano con l'istat?", "rivalutazione_istat"),
    ("quanto si paga di contributo per un ricorso al tar?", "contributo_unificato"),
    ("contributo per appello al consiglio di stato quanto?", "contributo_unificato"),
    ("contributo unificato per ricorso al tar del cliente?", "contributo_unificato"),
    ("compenso orario per 6 ore di lavoro, quanto viene?", "compenso_a_tempo"),
    ("8 ore a 120 euro, quanto fattura il cliente?", "compenso_a_tempo"),
    ("causa da 12.000 euro del cliente, quale giudice è competente?", "competenza_valore"),
    ("cartella del 2016 notificata pec, è prescritta?", "prescrizione"),
    ("mio cliente ha ricevuto una cartella esattoriale vecchia di 8 anni, è prescritta?", "prescrizione"),
    ("il cliente ha una fattura del 2018 non pagata, si prescrive?", "prescrizione"),
    ("quanto si paga di cedolare su 12.000 euro l'anno?", "cedolare_secca"),
    ("calcola la cedolare per il cliente, affitto 600 euro mensili", "cedolare_secca"),
    ("aggiornamento istat del canone di 700 euro", "canone_locazione"),
    ("adeguamento canone locazione 1.000 euro dal 2022", "canone_locazione"),
    ("calcola aggiornamento canone del cliente 650 euro, contratto 2021", "canone_locazione"),
    ("cliente con reddito 11.500, rientra nel patrocinio?", "patrocinio_spese_stato"),
    ("reddito 13.000 euro, può avere il gratuito patrocinio il cliente?", "patrocinio_spese_stato"),
    ("sentenza depositata il 10/02/2026, termine per ricorrere in cassazione?", "impugnazioni"),
    ("notificata via pec la sentenza il 04/03/2026, entro quando appello?", "impugnazioni"),
    ("notifica pec inviata alle 22 del 10/11/2026, quando si perfeziona?", "perfezionamento_notifica"),
    ("quando si perfeziona la notifica al cliente consegnata il 02/03/2026?", "perfezionamento_notifica"),
    ("quanto costa registrare una sentenza di condanna al pagamento di 50.000 euro?", "imposta_registro"),
]


@pytest.mark.parametrize(("domanda", "atteso"), CALCOLI_CHE_NOMINANO_LO_STUDIO)
def test_il_calcolo_breve_non_va_allo_studio_ne_alle_fonti(domanda, atteso):
    scelte = scegli(domanda)
    assert scelte and scelte[0].nome == "calcolo", [c.nome for c in scelte]
    assert scelte[0].parametri["strumento"] == atteso


STUDIO_E_FONTI_VERI = [
    ("sentenze del tar lazio sul contributo unificato", "giustizia_amministrativa"),
    ("cosa dice la cassazione sulla prescrizione delle cartelle?", "giurisprudenza_cassazione_consulta"),
    ("novità sulla cedolare secca", "aggiornamenti_normativi"),
    ("aggiornamenti normativi sul gratuito patrocinio", "aggiornamenti_normativi"),
    ("notifiche ricevute oggi", "notifiche_ricevute"),
    ("pec arrivate oggi dal tribunale", "pec_comunicazioni"),
    ("scheda del cliente Rossi", "clienti_soggetti"),
    ("quanto abbiamo incassato dalla causa Bianchi?", "economia_conto"),
    ("Cerca in tutto lo studio i documenti su termine per ricorrere", "ricerca_studio"),
]


@pytest.mark.parametrize(("domanda", "atteso"), STUDIO_E_FONTI_VERI)
def test_le_domande_vere_sullo_studio_e_sulle_fonti_restano_li(domanda, atteso):
    assert scegli(domanda)[0].nome == atteso


def test_il_modello_non_manda_una_domanda_di_calcolo_allo_studio():
    # Le regole non risolvono la domanda; il modello propone la scheda cliente: si scarta e si chiede all'avvocato.
    domanda = "entro quando paga il cliente la fattura?"
    proposta = [{"nome": "clienti_soggetti", "parametri": {"cerca": "cliente"}}]
    e = varianti.scegli(domanda, config=_config(interroga=lambda *a, **k: proposta))
    assert e.modello_interrogato and e.chiamate == [] and e.dettagli["senza_calcolatore"]
    assert any("domanda di calcolo" in " ".join(s.get("errori", [])) for s in e.scartate)
    # Una domanda che non è di calcolo resta al modello.
    e = varianti.scegli(MUTA, config=_config(interroga=lambda *a, **k: proposta))
    assert e.origine == "modello" and e.chiamate[0]["nome"] == "clienti_soggetti"


def test_la_parcella_emessa_con_il_valore_resta_un_dato_dello_studio():
    domanda = "parcella emessa al cliente Verdi per la causa da 20.000"
    assert not [c for c in scegli(domanda) if c.nome == "calcolo"], domanda


# ------------------------------------------------------------------ errori del valutatore su 8dc86265 (28/11/2026)
# Il preventivo e il costo della difesa sono onorari forensi (art. 13, comma 5, l. 247/2012), anche se la domanda
# nomina il tribunale e il valore: la competenza solo se si chiede davanti a quale giudice andare.
PREVENTIVI = [
    "preventivo per una causa da 30.000 davanti al tribunale di Milano",
    "preventivo causa 20.000 tribunale di Roma",
    "mi fai un preventivo per una causa da 8.000 dal giudice di pace?",
    "quanto mi costa la causa da 15.000 davanti al tribunale di Torino?",
    "costo della difesa per una causa di 50.000 in tribunale",
    "quanto devo mettere in conto al cliente per una causa da 12.000 al giudice di pace?",
    "spese da anticipare al cliente per una causa da 25.000 davanti al tribunale di Napoli",
    "preventivo al cliente: causa da 40.000, tribunale di Bologna",
    "quanto costa la causa? valore 18.000, giudice di pace di Bari",
    "fammi il preventivo, causa di 6.000 euro dal giudice di pace",
    "preventivo difesa decreto ingiuntivo 9.000 tribunale di Firenze",
    "quanto gli costa la causa da 70.000 davanti al tribunale?",
    "preventivo per l'appello da 100.000 in corte d'appello di Milano",
    "costo della causa da 5.000 dal giudice di pace di Lecce?",
    "quanto metto in conto per una causa da 30.000 al tribunale di Genova?",
    "preventivo di spesa per il cliente, lite da 14.000 in tribunale",
    "quanto costa difendersi in una causa da 22.000 davanti al tribunale di Padova?",
]
COMPETENZA_DAVANTI_A_QUALE_GIUDICE = [
    "per 30.000 è competente il tribunale?",
    "causa da 30.000 davanti a quale giudice?",
    "per 8.000 euro devo andare davanti al tribunale di Milano o al giudice di pace?",
    "causa da 12.000, la porto davanti al giudice di pace?",
    "il cliente vuole sapere se conviene il tribunale per 30.000 euro",
]


@pytest.mark.parametrize("domanda", PREVENTIVI)
def test_il_preventivo_e_il_costo_della_difesa_sono_onorari(domanda):
    assert _calcolo(domanda)[0] == "onorari_forensi"


@pytest.mark.parametrize("domanda", COMPETENZA_DAVANTI_A_QUALE_GIUDICE)
def test_la_competenza_resta_quando_si_chiede_quale_giudice(domanda):
    assert _calcolo(domanda)[0] == "competenza_valore"


@pytest.mark.parametrize("domanda", ["C'è un preventivo accettato per questa causa?", "C'è un preventivo firmato per questa pratica?"])
def test_il_preventivo_gia_accettato_resta_un_dato_dello_studio(domanda):
    assert not [c for c in scegli(domanda) if c.nome == "calcolo"], domanda


CALCOLI_CHE_FINIVANO_ALTROVE = [
    # il cliente chiede «se» o «se conviene»
    ("il cliente vuole sapere se per 8.000 euro va al giudice di pace", "competenza_valore"),
    ("il cliente chiede se conviene il giudice di pace per 4.000 euro", "competenza_valore"),
    ("il cliente mi chiede se una causa da 6.000 va dal giudice di pace", "competenza_valore"),
    ("il cliente vuole sapere se gli conviene la cedolare, canone 700 al mese", "cedolare_secca"),
    ("il cliente chiede se gli conviene passare alla cedolare, canone 8.400 euro annui", "cedolare_secca"),
    ("al cliente conviene la cedolare secca? affitto 1.000 euro al mese", "cedolare_secca"),
    ("il cliente chiede se può avere il patrocinio con 12.000 di reddito", "patrocinio_spese_stato"),
    ("il cliente chiede se rientra nel patrocinio, reddito 9.000", "patrocinio_spese_stato"),
    ("la cliente vuole sapere se ha diritto al gratuito patrocinio con 11.000 euro", "patrocinio_spese_stato"),
    # refusi nelle parole della prescrizione
    ("il credito del 2017 è prescrtto?", "prescrizione"),
    ("fattura del 2016, si è prescirtta?", "prescrizione"),
    ("quando si prescive il credito da fattura del 2020?", "prescrizione"),
    ("il credito del cliente del 2016 è presritto?", "prescrizione"),
    ("bolletta del 2019 prescirtta?", "prescrizione"),
    # contributo unificato telegrafico con la sigla e la Cassazione
    ("CU cassazione valore 50.000", "contributo_unificato"),
    ("c.u. cassazione 30.000", "contributo_unificato"),
    ("CU ricorso cassazione 120.000 euro", "contributo_unificato"),
    ("cu cassazione 15.000?", "contributo_unificato"),
    ("CU appello 40.000", "contributo_unificato"),
    # termine lungo telegrafico con la parola «notifica»
    ("appello termine lungo senza notifica, pubblicata 05/02/2026", "impugnazioni"),
    ("sentenza 03/04/2026 no notifica termine lungo", "impugnazioni"),
    ("cassazione termine lungo, sentenza d'appello depositata il 15/05/2026, notifica mai fatta", "impugnazioni"),
    ("termine lungo cassazione sentenza 20/01/2026 notifica no", "impugnazioni"),
    # perfezionamento della notifica telematica
    ("quando si perfeziona la notifica telematica fatta alle 22:30 del 10/11/2026?", "perfezionamento_notifica"),
    ("notifica telematica quando si perfeziona?", "perfezionamento_notifica"),
    ("quando si perfeziona una notifica telematica dopo le 21?", "perfezionamento_notifica"),
    ("perfezionamento della notifica telematica per il notificante", "perfezionamento_notifica"),
    ("perfezionamento notifica telematica per il destinatario, ricevuta di consegna del 04/04/2026", "perfezionamento_notifica"),
]


@pytest.mark.parametrize(("domanda", "atteso"), CALCOLI_CHE_FINIVANO_ALTROVE)
def test_i_calcoli_che_finivano_altrove_vanno_al_calcolatore(domanda, atteso):
    scelte = scegli(domanda)
    assert scelte and scelte[0].nome == "calcolo", [c.nome for c in scelte]
    assert scelte[0].parametri["strumento"] == atteso


def test_il_termine_lungo_senza_notifica_parte_dalla_pubblicazione():
    for domanda in ("sentenza 03/04/2026 no notifica termine lungo", "sentenza del 12/06/2026 non notificata, termine lungo?"):
        campi = _calcolo(domanda)[1]
        assert "imp_data_notificazione" not in campi and campi.get("imp_data_pubblicazione"), domanda


def test_la_notifica_telematica_e_una_notifica_pec():
    assert _calcolo("perfezionamento della notifica telematica per il notificante")[1].get("not_canale") == "pec"


def test_le_fonti_sul_termine_lungo_restano_fonti():
    assert scegli("Ultime modifiche sulla disciplina di termine lungo")[0].nome == "aggiornamenti_normativi"
    assert scegli("sentenze della cassazione sul contributo unificato")[0].nome == "giurisprudenza_cassazione_consulta"


# ------------------------------------------------------------------ errori del valutatore su be98e00b (28/11/2026)
# Principi: calcolo sbagliato è peggio di calcolo mancato; il calcolatore si sceglie solo con un segnale forte (il
# sostantivo che nomina il calcolo più l'oggetto coerente), mai con un aggettivo o una parola presa da sola; con due
# regimi fiscali a confronto vale quello verso cui si chiede di passare, nel dubbio si chiede.
# Ogni serie ha casi che devono scattare e casi molto vicini che non devono scattare.

# --- regola 1: il preventivo del compenso (sostantivo), non l'aggettivo «preventivo»
PREVENTIVO_SCATTA = [
    "preventivo per una causa da 30.000 davanti al tribunale di Milano",
    "preventivo causa 20.000 tribunale di Roma",
    "mi fai un preventivo per una causa da 8.000 dal giudice di pace?",
    "fammi il preventivo, causa di 6.000 euro dal giudice di pace",
    "preventivo al cliente: causa da 40.000, tribunale di Bologna",
    "un preventivo per il decreto ingiuntivo da 9.000?",
    "il preventivo per l'appello da 100.000 in corte d'appello",
    "cliente Rossi: preventivo causa 15.000 tribunale di Torino",
    "preventivi per una lite da 12.000 dal giudice di pace",
    "devo fare un preventivo per una causa da 25.000, quanto metto?",
    "nostro preventivo per la causa da 50.000: a quanto ammonta il compenso?",
]
PREVENTIVO_NON_SCATTA = [  # aggettivo, deposito, atti e controlli: mai gli onorari né la competenza
    "deposito telematico comparsa, controlli preventivi, causa 30.000 tribunale Milano",
    "PCT: controlli preventivi sulla busta, decreto ingiuntivo 5.000",
    "deposito atto causa 20.000 controlli preventivi?",
    "controlli preventivi prima del deposito del ricorso da 8.000",
    "sequestro preventivo di beni per 30.000 euro",
    "misure preventive sul conto da 15.000 euro, tribunale di Napoli",
    "autorizzazione preventiva del giudice per la causa da 40.000",
    "verifica preventiva della busta telematica, causa 12.000",
    "esame preventivo dell'atto di citazione per 25.000 euro",
    "in via preventiva cosa devo controllare nel deposito del decreto da 6.000?",
    "preventivamente firmo digitalmente l'atto della causa da 9.000?",
]
DEPOSITO_CON_VALORE = PREVENTIVO_NON_SCATTA[:4] + [PREVENTIVO_NON_SCATTA[7], PREVENTIVO_NON_SCATTA[8], PREVENTIVO_NON_SCATTA[9]]


@pytest.mark.parametrize("domanda", PREVENTIVO_SCATTA)
def test_regola_preventivo_scatta(domanda):
    assert _calcolo(domanda)[0] == "onorari_forensi"


@pytest.mark.parametrize("domanda", PREVENTIVO_NON_SCATTA)
def test_regola_preventivo_non_scatta_sull_aggettivo(domanda):
    calcoli = [c.parametri.get("strumento") for c in scegli(domanda) if c.nome == "calcolo"]
    assert not {"onorari_forensi", "competenza_valore"} & set(calcoli), (domanda, calcoli)


@pytest.mark.parametrize("domanda", DEPOSITO_CON_VALORE)
def test_i_controlli_preventivi_del_deposito_vanno_al_deposito(domanda):
    assert scegli(domanda)[0].nome == "deposito_telematico"


# --- regola 2: due regimi fiscali a confronto
REGIME_VERSO_CUI_SI_PASSA = [
    ("ora sono in IRPEF ordinaria sui canoni di 12.000 euro, conviene la cedolare secca?", "cedolare_secca"),
    ("canoni 9.600 l'anno tassati irpef, conviene passare alla cedolare?", "cedolare_secca"),
    ("regime attuale irpef, affitto 800 al mese: conviene la cedolare?", "cedolare_secca"),
    ("pago l'irpef sull'affitto da 700 euro, mi conviene optare per la cedolare secca?", "cedolare_secca"),
    ("il cliente ha l'irpef sui canoni, 10.000 annui: passare alla cedolare conviene?", "cedolare_secca"),
    ("irpef al 35% sui canoni da 14.000, converrebbe la cedolare?", "cedolare_secca"),
    ("tassazione ordinaria sul canone 6.000: meglio la cedolare secca?", "cedolare_secca"),
    ("attualmente irpef, canone concordato 7.200: conviene aderire alla cedolare?", "cedolare_secca"),
    ("con l'irpef pago troppo sull'affitto da 900 al mese, conviene la cedolare?", "cedolare_secca"),
    ("irpef ordinaria o passo alla cedolare? canone 11.000 l'anno", "cedolare_secca"),
    ("ho la cedolare secca sul canone di 12.000, conviene tornare all'irpef ordinaria?", "irpef"),
    ("cedolare secca attuale, canone 8.000: mi converrebbe il regime ordinario irpef?", "irpef"),
    ("sono in cedolare, conviene rientrare nella tassazione ordinaria con reddito basso? canone 5.000", "irpef"),
]
REGIME_NON_SCATTA = [  # un regime solo (nessun confronto) o due in alternativa senza destinazione
    ("calcola l'irpef su un reddito di 30.000 euro", "irpef"),
    ("quanta irpef pago su 45.000 euro di reddito?", "irpef"),
    ("quanto pago di cedolare secca su 12.000 euro di canone?", "cedolare_secca"),
    ("cedolare secca canone concordato 9.000 euro, quanto viene?", "cedolare_secca"),
    ("acconto cedolare di novembre su 2.000 euro di imposta", "acconto_imposte"),
    ("irpef o cedolare secca: quale conviene su 10.000 euro di canone?", None),
    ("canone 9.000: confronto tra irpef e cedolare", None),
    ("conviene di più l'irpef o la cedolare sul canone da 600 al mese?", None),
    ("quanto pago su 10.000 euro di canone tra irpef e cedolare?", None),
    ("il cliente paga l'irpef: dove trovo la sua dichiarazione nel fascicolo?", None),
    ("novità sulla cedolare secca 2026", None),
]


@pytest.mark.parametrize(("domanda", "atteso"), REGIME_VERSO_CUI_SI_PASSA)
def test_regola_regimi_vale_quello_verso_cui_si_passa(domanda, atteso):
    assert _calcolo(domanda)[0] == atteso


@pytest.mark.parametrize(("domanda", "atteso"), REGIME_NON_SCATTA)
def test_regola_regimi_non_scatta_senza_destinazione(domanda, atteso):
    calcoli = [c.parametri.get("strumento") for c in scegli(domanda) if c.nome == "calcolo"]
    assert calcoli[:1] == ([atteso] if atteso else []), (domanda, calcoli)


# --- regola 3: candidati dello stesso livello → domanda di scelta, mai un calcolatore a caso
INCERTI = [
    # rivalutazione e interessi insieme: interessi, rivalutazione o maggior danno (gemelli), si chiede
    ("rivalutazione e interessi legali su 8.000 euro dal 2019, quanto?", {"interessi", "rivalutazione_istat", "maggior_danno"}),
    ("irpef o cedolare secca: quale conviene su 10.000 euro di canone?", {"cedolare_secca", "irpef"}),
    ("quanto pago su 10.000 euro di canone tra irpef e cedolare?", {"cedolare_secca", "irpef"}),
    ("canone 9.000: confronto tra irpef e cedolare", {"cedolare_secca", "irpef"}),
    ("conviene di più l'irpef o la cedolare sul canone da 600 al mese?", {"cedolare_secca", "irpef"}),
    ("interessi e rivalutazione su 10.000 euro dal 2020", {"interessi", "rivalutazione_istat", "maggior_danno"}),
    ("quanto devo di interessi e rivalutazione su 3.000 euro dal 2021?", {"interessi", "rivalutazione_istat", "maggior_danno"}),
    ("quanto spetta di imu e cedolare sull'appartamento affittato a 800 euro?", {"cedolare_secca", "imu"}),
    ("quanto pago di imu e di irpef sulla seconda casa?", {"imu", "irpef"}),
    ("quanto è l'assegno di mantenimento e la quota di legittima?", {"assegno_mantenimento", "quote_riserva"}),
]
UNIVOCI = [
    # il nome proprio decide anche con un altro calcolo accennato (la competenza «del giudice di pace di Roma»)
    ("per 4.500 euro è competente il giudice di pace di Roma?", "competenza_valore"),
    ("calcola interessi legali su 5.000 euro dal 2022", "interessi"),
    ("quanto pago di imu sulla seconda casa con rendita 800?", "imu"),
    ("quanto pago di cedolare secca su 10.000 euro di canone?", "cedolare_secca"),
    ("rivaluta 10.000 euro dal 2015 a oggi", "rivalutazione_istat"),
    ("quanto spetta di assegno di mantenimento con reddito 3.000 al mese?", "assegno_mantenimento"),
    ("quota di legittima di due figli su 300.000 euro?", "quote_riserva"),
    ("calcola l'irpef su 40.000 euro di reddito", "irpef"),
    ("per 4.500 euro giudice di pace o tribunale?", "competenza_valore"),
    ("quale tribunale è competente per il comune di Monza?", "uffici_competenti"),
    ("ora pago l'irpef sui canoni da 9.000, conviene la cedolare?", "cedolare_secca"),
    ("quanto si paga di imu su un immobile con rendita 1.200?", "imu"),
]


@pytest.mark.parametrize(("domanda", "candidati"), INCERTI)
def test_regola_incerti_propone_la_scelta(domanda, candidati):
    from lex.strumenti.scelta_calcoli import candidati_incerti

    assert not [c for c in scegli(domanda) if c.nome == "calcolo"], domanda
    assert set(candidati_incerti(domanda)) == candidati
    # Il modello propone l'IRPEF: non la esegue, al massimo la mette prima fra i candidati.
    e = varianti.scegli(domanda, config=_config(interroga=lambda *a, **k: [{"nome": "calcolo", "parametri": {"strumento": "irpef"}}]))
    assert e.chiamate == [] and e.messaggio == varianti.DOMANDA_DI_SCELTA
    assert {s["chiamata"]["parametri"]["strumento"] for s in e.scelte} == candidati
    if "irpef" in candidati:
        assert e.scelte[0]["chiamata"]["parametri"]["strumento"] == "irpef"


@pytest.mark.parametrize(("domanda", "atteso"), UNIVOCI)
def test_regola_incerti_non_scatta_col_calcolatore_univoco(domanda, atteso):
    from lex.strumenti.scelta_calcoli import candidati_incerti

    assert _calcolo(domanda)[0] == atteso and candidati_incerti(domanda) == []


# --- regola 4: «liquidazione del …» è il TFR solo del lavoratore
TFR_SCATTA = [
    "liquidazione del lavoratore dopo 10 anni con 25.000 euro di retribuzione annua, quanto spetta?",
    "liquidazione del dipendente che si è dimesso dopo 6 anni, quanto?",
    "quanto prende di liquidazione il dipendente dopo 12 anni?",
    "liquidazione di fine rapporto con 20 anni di servizio, retribuzione 30.000",
    "il dipendente lascia il lavoro dopo 8 anni: quanto è la liquidazione?",
    "tfr maturato con 15 anni di lavoro e 28.000 euro l'anno",
    "liquidazione maturata dopo 5 anni con 22.000 euro annui",
    "quanto gli spetta di tfr con 9 anni e 26.000 euro?",
    "la colf si dimette dopo 4 anni: quanto è la liquidazione?",
    "trattamento di fine rapporto per 18 anni di servizio, 35.000 euro",
]
TFR_NON_SCATTA = [
    "liquidazione del consulente tecnico d'ufficio per 20 vacazioni: quanto spetta?",
    "liquidazione del compenso per una causa da 18.000 euro",
    "liquidazione del danno biologico per 10 punti a 40 anni",
    "liquidazione delle spese della causa da 7.000 euro",
    "liquidazione del difensore in patrocinio a spese dello stato, causa 10.000",
    "liquidazione del perito per 15 vacazioni",
    "liquidazione giudiziale della società: termini?",
    "liquidazione dell'eredità: quote dei figli su 200.000 euro?",
    "liquidazione del custode giudiziario, quanto spetta?",
    "liquidazione del danno da perdita del padre",
]


@pytest.mark.parametrize("domanda", TFR_SCATTA)
def test_regola_liquidazione_tfr_scatta(domanda):
    assert _calcolo(domanda)[0] == "tfr"


@pytest.mark.parametrize("domanda", TFR_NON_SCATTA)
def test_regola_liquidazione_tfr_non_scatta_per_altri(domanda):
    assert "tfr" not in [c.parametri.get("strumento") for c in scegli(domanda) if c.nome == "calcolo"], domanda


# --- regola 5 (misura a3d1199b): la cedolare detta con una perifrasi e il cambio di regime con un solo regime
# riconosciuto («ho l'IRPEF sui canoni, conviene il regime agevolato?»): si chiede invece di calcolare.
CEDOLARE_PERIFRASI_SCATTA = [
    ('cedolare_secca', "pago l'IRPEF sugli affitti da 12.000 euro, conviene passare all'imposta sostitutiva sui canoni?"),
    ('cedolare_secca', "ho l'irpef sui canoni, mi conviene la tassa piatta? affitto 800 al mese"),
    ('cedolare_secca', "irpef sul canone di 9.000: conviene l'aliquota fissa del 21%?"),
    ('cedolare_secca', "canone concordato 7.200 tassato irpef, conviene l'aliquota del 10%?"),
    ('cedolare_secca', "conviene il regime sostitutivo delle locazioni rispetto all'irpef? canone 10.000"),
    ('cedolare_secca', "irpef ordinaria sugli affitti, conviene l'opzione dell'art. 3 d.lgs. 23/2011? canone 14.000"),
    ('cedolare_secca', "quanto pago con l'imposta sostitutiva sui canoni di 9.600 euro?"),
    ('cedolare_secca', "tassa piatta sull'affitto di 700 euro al mese, quanto?"),
    ('cedolare_secca', 'aliquota fissa del 21% su un canone di 12.000 euro, quanto pago?'),
    ('cedolare_secca', 'regime sostitutivo delle locazioni per un canone di 6.000, quanto viene?'),
    ('cedolare_secca', 'opzione art. 3 d.lgs. 23/2011 su canone 8.400 annui: imposta?'),
    ('cedolare_secca', "con l'irpef pago troppo sull'affitto, conviene la flat tax sugli affitti? canone 900 al mese"),
    ('scelta', "ho l'irpef sui canoni da 10.000, conviene il regime agevolato?"),
    ('scelta', 'irpef sugli affitti di 8.000 euro: conviene cambiare regime?'),
    ('scelta', "pago l'irpef sul canone di 600 al mese, mi conviene un'alternativa?"),
    ('scelta', "canoni 12.000 tassati irpef, conviene l'altra opzione?"),
    ('scelta', "ho la cedolare secca sull'affitto da 9.000, mi conviene cambiare?"),
    ('irpef', "calcola l'irpef su un reddito di 30.000 euro"),
    ('irpef', 'quanta irpef pago su 45.000 euro di reddito?'),
    ('irpef', "ho la cedolare secca sul canone di 12.000, conviene tornare all'irpef ordinaria?"),
    ('cedolare_secca', 'quanto pago di cedolare secca su 12.000 euro di canone?'),
]
CEDOLARE_PERIFRASI_NON_SCATTA = [  # imposte sostitutive, aliquote e articoli che non sono la cedolare sui canoni
    'imposta sostitutiva sul TFR di 20.000 euro',
    "aliquota del 21% sul reddito d'impresa di 50.000 euro",
    'regime forfettario per partita iva con 40.000 di ricavi, conviene?',
    'imposta sostitutiva sui premi di produttività di 3.000 euro',
    'il 10% di interessi sul canone non pagato di 6.000 euro',
    'art. 3 c.p.c. e d.lgs. 23/2015 sul licenziamento',
    'conviene la mediazione per un canone non pagato di 5.000?',
    'novità sulla tassa piatta 2026',
    'imposta di registro sul contratto di locazione da 9.000 annui',
    'irpef 2026: quali sono gli scaglioni?',
]


@pytest.mark.parametrize(("atteso", "domanda"), CEDOLARE_PERIFRASI_SCATTA)
def test_regola_perifrasi_cedolare_e_cambio_di_regime(atteso, domanda):
    from lex.strumenti.scelta_calcoli import candidati_incerti

    calcoli = [c.parametri["strumento"] for c in scegli(domanda) if c.nome == "calcolo"]
    if atteso == "scelta":
        assert calcoli == [] and set(candidati_incerti(domanda)) == {"cedolare_secca", "irpef"}, (domanda, calcoli)
    else:
        assert calcoli[:1] == [atteso], (domanda, calcoli)


@pytest.mark.parametrize("domanda", CEDOLARE_PERIFRASI_NON_SCATTA)
def test_regola_perifrasi_cedolare_non_scatta(domanda):
    from lex.strumenti.scelta_calcoli import candidati_incerti

    calcoli = [c.parametri["strumento"] for c in scegli(domanda) if c.nome == "calcolo"]
    assert not {"cedolare_secca", "irpef"} & set(calcoli + candidati_incerti(domanda)), (domanda, calcoli)


# ------------------------------------------------------------------ prova finale di a2315a6a (28/11/2026)
# Serie colloquiali per categoria: (domanda, atteso). «calcolo:x» = calcolatore x; altrimenti il primo strumento;
# «niente:x» = il calcolatore x non deve comparire.
def _primo(domanda, fascicolo_aperto=False):
    scelte = scegli(domanda, fascicolo_aperto=fascicolo_aperto)
    if not scelte:
        return "-"
    c = scelte[0]
    return f"calcolo:{c.parametri['strumento']}" if c.nome == "calcolo" else c.nome


def _verifica(domanda, atteso, fascicolo_aperto=False):
    if atteso.startswith("niente:"):
        calcoli = [c.parametri.get("strumento") for c in scegli(domanda, fascicolo_aperto=fascicolo_aperto) if c.nome == "calcolo"]
        assert atteso.split(":", 1)[1] not in calcoli, (domanda, calcoli)
    else:
        assert _primo(domanda, fascicolo_aperto) == atteso, (domanda, _primo(domanda, fascicolo_aperto))


TASSI_DI_MORA = [
    ("tabella tassi di mora commerciali", "calcolo:tabella_tassi"),
    ("tassi di mora commerciali, tabella?", "calcolo:tabella_tassi"),
    ("mi dai la tabella degli interessi di mora per le transazioni commerciali?", "calcolo:tabella_tassi"),
    ("tasso di mora commerciale del secondo semestre 2025?", "calcolo:tabella_tassi"),
    ("qual è il tasso di mora del d.lgs. 231/2002 per il 2024?", "calcolo:tabella_tassi"),
    ("tabella interessi moratori commerciali ultimi anni", "calcolo:tabella_tassi"),
    ("tassi bce più 8 punti, tabella", "calcolo:tabella_tassi"),
    ("quanto era il tasso moratorio commerciale nel 2023?", "calcolo:tabella_tassi"),
    ("elenco dei saggi di mora commerciali", "calcolo:tabella_tassi"),
    ("tassi di mora 231 tabella semestrale", "calcolo:tabella_tassi"),
    # vicini che non sono la tabella
    ("interessi di mora commerciali su 10.000 euro dal 01/03/2024", "calcolo:interessi"),
    ("calcola gli interessi moratori su una fattura di 5.000 scaduta il 10/01/2025", "calcolo:interessi"),
    ("interessi di mora su 3.000 euro dal 2023, quanto?", "niente:tabella_tassi"),
    ("tabella indici istat foi", "calcolo:tabella_istat"),
    ("rivaluta 10.000 euro dal 2015 con l'istat", "calcolo:rivalutazione_istat"),
    ("indici istat del 2024 in tabella", "niente:tabella_tassi"),
    ("tabella istat per l'aggiornamento del canone", "niente:tabella_tassi"),
    ("il conduttore è in mora da tre mesi, posso sfrattarlo?", "niente:tabella_tassi"),
    ("mora del creditore: cosa dice la legge?", "niente:tabella_tassi"),
    ("interessi moratori su 8.000 euro di fattura commerciale scaduta il 30/06/2025", "calcolo:interessi"),
]
PIGNORAMENTO = [
    ("quanto mi possono pignorare dello stipendio di 1.800 euro?", "calcolo:pignoramento"),
    ("stipendio 2.000 euro, quanto pignorano?", "calcolo:pignoramento"),
    ("quota pignorabile della pensione di 1.200 euro", "calcolo:pignoramento"),
    ("pensione 900 euro, quanto si può pignorare?", "calcolo:pignoramento"),
    ("pignoramento del quinto su 1.500 di busta paga", "calcolo:pignoramento"),
    ("quanto trattengono per il pignoramento su uno stipendio da 1.700?", "calcolo:pignoramento"),
    ("il cliente ha lo stipendio pignorato, 2.200 euro netti: quanto resta?", "calcolo:pignoramento"),
    ("pignoramento presso terzi dello stipendio di 1.400, quanto?", "calcolo:pignoramento"),
    ("mantenimento non pagato, pignoramento dello stipendio di 2.500: quale quota?", "calcolo:pignoramento"),
    ("l'inquilino ha lo stipendio di 1.600, quanto posso pignorare per i canoni non pagati?", "calcolo:pignoramento"),
    # vicini che non sono il pignoramento
    ("detrazione per l'inquilino con canone di 6.000 euro e reddito 14.000", "calcolo:detrazione_canone"),
    ("quanto detrae il conduttore per l'affitto di 500 al mese?", "calcolo:detrazione_canone"),
    ("aggiornamento istat del canone di 700 euro", "calcolo:canone_locazione"),
    ("cedolare secca su un canone di 9.000, quanto?", "calcolo:cedolare_secca"),
    ("l'inquilino non paga il canone di 800 euro: detrazione?", "niente:pignoramento"),
    ("entro quando opposizione al pignoramento notificato il 10/11/2026?", "niente:pignoramento"),
    ("modello di atto di pignoramento presso terzi", "niente:pignoramento"),
    ("dove trovo l'atto di pignoramento nel fascicolo?", "niente:pignoramento"),
    ("stipendio di 1.800 euro, quanto spetta di tfr dopo 10 anni?", "niente:pignoramento"),
    ("detrazione del canone per lo studente fuori sede, 4.000 euro", "niente:pignoramento"),
]
LITE_TEMERARIA = [
    ("lite temeraria, quanto si può chiedere?", "calcolo:lite_temeraria"),
    ("condanna ex art. 96 c.p.c. su causa da 20.000, quanto?", "calcolo:lite_temeraria"),
    ("responsabilità aggravata per una causa da 15.000 euro", "calcolo:lite_temeraria"),
    ("quanto viene la condanna per lite temeraria in una causa da 30.000?", "calcolo:lite_temeraria"),
    ("96 terzo comma cpc, somma equitativa su 10.000 di spese", "calcolo:lite_temeraria"),
    ("controparte ha agito con mala fede, causa da 8.000: risarcimento 96 cpc?", "calcolo:lite_temeraria"),
    ("abuso del processo, causa da 50.000: quanto la sanzione?", "calcolo:lite_temeraria"),
    ("lite temeraria contro un cliente in gratuito patrocinio, causa da 12.000", "calcolo:lite_temeraria"),
    ("la controparte in patrocinio a spese dello stato ha fatto lite temeraria: quanto?", "calcolo:lite_temeraria"),
    ("art 96 cpc con controparte ammessa al patrocinio, valore 20.000", "calcolo:lite_temeraria"),
    # vicini che non sono la lite temeraria
    ("reddito 11.000, rientra nel gratuito patrocinio?", "calcolo:patrocinio_spese_stato"),
    ("liquidazione del difensore in patrocinio a spese dello stato, causa 10.000", "calcolo:patrocinio_spese_stato"),
    ("il cliente chiede se può avere il patrocinio con 12.000 di reddito", "calcolo:patrocinio_spese_stato"),
    ("spese di lite per una causa da 20.000", "calcolo:onorari_forensi"),
    ("compenso per una lite da 9.000 dal giudice di pace", "calcolo:onorari_forensi"),
    ("cosa dice la cassazione sulla lite temeraria?", "niente:lite_temeraria"),
    ("dove la legge prevede la lite temeraria?", "norma_per_argomento"),
    ("reddito familiare 13.000 euro, patrocinio a spese dello stato?", "calcolo:patrocinio_spese_stato"),
    ("ammissione al patrocinio con reddito di 10.000 euro", "niente:lite_temeraria"),
    ("contributo unificato per una lite da 15.000", "calcolo:contributo_unificato"),
]
FORFETTARIO = [
    ("regime forfettario con 40.000 di ricavi, quanto pago?", "calcolo:regime_forfettario"),
    ("forfettario avvocato 50.000 euro di compensi, tasse?", "calcolo:regime_forfettario"),
    ("quanto paga un avvocato in forfettario con 30.000 di fatturato?", "calcolo:regime_forfettario"),
    ("sono un avvocato in regime forfettario, compensi 60.000: imposta?", "calcolo:regime_forfettario"),
    ("flat tax autonomi su 45.000 euro di parcelle", "calcolo:regime_forfettario"),
    ("forfettario: compensi incassati 35.000, quanto di imposta sostitutiva?", "calcolo:regime_forfettario"),
    ("coefficiente di redditività dell'avvocato forfettario su 40.000", "calcolo:regime_forfettario"),
    ("il collega in forfettario fattura 25.000 di onorari, quante tasse?", "calcolo:regime_forfettario"),
    ("quanto pago in forfettario su 70.000 di compensi professionali?", "calcolo:regime_forfettario"),
    ("partita iva forfettaria, ricavi 20.000, imposte?", "calcolo:regime_forfettario"),
    # vicini che non sono il forfettario
    ("onorari per una causa da 30.000 in tribunale", "calcolo:onorari_forensi"),
    ("causa da 20.000, quanto prendo?", "calcolo:onorari_forensi"),
    ("parcella per un decreto ingiuntivo da 5.000", "calcolo:onorari_forensi"),
    ("preventivo per una causa da 12.000 dal giudice di pace", "calcolo:onorari_forensi"),
    ("compenso a tempo, 10 ore a 150 euro l'ora", "calcolo:compenso_a_tempo"),
    ("quanto pago di irpef su 45.000 euro di reddito?", "calcolo:irpef"),
    ("spese di lite su una causa da 8.000", "calcolo:onorari_forensi"),
    ("che articolo regola il regime forfettario?", "norma_per_argomento"),
    ("cedolare secca su 12.000 di canone, quanto pago?", "calcolo:cedolare_secca"),
    ("quanto mi spetta per la causa da 40.000 in appello?", "calcolo:onorari_forensi"),
]
NORMA_DEL_CALCOLO = [
    ("dove dice la legge come si calcola la legittima?", "norma_per_argomento"),
    ("dove la legge disciplina il calcolo del tfr?", "norma_per_argomento"),
    ("quale norma dice come si calcolano gli interessi di mora?", "norma_per_argomento"),
    ("in quale articolo è previsto il calcolo del contributo unificato?", "norma_per_argomento"),
    ("dov'è scritto come si calcola la quota pignorabile?", "norma_per_argomento"),
    ("dove la legge prevede la lite temeraria?", "norma_per_argomento"),
    ("che articolo regola il regime forfettario?", "norma_per_argomento"),
    ("dove dice il codice come si divide l'eredità fra i figli?", "norma_per_argomento"),
    ("qual è la norma sul calcolo della prescrizione?", "norma_per_argomento"),
    ("dove è disciplinata la cedolare secca?", "norma_per_argomento"),
    # vicini che sono calcoli
    ("calcola la legittima di due figli su 300.000 euro", "calcolo:quote_riserva"),
    ("calcola il tfr con 10 anni e 25.000 euro annui", "calcolo:tfr"),
    ("interessi di mora su 5.000 euro dal 01/01/2025", "calcolo:interessi"),
    ("contributo unificato per una causa da 30.000", "calcolo:contributo_unificato"),
    ("quanto mi pignorano su 1.500 di stipendio?", "calcolo:pignoramento"),
    ("lite temeraria su causa da 20.000, quanto?", "calcolo:lite_temeraria"),
    ("regime forfettario con 30.000 di compensi, quanto pago?", "calcolo:regime_forfettario"),
    ("quanto spetta ai figli dell'eredità di 200.000 euro senza testamento?", "niente:quote_riserva"),
    ("il credito del 2018 è prescritto?", "calcolo:prescrizione"),
    ("cedolare secca su 800 euro al mese, quanto?", "calcolo:cedolare_secca"),
]
DATI_REGISTRATI_FASCICOLO_APERTO = [
    ("contributo unificato versato?", "economia_conto"),
    ("il cu è stato pagato?", "economia_conto"),
    ("abbiamo già versato il contributo unificato?", "economia_conto"),
    ("spese di lite incassate?", "economia_conto"),
    ("marca da bollo pagata?", "economia_conto"),
    ("onorario saldato dal cliente?", "economia_conto"),
    ("contributo versato per il decreto?", "economia_conto"),
    ("risulta pagato il contributo?", "economia_conto"),
    ("anticipo spese versato dal cliente?", "economia_conto"),
    ("cu registrato nel conto?", "economia_conto"),
    # vicini che sono calcoli anche con il fascicolo aperto
    ("quanto devo versare di contributo unificato per una causa da 30.000?", "calcolo:contributo_unificato"),
    ("contributo unificato da versare per un decreto da 5.000", "calcolo:contributo_unificato"),
    ("calcola il contributo unificato per l'appello da 20.000", "calcolo:contributo_unificato"),
    ("il contributo unificato non è stato versato: quanto è per una causa da 10.000?", "calcolo:contributo_unificato"),
    ("quanto chiedo per la causa da 15.000?", "calcolo:onorari_forensi"),
    ("interessi su 5.000 euro pagati in ritardo dal 01/02/2025, quanto?", "calcolo:interessi"),
    ("quanto è il contributo unificato per questa causa da 26.000?", "calcolo:contributo_unificato"),
    ("a quanto ammonta il cu per un ricorso da 8.000?", "calcolo:contributo_unificato"),
    ("registro da pagare sulla sentenza di condanna a 40.000 euro", "calcolo:imposta_registro"),
    ("entro quando va versato il contributo unificato e quanto è per 12.000?", "calcolo:contributo_unificato"),
]


@pytest.mark.parametrize(("domanda", "atteso"), TASSI_DI_MORA + PIGNORAMENTO + LITE_TEMERARIA + FORFETTARIO + NORMA_DEL_CALCOLO)
def test_serie_della_prova_finale(domanda, atteso):
    _verifica(domanda, atteso)


@pytest.mark.parametrize(("domanda", "atteso"), DATI_REGISTRATI_FASCICOLO_APERTO)
def test_serie_dati_registrati_con_il_fascicolo_aperto(domanda, atteso):
    _verifica(domanda, atteso, fascicolo_aperto=True)


def test_contributo_versato_con_il_fascicolo_detto_nella_domanda():
    assert _primo("contributo unificato versato, fascicolo aperto") == "economia_conto"
    assert _primo("abbiamo versato il cu per la causa Rossi?") == "economia_conto"



# ------------------------------------------------------------------ tappa 2 di 74ec9539 (29/11/2026)
# «calcolo:*» un calcolatore qualsiasi; «niente:*» nessun calcolo; «non:x» lo strumento x non è il primo.
def _verifica_tappa2(domanda, atteso, fascicolo_aperto=False):
    primo = _primo(domanda, fascicolo_aperto)
    if atteso == "calcolo:*":
        assert primo.startswith("calcolo:"), (domanda, primo)
    elif atteso == "niente:*":
        assert not [c for c in scegli(domanda, fascicolo_aperto=fascicolo_aperto) if c.nome == "calcolo"], (domanda, primo)
    elif atteso.startswith("non:"):
        assert primo != atteso[4:], (domanda, primo)
    else:
        assert primo == atteso, (domanda, primo)


# Termini penali e opposizione al verbale: mai il calcolatore delle impugnazioni civili (10 + 10), e le impugnazioni
# civili restano tali (5).
TERMINI_DEL_RITO = [
    ('ricorso per cassazione penale contro sentenza depositata il 10/03/2026, termine?', 'calcolo:termini_penali'),
    ("cassazione penale, sentenza d'appello del 05/02/2026: entro quando ricorso?", 'calcolo:termini_penali'),
    ('imputato condannato in appello il 12/01/2026, termine per ricorrere in cassazione?', 'calcolo:termini_penali'),
    ("termine per il ricorso in cassazione dell'imputato, motivazione depositata il 20/04/2026", 'calcolo:termini_penali'),
    ("reato di truffa, sentenza della corte d'appello del 03/03/2026: quando scade il ricorso per cassazione?", 'calcolo:termini_penali'),
    ('appello penale contro la condanna del 15/05/2026, entro quando?', 'calcolo:termini_penali'),
    ('entro quando impugnare la sentenza penale di primo grado letta il 10/06/2026?', 'calcolo:termini_penali'),
    ('ricorso cassazione 585 cpp, sentenza depositata 01/07/2026', 'calcolo:termini_penali'),
    ('condanna per lesioni, appello entro quando? sentenza 02/02/2026', 'calcolo:termini_penali'),
    ("difensore dell'imputato: termine per impugnare in cassazione la sentenza del 18/09/2026", 'calcolo:termini_penali'),
    ('opposizione al verbale davanti al giudice di pace, notificato il 10/10/2026: entro quando?', 'calcolo:termini_processuali'),
    ('multa notificata il 05/11/2026, ricorso al giudice di pace entro quando?', 'calcolo:termini_processuali'),
    ('verbale per eccesso di velocità del 01/10/2026, termine per opporsi davanti al giudice di pace?', 'calcolo:termini_processuali'),
    ('ricorso al giudice di pace contro la sanzione amministrativa notificata il 03/09/2026', 'calcolo:termini_processuali'),
    ('entro quando impugno la multa davanti al giudice di pace? notifica del 20/10/2026', 'calcolo:termini_processuali'),
    ('opposizione a ordinanza ingiunzione, notificata il 12/08/2026: termine?', 'calcolo:termini_processuali'),
    ('verbale cds notificato il 15/09/2026, quanto tempo ho per il ricorso al prefetto?', 'calcolo:termini_processuali'),
    ('contravvenzione notificata il 07/07/2026: termine per opporsi?', 'calcolo:termini_processuali'),
    ('autovelox, verbale ricevuto il 01/11/2026, ricorso al gdp entro quando?', 'calcolo:termini_processuali'),
    ('opposizione al verbale della polizia municipale notificato il 25/10/2026', 'calcolo:termini_processuali'),
    ('sentenza civile del tribunale pubblicata il 10/03/2026, entro quando appello?', 'calcolo:impugnazioni'),
    ('ricorso per cassazione civile contro sentenza notificata il 05/02/2026', 'calcolo:impugnazioni'),
    ('appello contro la sentenza del giudice di pace civile notificata il 12/06/2026', 'calcolo:impugnazioni'),
    ('termine lungo per appellare la sentenza civile del 20/01/2026', 'calcolo:impugnazioni'),
    ("sentenza della corte d'appello civile notificata il 03/04/2026: termine per la cassazione?", 'calcolo:impugnazioni'),
]
# Dati registrati, negazione del calcolo, procedura telegrafica, codice fiscale
NEGAZIONI_PROCEDURE_DATI = [
    ('quanto risulta versato di contributo unificato nella pratica Rossi?', 'economia_conto'),
    ('quanto risulta pagato dal cliente Bianchi?', 'economia_conto'),
    ('quanto risulta incassato per la causa Verdi?', 'economia_conto'),
    ('quanto abbiamo versato di cu nel fascicolo Neri?', 'economia_conto'),
    ('quanto ha pagato finora il cliente Ferri?', 'economia_conto'),
    ('quanto risulta saldato della parcella Galli?', 'economia_conto'),
    ('non calcolare, dimmi solo la norma sugli interessi legali', 'niente:*'),
    ("non mi serve il calcolo, solo la procedura per l'opposizione a decreto ingiuntivo", 'niente:*'),
    ('senza fare calcoli: cosa prevede la legge sul tfr?', 'niente:*'),
    ('non voglio il calcolo del contributo unificato, dimmi dove si paga', 'niente:*'),
    ('niente calcoli, spiegami come funziona la prescrizione dei crediti', 'niente:*'),
    ("non calcolare il termine, dimmi come si fa l'appello", 'niente:*'),
    ('opposizione decreto ingiuntivo: procedura', 'procedura_guidata'),
    ('procedura sfratto per morosità, passi', 'procedura_guidata'),
    ('iter separazione consensuale?', 'procedura_guidata'),
    ('appello civile: passaggi e termini', 'procedura_guidata'),
    ('precetto, come si procede?', 'procedura_guidata'),
    ('ricorso per decreto ingiuntivo: step', 'procedura_guidata'),
    ('procedura di opposizione alla multa?', 'procedura_guidata'),
    ("adempimenti per l'appello?", 'procedura_guidata'),
    ('reclamo cautelare: procedura e termini', 'procedura_guidata'),
    ('pignoramento presso terzi, procedura?', 'procedura_guidata'),
    ('codice fiscale di Mario Rossi', 'clienti_soggetti'),
    ('qual è il codice fiscale del cliente Bianchi?', 'clienti_soggetti'),
    ('mi dai il codice fiscale della controparte Verdi?', 'clienti_soggetti'),
    ('codice fiscale della signora Neri nostra cliente', 'clienti_soggetti'),
    ('codice fiscale di Gallo Antonio?', 'clienti_soggetti'),
    ('calcola il codice fiscale di Mario Rossi nato a Roma il 10/05/1980', 'calcolo:codice_fiscale'),
    ('codice fiscale per Anna Bianchi, nata a Milano il 03/02/1975, femmina', 'calcolo:codice_fiscale'),
    ('opposizione decreto ingiuntivo notificato il 10/11/2026: entro quando?', 'calcolo:termini_processuali'),
    ('appello civile, sentenza pubblicata il 05/03/2026: termine?', 'calcolo:impugnazioni'),
]
CODICE_FISCALE_NELLO_STUDIO = [
    ('cerca in tutto lo studio il codice fiscale RSSMRA80A01H501U', 'ricerca_studio'),
    ('in quali pratiche compare il codice fiscale BNCLRA75B43F205X?', 'ricerca_studio'),
    ('di chi è il codice fiscale RSSMRA80A01H501U?', 'clienti_soggetti'),
    ('trova nello studio chi ha codice fiscale VRDGPP60C10L219K', 'ricerca_studio'),
    ('codice fiscale RSSMRA80A01H501U, chi è?', 'clienti_soggetti'),
    ('cf del cliente Rossi', 'clienti_soggetti'),
    ('codice fiscale Rossi Mario', 'clienti_soggetti'),
    ('cerca codice fiscale Bianchi nei nostri documenti', 'ricerca_studio'),
]
# «Quanto risulta versato» è un dato; i termini con «notifica» sono calcoli, le notifiche vere restano notifiche.
RISULTA_E_NOTIFICHE = [
    ('quanto risulta versato di contributo unificato?', 'economia_conto'),
    ('quanto risulta versato?', 'economia_conto'),
    ('quanto risulta pagato di spese di lite?', 'economia_conto'),
    ('quanto risulta versato dal cliente per la causa?', 'economia_conto'),
    ('quanto risulta già versato di acconto?', 'economia_conto'),
    ("quanto risulta incassato di onorari quest'anno?", 'economia_conto'),
    ('atto di citazione notificato il 10/11/2026, termine per costituirsi?', 'calcolo:*'),
    ('notifica del decreto ingiuntivo ricevuta il 05/11/2026: opposizione entro?', 'calcolo:*'),
    ('notifica sentenza il 01/10/2026, termine appello?', 'calcolo:*'),
    ('ricevuta la notifica del precetto il 12/11/2026, termine opposizione?', 'calcolo:*'),
    ('notifica pec della sentenza il 03/09/2026: scadenza cassazione?', 'calcolo:*'),
    ('atto notificato il 20/10/2026, quanti giorni ho per rispondere?', 'non:notifiche_ricevute'),
    ('notificato il ricorso il 15/10/2026, termine per il controricorso?', 'non:notifiche_ricevute'),
    ("notifica dell'avviso di accertamento il 01/09/2026: ricorso entro?", 'calcolo:*'),
    ('cartella notificata il 10/07/2026, termine per impugnare?', 'calcolo:*'),
    # l'impugnazione del licenziamento ha il suo calcolatore (art. 6 l. 604/1966): mai quello delle sentenze
    ('notifica del licenziamento il 30/09/2026: entro quando impugnare?', 'calcolo:impugnazione_licenziamento'),
    ('notifica decreto ingiuntivo 02/11/2026 opposizione termine', 'calcolo:*'),
    ('notificata citazione 15/11/2026 udienza 10/03/2027 costituzione termine', 'calcolo:*'),
    ('notifiche ricevute oggi', 'notifiche_ricevute'),
    ('quali notifiche sono arrivate questa settimana?', 'notifiche_ricevute'),
    ('ricevute di consegna della notifica del 10/11/2026', 'notifiche_ricevute'),
    ('mostrami le notifiche della pratica Rossi', 'notifiche_ricevute'),
]


@pytest.mark.parametrize(("domanda", "atteso"), TERMINI_DEL_RITO + NEGAZIONI_PROCEDURE_DATI + CODICE_FISCALE_NELLO_STUDIO + RISULTA_E_NOTIFICHE)
def test_serie_della_tappa_2(domanda, atteso):
    _verifica_tappa2(domanda, atteso)


def test_il_termine_penale_non_usa_mai_le_impugnazioni_civili():
    for domanda, _ in TERMINI_DEL_RITO[:20]:
        assert "impugnazioni" not in [c.parametri.get("strumento") for c in scegli(domanda) if c.nome == "calcolo"], domanda


FONTI_NEGATE = ["testo dell'art. 2051 c.c., senza giurisprudenza", 'art. 1453 c.c., non mi servono le sentenze', "leggimi l'art. 2043 c.c. ma niente sentenze", 'art. 96 c.p.c. testo vigente, non serve la giurisprudenza', "cosa dice l'art. 1218 c.c.? no sentenze", 'art. 2051 c.c. e le sentenze della cassazione', "testo dell'art. 2051 c.c. e giurisprudenza", 'norma sulla caparra confirmatoria, senza giurisprudenza', "cosa prevede l'art. 1385 c.c., non voglio pronunce", 'art. 2059 c.c.: solo il testo, niente cassazione']


@pytest.mark.parametrize("domanda", FONTI_NEGATE)
def test_la_giurisprudenza_negata_non_si_aggiunge(domanda):
    nomi = [c.nome for c in scegli(domanda)]
    chiesta = "e le sentenze" in domanda or "e giurisprudenza" in domanda
    if chiesta:
        assert "sentenze_per_norma" in nomi, (domanda, nomi)
    else:
        assert not {"sentenze_per_norma", "giurisprudenza_cassazione_consulta"} & set(nomi) and nomi, (domanda, nomi)


def test_il_modello_documentato_e_quello_della_scelta_dello_strumento():
    import inspect

    testo = inspect.getdoc(mod)
    assert "iusentra-lex-v2-strumenti" in testo and "8095" in testo and "NON il classificatore" in testo



# ------------------------------------------------------------------ tappa 3 di bcc1b90c (29/11/2026): la struttura
# Decide da sola solo con un segnale forte (nome proprio del calcolo o oggetto con un solo calcolatore); gemelli e
# candidati pari si propongono; le negazioni escludono; il modello non decide mai un calcolatore.
# «x» = deve decidere x; «!x» = non deve mai decidere x; «scelta:a:b» = propone una scelta con a e b.
STRUTTURA = [
    ('termini_processuali', 'efficacia del precetto notificato il 10/09/2026: fino a quando posso pignorare?'),
    ('termini_processuali', 'precetto notificato il 01/10/2026, entro quando perde efficacia?'),
    ('termini_processuali', 'il precetto del 05/08/2026 è ancora efficace?'),
    ('termini_processuali', 'opposizione al precetto notificato il 12/11/2026: termine?'),
    ('termini_processuali', 'quanto dura il precetto notificato il 20/07/2026?'),
    ('termini_processuali', 'precetto 90 giorni, notificato il 02/09/2026: scadenza?'),
    ('!impugnazioni', 'precetto notificato il 10/10/2026: quando scade?'),
    ('!impugnazioni', 'termine del precetto notificato il 03/03/2026'),
    ('!impugnazioni', 'il precetto scade? notificato il 15/09/2026'),
    ('!impugnazioni', 'precetto e pignoramento: entro quando dal 01/10/2026?'),
    ('impugnazioni', 'sentenza notificata il 10/09/2026, entro quando appello?'),
    ('impugnazioni', "termine per l'appello della sentenza pubblicata il 03/03/2026"),
    ('impugnazioni', 'ricorso per cassazione contro la sentenza notificata il 05/05/2026'),
    ('impugnazioni', 'termine lungo per impugnare la sentenza del 12/01/2026'),
    ('impugnazioni', 'appello sentenza civile notificata il 20/10/2026'),
    ('!prescrizione_penale', 'non è un reato, è un inadempimento contrattuale del 2017: si è prescritto?'),
    ('!prescrizione_penale', 'non si tratta di un reato ma di un danno del 2019: quando si prescrive?'),
    ('!prescrizione_penale', 'il fatto non è un reato: il credito del 2016 è prescritto?'),
    ('!prescrizione_penale', 'non parlo di reato, ma di una fattura del 2018: prescrizione?'),
    ('!prescrizione_penale', "non c'è nessun reato, solo un debito del 2015: è prescritto?"),
    ('prescrizione', 'non è un reato, è un inadempimento contrattuale del 2017: si è prescritto?'),
    ('prescrizione_penale', 'il reato di truffa commesso nel 2018 quando si prescrive?'),
    ('prescrizione_penale', 'prescrizione del furto commesso il 10/03/2017?'),
    ('prescrizione_penale', 'quando si prescrive il reato di lesioni del 2019?'),
    ('prescrizione_penale', 'prescrizione penale della diffamazione del 2020'),
    ('acconto_imposte', "acconto IRPEF di novembre su 4.000 euro di imposta dell'anno scorso"),
    ('acconto_imposte', 'quanto devo versare di secondo acconto IRPEF con imposta 2025 di 6.000?'),
    ('acconto_imposte', "acconti d'imposta 2026: imposta dell'anno prima 3.000 euro"),
    ('acconto_imposte', "primo acconto irpef su un debito d'imposta di 5.000 euro"),
    ('acconto_imposte', 'acconto cedolare di novembre su 2.000 euro'),
    ('!irpef', "acconti d'imposta con reddito di 40.000 euro, quanto verso a novembre?"),
    ('!irpef', "quanto pago di acconto irpef se l'anno scorso ho pagato 8.000?"),
    ('irpef', 'irpef lorda su 40.000 euro di reddito'),
    ('irpef', "calcola l'irpef a scaglioni su 55.000 euro"),
    ('irpef', 'quanta irpef pago su 30.000 euro?'),
    ('!detrazione_canone', "detrazione per la pensione di 18.000 euro l'anno"),
    ('!detrazione_canone', 'quanto è la detrazione da pensione con 20.000 euro di reddito?'),
    ('!detrazione_canone', 'pensionato con 15.000 euro, detrazioni?'),
    ('!detrazione_canone', 'detrazioni per redditi di pensione di 22.000 euro'),
    ('detrazioni_reddito', "detrazione per la pensione di 18.000 euro l'anno"),
    ('detrazione_canone', "detrazione per l'inquilino con canone di 6.000 euro e reddito 14.000"),
    ('detrazione_canone', "quanto detrae l'inquilino per l'affitto di 500 al mese?"),
    ('detrazioni_familiari', 'detrazioni per due figli a carico con reddito 30.000'),
    ('!onorari_forensi', "scorpora l'IVA dal preventivo di 1.220 euro"),
    ('!onorari_forensi', "preventivo di 2.440 euro IVA compresa: quanto è l'imponibile?"),
    ('!onorari_forensi', "togli l'IVA al preventivo di 610 euro"),
    ('!onorari_forensi', "quanto è l'IVA sul preventivo da 1.000 euro?"),
    ('scorporo_iva', "scorpora l'IVA dal preventivo di 1.220 euro"),
    ('scorporo_iva', 'scorporo iva da 3.660 euro'),
    ('onorari_forensi', 'preventivo per una causa da 30.000 in tribunale'),
    ('onorari_forensi', 'onorari per un decreto ingiuntivo da 5.000'),
    ('tabella_tassi', 'tabella dei tassi di mora commerciali'),
    ('tabella_tassi', 'tabella degli interessi legali degli ultimi anni'),
    ('tabella_tassi', 'saggio degli interessi legali nel 2015?'),
    ('tabella_tassi', 'tasso di mora commerciale del primo semestre 2024'),
    ('!interessi', 'tabella dei tassi di interesse legale'),
    ('!interessi', 'mi dai la tabella degli interessi moratori?'),
    ('interessi', 'calcola gli interessi legali su 10.000 euro dal 01/01/2023'),
    ('interessi', 'interessi di mora su 5.000 euro dalla fattura scaduta il 10/02/2025'),
    ('indennita_mediazione', 'quanto costa la mediazione per una lite da 30.000?'),
    ('indennita_mediazione', 'indennità di mediazione per 50.000 euro'),
    ('indennita_mediazione', 'non mi interessa se è obbligatoria: quanto costa la mediazione per 20.000 euro?'),
    ('indennita_mediazione', 'non voglio sapere se è condizione di procedibilità, dimmi il costo della mediazione su 15.000'),
    ('!procedibilita_adr', 'non mi interessa se la mediazione è obbligatoria, quanto costa per 40.000?'),
    ('!procedibilita_adr', 'costo della mediazione per una causa condominiale da 10.000'),
    ('!procedibilita_adr', 'spese di mediazione per una lite di 25.000 euro'),
    ('procedibilita_adr', 'per una causa condominiale la mediazione è obbligatoria?'),
    ('procedibilita_adr', 'devo fare la mediazione prima della causa per una locazione?'),
    ('!indennita_mediazione', 'la mediazione è condizione di procedibilità per un risarcimento da responsabilità medica?'),
]


def _esito_struttura(domanda):
    from lex.strumenti.scelta_calcoli import candidati_incerti

    calcoli = [c.parametri["strumento"] for c in scegli(domanda) if c.nome == "calcolo"]
    return calcoli[0] if calcoli else ("scelta:" + ",".join(candidati_incerti(domanda)) if candidati_incerti(domanda) else "-")


@pytest.mark.parametrize(("atteso", "domanda"), STRUTTURA)
def test_serie_della_struttura(atteso, domanda):
    esito = _esito_struttura(domanda)
    if atteso.startswith("!"):
        assert not esito.startswith(atteso[1:]), (domanda, esito)
    elif atteso.startswith("scelta"):
        assert esito.startswith("scelta") and all(x in esito for x in atteso.split(":")[1:]), (domanda, esito)
    else:
        assert esito == atteso, (domanda, esito)


GEMELLI_SENZA_SEGNALE_FORTE = [
    ("precetto notificato il 10/10/2026: quando scade?", {"termini_processuali"}),
    ("rivaluta 10.000 euro dal 2015", {"rivalutazione_istat"}),
    ("quanto si paga su 12.000 euro di canone?", set()),
]


@pytest.mark.parametrize(("domanda", "tra"), GEMELLI_SENZA_SEGNALE_FORTE)
def test_fra_gemelli_senza_segnale_forte_non_decide_un_calcolatore_sbagliato(domanda, tra):
    esito = _esito_struttura(domanda)
    assert esito.startswith("scelta") or esito in tra or esito == "-", (domanda, esito)


def test_le_negazioni_escludono_il_calcolatore():
    from lex.strumenti.negazioni import senza_negati, tratti_negati

    assert tratti_negati("non e un reato, e un inadempimento del 2017")
    assert "reato" not in senza_negati("non e un reato, e un inadempimento del 2017")
    assert "obbligatoria" not in senza_negati("non mi interessa se la mediazione e obbligatoria, quanto costa?")
    # Le negazioni di fatto non escludono: «non mi hanno pagato il TFR» resta un credito.
    assert "tfr" in senza_negati("non mi hanno pagato il tfr di 7.000 euro")
    # «senza testamento» è il fatto della successione legittima, non un'esclusione.
    assert "testamento" in senza_negati("successione senza testamento con due figli")


def test_il_modello_non_decide_mai_un_calcolatore():
    proposta = [{"nome": "calcolo", "parametri": {"strumento": "detrazione_canone"}}]
    e = varianti.scegli(MUTA, config=_config(interroga=lambda *a, **k: proposta))
    assert e.chiamate == [] and e.messaggio == varianti.DOMANDA_DI_SCELTA
    assert e.scelte[0]["chiamata"]["parametri"]["strumento"] == "detrazione_canone"
    assert any("calcolatore proposto dal modello" in " ".join(s.get("errori", [])) for s in e.scartate)
    # Un altro strumento proposto dal modello resta (non è un calcolo).
    e = varianti.scegli(MUTA, config=_config(interroga=lambda *a, **k: [{"nome": "norma_per_argomento", "parametri": {"argomento": "x"}}]))
    assert e.origine == "modello" and e.chiamate[0]["nome"] == "norma_per_argomento"


def test_il_modello_ordina_soltanto_i_candidati():
    domanda = "irpef o cedolare secca: quale conviene su 10.000 euro di canone?"
    e = varianti.scegli(domanda, config=_config(interroga=lambda *a, **k: [{"nome": "calcolo", "parametri": {"strumento": "imu"}}]))
    assert e.chiamate == [] and {s["chiamata"]["parametri"]["strumento"] for s in e.scelte} == {"cedolare_secca", "irpef"}



# ------------------------------------------------------------------ tappa 4 di 1f36871f (30/11/2026)
# Oggetto impugnato che coincide, negazioni larghe («nessun», «niente», «non c'è»), danni gemelli, mai un costo per una
# domanda di termine (né un termine per una domanda di costo), maggior danno gemello di interessi e rivalutazione.
TAPPA_4 = [
    ('!impugnazioni', 'termine per impugnare il licenziamento comunicato il 10/10/2026'),
    ('!impugnazioni', 'entro quando impugno il licenziamento ricevuto il 05/11/2026?'),
    ('!impugnazioni', "licenziamento del 01/09/2026: termine per l'impugnazione?"),
    ('!impugnazioni', 'impugnazione del licenziamento orale, quanto tempo ho?'),
    ('!impugnazioni', 'lettera di licenziamento ricevuta il 15/10/2026, entro quando la contesto?'),
    ('!impugnazioni', 'impugnare la delibera condominiale del 03/11/2026: termine?'),
    ('!impugnazioni', 'multa notificata il 10/09/2026, entro quando la impugno?'),
    ('!impugnazioni', 'cartella notificata il 01/08/2026: termine per impugnarla?'),
    ('impugnazioni', 'sentenza del giudice del lavoro sul licenziamento, notificata il 10/09/2026: entro quando appello?'),
    ('impugnazioni', "appello contro la sentenza che ha respinto l'impugnazione del licenziamento, pubblicata il 05/05/2026"),
    ('impugnazioni', "termine per l'appello della sentenza notificata il 12/10/2026"),
    ('!prescrizione_penale', 'nessun processo penale, solo un debito del 2016: è prescritto?'),
    ('!prescrizione_penale', 'niente reato, un danno del 2019: quando si prescrive?'),
    ('!prescrizione_penale', "non c'è un reato, il credito del 2018 è prescritto?"),
    ('!prescrizione_penale', 'non ci sono procedimenti penali: la fattura del 2017 si prescrive?'),
    ('!prescrizione_penale', 'non esiste un reato, solo un inadempimento del 2015: prescrizione?'),
    ('prescrizione', 'nessun processo penale, solo un debito del 2016: è prescritto?'),
    ('prescrizione_penale', 'il furto commesso nel 2017 quando si prescrive?'),
    ('prescrizione_penale', 'prescrizione del reato di truffa del 2019'),
    ('!danno_biologico', 'danno terminale di una persona in coma per 20 giorni prima di morire'),
    ('!danno_biologico', 'il paziente è rimasto in coma 10 giorni ed è morto: quanto spetta?'),
    ('!danno_biologico', 'danno catastrofale: è morto dopo 3 giorni di lucida agonia'),
    ('!danno_biologico', 'danno da morte del padre, rimasto in coma 15 giorni, invalidità permanente'),
    ('danno_terminale', "danno terminale: è sopravvissuto 12 giorni dopo l'incidente"),
    ('danno_biologico', 'invalidità permanente del 10% a 45 anni, quanto vale?'),
    ('danno_biologico', 'danno biologico con 8 punti di invalidità, 30 anni'),
    ('!contributo_unificato', 'termine per il deposito del ricorso per cassazione notificato il 10/10/2026'),
    ('!contributo_unificato', 'entro quando deposito il ricorso per cassazione notificato il 05/11/2026?'),
    ('!contributo_unificato', 'scadenza deposito ricorso in cassazione notificato il 01/10/2026'),
    ('!contributo_unificato', 'termine iscrizione a ruolo della citazione notificata il 12/11/2026'),
    ('!onorari_forensi', 'termine per la costituzione nella causa da 30.000'),
    ('contributo_unificato', 'quanto è il contributo unificato per il ricorso in cassazione da 50.000?'),
    ('contributo_unificato', 'entro quando va versato il contributo unificato e quanto è per 12.000?'),
    ('!interessi', 'rivalutazione e interessi sul risarcimento di 30.000 euro dal 2019'),
    ('!rivalutazione_istat', 'rivalutazione e interessi sul risarcimento di 30.000 euro dal 2019'),
    ('maggior_danno', 'rivalutazione e interessi sul risarcimento di 30.000 euro dal 2019'),
    ('!interessi', 'maggior danno su un credito di 10.000 euro dal 2020'),
    ('!rivalutazione_istat', 'il danno da 15.000 euro va rivalutato dal 2018'),
    ('scelta:maggior_danno', 'interessi e rivalutazione su 10.000 euro dal 2020'),
    ('interessi', 'interessi legali su 10.000 euro dal 01/01/2023'),
    ('rivalutazione_istat', 'rivaluta 10.000 euro dal 2015'),
]


@pytest.mark.parametrize(("atteso", "domanda"), TAPPA_4)
def test_serie_della_tappa_4(atteso, domanda):
    test_serie_della_struttura(atteso, domanda)


# Senza un calcolatore coerente: risposta ordinaria (non è un calcolo), calcolo legale mancante (si dichiara e si
# registra), calcolo non giuridico (fuori ambito). Mai una scelta proposta a caso.
SENZA_CALCOLATORE = [
    ('fuori_ambito', 'quante calorie ha una pizza margherita?'),
    ('fuori_ambito', 'calcola il peso forma per un uomo di 1,80'),
    ('fuori_ambito', 'quanto fa 15 per 37?'),
    ('fuori_ambito', 'quanti chilometri ci sono tra Roma e Milano?'),
    ('fuori_ambito', 'calcola la ricetta per 6 persone'),
    ('fuori_ambito', 'quanto vale un bitcoin oggi?'),
    ('fuori_ambito', 'calcola il mio oroscopo'),
    ('fuori_ambito', 'quanto costa un caffè a Milano?'),
    # i calcolatori aggiunti il 30/11/2026 per i calcoli che prima mancavano
    ('chiamata:calcolo:impugnazione_licenziamento', 'termine per impugnare il licenziamento comunicato il 10/10/2026'),
    ('chiamata:calcolo:deposito_ricorso_cassazione', 'entro quando deposito il ricorso per cassazione notificato il 05/11/2026?'),
    ('chiamata:calcolo:controricorso_cassazione', 'termine per il controricorso, ricorso notificato il 10/10/2026'),
    ('chiamata:calcolo:revocatoria_ordinaria', "entro quando va proposta l'azione revocatoria ordinaria? atto del 2022"),
    ('chiamata:calcolo:garanzia_vizi_vendita', "calcola la decadenza dell'azione di garanzia per vizi, consegna il 10/03/2026"),
    ('chiamata:calcolo:indennita_occupazione', 'quanto spetta di indennità di occupazione per un immobile da 800 euro al mese?'),
    ('chiamata:calcolo:revoca_dimissioni', 'il lavoratore vuole revocare le dimissioni trasmesse il 20/11/2026'),
    # la querela di falso non ha un termine fisso (art. 221 c.p.c.): si spiega, non si registra come mancante
    ('senza_termine', 'termine per la querela di falso contro il verbale del 10/06/2026?'),
    # un calcolo legale ancora senza calcolatore (art. 1667 c.c., vizi dell'opera nell'appalto)
    ('mancante', "entro quando denuncio i vizi dell'opera all'appaltatore? consegna dei lavori il 10/03/2026"),
    ('ordinaria', 'mi dai un parere sulla responsabilità del custode?'),
    ('ordinaria', 'spiegami la differenza tra recesso e risoluzione'),
    ('ordinaria', 'il conduttore può recedere in anticipo dal contratto?'),
    ('chiamata:calcolo:termini_processuali', 'precetto notificato il 01/10/2026, entro quando perde efficacia?'),
]


@pytest.mark.parametrize(("atteso", "domanda"), SENZA_CALCOLATORE)
def test_senza_calcolatore_coerente(atteso, domanda, monkeypatch, tmp_path):
    monkeypatch.setenv("LEX_CALCOLATORI_MANCANTI", str(tmp_path / "mancanti.jsonl"))
    e = varianti.scegli(domanda, config=_config())
    if atteso.startswith("chiamata:"):
        assert e.chiamate and e.chiamate[0]["parametri"].get("strumento") == atteso.split(":")[2], (domanda, e.chiamate)
        return
    assert e.chiamate == [] and not e.scelte and e.dettagli["senza_calcolatore"] == atteso, (domanda, e.dettagli)
    if atteso == "senza_termine":
        assert "art. 221" in e.messaggio and not (tmp_path / "mancanti.jsonl").exists(), (domanda, e.messaggio)
    if atteso == "mancante":
        import json

        voce = json.loads((tmp_path / "mancanti.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        assert "/2026" not in voce["domanda"] and voce["data"]


def test_il_calcolatore_mancante_si_registra_anonimo(monkeypatch, tmp_path):
    from lex.strumenti.calcolatori_mancanti import anonima, norma_citata, registra

    monkeypatch.setenv("LEX_CALCOLATORI_MANCANTI", str(tmp_path / "m.jsonl"))
    d = "Il cliente Mario Rossi (RSSMRA80A01H501U, mario@pec.it) chiede: termine ex art. 6 l. 604/1966 per il licenziamento del 10/10/2026?"
    a = anonima(d)
    assert "Rossi" not in a and "RSSMRA80A01H501U" not in a and "mario@pec.it" not in a and "10/10/2026" not in a
    assert "604/1966" in a
    assert norma_citata(d)
    voce = registra(d)
    assert (tmp_path / "m.jsonl").exists() and voce["domanda"] == a


def test_la_deroga_senza_gemelli_e_segnata_nei_risultati():
    from lex.strumenti.scelta_calcoli import con_deroga

    # Un solo uso specifico, nessun gemello, nessun nome proprio: decide, ma il risultato lo dice.
    domanda = "Quando si considera perfezionata per il notificante la notifica spedita il 10/11/2026?"
    assert con_deroga(domanda)
    c = [x for x in scegli(domanda) if x.nome == "calcolo"][0]
    assert c.parametri["strumento"] == "perfezionamento_notifica" and c.to_dict()["deroga"] == "senza_gemelli"
    e = varianti.scegli(domanda, config=_config())
    assert e.dettagli["deroga_senza_gemelli"] is True
    # Con il nome proprio del calcolo non c'è deroga.
    nome = "calcola il perfezionamento della notifica pec del 12/05/2026 ore 21:30"
    assert not con_deroga(nome) and "deroga" not in [x for x in scegli(nome) if x.nome == "calcolo"][0].to_dict()
